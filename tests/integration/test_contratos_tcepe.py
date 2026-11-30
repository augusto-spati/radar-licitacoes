"""Contratos da Compesa pelo TCE-PE na tabela `contrato`: filtro, contratada, página e CLI."""

import json
from collections.abc import Callable, Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from radar import cli
from radar.api.modelos import contratos_a_vencer_out
from radar.coleta import (
    ClienteContratosPNCP,
    ClienteTcepe,
    CriteriosContrato,
    coletar_compesa,
    consultar_termos,
    contratos_a_vencer,
)
from radar.coleta.contratos_tcepe import CNPJ_COMPESA, interpretar_instrumento
from radar.coleta.modelos import Contrato
from radar.comum import Base, fabrica_sessao

RAIZ = Path(__file__).resolve().parents[2]
DADOS = RAIZ / "tests" / "dados" / "tcepe_compesa"
AGORA = datetime(2026, 11, 30, 6, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
HOJE = AGORA.date()
CRITERIOS = CriteriosContrato(
    linhas={
        "redes": ["rede de distribuicao", "sistema de esgotamento"],
        "comercial": ["corte", "religacao"],
    },
    ufs=["PE"],
)
# Os três contratos em execução da fixture que casam (os outros: ata, convênio, rescindido,
# fim de vigência, natureza "Compras" e objetos fora destas linhas).
CASAM = {"tcepe:60057332", "tcepe:60061482", "tcepe:60061598"}
URL = "https://sistemas.tcepe.tc.br/DadosAbertos"


def _json(nome: str) -> Any:
    return json.loads((DADOS / nome).read_text(encoding="utf-8"))


def _latin1(corpo: Any) -> bytes:
    return json.dumps(corpo, ensure_ascii=False).encode("iso-8859-1", errors="replace")


def _responder(pedidos: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido)
        if pedido.url.path.endswith("Remessa_InstrumentoJuridico!json"):
            return httpx.Response(200, content=_latin1(_json("instrumentos_802.json")))
        if pedido.url.path.endswith("Remessa_InstrumentoJuridicoParticipantes!json"):
            if pedido.url.params["instrumentoJuridicoIdId"] == "60061482":
                return httpx.Response(200, content=_latin1(_json("participantes_60061482.json")))
            vazio = {"resposta": {"status": "OK", "limiteResultado": "100000", "conteudo": []}}
            return httpx.Response(200, content=_latin1(vazio))
        return httpx.Response(404)

    return responder


def _cliente() -> tuple[ClienteTcepe, list[httpx.Request]]:
    pedidos: list[httpx.Request] = []
    http = httpx.Client(base_url=URL, transport=httpx.MockTransport(_responder(pedidos)))
    return ClienteTcepe(http, pausa_s=0), pedidos


def _registros() -> list[dict[str, Any]]:
    conteudo: list[dict[str, Any]] = _json("instrumentos_802.json")["resposta"]["conteudo"]
    return conteudo


def test_filtro_fica_com_os_contratos_em_execucao_das_linhas() -> None:
    linhas = [li for r in _registros() if (li := interpretar_instrumento(r, CRITERIOS))]
    assert {li["id_pncp"] for li in linhas} == CASAM
    corte = next(li for li in linhas if li["id_pncp"] == "tcepe:60061482")
    assert corte["fonte"] == "tcepe"
    assert corte["orgao_cnpj"] == CNPJ_COMPESA
    assert corte["uf"] == "PE"
    assert corte["linhas"] == ["comercial"]
    assert corte["vigencia_fim"] == date(2027, 6, 16)
    assert corte["sequencial"] == 60061482


def test_sem_pe_nas_ufs_nada_fica() -> None:
    so_sp = CriteriosContrato(linhas=CRITERIOS.linhas, ufs=["SP"])
    assert [r for r in _registros() if interpretar_instrumento(r, so_sp)] == []


def test_coleta_grava_le_a_contratada_e_nao_apaga_na_releitura(sessao: Session) -> None:
    cliente, pedidos = _cliente()
    resumo = coletar_compesa(sessao, cliente, CRITERIOS, lambda: AGORA, 10, HOJE)
    assert (resumo.lidos, resumo.gravados, resumo.falhas) == (10, 3, 0)
    assert resumo.contratadas == 1  # só a fixture do 60061482 tem participante
    caminhos = [p.url.path for p in pedidos]
    assert caminhos.count("/DadosAbertos/Remessa_InstrumentoJuridico!json") == 1
    corte = sessao.get(Contrato, "tcepe:60061482")
    assert corte is not None
    assert (corte.fornecedor_cnpj, corte.fornecedor_nome) == (
        "07192861000168",
        "ENORSUL SERVICOS EM SANEAMENTO LTDA.",
    )

    # Releitura sem contratadas: o upsert não apaga a contratada já lida.
    cliente, _ = _cliente()
    coletar_compesa(sessao, cliente, CRITERIOS, lambda: AGORA, 0, HOJE)
    sessao.expire_all()
    corte = sessao.get(Contrato, "tcepe:60061482")
    assert corte is not None
    assert corte.fornecedor_nome == "ENORSUL SERVICOS EM SANEAMENTO LTDA."


def test_na_pagina_com_fonte_tcepe_e_fora_dos_termos_do_pncp(sessao: Session) -> None:
    cliente, _ = _cliente()
    coletar_compesa(sessao, cliente, CRITERIOS, lambda: AGORA, 10, HOJE)

    lista = contratos_a_vencer(sessao, HOJE, 24)
    assert {c.id_pncp for c in lista.contratos} == CASAM
    saida = contratos_a_vencer_out(lista, HOJE, 24, 1000)
    corte = next(c for c in saida.contratos if c.id_pncp == "tcepe:60061482")
    assert corte.fonte == "TCE-PE"
    assert corte.termos_consultados is False  # vigência informada pela Compesa: a confirmar
    assert corte.link_pncp.startswith(f"{URL}/Remessa_InstrumentoJuridico!json?")
    assert "unidadeJurisdicionadaId=802" in corte.link_pncp

    def proibido(_pedido: httpx.Request) -> httpx.Response:
        raise AssertionError("contrato do TCE-PE não tem termos no PNCP")

    pncp = ClienteContratosPNCP(
        httpx.Client(transport=httpx.MockTransport(proibido)), 50, dormir=lambda _s: None
    )
    resumo = consultar_termos(sessao, pncp, HOJE, 24, 10, lambda: AGORA)
    assert resumo.termos_consultados == 0


def test_falha_do_tcepe_conta_e_nao_grava(sessao: Session) -> None:
    http = httpx.Client(
        base_url=URL, transport=httpx.MockTransport(lambda _p: httpx.Response(403, text="nao"))
    )
    resumo = coletar_compesa(
        sessao, ClienteTcepe(http, pausa_s=0), CRITERIOS, lambda: AGORA, 10, HOJE
    )
    assert resumo.falhas == 1
    assert sessao.scalars(select(Contrato)).all() == []


runner = CliRunner()


@pytest.fixture
def fabrica(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    fabrica = fabrica_sessao(engine)
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    monkeypatch.setattr(cli, "_agora", lambda: AGORA)
    monkeypatch.setattr(cli, "fontes_retrato", lambda: {})
    monkeypatch.delenv("RADAR_FILA", raising=False)
    yield fabrica
    tabelas = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as conexao:
        conexao.execute(text(f"TRUNCATE {tabelas} RESTART IDENTITY CASCADE"))


@pytest.fixture
def config_filtro(tmp_path: Path) -> Path:
    caminho = tmp_path / "filtro.toml"
    caminho.write_text(
        'ufs = ["PE"]\nmodalidades = [6]\n\n[linhas]\ncomercial = ["corte"]\n',
        encoding="utf-8",
    )
    return caminho


def test_cli_tcepe_compesa(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pedidos: list[list[httpx.Request]] = []

    def criar() -> ClienteTcepe:
        cliente, anotados = _cliente()
        pedidos.append(anotados)
        return cliente

    monkeypatch.setattr(cli, "_criar_cliente_tcepe_contratos", criar)
    resultado = runner.invoke(
        cli.app,
        ["contratos", "tcepe-compesa", "--limite", "1", "--config", str(config_filtro)],
    )
    assert resultado.exit_code == 0, resultado.output
    assert "contratos tcepe-compesa: 10 instrumentos lidos, 2 gravados" in resultado.output
    assert len(pedidos[0]) == 2  # instrumentos + uma contratada (o limite)
    with fabrica() as sessao:
        assert set(sessao.scalars(select(Contrato.fonte))) == {"tcepe"}


def test_atualizar_so_roda_o_tcepe_quando_pedido(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def proibido() -> ClienteTcepe:
        raise AssertionError("tcepe_compesa só roda quando pedida")

    monkeypatch.setattr(cli, "_criar_cliente_tcepe_contratos", proibido)
    monkeypatch.setattr(cli, "_rodar_pncp", lambda *_args: 0)
    monkeypatch.setattr(cli, "_recusar_pncp_com_lease_vivo", lambda: None)
    resultado = runner.invoke(cli.app, ["atualizar", "--config", str(config_filtro)])
    assert resultado.exit_code == 0, resultado.output
    assert "tcepe-compesa" not in resultado.output

    monkeypatch.setattr(cli, "_criar_cliente_tcepe_contratos", lambda: _cliente()[0])
    resultado = runner.invoke(
        cli.app, ["atualizar", "--fontes", "tcepe_compesa", "--config", str(config_filtro)]
    )
    assert resultado.exit_code == 0, resultado.output
    assert "contratos tcepe-compesa: 10 instrumentos lidos" in resultado.output
