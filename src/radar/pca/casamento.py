"""Casamento simples: o item do PCA virou edital? (mesmo órgão, objeto parecido, data depois).

Regras, nesta ordem, para um edital do mesmo CNPJ publicado a partir de 1º de outubro do ano
anterior ao do PCA:
- item com descrição: as palavras de 4+ letras se sobrepõem (Jaccard >= 0,3), ou item e edital
  casam a mesma linha de serviço;
- item sem descrição (só classificação): o edital casa alguma linha e o valor estimado dos dois
  difere em até 50%.
O casamento só marca; nunca desmarca (o edital pode sair do filtro e o item continua "publicado").
"""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from radar.editais import Criterios
from radar.editais.modelos import Edital
from radar.pca.coleta import linhas_do_texto, normalizar
from radar.pca.modelos import PcaItem

JACCARD_MINIMO = 0.3
DIFERENCA_VALOR_MAXIMA = Decimal("0.5")
_PALAVRA = re.compile(r"[a-z0-9]{4,}")
_VAZIAS = frozenset(
    {
        "para",
        "contratacao",
        "empresa",
        "especializada",
        "servico",
        "servicos",
        "prestacao",
        "execucao",
        "municipio",
        "municipal",
        "aquisicao",
        "registro",
        "precos",
        "eventual",
        "futura",
        "conforme",
        "atender",
        "demanda",
        "objeto",
        "visando",
        "sistema",
    }
)


def palavras(texto: str) -> frozenset[str]:
    return frozenset(p for p in _PALAVRA.findall(normalizar(texto)) if p not in _VAZIAS)


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass(frozen=True)
class EditalCandidato:
    fonte: str
    id_na_fonte: str
    objeto: str
    valor_estimado: Decimal | None
    data_publicacao: datetime | None


def parecidos(
    descricao: str | None,
    linhas_item: list[str],
    valor_item: Decimal | None,
    edital: EditalCandidato,
    criterios: Criterios,
) -> bool:
    linhas_edital = set(linhas_do_texto(normalizar(edital.objeto), criterios))
    if descricao:
        if jaccard(palavras(descricao), palavras(edital.objeto)) >= JACCARD_MINIMO:
            return True
        return bool(linhas_edital & set(linhas_item))
    if not linhas_edital or not valor_item or not edital.valor_estimado:
        return False
    if valor_item <= 0 or edital.valor_estimado <= 0:
        return False
    return abs(edital.valor_estimado - valor_item) / valor_item <= DIFERENCA_VALOR_MAXIMA


def _inicio(ano: int) -> datetime:
    return datetime.combine(date(ano - 1, 10, 1), datetime.min.time())


def marcar_publicados(sessao: Session, criterios: Criterios, agora: datetime) -> int:
    """Marca os itens ainda sem edital cujo edital apareceu; devolve quantos marcou."""
    pendentes = sessao.scalars(select(PcaItem).where(PcaItem.publicado_id_na_fonte.is_(None))).all()
    if not pendentes:
        return 0
    cnpjs = sorted({p.orgao_cnpj for p in pendentes})
    menor_ano = min(p.ano for p in pendentes)
    por_orgao: dict[str, list[EditalCandidato]] = {}
    consulta = (
        select(
            Edital.orgao_cnpj,
            Edital.fonte,
            Edital.id_na_fonte,
            Edital.objeto,
            Edital.valor_estimado,
            Edital.data_publicacao,
        )
        .where(Edital.orgao_cnpj.in_(cnpjs))
        .where(Edital.data_publicacao >= _inicio(menor_ano))
        .order_by(Edital.data_publicacao)
    )
    for cnpj, fonte, id_na_fonte, objeto, valor, publicado in sessao.execute(consulta):
        if cnpj is None:
            continue
        por_orgao.setdefault(cnpj, []).append(
            EditalCandidato(fonte, id_na_fonte, objeto, valor, publicado)
        )
    marcados = 0
    for item in pendentes:
        inicio = _inicio(item.ano)
        for edital in por_orgao.get(item.orgao_cnpj, []):
            if edital.data_publicacao is None or edital.data_publicacao < inicio:
                continue
            if parecidos(item.descricao, item.linhas, item.valor_estimado, edital, criterios):
                sessao.execute(
                    update(PcaItem)
                    .where(
                        PcaItem.orgao_cnpj == item.orgao_cnpj,
                        PcaItem.ano == item.ano,
                        PcaItem.sequencial == item.sequencial,
                        PcaItem.numero_item == item.numero_item,
                    )
                    .values(
                        publicado_fonte=edital.fonte,
                        publicado_id_na_fonte=edital.id_na_fonte,
                        publicado_em=agora,
                    )
                )
                marcados += 1
                break
    return marcados
