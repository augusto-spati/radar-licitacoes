"""Entrada e saída da API para as visões salvas da lista.

A consulta de uma visão é a query string dos filtros de `GET /api/editais`. Ela é validada pelo
mesmo motor (pydantic) e com os mesmos tipos da rota da lista: os enums `Linha` e `UF` dos
critérios carregados, `FiltroVeredito`, `FiltroTriagem` e `EncerraEmDias`. O que a lista
recusa nessas chaves a visão recusa, e o que a lista aceita a visão aceita. A visão é mais
estreita em dois pontos: só as chaves de filtro (`todos`, `limite`, `ordem` e `ordenar` ficam
de fora) e chave de um valor só não se repete (a lista ficaria com o último).

Guardada, a consulta fica normalizada: chaves na ordem de `CHAVES`, valores repetidos sem
duplicata e na ordem do enum, booleano só quando verdadeiro (`chave=true`) e inteiro sem zeros à
esquerda. Consulta vazia vale: é a lista sem filtro.
"""

from enum import StrEnum
from typing import Any
from urllib.parse import parse_qsl, urlencode

from pydantic import BaseModel, ConfigDict, ValidationError, create_model

from radar.api.modelos import EncerraEmDias, FiltroTriagem, FiltroVeredito
from radar.editais import CONSULTA_VISAO_MAX, Visao

# Na ordem em que são guardadas.
CHAVES = (
    "linha",
    "uf",
    "encerra_em_dias",
    "novos",
    "veredito",
    "triagem",
    "nao_vamos",
    "adiados",
)
_REPETIVEIS = frozenset({"uf", "veredito", "triagem"})
# Teto do texto que chega, antes de normalizar: o guardado tem o seu (`CONSULTA_VISAO_MAX`).
CONSULTA_CRUA_MAX = 2000


class VisaoIn(BaseModel):
    # A query string dos filtros da lista, com ou sem o `?` (ex.: `uf=SP&triagem=sem`).
    consulta: str


class VisaoOut(BaseModel):
    nome: str
    # Normalizada: pronta para `GET /api/editais?{consulta}`.
    consulta: str


def visao_out(visao: Visao) -> VisaoOut:
    return VisaoOut(nome=visao.nome, consulta=visao.consulta)


def modelo_da_consulta(linha: Any, uf: Any) -> type[BaseModel]:
    """Os filtros da lista como modelo, com os enums `Linha` e `UF` de quem montou a API (os
    mesmos da rota `GET /api/editais`) e os mesmos padrões dela."""
    return create_model(
        "ConsultaDaVisao",
        __config__=ConfigDict(extra="forbid"),
        linha=(linha | None, None),
        uf=(list[uf] | None, None),
        encerra_em_dias=(EncerraEmDias | None, None),
        novos=(bool, False),
        veredito=(list[FiltroVeredito] | None, None),
        triagem=(list[FiltroTriagem] | None, None),
        nao_vamos=(bool, False),
        adiados=(bool, False),
    )


def normalizar_consulta(texto: str, modelo: type[BaseModel]) -> str:
    """A consulta validada por `modelo` (de `modelo_da_consulta`) e normalizada.

    ValueError, com mensagem para a tela, se trouxer chave fora de `CHAVES`, chave de um valor
    só repetida, valor que a lista recusaria, ou se for longa demais.
    """
    cru = texto.strip().removeprefix("?")
    if len(cru) > CONSULTA_CRUA_MAX:
        raise ValueError("a consulta da visão é longa demais")
    lidos: dict[str, Any] = {}
    # Como a rota da lista lê a URL: `&` separa, `+` é espaço, valor vazio conta.
    for chave, valor in parse_qsl(cru, keep_blank_values=True):
        if chave not in CHAVES:
            raise ValueError(f"a consulta da visão não aceita a chave {chave!r}")
        if chave in _REPETIVEIS:
            lidos.setdefault(chave, []).append(valor)
        elif chave in lidos:
            raise ValueError(f"a chave {chave!r} aparece mais de uma vez na consulta")
        else:
            lidos[chave] = valor
    try:
        filtros = modelo.model_validate(lidos)
    except ValidationError as erro:
        # Só a chave: a mensagem do pydantic é em inglês.
        campo = str(erro.errors()[0]["loc"][0])
        raise ValueError(f"valor inválido em {campo!r} na consulta da visão") from None
    pares: list[tuple[str, str]] = []
    for chave in CHAVES:
        valor = getattr(filtros, chave)
        if valor is None or valor is False:
            continue
        if valor is True:
            pares.append((chave, "true"))
        elif isinstance(valor, list):
            pares.extend((chave, v.value) for v in _sem_repetir_na_ordem_do_enum(valor))
        else:
            pares.append((chave, str(valor)))
    normalizada = urlencode(pares)
    if len(normalizada) > CONSULTA_VISAO_MAX:
        raise ValueError("a consulta da visão é longa demais")
    return normalizada


def _sem_repetir_na_ordem_do_enum(valores: list[StrEnum]) -> list[StrEnum]:
    if not valores:
        return []
    ordem = list(type(valores[0]))
    return sorted(set(valores), key=ordem.index)
