"""Resultados da Sanepar: propostas de todas as proponentes e contratos do processo.

O HTML do detalhe (`/licitacao/detalhe/{n}/{aa}`, o mesmo do coletor `radar.coleta.sanepar`)
traz, depois de homologada a licitação:
- por lote (`.sli-accordion`, título "LOTE 1", "Valor máximo do lote: R$ ..."), o bloco
  "Proposta(s)" (`.sli-proposal-row`, nome e valor; a vencedora tem `sli-proposal-row--winner` e
  o texto escondido "(empresa contratada)");
- "Contratos do Processo" (`.sli-contract-link-item`): número, contratada, "Vigência até
  dd/mm/aaaa" e "Total: R$" já com aditivos;
- "Valor Máximo" e "Data Homologação do Processo" nos campos do topo.

O HTML não traz CNPJ, nem a situação das perdedoras (classificada, desclassificada,
inabilitada), nem se o valor é a proposta inicial ou o lance final (o que aparece parece ser a
inicial; a conferência numa ATA está pendente). Aqui sai só o que o HTML diz: lote, ordem,
nome, valor e se venceu; situação, posição (ordem de preço) e desconto são da gravação
(`radar.editais.propostas`). A ATA e o "PROPOSTAS BB" em PDF têm mais, mas a ATA tem nomes de
pessoas: fica fora (ver o relatório da frente).

A coleta é por GET na lista de encerradas (`Situacao=Concluido`, filtro `Objeto=`), ordenada por
publicação, da mais nova para a mais antiga. O portal de transparência
(`transparencia.sanepar.com.br`) tem robots `Disallow: /`: nada daqui o acessa, nem o link "Ver
detalhes do contrato" (só o número do contrato sai dele).
"""

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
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
MAX_PAGINAS_BUSCA = 30  # páginas por termo numa rodada; o resto fica para a próxima
TAMANHO_PAGINA = 20  # linhas por página da lista (visto em 29/11/2026)

_CONTRATO = re.compile(r"Contrato\s+(\S+)", re.I)
_CONTRATO_ID = re.compile(r"/contract/detail/(\d+)")
# "LOTE 1", "LOTE: 1", "LOTE - 2", "LOTE 03", "Lote Único".
_LOTE = re.compile(r"lote\W*(\w+)", re.I)
# Formatos de valor aceitos (`valor_reais`), cada um com a sua regra:
_BR_MILHAR = re.compile(r"\d{1,3}(?:\.\d{3})+,\d{2}")  # 12.345,67 (o do portal)
_BR_SIMPLES = re.compile(r"\d+,\d{2}")  # 12345,67
_PONTO_DECIMAL = re.compile(r"\d+\.\d{2}")  # 12345.67
_SO_MILHAR = re.compile(r"\d{1,3}(?:\.\d{3}){2,}")  # 3.000.000 (dois ou mais grupos)
_INTEIRO = re.compile(r"\d+")  # 12345
_NUMERO = re.compile(r"\d[\d.,]*")


class ValorAmbiguo(ErroFonte):
    """Número de dinheiro num formato que não dá para ler sem chutar ("1.234", "1,234.56")."""


@dataclass(frozen=True)
class PropostaLida:
    lote: str  # "1" ("LOTE 1", "LOTE - 1", "LOTE 01"); "UNICO"; "unico" sem acordeão de lote
    ordem: int  # ordem no HTML dentro do lote, 1 em diante
    proponente: str  # como veio (a regra de pessoa física é da gravação)
    valor: Decimal | None
    vencedora: bool
    valor_estimado: Decimal | None  # máximo do lote; sem ele, o "Valor Máximo" do processo
    estimado_do_processo: bool = False  # True quando veio o máximo do processo (reserva)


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
    """O valor em reais do texto (`R$ 3.000.000,00`), com regra explícita por formato.

    Aceita `12.345,67` (milhar com ponto, centavos com vírgula: o do portal), `12345,67`,
    `12345.67` (ponto decimal com dois dígitos), `3.000.000` (dois ou mais grupos de milhar, sem
    centavos) e `12345`. Sem número: None. Qualquer outro formato (`1.234`, que tanto pode ser
    mil quanto 1,234; `1,234.56`; `1.234,5678`) é `ValorAmbiguo`: falha alto em vez de ler
    errado sem aviso. Só o primeiro número do texto conta.
    """
    achado = _NUMERO.search(texto or "")
    if achado is None:
        return None
    numero = achado.group().rstrip(".,")
    if _BR_MILHAR.fullmatch(numero) or _BR_SIMPLES.fullmatch(numero):
        return Decimal(numero.replace(".", "").replace(",", "."))
    if _PONTO_DECIMAL.fullmatch(numero) or _INTEIRO.fullmatch(numero):
        return Decimal(numero)
    if _SO_MILHAR.fullmatch(numero):
        return Decimal(numero.replace(".", ""))
    raise ValorAmbiguo(f"valor em formato ambíguo: {numero!r}")


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))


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
    """ "LOTE: 1", "LOTE - 2", "LOTE 03" → "1", "2", "3"; "Lote Único" → "UNICO"."""
    titulo = _texto(acordeao.css_first(".sli-accordion-title"))
    achado = _LOTE.search(titulo)
    if achado is None:
        return _sem_acento(titulo).upper() or "unico"
    chave = achado.group(1)
    if chave.isdigit():
        return chave.lstrip("0") or "0"
    return _sem_acento(chave).upper()


def _propostas_do_bloco(
    bloco: LexborNode,
    lote: str,
    estimado: Decimal | None,
    primeira_ordem: int,
    do_processo: bool,
) -> list[PropostaLida]:
    lidas: list[PropostaLida] = []
    for linha in bloco.css(".sli-proposal-row"):
        nome = _nome_proponente(linha)
        if not nome:
            continue
        classes = (linha.attributes.get("class") or "").split()
        lidas.append(
            PropostaLida(
                lote=lote,
                ordem=primeira_ordem + len(lidas),
                proponente=nome,
                valor=valor_reais(_texto(linha.css_first(".sli-proposal-value"))),
                vencedora="sli-proposal-row--winner" in classes,
                valor_estimado=estimado,
                estimado_do_processo=do_processo,
            )
        )
    return lidas


def _propostas(arvore: LexborHTMLParser, valor_maximo: Decimal | None) -> list[PropostaLida]:
    """Propostas por lote; `ordem` conta dentro do lote (mesmo com vários blocos nele).

    Dois acordeões que dão o mesmo lote (título fora do padrão) não se misturam: o repetido usa
    a ordem de aparição do acordeão ("2", "3"...) como chave, com aviso.
    """
    acordeoes = arvore.css(".sli-accordion")
    propostas: list[PropostaLida] = []
    if not acordeoes:
        for bloco in arvore.css(".sli-proposals"):
            propostas += _propostas_do_bloco(bloco, "unico", valor_maximo, len(propostas) + 1, True)
        return propostas
    um_lote = len(acordeoes) == 1
    usados: set[str] = set()
    for indice, acordeao in enumerate(acordeoes, start=1):
        lote = _lote(acordeao)
        if lote in usados:
            logger.warning("lote_repetido", extra={"lote": lote, "indice": indice})
            lote = str(indice)
            sufixo = 1
            while lote in usados:
                lote = f"{indice}.{sufixo}"
                sufixo += 1
        usados.add(lote)
        maximo_lote = valor_reais(_texto(acordeao.css_first(".sli-accordion-meta-value")))
        # Um lote só: o máximo do processo vale para ele, se o do lote faltar.
        reserva = maximo_lote is None and um_lote
        estimado = valor_maximo if reserva else maximo_lote
        do_lote: list[PropostaLida] = []
        for bloco in acordeao.css(".sli-proposals"):
            do_lote += _propostas_do_bloco(bloco, lote, estimado, len(do_lote) + 1, reserva)
        propostas += do_lote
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


@dataclass(frozen=True)
class PaginaEncerradas:
    linhas: list[LinhaLista]  # só as publicadas desde `desde` e com selo "Concluído"
    fim: bool  # acabou o termo: página vazia, publicação antes de `desde` ou contador atingido


def pagina_encerradas(
    cliente: ClienteEducado, termo: str, pagina: int, desde: date
) -> PaginaEncerradas:
    """Uma página da lista de encerradas com o termo no objeto.

    A lista vem da publicação mais nova para a mais antiga: a primeira linha antes de `desde`
    encerra o termo. O contador ("24 editais encontrados") também diz onde acaba. Linha com selo
    diferente de "Concluído" é ignorada com aviso (o filtro do site falhou só para ela). Erro HTTP
    e layout quebrado sobem como `ErroFonte` (quem chama decide se para o termo ou a rodada).
    """
    lista = ler_lista(cliente.get(url_encerradas(termo, pagina)).text)
    if not lista.linhas:
        return PaginaEncerradas([], True)
    linhas: list[LinhaLista] = []
    for linha in lista.linhas:
        if linha.data_publicacao is not None and linha.data_publicacao.date() < desde:
            return PaginaEncerradas(linhas, True)
        if not linha.situacao.casefold().startswith("conclu"):
            logger.warning(
                "situacao_inesperada_na_lista",
                extra={"termo": termo, "numero": linha.numero, "selo": linha.situacao},
            )
            continue
        linhas.append(linha)
    ate_aqui = pagina * TAMANHO_PAGINA + len(lista.linhas)
    return PaginaEncerradas(linhas, lista.total is not None and ate_aqui >= lista.total)
