"""Entrada e saída da API para as ações no edital: ver depois, anotações e contestação da análise.

Os limites de texto são conferidos aqui com mensagem em português (o `max_length` do pydantic
responderia em inglês); as funções de `radar.editais` conferem de novo antes de gravar. A data
do "ver depois" depende do relógio: quem a confere é `radar.editais.adiar`.
"""

from datetime import date
from typing import Literal, Self

from pydantic import BaseModel, model_validator

from radar.api.identidade import nome_de_exibicao
from radar.api.modelos import iso_com_fuso
from radar.editais import Adiamento, Anotacao

ANOTACAO_MAX = 1000
CAMPO_MAX = 80
TRECHO_MAX = 500
TEXTO_MAX = 500


class AdiarIn(BaseModel):
    # O dia (Brasília) em que o edital volta para a fila: de amanhã até 60 dias à frente.
    ate: date


class AdiamentoOut(BaseModel):
    # AAAA-MM-DD.
    ate: str
    # Só a parte antes do `@`, como na triagem.
    por: str
    em: str


def adiamento_out(adiamento: Adiamento) -> AdiamentoOut:
    em = iso_com_fuso(adiamento.em)
    assert em is not None
    return AdiamentoOut(ate=adiamento.ate.isoformat(), por=nome_de_exibicao(adiamento.por), em=em)


class AnotacaoIn(BaseModel):
    texto: str

    @model_validator(mode="after")
    def _texto_no_limite(self) -> Self:
        self.texto = self.texto.strip()
        if not self.texto:
            raise ValueError("anotação vazia")
        if len(self.texto) > ANOTACAO_MAX:
            raise ValueError(f"anotação acima de {ANOTACAO_MAX} caracteres")
        return self


class AnotacaoOut(BaseModel):
    id: int
    texto: str
    # Quem escreveu (só a parte antes do `@`) e quando.
    por: str
    em: str
    # Foi quem está pedindo que escreveu: só essa pessoa apaga (os outros recebem 403).
    minha: bool


def anotacao_out(anotacao: Anotacao, sub: str) -> AnotacaoOut:
    em = iso_com_fuso(anotacao.em)
    assert em is not None
    return AnotacaoOut(
        id=anotacao.id,
        texto=anotacao.texto,
        por=nome_de_exibicao(anotacao.por),
        em=em,
        minha=anotacao.por_sub == sub,
    )


class ContestacaoIn(BaseModel):
    """`campo` e `trecho` são os do ponto da análise (item, risco ou prazo). Trecho mais longo
    que 500 caracteres vai cortado em 500 por quem chama. Em `faltou`, pelo menos o trecho do
    edital ou o texto."""

    campo: str
    trecho: str = ""
    tipo: Literal["errado", "faltou"]
    texto: str | None = None

    @model_validator(mode="after")
    def _nos_limites(self) -> Self:
        self.campo = self.campo.strip()
        self.trecho = self.trecho.strip()
        self.texto = (self.texto or "").strip() or None
        if not self.campo:
            raise ValueError("campo vazio")
        if len(self.campo) > CAMPO_MAX:
            raise ValueError(f"campo acima de {CAMPO_MAX} caracteres")
        if len(self.trecho) > TRECHO_MAX:
            raise ValueError(f"trecho acima de {TRECHO_MAX} caracteres")
        if self.texto is not None and len(self.texto) > TEXTO_MAX:
            raise ValueError(f"texto acima de {TEXTO_MAX} caracteres")
        if self.tipo == "faltou" and not self.trecho and self.texto is None:
            raise ValueError("diga o que faltou: o trecho do edital ou um texto")
        return self
