"""Saúde das coletas: uma linha por fonte, com a categoria do problema e nunca o texto do erro."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_api import (
    AGORA,
    cliente,  # noqa: F401 (fixture)
    cliente_escrita,  # noqa: F401 (fixture)
    config_filtro,  # noqa: F401 (fixture)
)

from radar.coleta import SaudeFonte, saude_das_coletas
from radar.coleta.modelos import ColetaJanela, ColetaRetrato, PaginaBruta
from radar.editais import Fonte

ERRO_COM_ENDERECO = "ConnectTimeout em https://licitacoes.exemplo.gov.br/lista?pagina=2: timed out"


def _janela(
    sessao: Session,
    horas: float,
    status: str = "concluida",
    dia: date = date(2026, 11, 25),
    erro: str | None = None,
    pagina_pendente: bool = False,
    registros: int = 7,
) -> ColetaJanela:
    quando = AGORA - timedelta(hours=horas)
    janela = ColetaJanela(
        endpoint="atualizacao",
        data_ini=dia,
        data_fim=dia,
        modalidade=6,
        status=status,
        paginas=1,
        registros=registros,
        erro=erro,
        iniciada_em=quando,
        concluida_em=quando if status == "concluida" else None,
    )
    sessao.add(janela)
    sessao.flush()
    if status == "concluida":
        sessao.add(
            PaginaBruta(
                janela_id=janela.id,
                numero_pagina=1,
                conteudo={"data": []},
                coletada_em=quando,
                processada_em=None if pagina_pendente else quando,
            )
        )
        sessao.flush()
    return janela


def _retrato(
    sessao: Session,
    horas: float,
    status: str = "concluido",
    fonte: str = "sanepar",
    erro: str | None = None,
    processado: bool = True,
    registros: int = 12,
) -> ColetaRetrato:
    quando = AGORA - timedelta(hours=horas)
    concluido = status == "concluido"
    retrato = ColetaRetrato(
        fonte=fonte,
        status=status,
        iniciado_em=quando,
        concluido_em=quando if concluido else None,
        registros=registros if concluido else 0,
        erro=erro,
        processado_em=quando if concluido and processado else None,
    )
    sessao.add(retrato)
    sessao.flush()
    return retrato


def _saude(sessao: Session, fonte: str) -> SaudeFonte:
    [linha] = saude_das_coletas(sessao, AGORA, [fonte])
    return linha


def test_saude_lista_todas_as_fontes_sem_o_texto_do_erro(
    cliente: TestClient,  # noqa: F811
    cliente_escrita: TestClient,  # noqa: F811
    sessao: Session,
) -> None:
    _janela(sessao, 2)
    _retrato(sessao, 1, status="falha", erro=ERRO_COM_ENDERECO)

    assert cliente.get("/api/saude-coletas").status_code == 401  # sem identidade
    resposta = cliente_escrita.get("/api/saude-coletas")

    assert resposta.status_code == 200
    fontes = resposta.json()["fontes"]
    assert [f["fonte"] for f in fontes] == [f.value for f in Fonte]
    por_fonte = {f["fonte"]: f for f in fontes}
    assert por_fonte["pncp"] == {
        "fonte": "pncp",
        "situacao": "em_dia",
        "dados_de": "2026-11-26T10:00:00-03:00",
        "ultima_execucao": "2026-11-26T10:00:00-03:00",
        "ultimo_status": "concluida",
        "problema": None,
        "registros": 7,
        "pendentes": 0,
    }
    assert por_fonte["sanepar"] == {
        "fonte": "sanepar",
        "situacao": "falhou",
        "dados_de": None,
        "ultima_execucao": "2026-11-26T11:00:00-03:00",
        "ultimo_status": "falha",
        "problema": "tempo_esgotado",
        "registros": None,
        "pendentes": 0,
    }
    assert por_fonte["compesa"] == {
        "fonte": "compesa",
        "situacao": "sem_leitura",
        "dados_de": None,
        "ultima_execucao": None,
        "ultimo_status": None,
        "problema": None,
        "registros": None,
        "pendentes": 0,
    }
    assert "https://" not in resposta.text
    assert "exemplo.gov.br" not in resposta.text
    assert "ConnectTimeout" not in resposta.text


def test_janela_concluida_ha_40h_sai_atrasada(
    cliente_escrita: TestClient,  # noqa: F811
    sessao: Session,
) -> None:
    _janela(sessao, 40)

    fontes = cliente_escrita.get("/api/saude-coletas").json()["fontes"]

    pncp = next(f for f in fontes if f["fonte"] == "pncp")
    assert pncp["situacao"] == "atrasada"
    assert pncp["dados_de"] == "2026-11-24T20:00:00-03:00"
    assert pncp["problema"] is None


def test_36h_exatas_ainda_e_em_dia(sessao: Session) -> None:
    _retrato(sessao, 36)
    assert _saude(sessao, "sanepar").situacao == "em_dia"


def test_pncp_sem_janela_e_sem_leitura(sessao: Session) -> None:
    assert _saude(sessao, "pncp") == SaudeFonte(
        fonte="pncp",
        situacao="sem_leitura",
        dados_de=None,
        ultima_execucao=None,
        ultimo_status=None,
        problema=None,
        registros=None,
        pendentes=0,
    )


def test_falha_depois_de_dado_fresco_sai_falhou_e_guarda_o_dado(sessao: Session) -> None:
    _retrato(sessao, 5)
    _retrato(sessao, 1, status="falha", erro="HTTP 403 em https://exemplo.gov.br/lista")

    saude = _saude(sessao, "sanepar")

    assert (saude.situacao, saude.problema) == ("falhou", "outro")
    assert saude.dados_de == AGORA - timedelta(hours=5)
    assert saude.ultima_execucao == AGORA - timedelta(hours=1)
    assert saude.registros is None


def test_leitura_boa_depois_da_falha_volta_a_em_dia(sessao: Session) -> None:
    _retrato(sessao, 5, status="falha", erro=ERRO_COM_ENDERECO)
    _retrato(sessao, 1)

    saude = _saude(sessao, "sanepar")

    assert (saude.situacao, saude.ultimo_status, saude.problema) == ("em_dia", "concluida", None)
    assert saude.registros == 12


def test_retrato_em_andamento_aparece_sem_mudar_a_situacao(sessao: Session) -> None:
    _retrato(sessao, 5)
    _retrato(sessao, 0.1, status="em_andamento")

    saude = _saude(sessao, "sanepar")

    assert (saude.situacao, saude.ultimo_status) == ("em_dia", "em_andamento")
    assert saude.ultima_execucao == AGORA - timedelta(hours=0.1)
    assert saude.registros is None


def test_primeira_leitura_em_andamento_nao_e_sem_leitura(sessao: Session) -> None:
    _retrato(sessao, 0.1, status="em_andamento")

    saude = _saude(sessao, "sanepar")

    assert (saude.situacao, saude.ultimo_status, saude.dados_de) == (
        "atrasada",
        "em_andamento",
        None,
    )


def test_pncp_com_a_ultima_janela_em_falha(sessao: Session) -> None:
    _janela(sessao, 5, dia=date(2026, 11, 25))
    _janela(
        sessao,
        1,
        status="falha",
        dia=date(2026, 11, 26),
        erro="JSONDecodeError('Expecting value: line 1 column 1 (char 0)')",
    )

    saude = _saude(sessao, "pncp")

    assert (saude.situacao, saude.ultimo_status, saude.problema) == (
        "falhou",
        "falha",
        "resposta_invalida",
    )
    assert saude.dados_de == AGORA - timedelta(hours=5)


def test_pendentes_do_pncp_sao_as_paginas_sem_processar(sessao: Session) -> None:
    _janela(sessao, 5, dia=date(2026, 11, 25))
    _janela(sessao, 2, dia=date(2026, 11, 26), pagina_pendente=True)

    saude = _saude(sessao, "pncp")

    assert saude.pendentes == 1
    # A janela com página pendente ainda não é dado: vale a anterior.
    assert saude.dados_de == AGORA - timedelta(hours=5)


def test_pendentes_do_pncp_contam_a_janela_parada(sessao: Session) -> None:
    _janela(sessao, 2, dia=date(2026, 11, 25))
    sessao.add(
        ColetaJanela(
            endpoint="atualizacao",
            data_ini=date(2026, 11, 24),
            data_fim=date(2026, 11, 24),
            modalidade=6,
            status="em_andamento",
            paginas=0,
            registros=0,
            iniciada_em=AGORA - timedelta(hours=10),  # sem lease e sem página há mais de 6 h
        )
    )
    sessao.flush()

    assert _saude(sessao, "pncp").pendentes == 1


def test_pendentes_do_retrato_sao_os_concluidos_sem_processar(sessao: Session) -> None:
    _retrato(sessao, 5)
    _retrato(sessao, 1, processado=False)
    _retrato(sessao, 1, fonte="compesa", processado=False)

    saude = _saude(sessao, "sanepar")

    assert saude.pendentes == 1
    assert saude.dados_de == AGORA - timedelta(hours=5)


@pytest.mark.parametrize(
    ("erro", "problema"),
    [
        ("ReadTimeout em https://exemplo.gov.br/x: The read operation timed out", "tempo_esgotado"),
        ("ConnectError em https://exemplo.gov.br/x: [Errno 11001] getaddrinfo failed", "conexao"),
        ("ConnectError em https://exemplo.gov.br/x: [SSL: CERTIFICATE_VERIFY_FAILED]", "conexao"),
        ("corpo não é JSON em https://exemplo.gov.br/x: '<!doctype'", "resposta_invalida"),
        ("KeyError('numero')", "resposta_invalida"),
        # O endereço não decide a categoria: `.html` e `/connect` estão só na URL.
        ("bloqueio em https://exemplo.gov.br/connect/lista.html", "outro"),
        # Depois de "HTTP nnn" vem texto da página da fonte: não é lido.
        ("HTTP 502: <html><body>upstream connect timeout</body></html>", "outro"),
        ("abaixo do minimo: 0 < 5", "outro"),
        ("interrompido", "outro"),
        (None, "outro"),
    ],
)
def test_problema_e_categoria_por_palavra_chave(
    sessao: Session, erro: str | None, problema: str
) -> None:
    _retrato(sessao, 1, status="falha", erro=erro)

    assert _saude(sessao, "sanepar").problema == problema
