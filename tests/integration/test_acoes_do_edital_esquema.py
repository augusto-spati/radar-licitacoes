"""Esquema 0033: tabelas edital_adiado, edital_anotacao e analise_contestacao, CHECKs e grants
de radar_api."""

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

TABELAS = {"edital_adiado", "edital_anotacao", "analise_contestacao"}
_ADIADO = text(
    "INSERT INTO edital_adiado (fonte, id_na_fonte, ate, por, em) "
    "VALUES ('pncp', :id, '2026-12-10', 'local', now())"
)
_ANOTACAO = text(
    "INSERT INTO edital_anotacao (fonte, id_na_fonte, texto, por, por_sub, em) "
    "VALUES ('pncp', :id, :texto, 'local', 'sub-local', now())"
)
_CONTESTACAO = text(
    "INSERT INTO analise_contestacao (fonte, id_na_fonte, campo, trecho, tipo, texto, por, "
    "por_sub, em) VALUES ('pncp', 'a', :campo, :trecho, :tipo, :texto, 'local', 'sub-local', now())"
)


def _contestacao(
    campo: str = "atestados", trecho: str = "", tipo: str = "errado", texto: str | None = None
) -> dict[str, str | None]:
    return {"campo": campo, "trecho": trecho, "tipo": tipo, "texto": texto}


def test_adiado_tem_uma_linha_por_edital(sessao: Session) -> None:
    sessao.execute(_ADIADO, {"id": "a"})
    sessao.execute(_ADIADO, {"id": "b"})
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_ADIADO, {"id": "a"})


@pytest.mark.parametrize("texto", ["", "x" * 1001])
def test_anotacao_recusa_texto_vazio_ou_longo(sessao: Session, texto: str) -> None:
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_ANOTACAO, {"id": "a", "texto": texto})


def test_anotacao_aceita_1000_caracteres_e_varias_por_edital(sessao: Session) -> None:
    sessao.execute(_ANOTACAO, {"id": "a", "texto": "x" * 1000})
    sessao.execute(_ANOTACAO, {"id": "a", "texto": "x" * 1000})
    ids = sessao.scalars(text("SELECT id FROM edital_anotacao ORDER BY id")).all()
    assert len(set(ids)) == 2


@pytest.mark.parametrize(
    "linha",
    [
        _contestacao(campo=""),
        _contestacao(campo="x" * 81),
        _contestacao(trecho="x" * 501),
        _contestacao(tipo="duvida"),
        _contestacao(texto=""),
        _contestacao(texto="x" * 501),
    ],
)
def test_contestacao_recusa_linha_fora_dos_limites(
    sessao: Session, linha: dict[str, str | None]
) -> None:
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_CONTESTACAO, linha)


@pytest.mark.parametrize(
    "linha",
    [
        _contestacao(),
        _contestacao(campo="x" * 80, trecho="x" * 500, texto="x" * 500),
        _contestacao(tipo="faltou", texto="faltou o atestado de rede"),
    ],
)
def test_contestacao_aceita_linha_nos_limites(
    sessao: Session, linha: dict[str, str | None]
) -> None:
    sessao.execute(_CONTESTACAO, linha)


def test_tabelas_sem_edital_ficam_guardadas(sessao: Session) -> None:
    sessao.execute(_ADIADO, {"id": "nao-existe"})
    sessao.execute(_ANOTACAO, {"id": "nao-existe", "texto": "anotação"})
    sessao.execute(_CONTESTACAO, _contestacao())


def test_radar_api_le_e_escreve_o_que_cada_tabela_usa(sessao: Session) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    sessao.execute(_ADIADO, {"id": "a"})
    sessao.execute(text("UPDATE edital_adiado SET ate = '2026-12-11'"))
    assert sessao.scalar(text("SELECT count(*) FROM edital_adiado")) == 1
    sessao.execute(text("DELETE FROM edital_adiado"))
    # `id` é IDENTITY: o INSERT não depende de grant de sequência.
    sessao.execute(_ANOTACAO, {"id": "a", "texto": "anotação"})
    assert sessao.scalar(text("SELECT count(*) FROM edital_anotacao")) == 1
    sessao.execute(text("DELETE FROM edital_anotacao"))
    sessao.execute(_CONTESTACAO, _contestacao())
    sessao.execute(text("UPDATE analise_contestacao SET texto = 'de novo'"))
    assert sessao.scalar(text("SELECT count(*) FROM analise_contestacao")) == 1


@pytest.mark.parametrize(
    "comando",
    [
        # Anotação não é editada e contestação não é apagada.
        "UPDATE edital_anotacao SET texto = 'outra'",
        "DELETE FROM analise_contestacao",
        "TRUNCATE edital_adiado",
        "TRUNCATE edital_anotacao",
        "TRUNCATE analise_contestacao",
    ],
)
def test_radar_api_nao_passa_do_grant(sessao: Session, comando: str) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
        with sessao.begin_nested():
            sessao.execute(text(comando))


def test_0033_desce_e_sobe(banco_migracao: tuple[AlembicConfig, Engine]) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    assert TABELAS <= set(inspect(alvo).get_table_names())
    command.downgrade(config, "0032")
    tabelas = set(inspect(alvo).get_table_names())
    assert not TABELAS & tabelas
    assert {"triagem", "acompanhamento", "checklist_item"} <= tabelas
    command.upgrade(config, "head")
    assert TABELAS <= set(inspect(alvo).get_table_names())
