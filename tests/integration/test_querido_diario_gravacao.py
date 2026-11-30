"""Rodada do coletor do Querido Diário contra o banco, com a API simulada pelas fixtures reais."""

import json
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker
from test_api import _SessaoEmprestada
from typer.testing import CliRunner

from radar import cli
from radar.api.app import criar_app
from radar.coleta import AvisoDiario, ClienteQueridoDiario, coletar_querido_diario, listar_avisos
from radar.coleta.querido_diario import casar_pendentes
from radar.comum import fabrica_sessao

DADOS = Path(__file__).resolve().parents[1] / "dados" / "querido_diario"
AGORA = datetime(2026, 11, 29, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
LINHAS = {
    "perdas": ["vazamento", "hidrometro"],
    "redes": ["rede de esgoto", "ligacao de agua", "adutora"],
}
TEXTOS = {
    "3556206/2026-11-19": "valinhos-2026-11-19.txt",
    "3543907/2026-11-27": "rio-claro-2026-11-27.txt",
    "3545209/2026-11-09": "salto-2026-11-09.txt",
}


def _json(nome: str) -> Any:
    return json.loads((DADOS / nome).read_text(encoding="utf-8"))


class _ApiFalsa:
    """`/cities`, `/gazettes` (busca de perdas ou de redes pela consulta) e os textos."""

    def __init__(self, falhar_perdas: bool = False) -> None:
        self.falhar_perdas = falhar_perdas
        self.caminhos: list[str] = []

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.caminhos.append(pedido.url.path)
        if pedido.url.path == "/cities":
            return httpx.Response(200, json=_json("cidades.json"))
        if pedido.url.path == "/gazettes":
            consulta = pedido.url.params["querystring"]
            if "vazamento" in consulta:
                if self.falhar_perdas:
                    return httpx.Response(520)
                return httpx.Response(200, json=_json("busca-perdas.json"))
            return httpx.Response(200, json=_json("busca-redes.json"))
        chave = "/".join(pedido.url.path.strip("/").split("/")[:2])
        if chave in TEXTOS:
            return httpx.Response(200, content=(DADOS / TEXTOS[chave]).read_bytes())
        return httpx.Response(404)


def _cliente(api: _ApiFalsa) -> ClienteQueridoDiario:
    return ClienteQueridoDiario(
        httpx.Client(transport=httpx.MockTransport(api)), dormir=lambda _: None, tentativas=1
    )


def _edital_pncp(sessao: Session, id_: str, objeto: str, bruto: dict[str, Any]) -> None:
    sessao.execute(
        text(
            "INSERT INTO edital (fonte, id_na_fonte, objeto, orgao_nome, uf, municipio, "
            "modalidade_nome, situacao_original, situacao_normalizada, data_publicacao, "
            "data_atualizacao, bruto) VALUES ('pncp', :id, :objeto, 'DAEV', 'SP', 'Valinhos', "
            "'Concorrência', 'Divulgada', 'aberta', :pub, :pub, CAST(:bruto AS jsonb))"
        ),
        {
            "id": id_,
            "objeto": objeto,
            "pub": datetime(2026, 11, 22, 8, 0),
            "bruto": json.dumps(bruto),
        },
    )


def test_rodada_grava_avisos_sem_ruido_e_e_idempotente(sessao: Session) -> None:
    api = _ApiFalsa()
    resumo = coletar_querido_diario(sessao, _cliente(api), LINHAS, ["SP", "MG"], AGORA, dias=8)

    avisos = sessao.scalars(select(AvisoDiario).order_by(AvisoDiario.municipio)).all()
    assert {(a.municipio, a.tipo) for a in avisos} == {
        ("Lavínia", "extrato_contrato"),
        ("Rio Claro", "extrato_contrato"),
        ("Salto", "extrato_contrato"),
        ("Valinhos", "aviso_licitacao"),
    }
    valinhos = next(a for a in avisos if a.municipio == "Valinhos")
    assert (valinhos.linha, valinhos.termo, valinhos.uf) == ("redes", "adutora", "SP")
    assert valinhos.processo == "485/2026"
    assert valinhos.data_sessao == date(2026, 12, 15)
    assert valinhos.url_diario.endswith(".pdf")
    assert resumo.novos == 4 and resumo.falhas == 0
    # Só os diários que passaram no pré-filtro tiveram o texto baixado (os três com fixture).
    assert resumo.textos == 3

    de_novo = coletar_querido_diario(sessao, _cliente(_ApiFalsa()), LINHAS, ["SP"], AGORA, dias=8)
    assert de_novo.novos == 0
    assert sessao.scalar(select(func.count()).select_from(AvisoDiario)) == 4


def test_linha_que_falha_nao_derruba_as_outras(sessao: Session) -> None:
    resumo = coletar_querido_diario(
        sessao, _cliente(_ApiFalsa(falhar_perdas=True)), LINHAS, ["SP"], AGORA, dias=8
    )
    assert resumo.falhas == 1 and resumo.consultas == 2
    assert "perdas" in resumo.erros[0]
    assert {a.municipio for a in sessao.scalars(select(AvisoDiario))} == {
        "Lavínia",
        "Rio Claro",
        "Valinhos",
    }


def test_casa_com_edital_que_chega_depois(sessao: Session) -> None:
    coletar_querido_diario(sessao, _cliente(_ApiFalsa()), LINHAS, ["SP"], AGORA, dias=8)
    valinhos = sessao.scalars(select(AvisoDiario).where(AvisoDiario.municipio == "Valinhos")).one()
    assert valinhos.edital_id_na_fonte is None

    # O edital chega ao PNCP dias depois do diário: a próxima rodada casa.
    _edital_pncp(
        sessao,
        "46247808000101-1-000008/2026",
        "Execução de adutora de água tratada e rede de esgotos - Residencial Nova Valinhos",
        {"unidadeOrgao": {"codigoIbge": "3556206"}, "processo": "485/2026"},
    )
    assert casar_pendentes(sessao, AGORA) == 1
    sessao.refresh(valinhos)
    assert (valinhos.edital_fonte, valinhos.edital_id_na_fonte, valinhos.casamento) == (
        "pncp",
        "46247808000101-1-000008/2026",
        "processo",
    )


def test_listar_avisos_por_dias_e_uf(sessao: Session) -> None:
    coletar_querido_diario(sessao, _cliente(_ApiFalsa()), LINHAS, ["SP"], AGORA, dias=8)

    todos, cortada = listar_avisos(sessao, AGORA, dias=30)
    assert [a.data_diario for a in todos] == sorted((a.data_diario for a in todos), reverse=True)
    assert len(todos) == 4 and not cortada
    # O diário de 09/11 (Salto) foi registrado hoje: com `dias=2` ainda aparece, porque vale a
    # data mais nova entre a do diário e a do registro (diário raspado com atraso).
    assert len(listar_avisos(sessao, AGORA, dias=2)[0]) == 4
    # 40 dias depois, nem a data do diário nem a do registro entram na janela de 30.
    assert listar_avisos(sessao, AGORA + timedelta(days=40), dias=30)[0] == []
    assert listar_avisos(sessao, AGORA, dias=30, uf="MG")[0] == []
    # Corte: com limite 2 a lista avisa que havia mais.
    cortados, cortada = listar_avisos(sessao, AGORA, dias=30, limite=2)
    assert len(cortados) == 2 and cortada


def test_casamento_errado_por_objeto_e_refeito_quando_chega_o_processo(sessao: Session) -> None:
    coletar_querido_diario(sessao, _cliente(_ApiFalsa()), LINHAS, ["SP"], AGORA, dias=8)
    valinhos = sessao.scalars(select(AvisoDiario).where(AvisoDiario.municipio == "Valinhos")).one()
    valinhos.edital_fonte, valinhos.edital_id_na_fonte, valinhos.casamento = (
        "pncp",
        "errado",
        "objeto",
    )
    sessao.flush()
    _edital_pncp(
        sessao,
        "46247808000101-1-000008/2026",
        "Outro objeto qualquer",
        {"unidadeOrgao": {"codigoIbge": "3556206"}, "processo": "485/2026"},
    )
    casar_pendentes(sessao, AGORA)
    sessao.refresh(valinhos)
    assert (valinhos.edital_id_na_fonte, valinhos.casamento) == (
        "46247808000101-1-000008/2026",
        "processo",
    )


def test_revisto_sem_texto_nao_apaga_o_que_a_rodada_com_texto_achou(sessao: Session) -> None:
    coletar_querido_diario(sessao, _cliente(_ApiFalsa()), LINHAS, ["SP"], AGORA, dias=8)
    # Segunda rodada sem texto integral (max_textos=0): só o excerto da API.
    coletar_querido_diario(
        sessao, _cliente(_ApiFalsa()), LINHAS, ["SP"], AGORA, dias=8, max_textos=0
    )
    valinhos = sessao.scalars(select(AvisoDiario).where(AvisoDiario.municipio == "Valinhos")).all()
    assert len(valinhos) == 1
    assert valinhos[0].processo == "485/2026"


@pytest.fixture
def fabrica(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    """O CLI commita de verdade: limpa a tabela no fim em vez do savepoint."""
    fabrica = fabrica_sessao(engine)
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    monkeypatch.setattr(cli, "_agora", lambda: AGORA)
    yield fabrica
    with engine.begin() as conexao:
        conexao.execute(text("DELETE FROM aviso_diario"))


def _filtro(tmp_path: Path) -> Path:
    caminho = tmp_path / "filtro.toml"
    caminho.write_text(
        'ufs = ["SP"]\nmodalidades = [6]\n\n[linhas]\n'
        'perdas = ["vazamento", "hidrometro"]\nredes = ["rede de esgoto", "adutora"]\n',
        encoding="utf-8",
    )
    return caminho


def test_cli_coletar_querido_diario(
    fabrica: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(cli, "_criar_cliente_querido_diario", lambda: _cliente(_ApiFalsa()))
    saida = CliRunner().invoke(
        cli.app, ["coletar", "querido-diario", "--dias", "8", "--config", str(_filtro(tmp_path))]
    )
    assert saida.exit_code == 0, saida.output
    assert "2 buscas (0 com falha)" in saida.output
    assert "(3 novos)" in saida.output  # Salto, Valinhos e Lavínia (Rio Claro é "ligação")
    with fabrica() as sessao:
        assert sessao.scalar(select(func.count()).select_from(AvisoDiario)) == 3


def test_cli_sai_com_1_quando_todas_as_buscas_falham(
    fabrica: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class _TudoFalha(_ApiFalsa):
        def __call__(self, pedido: httpx.Request) -> httpx.Response:
            if pedido.url.path == "/gazettes":
                return httpx.Response(520)
            return super().__call__(pedido)

    monkeypatch.setattr(cli, "_criar_cliente_querido_diario", lambda: _cliente(_TudoFalha()))
    saida = CliRunner().invoke(
        cli.app, ["coletar", "querido-diario", "--config", str(_filtro(tmp_path))]
    )
    assert saida.exit_code == 1
    assert "falha: perdas" in saida.output


def test_api_avisos_diario(sessao: Session, tmp_path: Path) -> None:
    coletar_querido_diario(sessao, _cliente(_ApiFalsa()), LINHAS, ["SP"], AGORA, dias=8)
    _edital_pncp(
        sessao,
        "46247808000101-1-000008/2026",
        "Execução de adutora de água tratada e rede de esgotos",
        {"unidadeOrgao": {"codigoIbge": "3556206"}, "processo": "485/2026"},
    )
    casar_pendentes(sessao, AGORA)
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, _filtro(tmp_path), relogio=lambda: AGORA))

    corpo = cliente.get("/api/avisos-diario", params={"dias": 30}).json()
    assert corpo["atribuicao"] == (
        "Fonte: Querido Diário (Open Knowledge Brasil), licença CC-BY 4.0"
    )
    assert corpo["licenca_url"] == "https://creativecommons.org/licenses/by/4.0/deed.pt_BR"
    assert corpo["nota"].startswith("Só campos extraídos do diário")
    assert all("excerto" not in a for a in corpo["avisos"])
    assert corpo["cortada"] is False
    assert [a["municipio"] for a in corpo["avisos"]][0] == "Rio Claro"  # o diário mais novo
    valinhos = next(a for a in corpo["avisos"] if a["municipio"] == "Valinhos")
    assert valinhos["edital_id_publico"] == "pncp~46247808000101-1-000008/2026"
    # O objeto mostrado é o do edital (PNCP), nunca o do diário.
    assert valinhos["edital_objeto"] == "Execução de adutora de água tratada e rede de esgotos"
    assert valinhos["casamento"] == "processo"
    assert valinhos["data_sessao"] == "2026-12-15"
    assert valinhos["url_diario"].startswith("https://")

    assert (
        cliente.get("/api/avisos-diario", params={"uf": "MG"}).status_code == 422
    )  # fora do filtro
    assert cliente.get("/api/avisos-diario", params={"dias": 0}).status_code == 422


# Diário sintético com os casos da re-revisão: um aviso bom no meio de atos com pessoa física.
_DIARIO_PESSOAS = (
    "SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO\n\n"
    "AVISO DE LICITAÇÃO\nPregão Eletrônico nº 21/2026. Objeto: execução de rede de esgoto no "
    "bairro Jardim. Sessão em 15/12/2026.\n\n"
    "Portaria nº 12/2026 - O Diretor concede gratificação a JOSÉ ALVES, RG 12.345.678 - 9, "
    "encarregado de rede de esgoto.\n\n"
    "EXTRATO DO CONTRATO Nº 6/2026\nContratada: JOÃO DA SILVA PEREIRA, CPF 123.456.789–01. "
    "Objeto: reparo de rede de esgoto.\n\n"
    "TERMO DE RATIFICAÇÃO\nRATIFICO a dispensa nº 3/2026 em favor de MARIA SOUZA, "
    "CPF 123 . 456 . 789 - 01, para reparo de rede de esgoto.\n"
)
_EXCERTOS_PESSOAS = [
    "Objeto: execução de rede de esgoto no bairro Jardim",
    "gratificação a JOSÉ ALVES, RG 12.345.678 - 9, encarregado de rede de esgoto",
    "Objeto: reparo de rede de esgoto",
    "MARIA SOUZA, CPF 123 . 456 . 789 - 01, para reparo de rede de esgoto",
]


class _ApiPessoas(_ApiFalsa):
    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        if pedido.url.path == "/gazettes":
            if "esgoto" not in pedido.url.params["querystring"]:
                return httpx.Response(200, json={"total_gazettes": 0, "gazettes": []})
            gazeta = {
                "territory_id": "3545209",
                "territory_name": "Salto",
                "state_code": "SP",
                "date": "2026-11-25",
                "scraped_at": "2026-11-26T01:00:00",
                "url": "https://data.queridodiario.ok.org.br/3545209/2026-11-25/p.pdf",
                "txt_url": "https://data.queridodiario.ok.org.br/3545209/2026-11-25/p.txt",
                "excerpts": _EXCERTOS_PESSOAS,
                "is_extra_edition": False,
            }
            return httpx.Response(200, json={"total_gazettes": 1, "gazettes": [gazeta]})
        if pedido.url.path.endswith("/p.txt"):
            return httpx.Response(200, content=_DIARIO_PESSOAS.encode("utf-8"))
        return super().__call__(pedido)


def test_nenhum_nome_nem_documento_chega_a_api(sessao: Session, tmp_path: Path) -> None:
    linhas = {"redes": ["rede de esgoto"]}
    resumo = coletar_querido_diario(sessao, _cliente(_ApiPessoas()), linhas, ["SP"], AGORA, dias=8)
    assert resumo.textos == 1
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, _filtro(tmp_path), relogio=lambda: AGORA))
    resposta = cliente.get("/api/avisos-diario", params={"dias": 30})
    corpo = resposta.json()

    # Só o aviso de licitação fica; os três atos com pessoa física não são gravados.
    assert [(a["tipo"], a["numero_modalidade"]) for a in corpo["avisos"]] == [
        ("aviso_licitacao", "21/2026")
    ]
    assert corpo["avisos"][0]["orgao"] in {"SAAE", "Serviço Autônomo de Água e Esgoto"}
    assert "objeto" not in corpo["avisos"][0]
    texto = resposta.text
    for nome in ("JOS", "ALVES", "JOÃO", "JO\u00c3O", "SILVA", "MARIA", "SOUZA", "PEREIRA"):
        assert nome not in texto
    for numero in ("123", "456", "789", "12.345.678"):
        assert numero not in texto
