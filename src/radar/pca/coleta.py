"""O que entra do PCA: filtro dos itens, órgãos a consultar e gravação idempotente."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, cast

from sqlalchemy import CursorResult, delete, false, func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.orm import Session

from radar.editais import Criterios
from radar.editais.filtro import _casamentos
from radar.editais.modelos import Edital, Fonte
from radar.pca.modelos import PcaBusca, PcaItem


def normalizar(texto: str | None) -> str:
    """Minúsculas, sem acento e com espaços simples: o casamento de termos é por substring."""
    if not texto:
        return ""
    decomposto = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return " ".join(sem_acento.casefold().split())


# Autarquias e companhias de água e esgoto pelo nome (SAAE, SEMAE, DMAE, DAE, "água e esgoto").
_ORGAO_AGUA = re.compile(
    r"\b(saae|saaej|semae|semasa|dmae|daae|daee|dae|sae|saemba|sas|sama|sanasa|sabesp|sanepar|"
    r"copasa|compesa|caesb|aguas?|esgotos?|saneamento)\b"
)


def orgao_de_agua(nome: str | None) -> bool:
    return _ORGAO_AGUA.search(normalizar(nome)) is not None


def linhas_do_texto(texto: str, criterios: Criterios) -> list[str]:
    """Linhas de serviço com algum termo no texto (já normalizado)."""
    return [
        linha
        for linha, termos in criterios.linhas.items()
        if any(normalizar(termo) in texto for termo in termos)
    ]


@dataclass(frozen=True)
class Orgao:
    cnpj: str
    nome: str
    uf: str | None
    municipio: str | None


@dataclass(frozen=True)
class ItemPca:
    sequencial: int
    numero_item: int
    unidade_nome: str | None
    descricao: str | None
    categoria: str | None
    classificacao: str | None
    valor_estimado: Decimal | None
    data_desejada: date | None
    data_inclusao: datetime | None
    data_atualizacao: datetime | None
    linhas: list[str]
    motivo: str


def _decimal(valor: Any) -> Decimal | None:
    if valor is None or isinstance(valor, bool):
        return None
    try:
        return Decimal(str(valor))
    except InvalidOperation:
        return None


def _data(valor: Any) -> date | None:
    try:
        return date.fromisoformat(str(valor)[:10]) if valor else None
    except ValueError:
        return None


def _momento(valor: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(valor)) if valor else None
    except ValueError:
        return None


def _texto(valor: Any) -> str | None:
    texto = " ".join(str(valor).split()) if valor is not None else ""
    return texto or None


def interpretar_item(
    bruto: dict[str, Any], sequencial: int, orgao_nome: str, criterios: Criterios
) -> ItemPca | None:
    """O item, se interessa às linhas de serviço; None para o resto (e para material).

    Entra por: termo de uma linha na descrição, classificação ou PDM (`termo`); classificação
    do catálogo de saneamento (`classificacao`); ou, num órgão de água e esgoto, item de
    engenharia ou obra (`orgao_agua`), porque muitos PCAs vêm sem descrição nenhuma.
    """
    numero = bruto.get("numeroItem")
    if not isinstance(numero, int) or isinstance(numero, bool):
        return None
    categoria = _texto(bruto.get("categoriaItemPcaNome"))
    categoria_n = normalizar(categoria)
    if categoria_n == "material":  # a FR vende serviço: compra de hidrômetro não é edital dela
        return None
    descricao = _texto(bruto.get("descricao") or bruto.get("descricaoItem"))
    classificacao = _texto(bruto.get("classificacaoSuperiorNome"))
    texto = normalizar(
        " ".join(filter(None, [descricao, classificacao, bruto.get("pdmDescricao")]))
    )
    linhas = linhas_do_texto(texto, criterios)
    if linhas:
        motivo = "termo"
    elif "saneamento" in normalizar(classificacao):
        motivo = "classificacao"
    elif orgao_de_agua(orgao_nome) and ("engenharia" in categoria_n or "obra" in categoria_n):
        motivo = "orgao_agua"
    else:
        return None
    return ItemPca(
        sequencial=sequencial,
        numero_item=numero,
        unidade_nome=_texto(bruto.get("nomeUnidade")),
        descricao=descricao,
        categoria=categoria,
        classificacao=classificacao,
        valor_estimado=_decimal(bruto.get("valorTotal")),
        data_desejada=_data(bruto.get("dataDesejada")),
        data_inclusao=_momento(bruto.get("dataInclusao")),
        data_atualizacao=_momento(bruto.get("dataAtualizacao")),
        linhas=linhas,
        motivo=motivo,
    )


def alvos_pca(sessao: Session, criterios: Criterios, ano: int, limite: int) -> list[Orgao]:
    """Órgãos do PNCP, nas UFs do filtro, que já publicaram edital das linhas ou são de água.

    Nome, UF e município são os do edital mais recente do órgão. Primeiro os nunca lidos
    naquele ano, depois os lidos há mais tempo; dentro disso, os de água e os com mais editais
    das linhas.
    """
    casa = or_(*_casamentos(criterios)) if criterios.linhas else false()
    por_orgao = (
        select(Edital.orgao_cnpj, func.count().filter(casa))
        .where(Edital.fonte == Fonte.pncp.value)
        .where(Edital.orgao_cnpj.isnot(None))
        .where(Edital.uf.in_(criterios.ufs))
        .group_by(Edital.orgao_cnpj)
    )
    contagens: dict[str, int] = {
        cnpj: n for cnpj, n in sessao.execute(por_orgao).all() if cnpj is not None
    }
    buscas = dict(
        sessao.execute(
            select(PcaBusca.orgao_cnpj, PcaBusca.buscado_em).where(PcaBusca.ano == ano)
        ).all()
    )
    candidatos: list[tuple[tuple[Any, ...], Orgao]] = []
    for cnpj, (nome, uf, municipio) in _ultimo_edital_por_orgao(sessao, list(contagens)).items():
        agua = orgao_de_agua(nome)
        if not (contagens[cnpj] or agua):
            continue
        buscado = buscas.get(cnpj)
        chave = (
            buscado is not None,
            buscado.timestamp() if buscado is not None else 0.0,
            not agua,
            -contagens[cnpj],
            cnpj,
        )
        candidatos.append((chave, Orgao(cnpj, nome, uf, municipio)))
    candidatos.sort(key=lambda par: par[0])
    return [orgao for _chave, orgao in candidatos[:limite]]


def _ultimo_edital_por_orgao(
    sessao: Session, cnpjs: list[str]
) -> dict[str, tuple[str, str | None, str | None]]:
    if not cnpjs:
        return {}
    consulta = (
        select(Edital.orgao_cnpj, Edital.orgao_nome, Edital.uf, Edital.municipio)
        .where(Edital.fonte == Fonte.pncp.value)
        .where(Edital.orgao_cnpj.in_(cnpjs))
        .ext(distinct_on(Edital.orgao_cnpj))
        .order_by(Edital.orgao_cnpj, Edital.data_publicacao.desc().nulls_last())
    )
    return {
        cnpj: (nome, uf, municipio)
        for cnpj, nome, uf, municipio in sessao.execute(consulta)
        if cnpj is not None
    }


@dataclass(frozen=True)
class ResumoGravacao:
    gravados: int
    removidos: int


def gravar_pca(
    sessao: Session,
    orgao: Orgao,
    ano: int,
    planos: dict[int, list[dict[str, Any]]],
    criterios: Criterios,
    agora: datetime,
) -> ResumoGravacao:
    """Upsert dos itens relevantes do órgão no ano; some o que saiu do plano. Idempotente.

    O casamento com edital (`publicado_*`) e o `primeiro_visto_em` não mudam no upsert.
    """
    itens = [
        item
        for sequencial, brutos in planos.items()
        for bruto in brutos
        if (item := interpretar_item(bruto, sequencial, orgao.nome, criterios)) is not None
    ]
    chaves = [(i.sequencial, i.numero_item) for i in itens]
    sobra = delete(PcaItem).where(PcaItem.orgao_cnpj == orgao.cnpj, PcaItem.ano == ano)
    if chaves:
        sobra = sobra.where(tuple_(PcaItem.sequencial, PcaItem.numero_item).not_in(chaves))
    removidos = cast(CursorResult[Any], sessao.execute(sobra)).rowcount or 0
    if itens:
        valores = [
            {
                "orgao_cnpj": orgao.cnpj,
                "ano": ano,
                "sequencial": i.sequencial,
                "numero_item": i.numero_item,
                "orgao_nome": orgao.nome,
                "unidade_nome": i.unidade_nome,
                "uf": orgao.uf,
                "municipio": orgao.municipio,
                "descricao": i.descricao,
                "categoria": i.categoria,
                "classificacao": i.classificacao,
                "valor_estimado": i.valor_estimado,
                "data_desejada": i.data_desejada,
                "data_inclusao": i.data_inclusao,
                "data_atualizacao": i.data_atualizacao,
                "linhas": i.linhas,
                "motivo": i.motivo,
                "visto_em": agora,
            }
            for i in itens
        ]
        comando = insert(PcaItem).values(valores)
        fixos = {"orgao_cnpj", "ano", "sequencial", "numero_item"}
        comando = comando.on_conflict_do_update(
            index_elements=sorted(fixos),
            set_={c: comando.excluded[c] for c in valores[0] if c not in fixos},
        )
        sessao.execute(comando)
    lidos = sum(len(b) for b in planos.values())
    busca = insert(PcaBusca).values(
        orgao_cnpj=orgao.cnpj,
        ano=ano,
        buscado_em=agora,
        sequenciais=len(planos),
        itens_lidos=lidos,
        itens_relevantes=len(itens),
    )
    sessao.execute(
        busca.on_conflict_do_update(
            index_elements=["orgao_cnpj", "ano"],
            set_={
                c: busca.excluded[c]
                for c in ("buscado_em", "sequenciais", "itens_lidos", "itens_relevantes")
            },
        )
    )
    return ResumoGravacao(gravados=len(itens), removidos=removidos)
