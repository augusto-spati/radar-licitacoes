"""Curva ABC, BDI declarado e as linhas completas da planilha (sem banco)."""

from datetime import date
from decimal import Decimal

from radar.precos import LinhaPlanilha, PlanilhaLinha, curva_abc, linhas_completas
from radar.precos.planilha_completa import bdis_declarados, resumo_abc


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
