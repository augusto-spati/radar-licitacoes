"""Identidade de quem escreve: vem só das claims do JWT validado pelo API Gateway."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Identidade:
    sub: str
    email: str


# Só existe no `radar api` (127.0.0.1), nunca na Lambda.
IDENTIDADE_LOCAL = Identidade("local", "local")


def identidade_do_evento(evento: Mapping[str, Any] | None) -> Identidade | None:
    """`None` se faltar qualquer nível das claims, ou `sub`/`email` vazios."""
    atual: Any = evento
    for chave in ("requestContext", "authorizer", "jwt", "claims"):
        if not isinstance(atual, Mapping):
            return None
        atual = atual.get(chave)
    if not isinstance(atual, Mapping):
        return None
    sub, email = atual.get("sub"), atual.get("email")
    if not isinstance(sub, str) or not sub or not isinstance(email, str) or not email:
        return None
    return Identidade(sub, email)


def nome_de_exibicao(alterado_por: str) -> str:
    """Parte antes do `@`; sem `@`, o valor inteiro. A API nunca devolve o e-mail."""
    return alterado_por.partition("@")[0]
