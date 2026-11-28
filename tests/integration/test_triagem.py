from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_filtro import _registro

from radar.editais import Triagem, apagar_triagem, gravar_triagem, registrar

AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
ID = "a/2026"


@pytest.fixture(autouse=True)
def _edital(sessao: Session) -> None:
    registrar(sessao, [_registro(ID, "Conserto de vazamento")])


def _contar(sessao: Session) -> int:
    return sessao.scalar(select(func.count()).select_from(Triagem)) or 0


def test_gravar_cria_e_depois_troca_a_mesma_linha(sessao: Session) -> None:
    gravar_triagem(sessao, "pncp", ID, "avaliando", None, "a@exemplo.com", AGORA)
    lido = gravar_triagem(
        sessao, "pncp", ID, "participar", None, "b@exemplo.com", AGORA + timedelta(minutes=1)
    )

    assert lido is not None
    assert (lido.estado, lido.alterado_por) == ("participar", "b@exemplo.com")
    assert _contar(sessao) == 1


def test_gravar_em_edital_inexistente_devolve_none(sessao: Session) -> None:
    resultado = gravar_triagem(
        sessao, "pncp", "nao-existe", "avaliando", None, "a@exemplo.com", AGORA
    )

    assert resultado is None
    assert _contar(sessao) == 0


@pytest.mark.parametrize(
    ("estado", "motivo"), [("talvez", None), ("nao_vamos", "x" * 201), ("participar", "caro")]
)
def test_gravar_recusa_estado_ou_motivo_invalido(
    sessao: Session, estado: str, motivo: str | None
) -> None:
    with pytest.raises(ValueError):
        gravar_triagem(sessao, "pncp", ID, estado, motivo, "a@exemplo.com", AGORA)


def test_motivo_em_branco_vira_nulo(sessao: Session) -> None:
    lido = gravar_triagem(sessao, "pncp", ID, "nao_vamos", "   ", "a@exemplo.com", AGORA)

    assert lido is not None
    assert lido.motivo is None


def test_motivo_e_aparado_e_gravado(sessao: Session) -> None:
    lido = gravar_triagem(sessao, "pncp", ID, "nao_vamos", " caro ", "a@exemplo.com", AGORA)

    assert lido is not None
    assert lido.motivo == "caro"
    assert lido.alterado_em == AGORA


def test_apagar_volta_a_sem_triagem_e_e_idempotente(sessao: Session) -> None:
    assert apagar_triagem(sessao, "pncp", ID) is True
    gravar_triagem(sessao, "pncp", ID, "avaliando", None, "a@exemplo.com", AGORA)
    assert apagar_triagem(sessao, "pncp", ID) is True
    assert _contar(sessao) == 0
    assert apagar_triagem(sessao, "pncp", "nao-existe") is False
