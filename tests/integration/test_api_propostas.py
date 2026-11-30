"""API: `proponentes` no detalhe do edital Sanepar e o agregado `/api/concorrentes`."""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from radar.api.app import criar_app
from radar.coleta.sanepar_resultados import ler_resultado
from radar.editais.modelos import Edital
from radar.editais.propostas import gravar_licitacao_sanepar
from radar.processador.resultados_sanepar import _nova

RAIZ = Path(__file__).resolve().parent.parent.parent
DADOS = RAIZ / "tests" / "dados" / "fontes"
AGORA = datetime(2026, 11, 29, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))


class _Emprestada:
    def __init__(self, sessao: Session) -> None:
        self._sessao = sessao

    def __enter__(self) -> Session:
        return self._sessao

    def __exit__(self, *_: object) -> None:
        return None


@pytest.fixture
def cliente(sessao: Session) -> TestClient:
    fabrica = cast(Callable[[], Session], lambda: _Emprestada(sessao))
    return TestClient(criar_app(fabrica, RAIZ / "config" / "filtro.toml", relogio=lambda: AGORA))


def _gravar(sessao: Session, arquivo: str, numero: str) -> None:
    html = (DADOS / arquivo).read_text(encoding="utf-8")
    gravar_licitacao_sanepar(sessao, _nova(ler_resultado(html, numero), ["perdas"]), AGORA)


def _edital(sessao: Session, id_na_fonte: str) -> None:
    sessao.add(
        Edital(
            fonte="sanepar",
            id_na_fonte=id_na_fonte,
            objeto="EXECUCAO DE SERVICOS DE DETECCAO DE VAZAMENTOS",
            orgao_cnpj="76484013000145",
            orgao_nome="SANEPAR",
            uf="PR",
            modalidade_nome="Licitação Eletrônica",
            situacao_original="saiu da lista",
            situacao_normalizada="encerrada",
            data_encerramento_proposta=datetime(2026, 5, 15, 9),
            data_atualizacao=datetime(2026, 6, 1),
            bruto={},
        )
    )
    sessao.flush()


def test_detalhe_traz_as_propostas_da_licitacao(cliente: TestClient, sessao: Session) -> None:
    _edital(sessao, "OE-115/26")
    _gravar(sessao, "sanepar-detalhe-115-26-concluido.html", "115/26")

    corpo = cliente.get("/api/editais/sanepar~OE-115%2F26").json()

    assert len(corpo["proponentes"]) == 9
    assert corpo["proponentes"][0] == {
        "lote": "1",
        "posicao": 1,
        "proponente": "POTENCIAL PLUS SERVICOS E INFRAESTRUTURA LTDA",
        "cnpj": None,
        "valor": "3000000.00",
        "situacao": "vencedora",
        "valor_estimado": "5044153.20",
        "estimado_do_processo": False,
        "desconto": "0.4053",
    }
    atexara = corpo["proponentes"][-1]
    assert (atexara["situacao"], atexara["posicao"], atexara["desconto"]) == (
        "acima_do_maximo",
        None,
        None,
    )


def test_detalhe_sem_propostas_vem_com_lista_vazia(cliente: TestClient, sessao: Session) -> None:
    _edital(sessao, "OE-372/25")

    assert cliente.get("/api/editais/sanepar~OE-372%2F25").json()["proponentes"] == []


def test_concorrentes_por_linha_e_uf(cliente: TestClient, sessao: Session) -> None:
    _gravar(sessao, "sanepar-detalhe-115-26-concluido.html", "115/26")
    _gravar(sessao, "sanepar-detalhe-372-25-concluido.html", "372/25")

    corpo = cliente.get("/api/concorrentes", params={"linha": "perdas", "uf": "PR"}).json()

    assert (corpo["licitacoes"], corpo["disputas"]) == (2, 2)
    mogno = next(c for c in corpo["concorrentes"] if c["proponente"] == "CONSTRUTORA MOGNO LTDA")
    assert (mogno["participacoes"], mogno["vitorias"], mogno["posicao_media"]) == (2, 1, "2.5")
    vazio = cliente.get("/api/concorrentes", params={"linha": "redes"}).json()
    assert vazio["concorrentes"] == []
    assert cliente.get("/api/concorrentes", params={"linha": "nada"}).status_code == 422
    recente = cliente.get("/api/concorrentes", params={"linha": "perdas", "meses": 6}).json()
    assert recente["licitacoes"] == 1  # só a 115/26 (homologada em 06/2026)
