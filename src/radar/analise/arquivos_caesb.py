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
requisições por rodada, **uma** tentativa por arquivo (sem retentativa, sem seguir redirect), e
nenhum download mais na rodada depois de um 403 ou 429. A análise só pega editais abertos que
passam no filtro. Nunca de novo: o pipeline passa os documentos já gravados do edital
(`anteriores`); uma URL com qualquer linha (documento tirado do ZIP ou a tentativa que não deu
documento, com data e motivo em `documento_edital`) não é baixada outra vez. Os extraídos voltam
sem download e o texto sai do armazém. O id do arquivo na URL é o sha256 dele: um edital
trocado tem URL nova e é baixado.
"""

import logging
import zipfile
from dataclasses import dataclass
from typing import Any

import httpx

from radar.analise.arquivos_pncp import (
    MAX_DOCUMENTOS,
    MAX_MINUTAS,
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
_PARA_A_RODADA = (403, 429)  # o portal recusou: nenhum download mais nesta rodada
# Sequencial das linhas de tentativa sem documento: longe dos documentos (1, 2, 3...).
SEQUENCIAL_TENTATIVA = 901
ZIP_SEM_DOCUMENTO = "ZIP sem edital, termo de referência ou habilitação em PDF ou Word"


@dataclass(frozen=True)
class Anterior:
    """Um documento já gravado do edital, com o status que a análise deu a ele."""

    arquivo: ArquivoPNCP
    status: str


@dataclass(frozen=True)
class Tentativa:
    """Um download que não deu documento: o pipeline grava para nunca tentar de novo."""

    sequencial: int
    url: str
    status: str  # falha | grande_demais | nao_pdf
    erro: str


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
        self._downloads = 0  # requisições na rodada inteira (uma instância por `radar analisar`)
        self.parado = False  # 403/429: nenhum download mais nesta rodada
        self.tentativas: list[Tentativa] = []  # do edital atual, sem documento

    def fechar(self) -> None:
        self._cliente.fechar()

    def baixar(self, url: str) -> bytes:
        try:
            return self._baixados[url]
        except KeyError:
            raise ErroArquivos(f"documento da Caesb não listado: {url}") from None

    def listar(
        self, bruto: dict[str, Any] | None, anteriores: list[Anterior] | None = None
    ) -> list[ArquivoPNCP]:
        """Os documentos do edital, baixando só as URLs que nunca foram tentadas.

        `anteriores` são as linhas já gravadas do edital. Uma URL com alguma linha (documento
        tirado dela ou tentativa sem documento) não é baixada de novo; dos documentos dela só os
        que têm texto (extraídos ou lidos em parte) voltam (o pipeline lê o texto do armazém;
        os outros entram na análise como não lidos). As tentativas desta chamada que não
        deram documento ficam em `tentativas`, para o pipeline gravar.
        """
        self._baixados.clear()  # só os documentos do edital atual ficam na memória
        self.tentativas = []
        anteriores = anteriores or []
        arquivos: list[ArquivoPNCP] = []
        a_baixar: list[tuple[int, str]] = []
        for indice, url in enumerate(editais_caesb(bruto)):
            da_url = [
                a for a in anteriores if a.arquivo.url == url or a.arquivo.url.startswith(f"{url}#")
            ]
            if da_url:
                arquivos += [a.arquivo for a in da_url if a.status in ("extraido", "parcial")]
            else:
                a_baixar.append((indice, url))
        arquivos.sort(key=lambda a: a.sequencial)
        for indice, url in a_baixar:
            if self.parado or self._downloads >= MAX_ZIPS_POR_RODADA:
                # Não tentado: nada é gravado e o edital volta na próxima rodada.
                logger.info(
                    "caesb_teto_de_zips", extra={"teto": MAX_ZIPS_POR_RODADA, "parado": self.parado}
                )
                break
            self._downloads += 1
            sequencial = SEQUENCIAL_TENTATIVA + indice
            try:
                dados = self._cliente.baixar(url, LIMITE_PACOTE_CAESB)
                pacote = None if eh_docx(dados) else ler_pacote(dados)
            except GrandeDemais as erro:
                self._tentou(sequencial, url, "grande_demais", str(erro))
                continue
            except ErroArquivos as erro:
                if erro.status in _PARA_A_RODADA:
                    self.parado = True
                    logger.warning("caesb_downloads_parados", extra={"status": erro.status})
                self._tentou(sequencial, url, "falha", str(erro))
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
            guardados = self._guardar(
                url, pacote, escolher_no_pacote(pacote.namelist()), len(arquivos)
            )
            if not guardados:
                self._tentou(sequencial, url, "nao_pdf", ZIP_SEM_DOCUMENTO)
            arquivos.extend(guardados)
        # A minuta do contrato nunca toma a vaga de edital, TR ou retificação de outro ZIP:
        # entra depois do corte, na vaga própria.
        principais = [a for a in arquivos if "minuta" not in a.tipo_nome.lower()]
        minutas = [a for a in arquivos if "minuta" in a.tipo_nome.lower()]
        return principais[:MAX_DOCUMENTOS] + minutas[:MAX_MINUTAS]

    def _tentou(self, sequencial: int, url: str, status: str, erro: str) -> None:
        logger.warning("caesb_edital_falhou", extra={"url": url, "status": status, "erro": erro})
        self.tentativas.append(Tentativa(sequencial, url, status, erro[:500]))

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


def cliente_caesb(http: httpx.Client, pausa_s: float = PAUSA_CAESB_S) -> ClienteArquivosPNCP:
    """Uma requisição por arquivo: sem retentativa e sem seguir redirect (o teto conta GETs)."""
    return ClienteArquivosPNCP(
        http,
        pausa_s=pausa_s,
        tentativas=1,
        espera_base=0,
        origem=ORIGEM_ARQUIVOS,
        prazo_download_s=PRAZO_DOWNLOAD_CAESB_S,
        max_redirects=0,
    )


def criar_documentos_caesb() -> DocumentosCaesb:
    http = httpx.Client(
        timeout=TIMEOUT_SEGUNDOS, follow_redirects=False, headers={"User-Agent": USER_AGENT}
    )
    return DocumentosCaesb(cliente_caesb(http))
