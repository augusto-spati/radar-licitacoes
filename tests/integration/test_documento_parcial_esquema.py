"""Esquema 0031: status `parcial` e `paginas_total` em documento_edital."""

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

_DOCUMENTO = text(
    "INSERT INTO documento_edital (fonte, id_na_fonte, sequencial, titulo, tipo_nome, url, "
    "status, erro, paginas, paginas_total, baixado_em) "
    "VALUES ('pncp', :id, 1, 't', 'Edital', 'https://pncp.gov.br/x', :status, :erro, :paginas, "
    ":total, now())"
)


def _colunas(alvo: Engine) -> set[str]:
    return {c["name"] for c in inspect(alvo).get_columns("documento_edital")}


def test_status_parcial_com_paginas_total(sessao: Session) -> None:
    sessao.execute(
        _DOCUMENTO, {"id": "a", "status": "parcial", "erro": None, "paginas": 300, "total": 835}
    )
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(
            _DOCUMENTO, {"id": "b", "status": "pela_metade", "erro": None, "paginas": 1, "total": 2}
        )


def test_0031_desce_e_sobe(banco_migracao: tuple[AlembicConfig, Engine]) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    assert "paginas_total" in _colunas(alvo)
    with alvo.begin() as conexao:
        conexao.execute(
            _DOCUMENTO,
            {"id": "p", "status": "parcial", "erro": None, "paginas": 300, "total": 835},
        )

    command.downgrade(config, "0030")
    assert "paginas_total" not in _colunas(alvo)
    with alvo.begin() as conexao:
        # O parcial vira falha com mensagem que não é a do prazo antigo (sem retentativa).
        status, erro = conexao.execute(
            text("SELECT status, erro FROM documento_edital WHERE id_na_fonte = 'p'")
        ).one()
        assert status == "falha" and not erro.startswith("extração passou do prazo")
        with pytest.raises(IntegrityError):
            conexao.execute(
                text(
                    "INSERT INTO documento_edital (fonte, id_na_fonte, sequencial, titulo, "
                    "tipo_nome, url, status, baixado_em) VALUES ('pncp', 'q', 1, 't', 'Edital', "
                    "'https://pncp.gov.br/x', 'parcial', now())"
                )
            )

    command.upgrade(config, "head")
    assert "paginas_total" in _colunas(alvo)
