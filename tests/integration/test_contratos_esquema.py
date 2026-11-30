"""Migração 0023: sobe, desce e sobe; índice de expressão e grant direto para radar_api."""

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.orm import Session


def test_downgrade_0023_volta_e_sobe_de_novo(
    banco_migracao: tuple[AlembicConfig, Engine],
) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    assert {"contrato", "contrato_coleta_dia"} <= set(inspect(alvo).get_table_names())
    command.downgrade(config, "0019")
    assert "contrato" not in inspect(alvo).get_table_names()
    command.upgrade(config, "head")
    assert "contrato" in inspect(alvo).get_table_names()


def test_indice_cobre_a_vigencia_efetiva(sessao: Session) -> None:
    definicao = sessao.scalar(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_contrato_vigencia_efetiva'")
    )
    assert definicao is not None
    assert "COALESCE(rescindido_em, GREATEST(vigencia_fim, vigencia_fim_termos))" in definicao


def test_radar_api_le_contrato_mas_nao_o_checkpoint(sessao: Session) -> None:
    privilegios = set(
        sessao.execute(
            text(
                "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
                "WHERE grantee = 'radar_api' AND table_name LIKE 'contrato%'"
            )
        ).all()
    )
    assert privilegios == {("contrato", "SELECT")}
