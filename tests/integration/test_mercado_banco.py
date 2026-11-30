"""Mapa de prospecção no banco: carga do CSV (upsert), listagem, rotas da API e o CLI."""

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import cast

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker
from test_api import AGORA, _registro, _SessaoEmprestada
from test_api import config_filtro as config_filtro  # noqa: F401 (fixture)
from test_cli import fabrica as fabrica  # noqa: F401 (fixture)
from typer.testing import CliRunner

from radar import cli
from radar.api.app import criar_app
from radar.editais import gravar_indicadores, ler_arquivo, listar_mercado, registrar
from radar.editais.modelos import IndicadorMunicipio

FICTICIOS = Path(__file__).resolve().parents[1] / "dados" / "mercado" / "indicadores_ficticios.csv"
HOJE = date(2026, 11, 29)


def _carregar(sessao: Session) -> None:
    gravar_indicadores(sessao, ler_arquivo(FICTICIOS))
    sessao.flush()


def _edital_em(sessao: Session, numero: str, municipio: str, uf: str = "SP") -> None:
    registro = _registro(numero, "Troca de hidrometro", uf=uf)
    registro["unidadeOrgao"]["municipioNome"] = municipio
    registrar(sessao, [registro])


def test_upsert_por_ibge_e_ano(sessao: Session) -> None:
    _carregar(sessao)
    _carregar(sessao)

    assert sessao.scalar(select(func.count()).select_from(IndicadorMunicipio)) == 5
    vila = sessao.get(IndicadorMunicipio, (3599902, 2023))
    assert vila is not None
    assert vila.municipio_chave == "vila dagua ficticia"


def test_lista_o_ano_mais_recente_com_editais_do_municipio(sessao: Session) -> None:
    _carregar(sessao)
    _edital_em(sessao, "a/2026", "SAO JOSE DO EXEMPLO")
    _edital_em(sessao, "b/2026", "São José do Exemplo")
    _edital_em(sessao, "c/2026", "São José do Exemplo", uf="PR")  # outra UF: não conta

    mercado = listar_mercado(sessao, ["SP", "PR"], HOJE)

    assert mercado.total == 3
    nomes = [m.municipio for m in mercado.municipios]
    assert nomes[0] == "São José do Exemplo"
    sao_jose = mercado.municipios[0]
    assert sao_jose.ano == 2023
    assert sao_jose.editais_total == 2
    assert sao_jose.potencial is not None and sao_jose.potencial > 70


def test_filtro_de_vencimento_e_limite(sessao: Session) -> None:
    _carregar(sessao)

    vencendo = listar_mercado(sessao, ["SP", "PR", "PE"], HOJE, "vencimento", vence_em_anos=2)
    assert [m.municipio for m in vencendo.municipios] == [
        "Recanto Inventado",
        "Vila D'Água Fictícia",
    ]
    assert vencendo.municipios[0].anos_ate_termino is not None
    assert vencendo.municipios[0].anos_ate_termino < 0

    cortado = listar_mercado(sessao, ["SP", "PR", "PE"], HOJE, limite=1)
    assert (cortado.total, len(cortado.municipios)) == (4, 1)


def _cliente(sessao: Session, config: Path) -> TestClient:
    fabrica_api = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    return TestClient(criar_app(fabrica_api, config, relogio=lambda: AGORA))


def test_api_mercado_filtra_uf_e_ordena(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
) -> None:
    _carregar(sessao)
    cliente = _cliente(sessao, config_filtro)

    r = cliente.get("/api/mercado", params={"uf": "SP", "ordenar": "hidrometracao"})

    assert r.status_code == 200
    corpo = r.json()
    assert corpo["total"] == 2
    primeiro = corpo["municipios"][0]
    assert primeiro["municipio"] == "São José do Exemplo"
    assert primeiro["hidrometracao"] == "72.1"
    assert primeiro["fonte"] == "SINISA 2023"
    # PE não está no filtro do teste: 422 da validação do enum.
    assert cliente.get("/api/mercado", params={"uf": "PE"}).status_code == 422
    assert cliente.get("/api/mercado", params={"ordenar": "nome"}).status_code == 422


def test_api_mercado_do_edital(sessao: Session, config_filtro: Path) -> None:  # noqa: F811
    _carregar(sessao)
    _edital_em(sessao, "com/2026", "Vila d'Agua Ficticia")
    _edital_em(sessao, "sem/2026", "Cidade Sem Dado")
    cliente = _cliente(sessao, config_filtro)

    com = cliente.get("/api/mercado/editais/pncp~com/2026").json()
    sem = cliente.get("/api/mercado/editais/pncp~sem/2026").json()

    assert com["municipio"]["perdas_distribuicao"] == "22.0"
    assert com["municipio"]["termino_delegacao"] == "2028-06-01"
    assert sem == {"municipio": None}
    assert cliente.get("/api/mercado/editais/pncp~nao-existe").status_code == 404


def test_cli_carrega_so_as_ufs_do_filtro(
    fabrica: sessionmaker[Session],  # noqa: F811
    tmp_path: Path,
) -> None:
    config = tmp_path / "filtro.toml"
    config.write_text('ufs = ["SP"]\nmodalidades = [6]\n\n[linhas]\nperdas = ["x"]\n', "utf-8")

    r = CliRunner().invoke(
        cli.app, ["mercado", "carregar", "--arquivo", str(FICTICIOS), "--config", str(config)]
    )

    assert r.exit_code == 0, r.output
    assert "5 linhas válidas, 3 gravadas" in r.output
    with fabrica() as sessao:
        ufs = set(sessao.scalars(select(IndicadorMunicipio.uf)))
    assert ufs == {"SP"}


def test_cli_csv_sem_colunas_sai_com_erro(
    fabrica: sessionmaker[Session],  # noqa: F811
    tmp_path: Path,
) -> None:
    ruim = tmp_path / "ruim.csv"
    ruim.write_text("a,b\n1,2\n", "utf-8")

    r = CliRunner().invoke(cli.app, ["mercado", "carregar", "--arquivo", str(ruim)])

    assert r.exit_code == 2
