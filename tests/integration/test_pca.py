"""PCA ("Vai sair"): gravação idempotente, órgãos-alvo, casamento com edital, API e CLI."""

import copy
import json
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from radar import cli
from radar.api.app import criar_app
from radar.comum import Base, fabrica_sessao
from radar.editais import Criterios, registrar
from radar.pca import Orgao, PcaBusca, PcaItem, alvos_pca, gravar_pca, marcar_publicados

RAIZ = Path(__file__).resolve().parent.parent.parent
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
SEMAE: list[dict[str, Any]] = json.loads(
    (RAIZ / "tests" / "dados" / "pca" / "itens-semae-rio-preto-2026.json").read_text(
        encoding="utf-8"
    )
)
SETORIZACAO = next(b for b in SEMAE if "Setoriza" in (b["descricao"] or ""))
FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 3, 10, 12, 0, tzinfo=FUSO)
CRITERIOS = Criterios(
    linhas={"perdas": ["vazamento", "setorizacao"], "redes": ["implantacao de rede"]},
    ufs=["SP", "PR"],
    modalidades=[6],
)
CNPJ_SEMAE = "04691691000178"
ORGAO = Orgao(CNPJ_SEMAE, "SERVICO MUNICIPAL AUTONOMO DE AGUA E ESGOTO", "SP", "Rio Preto")


def _registro(
    seq: int,
    objeto: str,
    cnpj: str = CNPJ_SEMAE,
    nome: str = "SERVICO MUNICIPAL AUTONOMO DE AGUA E ESGOTO",
    uf: str = "SP",
    publicacao: str = "2026-02-01T09:00:00",
    valor: float | None = 1000000.0,
) -> dict[str, Any]:
    r = copy.deepcopy(AMOSTRA)
    r["numeroControlePNCP"] = f"{cnpj}-1-{seq:06d}/2026"
    r["objetoCompra"] = objeto
    r["orgaoEntidade"]["cnpj"] = cnpj
    r["orgaoEntidade"]["razaoSocial"] = nome
    r["unidadeOrgao"]["ufSigla"] = uf
    r["unidadeOrgao"]["municipioNome"] = "São José do Rio Preto"
    r["dataPublicacaoPncp"] = publicacao
    r["valorTotalEstimado"] = valor
    return r


def _contar(sessao: Session) -> int:
    return sessao.scalar(select(func.count()).select_from(PcaItem)) or 0


def test_gravar_e_idempotente_e_tira_o_que_saiu_do_plano(sessao: Session) -> None:
    primeiro = gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA)
    assert primeiro.gravados > 0
    assert _contar(sessao) == primeiro.gravados

    de_novo = gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA + timedelta(days=7))
    assert de_novo.gravados == primeiro.gravados and de_novo.removidos == 0
    assert _contar(sessao) == primeiro.gravados

    # Marca de publicado sobrevive ao upsert.
    sessao.execute(
        text("UPDATE pca_item SET publicado_fonte = 'pncp', publicado_id_na_fonte = 'x'")
    )
    gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA)
    assert sessao.scalar(select(func.count()).where(PcaItem.publicado_fonte == "pncp")) == (
        primeiro.gravados
    )

    sem_setorizacao = [b for b in SEMAE if "Setoriza" not in (b["descricao"] or "")]
    terceiro = gravar_pca(sessao, ORGAO, 2026, {1: sem_setorizacao}, CRITERIOS, AGORA)
    assert terceiro.removidos == 1
    assert _contar(sessao) == primeiro.gravados - 1

    busca = sessao.get(PcaBusca, (CNPJ_SEMAE, 2026))
    assert busca is not None and busca.itens_lidos == len(sem_setorizacao)

    vazio = gravar_pca(sessao, ORGAO, 2026, {}, CRITERIOS, AGORA)
    assert vazio.gravados == 0 and _contar(sessao) == 0


def test_alvos_sao_os_orgaos_das_linhas_ou_de_agua_e_os_nunca_lidos_primeiro(
    sessao: Session,
) -> None:
    registrar(
        sessao,
        [
            _registro(1, "Pesquisa de vazamento"),
            _registro(2, "Compra de papel", cnpj="11111111000111", nome="SAAE DE ALGUM LUGAR"),
            _registro(3, "Pesquisa de vazamento", cnpj="22222222000122", nome="PREFEITURA X"),
            _registro(4, "Compra de papel", cnpj="33333333000133", nome="PREFEITURA Y"),
            _registro(5, "Pesquisa de vazamento", cnpj="44444444000144", nome="SAAE MA", uf="MA"),
        ],
    )

    alvos = alvos_pca(sessao, CRITERIOS, 2026, 10)
    assert [a.cnpj for a in alvos] == [CNPJ_SEMAE, "11111111000111", "22222222000122"]
    assert alvos[0].uf == "SP" and alvos[0].municipio == "São José do Rio Preto"

    gravar_pca(sessao, alvos[0], 2026, {}, CRITERIOS, AGORA)
    assert [a.cnpj for a in alvos_pca(sessao, CRITERIOS, 2026, 2)] == [
        "11111111000111",
        "22222222000122",
    ]
    # Outro ano: o SEMAE volta a ser nunca lido.
    assert alvos_pca(sessao, CRITERIOS, 2027, 1)[0].cnpj == CNPJ_SEMAE


def test_marcar_publicados_casa_mesmo_orgao_e_objeto_parecido(sessao: Session) -> None:
    gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA)
    registrar(
        sessao,
        [
            _registro(10, "Obras de setorização e integração de redes do sistema Alto Alegre"),
            # Outro órgão com o mesmo objeto não casa.
            _registro(11, "Obras de setorização e integração de redes", cnpj="22222222000122"),
            # Edital velho (antes de outubro do ano anterior) não casa.
            _registro(12, "Detecção de vazamento haste", publicacao="2025-06-01T09:00:00"),
        ],
    )

    marcados = marcar_publicados(sessao, CRITERIOS, AGORA)

    publicados = sessao.scalars(select(PcaItem).where(PcaItem.publicado_id_na_fonte.isnot(None)))
    assert marcados >= 1
    ids = {p.publicado_id_na_fonte for p in publicados}
    assert ids == {f"{CNPJ_SEMAE}-1-000010/2026"}
    assert marcar_publicados(sessao, CRITERIOS, AGORA) == 0  # nada novo


class _SessaoEmprestada:
    def __init__(self, sessao: Session) -> None:
        self._sessao = sessao

    def __enter__(self) -> Session:
        return self._sessao

    def __exit__(self, *_args: object) -> None:
        return None


@pytest.fixture
def config_filtro(tmp_path: Path) -> Path:
    caminho = tmp_path / "filtro.toml"
    caminho.write_text(
        'ufs = ["SP", "PR"]\nmodalidades = [6]\n\n'
        '[linhas]\nperdas = ["vazamento", "setorizacao"]\nredes = ["implantacao de rede"]\n',
        encoding="utf-8",
    )
    return caminho


def test_api_vai_sair_ordena_pela_data_e_filtra_uf(sessao: Session, config_filtro: Path) -> None:
    gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA)
    outro = Orgao("78079639000100", "SAAE de Ibiporã", "PR", "Ibiporã")
    gravar_pca(
        sessao,
        outro,
        2026,
        {1: [{**SETORIZACAO, "numeroItem": 1, "dataDesejada": "2026-04-01"}]},
        CRITERIOS,
        AGORA,
    )
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, config_filtro, relogio=lambda: AGORA))

    corpo = cliente.get("/api/vai-sair", params={"meses": 12}).json()
    datas = [i["data_desejada"] for i in corpo["itens"]]
    assert datas == sorted(datas)
    assert corpo["meses"] == 12 and corpo["lido_em"] is not None
    assert all("2025-12-10" <= d <= "2027-03-10" for d in datas)
    primeiro = corpo["itens"][0]
    assert set(primeiro) >= {"orgao_nome", "uf", "valor_estimado", "motivo", "publicado"}

    so_pr = cliente.get("/api/vai-sair", params={"uf": "PR"}).json()["itens"]
    assert {i["uf"] for i in so_pr} == {"PR"}

    curto = cliente.get("/api/vai-sair", params={"meses": 1}).json()["itens"]
    assert all(i["data_desejada"] <= "2026-04-10" for i in curto)
    assert cliente.get("/api/vai-sair", params={"meses": 0}).status_code == 422
    assert cliente.get("/api/vai-sair", params={"uf": "MA"}).status_code == 422


def _truncar(engine: Engine) -> None:
    tabelas = ", ".join(tabela.name for tabela in Base.metadata.sorted_tables)
    with engine.begin() as conexao:
        conexao.execute(text(f"TRUNCATE {tabelas} RESTART IDENTITY CASCADE"))


@pytest.fixture
def fabrica(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    fabrica = fabrica_sessao(engine)
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    monkeypatch.setattr(cli, "_agora", lambda: AGORA)
    yield fabrica
    _truncar(engine)


class _ClienteFalso:
    def __init__(self, planos: dict[tuple[str, int], dict[int, list[dict[str, Any]]]]) -> None:
        self._planos = planos
        self.requisicoes = 0
        self.pedidos: list[tuple[str, int]] = []

    def planos(self, cnpj: str, ano: int) -> dict[int, list[dict[str, Any]]]:
        self.pedidos.append((cnpj, ano))
        self.requisicoes += 1
        return self._planos.get((cnpj, ano), {})

    def fechar(self) -> None:
        return None


def test_cli_coletar_pca(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with fabrica() as sessao:
        registrar(sessao, [_registro(1, "Pesquisa de vazamento")])
        sessao.commit()
    falso = _ClienteFalso({(CNPJ_SEMAE, 2026): {1: SEMAE}})
    monkeypatch.setattr(cli, "_criar_cliente_pca", lambda: falso)

    resultado = CliRunner().invoke(
        cli.app,
        ["coletar", "pca", "--ano", "2026", "--limite", "5", "--config", str(config_filtro)],
    )

    assert resultado.exit_code == 0, resultado.output
    assert "pca: 1 órgãos lidos" in resultado.output
    assert falso.pedidos == [(CNPJ_SEMAE, 2026)]
    with fabrica() as sessao:
        assert _contar(sessao) > 0
        # O próprio edital de vazamento do órgão casa com o item de detecção de vazamento.
        assert sessao.scalar(select(func.count()).where(PcaItem.publicado_id_na_fonte.isnot(None)))
