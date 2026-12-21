"""Handler Lambda (Mangum): eventos HTTP API v2, app criado uma vez, leitura do SSM."""

import importlib
import json
from datetime import datetime
from types import ModuleType
from typing import Any

import pytest

from radar.comum import segredos
from radar.comum.config import RAIZ_REPOSITORIO


def _evento(
    raw_path: str,
    metodo: str = "GET",
    corpo: dict[str, Any] | None = None,
    claims: dict[str, str] | None = None,
) -> dict[str, Any]:
    evento: dict[str, Any] = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": raw_path,
        "rawQueryString": "",
        "headers": {"host": "api.example.com", "accept": "application/json"},
        "requestContext": {
            "accountId": "123456789012",
            "apiId": "api",
            "domainName": "api.example.com",
            "http": {
                "method": metodo,
                "path": raw_path,
                "protocol": "HTTP/1.1",
                "sourceIp": "127.0.0.1",
                "userAgent": "pytest",
            },
            "requestId": "id",
            "stage": "$default",
            "time": "26/Nov/2026:09:00:00 +0000",
            "timeEpoch": 1795000000000,
        },
        "isBase64Encoded": False,
    }
    if corpo is not None:
        evento["body"] = json.dumps(corpo)
        evento["headers"]["content-type"] = "application/json"
    if claims is not None:
        evento["requestContext"]["authorizer"] = {"jwt": {"claims": claims, "scopes": None}}
    return evento


@pytest.fixture
def modulo(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("RADAR_DATABASE_URL", "postgresql+psycopg://x:x@localhost:1/x")
    monkeypatch.setenv("RADAR_DB_NULLPOOL", "true")
    monkeypatch.setenv("RADAR_CONFIG_FILTRO", str(RAIZ_REPOSITORIO / "config" / "filtro.toml"))
    import radar.api.lambda_handler as m

    return importlib.reload(m)


def test_handler_status(modulo: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("radar.api.app.ultima_atualizacao", lambda sessao: datetime(2026, 1, 1))
    resposta = modulo.handler(_evento("/api/status"), None)
    assert resposta["statusCode"] == 200
    assert "atualizado_em" in json.loads(resposta["body"])


@pytest.mark.parametrize(
    "raw_path", ["/api/editais/sanepar~OE-345%2F26", "/api/editais/sanepar~OE-345/26"]
)
def test_handler_id_com_barra(
    modulo: ModuleType, monkeypatch: pytest.MonkeyPatch, raw_path: str
) -> None:
    recebidos: list[tuple[str, str]] = []

    def falso(
        sessao: object,
        fonte: str,
        id_na_fonte: str,
        criterios: object,
        modelo: object,
        agora: object = None,
    ) -> None:
        recebidos.append((fonte, id_na_fonte))

    monkeypatch.setattr("radar.api.app.obter_edital", falso)
    resposta = modulo.handler(_evento(raw_path), None)
    assert resposta["statusCode"] == 404  # chegou na rota de detalhe (id inexistente)
    assert recebidos == [("sanepar", "OE-345/26")]


def test_app_criado_uma_vez(modulo: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    import radar.api.app as app_mod

    chamadas: list[int] = []
    original = app_mod.criar_app

    def contando(*args: Any, **kwargs: Any) -> Any:
        chamadas.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(app_mod, "criar_app", contando)
    monkeypatch.setattr(app_mod, "ultima_atualizacao", lambda sessao: None)
    m = importlib.reload(modulo)
    for _ in range(3):
        assert m.handler(_evento("/api/status"), None)["statusCode"] == 200
    assert chamadas == [1]


def test_import_nao_abre_conexao(modulo: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    def proibido(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("importar o handler não pode abrir conexão")

    monkeypatch.setattr("sqlalchemy.engine.Engine.connect", proibido)
    monkeypatch.setattr("sqlalchemy.engine.Engine.raw_connection", proibido)
    monkeypatch.setattr("sqlalchemy.engine.Engine.begin", proibido)
    importlib.reload(modulo)
    assert modulo.handler is not None


class _SsmFalso:
    def __init__(self) -> None:
        self.pedidos: list[dict[str, Any]] = []

    def get_parameter(self, **kwargs: Any) -> dict[str, Any]:
        self.pedidos.append(kwargs)
        return {"Parameter": {"Value": "postgresql+psycopg://do-ssm"}}


def test_le_ssm_quando_sem_env(modulo: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    falso = _SsmFalso()
    monkeypatch.delenv("RADAR_DATABASE_URL", raising=False)
    monkeypatch.setattr(segredos, "_cliente_ssm", lambda: falso)
    segredos.garantir_url_do_banco()
    import os

    assert os.environ["RADAR_DATABASE_URL"] == "postgresql+psycopg://do-ssm"
    assert falso.pedidos == [{"Name": "/radar/prod/database_url", "WithDecryption": True}]


def test_nao_le_ssm_com_env(modulo: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    def explode() -> None:
        raise AssertionError("não deveria consultar o SSM")

    monkeypatch.setenv("RADAR_DATABASE_URL", "postgresql+psycopg://local")
    monkeypatch.setattr(segredos, "_cliente_ssm", explode)
    segredos.garantir_url_do_banco()


def test_falha_do_ssm_nao_vaza_valor(modulo: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    class Quebrado:
        def get_parameter(self, **kwargs: Any) -> Any:
            raise ValueError("segredo-postgresql://u:p@h")

    monkeypatch.delenv("RADAR_DATABASE_URL", raising=False)
    monkeypatch.setattr(segredos, "_cliente_ssm", lambda: Quebrado())
    with pytest.raises(RuntimeError, match="/radar/prod/database_url") as info:
        segredos.garantir_url_do_banco()
    assert "segredo" not in str(info.value)


def test_le_o_parametro_da_env_quando_definido(
    modulo: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    falso = _SsmFalso()
    monkeypatch.delenv("RADAR_DATABASE_URL", raising=False)
    monkeypatch.setenv("RADAR_PARAMETRO_URL_BANCO", "/radar/prod/database_url_api")
    monkeypatch.setattr(segredos, "_cliente_ssm", lambda: falso)
    segredos.garantir_url_do_banco()
    assert falso.pedidos == [{"Name": "/radar/prod/database_url_api", "WithDecryption": True}]


def _gravar_falso(registro: list[tuple[str, str, str]]) -> Any:
    from radar.editais import TriagemResumo

    def falso(
        sessao: object,
        fonte: str,
        id_na_fonte: str,
        estado: str,
        motivo: str | None,
        alterado_por: str,
        agora: datetime,
    ) -> TriagemResumo:
        registro.append((fonte, id_na_fonte, alterado_por))
        return TriagemResumo(estado, motivo, alterado_por, agora)

    return falso


CLAIMS = {"sub": "s", "email": "ana@exemplo.com"}


def test_handler_put_triagem_le_as_claims(
    modulo: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RADAR_EXIGIR_IDENTIDADE", "true")
    m = importlib.reload(modulo)
    registro: list[tuple[str, str, str]] = []
    monkeypatch.setattr("radar.api.app.gravar_triagem", _gravar_falso(registro))

    evento = _evento("/api/triagem/pncp~a/2026", "PUT", {"estado": "participar"}, CLAIMS)
    resposta = m.handler(evento, None)

    assert resposta["statusCode"] == 200
    assert [r[2] for r in registro] == ["ana@exemplo.com"]
    assert json.loads(resposta["body"])["alterado_por"] == "ana"


def test_handler_put_sem_claims_401(modulo: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RADAR_EXIGIR_IDENTIDADE", "true")
    m = importlib.reload(modulo)
    registro: list[tuple[str, str, str]] = []
    monkeypatch.setattr("radar.api.app.gravar_triagem", _gravar_falso(registro))

    resposta = m.handler(_evento("/api/triagem/pncp~a/2026", "PUT", {"estado": "participar"}), None)

    assert resposta["statusCode"] == 401
    assert registro == []


@pytest.mark.parametrize(
    "raw_path", ["/api/triagem/sanepar~OE-345%2F26", "/api/triagem/sanepar~OE-345/26"]
)
def test_handler_put_triagem_id_com_barra(
    modulo: ModuleType, monkeypatch: pytest.MonkeyPatch, raw_path: str
) -> None:
    monkeypatch.setenv("RADAR_EXIGIR_IDENTIDADE", "true")
    m = importlib.reload(modulo)
    registro: list[tuple[str, str, str]] = []
    monkeypatch.setattr("radar.api.app.gravar_triagem", _gravar_falso(registro))

    resposta = m.handler(_evento(raw_path, "PUT", {"estado": "avaliando"}, CLAIMS), None)

    assert resposta["statusCode"] == 200
    assert [r[:2] for r in registro] == [("sanepar", "OE-345/26")]


def _ler_falso(registro: list[str]) -> Any:
    from radar.editais import CRITERIOS

    def falso(sessao: object, sub: str) -> tuple[str, ...]:
        registro.append(sub)
        return CRITERIOS

    return falso


def test_handler_get_preferencias_le_o_sub_das_claims(
    modulo: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RADAR_EXIGIR_IDENTIDADE", "true")
    m = importlib.reload(modulo)
    registro: list[str] = []
    monkeypatch.setattr("radar.api.app.ler_prioridade", _ler_falso(registro))
    monkeypatch.setattr("radar.api.app.ler_perfil_resumo", lambda sessao: None)

    resposta = m.handler(_evento("/api/preferencias", claims=CLAIMS), None)

    assert resposta["statusCode"] == 200
    assert registro == ["s"]
    assert json.loads(resposta["body"])["disponiveis"] == ["prazo", "valor"]


def test_handler_preferencias_sem_claims_401(
    modulo: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RADAR_EXIGIR_IDENTIDADE", "true")
    m = importlib.reload(modulo)
    registro: list[str] = []
    monkeypatch.setattr("radar.api.app.ler_prioridade", _ler_falso(registro))
    monkeypatch.setattr("radar.api.app.ler_perfil_resumo", lambda sessao: None)

    resposta = m.handler(_evento("/api/preferencias"), None)

    assert resposta["statusCode"] == 401
    assert registro == []


@pytest.mark.parametrize(
    "raw_path",
    [
        "/api/visoes/%C3%81gua%20SP%2FPR",
        "/api/visoes/%C3%81gua%20SP/PR",
        "/api/visoes/Água SP/PR",
    ],
)
def test_handler_put_visao_nome_com_acento_espaco_e_barra(
    modulo: ModuleType, monkeypatch: pytest.MonkeyPatch, raw_path: str
) -> None:
    from radar.editais import Visao

    monkeypatch.setenv("RADAR_EXIGIR_IDENTIDADE", "true")
    m = importlib.reload(modulo)
    registro: list[tuple[str, str, str]] = []

    def falso(sessao: object, sub: str, nome: str, consulta: str, agora: datetime) -> Visao:
        registro.append((sub, nome, consulta))
        return Visao(nome, consulta)

    monkeypatch.setattr("radar.api.app.salvar_visao", falso)

    resposta = m.handler(_evento(raw_path, "PUT", {"consulta": "uf=SP"}, CLAIMS), None)

    assert resposta["statusCode"] == 200
    assert registro == [("s", "Água SP/PR", "uf=SP")]
    assert json.loads(resposta["body"]) == {"nome": "Água SP/PR", "consulta": "uf=SP"}
