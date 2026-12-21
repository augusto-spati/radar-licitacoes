"""Texto com caractere que o banco não guarda (NUL) ou que não é texto (substituto solto) nas
rotas da fase 2: 422 com mensagem em português, nunca 500 nem o texto cru da exceção."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_acompanhamento import _cliente, _Relogio
from test_api import (
    _registro,
    config_filtro,  # noqa: F401 (fixture)
)

from radar.api.identidade import Identidade
from radar.editais import (
    Acompanhamento,
    AnaliseContestacao,
    ChecklistItem,
    EditalAnotacao,
    registrar,
)

ALVO = "alvo/2026"
ID_PUB = f"pncp~{ALVO}"
FRASE = "o texto tem caractere inválido"
NUL = "a\u0000b"
SUBSTITUTO = "a\ud800b"
_CONTESTACAO = AnaliseContestacao


@pytest.fixture
def ana(sessao: Session, config_filtro: Path) -> TestClient:  # noqa: F811
    cliente = _cliente(sessao, config_filtro, _Relogio(), Identidade("sub-ana", "ana@exemplo.com"))
    registrar(sessao, [_registro(ALVO, "Conserto de vazamento")])
    assert cliente.put(f"/api/triagem/{ID_PUB}", json={"estado": "participar"}).status_code == 200
    return cliente


def _contestacao(**campos: str) -> dict[str, Any]:
    return {"campo": "atestados", "trecho": "trecho", "tipo": "errado", "texto": "nota"} | campos


# (nome, método, rota, corpo a partir do texto, tabela que tem de continuar vazia)
CHAMADAS: list[tuple[str, str, str, Callable[[str], dict[str, Any]], type]] = [
    ("anotacao", "POST", "anotacoes", lambda t: {"texto": t}, EditalAnotacao),
    ("checklist", "PUT", "checklist", lambda t: {"item": t, "feito": False}, ChecklistItem),
    ("contestacao_campo", "POST", "contestacoes", lambda t: _contestacao(campo=t), _CONTESTACAO),
    ("contestacao_trecho", "POST", "contestacoes", lambda t: _contestacao(trecho=t), _CONTESTACAO),
    ("contestacao_texto", "POST", "contestacoes", lambda t: _contestacao(texto=t), _CONTESTACAO),
    (
        "observacao",
        "PUT",
        "acompanhamento",
        lambda t: {"etapa": "resultado", "resultado": "vencemos", "observacao": t},
        Acompanhamento,
    ),
]


@pytest.mark.parametrize("texto", [NUL, SUBSTITUTO], ids=["nul", "substituto"])
@pytest.mark.parametrize(
    ("_nome", "metodo", "rota", "corpo", "tabela"), CHAMADAS, ids=[c[0] for c in CHAMADAS]
)
def test_texto_com_caractere_invalido_422_em_portugues(
    ana: TestClient,
    sessao: Session,
    _nome: str,
    metodo: str,
    rota: str,
    corpo: Callable[[str], dict[str, Any]],
    tabela: type,
    texto: str,
) -> None:
    # `json.dumps` escapa o substituto (`\\ud800`), como um cliente qualquer mandaria; o `json=`
    # do cliente de teste tentaria codificá-lo em UTF-8 e falharia antes de pedir.
    r = ana.request(
        metodo,
        f"/api/{rota}/{ID_PUB}",
        content=json.dumps(corpo(texto)),
        headers={"content-type": "application/json"},
    )

    assert r.status_code == 422
    assert FRASE in r.text
    # Nada do texto cru do pydantic ou do driver.
    assert "surrogate" not in r.text and "unicode" not in r.text.lower()
    assert sessao.scalar(select(func.count()).select_from(tabela)) == 0


def test_checklist_delete_com_nul_no_item_422(ana: TestClient) -> None:
    r = ana.delete(f"/api/checklist/{ID_PUB}", params={"item": NUL})

    assert r.status_code == 422
    assert r.json()["detail"] == FRASE


def test_quebra_de_linha_e_tab_continuam_valendo(ana: TestClient) -> None:
    r = ana.post(f"/api/anotacoes/{ID_PUB}", json={"texto": "linha 1\n\tlinha 2 – ção 😀"})

    assert (r.status_code, r.json()["texto"]) == (201, "linha 1\n\tlinha 2 – ção 😀")
