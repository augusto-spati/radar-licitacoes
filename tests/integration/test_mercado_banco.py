"""Mapa de prospecção no banco: carga do CSV (upsert), listagem, rotas da API e o CLI."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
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
from radar.analise import carregar_config_ia
from radar.api.app import criar_app
from radar.editais import (
    LinhaIndicador,
    gravar_indicadores,
    ler_arquivo,
    listar_mercado,
    mercado_do_edital,
    registrar,
)
from radar.editais.mercado import LIMITE_BLOCO
from radar.editais.modelos import IndicadorMunicipio

RAIZ = Path(__file__).resolve().parents[2]
FICTICIOS = RAIZ / "tests" / "dados" / "mercado" / "indicadores_ficticios.csv"
HOJE = date(2026, 11, 29)


def _carregar(sessao: Session) -> None:
    gravar_indicadores(sessao, ler_arquivo(FICTICIOS))
    sessao.flush()


def _edital_em(sessao: Session, numero: str, municipio: str, uf: str = "SP") -> None:
    registro = _registro(numero, "Troca de hidrometro", uf=uf)
    registro["unidadeOrgao"]["municipioNome"] = municipio
    # A amostra traz o código de São Luís: sem ele, o cruzamento é pelo nome.
    registro["unidadeOrgao"]["codigoIbge"] = None
    registrar(sessao, [registro])


def test_upsert_por_ibge_e_ano(sessao: Session) -> None:
    _carregar(sessao)
    _carregar(sessao)

    assert sessao.scalar(select(func.count()).select_from(IndicadorMunicipio)) == 5
    vila = sessao.get(IndicadorMunicipio, (3599902, 2023))
    assert vila is not None
    assert vila.municipio_chave == "vila d agua ficticia"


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
    assert sem == {"municipio": None, "origem": None}
    assert com["origem"] == "orgao"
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


def _linha(codigo: int, nome: str, **campos: object) -> LinhaIndicador:
    base = LinhaIndicador(
        codigo_ibge=codigo, ano=2023, uf="SP", municipio=nome, fonte="SINISA 2023"
    )
    return replace(base, **campos)  # type: ignore[arg-type]


def test_data_em_bloco_do_prestador_e_generica_e_sai_do_filtro(sessao: Session) -> None:
    bloco = [
        _linha(3598000 + i, f"Bloco {i}", sigla_prestador="CFS", termino_delegacao=date(2027, 1, 1))
        for i in range(LIMITE_BLOCO)
    ]
    propria = _linha(
        3597999,
        "Com Data Própria",
        sigla_prestador="CFS",
        termino_delegacao=date(2027, 1, 1) - timedelta(days=1),
    )
    vencida = _linha(3597998, "Vencida", sigla_prestador="SAAE", termino_delegacao=date(2023, 5, 1))
    gravar_indicadores(sessao, [*bloco, propria, vencida])
    sessao.flush()

    todos = {m.municipio: m for m in listar_mercado(sessao, ["SP"], HOJE).municipios}
    assert todos["Bloco 0"].termino_generico
    assert todos["Bloco 0"].anos_ate_termino is None
    assert not todos["Com Data Própria"].termino_generico
    assert todos["Vencida"].delegacao_vencida
    vencendo = listar_mercado(sessao, ["SP"], HOJE, "vencimento", vence_em_anos=5)
    assert [m.municipio for m in vencendo.municipios] == ["Vencida", "Com Data Própria"]


def test_chave_repetida_no_arquivo_fica_a_ultima(sessao: Session) -> None:
    gravar_indicadores(
        sessao,
        [_linha(3597997, "Repetida", prestador="A"), _linha(3597997, "Repetida", prestador="B")],
    )
    sessao.flush()
    gravada = sessao.get(IndicadorMunicipio, (3597997, 2023))
    assert gravada is not None and gravada.prestador == "B"


def test_santa_barbara_d_oeste_casa_com_a_grafia_do_sinisa(sessao: Session) -> None:
    gravar_indicadores(
        sessao,
        [
            _linha(
                3597996,
                "Santa Bárbara D Oeste",
                perdas_distribuicao=Decimal(40),
                hidrometracao=Decimal(95),
                populacao_atendida=190_000,
            )
        ],
    )
    _edital_em(sessao, "sbo/2026", "Santa Bárbara d'Oeste")
    sessao.flush()

    (sbo,) = listar_mercado(sessao, ["SP"], HOJE).municipios
    assert sbo.editais_total == 1
    achado = mercado_do_edital(sessao, "pncp", "sbo/2026", None, HOJE)
    assert achado is not None and achado.municipio is not None
    assert achado.municipio.municipio == "Santa Bárbara D Oeste"


def test_codigo_ibge_do_pncp_vence_o_nome(sessao: Session) -> None:
    _carregar(sessao)
    registro = _registro("ibge/2026", "Troca de hidrometro")
    registro["unidadeOrgao"]["municipioNome"] = "Nome Que Não Casa"
    registro["unidadeOrgao"]["codigoIbge"] = "3599901"
    registrar(sessao, [registro])

    achado = mercado_do_edital(sessao, "pncp", "ibge/2026", None, HOJE)

    assert achado is not None and achado.municipio is not None
    assert (achado.municipio.municipio, achado.origem) == ("São José do Exemplo", "orgao")
    (sao_jose,) = [
        m for m in listar_mercado(sessao, ["SP"], HOJE).municipios if m.codigo_ibge == 3599901
    ]
    assert sao_jose.editais_total == 1


def _analise_com_municipio(sessao: Session, id_na_fonte: str, modelo: str, municipio: str) -> None:
    from radar.analise import AnaliseEdital

    sessao.add(
        AnaliseEdital(
            fonte="pncp",
            id_na_fonte=id_na_fonte,
            modelo=modelo,
            versao_prompt="v",
            hash_documentos="h",
            veredito="apto",
            incompleta=False,
            exigencias={},
            comparacao={"veredito": "apto", "itens": []},
            trechos=1,
            trechos_invalidos=0,
            achados_descartados=0,
            truncado=False,
            tokens_entrada=1,
            tokens_saida=1,
            custo_usd=0,
            criada_em=datetime(2026, 11, 27, 12, tzinfo=UTC),
            municipio_edital=municipio,
        )
    )
    sessao.flush()


def test_sem_municipio_do_orgao_usa_o_municipio_da_analise(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
) -> None:
    # Como a Sanepar: a fonte não traz município (nem código IBGE); a análise tirou do edital.
    _carregar(sessao)
    registro = _registro("sem-municipio/2026", "Troca de hidrometro")
    registro["unidadeOrgao"]["municipioNome"] = ""
    registro["unidadeOrgao"]["codigoIbge"] = None
    registrar(sessao, [registro])
    modelo = carregar_config_ia(RAIZ / "config" / "ia.toml").modelo_padrao
    _analise_com_municipio(sessao, "sem-municipio/2026", modelo, "Vila d'Água Fictícia")

    corpo = (
        _cliente(sessao, config_filtro).get("/api/mercado/editais/pncp~sem-municipio/2026").json()
    )

    assert corpo["origem"] == "edital"
    assert corpo["municipio"]["municipio"] == "Vila D'Água Fictícia"


def test_municipio_de_execucao_vence_o_do_orgao(sessao: Session) -> None:
    _carregar(sessao)
    _edital_em(sessao, "sede/2026", "São José do Exemplo")
    _analise_com_municipio(sessao, "sede/2026", "modelo-x", "Vila D'Água Fictícia")

    pela_analise = mercado_do_edital(sessao, "pncp", "sede/2026", "modelo-x", HOJE)
    sem_modelo = mercado_do_edital(sessao, "pncp", "sede/2026", None, HOJE)

    assert pela_analise is not None and pela_analise.municipio is not None
    assert (pela_analise.municipio.municipio, pela_analise.origem) == (
        "Vila D'Água Fictícia",
        "edital",
    )
    assert sem_modelo is not None and sem_modelo.origem == "orgao"
    assert mercado_do_edital(sessao, "pncp", "nao-existe", None, HOJE) is None
