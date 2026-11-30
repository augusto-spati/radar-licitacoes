"""Curva ABC, BDI declarado e as linhas completas da planilha (sem banco)."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from radar.precos import (
    LinhaPlanilha,
    PlanilhaLinha,
    bdi_do_rodape,
    curva_abc,
    ler_planilha,
    linhas_completas,
    total_declarado,
)
from radar.precos.planilha_completa import bdis_declarados, conta_ao_centavo, resumo_abc


def _linha(ordem: int, total: str, bdi: str | None = None) -> PlanilhaLinha:
    return PlanilhaLinha(
        ordem=ordem,
        descricao=f"linha {ordem}",
        unidade="m",
        quantidade=Decimal(1),
        preco_unitario=Decimal(total),
        preco_total=Decimal(total),
        bdi=None if bdi is None else Decimal(bdi),
        conferida=True,
    )


def test_curva_abc_classe_pelo_acumulado_antes_da_linha() -> None:
    # 50 + 25 = 75% (A, A); a de 10 cruza os 80% e ainda é A; B enquanto o acumulado antes
    # da linha está abaixo de 95% (90, 94: a 6 cruza os 95% e é B); a última, C.
    linhas = [_linha(1, "4"), _linha(2, "50"), _linha(3, "25"), _linha(4, "10"), _linha(5, "5")]
    linhas += [_linha(6, "4"), _linha(7, "2")]

    curva = curva_abc(linhas)

    assert [c.linha.ordem for c in curva] == [2, 3, 4, 5, 1, 6, 7]  # empate: ordem da planilha
    assert [c.classe for c in curva] == ["A", "A", "A", "B", "B", "B", "C"]
    assert curva[0].percentual == Decimal("0.5000")
    assert curva[2].acumulado == Decimal("0.8500")
    assert curva[-1].acumulado == Decimal("1.0000")
    resumo = {r.classe: (r.linhas, r.valor, r.percentual) for r in resumo_abc(curva)}
    assert resumo == {
        "A": (3, Decimal(85), Decimal("0.8500")),
        "B": (3, Decimal(13), Decimal("0.1300")),
        "C": (1, Decimal(2), Decimal("0.0200")),
    }


def test_curva_abc_de_uma_linha_e_vazia() -> None:
    assert [c.classe for c in curva_abc([_linha(1, "10")])] == ["A"]
    assert curva_abc([]) == []
    assert [r.linhas for r in resumo_abc([])] == [0, 0, 0]


def test_curva_abc_total_zero_e_tudo_c() -> None:
    curva = curva_abc([_linha(1, "0"), _linha(2, "0")])
    assert [c.classe for c in curva] == ["C", "C"]
    assert all(c.percentual == 0 for c in curva)


def test_bdi_declarado_do_mais_comum_para_o_menos() -> None:
    linhas = [_linha(1, "1", "0.2484"), _linha(2, "1", "0.2484"), _linha(3, "1", "0.15")]
    linhas.append(_linha(4, "1"))
    assert bdis_declarados(linhas) == [(Decimal("0.2484"), 2), (Decimal("0.1500"), 1)]


def _lida(item: str, descricao: str, unidade: str, total: str, **extra: object) -> LinhaPlanilha:
    campos: dict[str, object] = {
        "item": item,
        "codigo": "90701",
        "fonte": "sinapi",
        "descricao": descricao,
        "unidade": unidade,
        "quantidade": Decimal(10),
        "preco_sem_bdi": Decimal("8.00"),
        "preco_com_bdi": Decimal("10.00"),
        "total": Decimal(total),
        "bdi": None,
        "data_base": date(2026, 8, 1),
        "secao": "Coletor",
        "pagina": 3,
    }
    campos.update(extra)
    return LinhaPlanilha(**campos)  # type: ignore[arg-type]


def test_linhas_completas_guarda_tudo_e_marca_o_servico() -> None:
    linhas = [
        _lida("1.1", "Placa de obra em chapa galvanizada", "m2", "100.00"),
        _lida("2.1", "Tubo, PVC Ocre, DN 150 - fornec./assent.", "m", "100.00"),
        # A IA também passa pela conta, mas a flag reflete a conta de novo.
        _lida("2.2", "Outra linha", "m", "130.00"),
    ]

    novas = linhas_completas("Execução de coletor de esgotos", linhas)

    assert [n.ordem for n in novas] == [1, 2, 3]
    assert [n.servico for n in novas] == [None, "rede_esgoto", None]
    assert [n.conferida for n in novas] == [True, True, False]
    primeira = novas[0]
    assert (primeira.codigo_referencia, primeira.fonte_referencia) == ("90701", "SINAPI")
    assert primeira.preco_unitario == Decimal("10.00")
    assert primeira.preco_total == Decimal("100.00")
    assert primeira.bdi == Decimal("0.2500")  # com ÷ sem − 1, plausível
    assert primeira.pagina == 3


# A planilha da revisão (C1): etapas "VB/UN 1,00" com o total delas, linha do BDI e o total
# geral no rodapé. Lidas como linhas, as etapas contariam em dobro.
PLANILHA_COM_ETAPAS = """PLANILHA ORÇAMENTÁRIA
ITEM DESCRIÇÃO UN QTD PREÇO TOTAL
1 SERVIÇOS PRELIMINARES VB 1,00 15.000,00 15.000,00
1.1 ESCAVACAO MECANICA DE VALA M3 10,00 1.000,00 10.000,00
1.2 PLACA DE OBRA EM CHAPA M2 100,00 50,00 5.000,00
2 PAVIMENTACAO UN 1,00 160.000,00 160.000,00
2.1 RECOMPOSICAO ASFALTICA EM CBUQ M2 1.000,00 160,00 160.000,00
BDI 25,00% VB 1,00 43.750,00 43.750,00
TOTAL GERAL R$ 218.750,00
"""


def test_etapas_e_bdi_lidos_como_linha_ficam_fora_das_somas() -> None:
    lidas = ler_planilha([PLANILHA_COM_ETAPAS])
    novas = linhas_completas("Obra de pavimentação", lidas)

    assert [(n.item, n.tipo) for n in novas] == [
        ("1", "agrupadora"),
        ("1.1", "item"),
        ("1.2", "item"),
        ("2", "agrupadora"),
        ("2.1", "item"),
        (None, "bdi"),
    ]
    assert all(n.e_agrupadora == (n.tipo != "item") for n in novas)
    assert sum(n.preco_total for n in novas if not n.e_agrupadora) == Decimal(175000)
    assert total_declarado([PLANILHA_COM_ETAPAS]) == Decimal("218750.00")
    assert bdi_do_rodape([PLANILHA_COM_ETAPAS]) == Decimal("0.2500")


def test_total_e_subtotal_lidos_como_linha() -> None:
    linhas = [
        _lida("1.1", "Placa de obra em chapa galvanizada", "m2", "100.00"),
        _lida("1.2", "SUBTOTAL DA ETAPA", "vb", "100.00"),
        _lida("1.3", "Valor do BDI", "vb", "100.00"),
    ]
    assert [n.tipo for n in linhas_completas("obra", linhas)] == ["item", "total", "bdi"]


def test_conta_ao_centavo_separa_o_arredondamento() -> None:
    assert conta_ao_centavo(Decimal("3"), Decimal("33.33"), Decimal("99.99"))
    assert not conta_ao_centavo(Decimal("3"), Decimal("33.33"), Decimal("100.00"))


def test_lotes_com_o_mesmo_item_nao_somem() -> None:
    """M3: o mesmo item em dois lotes (seções diferentes) conta duas vezes; a cópia do mesmo
    trecho na mesma seção conta uma."""
    linha = "1.1 MOBILIZACAO E DESMOBILIZACAO DE EQUIPAMENTOS VB 1,00 5.000,00 5.000,00"
    lote_1 = f"1 - LOTE 01 REDE DE AGUA\n{linha}\n"
    lote_2 = f"2 - LOTE 02 REDE DE ESGOTO\n{linha}\n"
    assert len(ler_planilha([lote_1 + lote_2])) == 2
    assert len(ler_planilha([lote_1, lote_1])) == 1


def test_pai_so_agrupa_filhos_da_mesma_secao() -> None:
    """N2: "1" e "2" são folhas do lote 1; "1.1" e "1.2" são do lote 2. Nada é agrupadora."""
    linhas = [
        _lida("1", "Placa de obra em chapa galvanizada", "m2", "100.00", secao="LOTE 1"),
        _lida("2", "Locação de container", "un", "100.00", secao="LOTE 1"),
        _lida("1.1", "Escavação mecânica de vala", "m3", "100.00", secao="LOTE 2"),
        _lida("1.2", "Reaterro compactado de vala", "m3", "100.00", secao="LOTE 2"),
    ]
    assert [n.tipo for n in linhas_completas("obra", linhas)] == ["item"] * 4
    # Na mesma seção, o "1" com "1.1" continua agrupadora.
    mesma = [replace(li, secao="LOTE 1") for li in linhas]
    assert [n.tipo for n in linhas_completas("obra", mesma)][0] == "agrupadora"
