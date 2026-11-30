"""Itens do Plano de Contratações Anual (PCA) de um órgão no PNCP (api/pncp, sem token).

Medido em 29/11/2026: as consultas globais do PCA (`/api/consulta/v1/pca/` por ano e
classificação, e `/pca/atualizacao` sem `cnpj`) dão 500 depois de ~55 s mesmo com um dia de
janela. Por órgão funciona: `/api/pncp/v1/orgaos/{cnpj}/pca/{ano}/{seq}/itens` devolve todos os
itens do plano (486 itens em 0,15 s) e 204 quando o plano não existe. Ele pagina de verdade
(`pagina`/`tamanhoPagina`): o cliente segue até uma página incompleta. O sequencial começa em 1;
um órgão com mais de um plano no ano tem 2, 3... (só pedidos quando há indício deles).
"""

import logging
import time
from collections.abc import Callable
from typing import Any

import httpx
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)

URL_BASE = "https://pncp.gov.br/api/pncp/v1"
TIMEOUT_SEGUNDOS = 20.0  # responde em ~0,15 s; PNCP degradado não segura a rodada
USER_AGENT = "radar-licitacoes-estudo (github.com/augusto-spati/radar-licitacoes)"
STATUS_RETENTAVEIS = frozenset({429, 500, 502, 503, 504})
# Vi 429 a ~1,1 s entre requisições no PNCP: a pausa mínima entre duas é 1,5 s.
PAUSA_S = 1.5
FATOR_ESPERA_429 = 12  # o 429 vem sem Retry-After
TAMANHO_PAGINA = 1000
MAX_SEQUENCIAIS = 5  # trava: nenhum órgão amostrado tinha mais de um plano por ano
MAX_PAGINAS = 50  # trava: 50 mil itens num plano é paginação que não termina


class ErroPCA(Exception):
    pass


class _FalhaTransitoria(Exception):
    def __init__(self, mensagem: str, status: int | None = None) -> None:
        super().__init__(mensagem)
        self.status = status


def criar_http_pca() -> httpx.Client:
    return httpx.Client(
        base_url=URL_BASE, timeout=TIMEOUT_SEGUNDOS, headers={"User-Agent": USER_AGENT}
    )


class ClientePCA:
    """Uma requisição por vez, com pausa de `pausa_s` entre elas e retentativa no 429/5xx."""

    def __init__(
        self,
        http: httpx.Client,
        pausa_s: float = PAUSA_S,
        tentativas: int = 3,
        espera_base: float = 5.0,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = http
        self._pausa = pausa_s
        self._tentativas = tentativas
        self._espera_base = espera_base
        self._espera_exponencial = wait_exponential(multiplier=espera_base, max=60)
        self._dormir = dormir
        self._ultima: float | None = None
        self.requisicoes = 0

    def fechar(self) -> None:
        self._http.close()

    def planos(self, cnpj: str, ano: int, sequenciais: int = 1) -> dict[int, list[dict[str, Any]]]:
        """Itens de cada plano do órgão no ano, por sequencial; vazio se não há PCA.

        Pede de 1 a `sequenciais` (o indício de quantos planos há: a leitura anterior ou as
        unidades do órgão nos editais) e para no primeiro que não existe.
        """
        planos: dict[int, list[dict[str, Any]]] = {}
        for sequencial in range(1, min(max(sequenciais, 1), MAX_SEQUENCIAIS) + 1):
            itens = self.itens(cnpj, ano, sequencial)
            if itens is None:
                break
            planos[sequencial] = itens
        return planos

    def itens(self, cnpj: str, ano: int, sequencial: int) -> list[dict[str, Any]] | None:
        """Todos os itens do plano, página a página; None quando o plano não existe (204/404).

        Plano que não termina em `MAX_PAGINAS` é erro (nada é gravado nem apagado).
        """
        caminho = f"/orgaos/{cnpj}/pca/{ano}/{sequencial}/itens"
        itens: list[dict[str, Any]] = []
        vistos: set[Any] = set()
        for pagina in range(1, MAX_PAGINAS + 1):
            lote = self._pagina(caminho, pagina)
            if lote is None:
                return None if pagina == 1 else itens
            novos = [i for i in lote if i.get("numeroItem") not in vistos]
            if lote and not novos:
                # O PNCP devolveu de novo o que já veio (ignorou `pagina`?): o plano pode estar
                # incompleto, e gravar apagaria o resto. Erro: nada é gravado nem apagado.
                logger.warning("pca_pagina_repetida", extra={"caminho": caminho, "pagina": pagina})
                raise ErroPCA(f"página {pagina} repetida em {caminho}")
            vistos.update(i.get("numeroItem") for i in novos)
            itens.extend(novos)
            if len(lote) < TAMANHO_PAGINA:
                return itens
        raise ErroPCA(f"mais de {MAX_PAGINAS} páginas em {caminho}")

    def _pagina(self, caminho: str, pagina: int) -> list[dict[str, Any]] | None:
        tentativas = Retrying(
            stop=stop_after_attempt(self._tentativas),
            wait=self._esperar,
            retry=retry_if_exception_type(_FalhaTransitoria),
            before_sleep=self._registrar_retentativa,
            sleep=self._dormir,
            reraise=True,
        )
        try:
            corpo = tentativas(self._obter, caminho, pagina)
        except _FalhaTransitoria as falha:
            raise ErroPCA(f"PNCP (PCA) falhou após {self._tentativas} tentativas: {falha}") from (
                falha
            )
        if corpo is None:
            return None
        if not isinstance(corpo, list):
            raise ErroPCA(f"formato inesperado em {caminho}: {str(corpo)[:200]}")
        return corpo

    def _pausar(self) -> None:
        if self._ultima is not None:
            restante = self._pausa - (time.monotonic() - self._ultima)
            if restante > 0:
                self._dormir(restante)
        self._ultima = time.monotonic()

    def _obter(self, caminho: str, pagina: int) -> Any:
        self._pausar()
        self.requisicoes += 1
        try:
            resposta = self._http.get(
                caminho, params={"pagina": pagina, "tamanhoPagina": TAMANHO_PAGINA}
            )
        except (httpx.TimeoutException, httpx.TransportError) as erro:
            raise _FalhaTransitoria(f"{type(erro).__name__}: {erro}") from erro
        status = resposta.status_code
        logger.info("requisicao_http", extra={"fonte": "pncp_pca", "status": status})
        if status in STATUS_RETENTAVEIS:
            raise _FalhaTransitoria(f"HTTP {status}", status)
        if status in (204, 404):
            return None
        if status >= 400:
            raise ErroPCA(f"HTTP {status}: {resposta.text[:200]}")
        try:
            return resposta.json()
        except ValueError as erro:
            raise ErroPCA(f"resposta não é JSON: {resposta.text[:200]!r}") from erro

    def _esperar(self, estado: RetryCallState) -> float:
        espera = float(self._espera_exponencial(estado))
        falha = estado.outcome.exception() if estado.outcome else None
        if isinstance(falha, _FalhaTransitoria) and falha.status == 429:
            espera = max(espera, self._espera_base * FATOR_ESPERA_429)
        return espera

    def _registrar_retentativa(self, estado: RetryCallState) -> None:
        falha = estado.outcome.exception() if estado.outcome else None
        logger.warning(
            "pncp_pca_retentativa",
            extra={"tentativa": estado.attempt_number, "motivo": str(falha)},
        )
