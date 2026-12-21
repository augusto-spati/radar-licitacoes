import pytest

from radar.editais import recusar_caractere_invalido


@pytest.mark.parametrize("texto", ["a\u0000b", "\u0000", "a\ud800b", "\udfff"])
def test_recusa_nul_e_substituto_solto(texto: str) -> None:
    with pytest.raises(ValueError, match="o texto tem caractere inválido"):
        recusar_caractere_invalido(texto)


@pytest.mark.parametrize("texto", ["", "linha\n\toutra", "ção – 😀", "\x1b[0m"])
def test_aceita_o_resto(texto: str) -> None:
    assert recusar_caractere_invalido(texto) == texto
