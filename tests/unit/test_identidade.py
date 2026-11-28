import pytest

from radar.api.identidade import (
    IDENTIDADE_LOCAL,
    Identidade,
    identidade_do_evento,
    nome_de_exibicao,
)


def _evento(claims):
    return {"requestContext": {"authorizer": {"jwt": {"claims": claims, "scopes": None}}}}


def test_identidade_das_claims_do_jwt():
    assert identidade_do_evento(_evento({"sub": "abc", "email": "ana@exemplo.com"})) == Identidade(
        "abc", "ana@exemplo.com"
    )


@pytest.mark.parametrize(
    "evento",
    [
        None,
        {},
        {"requestContext": {}},
        _evento({"sub": "abc"}),
        _evento({"sub": "", "email": "a@x"}),
    ],
)
def test_sem_claims_completas_nao_ha_identidade(evento):
    assert identidade_do_evento(evento) is None


def test_nome_de_exibicao_e_a_parte_antes_do_arroba():
    assert nome_de_exibicao("ana.souza@exemplo.com") == "ana.souza"
    assert nome_de_exibicao("local") == "local"


def test_identidade_local_e_fixa():
    assert IDENTIDADE_LOCAL == Identidade("local", "local")
