"""Regressões da revisão adversária da frente querido-diario (C1, I1-I7, M1-M8).

Textos sintéticos no formato dos diários reais (os casos que a revisão reproduziu); nomes e
documentos são inventados.
"""

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from radar.coleta.diario_texto import analisar_trecho, dobrar_texto, pode_ser_aviso
from radar.coleta.querido_diario import (
    MAX_BYTES_TEXTO,
    ClienteQueridoDiario,
    Diario,
    PrazoEsgotado,
    TextoGrande,
    avisos_do_diario,
    chave_do_aviso,
)

DADOS = Path(__file__).resolve().parents[1] / "dados" / "querido_diario"
AGORA = datetime(2026, 11, 29, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))


# ---------- C1: dados pessoais ----------

NOMEACAO = (
    "SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO\n\n"
    "AVISO DE LICITAÇÃO\nConcorrência nº 3/2026. Objeto: limpeza de reservatórios.\n\n"
    "PORTARIA Nº 455/2026\nO Prefeito nomeia JOÃO DA SILVA PEREIRA, CPF 12345678901, para a "
    "função de fiscal de obras de rede de esgoto do SAAE.\n"
)
NOMEACAO_LINHA_UNICA = " ".join(NOMEACAO.split())
INSCRICOES = (
    "EXTRATO DO CONTRATO Nº 7/2026 Objeto: limpeza. EDITAL Nº 03/2026 – abertura de "
    "inscrições para o cargo de agente de leitura de hidrômetro do SAAE. Candidato aprovado: "
    "MARIA SOUZA, CPF 123.456.789-01."
)


@pytest.mark.parametrize("texto", [NOMEACAO, NOMEACAO_LINHA_UNICA])
def test_portaria_de_nomeacao_e_ruido(texto: str) -> None:
    assert analisar_trecho("rede de esgoto", texto) is None
    assert analisar_trecho("rede de esgoto", "x", texto) is None


def test_edital_de_inscricoes_e_ruido() -> None:
    assert analisar_trecho("leitura de hidrometro", INSCRICOES) is None


@pytest.mark.parametrize("palavra", ["férias", "servidor", "designa", "exonera"])
def test_ato_de_pessoal_no_paragrafo_e_ruido(palavra: str) -> None:
    texto = (
        "EXTRATO DO CONTRATO Nº 2/2026 SAAE. "
        f"Fica {palavra} o Auxiliar de Rede de Esgoto Fulano, de 04/11 a 30/11/2026."
    )
    assert analisar_trecho("rede de esgoto", texto) is None


def test_aviso_com_cpf_no_ato_nao_e_gravado_e_objeto_para_no_ato() -> None:
    com_cpf = (
        "AVISO DE LICITAÇÃO\n"
        "Pregão Eletrônico nº 9/2026. Objeto: execução de rede de esgoto no bairro Jardim, "
        "SAAE. Responsável: CPF 123 456 789 01.\n"
    )
    assert analisar_trecho("rede de esgoto", com_cpf) is None
    sem_cpf = (
        "AVISO DE LICITAÇÃO\n"
        "Pregão Eletrônico nº 9/2026. Objeto: execução de rede de esgoto no bairro Jardim, SAAE.\n"
        "PORTARIA Nº 77/2026\nNomeia PEDRO ALVES, CPF 98765432100, para o cargo de motorista."
    )
    trecho = analisar_trecho("rede de esgoto", sem_cpf)
    assert trecho is not None
    assert trecho.objeto == "execução de rede de esgoto no bairro Jardim, SAAE"


# ---------- I1: ruído que passava ----------


@pytest.mark.parametrize(
    ("termo", "texto"),
    [
        (
            "fraude",
            "EXTRATO DO CONTRATO Nº 4/2026 SAAE. Objeto: material de escritório. A contratada "
            "não poderá praticar fraude ou corrupção (Lei 12.846/2013).",
        ),
        (
            "implantacao de rede",
            "AVISO DE LICITAÇÃO Pregão nº 5/2026 do SAAE. Objeto: implantação de rede lógica e "
            "cabeamento estruturado de computadores na sede da autarquia.",
        ),
        (
            "hidrometro",
            "AVISO DE LICITAÇÃO Pregão nº 6/2026 do SAAE. Objeto: aquisição de peças de "
            "reposição (lacres e tubetes) para hidrômetros.",
        ),
        (
            "vazamento",
            "AVISO DE LICITAÇÃO Pregão nº 7/2026 da autarquia. Objeto: conserto de vazamento "
            "no ar-condicionado da Câmara. Informações: ramal 22, água mineral no local.",
        ),
    ],
)
def test_ruido_da_revisao_fica_de_fora(termo: str, texto: str) -> None:
    assert analisar_trecho(termo, texto) is None


# ---------- I2: falsos negativos ----------


@pytest.mark.parametrize(
    ("termo", "texto"),
    [
        (
            "rede de esgoto",
            "AVISO DE LICITAÇÃO Concorrência nº 2/2026. Objeto: execução de rede de esgoto no "
            "bairro Jardim. Informações: saae.sp.gov.br.",
        ),
        (
            "adutora",
            "AVISO DE LICITAÇÃO Concorrência nº 3/2026 do SAAE. Objeto: adutora de água bruta. "
            "Demais dados no edital.",
        ),
        (
            "rede de esgoto",
            "AVISO DE LICITAÇÃO Pregão nº 4/2026 do SAAE. Objeto: remoção de raízes e "
            "desobstrução de rede de esgoto.",
        ),
    ],
)
def test_aviso_legitimo_nao_e_descartado(termo: str, texto: str) -> None:
    assert pode_ser_aviso(termo, texto)
    trecho = analisar_trecho(termo, texto)
    assert trecho is not None and trecho.tipo == "aviso_licitacao"


# ---------- I3: tipo e data da sessão ----------


def test_homologacao_solta_nao_troca_o_tipo_nem_perde_a_data() -> None:
    texto = (
        "AVISO DE LICITAÇÃO Pregão nº 9/2026 do SAAE. Sessão pública em 15/12/2026. O contrato "
        "será firmado após a homologação. Objeto: assentamento de tubulação de rede de água."
    )
    trecho = analisar_trecho("assentamento de tubulacao", texto)
    assert trecho is not None
    assert trecho.tipo == "aviso_licitacao"
    assert trecho.data_sessao == date(2026, 12, 15)


def test_data_da_sessao_e_a_da_abertura_e_nao_a_do_recebimento() -> None:
    texto = (
        "AVISO DE LICITAÇÃO Pregão nº 10/2026 do SAAE. Objeto: rede de esgoto. Recebimento das "
        "propostas a partir de 01/12/2026, abertura da sessão em 15/12/2026."
    )
    trecho = analisar_trecho("rede de esgoto", texto)
    assert trecho is not None and trecho.data_sessao == date(2026, 12, 15)


# ---------- I5: chave estável ----------


def _diario_extrato() -> tuple[Diario, str, str]:
    integral = (
        "SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO\n\n"
        "EXTRATO DE CONTRATO\nContrato nº 2/2026 - Objeto: ligação de água e esgoto nos "
        "bairros. Valor: R$ 10.000,00.\n"
    )
    excerto = "Contrato nº 2/2026 - Objeto: ligação de água e esgoto nos bairros. Valor"
    diario = Diario(
        "3556206", "Valinhos", "SP", date(2026, 11, 19), "https://x/a.pdf", None, None, (excerto,)
    )
    return diario, excerto, integral


def test_chave_e_a_mesma_com_e_sem_o_texto_integral() -> None:
    diario, excerto, integral = _diario_extrato()
    com_texto = avisos_do_diario(diario, "redes", ["ligacao de agua"], integral)
    sem_texto = avisos_do_diario(diario, "redes", ["ligacao de agua"], None)
    assert [a.chave for a in com_texto] == [a.chave for a in sem_texto]
    assert com_texto[0].chave == chave_do_aviso(diario, excerto)
    assert com_texto[0].trecho.numero_contrato == "2/2026"
    # Espaço e caixa diferentes no excerto não mudam a chave.
    assert chave_do_aviso(diario, excerto.upper().replace(" ", "  ")) == com_texto[0].chave


def test_mesmo_ato_entre_linhas_vira_um_aviso_na_rodada() -> None:
    diario, _, integral = _diario_extrato()
    texto = dobrar_texto(integral)
    vistos: set[tuple[str, int]] = set()
    primeiro = avisos_do_diario(diario, "redes", ["ligacao de agua"], texto, vistos)
    segundo = avisos_do_diario(diario, "comercial", ["ligacao de agua"], texto, vistos)
    assert len(primeiro) == 1 and segundo == []


# ---------- I6: prazo, disjuntor e texto grande ----------


def _cliente(responder: Any, relogio: list[float]) -> ClienteQueridoDiario:
    return ClienteQueridoDiario(
        httpx.Client(transport=httpx.MockTransport(responder)),
        dormir=lambda s: relogio.__setitem__(0, relogio[0] + s),
        relogio=lambda: relogio[0],
        tentativas=1,
    )


def test_prazo_da_rodada_barra_requisicao_nova() -> None:
    relogio = [0.0]
    cidades = json.loads((DADOS / "cidades.json").read_text(encoding="utf-8"))
    cliente = _cliente(lambda _: httpx.Response(200, json=cidades), relogio)
    cliente.definir_prazo(timedelta(minutes=20))
    cliente.municipios(["SP"])
    relogio[0] += 20 * 60
    with pytest.raises(PrazoEsgotado):
        cliente.municipios(["SP"])


def test_texto_acima_do_teto_e_cortado_no_download() -> None:
    relogio = [0.0]
    grande = b"a" * (MAX_BYTES_TEXTO + 10)
    cliente = _cliente(lambda _: httpx.Response(200, content=grande), relogio)
    with pytest.raises(TextoGrande):
        cliente.texto("https://data.queridodiario.ok.org.br/x.txt")


def test_disjuntor_e_prazo_na_rodada(sessao_falsa: Any) -> None:
    from radar.coleta.querido_diario import coletar_querido_diario

    relogio = [0.0]
    cidades = json.loads((DADOS / "cidades.json").read_text(encoding="utf-8"))
    pedidos: list[str] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido.url.path)
        if pedido.url.path == "/cities":
            return httpx.Response(200, json=cidades)
        return httpx.Response(520)

    linhas = {"a": ["adutora"], "b": ["rede de esgoto"], "c": ["hidrometro"]}
    resumo = coletar_querido_diario(
        sessao_falsa, _cliente(responder, relogio), linhas, ["SP"], AGORA, dias=3
    )
    # Duas buscas seguidas com falha abrem o disjuntor: a terceira linha nem é pedida.
    assert resumo.interrompida == "disjuntor"
    assert pedidos.count("/gazettes") == 2 and resumo.falhas == 2


@pytest.fixture
def sessao_falsa(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Sessão que não grava nada: a rodada sem avisos só chama gravar/casar/commit."""
    from radar.coleta import querido_diario

    monkeypatch.setattr(querido_diario, "gravar_avisos", lambda *_: 0)
    monkeypatch.setattr(querido_diario, "casar_pendentes", lambda *_: 0)

    class _Sessao:
        def commit(self) -> None:
            return None

    return _Sessao()
