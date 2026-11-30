"""Leitura do "Vai sair": itens do PCA com data desejada nos próximos meses."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from radar.pca.modelos import PcaBusca, PcaItem

# Itens com data desejada já passada, mas recente, continuam na lista: o edital pode atrasar.
DIAS_ATRASO = 90


@dataclass(frozen=True)
class ItemVaiSair:
    orgao_cnpj: str
    orgao_nome: str
    unidade_nome: str | None
    uf: str | None
    municipio: str | None
    ano: int
    sequencial: int
    numero_item: int
    descricao: str | None
    categoria: str | None
    classificacao: str | None
    valor_estimado: Decimal | None
    data_desejada: date
    data_atualizacao: datetime | None
    linhas: list[str]
    motivo: str
    publicado_fonte: str | None
    publicado_id_na_fonte: str | None


def _somar_meses(dia: date, meses: int) -> date:
    mes = dia.month - 1 + meses
    ano, mes = dia.year + mes // 12, mes % 12 + 1
    for ultimo in (31, 30, 29, 28):
        try:
            return date(ano, mes, min(dia.day, ultimo))
        except ValueError:
            continue
    raise AssertionError("inalcançável")


def vai_sair(
    sessao: Session, hoje: date, meses: int, ufs: list[str] | None = None, limite: int = 1000
) -> list[ItemVaiSair]:
    """Ordem: data desejada, depois maior valor. `ufs` vazio ou None = todas."""
    consulta = (
        select(PcaItem)
        .where(PcaItem.data_desejada >= hoje - timedelta(days=DIAS_ATRASO))
        .where(PcaItem.data_desejada <= _somar_meses(hoje, meses))
        .order_by(
            PcaItem.data_desejada,
            func.coalesce(PcaItem.valor_estimado, 0).desc(),
            PcaItem.orgao_cnpj,
            PcaItem.numero_item,
        )
        .limit(limite)
    )
    if ufs:
        consulta = consulta.where(PcaItem.uf.in_(ufs))
    itens = []
    for p in sessao.scalars(consulta):
        assert p.data_desejada is not None
        itens.append(
            ItemVaiSair(
                orgao_cnpj=p.orgao_cnpj,
                orgao_nome=p.orgao_nome,
                unidade_nome=p.unidade_nome,
                uf=p.uf,
                municipio=p.municipio,
                ano=p.ano,
                sequencial=p.sequencial,
                numero_item=p.numero_item,
                descricao=p.descricao,
                categoria=p.categoria,
                classificacao=p.classificacao,
                valor_estimado=p.valor_estimado,
                data_desejada=p.data_desejada,
                data_atualizacao=p.data_atualizacao,
                linhas=list(p.linhas),
                motivo=p.motivo,
                publicado_fonte=p.publicado_fonte,
                publicado_id_na_fonte=p.publicado_id_na_fonte,
            )
        )
    return itens


def ultima_leitura_pca(sessao: Session) -> datetime | None:
    return sessao.scalar(select(func.max(PcaBusca.buscado_em)))
