import ipaddress
import os
import socket
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer

RAIZ = Path(__file__).resolve().parent.parent

# O Ryuk (container de limpeza do testcontainers) costuma falhar no Docker Desktop do Windows.
if os.name == "nt":
    os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")


class RedeBloqueada(RuntimeError):
    """Um teste tentou sair para a rede real (só `@pytest.mark.rede` pode)."""


_CONECTAR = socket.socket.connect
_CONECTAR_EX = socket.socket.connect_ex
_LOCAIS = frozenset({"localhost", "host.docker.internal"})
_VARIAVEIS_PROXY = tuple(
    grafia for nome in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY") for grafia in (nome, nome.lower())
)


def _destino_local(endereco: object) -> bool:
    """Loopback e nomes locais (Postgres do testcontainers, Docker); socket Unix também."""
    if not isinstance(endereco, tuple) or not endereco:
        return True  # AF_UNIX (caminho) e afins: nunca é a internet
    host = str(endereco[0])
    if host in _LOCAIS:
        return True
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


def _conectar_guardado(self: socket.socket, endereco: object) -> None:
    if not _destino_local(endereco):
        raise RedeBloqueada(f"teste tentou acessar a rede real: {endereco!r}")
    _CONECTAR(self, endereco)  # type: ignore[arg-type]


def _conectar_ex_guardado(self: socket.socket, endereco: object) -> int:
    if not _destino_local(endereco):
        raise RedeBloqueada(f"teste tentou acessar a rede real: {endereco!r}")
    return _CONECTAR_EX(self, endereco)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _sem_rede_real(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Bloqueia conexão fora do loopback em todo teste, menos os marcados `rede`.

    O incidente dos contratos (11/2026): um teste antigo caiu num caminho novo e varreu o PNCP
    de verdade. A guarda fica no socket, então pega httpx, urllib e boto3 igual.
    """
    if request.node.get_closest_marker("rede") is not None:
        return
    # Proxy em loopback (Fiddler, mitmproxy) levaria a requisição para fora sem a guarda ver.
    for variavel in _VARIAVEIS_PROXY:
        monkeypatch.delenv(variavel, raising=False)
    monkeypatch.setattr(socket.socket, "connect", _conectar_guardado)
    monkeypatch.setattr(socket.socket, "connect_ex", _conectar_ex_guardado)


@pytest.fixture(autouse=True)
def _chave_anthropic_de_teste(monkeypatch: pytest.MonkeyPatch) -> None:
    """O modelo padrão é da API da Anthropic e `radar analisar` exige a chave antes de começar.
    Nenhum teste chama a API (a rede está bloqueada): a chave falsa só passa da checagem, e o
    arquivo da máquina do Augusto nunca é lido em teste."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teste")
    monkeypatch.setattr(
        "radar.analise.provedor.ARQUIVO_CHAVE_ANTHROPIC", Path("/nao/existe/anthropic-api-key")
    )


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    with PostgresContainer("postgres:17", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        config_alembic = AlembicConfig(str(RAIZ / "alembic.ini"))
        config_alembic.set_main_option("script_location", str(RAIZ / "migrations"))
        config_alembic.attributes["url"] = url
        command.upgrade(config_alembic, "head")
        engine = create_engine(url)
        try:
            yield engine
        finally:
            engine.dispose()


@pytest.fixture(autouse=True)
def _sem_leases(request: pytest.FixtureRequest) -> Iterator[None]:
    """Apaga os leases de trava_fonte e o cache resposta_llm ao fim de todo teste com banco.

    A trava e o cache da IA commitam na própria conexão: o rollback da sessão de teste não os
    desfaz. Testes sem `engine`/`sessao` (os unitários) não sobem o container por causa disso.
    """
    yield
    if {"engine", "sessao"} & set(request.fixturenames):
        engine: Engine = request.getfixturevalue("engine")
        with engine.begin() as conexao:
            conexao.execute(text("DELETE FROM trava_fonte"))
            conexao.execute(text("DELETE FROM resposta_llm"))


@pytest.fixture
def sessao(engine: Engine) -> Iterator[Session]:
    """Sessão que desfaz tudo ao fim do teste, mesmo após commit ou IntegrityError."""
    with engine.connect() as conexao:
        transacao = conexao.begin()
        with Session(conexao, join_transaction_mode="create_savepoint") as sessao:
            yield sessao
        transacao.rollback()


@pytest.fixture
def banco_migracao(engine: Engine) -> Iterator[tuple[AlembicConfig, Engine]]:
    """Banco vazio no mesmo servidor do teste, para subir e descer migrações à mão."""
    nome = f"migracao_{uuid.uuid4().hex[:8]}"
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conexao:
        conexao.execute(text(f"CREATE DATABASE {nome}"))
    url = engine.url.set(database=nome)
    config = AlembicConfig(str(RAIZ / "alembic.ini"))
    config.set_main_option("script_location", str(RAIZ / "migrations"))
    config.attributes["url"] = url.render_as_string(hide_password=False)
    alvo = create_engine(url)
    try:
        yield config, alvo
    finally:
        alvo.dispose()
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conexao:
            conexao.execute(text(f"DROP DATABASE {nome}"))


# Fixtures de telemetria e métricas em memória (`spans`, `metricas`).
from telemetria_memoria import metricas, spans  # noqa: E402, F401
