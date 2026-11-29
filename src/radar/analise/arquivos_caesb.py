"""Documentos de um edital da Caesb: o "Edital e Anexos.zip" que a coleta achou no detalhe.

A coleta (`radar.coleta.caesb`) guarda em `bruto["detalhe"]["documentos"]` os documentos do
detalhe do Portal de Compras Públicas (`documentosProcesso`): `nome`, `tipo` ("Edital",
"Documento Anexo", "Documento", "Relatorio"), `url`, `idArquivo` e `tipoDownLoad`. Os de
`tipoDownLoad` 0 são arquivos estáticos em `https://arquivos.portaldecompraspublicas.com.br/
v1/download/<sha256>`, por GET, sem login. Os de tipo 2 e 4 são relatórios gerados (sem URL) e
ficam de fora.

O documento do tipo "Edital" é um ZIP (11,5 MB na LC 187/2026) com o edital e os anexos.
Dele saem, pela escolha comum de `pacotes` (como no ZIP da Sanepar e da Compesa), o edital, os
termos de referência e a habilitação, até 3, com o mesmo teto de 60 MB do ZIP da Sanepar. Se o
"Edital" vier em PDF ou Word, é o próprio documento. Os anexos de esclarecimento ("Documento
Anexo") não entram: não são o edital.

**Exceção ao robots.txt.** O `robots.txt` do host dos arquivos
(`arquivos.portaldecompraspublicas.com.br`) é `Disallow: /`. O Augusto autorizou o download em
29/11/2026 pelo volume baixo (uns 15 a 25 editais relevantes por ano), com a mesma forma da
exceção da DAE: User-Agent do projeto, 3 s entre downloads, no máximo `MAX_ZIPS_POR_RODADA` (5)
por rodada (tentativa que falha também conta) e nunca de novo o que já foi baixado. A análise só
pega editais abertos que passam no filtro. O id do arquivo na URL é o sha256 dele: um edital
trocado tem URL nova. O pipeline passa os documentos já gravados do edital (`anteriores`); os
que vieram de um ZIP desta lista voltam sem download, e o texto sai do armazém.
"""

import logging
import zipfile
from typing import Any

import httpx

from radar.analise.arquivos_pncp import (
    MAX_DOCUMENTOS,
    TIMEOUT_SEGUNDOS,
    USER_AGENT,
    ArquivoPNCP,
    ClienteArquivosPNCP,
    ErroArquivos,
    GrandeDemais,
)
from radar.analise.arquivos_sanepar import LIMITE_ZIP_SANEPAR
from radar.analise.extracao import eh_docx
from radar.analise.normalizacao import sem_acento
from radar.analise.pacotes import (
    Escolhido,
    base_do_nome,
    escolher_no_pacote,
    legivel,
    ler_entrada,
    ler_pacote,
)

logger = logging.getLogger(__name__)

ORIGEM_ARQUIVOS = ("https", "arquivos.portaldecompraspublicas.com.br")
# A mesma cortesia da coleta no portal (um site privado, não uma API).
PAUSA_CAESB_S = 3.0  # entre downloads (exceção ao robots.txt de 29/11/2026)
MAX_ZIPS_POR_RODADA = 5  # downloads por rodada de `radar analisar`, como na DAE
LIMITE_PACOTE_CAESB = LIMITE_ZIP_SANEPAR  # 60 MB; o da LC 187/2026 tem 11,5 MB
# 11,5 MB a uns 100 KB/s ainda cabem; o padrão de 180 s é para PDF do PNCP.
PRAZO_DOWNLOAD_CAESB_S = 300.0


def editais_caesb(bruto: dict[str, Any] | None) -> list[str]:
    """URLs dos documentos do tipo "Edital" com arquivo estático, na ordem do detalhe."""
    detalhe = (bruto or {}).get("detalhe")
    documentos = detalhe.get("documentos") if isinstance(detalhe, dict) else None
    if not isinstance(documentos, list):
        return []
    urls: list[str] = []
    for documento in documentos:
        if not isinstance(documento, dict) or documento.get("tipoDownLoad") != 0:
            continue
        url = str(documento.get("url") or "")
        if sem_acento(str(documento.get("tipo") or "")).strip() != "edital" or not url:
            continue
        try:
            alvo = httpx.URL(url)
        except httpx.InvalidURL:
            logger.warning("caesb_documento_url_invalida", extra={"url": url[:200]})
            continue
        if (alvo.scheme, alvo.host) != ORIGEM_ARQUIVOS:
            logger.warning("caesb_documento_fora_da_origem", extra={"host": alvo.host})
            continue
        urls.append(url)
    return urls


class DocumentosCaesb:
    """`listar(bruto)` baixa o edital (ZIP ou não) e guarda os escolhidos; `baixar` os devolve."""

    def __init__(self, cliente: ClienteArquivosPNCP) -> None:
        self._cliente = cliente
        self._baixados: dict[str, bytes] = {}
        self._downloads = 0  # na rodada inteira (uma instância por `radar analisar`)

    def fechar(self) -> None:
        self._cliente.fechar()

    def baixar(self, url: str) -> bytes:
        try:
            return self._baixados[url]
        except KeyError:
            raise ErroArquivos(f"documento da Caesb não listado: {url}") from None

    def listar(
        self, bruto: dict[str, Any] | None, anteriores: list[ArquivoPNCP] | None = None
    ) -> list[ArquivoPNCP]:
        """Os documentos do edital. `anteriores` são os já gravados dele: os que vieram de um
        dos ZIPs desta lista voltam sem baixar nada (o pipeline lê o texto do armazém)."""
        self._baixados.clear()  # só os documentos do edital atual ficam na memória
        urls = editais_caesb(bruto)
        ja_baixados = [
            a
            for a in anteriores or []
            if any(a.url == url or a.url.startswith(f"{url}#") for url in urls)
        ]
        if ja_baixados:
            return sorted(ja_baixados, key=lambda a: a.sequencial)[:MAX_DOCUMENTOS]
        arquivos: list[ArquivoPNCP] = []
        for url in urls:
            if self._downloads >= MAX_ZIPS_POR_RODADA:
                # Sem documento o pipeline não grava nada: o edital volta na próxima rodada.
                logger.info("caesb_teto_de_zips", extra={"teto": MAX_ZIPS_POR_RODADA})
                break
            self._downloads += 1
            try:
                dados = self._cliente.baixar(url, LIMITE_PACOTE_CAESB)
                pacote = None if eh_docx(dados) else ler_pacote(dados)
            except (ErroArquivos, GrandeDemais) as erro:
                logger.warning("caesb_edital_falhou", extra={"url": url, "erro": str(erro)})
                continue
            if pacote is None:
                # PDF ou Word direto: é o próprio documento (o pipeline decide se tem texto).
                self._baixados[url] = dados
                arquivos.append(
                    ArquivoPNCP(
                        sequencial=len(arquivos) + 1, titulo="Edital", tipo_nome="Edital", url=url
                    )
                )
                continue
            arquivos.extend(
                self._guardar(url, pacote, escolher_no_pacote(pacote.namelist()), len(arquivos))
            )
        return arquivos[:MAX_DOCUMENTOS]

    def _guardar(
        self, origem: str, pacote: zipfile.ZipFile, escolhidos: list[Escolhido], antes: int
    ) -> list[ArquivoPNCP]:
        arquivos: list[ArquivoPNCP] = []
        for escolhido in escolhidos:
            url = f"{origem}#{escolhido.nome}"
            try:
                self._baixados[url] = ler_entrada(pacote, escolhido.nome)
            except GrandeDemais:
                continue  # o documento seguinte ainda pode servir
            arquivos.append(
                ArquivoPNCP(
                    sequencial=antes + len(arquivos) + 1,
                    titulo=base_do_nome(legivel(escolhido.nome)),
                    tipo_nome=escolhido.tipo,
                    url=url,
                )
            )
        return arquivos


def criar_documentos_caesb() -> DocumentosCaesb:
    http = httpx.Client(
        timeout=TIMEOUT_SEGUNDOS, follow_redirects=False, headers={"User-Agent": USER_AGENT}
    )
    return DocumentosCaesb(
        ClienteArquivosPNCP(
            http,
            pausa_s=PAUSA_CAESB_S,
            origem=ORIGEM_ARQUIVOS,
            prazo_download_s=PRAZO_DOWNLOAD_CAESB_S,
        )
    )
