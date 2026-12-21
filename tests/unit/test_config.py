from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from radar.api.app import criar_app
from radar.comum import criar_engine, obter_config

RAIZ = Path(__file__).resolve().parent.parent.parent


def test_config_le_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RADAR_DATABASE_URL", "x")
    assert obter_config().database_url == "x"


def test_config_filtro_padrao_nao_depende_do_cwd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("RADAR_CONFIG_FILTRO", raising=False)
    monkeypatch.chdir(tmp_path)

    caminho = obter_config().config_filtro

    assert caminho.is_absolute()
    assert caminho == RAIZ / "config" / "filtro.toml"
    assert caminho.is_file()


def test_config_filtro_le_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("RADAR_CONFIG_FILTRO", str(tmp_path / "outro.toml"))
    assert obter_config().config_filtro == tmp_path / "outro.toml"


def test_criar_app_sem_config_explicita_funciona_fora_da_raiz(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("RADAR_CONFIG_FILTRO", raising=False)
    monkeypatch.chdir(tmp_path)

    def sem_banco() -> Session:
        raise RuntimeError("não acessa o banco")

    app = criar_app(sem_banco)

    assert "/api/editais" in app.openapi()["paths"]


def test_engine_com_pool_padrao(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RADAR_DB_NULLPOOL", raising=False)
    engine = criar_engine(obter_config())
    assert not isinstance(engine.pool, NullPool)


def test_engine_com_nullpool_para_serverless(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RADAR_DB_NULLPOOL", "true")
    engine = criar_engine(obter_config())
    assert isinstance(engine.pool, NullPool)


def test_config_ia_padroes(monkeypatch: pytest.MonkeyPatch) -> None:
    for nome in ("RADAR_IA_PROVEDOR", "RADAR_CONFIG_IA", "RADAR_CONFIG_PERFIL", "RADAR_DOCUMENTOS"):
        monkeypatch.delenv(nome, raising=False)
    config = obter_config()
    assert config.ia_provedor == "desligado"
    assert config.config_ia == RAIZ / "config" / "ia.toml"
    assert config.config_perfil == str(RAIZ / "config" / "perfil.toml")
    assert config.documentos == str(Path.home() / ".radar" / "documentos")


def test_config_ia_provedor_le_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RADAR_IA_PROVEDOR", "bedrock")
    monkeypatch.setenv("RADAR_DOCUMENTOS", "s3://bucket/")
    config = obter_config()
    assert config.ia_provedor == "bedrock"
    assert config.documentos == "s3://bucket/"


_URL_JANELAS = "https://sqs.us-east-2.amazonaws.com/1/radar-janelas"


def test_config_le_urls_da_fila_de_janelas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RADAR_FILA_JANELAS_URL", _URL_JANELAS)
    monkeypatch.setenv("RADAR_FILA_JANELAS_FALHAS_URL", _URL_JANELAS + "-falhas")

    config = obter_config()

    assert config.fila_janelas_url == _URL_JANELAS
    assert config.fila_janelas_falhas_url == _URL_JANELAS + "-falhas"


def test_exigir_identidade_vem_da_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RADAR_EXIGIR_IDENTIDADE", raising=False)
    assert obter_config().exigir_identidade is False
    monkeypatch.setenv("RADAR_EXIGIR_IDENTIDADE", "true")
    assert obter_config().exigir_identidade is True


def test_editores_do_perfil_vazio_libera_todos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RADAR_EDITORES_PERFIL", raising=False)
    config = obter_config()
    assert config.editores_do_perfil() == frozenset()
    assert config.pode_editar_perfil("qualquer@exemplo.com")


@pytest.mark.parametrize("valor", ["", " ", ",", " , "])
def test_editores_do_perfil_so_com_separadores_e_vazio(
    monkeypatch: pytest.MonkeyPatch, valor: str
) -> None:
    monkeypatch.setenv("RADAR_EDITORES_PERFIL", valor)
    assert obter_config().pode_editar_perfil("qualquer@exemplo.com")


def test_editores_do_perfil_compara_sem_maiusculas_e_sem_espacos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RADAR_EDITORES_PERFIL", " Ana@Exemplo.com ,bia@exemplo.com,")
    config = obter_config()
    assert config.editores_do_perfil() == frozenset({"ana@exemplo.com", "bia@exemplo.com"})
    assert config.pode_editar_perfil("ANA@exemplo.com ")
    assert config.pode_editar_perfil("bia@exemplo.com")
    assert not config.pode_editar_perfil("caio@exemplo.com")
    assert not config.pode_editar_perfil("ana")
