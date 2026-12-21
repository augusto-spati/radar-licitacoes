"""Triagem do edital (etapa 8b): a decisão do Augusto, gravada e apagada sem commit."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from radar.editais.modelos import (
    ESTADOS_TRIAGEM,
    MOTIVO_MAX,
    Acompanhamento,
    Edital,
    EditalAdiado,
    Triagem,
)

EstadoTriagem = Literal["avaliando", "participar", "nao_vamos"]


class TriagemComEtapa(Exception):
    """O edital tem etapa de acompanhamento (proposta enviada ou resultado) e a triagem pedida
    não é "Vamos participar".

    Regra da triagem com o acompanhamento: linha em `acompanhamento` só existe com a triagem
    `participar`, e enquanto ela existir a triagem não sai de `participar` (nem é limpa). Quem
    quer voltar atrás desfaz a etapa primeiro. Assim nenhum toque na triagem apaga uma proposta
    enviada ou um resultado já registrado, e o edital nunca está em duas etapas.
    """


@dataclass(frozen=True)
class TriagemResumo:
    estado: str
    motivo: str | None
    alterado_por: str
    alterado_em: datetime


def edital_existe(sessao: Session, fonte: str, id_na_fonte: str) -> bool:
    achado = sessao.scalar(
        select(Edital.id_na_fonte).where(Edital.fonte == fonte, Edital.id_na_fonte == id_na_fonte)
    )
    return achado is not None


def _tem_etapa(sessao: Session, fonte: str, id_na_fonte: str) -> bool:
    achada = sessao.scalar(
        select(Acompanhamento.etapa).where(
            Acompanhamento.fonte == fonte, Acompanhamento.id_na_fonte == id_na_fonte
        )
    )
    return achada is not None


def _motivo_valido(estado: str, motivo: str | None) -> str | None:
    if estado not in ESTADOS_TRIAGEM:
        raise ValueError(f"estado de triagem inválido: {estado!r}")
    limpo = (motivo or "").strip() or None
    if limpo is None:
        return None
    if len(limpo) > MOTIVO_MAX:
        raise ValueError(f"motivo acima de {MOTIVO_MAX} caracteres")
    if estado != "nao_vamos":
        raise ValueError("motivo só vale para nao_vamos")
    return limpo


def gravar_triagem(
    sessao: Session,
    fonte: str,
    id_na_fonte: str,
    estado: str,
    motivo: str | None,
    alterado_por: str,
    agora: datetime,
) -> TriagemResumo | None:
    """Grava (ou troca) a triagem do edital; o último a gravar vence. Sem commit.

    None se o edital não existe. ValueError para estado ou motivo inválidos. `TriagemComEtapa`
    se o edital tem etapa de acompanhamento e o estado pedido não é `participar`.

    Triar apaga o "ver depois" do edital, na mesma transação: o adiamento é de quem ainda não
    decidiu, e quem desfizer a triagem depois recebe o edital de volta na fila, não escondido
    por uma data esquecida.
    """
    limpo = _motivo_valido(estado, motivo)
    if not edital_existe(sessao, fonte, id_na_fonte):
        return None
    if estado != "participar" and _tem_etapa(sessao, fonte, id_na_fonte):
        raise TriagemComEtapa
    valores = {
        "estado": estado,
        "motivo": limpo,
        "alterado_por": alterado_por,
        "alterado_em": agora,
    }
    sessao.execute(
        insert(Triagem)
        .values(fonte=fonte, id_na_fonte=id_na_fonte, **valores)
        .on_conflict_do_update(index_elements=["fonte", "id_na_fonte"], set_=valores)
    )
    sessao.execute(
        delete(EditalAdiado).where(
            EditalAdiado.fonte == fonte, EditalAdiado.id_na_fonte == id_na_fonte
        )
    )
    return TriagemResumo(estado, limpo, alterado_por, agora)


def apagar_triagem(sessao: Session, fonte: str, id_na_fonte: str) -> bool:
    """Volta o edital a "sem triagem". False se o edital não existe; sem commit.

    `TriagemComEtapa` se o edital tem etapa de acompanhamento."""
    if not edital_existe(sessao, fonte, id_na_fonte):
        return False
    if _tem_etapa(sessao, fonte, id_na_fonte):
        raise TriagemComEtapa
    sessao.execute(
        delete(Triagem).where(Triagem.fonte == fonte, Triagem.id_na_fonte == id_na_fonte)
    )
    return True
