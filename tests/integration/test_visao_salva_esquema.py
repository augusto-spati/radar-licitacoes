"""Esquema 0034: tabela visao_salva, chave por usuário, CHECKs e grants de radar_api."""

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

_INSERIR = text(
    "INSERT INTO visao_salva (sub, chave, nome, consulta, criada_em) "
    "VALUES (:sub, :chave, :nome, :consulta, now())"
)


def _visao(
    sub: str = "sub-a", chave: str = "obras", nome: str = "Obras", consulta: str = "uf=SP"
) -> dict[str, str]:
    return {"sub": sub, "chave": chave, "nome": nome, "consulta": consulta}


def test_colunas_e_chave_primaria(sessao: Session) -> None:
    inspetor = inspect(sessao.connection())
    colunas = {c["name"]: c["nullable"] for c in inspetor.get_columns("visao_salva")}
    assert colunas == {
        "sub": False,
        "chave": False,
        "nome": False,
        "consulta": False,
        "criada_em": False,
    }
    assert inspetor.get_pk_constraint("visao_salva")["constrained_columns"] == ["sub", "chave"]
    # Do usuário, não do edital: nenhuma FK.
    assert inspetor.get_foreign_keys("visao_salva") == []


def test_uma_visao_por_chave_em_cada_usuario(sessao: Session) -> None:
    sessao.execute(_INSERIR, _visao())
    sessao.execute(_INSERIR, _visao(chave="redes", nome="Redes"))
    sessao.execute(_INSERIR, _visao(sub="sub-b"))
    with pytest.raises(IntegrityError), sessao.begin_nested():
        # Mesma chave com outra grafia do nome: é a mesma visão.
        sessao.execute(_INSERIR, _visao(nome="OBRAS"))


@pytest.mark.parametrize(
    "linha",
    [
        _visao(nome=""),
        _visao(nome="x" * 41),
        _visao(chave=""),
        _visao(consulta="x" * 501),
    ],
)
def test_recusa_linha_fora_dos_limites(sessao: Session, linha: dict[str, str]) -> None:
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_INSERIR, linha)


@pytest.mark.parametrize(
    "linha",
    [
        _visao(nome="x" * 40, consulta="x" * 500),
        # Consulta vazia é a lista sem filtro: vale.
        _visao(consulta=""),
        # O limite do nome é em caracteres, não em bytes.
        _visao(nome="ç" * 40),
    ],
)
def test_aceita_linha_nos_limites(sessao: Session, linha: dict[str, str]) -> None:
    sessao.execute(_INSERIR, linha)


def test_radar_api_le_grava_troca_e_apaga(sessao: Session) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    sessao.execute(_INSERIR, _visao())
    sessao.execute(text("UPDATE visao_salva SET consulta = 'uf=PR'"))
    assert sessao.scalar(text("SELECT count(*) FROM visao_salva")) == 1
    sessao.execute(text("DELETE FROM visao_salva"))


def test_radar_api_nao_passa_do_grant(sessao: Session) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
        with sessao.begin_nested():
            sessao.execute(text("TRUNCATE visao_salva"))


def test_0034_desce_e_sobe(banco_migracao: tuple[AlembicConfig, Engine]) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    assert "visao_salva" in inspect(alvo).get_table_names()
    command.downgrade(config, "0033")
    tabelas = set(inspect(alvo).get_table_names())
    assert "visao_salva" not in tabelas
    assert {"preferencia_usuario", "edital_adiado", "edital_anotacao"} <= tabelas
    command.upgrade(config, "head")
    assert "visao_salva" in inspect(alvo).get_table_names()
