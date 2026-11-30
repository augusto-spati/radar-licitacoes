"""Esquema 0027: edital_embedding e talvez_interesse, e o que radar_api pode ler."""

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

_EMBEDDING = text(
    "INSERT INTO edital_embedding (fonte, id_na_fonte, modelo, dim, vetor, hash_texto) "
    "VALUES ('pncp', 'a', 'm', :dim, :vetor, 'h')"
)


def test_vetor_tem_de_ter_a_dimensao_declarada(sessao: Session) -> None:
    sessao.execute(_EMBEDDING, {"dim": 3, "vetor": [0.6, 0.8, 0.0]})
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(
            text(
                "INSERT INTO edital_embedding (fonte, id_na_fonte, modelo, dim, vetor, hash_texto)"
                " VALUES ('pncp', 'b', 'm', 256, ARRAY[1.0]::real[], 'h')"
            )
        )


def test_metodo_do_talvez_e_fechado(sessao: Session) -> None:
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(
            text(
                "INSERT INTO talvez_interesse (fonte, id_na_fonte, score, similaridade, "
                "parecido_fonte, parecido_id_na_fonte, metodo, rotulos, calculado_em) "
                "VALUES ('pncp', 'a', 1, 1, 'pncp', 'b', 'chute', 0, now())"
            )
        )


def test_radar_api_le_o_talvez_mas_nao_os_vetores(sessao: Session) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    sessao.execute(text("SELECT count(*) FROM talvez_interesse"))
    with pytest.raises(ProgrammingError), sessao.begin_nested():
        sessao.execute(text("SELECT count(*) FROM edital_embedding"))
    with pytest.raises(ProgrammingError), sessao.begin_nested():
        sessao.execute(text("DELETE FROM talvez_interesse"))


def test_0027_desce_e_sobe(banco_migracao: tuple[AlembicConfig, Engine]) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    assert {"edital_embedding", "talvez_interesse"} <= set(inspect(alvo).get_table_names())
    command.downgrade(config, "0019")
    tabelas = set(inspect(alvo).get_table_names())
    assert not {"edital_embedding", "talvez_interesse"} & tabelas
    assert "edital" in tabelas
    command.upgrade(config, "head")
    assert {"edital_embedding", "talvez_interesse"} <= set(inspect(alvo).get_table_names())
