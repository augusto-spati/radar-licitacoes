"""Pessoa física, MEI e chave do fornecedor (nomes e documentos fictícios)."""

import pytest

from radar.editais.fornecedor import (
    PESSOA_FISICA,
    chave_fornecedor,
    eh_pessoa_fisica,
    nome_exibido,
    nome_normalizado,
)


@pytest.mark.parametrize(
    ("ni", "nome", "tipo", "esperado"),
    [
        ("11122233344", "Fulano de Tal", None, True),  # 11 dígitos
        ("111.222.333-44", "Fulano de Tal", None, True),
        ("33333333000133", "Fulano de Tal 11122233344", None, False),  # MEI: tem CNPJ
        (None, "FULANO DE TAL 111.222.333-44", None, True),  # CPF no nome, sem CNPJ
        ("***.222.333-**", "Fulano de Tal", None, True),  # mascarado, nome sem marca
        ("***.222.333-**", "Alfa Obras Ltda", None, False),  # mascarado, nome de empresa
        (None, "Beta Engenharia", None, False),
        (None, "Maria de Sa", None, True),  # o sobrenome Sá não é "S.A."
        (None, "Gama Hidro S.A.", None, False),
        ("33333333000133", "Alfa Ltda", "PF", True),  # tipoPessoa manda
        (None, "Delta Hidro", "PJ", False),
    ],
)
def test_pessoa_fisica(ni: str | None, nome: str, tipo: str | None, esperado: bool) -> None:
    assert eh_pessoa_fisica(ni, nome, tipo) is esperado


def test_nome_exibido_tira_o_cpf_do_mei_e_esconde_a_pessoa() -> None:
    assert nome_exibido("33333333000133", "FULANO DE TAL 11122233344") == "FULANO DE TAL"
    assert nome_exibido("33333333000133", "FULANO DE TAL - 111.222.333-44") == "FULANO DE TAL"
    assert nome_exibido(None, "FULANO 11122233344") == PESSOA_FISICA
    assert nome_exibido(None, PESSOA_FISICA) == PESSOA_FISICA
    # CNPJ no nome não é CPF.
    assert nome_exibido("33333333000133", "Alfa 33333333000133 Ltda") == "Alfa 33333333000133 Ltda"


def test_nome_normalizado() -> None:
    assert nome_normalizado("Alfa Saneamento Ltda.") == "ALFA SANEAMENTO"
    assert nome_normalizado("ALFA SANEAMENTO LTDA") == "ALFA SANEAMENTO"
    assert nome_normalizado("Construções Ômega S/A") == "CONSTRUCOES OMEGA"
    assert nome_normalizado("Épsilon Obras EIRELI - EPP") == "EPSILON OBRAS"


def test_chave_pelo_cnpj_raiz() -> None:
    assert chave_fornecedor("33333333000133", "Alfa") == chave_fornecedor("33333333000214", "X")
    assert chave_fornecedor(None, "Alfa Ltda.") == ("nome", "ALFA")
    assert chave_fornecedor("123", "Alfa Ltda.") == ("nome", "ALFA")


def test_cpf_com_espaco_ou_barra_tambem_sai_do_nome_do_mei() -> None:
    mei = "33333333000133"
    assert nome_exibido(mei, "FULANO DE TAL 123 456 789 09") == "FULANO DE TAL"
    assert nome_exibido(mei, "FULANO DE TAL 123.456.789/09") == "FULANO DE TAL"
    assert nome_exibido(mei, "FULANO DE TAL 123/456/789-09") == "FULANO DE TAL"
    # Um CNPJ pontuado no nome continua lá.
    assert nome_exibido(mei, "Alfa 12.345.678/0001-90 Ltda") == "Alfa 12.345.678/0001-90 Ltda"
