"""Esquema 0035: perfil_empresa (uma linha só) e perfil_empresa_historico, com os grants."""

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

_INSERIR = text(
    "INSERT INTO perfil_empresa (dados, alterado_por, alterado_por_sub, alterado_em) "
    "VALUES ('{}'::jsonb, 'ana@exemplo.com', 'sub-ana', now())"
)
_INSERIR_HISTORICO = text(
    "INSERT INTO perfil_empresa_historico (dados, alterado_por, alterado_por_sub, alterado_em) "
    "VALUES ('{}'::jsonb, 'ana@exemplo.com', 'sub-ana', now())"
)


def test_colunas_das_duas_tabelas(sessao: Session) -> None:
    inspetor = inspect(sessao.connection())
    colunas = {c["name"]: c["nullable"] for c in inspetor.get_columns("perfil_empresa")}
    assert colunas == {
        "id": False,
        "dados": False,
        "alterado_por": False,
        "alterado_por_sub": False,
        "alterado_em": False,
        "recomparado_em": True,
    }
    assert inspetor.get_pk_constraint("perfil_empresa")["constrained_columns"] == ["id"]
    historico = {c["name"]: c["nullable"] for c in inspetor.get_columns("perfil_empresa_historico")}
    assert historico == {
        "id": False,
        "dados": False,
        "alterado_por": False,
        "alterado_por_sub": False,
        "alterado_em": False,
    }
    assert inspetor.get_foreign_keys("perfil_empresa_historico") == []


def test_perfil_empresa_so_tem_uma_linha(sessao: Session) -> None:
    sessao.execute(_INSERIR)
    assert sessao.scalar(text("SELECT id FROM perfil_empresa")) is True
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_INSERIR)
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(
            text(
                "INSERT INTO perfil_empresa "
                "(id, dados, alterado_por, alterado_por_sub, alterado_em) "
                "VALUES (false, '{}'::jsonb, 'a', 's', now())"
            )
        )


def test_historico_numera_sozinho(sessao: Session) -> None:
    sessao.execute(_INSERIR_HISTORICO)
    sessao.execute(_INSERIR_HISTORICO)
    ids = list(sessao.scalars(text("SELECT id FROM perfil_empresa_historico ORDER BY id")))
    assert len(ids) == 2 and ids[0] < ids[1]


def test_radar_api_le_grava_e_troca_o_perfil_e_acrescenta_historico(sessao: Session) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    sessao.execute(_INSERIR)
    sessao.execute(text("SELECT 1 FROM perfil_empresa FOR UPDATE"))
    sessao.execute(text("UPDATE perfil_empresa SET recomparado_em = NULL"))
    sessao.execute(_INSERIR_HISTORICO)
    assert sessao.scalar(text("SELECT count(*) FROM perfil_empresa_historico")) == 1


@pytest.mark.parametrize(
    "comando",
    [
        "DELETE FROM perfil_empresa",
        "TRUNCATE perfil_empresa",
        # Ninguém apaga nem reescreve o histórico pela API.
        "DELETE FROM perfil_empresa_historico",
        "UPDATE perfil_empresa_historico SET alterado_por = 'x'",
        "TRUNCATE perfil_empresa_historico",
    ],
)
def test_radar_api_nao_passa_do_grant(sessao: Session, comando: str) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
        with sessao.begin_nested():
            sessao.execute(text(comando))


def test_0035_desce_e_sobe(banco_migracao: tuple[AlembicConfig, Engine]) -> None:
    config, alvo = banco_migracao
    novas = {"perfil_empresa", "perfil_empresa_historico"}
    command.upgrade(config, "head")
    assert novas <= set(inspect(alvo).get_table_names())
    command.downgrade(config, "0034")
    tabelas = set(inspect(alvo).get_table_names())
    assert not novas & tabelas
    assert {"visao_salva", "perfil_resumo"} <= tabelas
    command.upgrade(config, "head")
    assert novas <= set(inspect(alvo).get_table_names())
