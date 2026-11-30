"""Parser das propostas e dos contratos do detalhe da Sanepar (fixtures reais reduzidas)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from radar.coleta import ClienteEducado, ErroFonte
from radar.coleta.sanepar_resultados import (
    ler_resultado,
    listar_encerradas,
    numero_do_id,
    url_encerradas,
    valor_reais,
)
from radar.editais.propostas import desconto, nome_normalizado

DADOS = Path(__file__).resolve().parent.parent / "dados" / "fontes"


def _html(nome: str) -> str:
    return (DADOS / nome).read_text(encoding="utf-8")


def test_115_26_traz_as_nove_propostas_em_ordem_com_a_vencedora() -> None:
    lido = ler_resultado(_html("sanepar-detalhe-115-26-concluido.html"), "115/26")

    assert lido.id_na_fonte == "OE-115/26"
    assert lido.situacao == "Concluído"
    assert lido.valor_maximo == Decimal("5044153.20")
    assert lido.data_homologacao == date(2026, 6, 19)
    assert len(lido.propostas) == 9
    primeira, ultima = lido.propostas[0], lido.propostas[-1]
    assert (
        primeira.proponente == "POTENCIAL PLUS SERVICOS E INFRAESTRUTURA LTDA"
    )  # sem "(empresa contratada)"
    assert (primeira.situacao, primeira.posicao, primeira.lote) == ("vencedora", 1, "1")
    assert primeira.valor == Decimal("3000000.00")
    assert primeira.valor_estimado == Decimal("5044153.20")
    assert ultima.proponente == "ATEXARA TECNOLOGIA E SOLUCOES LTDA"
    assert (ultima.situacao, ultima.posicao, ultima.valor) == (
        "participante",
        9,
        Decimal("50000000.00"),
    )
    assert [p.situacao for p in lido.propostas].count("vencedora") == 1
    assert [p.posicao for p in lido.propostas] == list(range(1, 10))


def test_115_26_contrato_do_processo() -> None:
    (contrato,) = ler_resultado(_html("sanepar-detalhe-115-26-concluido.html"), "115/26").contratos

    assert contrato.numero == "70906"
    assert contrato.contratada == "POTENCIAL PLUS SERVICOS E INFRAESTRUTURA LTDA"
    assert contrato.vigencia_fim == date(2028, 11, 9)
    assert contrato.valor_total == Decimal("3181200.00")
    assert contrato.arquivo == "207390"


def test_247_24_uma_proposta_e_total_do_contrato_com_aditivos() -> None:
    lido = ler_resultado(_html("sanepar-detalhe-247-24-concluido.html"), "247/24")

    (proposta,) = lido.propostas
    assert (proposta.proponente, proposta.situacao) == ("CONSTRUTORA MOGNO LTDA", "vencedora")
    (contrato,) = lido.contratos
    # O total (2,49 mi) é 3,4 vezes a proposta (0,74 mi): já vem com os aditivos.
    assert contrato.valor_total == Decimal("2491558.22")
    assert contrato.vigencia_fim == date(2027, 12, 18)


def test_230_24_sem_bloco_de_propostas_nem_contratos() -> None:
    lido = ler_resultado(_html("sanepar-detalhe-230-24-sem-propostas.html"), "230/24")

    assert lido.propostas == []
    assert lido.contratos == []
    assert lido.data_homologacao is None
    assert lido.valor_maximo == Decimal("4215715.75")


def test_372_25_seis_propostas() -> None:
    lido = ler_resultado(_html("sanepar-detalhe-372-25-concluido.html"), "372/25")

    assert [p.proponente for p in lido.propostas][:2] == [
        "CONSTRUTORA MOGNO LTDA",
        "F. IMM. BRASIL LTDA",
    ]
    assert len(lido.propostas) == 6
    assert lido.contratos[0].numero == "67984"


def test_posicao_e_pelo_valor_mesmo_com_a_vencedora_fora_do_primeiro_lugar() -> None:
    # A menor proposta foi desclassificada: a vencedora é a segunda no HTML e no preço.
    html = _html("sanepar-detalhe-372-25-concluido.html")
    trocado = html.replace("1.786.879,12", "1.000.000,00", 1)
    lido = ler_resultado(trocado, "372/25")

    vencedora = next(p for p in lido.propostas if p.situacao == "vencedora")
    segunda = lido.propostas[1]
    assert (vencedora.ordem, vencedora.posicao) == (1, 2)
    assert (segunda.ordem, segunda.posicao) == (2, 1)


def test_detalhe_sem_titulo_e_layout_quebrado() -> None:
    with pytest.raises(ErroFonte):
        ler_resultado("<html><body>nada</body></html>", "1/26")


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("R$ 3.000.000,00", Decimal("3000000.00")),
        ("1.645.353,68", Decimal("1645353.68")),
        ("Total: R$ 999,10", Decimal("999.10")),
        ("—", None),
        (None, None),
    ],
)
def test_valor_reais(texto: str | None, esperado: Decimal | None) -> None:
    assert valor_reais(texto) == esperado


def test_desconto() -> None:
    assert desconto(Decimal("3000000"), Decimal("5044153.20")) == Decimal("0.4053")
    assert desconto(Decimal("50000000"), Decimal("5000000")) == Decimal("-9.0000")
    assert desconto(Decimal("1"), None) is None
    assert desconto(None, Decimal("1")) is None
    assert desconto(Decimal("1"), Decimal("0")) is None


def test_numero_do_id_e_nome_normalizado() -> None:
    assert numero_do_id("OE-115/26") == "115/26"
    assert numero_do_id("BS-1/26") is None
    assert numero_do_id("OE-abc") is None
    assert nome_normalizado("  f. imm.  brasil ltda. ") == "F. IMM. BRASIL LTDA"


def _cliente(rotas: dict[str, str], chamadas: list[str]) -> ClienteEducado:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        chamadas.append(str(requisicao.url))
        return httpx.Response(200, text=rotas[str(requisicao.url)])

    return ClienteEducado(
        httpx.Client(transport=httpx.MockTransport(tratar)), dormir=lambda _s: None
    )


def test_lista_de_encerradas_para_na_primeira_publicacao_antes_de_desde() -> None:
    chamadas: list[str] = []
    rotas = {url_encerradas("VAZAMENTO", 0): _html("sanepar-lista-concluido-vazamento-p0.html")}
    with _cliente(rotas, chamadas) as cliente:
        linhas = list(listar_encerradas(cliente, "VAZAMENTO", date(2025, 1, 1)))

    # 229/26 ... 18/25 (publicada em 20/01/2025); 419/24 já é de 2024 e encerra o termo.
    assert [linha.numero for linha in linhas] == [
        "229/26",
        "219/26",
        "115/26",
        "372/25",
        "255/25",
        "91/25",
        "18/25",
    ]
    assert chamadas == [url_encerradas("VAZAMENTO", 0)]


def test_lista_de_encerradas_respeita_o_orcamento() -> None:
    chamadas: list[str] = []
    with _cliente({}, chamadas) as cliente:
        linhas = list(
            listar_encerradas(cliente, "VAZAMENTO", date(2023, 1, 1), ao_pedir=lambda: False)
        )

    assert linhas == []
    assert chamadas == []
