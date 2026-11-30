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

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from radar.analise.modelos import VEREDITOS, AnaliseEdital, DocumentoEdital, RespostaLLM
from radar.analise.pipeline import ZIP_SEM_DOCUMENTO_UTIL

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


def documento_disponivel(status: str, erro: str | None) -> bool:
    """ZIP só com anexos que a análise não lê (memorial, planilha) não é documento a ler."""
    return not (status == "nao_pdf" and erro == ZIP_SEM_DOCUMENTO_UTIL)


def cobertura_de_leitura(documentos: Iterable[tuple[str, str | None]]) -> tuple[int, int]:
    """(lidos, disponíveis) de pares (status, erro): lido = `extraido`."""
    lidos = disponiveis = 0
    for status, erro in documentos:
        if documento_disponivel(status, erro):
            disponiveis += 1
            lidos += status == "extraido"
    return lidos, disponiveis


@dataclass
class CampoVerificar:
    itens: int = 0
    verificar: int = 0

    @property
    def taxa(self) -> float | None:
        return None if self.itens == 0 else self.verificar / self.itens


@dataclass
class Metricas:
    """Uma janela × uma fonte (ou `todas`)."""

    editais: int = 0
    custo_usd: Decimal = Decimal(0)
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
    documentos_disponiveis: int = 0
    documentos_lidos: int = 0
    documentos_por_status: dict[str, int] = field(default_factory=dict)
    editais_leitura_parcial: int = 0
    # Linhas de análise do modelo na janela além da mais nova de cada edital (outra versão do
    # prompt): o edital foi analisado de novo.
    reanalises: int = 0

    @property
    def custo_por_edital_usd(self) -> Decimal | None:
        if self.editais == 0:
            return None
        return (self.custo_usd / self.editais).quantize(Decimal("0.000001"))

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
    def documentos_com_falha(self) -> int:
        return self.documentos_por_status.get("falha", 0)


@dataclass
class Versoes:
    """Versões do prompt nas análises mais novas (todas, sem janela)."""

    atual: str
    por_versao: dict[str, int] = field(default_factory=dict)
    # Editais cuja análise mais nova não é da versão atual, por fonte.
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
    # De `resposta_llm` (todas as chamadas, inclusive de reanálise e resposta inutilizável).
    # None quando não lido (a API não tem grant nessa tabela).
    gasto_llm_usd: dict[int, Decimal] | None = None
    respostas_invalidas: dict[int, int] | None = None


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


def _somar(
    m: Metricas,
    a: AnaliseGravada,
    documentos: list[tuple[str, str | None]],
    linhas_na_janela: int,
) -> None:
    m.editais += 1
    m.custo_usd += a.custo_usd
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
        campo = m.por_campo.setdefault(str(item.get("campo")), CampoVerificar())
        campo.itens += 1
        campo.verificar += item.get("situacao") == "verificar"
    lidos, disponiveis = cobertura_de_leitura(documentos)
    m.documentos_lidos += lidos
    m.documentos_disponiveis += disponiveis
    m.editais_leitura_parcial += lidos < disponiveis
    for status, _ in documentos:
        m.documentos_por_status[status] = m.documentos_por_status.get(status, 0) + 1
    m.reanalises += max(linhas_na_janela - 1, 0)


def calcular(
    ultimas: list[AnaliseGravada],
    documentos: dict[tuple[str, str], list[tuple[str, str | None]]],
    linhas_por_janela: dict[int, Counter[tuple[str, str]]],
    agora: datetime,
    versao_atual: str,
    modelo: str,
    janelas: tuple[int, ...] = JANELAS,
) -> SaudeIA:
    """Parte pura: `ultimas` = a análise mais nova de cada edital (todas as datas)."""
    resultado: dict[int, dict[str, Metricas]] = {}
    for dias in janelas:
        inicio = agora - timedelta(days=dias)
        por_fonte: dict[str, Metricas] = {TODAS: Metricas()}
        linhas = linhas_por_janela.get(dias, Counter())
        for a in ultimas:
            if a.criada_em < inicio:
                continue
            chave = (a.fonte, a.id_na_fonte)
            docs = documentos.get(chave, [])
            for alvo in (TODAS, a.fonte):
                _somar(por_fonte.setdefault(alvo, Metricas()), a, docs, linhas.get(chave, 1))
        resultado[dias] = por_fonte
    versoes = Versoes(atual=versao_atual)
    for a in ultimas:
        versoes.por_versao[a.versao_prompt] = versoes.por_versao.get(a.versao_prompt, 0) + 1
        if a.versao_prompt != versao_atual:
            versoes.antigos_por_fonte[a.fonte] = versoes.antigos_por_fonte.get(a.fonte, 0) + 1
    return SaudeIA(modelo=modelo, gerado_em=agora, janelas=resultado, versoes=versoes)


def _ultimas(sessao: Session, modelo: str) -> list[AnaliseGravada]:
    a = AnaliseEdital
    consulta = (
        select(
            a.fonte, a.id_na_fonte, a.versao_prompt, a.veredito, a.incompleta, a.truncado,
            a.trechos, a.trechos_invalidos, a.achados_descartados, a.custo_usd, a.exigencias,
            a.comparacao, a.criada_em,
        )
        .where(a.modelo == modelo)
        .ext(distinct_on(a.fonte, a.id_na_fonte))
        .order_by(a.fonte, a.id_na_fonte, a.criada_em.desc(), a.id.desc())
    )  # fmt: skip
    return [AnaliseGravada(**linha._asdict()) for linha in sessao.execute(consulta).all()]


def _documentos(
    sessao: Session, inicio: datetime, modelo: str
) -> dict[tuple[str, str], list[tuple[str, str | None]]]:
    """Documentos dos editais com alguma análise do modelo desde `inicio`."""
    com_analise = (
        select(AnaliseEdital.fonte, AnaliseEdital.id_na_fonte)
        .where(AnaliseEdital.modelo == modelo, AnaliseEdital.criada_em >= inicio)
        .distinct()
        .subquery()
    )
    d = DocumentoEdital
    linhas = list(
        sessao.execute(
            select(d.fonte, d.id_na_fonte, d.status, d.erro).join(
                com_analise,
                (com_analise.c.fonte == d.fonte) & (com_analise.c.id_na_fonte == d.id_na_fonte),
            )
        ).all()
    )
    resultado: dict[tuple[str, str], list[tuple[str, str | None]]] = {}
    for fonte, id_na_fonte, status, erro in linhas:
        resultado.setdefault((fonte, id_na_fonte), []).append((status, erro))
    return resultado


def _linhas_na_janela(sessao: Session, inicio: datetime, modelo: str) -> Counter[tuple[str, str]]:
    a = AnaliseEdital
    linhas = sessao.execute(
        select(a.fonte, a.id_na_fonte, func.count())
        .where(a.modelo == modelo, a.criada_em >= inicio)
        .group_by(a.fonte, a.id_na_fonte)
    ).all()
    return Counter({(fonte, id_na_fonte): n for fonte, id_na_fonte, n in linhas})


def _gasto_llm(sessao: Session, inicio: datetime) -> tuple[Decimal, int]:
    total, invalidas = sessao.execute(
        select(
            func.coalesce(func.sum(RespostaLLM.custo_usd), 0),
            func.count().filter(RespostaLLM.invalida.is_(True)),
        ).where(RespostaLLM.criada_em >= inicio)
    ).one()
    return Decimal(total or 0), int(invalidas or 0)


def saude_da_ia(
    sessao: Session,
    agora: datetime,
    modelo: str,
    versao_atual: str,
    janelas: tuple[int, ...] = JANELAS,
    ler_respostas_llm: bool = True,
) -> SaudeIA:
    """Lê o banco e calcula. `ler_respostas_llm=False` na API (sem grant em `resposta_llm`)."""
    maior = agora - timedelta(days=max(janelas))
    saude = calcular(
        _ultimas(sessao, modelo),
        _documentos(sessao, maior, modelo),
        {d: _linhas_na_janela(sessao, agora - timedelta(days=d), modelo) for d in janelas},
        agora,
        versao_atual,
        modelo,
        janelas,
    )
    if ler_respostas_llm:
        gastos = {d: _gasto_llm(sessao, agora - timedelta(days=d)) for d in janelas}
        saude.gasto_llm_usd = {d: g for d, (g, _) in gastos.items()}
        saude.respostas_invalidas = {d: n for d, (_, n) in gastos.items()}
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
            ("custo total", [_usd(m.custo_usd) for m in cols]),
            ("custo por edital", [_usd(m.custo_por_edital_usd) for m in cols]),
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
            ("documentos com falha", [str(m.documentos_com_falha) for m in cols]),
            ("reanálises", [str(m.reanalises) for m in cols]),
        ]
        campos = sorted({c for m in cols for c in m.por_campo})
        for campo in campos:
            valores = []
            for m in cols:
                c = m.por_campo.get(campo)
                valores.append("-" if c is None else f"{_pct(c.taxa)} de {c.itens}")
            tabela.append((f"verificar: {campo}", valores))
        largura = max(len(r) for r, _ in tabela)
        larguras = [max(len(f), *(len(v[i]) for _, v in tabela)) for i, f in enumerate(fontes)]
        linhas += ["", f"## Últimos {dias} dias", ""]
        titulos = "  ".join(f.rjust(w) for f, w in zip(fontes, larguras, strict=True))
        cabecalho = " " * largura + "  " + titulos
        linhas.append(cabecalho)
        for rotulo, valores in tabela:
            celulas = "  ".join(v.rjust(w) for v, w in zip(valores, larguras, strict=True))
            linhas.append(f"{rotulo.ljust(largura)}  {celulas}")
        if saude.gasto_llm_usd is not None and saude.respostas_invalidas is not None:
            linhas.append(
                f"gasto no provedor (todas as chamadas): {_usd(saude.gasto_llm_usd[dias])}; "
                f"respostas cobradas e inutilizáveis: {saude.respostas_invalidas[dias]}"
            )
    v = saude.versoes
    linhas += ["", f"## Versões do prompt (atual: {v.atual})", ""]
    for versao, n in sorted(v.por_versao.items(), key=lambda par: -par[1]):
        marca = " (atual)" if versao == v.atual else ""
        linhas.append(f"{versao}: {n} editais{marca}")
    antigos = ", ".join(f"{f} {n}" for f, n in sorted(v.antigos_por_fonte.items()))
    sufixo = f" ({antigos})" if antigos else ""
    linhas.append(f"editais ainda em versão antiga: {v.antigos}{sufixo}")
    return "\n".join(linhas) + "\n"
