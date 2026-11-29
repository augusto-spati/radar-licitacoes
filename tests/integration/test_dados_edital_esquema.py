"""Esquema 0018: valor estimado, orçamento sigiloso e município tirados do edital."""

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.orm import Session

COLUNAS = {"valor_estimado_edital", "orcamento_sigiloso", "municipio_edital"}


def test_colunas_novas_em_analise_edital(sessao: Session) -> None:
    colunas = {c["name"]: c for c in inspect(sessao.connection()).get_columns("analise_edital")}
    assert COLUNAS <= set(colunas)
    assert colunas["valor_estimado_edital"]["nullable"]
    assert colunas["municipio_edital"]["nullable"]
    assert not colunas["orcamento_sigiloso"]["nullable"]


def test_radar_api_le_as_colunas_novas(sessao: Session) -> None:
    """O SELECT da 0016 é da tabela inteira: vale para as colunas novas sem grant novo."""
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    sessao.execute(
        text(
            "SELECT valor_estimado_edital, orcamento_sigiloso, municipio_edital FROM analise_edital"
        )
    ).all()


def test_downgrade_0018_volta_e_sobe_de_novo(
    banco_migracao: tuple[AlembicConfig, Engine],
) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    command.downgrade(config, "0017")
    assert not COLUNAS & {c["name"] for c in inspect(alvo).get_columns("analise_edital")}
    command.upgrade(config, "head")
    assert COLUNAS <= {c["name"] for c in inspect(alvo).get_columns("analise_edital")}
