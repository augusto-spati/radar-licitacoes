"""A guarda do conftest barra a rede real nos testes (e deixa o loopback)."""

import socket

import httpx
import pytest

from conftest import RedeBloqueada


def test_guarda_barra_conexao_para_fora() -> None:
    with pytest.raises(RedeBloqueada):
        socket.create_connection(("203.0.113.10", 443), timeout=1)


def test_guarda_barra_o_pncp_pelo_httpx() -> None:
    with httpx.Client(timeout=5) as cliente, pytest.raises(Exception) as erro:
        cliente.get("https://pncp.gov.br/api/consulta/v1/contratos")
    cadeia: BaseException | None = erro.value
    vistos = []
    while cadeia is not None:
        vistos.append(cadeia)
        cadeia = cadeia.__cause__ or cadeia.__context__
    assert any(isinstance(e, RedeBloqueada) for e in vistos), vistos


def test_guarda_deixa_o_loopback() -> None:
    servidor = socket.socket()
    servidor.bind(("127.0.0.1", 0))
    servidor.listen(1)
    try:
        with socket.create_connection(servidor.getsockname(), timeout=1):
            pass
    finally:
        servidor.close()
