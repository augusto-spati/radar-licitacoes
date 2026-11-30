"""Documentos de um edital da Sanepar: os anexos que a coleta já guardou em `edital.bruto`.

A coleta (`radar.coleta.sanepar`) lê os anexos no detalhe de cada edital e os grava em
`bruto["detalhe"]["anexos"]` como `{"nome", "id"}`. Dois formatos aparecem:

- `/licitacao/arquivo/<id numérico>`: um arquivo só, em geral o PDF do edital
  ("EDITAL LE 345 2026" responde `application/pdf`);
- `/licitacao/documento?nome=<arquivo>.zip`: o pacote "EDITAL_ELEMENTOS.ZIP" (10 MB na
  LE 345/2026), com o termo de referência ("274331_Termo_Ref_Deteccao_Vazamento...pdf") e a
  "Resolução_Habilitação_Econômico_Financeira.pdf" (capital e patrimônio mínimos). Do ZIP saem,
  pela escolha comum de `pacotes`, os termos de referência e a habilitação (e o edital, se não
  veio PDF direto), até completar 3 documentos. Falha no ZIP não derruba o edital: fica o PDF.

Comunicados, erratas, avisos de alteração e respostas da Sanepar a esclarecimento ou
impugnação também são anexos de id numérico ("COMUNICADO 1" e "AVISO ALTERACAO E
PRORROGACAO" na LE 269/2026) e
mudam o edital: o Comunicado 1 da LE 269/2026 trocou os índices contábeis de 1,50/0,50/1,50
para 1,00/1,00/1,00. Entram numa vaga própria (`MAX_COMUNICADOS`, os mais novos), antes do
edital, para nunca serem a parte cortada em `max_trechos`, com o tipo `TIPO_COMUNICADO`: o
pipeline marca as páginas deles. O que sai delas é achado comum e NUNCA substitui o edital: se
diverge, o campo dá `verificar` com os dois valores. O aviso de publicação ("AVISO LE 269
2026"), as atas, a petição do licitante, os documentos de recurso e julgamento e as normas
anexas ficam de fora. Comunicado sem edital não é analisado, e comunicado que não coube nas
vagas deixa a análise incompleta (`comunicados_nao_lidos`).

O download usa o mesmo cliente do PNCP, preso a https://www.sanepar.com.br e com pausa maior.
"""

import logging
import re
from typing import Any
from urllib.parse import quote

import httpx

from radar.analise.arquivos_pncp import (
    MAX_DOCUMENTOS,
    TIMEOUT_SEGUNDOS,
    USER_AGENT,
    ArquivoPNCP,
    ClienteArquivosPNCP,
    ErroArquivos,
    GrandeDemais,
    selecionar,
)
from radar.analise.normalizacao import sem_acento
from radar.analise.pacotes import base_do_nome, escolher_no_pacote, legivel, ler_entrada, ler_pacote

logger = logging.getLogger(__name__)

BASE_SANEPAR = "https://www.sanepar.com.br"
ORIGEM_SANEPAR = ("https", "www.sanepar.com.br")
# Mesma cortesia da coleta do portal: um site institucional, não uma API.
PAUSA_SANEPAR_S = 2.0
LIMITE_ZIP_SANEPAR = 60_000_000
_NOMES_ANALISADOS = ("edital", "termo de referencia")
_NOMES_FORA = ("elementos", "errata", "esclarecimento", "resposta", "ata ", "aviso")
# Documentos que alteram ou interpretam o edital depois de publicado.
TIPO_COMUNICADO = "Comunicado"
MAX_COMUNICADOS = 3
# Só ato da Sanepar: o comunicado, a errata e a RESPOSTA a esclarecimento ou impugnação. A
# petição do licitante ("IMPUGNACAO EMPRESA XYZ", "PEDIDO DE ESCLARECIMENTO") diz o que ele
# gostaria que o edital exigisse e não entra.
_NOMES_DE_COMUNICADO = ("comunicado", "errata", "retifica", "alteracao", "adendo", "resposta")
# "ata " solto casaria "errATA ": a ata é a palavra inteira. Recurso, julgamento, classificação e
# resultado são da fase depois da abertura.
_COMUNICADO_FORA = re.compile(
    r"elementos|\bata\b|recurso|julgamento|classificac|resultado|relatorio|homologa|adjudica"
)
# O pedido do licitante fica fora; a "RESPOSTA AO PEDIDO DE ESCLARECIMENTO" é da Sanepar e entra.
# Resolução e parecer soltos são norma; "COMUNICADO 2 RESOLUCAO 689" é comunicado.
_FORA_SE_SOZINHO = (
    ("pedido", ("resposta",)),
    ("resolucao", ("comunicado", "errata")),
    ("parecer", ("comunicado", "errata")),
)
# Com mais comunicados do que vagas, primeiro os que dizem alterar o edital ou a habilitação,
# depois os comunicados e por último as respostas.
_ALTERA = ("errata", "retifica", "altera", "adendo", "habilitacao")


def _anexos(bruto: dict[str, Any] | None) -> list[dict[str, Any]]:
    detalhe = (bruto or {}).get("detalhe")
    anexos = detalhe.get("anexos") if isinstance(detalhe, dict) else None
    return [a for a in anexos if isinstance(a, dict)] if isinstance(anexos, list) else []


def _numerados(bruto: dict[str, Any] | None) -> list[tuple[str, ArquivoPNCP]]:
    """(nome sem acento, arquivo) de cada anexo de id numérico; o tipo é decidido por quem usa."""
    saida: list[tuple[str, ArquivoPNCP]] = []
    for anexo in _anexos(bruto):
        nome = str(anexo.get("nome") or "").strip()
        ident = str(anexo.get("id") or "")
        if not ident.isdigit():
            continue  # pacote ZIP por nome de arquivo
        arquivo = ArquivoPNCP(
            sequencial=int(ident),
            titulo=nome,
            tipo_nome="Edital",
            url=f"{BASE_SANEPAR}/licitacao/arquivo/{ident}",
        )
        saida.append((f"{sem_acento(nome)} ", arquivo))
    return saida


def _eh_edital(normalizado: str) -> bool:
    return any(t in normalizado for t in _NOMES_ANALISADOS) and not any(
        t in normalizado for t in _NOMES_FORA
    )


def _eh_comunicado(normalizado: str) -> bool:
    """ "EDITAL retificado" é o edital inteiro de novo (vaga de edital), não um comunicado."""
    return (
        any(t in normalizado for t in _NOMES_DE_COMUNICADO)
        and not _COMUNICADO_FORA.search(normalizado)
        and not any(
            termo in normalizado and not any(s in normalizado for s in salvo)
            for termo, salvo in _FORA_SE_SOZINHO
        )
        and not _eh_edital(normalizado)
    )


def editais_sanepar(
    bruto: dict[str, Any] | None, depois_de: int | None = None
) -> list[ArquivoPNCP]:
    """Edital ou termo de referência com id numérico, até 3, na ordem do id (`selecionar`).

    Na reanálise de edital com documento novo (`depois_de`), uma vaga fica para o edital mais
    novo (o republicado). Errata, resposta e comunicado não disputam estas vagas: entram sempre
    na vaga própria dos comunicados (`comunicados_sanepar`).
    """
    escolhidos = [arquivo for normalizado, arquivo in _numerados(bruto) if _eh_edital(normalizado)]
    return selecionar(escolhidos, [], depois_de)


def _todos_os_comunicados(bruto: dict[str, Any] | None) -> list[ArquivoPNCP]:
    def ordem(par: tuple[str, ArquivoPNCP]) -> tuple[int, int]:
        normalizado, arquivo = par
        if any(t in normalizado for t in _ALTERA):
            prioridade = 0
        elif "comunicado" in normalizado:
            prioridade = 1
        else:
            prioridade = 2
        return prioridade, -arquivo.sequencial

    pares = sorted((par for par in _numerados(bruto) if _eh_comunicado(par[0])), key=ordem)
    return [ArquivoPNCP(a.sequencial, a.titulo, TIPO_COMUNICADO, a.url) for _, a in pares]


def comunicados_sanepar(bruto: dict[str, Any] | None) -> list[ArquivoPNCP]:
    """Comunicados, erratas, avisos de alteração e respostas da Sanepar a esclarecimento ou
    impugnação, até `MAX_COMUNICADOS`: primeiro os que dizem alterar o edital, depois os
    comunicados e as respostas; em cada grupo, do mais novo (id maior) ao mais antigo."""
    return _todos_os_comunicados(bruto)[:MAX_COMUNICADOS]


def comunicados_fora(bruto: dict[str, Any] | None) -> int:
    """Quantos comunicados não couberam nas vagas: a leitura é parcial."""
    return max(0, len(_todos_os_comunicados(bruto)) - MAX_COMUNICADOS)


def arquivos_sanepar(
    bruto: dict[str, Any] | None, depois_de: int | None = None
) -> list[ArquivoPNCP]:
    """Os comunicados (vaga própria, primeiro) e depois o edital e o termo de referência. Sem
    edital nem termo de referência, nada: comunicado sozinho não é edital."""
    editais = editais_sanepar(bruto, depois_de)
    return comunicados_sanepar(bruto) + editais if editais else []


def criar_cliente_sanepar() -> ClienteArquivosPNCP:
    """O cliente HTTP da Sanepar; a análise o usa dentro de `DocumentosSanepar`."""
    http = httpx.Client(
        base_url=BASE_SANEPAR,
        timeout=TIMEOUT_SEGUNDOS,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    )
    return ClienteArquivosPNCP(http, pausa_s=PAUSA_SANEPAR_S, origem=ORIGEM_SANEPAR)


def pacotes_sanepar(bruto: dict[str, Any] | None) -> list[str]:
    """URLs dos ZIP anexados (o id é o nome do arquivo), na ordem da página."""
    return [
        f"{BASE_SANEPAR}/licitacao/documento?nome={quote(str(a.get('id')))}"
        for a in _anexos(bruto)
        if str(a.get("id") or "").lower().endswith(".zip")
    ]


class DocumentosSanepar:
    """PDF direto do edital mais o que o ZIP de elementos tiver de TR e habilitação."""

    def __init__(self, cliente: ClienteArquivosPNCP) -> None:
        self._cliente = cliente
        self._baixados: dict[str, bytes] = {}
        # Comunicados do último `listar` que não couberam em `MAX_COMUNICADOS`.
        self.comunicados_nao_lidos = 0

    def fechar(self) -> None:
        self._cliente.fechar()

    def baixar(self, url: str) -> bytes:
        if url in self._baixados:
            return self._baixados[url]
        return self._cliente.baixar(url)

    def listar(
        self, bruto: dict[str, Any] | None, depois_de: int | None = None
    ) -> list[ArquivoPNCP]:
        self._baixados.clear()  # só os documentos do edital atual ficam na memória
        # Os comunicados não contam nas 3 vagas nem na numeração dos documentos do ZIP (o
        # sequencial 2 continua sendo o TR do ZIP, como nas linhas já gravadas).
        comunicados = comunicados_sanepar(bruto)
        self.comunicados_nao_lidos = comunicados_fora(bruto)
        if self.comunicados_nao_lidos:
            logger.warning(
                "sanepar_comunicados_nao_lidos",
                extra={"lidos": len(comunicados), "fora": self.comunicados_nao_lidos},
            )
        arquivos = editais_sanepar(bruto, depois_de)
        tem_edital = bool(arquivos)
        for url_zip in pacotes_sanepar(bruto):
            vagas = MAX_DOCUMENTOS - len(arquivos)
            if vagas <= 0:
                break
            try:
                pacote = ler_pacote(self._cliente.baixar(url_zip, LIMITE_ZIP_SANEPAR))
            except (ErroArquivos, GrandeDemais) as erro:
                logger.warning("sanepar_zip_falhou", extra={"url": url_zip, "erro": str(erro)})
                continue
            if pacote is None:
                continue
            escolhidos = [
                e
                for e in escolher_no_pacote(pacote.namelist(), limite=len(pacote.namelist()))
                if not (tem_edital and e.tipo == "Edital")
            ][:vagas]
            for escolhido in escolhidos:
                url = f"{url_zip}#{escolhido.nome}"
                try:
                    self._baixados[url] = ler_entrada(pacote, escolhido.nome)
                except GrandeDemais:
                    continue
                arquivos.append(
                    ArquivoPNCP(
                        # Os ids de anexo da Sanepar são grandes (221507); 1, 2, 3... não colidem.
                        sequencial=len(arquivos) + 1,
                        titulo=base_do_nome(legivel(escolhido.nome)),
                        tipo_nome=escolhido.tipo,
                        url=url,
                    )
                )
        # Só comunicados, sem edital nem termo de referência: o edital ainda não está aí. Sem
        # documentos, o pipeline espera (`SemDocumentos`) em vez de analisar um aviso de
        # prorrogação como se fosse o edital e dar "apto" sem exigência nenhuma.
        return comunicados + arquivos if arquivos else []
