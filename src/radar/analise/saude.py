"""Saúde da IA tirada do Postgres: o que as análises gravadas dizem, sem métrica no CloudWatch.

Conta só a análise mais nova de cada edital (do modelo pedido): reanálise substitui, não soma.
Nenhum número aqui é "acurácia": acerto só se mede contra gabarito conferido (`radar evals
relatorio`). As definições estão em `docs/etapas/06-ia-editais.md`, seção "Saúde da IA".
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Boolean, DateTime, Numeric, column, func, select, table
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from radar.analise.modelos import VEREDITOS, AnaliseEdital
from radar.analise.verificacao import divergencia_por_campo

JANELAS = (7, 30)
TODAS = "todas"
# Campos numéricos de `Exigencias` que podem perder o número por falta de lastro.
_VALORES = (
    "capital_social_minimo",
    "patrimonio_liquido_minimo",
    "garantia_proposta_percentual",
    "garantia_contratual_percentual",
    "prazo_execucao_dias",
    "valor_estimado",
)
# View da 0022: `resposta_llm` sem chave, modelo nem resposta (a API lê esta, não a tabela).
GASTO_LLM = table(
    "gasto_llm",
    column("criada_em", DateTime(timezone=True)),
    column("custo_usd", Numeric()),
    column("invalida", Boolean()),
)


@dataclass
class CampoVerificar:
    itens: int = 0
    verificar: int = 0

    @property
    def taxa(self) -> float | None:
        return None if self.itens == 0 else self.verificar / self.itens


@dataclass
class CampoVerificacao:
    """Verificação cruzada (2º modelo) de um campo: itens com selo e quantos divergiram."""

    verificados: int = 0
    divergentes: int = 0

    @property
    def taxa(self) -> float | None:
        return None if self.verificados == 0 else self.divergentes / self.verificados


@dataclass
class Metricas:
    """Uma janela × uma fonte (ou `todas`)."""

    editais: int = 0
    # Soma do `custo_usd` gravado na análise atual de cada edital. Não é o gasto: a reanálise
    # sobrescreve o custo anterior e a análise servida do cache custa ~0 (gasto em `gasto_llm`).
    custo_registrado_usd: Decimal = Decimal(0)
    vereditos: dict[str, int] = field(default_factory=lambda: dict.fromkeys(VEREDITOS, 0))
    incompletas: int = 0
    truncadas: int = 0
    trechos: int = 0
    trechos_invalidos: int = 0
    achados_descartados: int = 0
    # Valores numéricos e atestados extraídos; sem lastro = o número citado não confere com
    # o trecho do edital e foi zerado (`numero_sem_lastro`, `quantidade_sem_lastro`).
    evidencias_numericas: int = 0
    sem_lastro: int = 0
    por_campo: dict[str, CampoVerificar] = field(default_factory=dict)
    # Verificação cruzada gravada na evidência (`verificacao`); vazio com ela desligada.
    verificacao_por_campo: dict[str, CampoVerificacao] = field(default_factory=dict)
    # Cobertura gravada na própria análise (0022); análise anterior fica "sem registro".
    documentos_disponiveis: int = 0
    documentos_lidos: int = 0
    editais_leitura_parcial: int = 0
    editais_sem_registro_leitura: int = 0
    # Linhas do modelo na janela além da mais nova de cada edital (outra versão do prompt).
    reanalises_versao_nova: int = 0
    # Regravações da linha atual na mesma versão (`execucoes - 1`), desde que ela existe.
    reexecucoes_mesma_versao: int = 0
    versao_antiga: int = 0

    @property
    def custo_registrado_por_edital_usd(self) -> Decimal | None:
        if self.editais == 0:
            return None
        return (self.custo_registrado_usd / self.editais).quantize(Decimal("0.000001"))

    @property
    def taxa_sem_lastro(self) -> float | None:
        n = self.evidencias_numericas
        return None if n == 0 else self.sem_lastro / n

    @property
    def taxa_trechos_invalidos(self) -> float | None:
        return None if self.trechos == 0 else self.trechos_invalidos / self.trechos

    @property
    def cobertura_leitura(self) -> float | None:
        d = self.documentos_disponiveis
        return None if d == 0 else self.documentos_lidos / d

    @property
    def documentos_nao_lidos(self) -> int:
        return self.documentos_disponiveis - self.documentos_lidos


@dataclass
class Gasto:
    """Da view `gasto_llm`: todas as chamadas pagas, inclusive reanálise e inválidas."""

    custo_usd: Decimal = Decimal(0)
    chamadas: int = 0
    invalidas: int = 0


@dataclass
class Versoes:
    """Versões do prompt nas análises mais novas de todos os editais (sem janela)."""

    atual: str
    por_versao: dict[str, int] = field(default_factory=dict)
    antigos_por_fonte: dict[str, int] = field(default_factory=dict)

    @property
    def antigos(self) -> int:
        return sum(self.antigos_por_fonte.values())


@dataclass
class SaudeIA:
    modelo: str
    gerado_em: datetime
    # janela (dias) → fonte (ou `todas`) → métricas
    janelas: dict[int, dict[str, Metricas]]
    versoes: Versoes
    gasto_llm: dict[int, Gasto] = field(default_factory=dict)


@dataclass(frozen=True)
class AnaliseGravada:
    fonte: str
    id_na_fonte: str
    versao_prompt: str
    veredito: str
    incompleta: bool
    truncado: bool
    trechos: int
    trechos_invalidos: int
    achados_descartados: int
    custo_usd: Decimal
    exigencias: dict[str, Any]
    comparacao: dict[str, Any]
    criada_em: datetime
    documentos_lidos: int | None = None
    documentos_disponiveis: int | None = None
    execucoes: int = 1


def _sem_lastro(exigencias: dict[str, Any]) -> tuple[int, int]:
    total = sem = 0
    for campo in _VALORES:
        valor = exigencias.get(campo)
        if isinstance(valor, dict):
            total += 1
            sem += bool(valor.get("numero_sem_lastro"))
    for atestado in exigencias.get("atestados") or []:
        if isinstance(atestado, dict):
            total += 1
            sem += bool(atestado.get("quantidade_sem_lastro"))
    return total, sem


def _divergencias(exigencias: dict[str, Any]) -> dict[str, tuple[int, int]]:
    """Verificação cruzada da análise; JSON de versão antiga que não valida conta como nada
    (a saúde não pode cair por uma análise velha)."""
    try:
        return divergencia_por_campo([exigencias])
    except ValidationError:
        return {}


def _somar(m: Metricas, a: AnaliseGravada, linhas_na_janela: int, versao_atual: str) -> None:
    m.editais += 1
    m.custo_registrado_usd += a.custo_usd
    m.vereditos[a.veredito] = m.vereditos.get(a.veredito, 0) + 1
    m.incompletas += a.incompleta
    m.truncadas += a.truncado
    m.trechos += a.trechos
    m.trechos_invalidos += a.trechos_invalidos
    m.achados_descartados += a.achados_descartados
    total, sem = _sem_lastro(a.exigencias)
    m.evidencias_numericas += total
    m.sem_lastro += sem
    for item in a.comparacao.get("itens") or []:
        if not item.get("campo"):
            continue
        campo = m.por_campo.setdefault(str(item["campo"]), CampoVerificar())
        campo.itens += 1
        campo.verificar += item.get("situacao") == "verificar"
    for nome, (verificados, divergentes) in _divergencias(a.exigencias).items():
        cruzada = m.verificacao_por_campo.setdefault(nome, CampoVerificacao())
        cruzada.verificados += verificados
        cruzada.divergentes += divergentes
    if a.documentos_lidos is None or a.documentos_disponiveis is None:
        m.editais_sem_registro_leitura += 1
    else:
        m.documentos_lidos += a.documentos_lidos
        m.documentos_disponiveis += a.documentos_disponiveis
        m.editais_leitura_parcial += a.documentos_lidos < a.documentos_disponiveis
    m.reanalises_versao_nova += max(linhas_na_janela - 1, 0)
    m.reexecucoes_mesma_versao += max(a.execucoes - 1, 0)
    m.versao_antiga += a.versao_prompt != versao_atual


def calcular(
    ultimas: list[AnaliseGravada],
    versoes: Iterable[tuple[str, str, int]],
    linhas_por_janela: dict[int, Counter[tuple[str, str]]],
    agora: datetime,
    versao_atual: str,
    modelo: str,
    janelas: tuple[int, ...] = JANELAS,
) -> SaudeIA:
    """Parte pura. `ultimas` = a análise mais nova de cada edital (basta a maior janela);
    `versoes` = (versão, fonte, editais) sobre as mais novas de todos os editais."""
    resultado: dict[int, dict[str, Metricas]] = {}
    for dias in janelas:
        inicio = agora - timedelta(days=dias)
        por_fonte: dict[str, Metricas] = {TODAS: Metricas()}
        linhas = linhas_por_janela.get(dias, Counter())
        for a in ultimas:
            if a.criada_em < inicio:
                continue
            n = linhas.get((a.fonte, a.id_na_fonte), 1)
            for alvo in (TODAS, a.fonte):
                _somar(por_fonte.setdefault(alvo, Metricas()), a, n, versao_atual)
        resultado[dias] = por_fonte
    v = Versoes(atual=versao_atual)
    for versao, fonte, n in versoes:
        v.por_versao[versao] = v.por_versao.get(versao, 0) + n
        if versao != versao_atual:
            v.antigos_por_fonte[fonte] = v.antigos_por_fonte.get(fonte, 0) + n
    return SaudeIA(modelo=modelo, gerado_em=agora, janelas=resultado, versoes=v)


def _mais_novas(modelo: str) -> Any:
    """Subquery: a linha mais nova de cada edital do modelo (`ix_analise_edital_ultima`)."""
    a = AnaliseEdital
    return (
        select(a)
        .where(a.modelo == modelo)
        .ext(distinct_on(a.fonte, a.id_na_fonte))
        .order_by(a.fonte, a.id_na_fonte, a.criada_em.desc(), a.id.desc())
        .subquery()
    )


def _ultimas(sessao: Session, modelo: str, inicio: datetime) -> list[AnaliseGravada]:
    """Só as que caem na janela: o JSONB de fora dela não sai do banco."""
    u = _mais_novas(modelo).c
    consulta = select(
        u.fonte, u.id_na_fonte, u.versao_prompt, u.veredito, u.incompleta, u.truncado,
        u.trechos, u.trechos_invalidos, u.achados_descartados, u.custo_usd, u.exigencias,
        u.comparacao, u.criada_em, u.documentos_lidos, u.documentos_disponiveis, u.execucoes,
    ).where(u.criada_em >= inicio)  # fmt: skip
    return [AnaliseGravada(**linha._asdict()) for linha in sessao.execute(consulta).all()]


def _versoes(sessao: Session, modelo: str) -> list[tuple[str, str, int]]:
    u = _mais_novas(modelo).c
    linhas = sessao.execute(
        select(u.versao_prompt, u.fonte, func.count()).group_by(u.versao_prompt, u.fonte)
    ).all()
    return [(versao, fonte, int(n)) for versao, fonte, n in linhas]


def _linhas_na_janela(sessao: Session, inicio: datetime, modelo: str) -> Counter[tuple[str, str]]:
    a = AnaliseEdital
    linhas = sessao.execute(
        select(a.fonte, a.id_na_fonte, func.count())
        .where(a.modelo == modelo, a.criada_em >= inicio)
        .group_by(a.fonte, a.id_na_fonte)
        .having(func.count() > 1)
    ).all()
    return Counter({(fonte, id_na_fonte): n for fonte, id_na_fonte, n in linhas})


def _gasto_llm(sessao: Session, inicio: datetime) -> Gasto:
    """Filtra `criada_em` na view: o Postgres empurra o filtro para `ix_resposta_llm_criada_em`."""
    g = GASTO_LLM.c
    custo, chamadas, invalidas = sessao.execute(
        select(
            func.coalesce(func.sum(g.custo_usd), 0),
            func.count(),
            func.count().filter(g.invalida.is_(True)),
        ).where(g.criada_em >= inicio)
    ).one()
    return Gasto(Decimal(custo or 0), int(chamadas or 0), int(invalidas or 0))


def saude_da_ia(
    sessao: Session,
    agora: datetime,
    modelo: str,
    versao_atual: str,
    janelas: tuple[int, ...] = JANELAS,
) -> SaudeIA:
    """Lê o banco (`analise_edital` e a view `gasto_llm`) e calcula."""
    maior = agora - timedelta(days=max(janelas))
    saude = calcular(
        _ultimas(sessao, modelo, maior),
        _versoes(sessao, modelo),
        {d: _linhas_na_janela(sessao, agora - timedelta(days=d), modelo) for d in janelas},
        agora,
        versao_atual,
        modelo,
        janelas,
    )
    saude.gasto_llm = {d: _gasto_llm(sessao, agora - timedelta(days=d)) for d in janelas}
    return saude


def _pct(valor: float | None) -> str:
    return "-" if valor is None else f"{valor * 100:.0f}%"


def _usd(valor: Decimal | None) -> str:
    return "-" if valor is None else f"US$ {valor:.4f}"


def para_texto(saude: SaudeIA) -> str:
    """Tabela para o terminal: uma coluna por fonte, um bloco por janela."""
    linhas = [f"Saúde da IA: {saude.modelo} (só a análise mais nova de cada edital)"]
    for dias, por_fonte in saude.janelas.items():
        fontes = [TODAS, *sorted(f for f in por_fonte if f != TODAS)]
        cols = [por_fonte[f] for f in fontes]
        tabela: list[tuple[str, list[str]]] = [
            ("editais analisados", [str(m.editais) for m in cols]),
            ("custo registrado da análise atual", [_usd(m.custo_registrado_usd) for m in cols]),
            ("  por edital", [_usd(m.custo_registrado_por_edital_usd) for m in cols]),
            *((f"veredito {v}", [str(m.vereditos.get(v, 0)) for m in cols]) for v in VEREDITOS),
            ("incompletas", [str(m.incompletas) for m in cols]),
            ("truncadas", [str(m.truncadas) for m in cols]),
            ("trechos inválidos", [_pct(m.taxa_trechos_invalidos) for m in cols]),
            ("achados descartados", [str(m.achados_descartados) for m in cols]),
            ("números sem lastro", [_pct(m.taxa_sem_lastro) for m in cols]),
            (
                "documentos lidos",
                [f"{m.documentos_lidos}/{m.documentos_disponiveis}" for m in cols],
            ),
            ("cobertura de leitura", [_pct(m.cobertura_leitura) for m in cols]),
            ("editais com leitura parcial", [str(m.editais_leitura_parcial) for m in cols]),
            ("sem registro de leitura", [str(m.editais_sem_registro_leitura) for m in cols]),
            ("reanálises (versão nova)", [str(m.reanalises_versao_nova) for m in cols]),
            ("reexecuções (mesma versão)", [str(m.reexecucoes_mesma_versao) for m in cols]),
            ("em versão antiga do prompt", [str(m.versao_antiga) for m in cols]),
        ]
        campos = sorted({c for m in cols for c in m.por_campo})
        for campo in campos:
            valores = []
            for m in cols:
                c = m.por_campo.get(campo)
                valores.append("-" if c is None else f"{_pct(c.taxa)} de {c.itens}")
            tabela.append((f"verificar: {campo}", valores))
        for campo in sorted({c for m in cols for c in m.verificacao_por_campo}):
            valores = []
            for m in cols:
                cruzada = m.verificacao_por_campo.get(campo)
                valores.append(
                    "-" if cruzada is None else f"{_pct(cruzada.taxa)} de {cruzada.verificados}"
                )
            tabela.append((f"verificação cruzada diverge: {campo}", valores))
        largura = max(len(r) for r, _ in tabela)
        larguras = [max(len(f), *(len(v[i]) for _, v in tabela)) for i, f in enumerate(fontes)]
        linhas += ["", f"## Últimos {dias} dias (até agora, não dias de calendário)", ""]
        titulos = "  ".join(f.rjust(w) for f, w in zip(fontes, larguras, strict=True))
        linhas.append(" " * largura + "  " + titulos)
        for rotulo, valores in tabela:
            celulas = "  ".join(v.rjust(w) for v, w in zip(valores, larguras, strict=True))
            linhas.append(f"{rotulo.ljust(largura)}  {celulas}")
        gasto = saude.gasto_llm.get(dias)
        if gasto is not None:
            linhas.append(
                f"gasto no provedor (todas as chamadas): {_usd(gasto.custo_usd)} "
                f"em {gasto.chamadas} chamadas; cobradas e inutilizáveis: {gasto.invalidas}"
            )
    v = saude.versoes
    linhas += ["", f"## Versões do prompt, todos os editais (atual: {v.atual})", ""]
    for versao, n in sorted(v.por_versao.items(), key=lambda par: -par[1]):
        marca = " (atual)" if versao == v.atual else ""
        linhas.append(f"{versao}: {n} editais{marca}")
    antigos = ", ".join(f"{f} {n}" for f, n in sorted(v.antigos_por_fonte.items()))
    sufixo = f" ({antigos})" if antigos else ""
    linhas.append(f"editais ainda em versão antiga: {v.antigos}{sufixo}")
    return "\n".join(linhas) + "\n"
