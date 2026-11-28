"""Preferência de prioridade por usuário (etapa 8c): lê e grava, sem commit."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from radar.editais.modelos import CRITERIOS, PreferenciaUsuario


def ler_prioridade(sessao: Session, sub: str) -> tuple[str, ...]:
    """A ordem gravada do usuário, ou a padrão se ele nunca escolheu."""
    gravada = sessao.scalar(
        select(PreferenciaUsuario.prioridade).where(PreferenciaUsuario.sub == sub)
    )
    return tuple(gravada) if gravada is not None else CRITERIOS


def gravar_prioridade(
    sessao: Session, sub: str, prioridade: Sequence[str], agora: datetime
) -> tuple[str, ...]:
    """Grava (ou troca) a ordem do usuário; o último a gravar vence. Sem commit.

    ValueError se `prioridade` não for uma permutação dos critérios.
    """
    ordem = tuple(prioridade)
    if len(ordem) != len(CRITERIOS) or set(ordem) != set(CRITERIOS):
        raise ValueError(f"prioridade deve ser uma permutação de {CRITERIOS}: {ordem}")
    valores = {"prioridade": list(ordem), "atualizado_em": agora}
    sessao.execute(
        insert(PreferenciaUsuario)
        .values(sub=sub, **valores)
        .on_conflict_do_update(index_elements=["sub"], set_=valores)
    )
    return ordem
