"""Texto livre que a empresa escreve (anotação, item do checklist, contestação, observação).

Um lugar só para o que nenhum desses campos guarda: o caractere NUL, que o Postgres recusa em
`text` (o driver estoura `DataError`), e o substituto solto (metade de um par UTF-16, que chega
por `"\\ud800"` no JSON), que não é texto e não codifica em UTF-8. Os outros caracteres de
controle valem: quebra de linha e tabulação fazem parte de uma anotação. O nome da visão salva
é mais estreito e tem a regra dele (`visoes.normalizar_nome_visao`).
"""

FRASE_CARACTERE_INVALIDO = "o texto tem caractere inválido"


def recusar_caractere_invalido(texto: str) -> str:
    """Devolve `texto` como veio. ValueError, com mensagem para a tela, se ele tiver NUL ou
    substituto solto."""
    if any(c == "\x00" or "\ud800" <= c <= "\udfff" for c in texto):
        raise ValueError(FRASE_CARACTERE_INVALIDO)
    return texto
