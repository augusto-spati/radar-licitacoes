"""Parser das propostas e dos contratos do detalhe da Sanepar (fixtures reais reduzidas) e a
classificação das propostas (faixa plausível, posição, pessoa física)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from radar.coleta import ClienteEducado, ErroFonte
from radar.coleta.sanepar_resultados import (
    ValorAmbiguo,
    ler_resultado,
    numero_do_id,
    pagina_encerradas,
    url_encerradas,
    valor_reais,
)
from radar.editais.propostas import PropostaNova, classificar, desconto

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
    # Sem o texto escondido "(empresa contratada)".
    assert primeira.proponente == "POTENCIAL PLUS SERVICOS E INFRAESTRUTURA LTDA"
    assert (primeira.vencedora, primeira.ordem, primeira.lote) == (True, 1, "1")
    assert primeira.valor == Decimal("3000000.00")
    assert primeira.valor_estimado == Decimal("5044153.20")
    assert not primeira.estimado_do_processo
    assert ultima.proponente == "ATEXARA TECNOLOGIA E SOLUCOES LTDA"
    assert (ultima.vencedora, ultima.ordem, ultima.valor) == (False, 9, Decimal("50000000.00"))
    assert [p.vencedora for p in lido.propostas].count(True) == 1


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
    assert (proposta.proponente, proposta.vencedora) == ("CONSTRUTORA MOGNO LTDA", True)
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


def test_dois_lotes_com_titulos_fora_do_padrao_e_maximo_de_cada_lote() -> None:
    lido = ler_resultado(_html("sanepar-detalhe-sintetico-dois-lotes.html"), "372/25")

    por_lote = {lote: [p for p in lido.propostas if p.lote == lote] for lote in ("1", "2")}
    assert set(p.lote for p in lido.propostas) == {"1", "2"}  # "LOTE: 01" e "LOTE - 2"
    assert len(por_lote["1"]) == 6 and len(por_lote["2"]) == 2
    assert {p.valor_estimado for p in por_lote["1"]} == {Decimal("1925516.30")}
    assert {p.valor_estimado for p in por_lote["2"]} == {Decimal("2000000.00")}
    assert [p.ordem for p in por_lote["2"]] == [1, 2]
    assert [p.vencedora for p in por_lote["2"]] == [False, True]


def test_lote_repetido_usa_a_ordem_de_aparicao() -> None:
    html = _html("sanepar-detalhe-sintetico-dois-lotes.html").replace("LOTE: 01", "LOTE - 2")

    lido = ler_resultado(html, "372/25")

    # O primeiro acordeão fica "2"; o segundo, também "2" pelo título, vira o índice "2" já
    # usado e cai em "2.1": nenhuma chave repetida.
    chaves = [(p.lote, p.ordem) for p in lido.propostas]
    assert len(chaves) == len(set(chaves))
    assert {p.lote for p in lido.propostas} == {"2", "2.1"}


@pytest.mark.parametrize(
    ("titulo", "lote"),
    [("LOTE: 1", "1"), ("LOTE - 2", "2"), ("LOTE 03", "3"), ("Lote Único", "UNICO")],
)
def test_titulo_do_lote_normalizado(titulo: str, lote: str) -> None:
    html = _html("sanepar-detalhe-115-26-concluido.html").replace(
        'sli-accordion-title">LOTE 1<', f'sli-accordion-title">{titulo}<', 1
    )

    assert {p.lote for p in ler_resultado(html, "115/26").propostas} == {lote}


def test_detalhe_sem_titulo_e_layout_quebrado() -> None:
    with pytest.raises(ErroFonte):
        ler_resultado("<html><body>nada</body></html>", "1/26")


def test_valor_ambiguo_numa_proposta_derruba_a_leitura_da_licitacao() -> None:
    html = _html("sanepar-detalhe-115-26-concluido.html").replace("3.404.937,04", "3.404", 1)

    with pytest.raises(ValorAmbiguo):
        ler_resultado(html, "115/26")


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("R$ 3.000.000,00", Decimal("3000000.00")),
        ("1.645.353,68", Decimal("1645353.68")),
        ("Total: R$ 999,10", Decimal("999.10")),
        ("12345,67", Decimal("12345.67")),
        ("12.345,67", Decimal("12345.67")),
        ("12345.67", Decimal("12345.67")),
        ("R$ 3.000.000", Decimal("3000000")),
        ("12345", Decimal("12345")),
        ("—", None),
        (None, None),
    ],
)
def test_valor_reais(texto: str | None, esperado: Decimal | None) -> None:
    assert valor_reais(texto) == esperado


@pytest.mark.parametrize("texto", ["1.234", "1,234.56", "1.234,5678", "12,3", "1.2.3"])
def test_valor_reais_ambiguo_falha_alto(texto: str) -> None:
    with pytest.raises(ValorAmbiguo):
        valor_reais(texto)


def test_desconto_so_na_faixa_plausivel() -> None:
    assert desconto(Decimal("3000000"), Decimal("5044153.20")) == Decimal("0.4053")
    assert desconto(Decimal("1200000"), Decimal("1000000")) == Decimal("-0.2000")  # 1,2: dentro
    assert desconto(Decimal("50000000"), Decimal("5000000")) is None  # 10 vezes o máximo
    assert desconto(Decimal("1000"), Decimal("5000000")) is None  # 0,0002 do máximo
    assert desconto(Decimal("1"), None) is None
    assert desconto(None, Decimal("1")) is None
    assert desconto(Decimal("1"), Decimal("0")) is None


def _p(ordem: int, valor: str, vencedora: bool = False, lote: str = "1") -> PropostaNova:
    return PropostaNova(
        lote, ordem, f"EMPRESA {ordem} LTDA", Decimal(valor), vencedora, Decimal(100)
    )


def test_classificar_tira_as_fora_da_faixa_da_posicao() -> None:
    propostas = [
        _p(1, "60", vencedora=True),
        _p(2, "70"),
        _p(3, "101"),  # acima do máximo
        _p(4, "1000"),  # lance de enfeite
        _p(5, "20"),  # abaixo de 0,3: implausível
        _p(6, "50"),  # a menor válida (não venceu: inabilitada, talvez)
        _p(1, "90", lote="2"),
    ]

    classificadas = [(p.lote, p.ordem, s, pos) for p, s, pos in classificar(propostas)]

    assert classificadas == [
        ("1", 1, "vencedora", 2),
        ("1", 2, "participante", 3),
        ("1", 3, "acima_do_maximo", None),
        ("1", 4, "acima_do_maximo", None),
        ("1", 5, "implausivel", None),
        ("1", 6, "participante", 1),
        ("2", 1, "participante", 1),
    ]


def test_numero_do_id() -> None:
    assert numero_do_id("OE-115/26") == "115/26"
    assert numero_do_id("BS-1/26") is None
    assert numero_do_id("OE-abc") is None


def _cliente(rotas: dict[str, httpx.Response], chamadas: list[str]) -> ClienteEducado:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        chamadas.append(str(requisicao.url))
        return rotas[str(requisicao.url)]

    return ClienteEducado(
        httpx.Client(transport=httpx.MockTransport(tratar)), dormir=lambda _s: None
    )


def test_pagina_de_encerradas_para_na_primeira_publicacao_antes_de_desde() -> None:
    chamadas: list[str] = []
    rotas = {
        url_encerradas("VAZAMENTO", 0): httpx.Response(
            200, text=_html("sanepar-lista-concluido-vazamento-p0.html")
        )
    }
    with _cliente(rotas, chamadas) as cliente:
        pagina = pagina_encerradas(cliente, "VAZAMENTO", 0, date(2025, 1, 1))

    # 229/26 ... 18/25 (publicada em 20/01/2025); 419/24 já é de 2024 e encerra o termo.
    assert [linha.numero for linha in pagina.linhas] == [
        "229/26",
        "219/26",
        "115/26",
        "372/25",
        "255/25",
        "91/25",
        "18/25",
    ]
    assert pagina.fim
    assert chamadas == [url_encerradas("VAZAMENTO", 0)]


def test_pagina_de_encerradas_sem_chegar_ao_desde_nao_e_o_fim() -> None:
    rotas = {
        url_encerradas("VAZAMENTO", 0): httpx.Response(
            200, text=_html("sanepar-lista-concluido-vazamento-p0.html")
        )
    }
    with _cliente(rotas, []) as cliente:
        pagina = pagina_encerradas(cliente, "VAZAMENTO", 0, date(2023, 1, 1))

    # 20 linhas de 24 ("24 editais encontrados"): falta a página 1.
    assert len(pagina.linhas) == 20
    assert not pagina.fim
