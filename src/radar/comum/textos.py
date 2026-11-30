"""Texto do objeto do edital que vai ao embedding, e o hash dele.

Fica em `comum` porque dois módulos independentes precisam da mesma regra: `analise` (que
embeda e grava o hash) e `editais` (que escolhe quem precisa de vetor novo comparando o hash).
"""

import hashlib


def texto_do_objeto(objeto: str, max_caracteres: int) -> str:
    """Espaços colapsados e cortado em `max_caracteres` (o começo diz o assunto)."""
    return " ".join(objeto.split())[:max_caracteres]


def hash_texto(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()
