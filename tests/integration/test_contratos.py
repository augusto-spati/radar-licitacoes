"""Coleta de contratos do PNCP no banco: checkpoint por dia, upsert, termos e a vencer."""

import copy
import json
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from radar import cli
from radar.coleta import (
    ClienteContratosPNCP,
    CriteriosContrato,
    ListaContratos,
    coletar_dias,
    consultar_termos,
    contratos_a_vencer,
    planejar_dias,
)
from radar.coleta.modelos import Contrato, ContratoColetaDia
from radar.comum import Base, fabrica_sessao

RAIZ = Path(__file__).resolve().parents[2]
DADOS = RAIZ / "tests" / "dados" / "pncp_contratos"
AGORA = datetime(2026, 11, 29, 6, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
HOJE = AGORA.date()
CRITERIOS = CriteriosContrato(
    linhas={"redes": ["rede de esgoto"], "perdas": ["hidrometro"]}, ufs=["SP"], extras=[]
)
SAAE = "48971139000109-2-000016/2025"
FUNDACAO = "60509015000101-2-003760/2026"


def _json(nome: str) -> Any:
    return json.loads((DADOS / nome).read_text(encoding="utf-8"))


def _pagina(registros: list[dict[str, Any]], total: int) -> httpx.Response:
    corpo = _json("contratos_pagina.json")
    corpo["data"], corpo["totalPaginas"] = registros, total
    return httpx.Response(200, json=corpo)


def _cliente(
    responder: Callable[[httpx.Request], httpx.Response], limite: int = 50
) -> tuple[ClienteContratosPNCP, list[httpx.Request]]:
    pedidos: list[httpx.Request] = []

    def anotar(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido)
        return responder(pedido)

    http = httpx.Client(transport=httpx.MockTransport(anotar))
    return ClienteContratosPNCP(http, limite, dormir=lambda _s: None), pedidos


def _por_dia(paginas: dict[tuple[str, str], httpx.Response]) -> Callable[..., httpx.Response]:
    def responder(pedido: httpx.Request) -> httpx.Response:
        if pedido.url.path.endswith("/termos"):
            return httpx.Response(200, json=_json("termos.json"))
        chave = (pedido.url.params["dataInicial"], pedido.url.params["pagina"])
        return paginas.get(chave, httpx.Response(204))

    return responder


def test_coleta_um_dia_em_duas_paginas_e_retoma_do_checkpoint(sessao: Session) -> None:
    registros = _json("contratos_pagina.json")["data"]
    roteiro = {
        ("20261128", "1"): _pagina(registros[:3], 2),
        ("20261128", "2"): _pagina(registros[3:], 2),
    }
    assert planejar_dias(sessao, [date(2026, 11, 28), date(2026, 11, 27)], AGORA) == 2
    assert planejar_dias(sessao, [date(2026, 11, 28)], AGORA) == 0

    # Orçamento de 1: lê só a página 1 do dia mais novo e para.
    cliente, _ = _cliente(_por_dia(roteiro), limite=1)
    resumo = coletar_dias(sessao, cliente, CRITERIOS, lambda: AGORA)
    assert resumo.orcamento_esgotado and resumo.paginas == 1 and resumo.dias_pendentes == 2
    dia = sessao.get(ContratoColetaDia, date(2026, 11, 28))
    assert dia is not None and dia.status == "pendente" and dia.proxima_pagina == 2

    cliente, pedidos = _cliente(_por_dia(roteiro))
    resumo = coletar_dias(sessao, cliente, CRITERIOS, lambda: AGORA)
    # Página 2 do dia 28 e o dia 27 (204: vazio).
    assert [(p.url.params["dataInicial"], p.url.params["pagina"]) for p in pedidos] == [
        ("20261128", "2"),
        ("20261127", "1"),
    ]
    assert resumo.dias_concluidos == 2 and resumo.dias_pendentes == 0
    assert set(sessao.scalars(select(ContratoColetaDia.status))) == {"concluida"}
    assert set(sessao.scalars(select(Contrato.id_pncp))) == {SAAE, FUNDACAO}
    dia = sessao.get(ContratoColetaDia, date(2026, 11, 28))
    assert dia is not None and dia.registros_lidos == len(registros)
    assert dia.registros_gravados == 2


def test_falha_do_pncp_marca_o_dia_e_para_a_rodada(sessao: Session) -> None:
    planejar_dias(sessao, [date(2026, 11, 28), date(2026, 11, 27)], AGORA)
    cliente, pedidos = _cliente(lambda _p: httpx.Response(503))
    resumo = coletar_dias(sessao, cliente, CRITERIOS, lambda: AGORA)
    assert resumo.falhas == 1
    assert len(pedidos) == 3  # as tentativas de um dia só
    dia = sessao.get(ContratoColetaDia, date(2026, 11, 28))
    assert dia is not None and dia.status == "falha" and "503" in (dia.erro or "")


def _gravar_saae(sessao: Session, vigencia_fim: str) -> None:
    registros = copy.deepcopy(_json("contratos_pagina.json")["data"])
    saae = next(r for r in registros if r["numeroControlePNCP"] == SAAE)
    saae["dataVigenciaFim"] = vigencia_fim
    planejar_dias(sessao, [date(2026, 11, 28)], AGORA)
    cliente, _ = _cliente(_por_dia({("20261128", "1"): _pagina([saae], 1)}))
    coletar_dias(sessao, cliente, CRITERIOS, lambda: AGORA)


def test_termos_prorrogam_e_o_upsert_nao_os_apaga(sessao: Session) -> None:
    # Vigência do contrato já vencida: os termos ainda são lidos (até 12 meses atrás).
    _gravar_saae(sessao, "2026-06-30")
    assert contratos_a_vencer(sessao, HOJE, 24).contratos == []

    cliente, pedidos = _cliente(_por_dia({}))
    resumo = consultar_termos(sessao, cliente, HOJE, 24, 10, lambda: AGORA)
    assert resumo.termos_consultados == 1
    assert pedidos[0].url.path == "/pncp-api/v1/orgaos/48971139000109/contratos/2025/16/termos"

    [vencer] = contratos_a_vencer(sessao, HOJE, 24).contratos
    assert vencer.vigencia_fim == date(2026, 6, 30)
    assert vencer.vigencia_fim_efetiva == date(2027, 11, 26)  # o último aditivo da fixture
    assert vencer.aditivos == 2 and vencer.termos_consultados
    assert vencer.link_pncp == "https://pncp.gov.br/app/contratos/48971139000109/2025/16"

    # Reconsulta só depois de 14 dias; a coleta do mesmo contrato não apaga os termos.
    cliente, pedidos = _cliente(_por_dia({}))
    consultar_termos(sessao, cliente, HOJE, 24, 10, lambda: AGORA + timedelta(days=1))
    assert pedidos == []
    sessao.execute(text("UPDATE contrato_coleta_dia SET status = 'pendente', proxima_pagina = 1"))
    _gravar_saae(sessao, "2026-07-31")
    contrato = sessao.get(Contrato, SAAE)
    assert contrato is not None
    sessao.refresh(contrato)
    assert contrato.vigencia_fim == date(2026, 7, 31)
    assert contrato.vigencia_fim_termos == date(2027, 11, 26) and contrato.aditivos == 2


def _ids(lista: ListaContratos) -> list[str]:
    return [c.id_pncp for c in lista.contratos]


def _contrato(id_pncp: str, uf: str, fim: date, **campos: Any) -> Contrato:
    dados: dict[str, Any] = {
        "id_pncp": id_pncp,
        "orgao_cnpj": "00000000000191",
        "orgao_nome": "SAAE Exemplo",
        "uf": uf,
        "municipio": "Exemplo",
        "ano": 2026,
        "sequencial": 1,
        "objeto": "Leitura de hidrômetros",
        "vigencia_fim": fim,
        "linhas": ["comercial"],
        "bruto": {},
        "primeiro_visto_em": AGORA,
        "atualizado_em": AGORA,
    }
    return Contrato(**(dados | campos))


def test_a_vencer_filtra_janela_e_uf_em_ordem(sessao: Session) -> None:
    sessao.add_all(
        [
            _contrato("a", "SP", HOJE + timedelta(days=400)),
            _contrato("b", "PR", HOJE + timedelta(days=100)),
            _contrato("c", "SP", HOJE + timedelta(days=30)),
            _contrato("d", "SP", HOJE - timedelta(days=1)),
            _contrato("e", "SP", HOJE + timedelta(days=800)),
        ]
    )
    sessao.flush()
    assert _ids(contratos_a_vencer(sessao, HOJE, 24)) == ["c", "b", "a"]
    assert _ids(contratos_a_vencer(sessao, HOJE, 6)) == ["c", "b"]
    assert _ids(contratos_a_vencer(sessao, HOJE, 24, ["SP"])) == ["c", "a"]
    cortada = contratos_a_vencer(sessao, HOJE, 24, limite=2)
    assert _ids(cortada) == ["c", "b"] and cortada.total == 3


def test_rescindido_aparece_primeiro_como_oportunidade(sessao: Session) -> None:
    sessao.add_all(
        [
            _contrato("vigente", "SP", HOJE + timedelta(days=30)),
            # Rescindido há 2 meses: a vigência original ainda iria até 2027.
            _contrato(
                "rescindido",
                "SP",
                HOJE + timedelta(days=300),
                rescindido_em=HOJE - timedelta(days=60),
                termos_consultados_em=AGORA,
            ),
            # Rescindido há mais de 12 meses: já não é novidade.
            _contrato("velho", "SP", HOJE + timedelta(days=300), rescindido_em=date(2025, 1, 1)),
        ]
    )
    sessao.flush()
    lista = contratos_a_vencer(sessao, HOJE, 24)
    assert _ids(lista) == ["rescindido", "vigente"]
    rescindido = lista.contratos[0]
    assert rescindido.rescindido_em == HOJE - timedelta(days=60)
    assert rescindido.vigencia_fim_efetiva == HOJE - timedelta(days=60)


def test_republicacao_conta_uma_vez(sessao: Session) -> None:
    fim = HOJE + timedelta(days=90)
    sessao.add_all(
        [
            _contrato(
                "pub-1",
                "SP",
                fim,
                numero="12/2026",
                fornecedor_cnpj="1",
                data_publicacao=date(2026, 3, 1),
            ),
            _contrato(
                "pub-2",
                "SP",
                fim,
                numero="12/2026",
                fornecedor_cnpj="1",
                data_publicacao=date(2026, 3, 9),
            ),
            _contrato("outro", "SP", fim, numero="13/2026", fornecedor_cnpj="1"),
        ]
    )
    sessao.flush()
    lista = contratos_a_vencer(sessao, HOJE, 24)
    assert sorted(_ids(lista)) == ["outro", "pub-2"] and lista.total == 2


def test_valor_atual_dos_termos_ou_acumulado(sessao: Session) -> None:
    fim = HOJE + timedelta(days=90)
    sessao.add_all(
        [
            _contrato("t", "SP", fim, valor_global=Decimal("100"), valor_termos=Decimal("150")),
            _contrato("a", "SP", fim, valor_global=Decimal("100"), valor_acumulado=Decimal("120")),
            _contrato(
                "igual", "SP", fim, valor_global=Decimal("100"), valor_acumulado=Decimal("100")
            ),
        ]
    )
    sessao.flush()
    valores = {
        c.id_pncp: (c.valor_original, c.valor_atual)
        for c in contratos_a_vencer(sessao, HOJE, 24).contratos
    }
    assert valores == {
        "t": (Decimal("100"), Decimal("150")),
        "a": (Decimal("100"), Decimal("120")),
        "igual": (Decimal("100"), None),
    }


def test_termos_priorizam_os_que_vencem_mais_cedo(sessao: Session) -> None:
    sessao.add_all(
        [
            _contrato("tarde", "SP", HOJE + timedelta(days=500), orgao_cnpj="3", sequencial=3),
            _contrato("cedo", "SP", HOJE + timedelta(days=20), orgao_cnpj="1", sequencial=1),
            # Vencido há 3 anos e nunca lido: pode ter sido prorrogado; entra depois dos vigentes.
            _contrato("antigo", "SP", HOJE - timedelta(days=3 * 365), orgao_cnpj="2", sequencial=2),
            _contrato("lido", "SP", HOJE + timedelta(days=10), termos_consultados_em=AGORA),
        ]
    )
    sessao.flush()
    cliente, pedidos = _cliente(lambda _p: httpx.Response(204))
    consultar_termos(sessao, cliente, HOJE, 24, 10, lambda: AGORA)
    orgaos = [p.url.path.split("/")[4] for p in pedidos]
    assert orgaos == ["1", "3", "2"]


def test_leitura_vazia_nao_apaga_a_prorrogacao(sessao: Session) -> None:
    _gravar_saae(sessao, "2026-06-30")
    cliente, _ = _cliente(_por_dia({}))
    consultar_termos(sessao, cliente, HOJE, 24, 10, lambda: AGORA)
    cliente, _ = _cliente(lambda _p: httpx.Response(404))
    consultar_termos(sessao, cliente, HOJE, 24, 10, lambda: AGORA + timedelta(days=15))
    contrato = sessao.get(Contrato, SAAE)
    assert contrato is not None
    assert contrato.vigencia_fim_termos == date(2027, 11, 26) and contrato.aditivos == 2
    assert contrato.termos_consultados_em == AGORA + timedelta(days=15)


# --- CLI ---------------------------------------------------------------------------------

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
        'ufs = ["SP"]\nmodalidades = [6]\n\n[linhas]\nperdas = ["hidrometro"]\n'
        '\n[contratos]\ntermos_extras = ["rede de esgoto"]\n',
        encoding="utf-8",
    )
    return caminho


def test_atualizar_com_pncp_contratos_reserva_os_termos(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registros = _json("contratos_pagina.json")["data"]
    roteiro = {("20261128", "1"): _pagina(registros, 1)}
    limites: list[int] = []
    anotados: list[list[httpx.Request]] = []

    def criar(limite: int) -> ClienteContratosPNCP:
        limites.append(limite)
        cliente, pedidos = _cliente(_por_dia(roteiro), limite)
        anotados.append(pedidos)
        return cliente

    monkeypatch.setattr(cli, "_criar_cliente_contratos", criar)
    resultado = runner.invoke(
        cli.app,
        [
            "atualizar",
            "--fontes",
            "pncp_contratos",
            "--contratos-dias",
            "2",
            "--contratos-limite",
            "5",
            "--contratos-termos",
            "2",
            "--config",
            str(config_filtro),
        ],
    )

    assert resultado.exit_code == 0, resultado.output
    assert limites == [3]  # 5 menos os 2 dos termos
    assert "contratos: 2 dias novos, 2 dias concluídos" in resultado.output
    assert resultado.output.strip().splitlines()[-1] == "resultado: sem falhas"
    caminhos = [p.url.path for pedidos in anotados for p in pedidos]
    assert caminhos.count("/api/consulta/v1/contratos") == 2
    assert sum(c.endswith("/termos") for c in caminhos) == 2  # os dois que vencem em 24 meses
    with fabrica() as sessao:
        assert set(sessao.scalars(select(Contrato.id_pncp))) == {SAAE, FUNDACAO}


def test_contratos_carregar_so_planeja_com_limite_zero(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        cli, "_criar_cliente_contratos", lambda limite: _cliente(_por_dia({}), limite)[0]
    )
    resultado = runner.invoke(
        cli.app,
        ["contratos", "carregar", "--dias", "30", "--limite", "0", "--config", str(config_filtro)],
    )
    assert resultado.exit_code == 0, resultado.output
    assert "30 dias novos, 0 dias concluídos" in resultado.output
    assert "30 dias pendentes, 0 requisições" in resultado.output


def test_atualizar_sem_fontes_nao_roda_os_contratos(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def proibido(limite: int) -> ClienteContratosPNCP:
        raise AssertionError("pncp_contratos só roda quando pedida em --fontes")

    monkeypatch.setattr(cli, "_criar_cliente_contratos", proibido)
    monkeypatch.setattr(cli, "_rodar_pncp", lambda *_args: 0)
    monkeypatch.setattr(cli, "_recusar_pncp_com_lease_vivo", lambda: None)
    resultado = runner.invoke(cli.app, ["atualizar", "--config", str(config_filtro)])
    assert resultado.exit_code == 0, resultado.output
    assert "contratos:" not in resultado.output


def test_falha_em_contratos_nao_vai_para_os_termos(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with fabrica() as sessao:
        sessao.add(_contrato("pendente", "SP", HOJE + timedelta(days=30)))
        sessao.commit()
    anotados: list[list[httpx.Request]] = []

    def criar(limite: int) -> ClienteContratosPNCP:
        cliente, pedidos = _cliente(lambda _p: httpx.Response(429), limite)
        anotados.append(pedidos)
        return cliente

    monkeypatch.setattr(cli, "_criar_cliente_contratos", criar)
    resultado = runner.invoke(
        cli.app, ["contratos", "atualizar", "--dias", "1", "--config", str(config_filtro)]
    )
    assert resultado.exit_code == 1, resultado.output
    caminhos = [p.url.path for pedidos in anotados for p in pedidos]
    assert caminhos == ["/api/consulta/v1/contratos"] * 3  # as 3 tentativas, nenhum /termos
    assert "resultado:" not in resultado.output  # não conta no alarme do coletor
