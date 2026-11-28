"""A API inteira roda como o papel `radar_api`: só lê o que tem grant e só escreve em triagem."""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import cast

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session
from test_api import (
    AGORA,
    _gravar_analise,
    _gravar_preco,
    _gravar_resultado,
    _registro,
    _SessaoEmprestada,
    config_filtro,  # noqa: F401 (fixture)
)

from radar.api.app import criar_app
from radar.api.identidade import Identidade
from radar.coleta.modelos import ColetaRetrato
from radar.editais import registrar

ALVO = "00394460000141-1-000123/2026"
ID_PUB = f"pncp~{ALVO}"


def test_api_inteira_roda_como_radar_api(sessao: Session, config_filtro: Path) -> None:  # noqa: F811
    registrar(
        sessao,
        [
            _registro(ALVO, "Troca de hidrometro e vazamento"),
            _registro("velho/2026", "Conserto de vazamento", encerramento="2026-10-01T10:00:00"),
        ],
    )
    _gravar_analise(sessao, ALVO)
    _gravar_resultado(sessao, "velho/2026")
    _gravar_preco(sessao, "h0", "100")
    sessao.add(
        ColetaRetrato(fonte="sanepar", status="falha", iniciado_em=AGORA - timedelta(hours=1))
    )
    sessao.flush()
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    assert sessao.scalar(text("SELECT current_user")) == "radar_api"

    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(
        criar_app(
            fabrica,
            config_filtro,
            relogio=lambda: AGORA,
            identidade_fixa=Identidade("sub-teste", "ana@exemplo.com"),
        )
    )

    # Permissão negada estoura no TestClient (raise_server_exceptions): nunca vira status.
    respostas = {
        "status": cliente.get("/api/status"),
        "lista": cliente.get("/api/editais", params={"todos": "true"}),
        "painel": cliente.get("/api/painel"),
        "detalhe": cliente.get(f"/api/editais/{ID_PUB}"),
        "historico": cliente.get(f"/api/historicos/{ID_PUB}"),
        "precos": cliente.get(f"/api/precos/{ID_PUB}"),
        "analise": cliente.get(f"/api/analises/{ID_PUB}"),
        "put": cliente.put(f"/api/triagem/{ID_PUB}", json={"estado": "participar"}),
        "delete": cliente.delete(f"/api/triagem/{ID_PUB}"),
    }

    status = {nome: r.status_code for nome, r in respostas.items()}
    assert all(s in (200, 204) for s in status.values()), status
    assert sessao.scalar(text("SELECT current_user")) == "radar_api"
    assert respostas["historico"].json()["total"] >= 1
    assert respostas["precos"].json()["referencias"]
