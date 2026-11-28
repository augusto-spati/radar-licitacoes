"""Esquema 0016: tabela triagem, grupo radar_api e grants mínimos."""

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

# Cópia literal de LEITURA_API da migração 0016 (testes não importam migração).
LEITURA_API = (
    "edital",
    "analise_edital",
    "documento_edital",
    "perfil_resumo",
    "coleta_janela",
    "coleta_retrato",
    "pagina_bruta",
    "resultado_item",
    "resultado_busca",
    "resultado_externo",
    "preco_item",
    "planilha_edital",
)

_INSERIR = text(
    "INSERT INTO triagem (fonte, id_na_fonte, estado, motivo, alterado_por, alterado_em) "
    "VALUES ('pncp', :id, :estado, :motivo, 'local', now())"
)


@pytest.mark.parametrize(
    ("estado", "motivo"),
    [("talvez", None), ("nao_vamos", "x" * 201), ("participar", "porque sim")],
)
def test_triagem_recusa_estado_e_motivo_invalidos(
    sessao: Session, estado: str, motivo: str | None
) -> None:
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_INSERIR, {"id": "a", "estado": estado, "motivo": motivo})


def test_triagem_aceita_motivo_de_200_caracteres(sessao: Session) -> None:
    sessao.execute(_INSERIR, {"id": "a", "estado": "nao_vamos", "motivo": "x" * 200})


def test_triagem_sem_edital_fica_guardada(sessao: Session) -> None:
    sessao.execute(_INSERIR, {"id": "nao-existe", "estado": "avaliando", "motivo": None})


def test_radar_api_le_o_que_a_api_le(sessao: Session) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    for tabela in LEITURA_API:
        sessao.execute(text(f"SELECT 1 FROM {tabela} LIMIT 1"))


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO edital (fonte) VALUES ('x')",
        "UPDATE perfil_resumo SET exemplo = true",
        "SELECT 1 FROM outbox",
        "SELECT 1 FROM trava_fonte",
        "UPDATE pagina_bruta SET processada_em = now()",
        "DELETE FROM analise_edital",
    ],
)
def test_radar_api_nao_escreve_fora_de_triagem_nem_le_o_interno(sessao: Session, sql: str) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    with pytest.raises(ProgrammingError, match="permission denied"), sessao.begin_nested():
        sessao.execute(text(sql))


def test_radar_api_escreve_em_triagem(sessao: Session) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    sessao.execute(_INSERIR, {"id": "a", "estado": "avaliando", "motivo": None})
    sessao.execute(text("UPDATE triagem SET estado = 'participar' WHERE id_na_fonte = 'a'"))
    sessao.execute(text("DELETE FROM triagem WHERE id_na_fonte = 'a'"))


def test_downgrade_0016_volta_e_sobe_de_novo(
    banco_migracao: tuple[AlembicConfig, Engine],
) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    assert "triagem" in inspect(alvo).get_table_names()
    command.downgrade(config, "0015")
    assert "triagem" not in inspect(alvo).get_table_names()
    command.upgrade(config, "head")
    assert "triagem" in inspect(alvo).get_table_names()
