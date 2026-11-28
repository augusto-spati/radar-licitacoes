"""Perfil real sem número de capital ou patrimônio: TOML não tem null, então o campo some."""

from radar.analise.perfil import ler_perfil

BASE = b"""
[empresa]
porte = "epp"
garantia_maxima_percentual = 5
faz_visita_tecnica = true
depende_de_consorcio = false
documentos = []
"""


def test_capital_e_patrimonio_ausentes_ficam_none() -> None:
    perfil = ler_perfil(BASE)
    assert perfil.capital_social is None
    assert perfil.patrimonio_liquido is None
    assert perfil.atestados == []


def test_capital_presente_e_patrimonio_ausente() -> None:
    perfil = ler_perfil(BASE.replace(b"porte", b"capital_social = 800000\nporte"))
    assert perfil.capital_social == 800000
    assert perfil.patrimonio_liquido is None
