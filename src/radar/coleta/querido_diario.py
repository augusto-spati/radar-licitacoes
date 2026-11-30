"""Coletor de avisos dos diários oficiais municipais pela API do Querido Diário.

Fonte: https://queridodiario.ok.org.br (Open Knowledge Brasil). Dados sob Creative Commons
Atribuição 4.0 (CC-BY): quem mostra os avisos cita "Fonte: Querido Diário (Open Knowledge
Brasil), CC-BY 4.0" (a tela e a doc fazem isso). API pública, sem login e sem chave.

Por que existe: contratações pequenas de autarquias de água (dispensas, atas, resultados)
saem no diário do município e às vezes não chegam ao PNCP, e o diário costuma sair dias antes
do PNCP. O coletor grava AVISOS (`aviso_diario`), não editais: o aviso aponta para o diário e,
quando dá, para o edital do mesmo processo já no banco.

Uma rodada:
1. `GET /cities?levels=3`: os municípios com diário raspado (nível 3), só das UFs do filtro.
2. Para cada linha de serviço do `config/filtro.toml`: `GET /gazettes` com as frases da linha
   entre aspas (e a variante acentuada: o índice não ignora acento), os territórios e
   `scraped_since` = hoje - dias (pega também o diário antigo raspado com atraso). Páginas de
   50 até `MAX_PAGINAS`.
3. Para cada excerto com termo da linha: baixa o `txt_url` do diário (uma vez por diário, até
   `max_textos` por rodada) e analisa o ato inteiro (`diario_texto.analisar_trecho`); ruído sai.
4. Grava (upsert por `chave`) e tenta casar com edital os avisos ainda sem casamento.

Cortesia: User-Agent do projeto, uma requisição por vez com pelo menos `INTERVALO_S` entre
elas, timeout longo (a busca leva de 15 a 80 s) e até 3 tentativas com espera crescente em
520/5xx/429/timeout. Uma linha que falha não derruba as outras.
"""

import hashlib
import logging
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import Date, DateTime, Text, column, func, literal_column, or_, select, table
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
    Trecho,
    analisar_trecho,
    dobrar,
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
ATRIBUICAO_QUERIDO_DIARIO = "Fonte: Querido Diário (Open Knowledge Brasil), CC-BY 4.0"
INTERVALO_S = 1.5
TIMEOUT_S = 180.0
TENTATIVAS = 3
STATUS_RETENTAVEIS = frozenset({429, 500, 502, 503, 504, 520, 522, 524})
TAMANHO_PAGINA = 50
MAX_PAGINAS = 4
MAX_FRASES_POR_BUSCA = 12  # consulta grande demais leva 520 da API
MAX_TEXTOS = 40
MAX_BYTES_TEXTO = 8_000_000
EXCERTO_TAMANHO = 500
EXCERTOS_POR_DIARIO = 3
# Janela de datas do edital candidato ao casamento, em volta da data do diário.
CASAMENTO_ANTES = timedelta(days=180)
CASAMENTO_DEPOIS = timedelta(days=90)
CASAMENTO_RECUO = timedelta(days=60)  # avisos sem casamento que ainda tentam casar
LIMIAR_OBJETO = 0.6
MIN_PALAVRAS_OBJETO = 4

# `coleta` não importa `editais`: lê a tabela só pelo nome e pelas colunas usadas.
_EDITAL = table(
    "edital",
    column("fonte", Text),
    column("id_na_fonte", Text),
    column("objeto", Text),
    column("uf", Text),
    column("municipio", Text),
    column("data_publicacao", DateTime),
    column("primeiro_visto_em", DateTime(timezone=True)),
    column("bruto", JSONB),
)


class ErroQueridoDiario(Exception):
    pass


class _FalhaTransitoria(Exception):
    def __init__(self, mensagem: str, status: int | None = None) -> None:
        super().__init__(mensagem)
        self.status = status


def criar_http_querido_diario() -> httpx.Client:
    return httpx.Client(
        timeout=TIMEOUT_S, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    )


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
    """GET na API e nos textos dos diários, um de cada vez, com pausa e retentativa."""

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
        self._espera = wait_exponential(multiplier=espera_base, max=60)
        self._dormir = dormir
        self._relogio = relogio
        self._ultima: float | None = None
        self.requisicoes = 0

    def fechar(self) -> None:
        self._http.close()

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
        resposta = self._com_tentativas(url, None)
        if len(resposta.content) > MAX_BYTES_TEXTO:
            raise ErroQueridoDiario(f"texto acima de {MAX_BYTES_TEXTO} bytes: {url}")
        return resposta.content.decode("utf-8", errors="replace")

    def _json(self, url: str, params: list[tuple[str, Any]]) -> Any:
        resposta = self._com_tentativas(url, params)
        try:
            return resposta.json()
        except ValueError as erro:
            raise ErroQueridoDiario(f"resposta não é JSON: {resposta.text[:200]!r}") from erro

    def _com_tentativas(self, url: str, params: list[tuple[str, Any]] | None) -> httpx.Response:
        tentativas = Retrying(
            stop=stop_after_attempt(self._tentativas),
            wait=self._esperar,
            retry=retry_if_exception_type(_FalhaTransitoria),
            before_sleep=self._registrar_retentativa,
            sleep=self._dormir,
            reraise=True,
        )
        try:
            return tentativas(self._obter, url, params)
        except _FalhaTransitoria as falha:
            raise ErroQueridoDiario(
                f"Querido Diário falhou após {self._tentativas} tentativas: {falha}"
            ) from falha

    def _obter(self, url: str, params: list[tuple[str, Any]] | None) -> httpx.Response:
        if self._ultima is not None:
            restante = self._intervalo - (self._relogio() - self._ultima)
            if restante > 0:
                self._dormir(restante)
        self.requisicoes += 1
        try:
            resposta = self._http.get(url, params=params)
        except (httpx.TimeoutException, httpx.TransportError) as erro:
            raise _FalhaTransitoria(f"{type(erro).__name__}: {erro}") from erro
        finally:
            self._ultima = self._relogio()
        if resposta.status_code in STATUS_RETENTAVEIS:
            raise _FalhaTransitoria(f"HTTP {resposta.status_code}", resposta.status_code)
        if resposta.status_code >= 400:
            raise ErroQueridoDiario(f"HTTP {resposta.status_code}: {resposta.text[:200]}")
        return resposta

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
    erros: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AvisoNovo:
    """Um aviso pronto para gravar."""

    chave: str
    diario: Diario
    linha: str
    trecho: Trecho


def chave_do_aviso(diario: Diario, trecho: Trecho) -> str:
    """O mesmo ato do mesmo diário dá a mesma chave, venha de que linha ou rodada vier."""
    numero = (
        numero_normalizado(trecho.processo)
        or numero_normalizado(trecho.numero_modalidade)
        or f"ato{trecho.inicio_ato}"
    )
    base = f"{diario.url}|{trecho.tipo}|{numero}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:32]


def avisos_do_diario(
    diario: Diario, linha: str, termos: list[str], texto: str | None
) -> list[AvisoNovo]:
    """Os avisos (sem ruído, um por ato) que os excertos do diário marcam para a linha."""
    candidatos = [v for t in termos for v in variantes(t)]
    avisos: dict[str, AvisoNovo] = {}
    for excerto in diario.excertos:
        achado = termo_no_texto(excerto, candidatos)
        if achado is None:
            continue
        trecho = analisar_trecho(achado[0], excerto, texto)
        if trecho is None:
            continue
        chave = chave_do_aviso(diario, trecho)
        avisos.setdefault(chave, AvisoNovo(chave, diario, linha, trecho))
    return list(avisos.values())


def _passa_pre_filtro(diario: Diario, termos: list[str]) -> bool:
    """Vale baixar o texto? Algum excerto tem o termo e passa na análise só com o excerto, ou
    não tem ruído colado (a análise do excerto descarta por falta de cabeçalho, que o texto
    integral costuma ter)."""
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
) -> ResumoQueridoDiario:
    """Uma rodada: busca por linha, analisa, grava e casa. Commita no fim."""
    resumo = ResumoQueridoDiario()
    municipios = cliente.municipios(ufs)
    resumo.municipios = len(municipios)
    if not municipios:
        return resumo
    territorios = [m.ibge for m in municipios]
    desde = agora.date() - timedelta(days=dias)
    textos: dict[str, str | None] = {}
    avisos: dict[str, AvisoNovo] = {}
    for linha, termos in linhas.items():
        frases = frases_da_busca(termos)
        for inicio in range(0, len(frases), MAX_FRASES_POR_BUSCA):
            resumo.consultas += 1
            try:
                diarios = cliente.diarios(
                    frases[inicio : inicio + MAX_FRASES_POR_BUSCA], territorios, desde
                )
            except ErroQueridoDiario as erro:
                resumo.falhas += 1
                resumo.erros.append(f"{linha}: {erro}")
                logger.warning(
                    "querido_diario_busca_falhou", extra={"linha": linha, "erro": str(erro)}
                )
                continue
            resumo.diarios += len(diarios)
            for diario in diarios:
                texto = _texto_do_diario(cliente, diario, termos, textos, max_textos, resumo)
                for aviso in avisos_do_diario(diario, linha, termos, texto):
                    resumo.candidatos += 1
                    avisos.setdefault(aviso.chave, aviso)
    resumo.avisos = len(avisos)
    resumo.novos = gravar_avisos(sessao, list(avisos.values()), agora)
    resumo.casados = casar_pendentes(sessao, agora)
    sessao.commit()
    return resumo


def _texto_do_diario(
    cliente: ClienteQueridoDiario,
    diario: Diario,
    termos: list[str],
    textos: dict[str, str | None],
    max_textos: int,
    resumo: ResumoQueridoDiario,
) -> str | None:
    if diario.txt_url is None:
        return None
    if diario.txt_url in textos:
        return textos[diario.txt_url]
    if len(textos) >= max_textos or not _passa_pre_filtro(diario, termos):
        return None
    try:
        texto: str | None = cliente.texto(diario.txt_url)
        resumo.textos += 1
    except ErroQueridoDiario as erro:
        logger.warning(
            "querido_diario_texto_falhou", extra={"url": diario.txt_url, "erro": str(erro)}
        )
        texto = None
    textos[diario.txt_url] = texto
    return texto


def gravar_avisos(sessao: Session, avisos: list[AvisoNovo], agora: datetime) -> int:
    """Upsert por `chave`; devolve quantos eram novos. Revisto: só `visto_em` muda."""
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
            "excerto": t.excerto,
            "url_diario": d.url,
            "txt_url": d.txt_url,
            "processo": t.processo,
            "modalidade": t.modalidade,
            "numero_modalidade": t.numero_modalidade,
            "data_sessao": t.data_sessao,
            "objeto": t.objeto,
            "raspado_em": d.raspado_em,
            "primeiro_visto_em": agora,
            "visto_em": agora,
        }
        comando: Any = (
            pg_insert(AvisoDiario)
            .values(**valores)
            .on_conflict_do_update(constraint="uq_aviso_diario_chave", set_={"visto_em": agora})
            # xmax = 0 só na linha recém-inserida (no conflito o UPDATE marca a versão nova).
            .returning(literal_column("(xmax = 0)"))
        )
        inserida = sessao.execute(comando).scalar_one()
        novos += int(bool(inserida))
    sessao.flush()
    return novos


# ---------- casamento com edital ----------

_PALAVRAS_VAZIAS = frozenset(
    "a o as os de da do das dos e em no na nos nas para por com sem que ao aos um uma "
    "contratacao empresa especializada servico servicos execucao prestacao fornecimento "
    "aquisicao municipio conforme edital termo referencia objeto".split()
)


def _palavras(texto: str | None) -> set[str]:
    return {
        p
        for p in re.findall(r"[a-z0-9]+", dobrar(texto or ""))
        if len(p) >= 4 and p not in _PALAVRAS_VAZIAS
    }


def _numero_pncp(bruto: dict[str, Any] | None) -> tuple[str | None, str | None]:
    """(processo normalizado, número/ano da compra normalizado) do bruto do PNCP."""
    if not isinstance(bruto, dict):
        return None, None
    processo = bruto.get("processo")
    numero = bruto.get("numeroCompra")
    ano = bruto.get("anoCompra")
    compra = numero_normalizado(f"{numero}/{ano}") if numero and ano else None
    return numero_normalizado(str(processo)) if processo else None, compra


def casar(aviso: AvisoDiario, candidatos: list[dict[str, Any]]) -> tuple[str, str, str] | None:
    """(fonte, id_na_fonte, como) do edital do mesmo ato, ou None.

    Pela ordem: mesmo nº de processo; mesmo nº/ano da modalidade (o `numeroCompra` do PNCP);
    objeto parecido (≥ 60% das palavras do objeto do edital no objeto ou excerto do aviso).
    """
    processo = numero_normalizado(aviso.processo)
    compra = numero_normalizado(aviso.numero_modalidade)
    for candidato in candidatos:
        proc_c, compra_c = _numero_pncp(candidato.get("bruto"))
        if processo and "/" in processo and proc_c == processo:
            return candidato["fonte"], candidato["id_na_fonte"], "processo"
    for candidato in candidatos:
        _, compra_c = _numero_pncp(candidato.get("bruto"))
        if compra and "/" in compra and compra_c == compra:
            return candidato["fonte"], candidato["id_na_fonte"], "modalidade"
    texto = _palavras(f"{aviso.objeto or ''} {aviso.excerto}")
    melhor: tuple[float, dict[str, Any]] | None = None
    for candidato in candidatos:
        alvo = _palavras(candidato.get("objeto"))
        if len(alvo) < MIN_PALAVRAS_OBJETO:
            continue
        fracao = len(alvo & texto) / len(alvo)
        if fracao >= LIMIAR_OBJETO and (melhor is None or fracao > melhor[0]):
            melhor = (fracao, candidato)
    if melhor is not None:
        return melhor[1]["fonte"], melhor[1]["id_na_fonte"], "objeto"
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
    consulta = select(
        _EDITAL.c.fonte, _EDITAL.c.id_na_fonte, _EDITAL.c.objeto, _EDITAL.c.bruto
    ).where(
        mesmo_municipio,
        data >= aviso.data_diario - CASAMENTO_ANTES,
        data <= aviso.data_diario + CASAMENTO_DEPOIS,
    )
    return [dict(linha._mapping) for linha in sessao.execute(consulta)]


def casar_pendentes(sessao: Session, agora: datetime) -> int:
    """Tenta casar os avisos recentes ainda sem edital; devolve quantos casaram agora."""
    pendentes = sessao.scalars(
        select(AvisoDiario).where(
            AvisoDiario.edital_id_na_fonte.is_(None),
            AvisoDiario.data_diario >= agora.date() - CASAMENTO_RECUO,
        )
    ).all()
    casados = 0
    for aviso in pendentes:
        achado = casar(aviso, _candidatos(sessao, aviso))
        if achado is None:
            continue
        aviso.edital_fonte, aviso.edital_id_na_fonte, aviso.casamento = achado
        casados += 1
    sessao.flush()
    return casados


# ---------- leitura (API) ----------


def listar_avisos(
    sessao: Session, agora: datetime, dias: int, uf: str | None = None, limite: int = 500
) -> list[AvisoDiario]:
    """Avisos com diário dos últimos `dias` dias, do mais novo para o mais antigo."""
    consulta = select(AvisoDiario).where(
        AvisoDiario.data_diario >= agora.date() - timedelta(days=dias)
    )
    if uf is not None:
        consulta = consulta.where(AvisoDiario.uf == uf)
    consulta = consulta.order_by(
        AvisoDiario.data_diario.desc(), AvisoDiario.municipio, AvisoDiario.id
    ).limit(limite)
    return list(sessao.scalars(consulta).all())
