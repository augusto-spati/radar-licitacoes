"""Histórico do órgão de um edital: contagens, últimas contratações, vencedores e régua.

Recorte: editais do PNCP que casam alguma linha do filtro, com resumo em `resultado_busca` e
encerramento nos últimos 24 meses, mais os casos de fora do PNCP em `resultado_externo`
(processos da Compesa no TCE-PE, com sessão de abertura nos últimos 24 meses e alguma linha).
Os dois viram uma subconsulta só (`_casos`), com as mesmas colunas. Contagens, últimas e
vencedores ficam no mesmo CNPJ do órgão; a régua usa todos os órgãos. Um edital de retrato
(Sanepar, Compesa) usa o próprio `orgao_cnpj`: enxerga os pregões que o órgão publica no PNCP e
os processos dele no TCE-PE.
"""

import re
import statistics
import tomllib
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import cache
from importlib import resources
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import (
    ColumnElement,
    Subquery,
    Text,
    and_,
    any_,
    case,
    false,
    func,
    literal,
    null,
    or_,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import ARRAY, array
from sqlalchemy.orm import Session

from radar.comum.desconto import DESCONTO_MAXIMO, DESCONTO_MINIMO
from radar.editais.externos import (
    FONTE_TCEPE,
    ROTULOS_FONTE,
    OrigemHistorico,
    numero_licitacao,
)
from radar.editais.filtro import (
    Criterios,
    EditalDetalhe,
    _casamentos,
    bruto_do_edital,
    id_publico,
    obter_edital,
)
from radar.editais.fornecedor import (
    PESSOA_FISICA,
    chave_fornecedor,
    cnpj,
    nome_exibido,
    nome_normalizado,
)
from radar.editais.modelos import Edital, Fonte, ResultadoBusca, ResultadoExterno, ResultadoItem

FUSO = ZoneInfo("America/Sao_Paulo")
MESES_RECORTE = 24
ULTIMAS = 10
TOP_VENCEDORES = 5
MINIMO_CASOS = 5
# Regime de licitação do órgão (ver `regime_do_orgao`). Sem lista de CNPJ: estatais de
# saneamento pela fonte ou pela sigla (lista explícita em `estatais.toml`), sociedades pelo
# nome; administração direta e autarquias pelo nome; o resto, `nao_identificado`.
type Regime = Literal["lei_13303", "lei_14133", "nao_identificado"]
# "... S.A.", "... S/A", "... SA" no fim do nome; "Companhia de Saneamento/Água/Esgoto";
# empresa pública ("EMPRESA MUNICIPAL DE ...").
_NOME_13303 = re.compile(
    r"\bS\s*[./]?\s*A\.?\s*$"
    r"|\bCOMPANHIA\s+(?:\w+\s+)?DE\s+(?:SANEAMENTO|[ÁA]GUAS?|ESGOTOS?)\b"
    r"|^\s*EMPRESA\b"
    # Os mesmos nomes do catálogo de pontos contestáveis (`regimes`), para os dois cálculos
    # não divergirem: NOVACAP (empresa pública do DF) e companhias de habitação e de
    # urbanização (sociedades de economia mista).
    r"|\b(?:NOVACAP|COHAB|CDHU)\b|\bURBANIZADORA\s+DA\s+NOVA\s+CAPITAL\b"
    r"|\b(?:COMPANHIA|CIA\.?)\s+(?:\w+\s+){0,2}?(?:D[EOA]\s+)?"
    r"(?:HABITA[ÇC][ÃA]O|URBANIZA[ÇC][ÃA]O)\b"
    r"|\b(?:COMPANHIA|CIA\.?)\s+URBANIZADORA\b",
    re.IGNORECASE,
)
# Administração direta, autarquias e fundações (Lei 14.133).
_NOME_14133 = re.compile(
    r"\b(?:MUNIC[ÍI]PIO|PREFEITURA|C[ÂA]MARA|SECRETARIA|ESTADO\s+D[EOA]|GOVERNO|MINIST[ÉE]RIO"
    r"|SERVI[ÇC]O\s+AUT[ÔO]NOMO|SAAE|SAE|SEMAE|AUTARQUIA|DEPARTAMENTO|FUNDO|FUNDA[ÇC][ÃA]O"
    r"|INSTITUTO|UNIVERSIDADE|AG[ÊE]NCIA|CONS[ÓO]RCIO|TRIBUNAL|COMANDO|POL[ÍI]CIA"
    # "Serviço de Água e Esgoto de Pirassununga" (SAEP): autarquia sem "autônomo" no nome.
    r"|SERVI[ÇC]O\s+(?:\w+\s+)?DE\s+[ÁA]GUAS?\s+E\s+ESGOTOS?|SAEP)\b",
    re.IGNORECASE,
)
# 14.133 art. 59 § 4º (obras e engenharia, presunção relativa); 13.303 art. 56 § 3º: 70% do
# menor entre o orçamento e a média das propostas acima de 50% dele (teto do piso).
LIMITE_14133 = Decimal("0.75")
LIMITE_13303 = Decimal("0.70")
UM_MILHAO = Decimal(1_000_000)
CINCO_MILHOES = Decimal(5_000_000)
_QUATRO_CASAS = Decimal("0.0001")
# Dossiê de concorrência: "parecida" é o estimado a ±50% do deste edital.
FAIXA_PARECIDA = Decimal("0.5")
MINIMO_AMOSTRAS = 3
MINIMO_DESCONTOS = 3  # mediana de desconto de um fornecedor
MINIMO_CONCENTRACAO = 5  # vitórias de empresa para mostrar participação e HHI
TOP_CONCORRENTES = 5


@dataclass(frozen=True)
class ContratacaoPassada:
    id_publico: str
    objeto: str
    data: datetime | None
    situacao: str
    valor_estimado: Decimal | None
    valor_homologado: Decimal | None
    desconto: Decimal | None
    parcial: bool
    vencedor_nome: str | None
    vencedor_porte: str | None
    origem: OrigemHistorico = "PNCP"  # de onde veio o resultado (ROTULOS_FONTE)


@dataclass(frozen=True)
class Vencedor:
    nome: str
    porte: str | None
    vitorias: int
    desconto_mediano: Decimal | None  # nulo com menos de 3 descontos
    descontos: int = 0  # quantos descontos entram na mediana


@dataclass(frozen=True)
class Regua:
    linha: str | None
    uf: str | None
    faixa: str | None
    casos: int
    p25: Decimal | None
    mediana: Decimal | None
    p75: Decimal | None
    poucos_casos: bool


@dataclass(frozen=True)
class ContratoVencido:
    """Uma contratação ganha: a última de um concorrente ou a do incumbente.

    `data` é a do resultado (sem ela, o encerramento); `valor_homologado`, o total homologado.
    """

    id_publico: str
    orgao_nome: str
    data: datetime | None
    valor_homologado: Decimal | None
    desconto: Decimal | None
    origem: OrigemHistorico


@dataclass(frozen=True)
class Concorrente:
    nome: str
    porte: str | None
    vitorias: int
    desconto_mediano: Decimal | None  # nulo com menos de 3 descontos
    descontos: int
    ultimo: ContratoVencido


@dataclass(frozen=True)
class Incumbente:
    """Último vencedor do órgão numa linha do edital, de qualquer valor (`na_faixa` diz se o
    estimado daquela contratação cabe nos ±50% deste; nulo sem faixa)."""

    nome: str
    porte: str | None
    contrato: ContratoVencido
    na_faixa: bool | None


@dataclass(frozen=True)
class Concentracao:
    """Vitórias de empresas no órgão (todas as linhas; pessoa física à parte): os maiores (mais
    de um no empate), a participação deles e o HHI (0 a 1). Com menos de 5, só a contagem."""

    amostras: int
    pessoas_fisicas: int
    maiores: list[str]
    maior_participacao: Decimal | None
    hhi: Decimal | None
    poucas_amostras: bool


@dataclass(frozen=True)
class Concorrencia:
    """Dossiê de concorrência: quem ganha serviço parecido, na mesma UF e faixa de valor.

    `amostras` são as contratações com vencedor, `pessoas_fisicas` as de pessoa física (que não
    se listam); `poucas_amostras` vale para as de empresa, que formam a lista.
    """

    linhas: list[str]
    uf: str | None
    valor_minimo: Decimal | None
    valor_maximo: Decimal | None
    amostras: int
    pessoas_fisicas: int
    poucas_amostras: bool
    concorrentes: list[Concorrente]
    incumbente: Incumbente | None
    concentracao: Concentracao


@dataclass(frozen=True)
class HistoricoOrgao:
    orgao_cnpj: str | None
    orgao_nome: str
    contagens: dict[str, int]
    total: int
    ultimas: list[ContratacaoPassada]
    vencedores: list[Vencedor]
    reguas: list[Regua]
    regime: Regime
    limite_inexequivel: Decimal
    concorrencia: Concorrencia | None = None


@cache
def _estatais() -> tuple[frozenset[str], re.Pattern[str]]:
    """Fontes e siglas de `estatais.toml`; a sigla casa como palavra inteira no nome."""
    dados = tomllib.loads(
        resources.files("radar.editais").joinpath("estatais.toml").read_text(encoding="utf-8")
    )
    siglas = "|".join(re.escape(s) for s in dados["siglas"])
    return (
        frozenset(dados["fontes"]),
        re.compile(rf"(?<![A-Z0-9])(?:{siglas})(?![A-Z0-9])", re.IGNORECASE),
    )


def regime_do_orgao(fonte: str, orgao_nome: str | None) -> Regime:
    """Regime de licitação do órgão, na ordem:

    1. `lei_13303`: fonte de estatal, sigla da lista, nome de sociedade ("S.A." no fim,
       "Companhia de Saneamento") ou de empresa pública ("EMPRESA ...");
    2. `lei_14133`: administração direta, autarquia ou fundação pelo nome;
    3. `nao_identificado`: o resto (a tela mostra as duas regras).
    """
    fontes, siglas = _estatais()
    nome = orgao_nome or ""
    if fonte in fontes or siglas.search(nome) or _NOME_13303.search(nome):
        return "lei_13303"
    if _NOME_14133.search(nome):
        return "lei_14133"
    return "nao_identificado"


def limite_inexequivel(regime: Regime) -> Decimal:
    """0,70 (teto do piso da 13.303) só na estatal; 0,75 (14.133) no resto, o mais conservador."""
    return LIMITE_13303 if regime == "lei_13303" else LIMITE_14133


def faixa_de_valor(valor: Decimal | None) -> str | None:
    """`ate_1m` (≤ 1 mi), `1m_a_5m` (≤ 5 mi), `acima_5m`; None sem valor ou com valor ≤ 0."""
    if valor is None or valor <= 0:
        return None
    if valor <= UM_MILHAO:
        return "ate_1m"
    if valor <= CINCO_MILHOES:
        return "1m_a_5m"
    return "acima_5m"


def _faixa_sql(valor: Any) -> ColumnElement[Any]:
    return case(
        (valor <= 0, None),
        (valor <= UM_MILHAO, "ate_1m"),
        (valor <= CINCO_MILHOES, "1m_a_5m"),
        (valor > CINCO_MILHOES, "acima_5m"),
        else_=None,
    )


def _meses_atras(data: datetime, meses: int) -> datetime:
    total = data.year * 12 + data.month - 1 - meses
    ano, mes = divmod(total, 12)
    for dia in (data.day, 30, 29, 28):
        try:
            return data.replace(year=ano, month=mes + 1, day=dia)
        except ValueError:
            continue
    raise AssertionError("inalcançável")


def _juncao() -> ColumnElement[bool]:
    return and_(
        ResultadoBusca.fonte == Edital.fonte, ResultadoBusca.id_na_fonte == Edital.id_na_fonte
    )


def _referencia_pncp() -> ColumnElement[Any]:
    """Data do resultado mais recente da contratação; sem ela, o encerramento."""
    data_resultado = (
        select(func.max(ResultadoItem.data_resultado))
        .where(
            ResultadoItem.fonte == Edital.fonte,
            ResultadoItem.id_na_fonte == Edital.id_na_fonte,
        )
        .correlate(Edital)
        .scalar_subquery()
    )
    # O encerramento é hora de Brasília sem fuso; vira timestamptz para comparar.
    return func.coalesce(data_resultado, func.timezone(FUSO.key, Edital.data_encerramento_proposta))


def _homologado_total_pncp() -> ColumnElement[Any]:
    """Σ homologado dos itens homologados (com os sigilosos e os sem estimado): o valor do
    contrato, e não o "considerado" que só dá o desconto."""
    return (
        select(func.sum(ResultadoItem.valor_total_homologado))
        .where(
            ResultadoItem.fonte == Edital.fonte,
            ResultadoItem.id_na_fonte == Edital.id_na_fonte,
            ResultadoItem.situacao == "homologado",
        )
        .correlate(Edital)
        .scalar_subquery()
    )


# Desconto plausível: `radar.comum.desconto` (a regra do TCE-PE vale para o PNCP).


def _plausivel(desconto: Any) -> ColumnElement[Any]:
    """O desconto, ou nulo fora da faixa plausível (resultado gravado antes da regra)."""
    return case(
        (desconto.between(DESCONTO_MINIMO, DESCONTO_MAXIMO), desconto),
        else_=null(),
    )


def _numero_pncp() -> ColumnElement[Any]:
    """ "90034/2025" do `numeroCompra`/`anoCompra` do PNCP, no formato do `numero` externo."""
    numero = func.ltrim(Edital.bruto["numeroCompra"].astext, "0")
    return numero.concat("/").concat(Edital.bruto["anoCompra"].astext)


def _casos(criterios: Criterios, agora: datetime) -> Subquery:
    """Casos do PNCP (edital + resumo) e de fora dele, dos últimos 24 meses, com alguma linha.

    Colunas: fonte, id_na_fonte, orgao_cnpj, orgao_nome, uf, objeto, data, valor_edital (o
    estimado do edital, que dá a faixa), referencia (ordem das últimas), numero (só os
    externos), o resumo (situacao, desconto, estimado e homologado considerados, vencedor),
    homologado_total (o valor do contrato) e um `linha_<i>` booleano por linha do filtro, na
    ordem de `criterios.linhas`.

    Desconto fora da faixa plausível vira nulo. Um caso externo com o mesmo órgão e número/ano
    de licitação de um caso do PNCP fica de fora (o PNCP vale; não conta duas vezes).
    """
    agora_brasilia = agora.astimezone(FUSO).replace(tzinfo=None)
    inicio = _meses_atras(agora_brasilia, MESES_RECORTE)
    casamentos = _casamentos(criterios)
    nomes = list(criterios.linhas)
    pncp = (
        select(
            Edital.fonte.label("fonte"),
            Edital.id_na_fonte.label("id_na_fonte"),
            Edital.orgao_cnpj.label("orgao_cnpj"),
            Edital.orgao_nome.label("orgao_nome"),
            Edital.uf.label("uf"),
            Edital.objeto.label("objeto"),
            Edital.data_encerramento_proposta.label("data"),
            Edital.valor_estimado.label("valor_edital"),
            _referencia_pncp().label("referencia"),
            null().cast(Text).label("numero"),
            ResultadoBusca.situacao.label("situacao"),
            _plausivel(ResultadoBusca.desconto).label("desconto"),
            ResultadoBusca.valor_estimado_considerado.label("estimado_considerado"),
            ResultadoBusca.valor_homologado_considerado.label("homologado_considerado"),
            ResultadoBusca.vencedor_ni.label("vencedor_ni"),
            ResultadoBusca.vencedor_nome.label("vencedor_nome"),
            ResultadoBusca.vencedor_porte.label("vencedor_porte"),
            _homologado_total_pncp().label("homologado_total"),
            *(c.label(f"linha_{i}") for i, c in enumerate(casamentos)),
        )
        .join(ResultadoBusca, _juncao())
        .where(
            Edital.fonte == Fonte.pncp.value,
            or_(*casamentos) if casamentos else false(),
            Edital.data_encerramento_proposta > inicio,
        )
    )
    externo = ResultadoExterno
    # As linhas do caso externo foram decididas na gravação; vale só o que ainda é linha.
    tem_linha = (
        externo.linhas.op("&&")(array(nomes, type_=Text).cast(ARRAY(Text))) if nomes else false()
    )
    externos = select(
        externo.fonte.label("fonte"),
        externo.id_na_fonte.label("id_na_fonte"),
        externo.orgao_cnpj.label("orgao_cnpj"),
        externo.orgao_nome.label("orgao_nome"),
        externo.uf.label("uf"),
        externo.objeto.label("objeto"),
        externo.data.label("data"),
        externo.valor_estimado.label("valor_edital"),
        func.coalesce(externo.data_resultado, func.timezone(FUSO.key, externo.data)).label(
            "referencia"
        ),
        externo.numero.label("numero"),
        externo.situacao.label("situacao"),
        _plausivel(externo.desconto).label("desconto"),
        externo.valor_estimado.label("estimado_considerado"),
        externo.valor_homologado.label("homologado_considerado"),
        externo.vencedor_ni.label("vencedor_ni"),
        externo.vencedor_nome.label("vencedor_nome"),
        externo.vencedor_porte.label("vencedor_porte"),
        externo.valor_homologado.label("homologado_total"),
        *(
            (literal(nome, Text) == any_(externo.linhas)).label(f"linha_{i}")
            for i, nome in enumerate(nomes)
        ),
    ).where(externo.data > inicio, tem_linha, ~_no_pncp(externo))
    return union_all(pncp, externos).subquery("caso")


def _no_pncp(externo: type[ResultadoExterno]) -> ColumnElement[bool]:
    """O mesmo processo (órgão, número/ano da licitação) já tem resultado no PNCP."""
    return (
        select(literal(1))
        .select_from(Edital)
        .join(ResultadoBusca, _juncao())
        .where(
            Edital.fonte == Fonte.pncp.value,
            Edital.orgao_cnpj == externo.orgao_cnpj,
            externo.numero.is_not(None),
            _numero_pncp() == externo.numero,
        )
        .exists()
    )


def _ordem(casos: Subquery) -> list[Any]:
    return [casos.c.referencia.desc().nulls_last(), casos.c.id_na_fonte.desc()]


def _contagens(
    sessao: Session, casos: Subquery, filtro: list[ColumnElement[bool]]
) -> dict[str, int]:
    consulta = (
        select(casos.c.situacao, func.count())
        .where(*filtro)
        .group_by(casos.c.situacao)
        .order_by(casos.c.situacao)
    )
    return {situacao: int(n) for situacao, n in sessao.execute(consulta)}


def _positivo(valor: Decimal | None) -> Decimal | None:
    """Estimado ≤ 0 é "sem estimado" (a tela trata nulo)."""
    return valor if valor is not None and valor > 0 else None


def _ultimas(
    sessao: Session, casos: Subquery, filtro: list[ColumnElement[bool]]
) -> list[ContratacaoPassada]:
    consulta = select(casos).where(*filtro).order_by(*_ordem(casos)).limit(ULTIMAS)
    return [
        ContratacaoPassada(
            id_publico=id_publico(linha.fonte, linha.id_na_fonte),
            objeto=linha.objeto,
            data=linha.data,
            situacao=linha.situacao,
            # O par considerado é o que dá o desconto; sem ele, o estimado do edital.
            valor_estimado=_positivo(
                linha.estimado_considerado
                if linha.estimado_considerado is not None
                else linha.valor_edital
            ),
            valor_homologado=linha.homologado_considerado,
            desconto=linha.desconto,
            parcial=linha.situacao == "parcial",
            vencedor_nome=nome_exibido(linha.vencedor_ni, linha.vencedor_nome),
            vencedor_porte=linha.vencedor_porte,
            origem=ROTULOS_FONTE[linha.fonte],
        )
        for linha in sessao.execute(consulta)
    ]


def _mediana(valores: list[Decimal]) -> Decimal | None:
    if not valores:
        return None
    return Decimal(statistics.median(valores)).quantize(_QUATRO_CASAS)


def _mediana_minima(valores: list[Decimal]) -> Decimal | None:
    """Mediana só com pelo menos 3 descontos (com 1 ou 2, ela é o próprio caso)."""
    return _mediana(valores) if len(valores) >= MINIMO_DESCONTOS else None


def _pessoa_fisica(linha: Any) -> bool:
    return nome_exibido(linha.vencedor_ni, linha.vencedor_nome) == PESSOA_FISICA


def _grupos(linhas: list[Any]) -> list[dict[str, Any]]:
    """Agrupa as vitórias por fornecedor, na ordem em que aparecem (a mais recente primeiro).

    Empresa: pelo CNPJ raiz (matriz e filiais juntas); sem CNPJ, pelo nome normalizado, que se
    junta ao CNPJ raiz de mesmo nome (o TCE-PE às vezes não traz o CNPJ que o PNCP traz) só
    quando o nome é de uma raiz só; nome de duas raízes fica no grupo do nome (não há como
    saber de qual das duas é a vitória).
    Pessoa física: uma por contratação (não há como saber se é a mesma), sem nome.
    `parcial` conta vitória, mas o desconto provisório não entra na mediana (regra da régua).
    """
    raizes_do_nome: dict[str, set[str]] = {}
    for linha in linhas:
        if not _pessoa_fisica(linha) and (documento := cnpj(linha.vencedor_ni)) is not None:
            raizes_do_nome.setdefault(nome_normalizado(linha.vencedor_nome), set()).add(
                documento[:8]
            )
    grupos: dict[tuple[str, str], dict[str, Any]] = {}
    for linha in linhas:
        pessoa_fisica = _pessoa_fisica(linha)
        if pessoa_fisica:
            chave = ("pf", id_publico(linha.fonte, linha.id_na_fonte))
        else:
            chave = chave_fornecedor(linha.vencedor_ni, linha.vencedor_nome)
            raizes = raizes_do_nome.get(chave[1], set()) if chave[0] == "nome" else set()
            if len(raizes) == 1:
                chave = ("raiz", next(iter(raizes)))
        grupo = grupos.setdefault(
            chave,
            {
                "nome": nome_exibido(linha.vencedor_ni, linha.vencedor_nome),
                "porte": None if pessoa_fisica else linha.vencedor_porte,
                "pessoa_fisica": pessoa_fisica,
                "vitorias": 0,
                "soma": Decimal(0),
                "descontos": [],
                "primeira": linha,
                "nome_do_cnpj": False,
            },
        )
        if not grupo["nome_do_cnpj"] and not pessoa_fisica and cnpj(linha.vencedor_ni):
            # O nome do registro com CNPJ (o mais recente deles) vale mais que o digitado.
            grupo["nome"] = nome_exibido(linha.vencedor_ni, linha.vencedor_nome)
            grupo["nome_do_cnpj"] = True
        grupo["vitorias"] += 1
        grupo["soma"] += linha.homologado_considerado or Decimal(0)
        if grupo["porte"] is None and not pessoa_fisica:
            grupo["porte"] = linha.vencedor_porte  # o TCE-PE não tem porte; o PNCP pode ter
        if linha.situacao == "homologada" and linha.desconto is not None:
            grupo["descontos"].append(linha.desconto)
    return list(grupos.values())


def _vencedores(
    sessao: Session, casos: Subquery, filtro: list[ColumnElement[bool]]
) -> list[Vencedor]:
    """Uma vitória por contratação (o vencedor do resumo), agrupada por `_grupos`.

    Pessoa física conta à parte e sem nome. O mesmo CNPJ no PNCP e no TCE-PE soma as vitórias.
    """
    consulta = (
        select(
            casos.c.fonte,
            casos.c.id_na_fonte,
            casos.c.vencedor_ni,
            casos.c.vencedor_nome,
            casos.c.vencedor_porte,
            casos.c.homologado_considerado,
            casos.c.desconto,
            casos.c.situacao,
        )
        .where(*filtro)
        .where(casos.c.vencedor_nome.is_not(None))
        .order_by(*_ordem(casos))
    )
    grupos = _grupos(list(sessao.execute(consulta)))
    ordenados = sorted(grupos, key=lambda g: (-g["vitorias"], -g["soma"]))
    return [
        Vencedor(
            g["nome"],
            g["porte"],
            g["vitorias"],
            _mediana_minima(g["descontos"]),
            len(g["descontos"]),
        )
        for g in ordenados[:TOP_VENCEDORES]
    ]


def _quartis(valores: list[Decimal]) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    if not valores:
        return None, None, None
    p25, mediana, p75 = (
        Decimal(v).quantize(_QUATRO_CASAS)
        for v in statistics.quantiles(valores, n=4, method="inclusive")
    )
    return p25, mediana, p75


def _proprios(
    sessao: Session, casos: Subquery, fonte: str, id_na_fonte: str, orgao_cnpj: str | None
) -> list[ColumnElement[bool]]:
    """Casos que são o próprio edital: ele mesmo e, para um edital do portal da Compesa, o
    processo do TCE-PE do mesmo órgão com o mesmo número de licitação ("LC 213/2026 CEL-1" ↔
    `numeroModalidade` 213 de 2026)."""
    proprios = [and_(casos.c.fonte == fonte, casos.c.id_na_fonte == id_na_fonte)]
    if fonte == Fonte.compesa.value and orgao_cnpj:
        bruto = bruto_do_edital(sessao, fonte, id_na_fonte) or {}
        numero = numero_licitacao(bruto.get("numero"))
        if numero is not None:
            proprios.append(
                and_(
                    casos.c.fonte == FONTE_TCEPE,
                    casos.c.orgao_cnpj == orgao_cnpj,
                    casos.c.numero == numero,
                )
            )
    return proprios


def _regua(
    sessao: Session,
    casos: Subquery,
    criterios: Criterios,
    proprios: list[ColumnElement[bool]],
    linha: str | None,
    uf: str | None,
    faixa: str | None,
) -> Regua:
    condicoes = [
        casos.c.situacao == "homologada",
        casos.c.desconto.is_not(None),
        # O próprio edital não mede a si mesmo.
        # coalesce: com `numero` nulo a comparação é NULL, e NOT NULL tiraria o caso.
        *(~func.coalesce(proprio, false()) for proprio in proprios),
    ]
    if linha is not None:
        condicoes.append(casos.c[f"linha_{list(criterios.linhas).index(linha)}"])
    if uf is not None:
        condicoes.append(casos.c.uf == uf)
    if faixa is not None:
        condicoes.append(_faixa_sql(casos.c.valor_edital) == faixa)
    consulta = select(casos.c.desconto).where(*condicoes)
    descontos = [d for d in sessao.scalars(consulta) if d is not None]
    p25, mediana, p75 = _quartis(descontos)
    return Regua(
        linha=linha,
        uf=uf,
        faixa=faixa,
        casos=len(descontos),
        p25=p25,
        mediana=mediana,
        p75=p75,
        poucos_casos=len(descontos) < MINIMO_CASOS,
    )


def _contrato_vencido(linha: Any) -> ContratoVencido:
    return ContratoVencido(
        id_publico=id_publico(linha.fonte, linha.id_na_fonte),
        orgao_nome=linha.orgao_nome,
        data=linha.referencia,  # o resultado; sem ele, o encerramento
        valor_homologado=linha.homologado_total,
        # Desconto de `parcial` é provisório (regra da régua).
        desconto=linha.desconto if linha.situacao == "homologada" else None,
        origem=ROTULOS_FONTE[linha.fonte],
    )


_FORA_DO_DOSSIE = frozenset({"objeto", "data", "numero", "estimado_considerado", "orgao_cnpj"})


def _ganhas(
    sessao: Session,
    casos: Subquery,
    proprios: list[ColumnElement[bool]],
    condicoes: list[ColumnElement[bool]],
) -> list[Any]:
    """Casos com vencedor, do mais recente ao mais antigo, só com as colunas do dossiê."""
    proprio = func.coalesce(or_(*proprios), false()) if proprios else false()
    colunas = [c for c in casos.c if c.name not in _FORA_DO_DOSSIE]
    consulta = (
        select(*colunas, proprio.label("proprio"))
        .where(casos.c.vencedor_nome.is_not(None), *condicoes)
        .order_by(*_ordem(casos))
    )
    return list(sessao.execute(consulta))


def _concorrentes(ganhas: list[Any]) -> list[Concorrente]:
    """Empresas por vitórias (empate: a que ganhou por último). Pessoa física fica de fora."""
    empresas = [g for g in _grupos(ganhas) if not g["pessoa_fisica"]]
    ordenados = sorted(empresas, key=lambda g: -g["vitorias"])  # estável: recência no empate
    return [
        Concorrente(
            nome=g["nome"],
            porte=g["porte"],
            vitorias=g["vitorias"],
            desconto_mediano=_mediana_minima(g["descontos"]),
            descontos=len(g["descontos"]),
            ultimo=_contrato_vencido(g["primeira"]),
        )
        for g in ordenados[:TOP_CONCORRENTES]
    ]


def _concentracao(ganhas: list[Any]) -> Concentracao:
    """Participação do maior e HHI (Σ participação²) pelas vitórias de empresa.

    Pessoa física fica fora do HHI (cada uma contaria como um fornecedor distinto e baixaria o
    índice) e é contada à parte. Com menos de 5 vitórias de empresa, só a contagem: o HHI de n
    vitórias nunca fica abaixo de 1/n e pareceria concentração.
    """
    grupos = _grupos(ganhas)
    empresas = [g for g in grupos if not g["pessoa_fisica"]]
    pessoas_fisicas = len(grupos) - len(empresas)
    total = sum(g["vitorias"] for g in empresas)
    if total < MINIMO_CONCENTRACAO:
        return Concentracao(total, pessoas_fisicas, [], None, None, poucas_amostras=True)
    maior = max(g["vitorias"] for g in empresas)
    hhi = sum(Decimal(g["vitorias"]) ** 2 for g in empresas) / Decimal(total) ** 2
    return Concentracao(
        amostras=total,
        pessoas_fisicas=pessoas_fisicas,
        maiores=[g["nome"] for g in empresas if g["vitorias"] == maior],  # empate: todos
        maior_participacao=(Decimal(maior) / Decimal(total)).quantize(_QUATRO_CASAS),
        hhi=hhi.quantize(_QUATRO_CASAS),
        poucas_amostras=False,
    )


def _da_linha(linha: Any, indices: list[int]) -> bool:
    return not indices or any(getattr(linha, f"linha_{i}") for i in indices)


def _na_faixa(linha: Any, minimo: Decimal | None, maximo: Decimal | None) -> bool | None:
    if minimo is None or maximo is None:
        return None
    return linha.valor_edital is not None and minimo <= linha.valor_edital <= maximo


def _incumbente(linha: Any, minimo: Decimal | None, maximo: Decimal | None) -> Incumbente:
    pessoa_fisica = _pessoa_fisica(linha)
    return Incumbente(
        nome=nome_exibido(linha.vencedor_ni, linha.vencedor_nome) or PESSOA_FISICA,
        porte=None if pessoa_fisica else linha.vencedor_porte,
        contrato=_contrato_vencido(linha),
        na_faixa=_na_faixa(linha, minimo, maximo),
    )


def _concorrencia(
    sessao: Session,
    casos: Subquery,
    criterios: Criterios,
    proprios: list[ColumnElement[bool]],
    edital: EditalDetalhe,
) -> Concorrencia:
    """Dossiê de concorrência do edital, sem IA.

    Concorrentes: vencedores de contratações de qualquer órgão (PNCP e TCE-PE, 24 meses) que
    casam alguma linha do edital (sem linha: qualquer uma), na UF dele e com o estimado do
    edital passado a ±50% do estimado da fonte deste (sem valor na fonte: qualquer valor; o
    valor que a IA tirou do edital não conta). O próprio edital fica de fora.
    Incumbente: o vencedor da última contratação do mesmo órgão numa linha do edital.
    Concentração: as vitórias do órgão em todas as linhas (como "Quem vence").
    """
    nomes = list(criterios.linhas)
    indices = [nomes.index(linha) for linha in edital.linhas if linha in nomes]
    condicoes: list[ColumnElement[bool]] = []
    if indices:
        condicoes.append(or_(*(casos.c[f"linha_{i}"] for i in indices)))
    if edital.uf is not None:
        condicoes.append(casos.c.uf == edital.uf)
    valor = None if edital.valor_do_edital else _positivo(edital.valor_estimado)
    minimo = maximo = None
    if valor is not None:
        minimo = (valor * (1 - FAIXA_PARECIDA)).quantize(Decimal("0.01"))
        maximo = (valor * (1 + FAIXA_PARECIDA)).quantize(Decimal("0.01"))
        condicoes.append(casos.c.valor_edital.between(minimo, maximo))
    parecidas = [g for g in _ganhas(sessao, casos, proprios, condicoes) if not g.proprio]
    pessoas_fisicas = sum(1 for g in parecidas if _pessoa_fisica(g))
    do_orgao = (
        _ganhas(sessao, casos, proprios, [casos.c.orgao_cnpj == edital.orgao_cnpj])
        if edital.orgao_cnpj
        else []
    )
    anterior = next((g for g in do_orgao if not g.proprio and _da_linha(g, indices)), None)
    return Concorrencia(
        linhas=[nomes[i] for i in indices],
        uf=edital.uf,
        valor_minimo=minimo,
        valor_maximo=maximo,
        amostras=len(parecidas),
        pessoas_fisicas=pessoas_fisicas,
        poucas_amostras=len(parecidas) - pessoas_fisicas < MINIMO_AMOSTRAS,
        concorrentes=_concorrentes(parecidas),
        incumbente=None if anterior is None else _incumbente(anterior, minimo, maximo),
        concentracao=_concentracao(do_orgao),
    )


def historico_do_edital(
    sessao: Session,
    criterios: Criterios,
    fonte: str,
    id_na_fonte: str,
    agora: datetime,
    modelo_analise: str | None = None,
) -> HistoricoOrgao | None:
    """Histórico do órgão do edital; None só se o edital não existe.

    O próprio edital fica fora das réguas, mas entra nas contagens, últimas e vencedores (o
    edital do portal da Compesa também deixa de fora o processo do TCE-PE de mesmo número).
    `agora` sem fuso → ValueError.
    Órgão sem nada no recorte (ou edital sem CNPJ) → contagens, últimas e vencedores vazios.
    Régua: uma por linha do edital (sem linha → uma de todas as linhas), na UF e faixa de valor
    do edital (sem faixa se o valor é nulo ou ≤ 0), só contratações `homologada` com desconto,
    de todos os órgãos e das duas origens (PNCP e TCE-PE); com menos de 5 casos, vem também a
    régua da mesma linha sem UF e sem faixa. Edital sem CNPJ tem histórico vazio, mas régua.
    Com `modelo_analise`, a faixa usa o valor tirado do edital quando a fonte não traz valor.
    `concorrencia`: o dossiê de concorrência (`_concorrencia`).
    """
    if agora.tzinfo is None or agora.utcoffset() is None:
        raise ValueError("agora precisa ter fuso horário")
    edital = obter_edital(sessao, fonte, id_na_fonte, criterios, modelo_analise)
    if edital is None:
        return None
    casos = _casos(criterios, agora)
    filtro = [casos.c.orgao_cnpj == edital.orgao_cnpj if edital.orgao_cnpj else false()]
    contagens = _contagens(sessao, casos, filtro)
    faixa = faixa_de_valor(edital.valor_estimado)
    proprios = _proprios(sessao, casos, fonte, id_na_fonte, edital.orgao_cnpj)
    reguas: list[Regua] = []
    linhas: list[str | None] = [*edital.linhas] or [None]
    for linha in linhas:
        regua = _regua(sessao, casos, criterios, proprios, linha, edital.uf, faixa)
        reguas.append(regua)
        if regua.poucos_casos and (regua.uf is not None or regua.faixa is not None):
            reguas.append(_regua(sessao, casos, criterios, proprios, linha, None, None))
    regime = regime_do_orgao(fonte, edital.orgao_nome)
    return HistoricoOrgao(
        orgao_cnpj=edital.orgao_cnpj,
        orgao_nome=edital.orgao_nome,
        contagens=contagens,
        total=sum(contagens.values()),
        ultimas=_ultimas(sessao, casos, filtro),
        vencedores=_vencedores(sessao, casos, filtro),
        reguas=reguas,
        regime=regime,
        limite_inexequivel=limite_inexequivel(regime),
        concorrencia=_concorrencia(sessao, casos, criterios, proprios, edital),
    )
