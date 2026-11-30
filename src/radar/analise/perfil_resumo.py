"""Resumo não sensível do perfil, gravado pela análise para o painel ler."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from radar.analise.modelos import PerfilResumo
from radar.analise.perfil import Perfil


@dataclass(frozen=True)
class ResumoDoPerfil:
    exemplo: bool
    uf_sede: str | None
    valor_maximo_obra: Decimal | None
    atualizado_em: datetime
    # Parâmetros da pontuação de aderência: o bloco `[aderencia]` do perfil (JSON), mais
    # `depende_de_consorcio` e `valor_maximo_obra`. Nunca sai na API.
    aderencia: dict[str, Any] | None = None


def parametros_aderencia(perfil: Perfil) -> dict[str, Any]:
    """O que a pontuação de aderência usa do perfil, em JSON (números como texto decimal)."""
    bloco = perfil.aderencia.model_dump(mode="json", exclude_none=True) if perfil.aderencia else {}
    bloco["depende_de_consorcio"] = perfil.depende_de_consorcio
    if perfil.valor_maximo_obra is not None:
        bloco["valor_maximo_obra"] = str(perfil.valor_maximo_obra)
    return bloco


def gravar_perfil_resumo(sessao: Session, perfil: Perfil, agora: datetime) -> None:
    """Upsert da linha `id = 1`; quem chama faz o commit."""
    linha = sessao.get(PerfilResumo, 1)
    if linha is None:
        linha = PerfilResumo(id=1)
        sessao.add(linha)
    linha.exemplo = perfil.exemplo
    linha.uf_sede = perfil.uf_sede
    linha.valor_maximo_obra = perfil.valor_maximo_obra
    linha.aderencia = parametros_aderencia(perfil)
    linha.atualizado_em = agora


def ler_perfil_resumo(sessao: Session) -> ResumoDoPerfil | None:
    linha = sessao.get(PerfilResumo, 1)
    if linha is None:
        return None
    return ResumoDoPerfil(
        exemplo=linha.exemplo,
        uf_sede=linha.uf_sede,
        valor_maximo_obra=linha.valor_maximo_obra,
        atualizado_em=linha.atualizado_em,
        aderencia=linha.aderencia,
    )
