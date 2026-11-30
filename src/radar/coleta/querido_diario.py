"""Coletor de avisos dos diários oficiais municipais pela API do Querido Diário.

Fonte: https://queridodiario.ok.org.br (Open Knowledge Brasil). Dados sob Creative Commons
Atribuição 4.0 (CC-BY, https://creativecommons.org/licenses/by/4.0/deed.pt_BR): quem mostra
os avisos cita a fonte, o link da licença e o que mudou (a tela, a API e a doc fazem isso):
do diário só saem campos estruturados, nunca texto (nem excerto, nem objeto). API pública,
sem login e sem chave.

Por que existe: contratações pequenas de autarquias de água (dispensas, atas, resultados)
saem no diário do município e às vezes não chegam ao PNCP, e o diário costuma sair dias antes
do PNCP. O coletor grava AVISOS (`aviso_diario`), não editais: o aviso aponta para o diário e,
quando dá, para o edital do mesmo ato já no banco.

Uma rodada:
1. `GET /cities?levels=3`: os municípios com diário raspado (nível 3), só das UFs do filtro.
2. Para cada linha de serviço do `config/filtro.toml`: `GET /gazettes` com as frases da linha
   entre aspas (e a variante acentuada: o índice não ignora acento), os territórios e
   `scraped_since` = hoje - dias (pega também o diário antigo raspado com atraso). Páginas de
   50 até `MAX_PAGINAS`.
3. Para cada excerto com termo da linha: baixa o `txt_url` do diário (uma vez por diário, até
   `max_textos` por rodada e `MAX_BYTES_TEXTO` por diário), dobra o texto uma vez só e analisa
   o ato inteiro (`diario_texto.analisar_trecho`); ruído e ato de pessoal saem.
4. Grava (upsert por `chave`) e refaz o casamento com edital dos avisos recentes.

Cortesia e freio: User-Agent do projeto, uma requisição por vez com pelo menos `INTERVALO_S`
entre elas, timeout de 60 s (10 s para conectar), 2 tentativas com espera crescente em
520/5xx/429/timeout, prazo total da rodada (`PRAZO_RODADA`, 20 min) e disjuntor depois de
`DISJUNTOR` buscas seguidas com falha. Uma linha que falha não derruba as outras.
"""

import hashlib
import json
import logging
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import (
    Date,
    DateTime,
    Text,
    column,
    func,
    literal_column,
    or_,
    select,
    table,
    tuple_,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from radar.coleta.diario_texto import (
    ORGAO_NAO_IDENTIFICADO,
    ORGAO_SANEAMENTO,
    ORGAOS_DE_SANEAMENTO,
    TextoDobrado,
    Trecho,
    analisar_trecho,
    dobrar,
    dobrar_texto,
    frases_da_busca,
    numero_normalizado,
    pode_ser_aviso,
    termo_no_texto,
    variantes,
)
from radar.coleta.modelos import AvisoDiario

logger = logging.getLogger(__name__)

URL_API = "https://api.queridodiario.org.br"
USER_AGENT = "radar-licitacoes-estudo (github.com/augusto-spati/radar-licitacoes)"
ATRIBUICAO_QUERIDO_DIARIO = "Fonte: Querido Diário (Open Knowledge Brasil), licença CC-BY 4.0"
LICENCA_URL = "https://creativecommons.org/licenses/by/4.0/deed.pt_BR"
NOTA_MODIFICACAO = (
    "Só campos extraídos do diário (tipo, números, datas e órgão): o texto dele não é "
    "reproduzido; o objeto mostrado é o do edital casado."
)
INTERVALO_S = 1.5
TIMEOUT = httpx.Timeout(60.0, connect=10.0)
TENTATIVAS = 2
STATUS_RETENTAVEIS = frozenset({429, 500, 502, 503, 504, 520, 522, 524})
TAMANHO_PAGINA = 50
MAX_PAGINAS = 4
MAX_FRASES_POR_BUSCA = 12  # consulta grande demais leva 520 da API
MAX_TEXTOS = 40
MAX_BYTES_TEXTO = 2_000_000  # por diário; maior que isso, só o excerto (memória da tarefa)
EXCERTO_TAMANHO = 500
EXCERTOS_POR_DIARIO = 3
PRAZO_RODADA = timedelta(minutes=20)
DISJUNTOR = 2  # buscas seguidas com falha que encerram as buscas da rodada
# Janela de datas do edital candidato ao casamento, em volta da data do diário.
CASAMENTO_ANTES = timedelta(days=180)
CASAMENTO_DEPOIS = timedelta(days=90)
CASAMENTO_RECUO = timedelta(days=60)  # avisos cujo casamento é refeito a cada rodada
LIMIAR_OBJETO = 0.6
MIN_PALAVRAS_OBJETO = 5  # objeto do edital com menos palavras específicas não casa por objeto
LIMITE_LISTA = 500

# `coleta` não importa `editais`: lê a tabela só pelo nome e pelas colunas usadas.
_EDITAL = table(
    "edital",
    column("fonte", Text),
    column("id_na_fonte", Text),
    column("objeto", Text),
    column("orgao_cnpj", Text),
    column("orgao_nome", Text),
    column("modalidade_nome", Text),
    column("uf", Text),
    column("municipio", Text),
    column("data_publicacao", DateTime),
    column("primeiro_visto_em", DateTime(timezone=True)),
    column("bruto", JSONB),
)


class ErroQueridoDiario(Exception):
    pass


class PrazoEsgotado(ErroQueridoDiario):
    """A rodada passou do prazo total: nenhuma requisição nova sai."""


class TextoGrande(ErroQueridoDiario):
    """O texto do diário passou de `MAX_BYTES_TEXTO`: a análise fica com o excerto."""


class _FalhaTransitoria(Exception):
    def __init__(self, mensagem: str, status: int | None = None) -> None:
        super().__init__(mensagem)
        self.status = status


def criar_http_querido_diario() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": USER_AGENT})


@dataclass(frozen=True)
class Municipio:
    ibge: str
    nome: str
    uf: str


@dataclass(frozen=True)
class Diario:
    territorio_ibge: str
    municipio: str
    uf: str
    data: date
    url: str
    txt_url: str | None
    raspado_em: datetime | None
    excertos: tuple[str, ...]


class ClienteQueridoDiario:
    """GET na API e nos textos dos diários, um de cada vez, com pausa, retentativa e prazo."""

    def __init__(
        self,
        http: httpx.Client,
        intervalo_s: float = INTERVALO_S,
        tentativas: int = TENTATIVAS,
        espera_base: float = 5.0,
        dormir: Callable[[float], None] = time.sleep,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._http.headers["User-Agent"] = USER_AGENT
        self._intervalo = intervalo_s
        self._tentativas = tentativas
        self._espera = wait_exponential(multiplier=espera_base, max=30)
        self._dormir = dormir
        self._relogio = relogio
        self._ultima: float | None = None
        self._prazo: float | None = None
        self.requisicoes = 0

    def fechar(self) -> None:
        self._http.close()

    def definir_prazo(self, prazo: timedelta) -> None:
        """Daqui a `prazo`, toda requisição nova vira `PrazoEsgotado`."""
        self._prazo = self._relogio() + prazo.total_seconds()

    def municipios(self, ufs: Iterable[str]) -> list[Municipio]:
        """Municípios de nível 3 (diário raspado, com dados) das UFs pedidas."""
        corpo = self._json(f"{URL_API}/cities", [("levels", "3")])
        cidades = corpo.get("cities") if isinstance(corpo, dict) else None
        if not isinstance(cidades, list):
            raise ErroQueridoDiario(f"/cities sem lista: {str(corpo)[:200]}")
        pedidas = set(ufs)
        return [
            Municipio(str(c["territory_id"]), str(c["territory_name"]), str(c["state_code"]))
            for c in cidades
            if str(c.get("level")) == "3" and c.get("state_code") in pedidas
        ]

    def diarios(self, frases: list[str], territorios: list[str], desde: date) -> list[Diario]:
        """Diários raspados desde `desde` com alguma das frases, em páginas de 50."""
        consulta = " | ".join(frases)
        achados: list[Diario] = []
        for pagina in range(MAX_PAGINAS):
            params: list[tuple[str, str | int]] = [
                ("querystring", consulta),
                ("scraped_since", desde.isoformat()),
                ("size", TAMANHO_PAGINA),
                ("offset", pagina * TAMANHO_PAGINA),
                ("excerpt_size", EXCERTO_TAMANHO),
                ("number_of_excerpts", EXCERTOS_POR_DIARIO),
                ("sort_by", "descending_date"),
                *(("territory_ids", t) for t in territorios),
            ]
            corpo = self._json(f"{URL_API}/gazettes", params)
            lote = corpo.get("gazettes") if isinstance(corpo, dict) else None
            if not isinstance(lote, list):
                raise ErroQueridoDiario(f"/gazettes sem lista: {str(corpo)[:200]}")
            achados.extend(_diario(g) for g in lote)
            if len(lote) < TAMANHO_PAGINA:
                break
        else:
            logger.warning("querido_diario_paginas_esgotadas", extra={"consulta": consulta[:200]})
        return achados

    def texto(self, url: str) -> str:
        """O texto do diário, lido em streaming e cortado em `MAX_BYTES_TEXTO` (`TextoGrande`)."""
        corpo = self._com_tentativas(url, None, max_bytes=MAX_BYTES_TEXTO)
        return corpo.decode("utf-8", errors="replace")

    def _json(self, url: str, params: list[tuple[str, Any]]) -> Any:
        corpo = self._com_tentativas(url, params)
        try:
            return json.loads(corpo)
        except ValueError as erro:
            raise ErroQueridoDiario(f"resposta não é JSON: {corpo[:200]!r}") from erro

    def _com_tentativas(
        self, url: str, params: list[tuple[str, Any]] | None, max_bytes: int | None = None
    ) -> bytes:
        tentativas = Retrying(
            stop=stop_after_attempt(self._tentativas),
            wait=self._esperar,
            retry=retry_if_exception_type(_FalhaTransitoria),
            before_sleep=self._registrar_retentativa,
            sleep=self._dormir,
            reraise=True,
        )
        try:
            return tentativas(self._obter, url, params, max_bytes)
        except _FalhaTransitoria as falha:
            raise ErroQueridoDiario(
                f"Querido Diário falhou após {self._tentativas} tentativas: {falha}"
            ) from falha

    def _obter(
        self, url: str, params: list[tuple[str, Any]] | None, max_bytes: int | None
    ) -> bytes:
        if self._prazo is not None and self._relogio() >= self._prazo:
            raise PrazoEsgotado("prazo da rodada esgotado")
        if self._ultima is not None:
            restante = self._intervalo - (self._relogio() - self._ultima)
            if restante > 0:
                self._dormir(restante)
        self.requisicoes += 1
        try:
            with self._http.stream("GET", url, params=params) as resposta:
                status = resposta.status_code
                if status in STATUS_RETENTAVEIS:
                    raise _FalhaTransitoria(f"HTTP {status}", status)
                if status >= 400:
                    resposta.read()
                    raise ErroQueridoDiario(f"HTTP {status}: {resposta.text[:200]}")
                corpo = bytearray()
                for parte in resposta.iter_bytes():
                    corpo += parte
                    if max_bytes is not None and len(corpo) > max_bytes:
                        raise TextoGrande(f"texto acima de {max_bytes} bytes: {url}")
                return bytes(corpo)
        except (httpx.TimeoutException, httpx.TransportError) as erro:
            raise _FalhaTransitoria(f"{type(erro).__name__}: {erro}") from erro
        finally:
            self._ultima = self._relogio()

    def _esperar(self, estado: RetryCallState) -> float:
        return float(self._espera(estado))

    def _registrar_retentativa(self, estado: RetryCallState) -> None:
        falha = estado.outcome.exception() if estado.outcome else None
        logger.warning(
            "querido_diario_retentativa",
            extra={"tentativa": estado.attempt_number, "motivo": str(falha)},
        )


def _diario(g: dict[str, Any]) -> Diario:
    raspado = g.get("scraped_at")
    raspado_em = None
    if isinstance(raspado, str):
        try:
            raspado_em = datetime.fromisoformat(raspado)
            if raspado_em.tzinfo is None:
                raspado_em = raspado_em.replace(tzinfo=UTC)
        except ValueError:
            raspado_em = None
    return Diario(
        territorio_ibge=str(g["territory_id"]),
        municipio=str(g["territory_name"]),
        uf=str(g["state_code"]),
        data=date.fromisoformat(str(g["date"])),
        url=str(g["url"]),
        txt_url=g.get("txt_url") or None,
        raspado_em=raspado_em,
        excertos=tuple(str(e) for e in g.get("excerpts") or []),
    )


# ---------- rodada ----------


@dataclass
class ResumoQueridoDiario:
    municipios: int = 0
    consultas: int = 0
    falhas: int = 0
    diarios: int = 0
    textos: int = 0
    candidatos: int = 0
    avisos: int = 0
    novos: int = 0
    casados: int = 0
    interrompida: str | None = None  # "prazo" ou "disjuntor"
    erros: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AvisoNovo:
    """Um aviso pronto para gravar."""

    chave: str
    diario: Diario
    linha: str
    trecho: Trecho


def chave_do_aviso(diario: Diario, excerto_api: str) -> str:
    """Território + data do diário + hash do excerto da API normalizado.

    O excerto da API é o mesmo com ou sem o texto integral baixado (a análise pode mudar
    entre rodadas; a chave não), e não depende de posição no texto.
    """
    normalizado = re.sub(r"[^a-z0-9]+", "", dobrar(excerto_api))
    resumo = hashlib.sha256(normalizado.encode("utf-8")).hexdigest()[:24]
    base = f"{diario.territorio_ibge}|{diario.data.isoformat()}|{resumo}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:32]


def avisos_do_diario(
    diario: Diario,
    linha: str,
    termos: list[str],
    texto: TextoDobrado | str | None,
    atos_vistos: set[tuple[str, int]] | None = None,
) -> list[AvisoNovo]:
    """Os avisos (sem ruído) que os excertos do diário marcam para a linha.

    Com o texto integral, dois excertos do mesmo ato (mesmo cabeçalho) viram um aviso só,
    também entre linhas da rodada (`atos_vistos`): fica o primeiro, na ordem do filtro.
    """
    candidatos = [v for t in termos for v in variantes(t)]
    vistos = set() if atos_vistos is None else atos_vistos
    integral = dobrar_texto(texto) if isinstance(texto, str) else texto
    avisos: dict[str, AvisoNovo] = {}
    for excerto in diario.excertos:
        achado = termo_no_texto(excerto, candidatos)
        if achado is None:
            continue
        trecho = analisar_trecho(achado[0], excerto, integral)
        if trecho is None:
            continue
        if trecho.no_texto_integral:
            ato = (diario.url, trecho.inicio_ato)
            if ato in vistos:
                continue
            vistos.add(ato)
        chave = chave_do_aviso(diario, excerto)
        avisos.setdefault(chave, AvisoNovo(chave, diario, linha, trecho))
    return list(avisos.values())


def _passa_pre_filtro(diario: Diario, termos: list[str]) -> bool:
    """Vale baixar o texto? Algum excerto tem o termo sem ruído colado e com contexto de
    saneamento (a análise do excerto descarta por falta de cabeçalho, que o texto integral
    costuma ter)."""
    candidatos = [v for t in termos for v in variantes(t)]
    for excerto in diario.excertos:
        achado = termo_no_texto(excerto, candidatos)
        if achado is not None and pode_ser_aviso(achado[0], excerto):
            return True
    return False


def coletar_querido_diario(
    sessao: Session,
    cliente: ClienteQueridoDiario,
    linhas: dict[str, list[str]],
    ufs: list[str],
    agora: datetime,
    dias: int,
    max_textos: int = MAX_TEXTOS,
    prazo: timedelta = PRAZO_RODADA,
) -> ResumoQueridoDiario:
    """Uma rodada: busca por linha, analisa, grava e refaz o casamento. Commita no fim.

    Prazo esgotado ou disjuntor aberto: grava o que já analisou e para (`interrompida`).
    """
    resumo = ResumoQueridoDiario()
    cliente.definir_prazo(prazo)
    municipios = cliente.municipios(ufs)
    resumo.municipios = len(municipios)
    if not municipios:
        return resumo
    territorios = [m.ibge for m in municipios]
    desde = agora.date() - timedelta(days=dias)
    textos: dict[str, TextoDobrado | None] = {}
    avisos: dict[str, AvisoNovo] = {}
    atos_vistos: set[tuple[str, int]] = set()
    seguidas = 0
    buscas = [
        (linha, termos, frases[i : i + MAX_FRASES_POR_BUSCA])
        for linha, termos in linhas.items()
        for frases in [frases_da_busca(termos)]
        for i in range(0, len(frases), MAX_FRASES_POR_BUSCA)
    ]
    for linha, termos, lote in buscas:
        if resumo.interrompida:
            break
        resumo.consultas += 1
        try:
            diarios = cliente.diarios(lote, territorios, desde)
        except PrazoEsgotado:
            resumo.interrompida = "prazo"
            resumo.falhas += 1
            resumo.erros.append(f"{linha}: prazo da rodada esgotado")
            break
        except ErroQueridoDiario as erro:
            resumo.falhas += 1
            resumo.erros.append(f"{linha}: {erro}")
            logger.error(
                "querido_diario_busca_falhou",
                extra={"linha": linha, "frases": len(lote), "erro": str(erro)},
            )
            seguidas += 1
            if seguidas >= DISJUNTOR:
                resumo.interrompida = "disjuntor"
            continue
        seguidas = 0
        resumo.diarios += len(diarios)
        for diario in diarios:
            try:
                texto = _texto_do_diario(cliente, diario, termos, textos, max_textos, resumo)
            except PrazoEsgotado:
                resumo.interrompida = "prazo"
                texto = None
            for aviso in avisos_do_diario(diario, linha, termos, texto, atos_vistos):
                resumo.candidatos += 1
                avisos.setdefault(aviso.chave, aviso)
    resumo.avisos = len(avisos)
    resumo.novos = gravar_avisos(sessao, list(avisos.values()), agora)
    objetos = {a.chave: a.trecho.objeto_casamento for a in avisos.values()}
    resumo.casados = casar_pendentes(sessao, agora, objetos)
    sessao.commit()
    logger.info(
        "querido_diario_rodada",
        extra={
            "consultas": resumo.consultas,
            "falhas": resumo.falhas,
            "interrompida": resumo.interrompida,
            "avisos": resumo.avisos,
            "novos": resumo.novos,
        },
    )
    return resumo


def _texto_do_diario(
    cliente: ClienteQueridoDiario,
    diario: Diario,
    termos: list[str],
    textos: dict[str, TextoDobrado | None],
    max_textos: int,
    resumo: ResumoQueridoDiario,
) -> TextoDobrado | None:
    """O texto do diário dobrado uma vez só por rodada (cache em `textos`)."""
    if diario.txt_url is None:
        return None
    if diario.txt_url in textos:
        return textos[diario.txt_url]
    if len(textos) >= max_textos or not _passa_pre_filtro(diario, termos):
        return None
    texto: TextoDobrado | None
    try:
        texto = dobrar_texto(cliente.texto(diario.txt_url))
        resumo.textos += 1
    except PrazoEsgotado:
        raise
    except ErroQueridoDiario as erro:
        logger.warning(
            "querido_diario_texto_falhou", extra={"url": diario.txt_url, "erro": str(erro)}
        )
        texto = None
    textos[diario.txt_url] = texto
    return texto


_REVISTOS = (
    "tipo",
    "txt_url",
    "processo",
    "modalidade",
    "numero_modalidade",
    "numero_contrato",
    "data_sessao",
    "orgao",
    "orgao_cnpj",
)


def gravar_avisos(sessao: Session, avisos: list[AvisoNovo], agora: datetime) -> int:
    """Upsert por `chave`; devolve quantos eram novos.

    Revisto: o tipo é o da análise nova; os números, a data e o órgão só trocam por um valor
    preenchido (a rodada sem o texto integral não apaga o que a outra achou). Nenhum texto
    livre do diário é gravado, nem o objeto (LGPD): só campos estruturados.
    """
    novos = 0
    for aviso in avisos:
        d, t = aviso.diario, aviso.trecho
        valores = {
            "chave": aviso.chave,
            "territorio_ibge": d.territorio_ibge,
            "municipio": d.municipio,
            "uf": d.uf,
            "data_diario": d.data,
            "linha": aviso.linha,
            "termo": t.termo,
            "tipo": t.tipo,
            "url_diario": d.url,
            "txt_url": d.txt_url,
            "processo": t.processo,
            "modalidade": t.modalidade,
            "numero_modalidade": t.numero_modalidade,
            "numero_contrato": t.numero_contrato,
            "data_sessao": t.data_sessao,
            "orgao": t.orgao,
            "orgao_cnpj": t.orgao_cnpj,
            "raspado_em": d.raspado_em,
            "primeiro_visto_em": agora,
            "visto_em": agora,
        }
        insercao = pg_insert(AvisoDiario).values(**valores)
        novo = insercao.excluded
        tabela = AvisoDiario.__table__.c
        revisao: dict[str, Any] = {"visto_em": agora}
        for campo in _REVISTOS:
            if campo == "tipo":
                revisao[campo] = novo[campo]
            elif campo == "orgao":
                identificado = func.nullif(novo[campo], ORGAO_NAO_IDENTIFICADO)
                revisao[campo] = func.coalesce(identificado, tabela[campo])
            else:
                revisao[campo] = func.coalesce(novo[campo], tabela[campo])
        comando: Any = insercao.on_conflict_do_update(
            constraint="uq_aviso_diario_chave", set_=revisao
        ).returning(
            # xmax = 0 só na linha recém-inserida (no conflito o UPDATE marca a versão nova).
            literal_column("(xmax = 0)")
        )
        novos += int(bool(sessao.execute(comando).scalar_one()))
    sessao.flush()
    return novos


# ---------- casamento com edital ----------

_PALAVRAS_VAZIAS = frozenset(
    "a o as os de da do das dos e em no na nos nas para por com sem que ao aos um uma "
    "contratacao empresa especializada servico servicos execucao prestacao fornecimento "
    "aquisicao municipio conforme edital termo referencia objeto agua aguas esgoto esgotos "
    "rede redes manutencao obra obras sistema sistemas municipal publica publico".split()
)
_FAMILIAS = (
    "pregao",
    "concorrencia",
    "dispensa",
    "inexigibilidade",
    "tomada",
    "convite",
    "chamamento",
    "credenciamento",
    "leilao",
)


def _palavras(texto: str | None) -> set[str]:
    return {
        p
        for p in re.findall(r"[a-z0-9]+", dobrar(texto or ""))
        if len(p) >= 4 and p not in _PALAVRAS_VAZIAS
    }


def familia_modalidade(nome: str | None) -> str | None:
    """`Pregão eletrônico` e `Pregão - Eletrônico` → `pregao`; desconhecida → None."""
    dobrado = dobrar(nome or "")
    return next((f for f in _FAMILIAS if f in dobrado), None)


def _numero_pncp(bruto: dict[str, Any] | None) -> tuple[str | None, str | None]:
    """(processo normalizado, número/ano da compra normalizado) do bruto do PNCP."""
    if not isinstance(bruto, dict):
        return None, None
    processo = bruto.get("processo")
    numero = bruto.get("numeroCompra")
    ano = bruto.get("anoCompra")
    compra = numero_normalizado(f"{numero}/{ano}") if numero and ano else None
    return numero_normalizado(str(processo)) if processo else None, compra


def orgao_compativel(aviso: AvisoDiario, candidato: dict[str, Any]) -> bool:
    """Mesmo órgão: o CNPJ do órgão do edital citado no ato, ou os dois do mesmo tipo
    (autarquia de saneamento x prefeitura e outros)."""
    cnpj = re.sub(r"\D", "", str(candidato.get("orgao_cnpj") or ""))
    if cnpj and aviso.orgao_cnpj and cnpj == aviso.orgao_cnpj:
        return True
    autarquia = ORGAO_SANEAMENTO.search(dobrar(str(candidato.get("orgao_nome") or "")))
    return (autarquia is not None) == (aviso.orgao in ORGAOS_DE_SANEAMENTO)


def casar(
    aviso: AvisoDiario, candidatos: list[dict[str, Any]], objeto: str | None = None
) -> tuple[str, str, str] | None:
    """(fonte, id_na_fonte, como) do edital do mesmo ato, ou None.

    Só candidatos do mesmo órgão (`orgao_compativel`), já ordenados por proximidade de data.
    Pela ordem: mesmo nº de processo (e modalidade da mesma família, quando as duas são
    conhecidas); mesmo nº/ano da compra do PNCP com a mesma modalidade; objeto parecido (60%
    das palavras específicas do objeto do edital no `objeto` do diário (só em memória, da
    rodada: nunca gravado), com pelo menos
    `MIN_PALAVRAS_OBJETO` delas), só se um candidato só passa.
    """
    mesmos = [c for c in candidatos if orgao_compativel(aviso, c)]
    familia = familia_modalidade(aviso.modalidade)

    def familia_bate(c: dict[str, Any], exigir: bool) -> bool:
        outra = familia_modalidade(c.get("modalidade_nome"))
        if familia is None or outra is None:
            return not exigir
        return familia == outra

    processo = numero_normalizado(aviso.processo)
    if processo and "/" in processo:
        for c in mesmos:
            if _numero_pncp(c.get("bruto"))[0] == processo and familia_bate(c, exigir=False):
                return c["fonte"], c["id_na_fonte"], "processo"
    compra = numero_normalizado(aviso.numero_modalidade)
    if compra and "/" in compra:
        for c in mesmos:
            if _numero_pncp(c.get("bruto"))[1] == compra and familia_bate(c, exigir=True):
                return c["fonte"], c["id_na_fonte"], "modalidade"
    texto = _palavras(objeto)
    acima = []
    for c in mesmos:
        alvo = _palavras(c.get("objeto"))
        if len(alvo) < MIN_PALAVRAS_OBJETO or not familia_bate(c, exigir=False):
            continue
        if len(alvo & texto) / len(alvo) >= LIMIAR_OBJETO:
            acima.append(c)
    if len(acima) == 1:
        return acima[0]["fonte"], acima[0]["id_na_fonte"], "objeto"
    return None


def _candidatos(sessao: Session, aviso: AvisoDiario) -> list[dict[str, Any]]:
    data = func.coalesce(_EDITAL.c.data_publicacao, _EDITAL.c.primeiro_visto_em).cast(Date)
    mesmo_municipio = or_(
        _EDITAL.c.bruto["unidadeOrgao"]["codigoIbge"].astext == aviso.territorio_ibge,
        (_EDITAL.c.uf == aviso.uf)
        & (
            func.radar_unaccent(func.lower(func.btrim(_EDITAL.c.municipio)))
            == func.radar_unaccent(func.lower(aviso.municipio))
        ),
    )
    distancia = func.abs(data - aviso.data_diario)
    consulta = (
        select(
            _EDITAL.c.fonte,
            _EDITAL.c.id_na_fonte,
            _EDITAL.c.objeto,
            _EDITAL.c.orgao_cnpj,
            _EDITAL.c.orgao_nome,
            _EDITAL.c.modalidade_nome,
            _EDITAL.c.bruto,
        )
        .where(
            mesmo_municipio,
            data >= aviso.data_diario - CASAMENTO_ANTES,
            data <= aviso.data_diario + CASAMENTO_DEPOIS,
        )
        .order_by(distancia, _EDITAL.c.fonte, _EDITAL.c.id_na_fonte)
    )
    return [dict(linha._mapping) for linha in sessao.execute(consulta)]


def _data_efetiva() -> Any:
    """A data do diário ou, se mais nova, a do primeiro registro (diário raspado com atraso)."""
    return func.greatest(AvisoDiario.data_diario, func.date(AvisoDiario.primeiro_visto_em))


def casar_pendentes(
    sessao: Session, agora: datetime, objetos: dict[str, str | None] | None = None
) -> int:
    """Refaz o casamento dos avisos recentes (o edital novo pode trocar ou desfazer um
    casamento); devolve quantos ficaram casados.

    `objetos` é o objeto do diário por chave, em memória, dos avisos desta rodada (o objeto
    não é gravado). Sem ele, um casamento antigo por objeto só é trocado por processo ou
    modalidade, nunca desfeito.
    """
    objetos = objetos or {}
    recentes = sessao.scalars(
        select(AvisoDiario).where(_data_efetiva() >= agora.date() - CASAMENTO_RECUO)
    ).all()
    casados = 0
    for aviso in recentes:
        objeto = objetos.get(aviso.chave)
        achado = casar(aviso, _candidatos(sessao, aviso), objeto)
        if achado is None and objeto is None and aviso.casamento == "objeto":
            casados += 1
            continue
        fonte, id_na_fonte, como = achado if achado else (None, None, None)
        aviso.edital_fonte, aviso.edital_id_na_fonte, aviso.casamento = (fonte, id_na_fonte, como)
        casados += int(achado is not None)
    sessao.flush()
    return casados


def objetos_dos_editais(
    sessao: Session, chaves: Iterable[tuple[str, str]]
) -> dict[tuple[str, str], str]:
    """O objeto do edital (do PNCP ou do portal da fonte, nunca do diário) por (fonte, id)."""
    pedidas = list(dict.fromkeys(chaves))
    if not pedidas:
        return {}
    linhas = sessao.execute(
        select(_EDITAL.c.fonte, _EDITAL.c.id_na_fonte, _EDITAL.c.objeto).where(
            tuple_(_EDITAL.c.fonte, _EDITAL.c.id_na_fonte).in_(pedidas)
        )
    ).all()
    return {(e.fonte, e.id_na_fonte): e.objeto for e in linhas}


# ---------- leitura (API) ----------


def listar_avisos(
    sessao: Session,
    agora: datetime,
    dias: int,
    uf: str | None = None,
    limite: int = LIMITE_LISTA,
) -> tuple[list[AvisoDiario], bool]:
    """Avisos dos últimos `dias` dias (pela data do diário ou do registro, a mais nova), do
    diário mais novo para o mais antigo, e se a lista foi cortada em `limite`."""
    consulta = select(AvisoDiario).where(_data_efetiva() >= agora.date() - timedelta(days=dias))
    if uf is not None:
        consulta = consulta.where(AvisoDiario.uf == uf)
    consulta = consulta.order_by(
        AvisoDiario.data_diario.desc(), AvisoDiario.municipio, AvisoDiario.id
    ).limit(limite + 1)
    avisos = list(sessao.scalars(consulta).all())
    return avisos[:limite], len(avisos) > limite
