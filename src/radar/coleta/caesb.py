"""Coletor da Caesb: as licitações dela no Portal de Compras Públicas (PCP), só por GET.

Nota de pré-requisitos: `docs/superpowers/specs/2026-11-29-fonte-caesb.md`. Desde 2025 a Caesb
faz as licitações da Lei 13.303 (RCE, série `LC nnn/aaaa`) no PCP, e elas não vão para o PNCP.
O site antigo da Caesb (BID e KfW, lista só por POST) fica fora.

Decisões do Augusto (29/11/2026):
- **Sem o filtro `orgao=`.** O `robots.txt` do PCP tem `Disallow: *Orgao=*`; para ficar longe
  de qualquer leitura dele, a lista é a do DF inteiro recebendo propostas
  (`/processos?filtroEspecial=0&pagina=N&uf=100153&status=1`) e a Caesb é separada pelo
  "Comprador" de cada cartão (o detalhe confere de novo pelo `razaoSocialComprador`). Nenhum
  outro parâmetro bloqueado pelo `robots.txt` é usado.
- **Só GET**, sem login nem cookie, pelo `ClienteEducado` (User-Agent do projeto, 3 s entre
  requisições, sem retentativa, 403/429 param).

Fluxo de uma rodada (uns 18 GETs hoje: 3 páginas de lista do DF e 14 detalhes da Caesb):
1. as páginas da lista do DF, até ter lido tantos cartões distintos quanto o contador
  "N registros". A ordem (abertura das propostas) não tem desempate estável: dois cartões da
  mesma data podem trocar de página entre cargas. Se a leitura sai incompleta, a lista é lida de
  novo (os cartões se somam, e a leitura para assim que a soma completa o contador), até
  `LEITURAS_DA_LISTA` vezes; incompleta em todas, o retrato falha;
2. o detalhe de cada cartão da Caesb. É HTML de servidor (Next.js); os dados vêm em JSON no
  payload RSC (`self.__next_f.push([1, "..."])`): `process`, `documentosProcesso` e `itens`.
  A página guardada não é o HTML: é o JSON reduzido aos campos que o radar usa. O detalhe traz
  nomes de servidores (pregoeiro, autoridade, apoio) e eles nunca saem do parser.

Falhas: lista sem contador, cartão sem número/link/comprador, contador com página 1 vazia,
detalhe sem RSC ou sem `process`/`documentosProcesso` e detalhe de outro processo ou de outro
comprador são `ErroFonte` (200 malformado nunca vira lista vazia). Um detalhe com erro HTTP
isolado (404, 500) fica com os dados do cartão, como na Sanepar; 403, 429 e falha de transporte
param tudo, e erro em mais de 20% dos detalhes também.

Identificador: `CAESB-{codigoLicitacao}` (o número no fim da URL do detalhe). É único no portal
inteiro e não depende do texto do número do processo, que o próprio portal grafa de dois jeitos
(`LC 187/2026` e `LC198/2026`). O número normalizado fica em `bruto` como rótulo.

Valor: com a licitação aberta o orçamento é sigiloso (`exibirValorReferencia: false`, permitido
pela 13.303): `valor_estimado` fica nulo e `bruto.detalhe.orcamento_sigiloso` verdadeiro (o
edital não tem coluna para isso; a análise tira o sigilo do texto do edital). Com o valor à
mostra, ele só é somado quando todos os itens estão na página e cada um tem quantidade 1 (aí o
valor de referência do item é o total dele); se não, fica nulo (`caesb_valor_ignorado`).

Datas do RSC: ISO sem fuso, em hora de Brasília. `data_publicacao` = `dataHoraPublicacao`;
`data_abertura_proposta` = `dataHoraInicioRecebimentoPropostas`; `data_encerramento_proposta` =
`dataHoraFinalRecebimentoPropostas` (na falta, `dataHoraAbertura`, e na falta do detalhe, a
"Abertura das Propostas" do cartão, `dd/mm/aaaa às HH:MM`).
"""

import json
import logging
import re
import unicodedata
from collections.abc import Generator, Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from selectolax.lexbor import LexborHTMLParser, LexborNode

from radar.coleta.retratos import ClienteEducado, ErroFonte, PaginaColetada

logger = logging.getLogger(__name__)

BASE = "https://www.portaldecompraspublicas.com.br"
UF_DF = "100153"  # código do DF no filtro de UF do PCP
STATUS_RECEBENDO = "1"  # "Recebendo Propostas" no filtro de status
CNPJ = "00082024000137"
ORGAO_NOME = "CAESB"
MUNICIPIO = "Brasília"
PREFIXO_ID = "CAESB-"
MAX_PAGINAS = 10  # por leitura: trava contra paginação sem fim (29 abertos em 3 páginas)
# Leituras da lista até completar o contador (desempate instável). Em 29/11/2026 três cartões
# empatados (07/12 09:00) cruzavam a divisa das páginas 1 e 2, e duas leituras seguidas saíram
# com 28 de 29 (a 3ª completou); cada leitura a mais custa umas 3 páginas e para assim que a
# soma completa.
LEITURAS_DA_LISTA = 6
# Teto de páginas de lista por rodada, somando as leituras (hoje: 3 a 9). Com os detalhes (14
# hoje), uma rodada fica abaixo de 60 GETs, uns 3 minutos a 3 s cada.
MAX_GETS_LISTA = 24
# Onde fica, entre as páginas do retrato, a lista aceita (contador e códigos da Caesb da leitura
# que completou): `extrair` usa só ela, nunca a soma de leituras com contadores diferentes.
URL_LISTA_ACEITA = "https://www.portaldecompraspublicas.com.br/processos#lista-aceita"
FRACAO_DETALHES_COM_ERRO = 0.2
_BLOQUEIO = (403, 429)

_CONTADOR = re.compile(r"(\d[\d.]*)\s*(?:<!-- -->)?\s*registros?\b")
_CODIGO_NA_URL = re.compile(r"^/processos/[^?#]+-(\d+)$")
_DATA_CARTAO = re.compile(r"(\d{2})/(\d{2})/(\d{4})(?:\s+às\s+(\d{1,2}):(\d{2}))?")
_RSC = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
_NUMERO = re.compile(r"^([A-Za-zÀ-ú]+)\s*\.?\s*(\d+)\s*/\s*(\d{4})$")
# Comprador: o id do órgão no slug da URL do detalhe (`/processos/df/...-caesb-5179/`) ou a
# razão social exata. Só a palavra "CAESB" não basta: a FUNDIÁGUA (previdência dos empregados)
# e associações de empregados também a têm no nome.
_ORGAO_NO_SLUG = re.compile(r"^/processos/[a-z]{2}/[^/]*-5179/")
_NOMES_CAESB = frozenset(
    {
        "companhia de saneamento ambiental do distrito federal caesb",
        "companhia de saneamento ambiental do distrito federal",
    }
)

# Campos do `process` que vão para o bruto. Nunca os nomes de pessoas (`nomePregoeiro`,
# `nomeAutoridadeCompetente`, `nomeApoio`, `nomeOperador`).
_CAMPOS_PROCESSO = (
    "codigoLicitacao",
    "numeroProcesso",
    "resumo",
    "razaoSocialComprador",
    "cidadeEstadoComprador",
    "codigoModalidadeLicitacao",
    "tipoPregao",
    "tipoLicitacao",
    "tipoJulgamento",
    "statusProcesso",
    "dataHoraPublicacao",
    "dataHoraInicioRecebimentoPropostas",
    "dataHoraFinalRecebimentoPropostas",
    "dataHoraAbertura",
    "dataHoraLimiteImpugnacoes",
    "dataHoraLimiteEsclarecimentos",
    "exibirValorReferencia",
    "leiDasEstatais13303",
    "legislacaoAplicavel",
    "origemRecurso",
)
_CAMPOS_DOCUMENTO = ("nome", "tipo", "url", "dataHora", "idArquivo", "tipoDownLoad")

# Situação: pelo texto (sem acento, minúsculo) do `statusProcesso` ou do selo do cartão. A ordem
# importa: "Iminência de deserto" é aberta antes de "deserto" ser encerrada.
_SITUACOES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Propostas encerradas, sessão por abrir: ainda não é o fim do processo.
    ("em_julgamento", ("propostas encerrad", "aguardando abertura")),
    ("aberta", ("recebendo proposta", "republicacao", "iminencia de deserto")),
    ("outra", ("suspens",)),
    (
        "encerrada",
        ("finalizad", "desert", "fracassad", "revogad", "anulad", "cancelad", "encerrad"),
    ),
    (
        "em_julgamento",
        (
            "sessao publica",
            "em andamento",
            "adjudicacao",
            "homologacao",
            "habilitacao",
            "julgamento",
            "recurso",
            "negociacao",
            "analise",
        ),
    ),
)
_SITUACAO_POR_CODIGO = {1: "aberta", 7: "encerrada"}


def _limpo(texto: str | None) -> str:
    return " ".join((texto or "").split())


def _sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


def _nome_comparavel(nome: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", _sem_acento(nome)).split())


def e_caesb(comprador: str, caminho: str = "") -> bool:
    """O comprador é a Caesb? Pelo id do órgão no slug (`caminho`) ou pela razão social exata.

    O cartão e o detalhe não trazem o CNPJ. Um nome com "CAESB" que não é o da companhia (a
    FUNDIÁGUA, uma associação de empregados) não passa e loga `caesb_comprador_parecido`.
    """
    if _ORGAO_NO_SLUG.match(caminho) or _nome_comparavel(comprador) in _NOMES_CAESB:
        return True
    if re.search(r"\bcaesb\b", _nome_comparavel(comprador)):
        logger.warning("caesb_comprador_parecido", extra={"comprador": _limpo(comprador)[:120]})
    return False


def normalizar_numero(numero: str) -> str:
    """`LC198/2026` e `LC 198/2026` → `LC 198/2026`; fora do padrão, como veio (sem espaços)."""
    limpo = _limpo(numero)
    achado = _NUMERO.match(limpo)
    if achado is None:
        return limpo
    sigla, sequencial, ano = achado.groups()
    return f"{sigla} {int(sequencial):03d}/{ano}"


def situacao(descricao: str, codigo: int | None = None) -> str:
    """`aberta`, `em_julgamento`, `encerrada` ou `outra` (desconhecida loga e vira `outra`).

    O código conhecido do `statusProcesso` manda; sem ele, o texto. Uma situação desconhecida
    loga em warning: `outra` não se encerra sozinha quando sai da lista.
    """
    if codigo in _SITUACAO_POR_CODIGO:
        return _SITUACAO_POR_CODIGO[codigo]
    normal = _sem_acento(_limpo(descricao))
    for normalizada, sinais in _SITUACOES:
        if any(s in normal for s in sinais):
            return normalizada
    logger.warning(
        "situacao_desconhecida", extra={"fonte": "caesb", "situacao": descricao, "codigo": codigo}
    )
    return "outra"


def parse_data_cartao(texto: str | None) -> datetime | None:
    """`dd/mm/aaaa às HH:MM` (sem hora, meia-noite). Sem data: None."""
    achado = _DATA_CARTAO.search(texto or "")
    if achado is None:
        return None
    dia, mes, ano, hora, minuto = achado.groups()
    try:
        return datetime(int(ano), int(mes), int(dia), int(hora or 0), int(minuto or 0))
    except ValueError:
        logger.warning("data_invalida", extra={"fonte": "caesb", "texto": _limpo(texto)})
        return None


def parse_data_iso(valor: object) -> datetime | None:
    """ISO sem fuso do RSC (`2026-12-02T09:00:00`). Nulo, referência RSC (`$...`) ou lixo: None."""
    if not isinstance(valor, str) or not valor or valor.startswith("$"):
        return None
    try:
        data = datetime.fromisoformat(valor)
    except ValueError:
        logger.warning("data_invalida", extra={"fonte": "caesb", "texto": valor[:40]})
        return None
    return data.replace(tzinfo=None) if data.tzinfo is None else data


def _iso(valor: datetime | None) -> str | None:
    return valor.isoformat() if valor else None


# --- lista ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Cartao:
    codigo: int  # codigoLicitacao, do fim do link do detalhe
    numero: str  # como o cartão mostra ("LC198/2026")
    selo: str  # "Recebendo propostas"
    objeto: str
    abertura: datetime | None  # "Abertura das Propostas"
    modalidade: str
    comprador: str
    caminho: str  # "/processos/df/<orgao>-<id>/<sigla>-<numero>-<ano>-<ano>-<codigo>"


@dataclass(frozen=True)
class Lista:
    total: int  # do contador "N registros"
    cartoes: list[Cartao]


def _texto(no: LexborNode | None) -> str:
    return _limpo(no.text()) if no is not None else ""


def _cartao(no: LexborNode) -> Cartao:
    campos: dict[str, str] = {}
    objeto = ""
    for p in no.css("p"):
        valor = p.css_first("span")
        if valor is None:
            objeto = objeto or _texto(p)
            continue
        rotulo = _texto(p).split(":", 1)[0]
        campos[rotulo.strip()] = _texto(valor)
    selo = no.css_first('[data-slot="badge"]')
    link = no.css_first('a[href^="/processos/"]')
    caminho = (link.attributes.get("href") or "") if link is not None else ""
    achado = _CODIGO_NA_URL.match(caminho)
    numero = campos.get("Nº do Processo", "")
    comprador = campos.get("Comprador", "")
    if achado is None or not numero or not comprador:
        raise ErroFonte(f"layout: cartão sem número, comprador ou link ({numero or caminho!r})")
    return Cartao(
        codigo=int(achado.group(1)),
        numero=numero,
        selo=(selo.attributes.get("title") or _texto(selo)) if selo is not None else "",
        objeto=objeto,
        abertura=parse_data_cartao(campos.get("Abertura das Propostas")),
        modalidade=campos.get("Modalidade", ""),
        comprador=comprador,
        caminho=caminho,
    )


def ler_lista(html: str) -> Lista:
    """Os cartões de uma página da lista; sem o contador "N registros" é layout quebrado."""
    arvore = LexborHTMLParser(html)
    contador = None
    for p in arvore.css("p"):
        achado = _CONTADOR.fullmatch(_texto(p))
        if achado is not None:
            contador = int(achado.group(1).replace(".", ""))
            break
    if contador is None:
        raise ErroFonte("layout: lista sem contador de registros")
    cartoes = [_cartao(no) for no in arvore.css('[data-slot="card"]')]
    return Lista(total=contador, cartoes=cartoes)


def url_lista(pagina: int) -> str:
    """Lista do DF recebendo propostas. Sem `orgao=` (decisão do Augusto sobre o robots.txt)."""
    return f"{BASE}/processos?filtroEspecial=0&pagina={pagina}&uf={UF_DF}&status={STATUS_RECEBENDO}"


def _e_lista(url: str) -> bool:
    return url.startswith(f"{BASE}/processos?")


# --- detalhe --------------------------------------------------------------------------------


def texto_rsc(html: str) -> str:
    """O payload RSC da página: os `self.__next_f.push([1, "..."])` decodificados e juntos."""
    partes = _RSC.findall(html)
    if not partes:
        raise ErroFonte("layout: detalhe sem payload RSC")
    try:
        return "".join(json.loads(parte) for parte in partes)
    except ValueError as erro:
        raise ErroFonte("layout: payload RSC ilegível") from erro


def _valores(texto: str, chave: str) -> Iterator[Any]:
    """Cada valor JSON logo depois de `"chave":` no payload (pula o que não decodifica)."""
    decodificador = json.JSONDecoder()
    for achado in re.finditer(re.escape(f'"{chave}"') + r"\s*:\s*", texto):
        try:
            valor, _ = decodificador.raw_decode(texto, achado.end())
        except ValueError:
            continue
        yield valor


def _processo(texto: str) -> dict[str, Any]:
    for valor in _valores(texto, "process"):
        # O segundo "process" do payload é uma referência ("$39:props:...").
        if isinstance(valor, dict) and "codigoLicitacao" in valor:
            return valor
    raise ErroFonte("layout: detalhe sem o objeto process")


def _documentos(texto: str) -> list[dict[str, Any]]:
    for valor in _valores(texto, "documentosProcesso"):
        if isinstance(valor, list):
            return [
                {campo: documento.get(campo) for campo in _CAMPOS_DOCUMENTO}
                for documento in valor
                if isinstance(documento, dict)
            ]
    raise ErroFonte("layout: detalhe sem documentosProcesso")


def _itens(texto: str) -> tuple[list[dict[str, Any]], int | None] | None:
    """Os itens da primeira página e o total deles; o detalhe pagina os itens (12 por página)."""
    for valor in _valores(texto, "itens"):
        if isinstance(valor, list):
            itens = [i for i in valor if isinstance(i, dict)]
            return itens, len(itens)
        if isinstance(valor, dict) and isinstance(valor.get("result"), list):
            total = valor.get("total")
            itens = [i for i in valor["result"] if isinstance(i, dict)]
            return itens, total if isinstance(total, int) else None
    return None


def _decimal(valor: object) -> Decimal | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float, str)):
        return None
    try:
        numero = Decimal(str(valor))
    except InvalidOperation:
        return None
    return numero if numero.is_finite() else None


def valor_referencia(
    processo: dict[str, Any], itens: tuple[list[dict[str, Any]], int | None] | None
) -> Decimal | None:
    """Soma dos valores de referência, só quando à mostra, completa e sem ambiguidade."""
    if processo.get("exibirValorReferencia") is not True or itens is None:
        return None
    lista, total = itens
    valores = [_decimal(i.get("valorReferencia")) for i in lista]
    quantidades = [_decimal(i.get("quantidade")) for i in lista]
    motivo = None
    if not lista or total != len(lista):
        motivo = "itens em mais de uma página"
    elif any(v is None or v <= 0 for v in valores):
        motivo = "item sem valor de referência (ou com valor 0)"
    elif any(q != 1 for q in quantidades):
        # Não se sabe se o valor do item é unitário ou total: só quantidade 1 não é ambígua.
        motivo = "item com quantidade diferente de 1"
    if motivo is not None:
        logger.info(
            "caesb_valor_ignorado",
            extra={"codigo": processo.get("codigoLicitacao"), "motivo": motivo},
        )
        return None
    return sum((v for v in valores if v is not None), Decimal(0))


def ler_detalhe(html: str, codigo: int) -> dict[str, Any]:
    """O detalhe reduzido (só campos do radar, sem nomes de pessoas), conferido.

    `codigo` é o do cartão: um detalhe de outro processo ou de outro comprador é `ErroFonte`.
    """
    texto = texto_rsc(html)
    processo = _processo(texto)
    if processo.get("codigoLicitacao") != codigo:
        raise ErroFonte(
            f"layout: detalhe de outro processo ({processo.get('codigoLicitacao')} != {codigo})"
        )
    # Só a razão social exata (sem o slug): a conferência não repete a do cartão.
    if not e_caesb(str(processo.get("razaoSocialComprador") or "")):
        raise ErroFonte(f"layout: detalhe {codigo} de outro comprador")
    status = processo.get("statusProcesso")
    if not isinstance(status, dict) or not isinstance(processo.get("numeroProcesso"), str):
        raise ErroFonte(f"layout: detalhe {codigo} sem numeroProcesso ou statusProcesso")
    itens = _itens(texto)
    valor = valor_referencia(processo, itens)
    reduzido = {campo: processo.get(campo) for campo in _CAMPOS_PROCESSO}
    reduzido["orcamento_sigiloso"] = processo.get("exibirValorReferencia") is False
    reduzido["valor_referencia_total"] = str(valor) if valor is not None else None
    reduzido["itens_total"] = None if itens is None else itens[1]
    reduzido["documentos"] = _documentos(texto)
    return reduzido


def _codigo_do_detalhe(url: str) -> int | None:
    achado = _CODIGO_NA_URL.match(url.removeprefix(BASE))
    return int(achado.group(1)) if achado else None


# --- fonte ----------------------------------------------------------------------------------


class FonteCaesb:
    """Licitações abertas da Caesb no Portal de Compras Públicas, em retrato."""

    nome = "caesb"
    # 14 abertas em 29/11/2026 (cerca de 17 LC por mês, abertas por 3 semanas ou mais). Zero
    # Caesb na lista do DF é tratado como layout quebrado (o nome do comprador mudou, por
    # exemplo), para a reconciliação não encerrar todas as abertas por isso.
    minimo_registros = 1
    marcador_bloqueio: str | None = None  # nenhum bloqueio visto no estudo (29 GETs)
    # A lista é só a das que recebem propostas: quem sai dela foi para a sessão ou fechou.
    rotulo_saida = "saiu da lista de abertas"

    def __init__(self) -> None:
        self._listas: dict[tuple[str, int, int], Lista] = {}

    def _ler_lista(self, url: str, html: str) -> Lista:
        chave = (url, len(html), hash(html))
        lista = self._listas.get(chave)
        if lista is None:
            lista = self._listas[chave] = ler_lista(html)
        return lista

    def _leitura(
        self,
        cliente: ClienteEducado,
        anterior: tuple[int, dict[int, Cartao]] | None,
        gets: list[int],
    ) -> Generator[PaginaColetada, None, tuple[int, dict[int, Cartao]]]:
        """Uma leitura da lista; devolve o contador e os cartões que valem para ele.

        Soma os cartões da leitura anterior só se o contador for o mesmo: se ele mudou (uma
        licitação entrou ou saiu entre as leituras), a soma recomeça, para um cartão que já saiu
        não completar a conta no lugar de um que a leitura não viu. Para quando a soma tem
        tantos cartões quanto o contador, ou numa página sem cartões (depois da última, o
        portal repete o contador e não mostra cartão). `gets` conta as páginas da rodada.
        """
        total = 0
        cartoes: dict[int, Cartao] = {}
        for pagina in range(1, MAX_PAGINAS + 1):
            if gets[0] >= MAX_GETS_LISTA:
                raise ErroFonte(
                    f"layout: lista incompleta: {len(cartoes)} de {total} "
                    f"(teto de {MAX_GETS_LISTA} páginas de lista por rodada)"
                )
            url = url_lista(pagina)
            gets[0] += 1
            html = cliente.get(url).text
            lista = self._ler_lista(url, html)
            if pagina == 1:
                total = lista.total
                if anterior is not None and anterior[0] == total:
                    cartoes = dict(anterior[1])
                elif anterior is not None:
                    logger.warning(
                        "caesb_contador_mudou", extra={"antes": anterior[0], "agora": total}
                    )
            elif lista.total != total:
                # O contador mudou no meio da leitura: a soma desta leitura não vale.
                logger.warning("caesb_contador_mudou", extra={"antes": total, "agora": lista.total})
                yield PaginaColetada(url, "html", html)
                return lista.total, {}
            if not lista.cartoes:
                if pagina == 1:
                    # Sem isto, uma página de erro com contador encerraria todas as abertas.
                    raise ErroFonte(f"layout: página 1 da lista sem cartões (contador {total})")
                yield PaginaColetada(url, "html", html)
                return total, cartoes
            yield PaginaColetada(url, "html", html)
            for cartao in lista.cartoes:
                cartoes[cartao.codigo] = cartao
            if len(cartoes) >= total:
                return total, cartoes
        raise ErroFonte(f"lista sem fim: mais de {MAX_PAGINAS} páginas")

    def coletar(self, cliente: ClienteEducado) -> Iterator[PaginaColetada]:
        self._listas = {}
        aceita: tuple[int, dict[int, Cartao]] | None = None
        gets = [0]
        for leitura in range(1, LEITURAS_DA_LISTA + 1):
            aceita = yield from self._leitura(cliente, aceita, gets)
            total, cartoes = aceita
            if len(cartoes) >= total:
                break
            logger.warning(
                "caesb_lista_incompleta",
                extra={"leitura": leitura, "lidos": len(cartoes), "total": total},
            )
        else:
            # Nunca uma lista parcial: a reconciliação encerraria quem a leitura não viu.
            raise ErroFonte(f"layout: lista incompleta: {len(cartoes)} de {total}")
        da_caesb = [c for c in cartoes.values() if e_caesb(c.comprador, c.caminho)]
        logger.info("caesb_lista_lida", extra={"cartoes_df": len(cartoes), "caesb": len(da_caesb)})
        yield PaginaColetada(
            URL_LISTA_ACEITA,
            "json",
            json.dumps(
                {
                    "total": total,
                    "cartoes_df": len(cartoes),
                    "codigos": sorted(c.codigo for c in da_caesb),
                    "leituras": leitura,
                    "paginas": gets[0],
                }
            ),
        )
        falhas = 0
        for cartao in da_caesb:
            url = f"{BASE}{cartao.caminho}"
            try:
                resposta = cliente.get(url)
            except ErroFonte as erro:
                if erro.status is None or erro.status in _BLOQUEIO:
                    raise
                falhas += 1
                logger.warning("detalhe_falhou", extra={"url": url, "status": erro.status})
                if falhas > FRACAO_DETALHES_COM_ERRO * len(da_caesb):
                    raise ErroFonte(f"detalhes com erro: {falhas} de {len(da_caesb)}") from erro
                continue  # o edital fica com os dados do cartão
            reduzido = ler_detalhe(resposta.text, cartao.codigo)
            yield PaginaColetada(url, "json", json.dumps(reduzido, ensure_ascii=False))

    def extrair(self, paginas: list[PaginaColetada]) -> list[dict[str, Any]]:
        """Os editais da lista aceita (`URL_LISTA_ACEITA`); sem ela, o retrato falha."""
        cartoes: dict[int, Cartao] = {}
        detalhes: dict[int, dict[str, Any]] = {}
        aceitos: list[int] | None = None
        for pagina in paginas:
            if pagina.url == URL_LISTA_ACEITA:
                manifesto = json.loads(pagina.texto)
                codigos = manifesto.get("codigos") if isinstance(manifesto, dict) else None
                if not isinstance(codigos, list) or not all(isinstance(c, int) for c in codigos):
                    raise ErroFonte("layout: lista aceita ilegível")
                aceitos = codigos
                continue
            if _e_lista(pagina.url):
                for cartao in self._ler_lista(pagina.url, pagina.texto).cartoes:
                    if e_caesb(cartao.comprador, cartao.caminho):
                        cartoes[cartao.codigo] = cartao
                continue
            codigo = _codigo_do_detalhe(pagina.url)
            if codigo is None or pagina.formato != "json":
                raise ErroFonte(f"layout: página inesperada no retrato: {pagina.url}")
            detalhe = json.loads(pagina.texto)
            if not isinstance(detalhe, dict) or detalhe.get("codigoLicitacao") != codigo:
                raise ErroFonte(f"layout: detalhe guardado ilegível: {pagina.url}")
            detalhes[codigo] = detalhe
        self._listas = {}
        if aceitos is None:
            raise ErroFonte("layout: retrato sem a lista aceita")
        faltando = [c for c in aceitos if c not in cartoes]
        if faltando:
            raise ErroFonte(
                f"layout: lista aceita com cartões que não estão nas páginas: {faltando}"
            )
        return [_normalizar(cartoes[codigo], detalhes.get(codigo)) for codigo in aceitos]


def _status(detalhe: dict[str, Any]) -> tuple[str, int | None]:
    status = detalhe.get("statusProcesso")
    if not isinstance(status, dict):
        return "", None
    codigo = status.get("codigo")
    return _limpo(str(status.get("descricao") or "")), codigo if isinstance(codigo, int) else None


def _anexos(detalhe: dict[str, Any] | None) -> list[dict[str, str]]:
    """Os arquivos estáticos (`tipoDownLoad` 0, com `idArquivo`); relatórios gerados ficam fora."""
    documentos = (detalhe or {}).get("documentos")
    if not isinstance(documentos, list):
        return []
    return [
        {"nome": _limpo(str(d.get("nome") or "")), "id": str(d["idArquivo"])}
        for d in documentos
        if isinstance(d, dict) and d.get("tipoDownLoad") == 0 and d.get("idArquivo")
    ]


def _normalizar(cartao: Cartao, detalhe: dict[str, Any] | None) -> dict[str, Any]:
    id_na_fonte = f"{PREFIXO_ID}{cartao.codigo}"
    descricao, codigo = _status(detalhe) if detalhe else ("", None)
    original = descricao or cartao.selo
    normalizada = situacao(original, codigo)
    if detalhe and cartao.selo and situacao(cartao.selo) != normalizada:
        # O selo do cartão e o status do detalhe vêm de cargas diferentes: vale o detalhe.
        logger.info(
            "caesb_selo_diferente",
            extra={"id_na_fonte": id_na_fonte, "selo": cartao.selo, "status": descricao},
        )
    d = detalhe or {}
    abertura = parse_data_iso(d.get("dataHoraInicioRecebimentoPropostas"))
    encerramento = (
        parse_data_iso(d.get("dataHoraFinalRecebimentoPropostas"))
        or parse_data_iso(d.get("dataHoraAbertura"))
        or cartao.abertura
    )
    valor = d.get("valor_referencia_total")
    bruto: dict[str, Any] = {
        "numero": normalizar_numero(str(d.get("numeroProcesso") or cartao.numero)),
        "lista": {**asdict(cartao), "abertura": _iso(cartao.abertura)},
        "detalhe": detalhe,
    }
    return {
        "fonte": "caesb",
        "id_na_fonte": id_na_fonte,
        "objeto": _limpo(str(d.get("resumo") or "")) or cartao.objeto,
        "orgao_nome": ORGAO_NOME,
        "orgao_cnpj": CNPJ,
        "uf": "DF",
        "municipio": MUNICIPIO,
        "modalidade_nome": cartao.modalidade or _limpo(str(d.get("tipoPregao") or "")),
        "situacao_original": original,
        "situacao_normalizada": normalizada,
        "valor_estimado": Decimal(valor) if isinstance(valor, str) else None,
        "data_publicacao": parse_data_iso(d.get("dataHoraPublicacao")),
        "data_abertura_proposta": abertura,
        "data_encerramento_proposta": encerramento,
        "link_origem": f"{BASE}{cartao.caminho}",
        "anexos": _anexos(detalhe),
        # Sem o detalhe, valor, abertura e situação são os do cartão: o registro não compara.
        "detalhe_ok": detalhe is not None,
        "bruto": bruto,
    }
