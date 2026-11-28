"""Prioridade da ordenação (etapa 8c): critérios em faixas, na ordem que o usuário escolhe.

Só valida e resolve a ordem; as expressões SQL das faixas ficam em `filtro.py`, num
dicionário fixo por critério (nenhum texto da requisição vira SQL).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from radar.editais.modelos import CRITERIOS

Criterio = Literal["prazo", "aderencia", "valor", "local"]
ORDEM_PADRAO: tuple[str, ...] = CRITERIOS


@dataclass(frozen=True)
class Prioridade:
    """Ordem dos critérios e os valores do perfil que as faixas usam.

    `Prioridade()` é a ordem de sempre: faixa de prazo e, no desempate, o prazo exato.
    """

    ordem: tuple[str, ...] = ("prazo",)
    uf_sede: str | None = None
    valor_maximo_obra: Decimal | None = None

    def __post_init__(self) -> None:
        vistos: set[str] = set()
        for criterio in self.ordem:
            if criterio not in CRITERIOS:
                raise ValueError(f"critério desconhecido: {criterio}")
            if criterio in vistos:
                raise ValueError(f"critério repetido: {criterio}")
            vistos.add(criterio)
        # Defesa: o CASE das faixas nunca recebe parâmetro nulo.
        if "valor" in vistos and self.valor_maximo_obra is None:
            raise ValueError("critério valor sem valor_maximo_obra")
        if "local" in vistos and self.uf_sede is None:
            raise ValueError("critério local sem uf_sede")


def criterios_disponiveis(
    considerar_veredito: bool, uf_sede: str | None, valor_maximo_obra: Decimal | None
) -> tuple[str, ...]:
    """Os critérios que valem para o perfil, na ordem padrão (Prazo vale sempre)."""
    vale = {
        "prazo": True,
        "aderencia": considerar_veredito,
        "valor": valor_maximo_obra is not None,
        "local": uf_sede is not None,
    }
    return tuple(c for c in ORDEM_PADRAO if vale[c])


def resolver_prioridade(
    ordem: Sequence[str] | None,
    considerar_veredito: bool,
    uf_sede: str | None,
    valor_maximo_obra: Decimal | None,
) -> Prioridade:
    """A prioridade pedida, completada com os disponíveis que faltam (na ordem padrão).

    `ordem` None = os disponíveis na ordem padrão. ValueError para critério repetido ou
    fora dos disponíveis.
    """
    disponiveis = criterios_disponiveis(considerar_veredito, uf_sede, valor_maximo_obra)
    escolhidos: list[str] = []
    for criterio in ordem or ():
        if criterio in escolhidos:
            raise ValueError(f"critério repetido: {criterio}")
        if criterio not in disponiveis:
            raise ValueError(f"critério indisponível: {criterio}")
        escolhidos.append(criterio)
    escolhidos.extend(c for c in disponiveis if c not in escolhidos)
    return Prioridade(tuple(escolhidos), uf_sede, valor_maximo_obra)
