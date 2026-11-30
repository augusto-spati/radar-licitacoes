"""Saída da API para as propostas por licitante e o agregado de concorrentes (Sanepar).

Valores e descontos como string decimal, como no resto da API. `desconto` é a fração
(`0.4053` = 40,53% abaixo do estimado); negativo é proposta acima do estimado.
"""

from collections.abc import Sequence
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from radar.editais.propostas import ConcorrenciaPropostas, Proposta

SituacaoProposta = Literal[
    "vencedora", "classificada", "desclassificada", "inabilitada", "participante"
]


def _decimal(valor: Decimal | None) -> str | None:
    return None if valor is None else str(valor)


class PropostaOut(BaseModel):
    lote: str
    posicao: int
    proponente: str
    cnpj: str | None
    valor: str | None
    situacao: SituacaoProposta
    valor_estimado: str | None
    desconto: str | None


def propostas_out(propostas: Sequence[Proposta]) -> list[PropostaOut]:
    return [
        PropostaOut(
            lote=p.lote,
            posicao=p.posicao,
            proponente=p.proponente,
            cnpj=p.cnpj,
            valor=_decimal(p.valor),
            situacao=p.situacao,  # type: ignore[arg-type]  # o CHECK da tabela garante
            valor_estimado=_decimal(p.valor_estimado),
            desconto=_decimal(p.desconto),
        )
        for p in propostas
    ]


class ConcorrentePropostasOut(BaseModel):
    proponente: str
    cnpj: str | None
    participacoes: int
    vitorias: int
    desconto_mediano: str | None
    posicao_media: str | None
    ultima_participacao: str | None


class ConcorrenciaPropostasOut(BaseModel):
    linha: str | None
    uf: str | None
    licitacoes: int
    disputas: int
    concorrentes: list[ConcorrentePropostasOut]


def concorrencia_out(lida: ConcorrenciaPropostas) -> ConcorrenciaPropostasOut:
    return ConcorrenciaPropostasOut(
        linha=lida.linha,
        uf=lida.uf,
        licitacoes=lida.licitacoes,
        disputas=lida.disputas,
        concorrentes=[
            ConcorrentePropostasOut(
                proponente=c.proponente,
                cnpj=c.cnpj,
                participacoes=c.participacoes,
                vitorias=c.vitorias,
                desconto_mediano=_decimal(c.desconto_mediano),
                posicao_media=_decimal(c.posicao_media),
                ultima_participacao=None
                if c.ultima_participacao is None
                else c.ultima_participacao.isoformat(),
            )
            for c in lida.concorrentes
        ],
    )
