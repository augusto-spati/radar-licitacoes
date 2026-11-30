"""Regime de licitação do órgão (13.303 x 14.133), sem lista de CNPJ."""

from decimal import Decimal

import pytest

from radar.editais import limite_inexequivel, regime_do_orgao


@pytest.mark.parametrize(
    ("fonte", "nome", "regime"),
    [
        ("sanepar", "Órgão qualquer", "lei_13303"),
        ("compesa", None, "lei_13303"),
        ("caesb", "CAESB", "lei_13303"),
        ("pncp", "COMPANHIA DE SANEAMENTO DE MINAS GERAIS", "lei_13303"),
        ("pncp", "CIA DE SANEAMENTO BASICO DO ESTADO DE SAO PAULO", "lei_13303"),
        ("pncp", "Águas de Teste S.A.", "lei_13303"),
        ("pncp", "SANEAMENTO TESTE S/A", "lei_13303"),
        ("pncp", "SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO", "lei_14133"),
        ("pncp", "MUNICIPIO DE ASSIS", "lei_14133"),
        ("pncp", "AGENCIA REGULADORA", "lei_14133"),
        ("dae_jundiai", "DAE S/A", "lei_13303"),
        ("pncp", None, "lei_14133"),
    ],
)
def test_regime_pela_fonte_ou_pelo_nome(fonte: str, nome: str | None, regime: str) -> None:
    assert regime_do_orgao(fonte, nome) == regime


def test_limite_por_regime() -> None:
    assert limite_inexequivel("lei_13303") == Decimal("0.70")
    assert limite_inexequivel("lei_14133") == Decimal("0.75")
