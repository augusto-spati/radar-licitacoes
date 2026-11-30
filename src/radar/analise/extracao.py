"""Texto por página de um PDF (pypdfium2, com o pypdf de reserva; OCR fica fora desta etapa).

Biblioteca: pypdfium2 (PDFium, o leitor do Chrome; Apache-2.0/BSD-3). Medido em 30/11/2026 num
edital real do PNCP de 10 MB e 835 páginas, num notebook: pypdf 39,5 s, pypdfium2 2,7 s, mesmo
texto (as mesmas 10 páginas vazias). Na task Fargate de 0,25 vCPU o pypdf passava dos 120 s do
prazo antigo. O pypdf fica para o PDF que o PDFium não abre. PyMuPDF é AGPL: fora.

Leitura incremental com orçamento: as páginas são lidas uma a uma e, passado o prazo, a leitura
para e devolve o que já leu (`TextoExtraido.paginas_total` diz quantas o documento tem). O prazo
é proporcional ao número de páginas (`prazo_para`), com teto. Só um documento sem nenhuma página
lida no prazo vira `ErroExtracao`.

Página presa: o relógio só é olhado entre páginas. Contra uma página que prende o pypdf, um
alarme (`signal.setitimer`/SIGALRM, só POSIX e só na thread principal, que é o caso da task
Linux do ECS) interrompe a página e a leitura fica com as anteriores. O alarme não interrompe
código C: uma página que prenda o PDFium só para quando ele voltar (o PDFium é o leitor do
Chrome, testado contra PDF malformado). Subprocesso daria o limite em toda plataforma, mas custa
um processo por documento e o fork de um processo com threads (boto3) não é seguro.

O alarme levanta `_PrazoEsgotado`, que herda de BaseException: o pypdf captura `Exception` em
volta de cada objeto e seguiria lendo. Só `com_prazo` a captura e a converte em
`ErroExtracao` (nenhum outro código deve capturá-la).
"""

import io
import logging
import re
import signal
import sys
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from types import FrameType
from typing import Literal

logger = logging.getLogger(__name__)

MINIMO_CARACTERES = 200
# Prazo de um documento: PRAZO_BASE_S + PRAZO_POR_PAGINA_S por página, até o teto (padrão
# PRAZO_MAXIMO_S; `RADAR_PRAZO_EXTRACAO_MAX_S` muda o da análise). No Fargate de 0,25 vCPU o
# PDFium lê ~13 ms por página e o pypdf ~200 ms (estimado: 4x o notebook): 0,5 s por página
# cobre o pypdf de reserva e sobra muito para o PDFium.
PRAZO_BASE_S = 60.0
PRAZO_POR_PAGINA_S = 0.5
PRAZO_MAXIMO_S = 600.0
# O alarme contra página presa dispara um pouco depois do prazo (a leitura normal para antes).
FOLGA_ALARME_S = 30.0


@dataclass(frozen=True)
class TextoExtraido:
    paginas: list[str]
    paginas_sem_texto: int
    # Páginas do documento quando a leitura parou no prazo antes do fim; None = lido inteiro.
    paginas_total: int | None = None

    @property
    def parcial(self) -> bool:
        return self.paginas_total is not None and len(self.paginas) < self.paginas_total


class ErroExtracao(Exception):
    pass


def eh_pdf(dados: bytes) -> bool:
    return dados[:4] == b"%PDF"


def prazo_para(paginas: int, teto_s: float = PRAZO_MAXIMO_S) -> float:
    """Prazo da leitura de um PDF de `paginas` páginas: proporcional, até `teto_s`."""
    return max(0.0, min(teto_s, PRAZO_BASE_S + PRAZO_POR_PAGINA_S * paginas))


class _PrazoEsgotado(BaseException):
    """BaseException de propósito: `except Exception` do pypdf não a engole."""


def com_prazo[T](funcao: Callable[[], T], prazo_s: float) -> T:
    """Roda `funcao`; passou de `prazo_s` → `ErroExtracao`. Sem SIGALRM: sem limite."""
    if sys.platform == "win32":  # sem SIGALRM
        return funcao()
    if threading.current_thread() is not threading.main_thread():
        return funcao()

    def estourou(_sinal: int, _quadro: FrameType | None) -> None:
        raise _PrazoEsgotado

    anterior = signal.signal(signal.SIGALRM, estourou)
    signal.setitimer(signal.ITIMER_REAL, prazo_s)
    try:
        return funcao()
    except _PrazoEsgotado:
        raise ErroExtracao(f"extração passou do prazo de {prazo_s:g} s") from None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, anterior)


@dataclass(frozen=True)
class _Leitor:
    """Um PDF aberto: quantas páginas, o texto de cada uma e como fechar."""

    paginas: int
    texto: Callable[[int], str]
    fechar: Callable[[], None]


def _abrir_pdfium(dados: bytes) -> _Leitor:
    import pypdfium2 as pdfium  # type: ignore[import-untyped]  # só quem extrai paga o import

    documento = pdfium.PdfDocument(dados)

    def texto(indice: int) -> str:
        pagina = documento[indice]
        try:
            pagina_texto = pagina.get_textpage()
            try:
                # `get_text_range`, não `get_text_bounded`: este corta o texto fora da caixa da
                # página, que o pypdf sempre devolveu (linhas de planilha além da margem).
                bruto: str = pagina_texto.get_text_range()
            finally:
                pagina_texto.close()
        finally:
            pagina.close()
        # U+FFFE é a hifenização de fim de linha do PDFium ("consór\ufffecio"): volta à forma
        # do pypdf ("consór-\ncio"), que a normalização da ancoragem já desfaz.
        return (
            bruto.replace("\r\n", "\n")
            .replace("\r", "\n")
            .replace("\x00", "")
            .replace("\ufffe", "-\n")
        )

    return _Leitor(len(documento), texto, documento.close)


def _abrir_pypdf(dados: bytes) -> _Leitor:
    import pypdf

    leitor = pypdf.PdfReader(io.BytesIO(dados))
    if leitor.is_encrypted:
        leitor.decrypt("")
    paginas = list(leitor.pages)
    return _Leitor(len(paginas), lambda i: paginas[i].extract_text() or "", lambda: None)


def _abrir(dados: bytes, prazo_s: float) -> _Leitor:
    """PDFium; se ele recusar, o pypdf, cuja abertura (reconstrução de xref e da árvore de
    páginas de PDF malformado) fica sob o alarme de `prazo_s`. O PDFium é código C: o alarme
    não o interrompe, mas ele também roda sob `com_prazo` para o caso de voltar ao Python."""
    try:
        return com_prazo(lambda: _abrir_pdfium(dados), prazo_s)
    except ErroExtracao:
        raise ErroExtracao(f"abertura do PDF passou do prazo de {prazo_s:g} s") from None
    except Exception as erro:  # o PDFium recusou: tenta o pypdf
        logger.info("pdfium_nao_abriu", extra={"erro": f"{type(erro).__name__}: {erro}"})
    try:
        return com_prazo(lambda: _abrir_pypdf(dados), prazo_s)
    except ErroExtracao:
        # Mensagem própria: "extração passou do prazo" é a da extração antiga (retentativa).
        raise ErroExtracao(f"abertura do PDF passou do prazo de {prazo_s:g} s") from None
    except Exception as erro:  # pypdf levanta tipos variados para PDF corrompido
        raise ErroExtracao(f"{type(erro).__name__}: {erro}") from erro


def extrair_paginas(
    dados: bytes,
    prazo_s: float | None = None,
    teto_s: float = PRAZO_MAXIMO_S,
    relogio: Callable[[], float] = time.monotonic,
) -> TextoExtraido:
    """Uma string por página. Página que falha vira texto vazio (e conta como sem texto).

    `prazo_s` None = `prazo_para(páginas, teto_s)`. Passado o prazo, devolve as páginas já
    lidas, com `paginas_total` (leitura parcial). Nenhuma lida no prazo → `ErroExtracao`.
    A abertura tem prazo próprio: PRAZO_BASE_S, ou menos se o teto (ou `prazo_s`) for menor.
    """
    abertura = min(PRAZO_BASE_S, teto_s if prazo_s is None else max(prazo_s, 1.0))
    leitor = _abrir(dados, abertura)
    try:
        prazo = prazo_para(leitor.paginas, teto_s) if prazo_s is None else prazo_s
        paginas = _ler(leitor, prazo, relogio)
    finally:
        leitor.fechar()
    total = leitor.paginas
    if total and not paginas:
        raise ErroExtracao(f"nenhuma das {total} páginas lida no prazo de {prazo:g} s")
    sem_texto = sum(1 for p in paginas if len(p.strip()) < MINIMO_CARACTERES)
    if len(paginas) < total:
        logger.warning(
            "extracao_parcial", extra={"lidas": len(paginas), "paginas": total, "prazo_s": prazo}
        )
        return TextoExtraido(paginas, sem_texto, paginas_total=total)
    return TextoExtraido(paginas=paginas, paginas_sem_texto=sem_texto)


def _ler(leitor: _Leitor, prazo_s: float, relogio: Callable[[], float]) -> list[str]:
    """As páginas lidas até o prazo (olhado entre páginas; o alarme pega a página presa)."""
    paginas: list[str] = []
    inicio = relogio()

    def ler() -> None:
        for indice in range(leitor.paginas):
            if relogio() - inicio >= prazo_s:
                return
            try:
                paginas.append(leitor.texto(indice))
            except Exception as erro:  # uma página ruim não derruba o documento
                logger.warning(
                    "pagina_sem_extracao", extra={"pagina": indice + 1, "erro": str(erro)}
                )
                paginas.append("")

    try:
        com_prazo(ler, prazo_s + FOLGA_ALARME_S)
    except ErroExtracao:
        logger.warning("pagina_presa", extra={"pagina": len(paginas) + 1})
    return paginas


def status_do_texto(texto: TextoExtraido) -> Literal["extraido", "sem_texto", "parcial"]:
    """Mais da metade das páginas lidas sem texto (ou nenhuma página) → `sem_texto`; lida só
    até o prazo → `parcial`."""
    if not texto.paginas or texto.paginas_sem_texto * 2 > len(texto.paginas):
        return "sem_texto"
    return "parcial" if texto.parcial else "extraido"


# --- Word (.docx) -------------------------------------------------------------------------
# A Compesa publica o edital das obras em .docx. Um .docx é um ZIP com `word/document.xml`;
# o texto sai por expressão regular (sem parser de XML, sem expansão de entidade). Página não
# existe no .docx: a quebra usa `w:lastRenderedPageBreak` (onde o Word paginou da última vez
# que salvou) e a quebra manual `<w:br w:type="page"/>`, então a página é aproximada. Sem
# nenhuma marca, o texto é cortado em blocos de parágrafos de ~CARACTERES_POR_BLOCO.

LIMITE_XML_DOCX = 50_000_000  # bytes descompactados do document.xml (contra ZIP bomba)
CARACTERES_POR_BLOCO = 4000
_QUEBRA = "\f"
_TOKEN_DOCX = re.compile(
    r"<w:lastRenderedPageBreak/>|<w:br\b[^>]*w:type=\"page\"[^>]*/>|</w:p>|<w:tab/>"
    r"|<w:t(?:\s[^>]*)?>([^<]*)</w:t>"
)
_ENTIDADES = {"&lt;": "<", "&gt;": ">", "&amp;": "&", "&quot;": '"', "&apos;": "'"}


def eh_docx(dados: bytes) -> bool:
    if dados[:4] != b"PK\x03\x04":
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as arquivo:
            return "word/document.xml" in arquivo.namelist()
    except zipfile.BadZipFile:
        return False


def _desescapar(texto: str) -> str:
    def trocar(m: re.Match[str]) -> str:
        ent = m.group(0)
        if ent in _ENTIDADES:
            return _ENTIDADES[ent]
        try:
            codigo = int(ent[3:-1], 16) if ent[2] in "xX" else int(ent[2:-1])
            return chr(codigo)
        except (ValueError, OverflowError):
            return ent

    return re.sub(r"&(?:#[xX]?[0-9A-Fa-f]+|lt|gt|amp|quot|apos);", trocar, texto)


def _blocos(texto: str) -> list[str]:
    blocos: list[str] = []
    atual = ""
    for paragrafo in texto.split("\n"):
        if atual and len(atual) + len(paragrafo) > CARACTERES_POR_BLOCO:
            blocos.append(atual)
            atual = ""
        atual += paragrafo + "\n"
    if atual.strip():
        blocos.append(atual)
    return blocos


def extrair_paginas_docx(dados: bytes) -> TextoExtraido:
    """Uma string por página aproximada do .docx (ver nota acima)."""
    try:
        with zipfile.ZipFile(io.BytesIO(dados)) as arquivo:
            info = arquivo.getinfo("word/document.xml")
            if info.file_size > LIMITE_XML_DOCX:
                raise ErroExtracao(f"document.xml com {info.file_size} bytes")
            xml = arquivo.read(info).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError) as erro:
        raise ErroExtracao(f"{type(erro).__name__}: {erro}") from erro
    partes: list[str] = []
    quebras = 0
    for m in _TOKEN_DOCX.finditer(xml):
        token = m.group(0)
        if m.group(1) is not None:
            partes.append(_desescapar(m.group(1)))
        elif token == "</w:p>":
            partes.append("\n")
        elif token == "<w:tab/>":
            partes.append("\t")
        else:
            partes.append(_QUEBRA)
            quebras += 1
    texto = "".join(partes)
    if quebras:
        paginas = texto.split(_QUEBRA)
        # Quebra no começo do documento ou duas seguidas: página vazia que não existe.
        paginas = [p for p in paginas if p.strip()] or [""]
    else:
        paginas = _blocos(texto) or [""]
    sem_texto = sum(1 for p in paginas if len(p.strip()) < MINIMO_CARACTERES)
    return TextoExtraido(paginas=paginas, paginas_sem_texto=sem_texto)
