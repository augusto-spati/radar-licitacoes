"""Entrada e saída da API para o acompanhamento por etapa e o checklist do edital.

Os limites de texto são conferidos aqui com mensagem em português (o `max_length` do pydantic
responderia em inglês); as funções de `radar.editais` conferem de novo antes de gravar.
"""

from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, model_validator

from radar.api.identidade import nome_de_exibicao
from radar.api.modelos import (
    AcompanhamentoOut,
    EditalResumoOut,
    MotivoPerda,
    acompanhamento_out,
    iso_com_fuso,
    resumo_out,
)
from radar.editais import Checklist, ItemChecklist, PrazoDaSemana, Quadro, SugestaoChecklist

OBSERVACAO_MAX = 200
ITEM_MAX = 120


class AcompanhamentoIn(BaseModel):
    etapa: Literal["proposta_enviada", "resultado"]
    resultado: Literal["vencemos", "perdemos"] | None = None
    motivo: MotivoPerda | None = None
    observacao: str | None = None

    @model_validator(mode="after")
    def _coerente(self) -> Self:
        self.observacao = (self.observacao or "").strip() or None
        if (self.etapa == "resultado") != (self.resultado is not None):
            raise ValueError("resultado é obrigatório na etapa resultado e só vale nela")
        if self.motivo is not None and self.resultado != "perdemos":
            raise ValueError("motivo só vale para perdemos")
        if self.observacao is not None and len(self.observacao) > OBSERVACAO_MAX:
            raise ValueError(f"observação acima de {OBSERVACAO_MAX} caracteres")
        if self.observacao is not None and self.etapa != "resultado":
            raise ValueError("observação só vale na etapa resultado")
        return self


class CartaoAcompanhamentoOut(EditalResumoOut):
    """O resumo do edital (sem a nota de aderência, como no painel) e o que o quadro mostra."""

    acompanhamento: AcompanhamentoOut | None
    checklist_feitos: int
    checklist_total: int
    # O edital teve mudança relevante nos últimos 7 dias (o selo "Edital alterado").
    alterado: bool


class EtapaDoQuadroOut(BaseModel):
    chave: Literal["avaliando", "participar", "proposta_enviada", "resultado"]
    editais: list[CartaoAcompanhamentoOut]


class PrazoDaSemanaOut(BaseModel):
    """Um prazo dos próximos 7 dias de um edital acompanhado.

    `quando`: data e hora de Brasília sem fuso (como as datas do edital) ou, com `dia_inteiro`,
    só a data; `ate` é o último dia de um período (visita "de 01/12 a 05/12"). `a_conferir`:
    data lida pela IA no edital, sem acerto medido.
    """

    id_publico: str
    objeto: str
    orgao_nome: str
    tipo: Literal["encerramento", "sessao", "visita_tecnica", "impugnacao", "esclarecimento"]
    quando: str
    ate: str | None
    dia_inteiro: bool
    a_conferir: bool


class QuadroOut(BaseModel):
    # Sempre as quatro etapas, nesta ordem: avaliando, participar, proposta_enviada, resultado.
    etapas: list[EtapaDoQuadroOut]
    # Do prazo mais próximo para o mais distante.
    semana: list[PrazoDaSemanaOut]


def _prazo_out(prazo: PrazoDaSemana) -> PrazoDaSemanaOut:
    dia_inteiro = not isinstance(prazo.inicio, datetime)
    return PrazoDaSemanaOut(
        id_publico=prazo.edital.id_publico,
        objeto=prazo.edital.objeto,
        orgao_nome=prazo.edital.orgao_nome,
        tipo=prazo.tipo,  # type: ignore[arg-type]
        quando=prazo.inicio.isoformat(),
        ate=None if prazo.fim is None else prazo.fim.isoformat(),
        dia_inteiro=dia_inteiro,
        a_conferir=prazo.a_conferir,
    )


def quadro_out(quadro: Quadro) -> QuadroOut:
    return QuadroOut(
        etapas=[
            EtapaDoQuadroOut(
                chave=etapa.chave,
                editais=[
                    CartaoAcompanhamentoOut(
                        **resumo_out(c.edital).model_dump(),
                        acompanhamento=(
                            None
                            if c.acompanhamento is None
                            else acompanhamento_out(c.acompanhamento)
                        ),
                        checklist_feitos=c.checklist_feitos,
                        checklist_total=c.checklist_total,
                        alterado=c.alterado,
                    )
                    for c in etapa.editais
                ],
            )
            for etapa in quadro.etapas
        ],
        semana=[_prazo_out(p) for p in quadro.semana],
    )


class ItemChecklistIn(BaseModel):
    item: str
    feito: bool

    @model_validator(mode="after")
    def _item_no_limite(self) -> Self:
        self.item = self.item.strip()
        if not self.item:
            raise ValueError("item vazio")
        if len(self.item) > ITEM_MAX:
            raise ValueError(f"item acima de {ITEM_MAX} caracteres")
        return self


class ItemChecklistOut(BaseModel):
    item: str
    feito: bool
    # Quem pôs ou marcou por último (só a parte antes do `@`) e quando.
    por: str
    em: str


class SugestaoChecklistOut(BaseModel):
    """Uma exigência que a análise leu no edital, pronta para virar item do checklist."""

    # Campo da comparação da análise (`capital_social_minimo`, `atestados`...); vazio se a
    # análise não disse.
    campo: str
    # O que a análise diz que o edital exige ("R$ 250.000,00").
    exigido: str
    # A frase para gravar como item: nome do campo e o exigido, com no máximo 120 caracteres
    # ("Capital social mínimo: R$ 250.000,00").
    texto: str


class ChecklistOut(BaseModel):
    # Na ordem em que entraram na lista.
    itens: list[ItemChecklistOut]
    # O que a análise diz que o edital exige e cujo `texto` ainda não está na lista (no máximo
    # 20).
    sugestoes: list[SugestaoChecklistOut]


def item_checklist_out(item: ItemChecklist) -> ItemChecklistOut:
    em = iso_com_fuso(item.alterado_em)
    assert em is not None
    return ItemChecklistOut(
        item=item.item, feito=item.feito, por=nome_de_exibicao(item.alterado_por), em=em
    )


def _sugestao_out(sugestao: SugestaoChecklist) -> SugestaoChecklistOut:
    return SugestaoChecklistOut(
        campo=sugestao.campo, exigido=sugestao.exigido, texto=sugestao.texto
    )


def checklist_out(checklist: Checklist) -> ChecklistOut:
    return ChecklistOut(
        itens=[item_checklist_out(i) for i in checklist.itens],
        sugestoes=[_sugestao_out(s) for s in checklist.sugestoes],
    )
