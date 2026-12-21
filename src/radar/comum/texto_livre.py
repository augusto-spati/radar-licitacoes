"""Texto livre que a empresa escreve (anotação, item do checklist, contestação, observação,
texto do perfil).

Fica em `comum` porque dois módulos independentes precisam da mesma regra: `editais` (as ações
no edital) e `analise` (o perfil da empresa, gravado em JSONB, que recusa os mesmos caracteres).

Um lugar só para o que nenhum desses campos guarda: o caractere NUL, que o Postgres recusa em
`text` (o driver estoura `DataError`), e o substituto solto (metade de um par UTF-16, que chega
por `"\\ud800"` no JSON), que não é texto e não codifica em UTF-8. Os outros caracteres de
controle valem: quebra de linha e tabulação fazem parte de uma anotação. O nome da visão salva
é mais estreito e tem a regra dele (`visoes.normalizar_nome_visao`).
"""

FRASE_CARACTERE_INVALIDO = "o texto tem caractere inválido"


def tem_caractere_invalido(texto: str) -> bool:
    """Se `texto` tem NUL ou substituto solto: o que o banco não guarda nem compara."""
    return any(c == "\x00" or "\ud800" <= c <= "\udfff" for c in texto)


def recusar_caractere_invalido(texto: str) -> str:
    """Devolve `texto` como veio. ValueError, com mensagem para a tela, se ele tiver NUL ou
    substituto solto."""
    if tem_caractere_invalido(texto):
        raise ValueError(FRASE_CARACTERE_INVALIDO)
    return texto
