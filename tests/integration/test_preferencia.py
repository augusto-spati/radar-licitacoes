from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import Session

from radar.editais import CRITERIOS, gravar_prioridade, ler_prioridade

AGORA = datetime(2026, 11, 28, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))


def test_sem_linha_le_a_ordem_padrao(sessao: Session) -> None:
    assert ler_prioridade(sessao, "sub-a") == ("prazo", "aderencia", "valor", "local")


def test_gravar_cria_troca_e_e_por_usuario(sessao: Session) -> None:
    gravar_prioridade(sessao, "sub-a", ["local", "prazo", "aderencia", "valor"], AGORA)
    gravar_prioridade(sessao, "sub-a", ["valor", "local", "prazo", "aderencia"], AGORA)
    assert ler_prioridade(sessao, "sub-a") == ("valor", "local", "prazo", "aderencia")
    assert ler_prioridade(sessao, "sub-b") == CRITERIOS


@pytest.mark.parametrize(
    "prioridade",
    [[], ["prazo"], ["prazo"] * 4, [*CRITERIOS, "prazo"], ["peso", "aderencia", "valor", "local"]],
)
def test_gravar_recusa_o_que_nao_e_permutacao(sessao: Session, prioridade: list[str]) -> None:
    with pytest.raises(ValueError):
        gravar_prioridade(sessao, "sub-a", prioridade, AGORA)
