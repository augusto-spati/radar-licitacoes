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
    OpcaoDePrazo,
    OrigemContestavel,
    OrigemRegime,
    OrigemSessao,
    RegimeDoEdital,
    TipoPedido,
    avaliar_contestaveis,
    gerar_minuta,
    pagina_no_documento,
    pontos_da_peca,
)
from radar.analise import EvidenciaContestavel as Evidencia
from radar.analise import PrazoContestavel as Prazo
from radar.api.modelos import link_http, link_reserva
from radar.editais import EditalDetalhe

logger = logging.getLogger(__name__)

AVISO_CONTESTAVEIS = (
    "Triagem automática por regras, sobre trechos que a IA leu no edital: não é parecer"
    " jurídico. Citação verdadeira não quer dizer que a cláusula é irregular: confira o trecho"
    ' no edital antes de qualquer decisão. As decisões marcadas como "a conferir" não tiveram o'
    " inteiro teor verificado."
)
MINUTA_SEM_CITACAO_SEGURA = (
    "Minuta indisponível: o texto montado traria citação que não está no catálogo, e por isso"
    " não foi gerado. Os pontos acima continuam valendo como triagem."
)
MINUTA_EDITAL_FECHADO = "Minuta indisponível: o edital não está aberto."
MINUTA_PRAZO_ENCERRADO = (
    "Minuta indisponível: o prazo estimado para impugnar ou pedir esclarecimento encerrou em"
    " {data}. Os pontos acima continuam valendo como triagem; confira no edital se o prazo"
    " foi reaberto."
)
MINUTA_SEM_REGIME = (
    "Minuta indisponível: o Radar não identificou se o órgão é estatal (Lei 13.303/2016) ou"
    " administração direta (Lei 14.133/2021), e a peça depende disso. Confirme o regime no"
    " edital."
)


class EvidenciaOut(BaseModel):
    campo: str
    trecho: str
    # Título do documento (PDF) onde está o trecho e a página dentro dele.
    documento: str | None
    pagina: int | None


class PrazoOut(BaseModel):
    # A sessão considerada (ISO sem fuso, hora de Brasília) e de qual data do cadastro ela veio.
    data_sessao: str | None
    origem_sessao: OrigemSessao | None
    # O limite estimado e a data segura para protocolar, antes dele (AAAA-MM-DD).
    data_limite: str | None
    data_segura: str | None
    dias_uteis_antes: int | None
    dias_uteis_restantes: int | None
    vencido: bool | None
    origem: str
    fundamento: FundamentoPonto | None
    evidencia: EvidenciaOut | None
    # Os prazos legais considerados: um, ou os dois quando o regime não foi identificado
    # (`data_limite` e `data_segura` são então os do mais restritivo).
    opcoes: list[OpcaoDePrazo]
    edital_mais_curto: bool
    aviso: str
    # Prazo lido pela IA no edital, ainda sem acerto medido: não é o limite, é a conferir.
    limite_lido_a_conferir: str | None = None
    dias_lidos_a_conferir: int | None = None


class PontoContestavelOut(BaseModel):
    id: str
    titulo: str
    forca: Forca
    # De onde vem o argumento (lei que rege a contratação, TCU ou analogia): é o que a tela
    # mostra no lugar da força.
    origem: OrigemContestavel
    # Hipótese que o Radar não decidiu: fora da visão principal, sem fundamentos.
    condicional: bool
    tipo_pedido: TipoPedido
    resumo: str
    argumento: str
    # O que limita a tese (jurisprudência contrária, exceção legal).
    ressalva: str | None
    fundamentos: list[FundamentoPonto]
    evidencias: list[EvidenciaOut]


class ContestaveisOut(BaseModel):
    id_publico: str
    # Falso: o edital ainda não foi analisado por IA; só o prazo vem preenchido.
    analisado: bool
    versao_catalogo: str
    # `nao_identificado`: nem estatal conhecida nem administração direta pelo nome; a tela
    # mostra os dois prazos e não há minuta.
    regime: RegimeDoEdital
    # `nome_orgao`: o regime saiu do nome do órgão, não da fonte; a tela pede confirmação.
    regime_origem: OrigemRegime
    aviso: str
    prazo: PrazoOut
    pontos_contestaveis: list[PontoContestavelOut]
    # Rascunho em Markdown (por template, sem IA), só com os pontos que a tela mostra; nulo
    # sem ponto para a peça ou quando reprovado.
    minuta: str | None
    # Por que não há minuta apesar de haver ponto firme (para a tela dizer).
    minuta_indisponivel: str | None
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
        data_sessao=None if prazo.data_sessao is None else prazo.data_sessao.isoformat(),
        origem_sessao=prazo.origem_sessao,
        data_limite=None if prazo.data_limite is None else prazo.data_limite.isoformat(),
        data_segura=None if prazo.data_segura is None else prazo.data_segura.isoformat(),
        dias_uteis_antes=prazo.dias_uteis_antes,
        dias_uteis_restantes=prazo.dias_uteis_restantes,
        vencido=prazo.vencido,
        origem=prazo.origem,
        fundamento=prazo.fundamento,
        evidencia=None if prazo.evidencia is None else _evidencia_out(prazo.evidencia),
        opcoes=prazo.opcoes,
        edital_mais_curto=prazo.edital_mais_curto,
        aviso=prazo.aviso,
        limite_lido_a_conferir=(
            None
            if prazo.limite_lido_a_conferir is None
            else prazo.limite_lido_a_conferir.isoformat()
        ),
        dias_lidos_a_conferir=prazo.dias_lidos_a_conferir,
    )


def _nome_do_arquivo(id_publico: str) -> str:
    return f"minuta-{re.sub(r'[^A-Za-z0-9]+', '-', id_publico).strip('-').lower()}.md"


def _minuta(
    edital: EditalDetalhe, resultado: Contestaveis, catalogo: Catalogo, hoje: date
) -> tuple[str | None, str | None]:
    """(minuta, por que não há). Sem ponto para a peça (só hipótese ou tese fraca de
    impugnação, que a tela esconde) não há minuta nem motivo a dar."""
    if not pontos_da_peca(resultado.pontos):
        return None, None
    if edital.situacao_normalizada != "aberta":
        return None, MINUTA_EDITAL_FECHADO
    if resultado.regime == "nao_identificado":
        return None, MINUTA_SEM_REGIME
    limite = resultado.prazo.data_limite
    if resultado.prazo.vencido and limite is not None:
        # Peça com prazo vencido não se protocola: a tela avisa em vez de oferecer a minuta.
        return None, MINUTA_PRAZO_ENCERRADO.format(data=limite.strftime("%d/%m/%Y"))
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
        return None, MINUTA_SEM_CITACAO_SEGURA
    return minuta, None


def contestaveis_out(
    edital: EditalDetalhe,
    lida: AnaliseLida | None,
    catalogo: Catalogo,
    hoje: date,
    medidos: frozenset[str] | None = None,
) -> ContestaveisOut:
    """Calculado na leitura, sem IA: muda com o catálogo e com o dia, sem regravar nada."""
    dados = DadosEdital(
        fonte=edital.fonte,
        orgao_nome=edital.orgao_nome,
        valor_estimado=edital.valor_estimado,
        valor_do_edital=edital.valor_do_edital,
        data_abertura=edital.data_abertura_proposta,
        data_encerramento=edital.data_encerramento_proposta,
    )
    bruto = avaliar_contestaveis(
        None if lida is None else lida.analise.exigencias, dados, catalogo, hoje, medidos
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
    minuta, indisponivel = _minuta(edital, resultado, catalogo, hoje)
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
                origem=p.origem,
                condicional=p.condicional,
                tipo_pedido=p.tipo_pedido,
                resumo=p.resumo,
                argumento=p.argumento,
                ressalva=p.ressalva,
                fundamentos=p.fundamentos,
                evidencias=[_evidencia_out(e) for e in p.evidencias],
            )
            for p in resultado.pontos
        ],
        minuta=minuta,
        minuta_indisponivel=indisponivel,
        minuta_cabecalho=CABECALHO_MINUTA,
        minuta_arquivo=_nome_do_arquivo(edital.id_publico),
    )
