"""Esquema 0032: tabelas acompanhamento e checklist_item, CHECKs e grants de radar_api."""

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

_ACOMPANHAMENTO = text(
    "INSERT INTO acompanhamento (fonte, id_na_fonte, etapa, resultado, motivo, observacao, "
    "alterado_por, alterado_em) "
    "VALUES ('pncp', :id, :etapa, :resultado, :motivo, :observacao, 'local', now())"
)
_ITEM = text(
    "INSERT INTO checklist_item (fonte, id_na_fonte, item, feito, criado_em, alterado_por, "
    "alterado_em) VALUES ('pncp', :id, :item, false, now(), 'local', now())"
)


def _linha(
    etapa: str,
    resultado: str | None = None,
    motivo: str | None = None,
    observacao: str | None = None,
) -> dict[str, str | None]:
    return {
        "id": "a",
        "etapa": etapa,
        "resultado": resultado,
        "motivo": motivo,
        "observacao": observacao,
    }


@pytest.mark.parametrize(
    "linha",
    [
        _linha("participar"),  # etapa da triagem não mora aqui
        _linha("resultado"),  # etapa resultado sem resultado
        _linha("proposta_enviada", "vencemos"),  # resultado fora da etapa
        _linha("resultado", "empatamos"),
        _linha("resultado", "vencemos", "preco"),  # motivo só em perdemos
        _linha("resultado", "perdemos", "azar"),  # motivo fora da lista
        _linha("resultado", "perdemos", "preco", "x" * 201),
        _linha("proposta_enviada", observacao="anotação"),  # observação só no resultado
    ],
)
def test_acompanhamento_recusa_linha_incoerente(
    sessao: Session, linha: dict[str, str | None]
) -> None:
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_ACOMPANHAMENTO, linha)


@pytest.mark.parametrize(
    "linha",
    [
        _linha("proposta_enviada"),
        _linha("resultado", "vencemos", observacao="x" * 200),
        _linha("resultado", "perdemos"),
        _linha("resultado", "perdemos", "prazo_perdido", "faltou a certidão"),
    ],
)
def test_acompanhamento_aceita_linha_coerente(
    sessao: Session, linha: dict[str, str | None]
) -> None:
    sessao.execute(_ACOMPANHAMENTO, linha)


def test_acompanhamento_tem_uma_linha_por_edital(sessao: Session) -> None:
    sessao.execute(_ACOMPANHAMENTO, _linha("proposta_enviada"))
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_ACOMPANHAMENTO, _linha("resultado", "vencemos"))


@pytest.mark.parametrize("item", ["", "x" * 121])
def test_checklist_recusa_item_vazio_ou_longo(sessao: Session, item: str) -> None:
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_ITEM, {"id": "a", "item": item})


def test_checklist_aceita_120_caracteres_e_nao_repete_o_item(sessao: Session) -> None:
    sessao.execute(_ITEM, {"id": "a", "item": "x" * 120})
    sessao.execute(_ITEM, {"id": "a", "item": "Certidão negativa"})
    sessao.execute(_ITEM, {"id": "b", "item": "Certidão negativa"})
    with pytest.raises(IntegrityError), sessao.begin_nested():
        sessao.execute(_ITEM, {"id": "a", "item": "Certidão negativa"})


def test_tabelas_sem_edital_ficam_guardadas(sessao: Session) -> None:
    sessao.execute(_ACOMPANHAMENTO, _linha("proposta_enviada") | {"id": "nao-existe"})
    sessao.execute(_ITEM, {"id": "nao-existe", "item": "Garantia"})


def test_radar_api_le_grava_e_apaga_nas_duas_tabelas(sessao: Session) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    sessao.execute(_ACOMPANHAMENTO, _linha("proposta_enviada"))
    sessao.execute(text("UPDATE acompanhamento SET etapa = 'resultado', resultado = 'vencemos'"))
    assert sessao.scalar(text("SELECT count(*) FROM acompanhamento")) == 1
    sessao.execute(text("DELETE FROM acompanhamento"))
    sessao.execute(_ITEM, {"id": "a", "item": "Garantia"})
    sessao.execute(text("UPDATE checklist_item SET feito = true"))
    assert sessao.scalar(text("SELECT count(*) FROM checklist_item")) == 1
    sessao.execute(text("DELETE FROM checklist_item"))


@pytest.mark.parametrize("tabela", ["acompanhamento", "checklist_item"])
def test_radar_api_nao_muda_a_estrutura(sessao: Session, tabela: str) -> None:
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
        with sessao.begin_nested():
            sessao.execute(text(f"TRUNCATE {tabela}"))


def test_0032_desce_e_sobe(banco_migracao: tuple[AlembicConfig, Engine]) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    assert {"acompanhamento", "checklist_item"} <= set(inspect(alvo).get_table_names())
    command.downgrade(config, "0031")
    tabelas = set(inspect(alvo).get_table_names())
    assert not {"acompanhamento", "checklist_item"} & tabelas
    assert "triagem" in tabelas
    command.upgrade(config, "head")
    assert {"acompanhamento", "checklist_item"} <= set(inspect(alvo).get_table_names())
