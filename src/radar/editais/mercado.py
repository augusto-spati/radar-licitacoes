"""Mapa de prospecção: indicadores de água por município (SINISA/SNIS) cruzados com os editais.

A fonte é a planilha oficial do Ministério das Cidades (SINISA, "Água - Base Municipal"),
convertida para CSV por `scripts/sinisa_para_csv.py` e carregada por `radar mercado carregar`.
O CSV usa os nomes das colunas de `indicador_municipio`; os códigos dos indicadores do SINISA
(IAG2013...) e do SNIS antigo (IN049...) também são aceitos como cabeçalho.

Dois sinais para a venda ativa:
- **potencial de perdas** (0 a 100, calculado pelo Radar, não é indicador oficial): perdas,
  hidrometração baixa e tamanho do mercado (ver `potencial_perdas`);
- **delegação vencendo**: anos até o fim do contrato de programa ou de concessão. Data repetida
  em bloco pelo mesmo prestador é marcada como genérica e não entra no filtro de vencimento.

Os códigos do SINISA correspondem aos do SNIS de forma aproximada (IAG2013 ~ IN049: o IAG2013
não desconta o volume exportado); a coluna `fonte` ("SINISA 2023", "SNIS 2022") diz a série.
"""

import csv
import math
import re
import statistics
import unicodedata
from bisect import bisect_right
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, fields
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, get_args

from sqlalchemy import ColumnElement, column, func, select, table
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.orm import Session

from radar.editais.modelos import Edital, IndicadorMunicipio

Ordenacao = Literal[
    "potencial", "perdas", "perdas_ligacao", "hidrometracao", "populacao", "vencimento"
]
ORDENACOES: tuple[str, ...] = get_args(Ordenacao)

# Faixas de cada componente da nota: no mínimo vale 0, no máximo (ou além) vale 1.
# Perdas: ~20% é bom padrão brasileiro e 50% é crítico (a média nacional fica perto de 40%);
# abaixo de 5% é implausível e não conta. As perdas por ligação entram pelo percentil na base.
# Hidrometração: 100% vale 0, 70% ou menos vale 1; abaixo de 10% não há medição e as perdas
# são estimadas (pesam a metade). Mercado: população atendida em log, 3 mil → 0, 1 milhão → 1.
FAIXA_PERDAS = (20.0, 50.0)
PERDAS_MINIMAS = Decimal(5)
FAIXA_HIDROMETRACAO = (70.0, 100.0)
HIDROMETRACAO_SEM_MEDICAO = Decimal(10)
FAIXA_MERCADO_LOG10 = (math.log10(3_000), 6.0)
PESOS = {"perdas": 0.40, "hidrometracao": 0.25, "mercado": 0.35}
PESO_PERDAS_ESTIMADAS = 0.5
# Mesma data de término em tantos municípios do mesmo prestador: data genérica do prestador.
LIMITE_BLOCO = 20
# Término depois disto é erro de digitação (há 2104 na base); antes de 1950, também.
ANO_TERMINO_MAXIMO = 2080
ANO_TERMINO_MINIMO = 1950

_NAO_ALFANUM = re.compile(r"[^a-z0-9]+")


def chave_municipio(nome: str) -> str:
    """Nome sem acento, minúsculo, só letras e números, apóstrofo e hífen viram espaço.

    O SINISA grafa "Santa Bárbara D Oeste" e o PNCP/IBGE "Santa Bárbara d'Oeste": as duas
    viram "santa barbara d oeste".
    """
    # O apóstrofo tipográfico (’) sumiria na conversão para ASCII: vira espaço antes.
    com_espaco = re.sub(r"['’‘`´]", " ", nome)
    sem_acento = unicodedata.normalize("NFKD", com_espaco).encode("ascii", "ignore").decode()
    return _NAO_ALFANUM.sub(" ", sem_acento.lower()).strip()


@dataclass(frozen=True)
class LinhaIndicador:
    codigo_ibge: int
    ano: int
    uf: str
    municipio: str
    fonte: str
    prestador: str | None = None
    sigla_prestador: str | None = None
    natureza_juridica: str | None = None
    populacao_total: int | None = None
    populacao_atendida: int | None = None
    perdas_distribuicao: Decimal | None = None
    perdas_por_ligacao: Decimal | None = None
    hidrometracao: Decimal | None = None
    perdas_faturamento: Decimal | None = None
    instrumento_delegacao: str | None = None
    termino_delegacao: date | None = None


CAMPOS = tuple(f.name for f in fields(LinhaIndicador))
# Cabeçalhos alternativos: códigos do SINISA (2023+) e do SNIS (até 2022), mais os nomes das
# colunas da planilha oficial.
ALIASES = {
    "cod_ibge": "codigo_ibge",
    "id_municipio": "codigo_ibge",
    "sigla_uf": "uf",
    "cad0002": "natureza_juridica",
    "cad0005": "prestador",
    "cad0006": "sigla_prestador",
    "dfe0001": "populacao_total",
    "iag2013": "perdas_distribuicao",
    "in049": "perdas_distribuicao",
    "iag2015": "perdas_por_ligacao",
    "in051": "perdas_por_ligacao",
    "iag1003": "hidrometracao",
    "in009": "hidrometracao",
    "iag2012": "perdas_faturamento",
    "in013": "perdas_faturamento",
    "cad2004": "instrumento_delegacao",
    "cad2006": "termino_delegacao",
}
PERCENTUAIS = ("perdas_distribuicao", "hidrometracao", "perdas_faturamento")


class ErroCsv(ValueError):
    """CSV sem as colunas obrigatórias."""


def _texto(valor: str | None) -> str | None:
    limpo = (valor or "").strip()
    # "Não Calc.- Dados Não Inf.", "Consultar dado por prestador de serviço": sem dado.
    if not limpo or limpo.lower().startswith(("não calc", "nao calc", "consultar dado")):
        return None
    return limpo


def _decimal(valor: str | None) -> Decimal | None:
    limpo = _texto(valor)
    if limpo is None:
        return None
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    try:
        numero = Decimal(limpo)
    except InvalidOperation:
        return None
    return numero if numero.is_finite() else None


def _inteiro(valor: str | None) -> int | None:
    numero = _decimal(valor)
    return None if numero is None else int(numero)


def _data(valor: str | None) -> date | None:
    limpo = _texto(valor)
    if limpo is None:
        return None
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            lida = datetime.strptime(limpo, formato).date()
        except ValueError:
            continue
        return lida if ANO_TERMINO_MINIMO <= lida.year <= ANO_TERMINO_MAXIMO else None
    return None


def _percentual(valor: Decimal | None) -> Decimal | None:
    return valor if valor is not None and 0 <= valor <= 100 else None


def _cabecalho(nome: str) -> str:
    limpo = nome.strip().lstrip("﻿").lower()
    return ALIASES.get(limpo, limpo)


def ler_csv(
    linhas: Iterable[str], fonte_padrao: str | None = None, ano_padrao: int | None = None
) -> Iterator[LinhaIndicador]:
    """Linhas válidas do CSV (`,` ou `;`); linha sem código IBGE, ano, UF ou nome é pulada.

    `fonte_padrao` e `ano_padrao` valem quando o CSV não tem as colunas `fonte` e `ano`.
    """
    lista = list(linhas)
    if not lista:
        raise ErroCsv("CSV vazio")
    delimitador = ";" if lista[0].count(";") > lista[0].count(",") else ","
    leitor = csv.DictReader(lista, delimiter=delimitador)
    colunas = {_cabecalho(c): c for c in leitor.fieldnames or []}
    obrigatorias = {"codigo_ibge", "uf", "municipio"}
    if ano_padrao is None:
        obrigatorias.add("ano")
    if fonte_padrao is None:
        obrigatorias.add("fonte")
    faltando = obrigatorias - colunas.keys()
    if faltando:
        raise ErroCsv(f"colunas obrigatórias ausentes: {', '.join(sorted(faltando))}")
    for bruta in leitor:
        valor = {campo: bruta.get(original) for campo, original in colunas.items()}
        linha = _linha(valor, fonte_padrao, ano_padrao)
        if linha is not None:
            yield linha


def _linha(
    valor: dict[str, str | None], fonte_padrao: str | None, ano_padrao: int | None
) -> LinhaIndicador | None:
    codigo = _inteiro(valor.get("codigo_ibge"))
    ano = _inteiro(valor.get("ano")) if valor.get("ano") else ano_padrao
    uf = (_texto(valor.get("uf")) or "").upper()
    municipio = _texto(valor.get("municipio"))
    fonte = _texto(valor.get("fonte")) or fonte_padrao
    if codigo is None or not 1_000_000 <= codigo <= 9_999_999:
        return None
    if ano is None or len(uf) != 2 or municipio is None or fonte is None:
        return None
    perdas_ligacao = _decimal(valor.get("perdas_por_ligacao"))
    if perdas_ligacao is not None and perdas_ligacao < 0:
        perdas_ligacao = None
    return LinhaIndicador(
        codigo_ibge=codigo,
        ano=ano,
        uf=uf,
        municipio=municipio,
        fonte=fonte,
        prestador=_texto(valor.get("prestador")),
        sigla_prestador=_texto(valor.get("sigla_prestador")),
        natureza_juridica=_texto(valor.get("natureza_juridica")),
        populacao_total=_inteiro(valor.get("populacao_total")),
        populacao_atendida=_inteiro(valor.get("populacao_atendida")),
        perdas_distribuicao=_percentual(_decimal(valor.get("perdas_distribuicao"))),
        perdas_por_ligacao=perdas_ligacao,
        hidrometracao=_percentual(_decimal(valor.get("hidrometracao"))),
        perdas_faturamento=_percentual(_decimal(valor.get("perdas_faturamento"))),
        instrumento_delegacao=_texto(valor.get("instrumento_delegacao")),
        termino_delegacao=_data(valor.get("termino_delegacao")),
    )


def ler_arquivo(
    caminho: Path, fonte_padrao: str | None = None, ano_padrao: int | None = None
) -> list[LinhaIndicador]:
    """UTF-8 (com ou sem BOM); se não decodificar, Latin-1 (CSV salvo pelo Excel)."""
    try:
        texto = caminho.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        texto = caminho.read_text(encoding="latin-1")
    linhas = list(ler_csv(texto.splitlines(), fonte_padrao, ano_padrao))
    conferir_escala(linhas)
    return linhas


def conferir_escala(linhas: list[LinhaIndicador]) -> None:
    """Percentual em fração (0,48 no lugar de 48) passaria calado: mediana das perdas abaixo
    de 1 com 10 ou mais valores aborta a carga."""
    perdas = [linha.perdas_distribuicao for linha in linhas if linha.perdas_distribuicao]
    if len(perdas) >= 10 and statistics.median(perdas) < 1:
        raise ErroCsv("percentuais parecem estar em fração (mediana das perdas abaixo de 1%)")


def gravar_indicadores(sessao: Session, linhas: Iterable[LinhaIndicador]) -> int:
    """Upsert por (código IBGE, ano), sem commit. Devolve quantas linhas foram gravadas.

    Chave repetida no arquivo (base prestador-município, por exemplo): fica a última, porque o
    Postgres não aceita a mesma chave duas vezes no mesmo ON CONFLICT DO UPDATE.
    """
    unicas = {(linha.codigo_ibge, linha.ano): linha for linha in linhas}
    valores = [
        {c: getattr(linha, c) for c in CAMPOS}
        | {"municipio_chave": chave_municipio(linha.municipio)}
        for linha in unicas.values()
    ]
    if not valores:
        return 0
    for inicio in range(0, len(valores), 500):
        lote = valores[inicio : inicio + 500]
        comando = insert(IndicadorMunicipio).values(lote)
        atualizar: dict[str, Any] = {
            c: comando.excluded[c]
            for c in (*CAMPOS, "municipio_chave")
            if c not in ("codigo_ibge", "ano")
        }
        atualizar["carregado_em"] = func.now()
        sessao.execute(
            comando.on_conflict_do_update(index_elements=["codigo_ibge", "ano"], set_=atualizar)
        )
    return len(valores)


def _escala(valor: float, minimo: float, maximo: float) -> float:
    return min(max((valor - minimo) / (maximo - minimo), 0.0), 1.0)


def percentil(valor: Decimal | None, referencia: Sequence[Decimal]) -> float | None:
    """Fração de `referencia` (ordenada) abaixo ou igual a `valor`; None sem valor ou base."""
    if valor is None or not referencia:
        return None
    return bisect_right(referencia, valor) / len(referencia)


@dataclass(frozen=True)
class Potencial:
    """Nota de 0 a 100, ou None com dados insuficientes; `perdas_estimadas` quando a perda
    vem de um sistema praticamente sem hidrômetro (o componente de perdas pesa a metade)."""

    nota: int | None
    perdas_estimadas: bool


def potencial_perdas(
    perdas: Decimal | None,
    percentil_ligacao: float | None,
    hidrometracao: Decimal | None,
    populacao: int | None,
) -> Potencial:
    """Três componentes, todos obrigatórios (com menos, "dados insuficientes"):

    - **perdas**: média das que existirem entre perdas na distribuição (20% → 0, 50% → 1;
      abaixo de 5% não conta, é dado implausível) e o percentil das perdas por ligação na base
      carregada. As duas saem do mesmo volume perdido: contam como um sinal só;
    - **hidrometração baixa**: 100% → 0, 70% ou menos → 1;
    - **mercado**: população atendida em log (3 mil → 0, 1 milhão → 1).

    Hidrometração abaixo de 10% (sem medição, as perdas são estimadas): perdas pesam a metade.
    """
    sinais = [
        _escala(float(perdas), *FAIXA_PERDAS) if perdas is not None and perdas >= PERDAS_MINIMAS
        else None,
        percentil_ligacao,
    ]
    presentes = [s for s in sinais if s is not None]
    estimadas = hidrometracao is not None and hidrometracao < HIDROMETRACAO_SEM_MEDICAO
    if not presentes or hidrometracao is None or not populacao or populacao <= 0:
        return Potencial(None, estimadas)
    componentes = {
        "perdas": sum(presentes) / len(presentes),
        "hidrometracao": 1 - _escala(float(hidrometracao), *FAIXA_HIDROMETRACAO),
        "mercado": _escala(math.log10(populacao), *FAIXA_MERCADO_LOG10),
    }
    pesos = dict(PESOS)
    if estimadas:
        pesos["perdas"] *= PESO_PERDAS_ESTIMADAS
    nota = sum(pesos[c] * v for c, v in componentes.items()) / sum(pesos.values())
    return Potencial(round(100 * nota), estimadas)


def anos_ate(termino: date | None, hoje: date) -> Decimal | None:
    """Anos (uma casa) até o fim da delegação; negativo se já venceu."""
    if termino is None:
        return None
    return (Decimal((termino - hoje).days) / Decimal("365.25")).quantize(Decimal("0.1"))


@dataclass(frozen=True)
class MunicipioMercado:
    codigo_ibge: int
    ano: int
    uf: str
    municipio: str
    fonte: str
    prestador: str | None
    sigla_prestador: str | None
    natureza_juridica: str | None
    populacao_total: int | None
    populacao_atendida: int | None
    perdas_distribuicao: Decimal | None
    perdas_por_ligacao: Decimal | None
    hidrometracao: Decimal | None
    perdas_faturamento: Decimal | None
    instrumento_delegacao: str | None
    termino_delegacao: date | None
    # A mesma data em LIMITE_BLOCO ou mais municípios do mesmo prestador: é a do contrato do
    # prestador (ou um padrão de preenchimento), não do município.
    termino_generico: bool
    # Fim (não genérico) antes de hoje: pode ter sido renovado depois do ano-base.
    delegacao_vencida: bool
    anos_ate_termino: Decimal | None
    potencial: int | None
    perdas_estimadas: bool
    editais_abertos: int
    editais_total: int

    @property
    def populacao(self) -> int | None:
        return self.populacao_atendida or self.populacao_total


@dataclass(frozen=True)
class _Contexto:
    """O que a nota e a delegação precisam da base inteira (não só da linha)."""

    hoje: date
    ligacoes: list[Decimal]
    blocos: set[tuple[int, str, date]]


def _prestador(linha: IndicadorMunicipio) -> str:
    return (linha.sigla_prestador or linha.prestador or "").strip().upper()


def _contexto(sessao: Session, hoje: date) -> _Contexto:
    ligacoes = sorted(
        v
        for v in sessao.scalars(
            select(IndicadorMunicipio.perdas_por_ligacao).where(
                IndicadorMunicipio.perdas_por_ligacao.is_not(None)
            )
        )
        if v is not None
    )
    prestador = func.upper(
        func.coalesce(IndicadorMunicipio.sigla_prestador, IndicadorMunicipio.prestador, "")
    )
    blocos = sessao.execute(
        select(IndicadorMunicipio.ano, prestador, IndicadorMunicipio.termino_delegacao)
        .where(IndicadorMunicipio.termino_delegacao.is_not(None))
        .group_by(IndicadorMunicipio.ano, prestador, IndicadorMunicipio.termino_delegacao)
        .having(func.count() >= LIMITE_BLOCO)
    )
    return _Contexto(
        hoje, ligacoes, {(ano, nome.strip(), termino) for ano, nome, termino in blocos}
    )


def _municipio(
    linha: IndicadorMunicipio, contexto: _Contexto, contagem: tuple[int, int] = (0, 0)
) -> MunicipioMercado:
    termino = linha.termino_delegacao
    generico = (
        termino is not None and (linha.ano, _prestador(linha), termino) in contexto.blocos
    )
    potencial = potencial_perdas(
        linha.perdas_distribuicao,
        percentil(linha.perdas_por_ligacao, contexto.ligacoes),
        linha.hidrometracao,
        linha.populacao_atendida or linha.populacao_total,
    )
    return MunicipioMercado(
        codigo_ibge=linha.codigo_ibge,
        ano=linha.ano,
        uf=linha.uf,
        municipio=linha.municipio,
        fonte=linha.fonte,
        prestador=linha.prestador,
        sigla_prestador=linha.sigla_prestador,
        natureza_juridica=linha.natureza_juridica,
        populacao_total=linha.populacao_total,
        populacao_atendida=linha.populacao_atendida,
        perdas_distribuicao=linha.perdas_distribuicao,
        perdas_por_ligacao=linha.perdas_por_ligacao,
        hidrometracao=linha.hidrometracao,
        perdas_faturamento=linha.perdas_faturamento,
        instrumento_delegacao=linha.instrumento_delegacao,
        termino_delegacao=termino,
        termino_generico=generico,
        delegacao_vencida=termino is not None and not generico and termino < contexto.hoje,
        anos_ate_termino=None if generico else anos_ate(termino, contexto.hoje),
        potencial=potencial.nota,
        perdas_estimadas=potencial.perdas_estimadas,
        editais_abertos=contagem[0],
        editais_total=contagem[1],
    )


def _codigo_ibge(valor: str | None) -> int | None:
    limpo = (valor or "").strip()
    return int(limpo) if limpo.isdigit() and len(limpo) == 7 else None


# `unidadeOrgao.codigoIbge` do bruto do PNCP (as outras fontes não têm).
_IBGE_DO_BRUTO = Edital.bruto["unidadeOrgao"]["codigoIbge"].astext


def _contagem_editais(
    sessao: Session, ufs: list[str]
) -> tuple[dict[int, tuple[int, int]], dict[tuple[str, str], tuple[int, int]]]:
    """(abertos, total) dos editais do radar: por código IBGE quando o PNCP traz, senão por
    (UF, chave do nome). O município é o da unidade compradora (o da obra só a análise sabe)."""
    consulta = (
        select(
            Edital.uf,
            Edital.municipio,
            _IBGE_DO_BRUTO,
            func.count().filter(Edital.situacao_normalizada == "aberta"),
            func.count(),
        )
        .where(Edital.uf.in_(ufs))
        .group_by(Edital.uf, Edital.municipio, _IBGE_DO_BRUTO)
    )
    por_codigo: dict[int, tuple[int, int]] = {}
    por_nome: dict[tuple[str, str], tuple[int, int]] = {}
    for uf, municipio, ibge, abertos, total in sessao.execute(consulta):
        codigo = _codigo_ibge(ibge)
        if codigo is not None:
            antes = por_codigo.get(codigo, (0, 0))
            por_codigo[codigo] = (antes[0] + abertos, antes[1] + total)
        elif uf is not None and municipio is not None:
            chave = (uf, chave_municipio(municipio))
            antes = por_nome.get(chave, (0, 0))
            por_nome[chave] = (antes[0] + abertos, antes[1] + total)
    return por_codigo, por_nome


def _mais_recentes(sessao: Session, ufs: list[str]) -> list[IndicadorMunicipio]:
    """O ano mais recente de cada município das UFs."""
    consulta = (
        select(IndicadorMunicipio)
        .where(IndicadorMunicipio.uf.in_(ufs))
        .order_by(IndicadorMunicipio.codigo_ibge, IndicadorMunicipio.ano.desc())
        .ext(distinct_on(IndicadorMunicipio.codigo_ibge))
    )
    return list(sessao.scalars(consulta))


def _chave_ordem(ordenar: str) -> tuple[bool, str]:
    """(decrescente, atributo). Hidrometração e vencimento: o menor primeiro."""
    return {
        "potencial": (True, "potencial"),
        "perdas": (True, "perdas_distribuicao"),
        "perdas_ligacao": (True, "perdas_por_ligacao"),
        "populacao": (True, "populacao"),
        "hidrometracao": (False, "hidrometracao"),
        "vencimento": (False, "anos_ate_termino"),
    }[ordenar]


def ordenar_mercado(municipios: list[MunicipioMercado], ordenar: str) -> list[MunicipioMercado]:
    """Nulos por último (data genérica conta como nula); desempate pelo potencial, UF e nome."""
    if ordenar not in ORDENACOES:
        raise ValueError(f"ordenação inválida: {ordenar!r}")
    decrescente, atributo = _chave_ordem(ordenar)

    def chave(m: MunicipioMercado) -> tuple[int, float, float, str, str]:
        valor = getattr(m, atributo)
        if valor is None:
            return (1, 0.0, 0.0, m.uf, m.municipio)
        numero = float(valor)
        return (0, -numero if decrescente else numero, -(m.potencial or -1), m.uf, m.municipio)

    return sorted(municipios, key=chave)


@dataclass(frozen=True)
class Mercado:
    total: int
    municipios: list[MunicipioMercado]


def listar_mercado(
    sessao: Session,
    ufs: list[str],
    hoje: date,
    ordenar: str = "potencial",
    vence_em_anos: int | None = None,
    limite: int | None = None,
) -> Mercado:
    """Municípios das UFs (ano mais recente), com a nota e os editais que o radar viu lá.

    `vence_em_anos`: só delegação com fim próprio do município (genérica fica de fora) até N
    anos à frente; as vencidas entram. `total` conta antes do `limite`.
    """
    contexto = _contexto(sessao, hoje)
    por_codigo, por_nome = _contagem_editais(sessao, ufs)
    municipios = []
    for linha in _mais_recentes(sessao, ufs):
        por_nome_aqui = por_nome.get((linha.uf, linha.municipio_chave), (0, 0))
        do_codigo = por_codigo.get(linha.codigo_ibge, (0, 0))
        contagem = (do_codigo[0] + por_nome_aqui[0], do_codigo[1] + por_nome_aqui[1])
        municipios.append(_municipio(linha, contexto, contagem))
    if vence_em_anos is not None:
        municipios = [
            m
            for m in municipios
            if m.anos_ate_termino is not None and m.anos_ate_termino <= vence_em_anos
        ]
    ordenados = ordenar_mercado(municipios, ordenar)
    return Mercado(
        total=len(ordenados), municipios=ordenados if limite is None else ordenados[:limite]
    )


def _mais_recente(sessao: Session, *condicoes: ColumnElement[bool]) -> IndicadorMunicipio | None:
    return sessao.scalars(
        select(IndicadorMunicipio)
        .where(*condicoes)
        .order_by(IndicadorMunicipio.ano.desc())
        .limit(1)
    ).first()


def indicador_do_municipio(
    sessao: Session, uf: str | None, municipio: str | None, hoje: date
) -> MunicipioMercado | None:
    """Indicadores mais recentes do município (por UF e nome); None sem dado."""
    if not uf or not municipio:
        return None
    linha = _mais_recente(
        sessao,
        IndicadorMunicipio.uf == uf.upper(),
        IndicadorMunicipio.municipio_chave == chave_municipio(municipio),
    )
    return None if linha is None else _municipio(linha, _contexto(sessao, hoje))


# `editais` não importa `analise`: lê a tabela só pelo nome e pelas colunas usadas.
_ANALISE = table(
    "analise_edital",
    column("id"),
    column("fonte"),
    column("id_na_fonte"),
    column("modelo"),
    column("criada_em"),
    column("municipio_edital"),
)

OrigemMunicipio = Literal["edital", "orgao"]


@dataclass(frozen=True)
class MercadoDoEdital:
    municipio: MunicipioMercado | None
    # `edital`: município de execução que a análise tirou do edital; `orgao`: o da unidade
    # compradora (código IBGE do PNCP ou o nome da fonte), que pode ser só a sede.
    origem: OrigemMunicipio | None


def mercado_do_edital(
    sessao: Session, fonte: str, id_na_fonte: str, modelo: str | None, hoje: date
) -> MercadoDoEdital | None:
    """Indicadores do município do edital; None se o edital não existe.

    Ordem: o município de execução da última análise do `modelo` (Sanepar e outras fontes sem
    município caem aqui); senão o código IBGE da unidade compradora no bruto do PNCP; senão o
    nome do município da fonte.
    """
    edital = sessao.execute(
        select(Edital.uf, Edital.municipio, _IBGE_DO_BRUTO).where(
            Edital.fonte == fonte, Edital.id_na_fonte == id_na_fonte
        )
    ).first()
    if edital is None:
        return None
    uf, municipio_fonte, ibge = edital
    if modelo is not None and uf:
        do_edital = sessao.scalar(
            select(_ANALISE.c.municipio_edital)
            .where(
                _ANALISE.c.fonte == fonte,
                _ANALISE.c.id_na_fonte == id_na_fonte,
                _ANALISE.c.modelo == modelo,
            )
            .order_by(_ANALISE.c.criada_em.desc(), _ANALISE.c.id.desc())
            .limit(1)
        )
        achado = indicador_do_municipio(sessao, uf, do_edital, hoje)
        if achado is not None:
            return MercadoDoEdital(achado, "edital")
    codigo = _codigo_ibge(ibge)
    if codigo is not None:
        linha = _mais_recente(sessao, IndicadorMunicipio.codigo_ibge == codigo)
        if linha is not None:
            return MercadoDoEdital(_municipio(linha, _contexto(sessao, hoje)), "orgao")
    achado = indicador_do_municipio(sessao, uf, municipio_fonte, hoje)
    return MercadoDoEdital(achado, None if achado is None else "orgao")
