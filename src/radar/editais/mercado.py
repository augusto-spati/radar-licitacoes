"""Mapa de prospecção: indicadores de água por município (SINISA/SNIS) cruzados com os editais.

A fonte é a planilha oficial do Ministério das Cidades (SINISA, "Água - Base Municipal"),
convertida para CSV por `scripts/sinisa_para_csv.py` e carregada por `radar mercado carregar`.
O CSV usa os nomes das colunas de `indicador_municipio`; os códigos dos indicadores do SINISA
(IAG2013...) e do SNIS antigo (IN049...) também são aceitos como cabeçalho.

Dois sinais para a venda ativa:
- **potencial de perdas** (0 a 100): perdas na distribuição, perdas por ligação, hidrometração
  baixa e população atendida, com os pesos de `PESOS`. Componente sem dado sai da média e os
  pesos dos outros são renormalizados; sem nenhum dos três de perdas/hidrometração, sem nota;
- **delegação vencendo**: anos até o fim do contrato de programa ou de concessão.
"""

import csv
import math
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, fields
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, get_args

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.orm import Session

from radar.editais.modelos import Edital, IndicadorMunicipio

Ordenacao = Literal[
    "potencial", "perdas", "perdas_ligacao", "hidrometracao", "populacao", "vencimento"
]
ORDENACOES: tuple[str, ...] = get_args(Ordenacao)

# Faixas de cada componente da nota: no mínimo vale 0, no máximo (ou além) vale 1.
# Perdas: ~20% é bom padrão brasileiro e 50% é crítico (a média nacional fica perto de 40%).
# Por ligação: 150 a 450 l/lig/dia. Hidrometração: 100% vale 0, 70% ou menos vale 1.
# População atendida em escala log: 10 mil vale 0, 1 milhão vale 1.
FAIXA_PERDAS = (Decimal(20), Decimal(50))
FAIXA_PERDAS_LIGACAO = (Decimal(150), Decimal(450))
FAIXA_HIDROMETRACAO = (Decimal(70), Decimal(100))
FAIXA_POPULACAO_LOG10 = (4.0, 6.0)
PESOS = {"perdas": 0.40, "perdas_ligacao": 0.25, "hidrometracao": 0.20, "populacao": 0.15}

_NAO_ALFANUM = re.compile(r"[^a-z0-9]+")


def chave_municipio(nome: str) -> str:
    """Nome sem acento, minúsculo, só letras e números ("Pau D'Alho" → "pau dalho")."""
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode("ascii")
    sem_apostrofo = re.sub(r"['’`´]", "", sem_acento.lower())
    return _NAO_ALFANUM.sub(" ", sem_apostrofo).strip()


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
            return datetime.strptime(limpo, formato).date()
        except ValueError:
            continue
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
    return list(ler_csv(texto.splitlines(), fonte_padrao, ano_padrao))


def gravar_indicadores(sessao: Session, linhas: Iterable[LinhaIndicador]) -> int:
    """Upsert por (código IBGE, ano), sem commit. Devolve quantas linhas foram gravadas."""
    valores = [
        {c: getattr(linha, c) for c in CAMPOS}
        | {"municipio_chave": chave_municipio(linha.municipio)}
        for linha in linhas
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


def _escala(valor: Decimal, faixa: tuple[Decimal, Decimal]) -> float:
    minimo, maximo = faixa
    return float(min(max((valor - minimo) / (maximo - minimo), Decimal(0)), Decimal(1)))


def potencial_perdas(
    perdas: Decimal | None,
    perdas_ligacao: Decimal | None,
    hidrometracao: Decimal | None,
    populacao: int | None,
) -> int | None:
    """Nota de 0 a 100; None sem nenhum dos indicadores de perdas e hidrometração."""
    partes: dict[str, float] = {}
    if perdas is not None:
        partes["perdas"] = _escala(perdas, FAIXA_PERDAS)
    if perdas_ligacao is not None:
        partes["perdas_ligacao"] = _escala(perdas_ligacao, FAIXA_PERDAS_LIGACAO)
    if hidrometracao is not None:
        minimo, maximo = FAIXA_HIDROMETRACAO
        partes["hidrometracao"] = 1 - _escala(hidrometracao, (minimo, maximo))
    if not partes:
        return None
    if populacao is not None and populacao > 0:
        baixo, alto = FAIXA_POPULACAO_LOG10
        partes["populacao"] = min(max((math.log10(populacao) - baixo) / (alto - baixo), 0.0), 1.0)
    peso_total = sum(PESOS[c] for c in partes)
    return round(100 * sum(PESOS[c] * v for c, v in partes.items()) / peso_total)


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
    anos_ate_termino: Decimal | None
    potencial: int | None
    editais_abertos: int
    editais_total: int


def _municipio(
    linha: IndicadorMunicipio, hoje: date, contagem: tuple[int, int] = (0, 0)
) -> MunicipioMercado:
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
        termino_delegacao=linha.termino_delegacao,
        anos_ate_termino=anos_ate(linha.termino_delegacao, hoje),
        potencial=potencial_perdas(
            linha.perdas_distribuicao,
            linha.perdas_por_ligacao,
            linha.hidrometracao,
            linha.populacao_atendida or linha.populacao_total,
        ),
        editais_abertos=contagem[0],
        editais_total=contagem[1],
    )


def _contagem_editais(sessao: Session, ufs: list[str]) -> dict[tuple[str, str], tuple[int, int]]:
    """(UF, chave do município) → (abertos, total) dos editais do radar."""
    consulta = (
        select(
            Edital.uf,
            Edital.municipio,
            func.count().filter(Edital.situacao_normalizada == "aberta"),
            func.count(),
        )
        .where(Edital.uf.in_(ufs), Edital.municipio.is_not(None))
        .group_by(Edital.uf, Edital.municipio)
    )
    contagem: dict[tuple[str, str], tuple[int, int]] = {}
    for uf, municipio, abertos, total in sessao.execute(consulta):
        if uf is None or municipio is None:
            continue
        chave = (uf, chave_municipio(municipio))
        antes = contagem.get(chave, (0, 0))
        contagem[chave] = (antes[0] + abertos, antes[1] + total)
    return contagem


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
        "populacao": (True, "populacao_atendida"),
        "hidrometracao": (False, "hidrometracao"),
        "vencimento": (False, "anos_ate_termino"),
    }[ordenar]


def ordenar_mercado(municipios: list[MunicipioMercado], ordenar: str) -> list[MunicipioMercado]:
    """Nulos por último; desempate pelo potencial (maior), depois UF e nome."""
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

    `vence_em_anos`: só delegação com fim conhecido até N anos à frente (vencidas entram).
    `total` conta antes do `limite`.
    """
    contagem = _contagem_editais(sessao, ufs)
    municipios = [
        _municipio(linha, hoje, contagem.get((linha.uf, linha.municipio_chave), (0, 0)))
        for linha in _mais_recentes(sessao, ufs)
    ]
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


def indicador_do_municipio(
    sessao: Session, uf: str | None, municipio: str | None, hoje: date
) -> MunicipioMercado | None:
    """Indicadores mais recentes do município do edital (por UF e nome); None sem dado."""
    if not uf or not municipio:
        return None
    linha = sessao.scalars(
        select(IndicadorMunicipio)
        .where(
            IndicadorMunicipio.uf == uf.upper(),
            IndicadorMunicipio.municipio_chave == chave_municipio(municipio),
        )
        .order_by(IndicadorMunicipio.ano.desc())
        .limit(1)
    ).first()
    return None if linha is None else _municipio(linha, hoje)
