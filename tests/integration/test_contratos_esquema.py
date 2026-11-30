"""Migração 0028: sobe, desce e sobe; índice de expressão e grant direto para radar_api."""

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.orm import Session


def test_downgrade_0028_volta_e_sobe_de_novo(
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
                "WHERE grantee = 'radar_api' AND table_name IN ('contrato', 'contrato_coleta_dia')"
            )
        ).all()
    )
    assert privilegios == {("contrato", "SELECT")}


def test_consulta_da_api_usa_o_indice(sessao: Session) -> None:
    from datetime import date

    from sqlalchemy.dialects import postgresql

    from radar.coleta import contratos_pncp

    capturadas: list[str] = []
    original = sessao.execute

    def capturar(comando, *args, **kwargs):  # type: ignore[no-untyped-def]
        if "row_number" in str(comando):
            capturadas.append(
                str(
                    comando.compile(
                        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
                    )
                )
            )
        return original(comando, *args, **kwargs)

    sessao.execute = capturar  # type: ignore[method-assign]
    contratos_pncp.contratos_a_vencer(sessao, date(2026, 11, 30), 24)
    sessao.execute = original  # type: ignore[method-assign]
    sessao.execute(text("SET LOCAL enable_seqscan = off"))
    plano = "\n".join(sessao.scalars(text(f"EXPLAIN {capturadas[-1]}")).all())
    assert "ix_contrato_vigencia_efetiva" in plano
