"""GET /api/contestaveis/{id}: pontos, prazo e minuta calculados na leitura."""

import copy
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from radar.analise import AnaliseEdital, DocumentoEdital, carregar_config_ia
from radar.api.app import criar_app
from radar.editais import registrar

RAIZ = Path(__file__).resolve().parent.parent.parent
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
AGORA = datetime(2026, 11, 30, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
NUMERO = "78200482000110-1-000298/2026"
ROTA = f"/api/contestaveis/pncp~{NUMERO}"


class _SessaoEmprestada:
    def __init__(self, sessao: Session) -> None:
        self._sessao = sessao

    def __enter__(self) -> Session:
        return self._sessao

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        erro: BaseException | None,
        pilha: TracebackType | None,
    ) -> None:
        return None


@pytest.fixture
def cliente(sessao: Session, tmp_path: Path) -> TestClient:
    filtro = tmp_path / "filtro.toml"
    filtro.write_text(
        'ufs = ["SP", "PR"]\nmodalidades = [6]\n\n[linhas]\nperdas = ["vazamento"]\n',
        encoding="utf-8",
    )
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    return TestClient(criar_app(fabrica, filtro, relogio=lambda: AGORA))


def _registrar(sessao: Session, situacao: int = 1, orgao: str | None = None) -> None:
    registro = copy.deepcopy(AMOSTRA)
    registro["numeroControlePNCP"] = NUMERO
    registro["objetoCompra"] = "Pesquisa de vazamento"
    registro["dataAberturaProposta"] = "2026-11-20T08:00:00"
    registro["dataEncerramentoProposta"] = "2026-12-09T11:00:00"
    registro["valorTotalEstimado"] = 1000000.0
    registro["situacaoCompraId"] = situacao
    if orgao is not None:
        registro["orgaoEntidade"]["razaoSocial"] = orgao
    registrar(sessao, [registro])


def _analisar(sessao: Session, exigencias: dict[str, Any]) -> None:
    modelo = carregar_config_ia(RAIZ / "config" / "ia.toml").modelo_padrao
    quando = datetime(2026, 11, 27, 12, tzinfo=UTC)
    sessao.add_all(
        [
            AnaliseEdital(
                fonte="pncp",
                id_na_fonte=NUMERO,
                modelo=modelo,
                versao_prompt="abc123def456",
                hash_documentos="h",
                veredito="verificar",
                incompleta=False,
                exigencias=exigencias,
                comparacao={"veredito": "verificar", "itens": []},
                trechos=1,
                trechos_invalidos=0,
                achados_descartados=0,
                truncado=False,
                tokens_entrada=10,
                tokens_saida=5,
                custo_usd=0,
                criada_em=quando,
            ),
            DocumentoEdital(
                fonte="pncp",
                id_na_fonte=NUMERO,
                sequencial=1,
                titulo="edital.pdf",
                tipo_nome="Edital",
                url="https://pncp.gov.br/arquivos/1",
                sha256="s",
                paginas=12,
                pagina_inicial=1,
                status="extraido",
                baixado_em=quando,
            ),
            DocumentoEdital(
                fonte="pncp",
                id_na_fonte=NUMERO,
                sequencial=2,
                titulo="termo de referencia.pdf",
                tipo_nome="Termo de Referência",
                url="https://pncp.gov.br/arquivos/2",
                sha256="t",
                paginas=5,
                pagina_inicial=13,
                status="extraido",
                baixado_em=quando,
            ),
        ]
    )
    sessao.flush()


def test_404_para_edital_desconhecido(cliente: TestClient) -> None:
    assert cliente.get(ROTA).status_code == 404
    assert cliente.get("/api/contestaveis/sem-fonte").status_code == 404


def test_sem_analise_devolve_so_o_prazo(cliente: TestClient, sessao: Session) -> None:
    _registrar(sessao)

    corpo = cliente.get(ROTA).json()

    assert corpo["analisado"] is False
    assert corpo["pontos_contestaveis"] == [] and corpo["minuta"] is None
    # A sessão é o encerramento das propostas (09/12), não o início do recebimento (20/11).
    assert corpo["prazo"]["data_sessao"] == "2026-12-09T11:00:00"
    assert corpo["prazo"]["origem_sessao"] == "encerramento"
    assert corpo["prazo"]["data_segura"] == "2026-12-03"
    assert corpo["minuta_indisponivel"] is None
    assert corpo["prazo"]["data_limite"] == "2026-12-04"
    assert corpo["prazo"]["dias_uteis_restantes"] == 5 and corpo["prazo"]["vencido"] is False
    assert corpo["regime"] == "lei_14133"
    assert [(o["regime"], o["data_limite"]) for o in corpo["prazo"]["opcoes"]] == [
        ("lei_14133", "2026-12-04")
    ]


def test_pontos_com_evidencia_na_pagina_do_pdf_e_minuta(
    cliente: TestClient, sessao: Session
) -> None:
    _registrar(sessao)
    _analisar(
        sessao,
        {
            "consorcio": {"valor": "vedado", "trecho": "vedado o consórcio", "pagina": 5},
            "patrimonio_liquido_minimo": {
                "numero": "200000",
                "trecho": "patrimônio líquido mínimo de R$ 200.000,00",
                "pagina": 15,
            },
        },
    )

    resposta = cliente.get(ROTA)
    assert resposta.status_code == 200
    corpo = resposta.json()

    assert corpo["analisado"] is True and corpo["id_publico"] == f"pncp~{NUMERO}"
    pontos = {p["id"]: p for p in corpo["pontos_contestaveis"]}
    assert set(pontos) == {"capital-pl-acima-10", "consorcio-vedado"}
    pl = pontos["capital-pl-acima-10"]
    # Pelo valor do cadastro a tese é média; a tela mostra a origem do argumento (a lei).
    assert (pl["forca"], pl["origem"]) == ("media", "lei") and "20%" in pl["resumo"]
    assert "confira a base" in pl["ressalva"]
    # Página 15 do texto juntado = página 3 do segundo documento.
    assert pl["evidencias"] == [
        {
            "campo": "patrimonio_liquido_minimo",
            "trecho": "patrimônio líquido mínimo de R$ 200.000,00",
            "documento": "termo de referencia.pdf",
            "pagina": 3,
        }
    ]
    assert pl["fundamentos"][0]["texto"] == "art. 69, § 4º, da Lei nº 14.133/2021"
    assert pl["fundamentos"][0]["status"] == "verificado"
    assert pontos["consorcio-vedado"]["tipo_pedido"] == "esclarecimento"
    minuta = corpo["minuta"]
    assert minuta.startswith("# Rascunho — revisão jurídica obrigatória antes de protocolar")
    assert "> termo de referencia.pdf" in minuta and "(página 3)" in minuta
    assert "Limite estimado: 04/12/2026" in minuta and "Data segura para protocolar" in minuta
    assert corpo["minuta_indisponivel"] is None
    assert corpo["minuta_arquivo"] == "minuta-pncp-78200482000110-1-000298-2026.md"
    assert cliente.get(ROTA.replace("/2026", "%2F2026")).json() == corpo


CONSORCIO_VEDADO = {
    "consorcio": {
        "valor": "vedado",
        "trecho": "É vedada a participação de empresas reunidas em consórcio.",
        "pagina": 5,
    }
}


def test_edital_que_nao_esta_aberto_nao_tem_minuta_e_a_resposta_diz_por_que(
    cliente: TestClient, sessao: Session
) -> None:
    _registrar(sessao, situacao=3)
    _analisar(sessao, CONSORCIO_VEDADO)

    corpo = cliente.get(ROTA).json()

    assert [p["id"] for p in corpo["pontos_contestaveis"]] == ["consorcio-vedado"]
    assert corpo["minuta"] is None
    assert corpo["minuta_indisponivel"] == "Minuta indisponível: o edital não está aberto."


def test_prazo_vencido_nao_gera_minuta_e_a_resposta_diz_quando_encerrou(
    sessao: Session, tmp_path: Path
) -> None:
    """Produção, 30/11/2026: três minutas saíam com o prazo já vencido, e o aviso ficava só
    nas notas internas. Sessão em 09/12, limite estimado em 04/12; no dia 07/12 não há peça."""
    filtro = tmp_path / "filtro.toml"
    filtro.write_text('ufs = ["SP"]\nmodalidades = [6]\n\n[linhas]\nx = ["y"]\n', encoding="utf-8")
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    depois = datetime(2026, 12, 7, 9, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
    no_dia = datetime(2026, 12, 4, 18, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
    _registrar(sessao)
    _analisar(sessao, CONSORCIO_VEDADO)

    corpo = TestClient(criar_app(fabrica, filtro, relogio=lambda: depois)).get(ROTA).json()

    assert corpo["prazo"]["vencido"] is True and corpo["prazo"]["data_limite"] == "2026-12-04"
    assert [p["id"] for p in corpo["pontos_contestaveis"]] == ["consorcio-vedado"]
    assert corpo["minuta"] is None
    assert corpo["minuta_indisponivel"].startswith(
        "Minuta indisponível: o prazo estimado para impugnar ou pedir esclarecimento encerrou"
        " em 04/12/2026."
    )
    # No último dia do prazo a peça ainda sai.
    ainda = TestClient(criar_app(fabrica, filtro, relogio=lambda: no_dia)).get(ROTA).json()
    assert ainda["prazo"]["vencido"] is False
    assert ainda["minuta"] is not None and ainda["minuta_indisponivel"] is None


def test_minuta_reprovada_pelo_validador_aparece_na_resposta(
    cliente: TestClient, sessao: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from radar.analise import CitacaoForaDoCatalogo
    from radar.api import contestaveis as modulo

    def reprovar(*_: object) -> str:
        raise CitacaoForaDoCatalogo(["Acórdão 1/2001"])

    monkeypatch.setattr(modulo, "gerar_minuta", reprovar)
    _registrar(sessao)
    _analisar(sessao, CONSORCIO_VEDADO)

    corpo = cliente.get(ROTA).json()

    assert corpo["minuta"] is None and len(corpo["pontos_contestaveis"]) == 1
    assert corpo["minuta_indisponivel"].startswith("Minuta indisponível: o texto montado")


def test_orgao_de_regime_nao_identificado_tem_os_dois_prazos_e_nao_tem_minuta(
    cliente: TestClient, sessao: Session
) -> None:
    _registrar(sessao, orgao="PETROBRAS")
    _analisar(sessao, CONSORCIO_VEDADO)

    corpo = cliente.get(ROTA).json()

    assert (corpo["regime"], corpo["regime_origem"]) == ("nao_identificado", "padrao")
    prazo = corpo["prazo"]
    assert {(o["regime"], o["dias_uteis_antes"], o["data_limite"]) for o in prazo["opcoes"]} == {
        ("lei_14133", 3, "2026-12-04"),
        ("lei_13303", 5, "2026-12-02"),
    }
    assert (prazo["data_limite"], prazo["data_segura"]) == ("2026-12-02", "2026-12-01")
    assert len(corpo["pontos_contestaveis"]) == 1 and corpo["minuta"] is None
    assert "não identificou se o órgão é estatal" in corpo["minuta_indisponivel"]


def test_so_ponto_a_verificar_nao_gera_minuta_nem_motivo(
    cliente: TestClient, sessao: Session
) -> None:
    _registrar(sessao)
    atestado = {
        "descricao": "rede",
        "quantidade": "100",
        "unidade": "km",
        "trecho": "atestado de 100 km",
        "pagina": 2,
    }
    _analisar(sessao, {"atestados": [atestado]})

    corpo = cliente.get(ROTA).json()

    assert [p["condicional"] for p in corpo["pontos_contestaveis"]] == [True]
    # Hipótese: título que não afirma e nenhum fundamento no cartão.
    [hipotese] = corpo["pontos_contestaveis"]
    assert hipotese["titulo"].startswith("Atestado com quantidade mínima: conferir")
    assert hipotese["fundamentos"] == []
    assert corpo["minuta"] is None and corpo["minuta_indisponivel"] is None


def test_sem_catalogo_da_503_e_o_resto_funciona(
    sessao: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    filtro = tmp_path / "filtro.toml"
    filtro.write_text('ufs = ["SP"]\nmodalidades = [6]\n\n[linhas]\nx = ["y"]\n', encoding="utf-8")
    monkeypatch.setenv("RADAR_CONFIG_CONTESTAVEIS", str(tmp_path / "nao-existe.toml"))
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, filtro, relogio=lambda: AGORA))

    assert cliente.get(ROTA).status_code == 503
    assert cliente.get("/api/status").status_code == 200


def test_so_tese_fraca_de_impugnacao_nao_gera_minuta_nem_motivo(
    cliente: TestClient, sessao: Session
) -> None:
    # Em estatal o vínculo de emprego é tese por analogia, fraca: a tela esconde o ponto e a
    # minuta segue a mesma regra. O ponto continua na resposta, para a tela contar.
    _registrar(sessao, orgao="Companhia de Saneamento de Exemplo")
    vinculo = {
        "valor": "vinculo_profissional",
        "trecho": "O responsável técnico deverá comprovar vínculo por CTPS.",
        "pagina": 8,
    }
    _analisar(sessao, {"qualificacao_pessoal": [vinculo]})

    corpo = cliente.get(ROTA).json()

    assert corpo["regime"] == "lei_13303"
    assert [(p["id"], p["forca"]) for p in corpo["pontos_contestaveis"]] == [
        ("vinculo-empregaticio", "fraca")
    ]
    assert corpo["minuta"] is None and corpo["minuta_indisponivel"] is None
