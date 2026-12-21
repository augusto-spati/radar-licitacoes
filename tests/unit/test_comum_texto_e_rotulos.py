"""O que `analise` e `editais` usam igual e por isso mora em `radar.comum`."""

import pytest

from radar.comum.rotulos import ROTULOS_CAMPO_ANALISE, rotulo_campo_analise
from radar.comum.texto_livre import (
    FRASE_CARACTERE_INVALIDO,
    recusar_caractere_invalido,
    tem_caractere_invalido,
)


@pytest.mark.parametrize("texto", ["a\u0000b", "\udfff"])
def test_caractere_invalido(texto: str) -> None:
    assert tem_caractere_invalido(texto)
    with pytest.raises(ValueError, match=FRASE_CARACTERE_INVALIDO):
        recusar_caractere_invalido(texto)


def test_texto_comum_passa() -> None:
    assert not tem_caractere_invalido("linha\n\tção 😀")


@pytest.mark.parametrize(
    ("campo", "rotulo"),
    [
        ("atestados", "Atestado técnico"),
        ("indice_lg", "Liquidez geral (LG)"),
        ("indice_xy", "Índice XY"),
        ("novo_campo", "Novo campo"),
        ("", ""),
    ],
)
def test_rotulo_do_campo(campo: str, rotulo: str) -> None:
    assert rotulo_campo_analise(campo) == rotulo


def test_tabela_cobre_os_indices_contabeis() -> None:
    assert {"indice_lg", "indice_lc", "indice_sg", "indice_eg"} <= set(ROTULOS_CAMPO_ANALISE)
