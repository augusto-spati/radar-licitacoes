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
        ("dae_jundiai", "Órgão qualquer", "lei_13303"),
        ("pncp", "COMPANHIA DE SANEAMENTO DE MINAS GERAIS", "lei_13303"),
        ("pncp", "COMPANHIA ESTADUAL DE AGUAS E ESGOTOS", "lei_13303"),
        ("pncp", "CIA DE SANEAMENTO BASICO DO ESTADO DE SAO PAULO SABESP", "lei_13303"),
        ("pncp", "CASAN", "lei_13303"),
        ("pncp", "Embasa", "lei_13303"),
        ("pncp", "SANEPAR SA", "lei_13303"),
        ("pncp", "Águas de Teste S.A.", "lei_13303"),
        ("pncp", "SANEAMENTO TESTE S/A", "lei_13303"),
        ("pncp", "DAE S/A - AGUA E ESGOTO", "lei_13303"),
        ("pncp", "EMPRESA MUNICIPAL DE SANEAMENTO", "lei_13303"),
        # Os mesmos nomes do catálogo de pontos contestáveis (auditoria de 30/11/2026).
        ("pncp", "CIA URBANIZADORA DA NOVA CAPITAL DO BRASIL - NOVACAP", "lei_13303"),
        ("pncp", "Companhia de Habitação da Baixada Santista/SP", "lei_13303"),
        ("pncp", "COHAB SANTISTA", "lei_13303"),
        ("pncp", "SERVICO DE AGUA E ESGOTO DE PIRASSUNUNGA", "lei_14133"),
        ("pncp", "SAEP", "lei_14133"),
        ("pncp", "Secretaria de Habitação e Urbanização", "lei_14133"),
        ("pncp", "SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO", "lei_14133"),
        ("pncp", "SAAE DE S.A. DO SUL", "lei_14133"),
        ("pncp", "MUNICIPIO DE ASSIS", "lei_14133"),
        ("pncp", "AGENCIA REGULADORA", "lei_14133"),
        # "CIA" solto não é estatal: unidade militar, polícia.
        ("pncp", "1a CIA DE COMANDO", "lei_14133"),
        ("pncp", "COMPANHIA DE POLICIA MILITAR", "lei_14133"),
        ("pncp", "CIA TESTE", "nao_identificado"),
        ("pncp", "Órgão Teste", "nao_identificado"),
        # "DESO" é sigla: palavra inteira, não pedaço ("DESOBSTRUÇÃO").
        ("pncp", "DESOBSTRUCAO LTDA", "nao_identificado"),
        ("pncp", None, "nao_identificado"),
    ],
)
def test_regime_pela_fonte_ou_pelo_nome(fonte: str, nome: str | None, regime: str) -> None:
    assert regime_do_orgao(fonte, nome) == regime


def test_limite_por_regime() -> None:
    assert limite_inexequivel("lei_13303") == Decimal("0.70")
    assert limite_inexequivel("lei_14133") == Decimal("0.75")
    assert limite_inexequivel("nao_identificado") == Decimal("0.75")
