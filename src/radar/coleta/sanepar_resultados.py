"""Resultados da Sanepar: propostas de todas as proponentes e contratos do processo.

O HTML do detalhe (`/licitacao/detalhe/{n}/{aa}`, o mesmo do coletor `radar.coleta.sanepar`)
traz, depois de homologada a licitação:
- por lote (`.sli-accordion`, título "LOTE 1", "Valor máximo do lote: R$ ..."), o bloco
  "Proposta(s)" (`.sli-proposal-row`, nome e valor; a vencedora tem `sli-proposal-row--winner` e
  o texto escondido "(empresa contratada)");
- "Contratos do Processo" (`.sli-contract-link-item`): número, contratada, "Vigência até
  dd/mm/aaaa" e "Total: R$" já com aditivos;
- "Valor Máximo" e "Data Homologação do Processo" nos campos do topo.

O HTML não traz CNPJ nem a situação das perdedoras (classificada, desclassificada,
inabilitada): quem não venceu fica `participante`. A ATA e o "PROPOSTAS BB" em PDF têm mais, mas
a ATA tem nomes de pessoas: fica fora (ver o relatório da frente).

A coleta é por GET na lista de encerradas (`Situacao=Concluido`, filtro `Objeto=`), ordenada por
publicação, da mais nova para a mais antiga. O portal de transparência
(`transparencia.sanepar.com.br`) tem robots `Disallow: /`: nada daqui o acessa, nem o link "Ver
detalhes do contrato" (só o número do contrato sai dele).
"""

import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from selectolax.lexbor import LexborHTMLParser, LexborNode

from radar.coleta.retratos import ClienteEducado, ErroFonte
from radar.coleta.sanepar import BASE, TIPO, LinhaLista, ler_detalhe, ler_lista, parse_data

logger = logging.getLogger(__name__)

SITUACAO_CONCLUIDO = "Concluido"
# Termos do `Objeto=` da lista de encerradas. A busca do site é por UMA palavra do objeto (sem
# acento, como os objetos vêm; "REDE" pega "REDES"; "REDE DE AGUA" não acha nada), conferido em
# 29/11/2026. HIDROMETRO não tem nada em OE (hidrometria deve estar em BS, fora do coletor).
# O recorte fino é o filtro das linhas de `config/filtro.toml`, aplicado depois (quem chama).
TERMOS_BUSCA = (
    "VAZAMENTO",
    "PERDAS",
    "PITOMETRIA",
    "SETORIZACAO",
    "MACROMEDIDORES",
    "LIGACAO",
    "LIGACOES",
    "RAMAIS",
    "REDE",
    "ADUTORA",
)
MAX_PAGINAS_BUSCA = 30  # trava por termo (VAZAMENTO tem 2 páginas)

_DINHEIRO = re.compile(r"(\d{1,3}(?:\.\d{3})*,\d{2})")
_CONTRATO = re.compile(r"Contrato\s+(\S+)", re.I)
_CONTRATO_ID = re.compile(r"/contract/detail/(\d+)")
_LOTE = re.compile(r"lote\s*(\S+)", re.I)


@dataclass(frozen=True)
class PropostaLida:
    lote: str  # "1" ("LOTE 1"); "unico" sem acordeão de lote
    posicao: int  # 1 = menor valor do lote (valor nulo vai para o fim)
    ordem: int  # ordem no HTML, 1 em diante
    proponente: str
    valor: Decimal | None
    situacao: str  # um de SITUACOES_PROPOSTA
    valor_estimado: Decimal | None  # máximo do lote; sem ele, o "Valor Máximo" do processo


@dataclass(frozen=True)
class ContratoLido:
    numero: str
    contratada: str
    vigencia_fim: date | None
    valor_total: Decimal | None
    arquivo: str | None  # id em /licitacao/arquivo/{id} (o PDF do contrato)


@dataclass(frozen=True)
class ResultadoLido:
    numero: str  # "115/26"
    titulo: str
    situacao: str  # selo do detalhe ("Concluído")
    objeto: str
    modalidade: str
    data_publicacao: datetime | None
    data_abertura: datetime | None
    valor_maximo: Decimal | None
    data_homologacao: date | None
    propostas: list[PropostaLida] = field(default_factory=list)
    contratos: list[ContratoLido] = field(default_factory=list)

    @property
    def id_na_fonte(self) -> str:
        return f"{TIPO}-{self.numero}"


def valor_reais(texto: str | None) -> Decimal | None:
    """`R$ 3.000.000,00` ou `3.000.000,00` → Decimal; sem número no formato, None."""
    achado = _DINHEIRO.search(texto or "")
    if achado is None:
        return None
    try:
        return Decimal(achado.group(1).replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None


def _limpo(texto: str | None) -> str:
    return " ".join((texto or "").split())


def _texto(no: LexborNode | None) -> str:
    return _limpo(no.text()) if no is not None else ""


def _nome_proponente(linha: LexborNode) -> str:
    nome = linha.css_first(".sli-proposal-name")
    if nome is None:
        return ""
    for escondido in nome.css(".sli-visually-hidden"):
        escondido.decompose()
    return _texto(nome)


def _lote(acordeao: LexborNode) -> str:
    titulo = _texto(acordeao.css_first(".sli-accordion-title"))
    achado = _LOTE.search(titulo)
    return achado.group(1).lstrip("0") or "0" if achado else titulo or "unico"


def _propostas_do_bloco(
    bloco: LexborNode, lote: str, estimado: Decimal | None
) -> list[PropostaLida]:
    lidas: list[tuple[int, str, Decimal | None, bool]] = []
    for ordem, linha in enumerate(bloco.css(".sli-proposal-row"), start=1):
        nome = _nome_proponente(linha)
        if not nome:
            continue
        classes = (linha.attributes.get("class") or "").split()
        vencedora = "sli-proposal-row--winner" in classes
        lidas.append(
            (ordem, nome, valor_reais(_texto(linha.css_first(".sli-proposal-value"))), vencedora)
        )
    # Posição no ranking de preço do lote; empate e valor nulo seguem a ordem do HTML.
    ranking = sorted(lidas, key=lambda p: (p[2] is None, p[2] or Decimal(0), p[0]))
    posicao = {p[0]: i for i, p in enumerate(ranking, start=1)}
    return [
        PropostaLida(
            lote=lote,
            posicao=posicao[ordem],
            ordem=ordem,
            proponente=nome,
            valor=valor,
            situacao="vencedora" if vencedora else "participante",
            valor_estimado=estimado,
        )
        for ordem, nome, valor, vencedora in lidas
    ]


def _propostas(arvore: LexborHTMLParser, valor_maximo: Decimal | None) -> list[PropostaLida]:
    acordeoes = arvore.css(".sli-accordion")
    propostas: list[PropostaLida] = []
    if not acordeoes:
        for bloco in arvore.css(".sli-proposals"):
            propostas += _propostas_do_bloco(bloco, "unico", valor_maximo)
        return propostas
    um_lote = len(acordeoes) == 1
    for acordeao in acordeoes:
        maximo_lote = valor_reais(_texto(acordeao.css_first(".sli-accordion-meta-value")))
        # Um lote só: o máximo do processo vale para ele, se o do lote faltar.
        estimado = maximo_lote if maximo_lote is not None else (valor_maximo if um_lote else None)
        for bloco in acordeao.css(".sli-proposals"):
            propostas += _propostas_do_bloco(bloco, _lote(acordeao), estimado)
    return propostas


def _contratos(arvore: LexborHTMLParser) -> list[ContratoLido]:
    contratos: list[ContratoLido] = []
    for item in arvore.css(".sli-contract-link-item"):
        numero = ""
        arquivo = None
        link = item.css_first("a.sli-contract-link")
        if link is not None:
            achado = _CONTRATO.search(_texto(link))
            numero = achado.group(1) if achado else ""
            achado_arquivo = re.search(
                r"/licitacao/arquivo/([^/?#]+)", link.attributes.get("href") or ""
            )
            arquivo = achado_arquivo.group(1) if achado_arquivo else None
        if not numero:
            # Sem o PDF do contrato, o número sai do link da transparência (só lido, nunca aberto).
            detalhe = item.css_first("a.sli-contract-detail-link")
            achado = _CONTRATO_ID.search(detalhe.attributes.get("href") or "") if detalhe else None
            numero = achado.group(1) if achado else ""
        partes = [_texto(s) for s in item.css(".sli-contract-link-meta > span")]
        contratada = ""
        vigencia: date | None = None
        total: Decimal | None = None
        for parte in partes:
            if parte.lower().startswith("vigência") or parte.lower().startswith("vigencia"):
                lida = parse_data(parte)
                vigencia = lida.date() if lida else None
            elif parte.lower().startswith("total"):
                total = valor_reais(parte)
            elif parte and not contratada:
                contratada = parte
        if not numero:
            logger.warning("contrato_sem_numero", extra={"contratada": contratada})
            continue
        contratos.append(ContratoLido(numero, contratada, vigencia, total, arquivo))
    return contratos


def ler_resultado(html: str, numero: str) -> ResultadoLido:
    """Lê o detalhe inteiro (cabeçalho do `ler_detalhe`, propostas e contratos).

    Detalhe sem título é layout quebrado (`ErroFonte`, como no coletor). Sem bloco de propostas
    (fracassada, revogada, ainda em julgamento) volta com `propostas` vazio.
    """
    detalhe = ler_detalhe(html)
    arvore = LexborHTMLParser(html)
    campos: dict[str, str] = {}
    for item in arvore.css(".sli-info-item"):
        rotulo = item.css_first(".sli-info-label")
        valor = item.css_first(".sli-info-value")
        if rotulo is not None and valor is not None:
            campos[_texto(rotulo)] = _texto(valor)
    valor_maximo = valor_reais(campos.get("Valor Máximo"))
    homologacao = parse_data(campos.get("Data Homologação do Processo"))
    return ResultadoLido(
        numero=numero,
        titulo=detalhe.titulo,
        situacao=detalhe.situacao,
        objeto=detalhe.objeto,
        modalidade=detalhe.modalidade,
        data_publicacao=detalhe.data_publicacao,
        data_abertura=detalhe.data_abertura,
        valor_maximo=valor_maximo,
        data_homologacao=homologacao.date() if homologacao else None,
        propostas=_propostas(arvore, valor_maximo),
        contratos=_contratos(arvore),
    )


def url_detalhe(numero: str) -> str:
    """`115/26` → `https://www.sanepar.com.br/licitacao/detalhe/115/26`."""
    return f"{BASE}/licitacao/detalhe/{numero}"


def numero_do_id(id_na_fonte: str) -> str | None:
    """`OE-115/26` → `115/26`; outro formato, None."""
    prefixo = f"{TIPO}-"
    if not id_na_fonte.startswith(prefixo) or not re.fullmatch(
        r"\d+/\d+", id_na_fonte[len(prefixo) :]
    ):
        return None
    return id_na_fonte[len(prefixo) :]


def url_encerradas(termo: str, pagina: int) -> str:
    return (
        f"{BASE}/licitacoes?Tipo={TIPO}&Situacao={SITUACAO_CONCLUIDO}"
        f"&Objeto={quote(termo)}&page={pagina}"
    )


def listar_encerradas(
    cliente: ClienteEducado,
    termo: str,
    desde: date,
    *,
    ao_pedir: Callable[[], bool] = lambda: True,
) -> Iterator[LinhaLista]:
    """Linhas da lista de encerradas com o termo no objeto, publicadas a partir de `desde`.

    A lista vem da publicação mais nova para a mais antiga: a primeira linha antes de `desde`
    encerra o termo. `ao_pedir` é chamado antes de cada GET e, se devolver False, para (é o
    orçamento de requisições da rodada). Linha com selo diferente de "Concluído" é ignorada com
    aviso (o filtro do site falhou só para ela); página sem contador é layout quebrado.
    """
    vistos: set[str] = set()
    for pagina in range(MAX_PAGINAS_BUSCA):
        if not ao_pedir():
            return
        lista = ler_lista(cliente.get(url_encerradas(termo, pagina)).text)
        if not lista.linhas:
            return
        numeros = {linha.numero for linha in lista.linhas}
        if numeros <= vistos:
            logger.warning("lista_repetida", extra={"termo": termo, "pagina": pagina})
            return
        vistos |= numeros
        for linha in lista.linhas:
            if linha.data_publicacao is not None and linha.data_publicacao.date() < desde:
                return
            if not linha.situacao.casefold().startswith("conclu"):
                logger.warning(
                    "situacao_inesperada_na_lista",
                    extra={"termo": termo, "numero": linha.numero, "selo": linha.situacao},
                )
                continue
            yield linha
    raise ErroFonte(f"lista sem fim: mais de {MAX_PAGINAS_BUSCA} páginas em {termo}")
