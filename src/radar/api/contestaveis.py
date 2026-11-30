"""Saída de `GET /api/contestaveis/{id}`: pontos contestáveis, prazo-limite e minuta."""

import logging
import re
from datetime import date

from pydantic import BaseModel

from radar.analise import (
    CABECALHO_MINUTA,
    AnaliseLida,
    Catalogo,
    CitacaoForaDoCatalogo,
    Contestaveis,
    DadosEdital,
    DadosMinuta,
    Forca,
    FundamentoPonto,
    OrigemRegime,
    Regime,
    TipoPedido,
    avaliar_contestaveis,
    data_do_certame,
    gerar_minuta,
    pagina_no_documento,
)
from radar.analise import EvidenciaContestavel as Evidencia
from radar.analise import PrazoContestavel as Prazo
from radar.api.modelos import link_http, link_reserva
from radar.editais import EditalDetalhe

logger = logging.getLogger(__name__)

AVISO_CONTESTAVEIS = (
    "Triagem automática por regras, sobre o que a IA extraiu do edital: não é parecer jurídico."
    ' Só aparecem teses de um catálogo fechado; as marcadas como "a conferir" não tiveram o'
    " inteiro teor verificado. Confira o trecho no edital antes de agir."
)


class EvidenciaOut(BaseModel):
    campo: str
    trecho: str
    # Título do documento (PDF) onde está o trecho e a página dentro dele.
    documento: str | None
    pagina: int | None


class PrazoOut(BaseModel):
    # Sessão de abertura considerada (ISO sem fuso, hora de Brasília) e o último dia (AAAA-MM-DD).
    data_abertura: str | None
    data_limite: str | None
    dias_uteis_antes: int
    dias_uteis_restantes: int | None
    vencido: bool | None
    origem: str
    fundamento: FundamentoPonto | None
    evidencia: EvidenciaOut | None
    aviso: str


class PontoContestavelOut(BaseModel):
    id: str
    titulo: str
    forca: Forca
    condicional: bool
    tipo_pedido: TipoPedido
    resumo: str
    argumento: str
    fundamentos: list[FundamentoPonto]
    evidencias: list[EvidenciaOut]


class ContestaveisOut(BaseModel):
    id_publico: str
    # Falso: o edital ainda não foi analisado por IA; só o prazo vem preenchido.
    analisado: bool
    versao_catalogo: str
    regime: Regime
    regime_origem: OrigemRegime
    aviso: str
    prazo: PrazoOut
    pontos_contestaveis: list[PontoContestavelOut]
    # Rascunho em Markdown (por template, sem IA); nulo sem ponto contestável.
    minuta: str | None
    minuta_cabecalho: str
    minuta_arquivo: str


def _no_pdf(evidencia: Evidencia, lida: AnaliseLida | None) -> Evidencia:
    """A página gravada é a do texto juntado dos documentos; sai a do PDF, com o título."""
    if lida is None:
        return evidencia
    local = pagina_no_documento(lida.documentos, evidencia.pagina)
    if local is None:
        return evidencia
    return evidencia.model_copy(update={"documento": local[0].titulo, "pagina": local[1]})


def _evidencia_out(evidencia: Evidencia) -> EvidenciaOut:
    return EvidenciaOut(**evidencia.model_dump())


def _prazo_out(prazo: Prazo) -> PrazoOut:
    return PrazoOut(
        data_abertura=None if prazo.data_abertura is None else prazo.data_abertura.isoformat(),
        data_limite=None if prazo.data_limite is None else prazo.data_limite.isoformat(),
        dias_uteis_antes=prazo.dias_uteis_antes,
        dias_uteis_restantes=prazo.dias_uteis_restantes,
        vencido=prazo.vencido,
        origem=prazo.origem,
        fundamento=prazo.fundamento,
        evidencia=None if prazo.evidencia is None else _evidencia_out(prazo.evidencia),
        aviso=prazo.aviso,
    )


def _nome_do_arquivo(id_publico: str) -> str:
    return f"minuta-{re.sub(r'[^A-Za-z0-9]+', '-', id_publico).strip('-').lower()}.md"


def contestaveis_out(
    edital: EditalDetalhe, lida: AnaliseLida | None, catalogo: Catalogo, hoje: date
) -> ContestaveisOut:
    """Calculado na leitura, sem IA: muda com o catálogo e com o dia, sem regravar nada."""
    dados = DadosEdital(
        fonte=edital.fonte,
        orgao_nome=edital.orgao_nome,
        valor_estimado=edital.valor_estimado,
        data_abertura=data_do_certame(
            edital.data_abertura_proposta, edital.data_encerramento_proposta
        ),
    )
    bruto = avaliar_contestaveis(
        None if lida is None else lida.analise.exigencias, dados, catalogo, hoje
    )
    prazo = bruto.prazo
    if prazo.evidencia is not None:
        prazo = prazo.model_copy(update={"evidencia": _no_pdf(prazo.evidencia, lida)})
    resultado: Contestaveis = bruto.model_copy(
        update={
            "prazo": prazo,
            "pontos": [
                p.model_copy(update={"evidencias": [_no_pdf(e, lida) for e in p.evidencias]})
                for p in bruto.pontos
            ],
        }
    )
    link = link_http(edital.link_origem) or link_reserva(edital.fonte, edital.id_na_fonte)
    try:
        minuta = gerar_minuta(
            resultado,
            DadosMinuta(
                orgao_nome=edital.orgao_nome,
                identificacao=f"{edital.modalidade_nome} {edital.id_na_fonte}".strip(),
                objeto=edital.objeto,
                link=link,
            ),
            catalogo,
            hoje,
        )
    except CitacaoForaDoCatalogo as erro:
        # Não sai minuta com citação que o catálogo não tem; os pontos continuam na tela.
        logger.error(
            "minuta_citacao_fora_do_catalogo",
            extra={"id_publico": edital.id_publico, "citacoes": erro.citacoes},
        )
        minuta = None
    return ContestaveisOut(
        id_publico=edital.id_publico,
        analisado=lida is not None,
        versao_catalogo=resultado.versao_catalogo,
        regime=resultado.regime,
        regime_origem=resultado.regime_origem,
        aviso=AVISO_CONTESTAVEIS,
        prazo=_prazo_out(prazo),
        pontos_contestaveis=[
            PontoContestavelOut(
                id=p.id,
                titulo=p.titulo,
                forca=p.forca,
                condicional=p.condicional,
                tipo_pedido=p.tipo_pedido,
                resumo=p.resumo,
                argumento=p.argumento,
                fundamentos=p.fundamentos,
                evidencias=[_evidencia_out(e) for e in p.evidencias],
            )
            for p in resultado.pontos
        ],
        minuta=minuta,
        minuta_cabecalho=CABECALHO_MINUTA,
        minuta_arquivo=_nome_do_arquivo(edital.id_publico),
    )
