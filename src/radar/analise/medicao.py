"""Quais campos da extração têm acerto medido e aprovado (`[campos_medidos]` de config/ia.toml).

O que não tem acerto medido não aparece como fato: a API marca o item com `medido = false`, a
tela o recolhe em "Lido pela IA, ainda não conferido", a comparação nunca o deixa em
`nao_atende` (no máximo `verificar`) e o ponto contestável que depende dele vira hipótese.
Na dúvida, contém: sem o arquivo ou sem a seção, nenhum campo é medido.
"""

import logging
import tomllib
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from radar.analise.exigencias import CAMPOS
from radar.comum.config import obter_config

logger = logging.getLogger(__name__)

# Capital ou patrimônio exigido em % (o `percentual` ao lado do valor em reais): o número em
# reais sai do percentual que a IA leu, então vale o registro do percentual, não o do campo.
CHAVE_PERCENTUAL = "capital_pl_percentual"
CHAVES: tuple[str, ...] = (*CAMPOS, CHAVE_PERCENTUAL)
TODOS: frozenset[str] = frozenset(CHAVES)

# Campo do item da comparação (ou da evidência do ponto contestável) -> campo da extração.
_CAMPO_DA_EXTRACAO = {
    "atestados": "atestado_tecnico",
    "documentos": "documento_habilitacao",
    "garantia_proposta_percentual": "garantia_proposta",
    "garantia_contratual_percentual": "garantia_contratual",
    "prazo_execucao_dias": "prazo_execucao",
    "indices_contabeis": "indice_contabil",
    "prazos_processo": "prazo_processo",
}
_COM_PERCENTUAL = frozenset({"capital_social_minimo", "patrimonio_liquido_minimo"})


def ler_campos_medidos(caminho: Path) -> frozenset[str]:
    """A lista `medidos` da seção `[campos_medidos]`. Sem a seção, vazia; nome que não é
    campo da extração (erro de digitação) falha."""
    with caminho.open("rb") as arquivo:
        dados = tomllib.load(arquivo)
    secao = dados.get("campos_medidos")
    if secao is None:
        return frozenset()
    medidos = secao.get("medidos") if isinstance(secao, dict) else None
    if not isinstance(medidos, list) or not all(isinstance(c, str) for c in medidos):
        raise ValueError("[campos_medidos] medidos precisa ser uma lista de nomes de campo")
    desconhecidos = sorted(set(medidos) - TODOS)
    if desconhecidos:
        raise ValueError(f"[campos_medidos] campos desconhecidos: {', '.join(desconhecidos)}")
    return frozenset(medidos)


@lru_cache(maxsize=4)
def _do_arquivo(caminho: Path) -> frozenset[str]:
    try:
        return ler_campos_medidos(caminho)
    except FileNotFoundError:
        logger.warning("campos_medidos_sem_arquivo", extra={"caminho": str(caminho)})
        return frozenset()


def campos_medidos() -> frozenset[str]:
    """O registro do `config/ia.toml` do processo (`RADAR_CONFIG_IA`)."""
    return _do_arquivo(obter_config().config_ia)


def chave_do_campo(campo: str, exigencias: Mapping[str, Any] | None = None) -> str:
    """O nome no registro para o campo de um item da comparação, de uma evidência ou da ficha.

    `indice_lg` e afins são `indice_contabil`; capital ou patrimônio com `percentual` nas
    exigências gravadas é `capital_pl_percentual`."""
    if campo.startswith("indice_") and campo not in CAMPOS:
        return "indice_contabil"
    if campo in _COM_PERCENTUAL and exigencias is not None:
        valor = exigencias.get(campo)
        if isinstance(valor, Mapping) and valor.get("percentual") is not None:
            return CHAVE_PERCENTUAL
    return _CAMPO_DA_EXTRACAO.get(campo, campo)


def medido(
    campo: str, medidos: frozenset[str], exigencias: Mapping[str, Any] | None = None
) -> bool:
    return chave_do_campo(campo, exigencias) in medidos
