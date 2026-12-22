"""Um edital do começo ao fim: documentos, extração, comparação e gravação."""

import hashlib
import json
import logging
import re
import struct
import time
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple, Protocol

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from radar.analise.arbitragem import (
    VERSAO_ARBITRAGEM,
    ConfigArbitragem,
    arbitrar_conflitos,
    carregar_config_arbitragem,
)
from radar.analise.armazem import Armazem
from radar.analise.arquivos_caesb import Anterior, DocumentosCaesb, Tentativa
from radar.analise.arquivos_compesa import DocumentosCompesa
from radar.analise.arquivos_pncp import (
    ArquivoPNCP,
    ClienteArquivosPNCP,
    ErroArquivos,
    GrandeDemais,
    chave_pncp,
    escolher_documentos,
)
from radar.analise.arquivos_sanepar import TIPO_COMUNICADO, DocumentosSanepar
from radar.analise.cache import versao_prompt
from radar.analise.comparacao import comparar
from radar.analise.custos import custo, engine_da_sessao, gasto_do_mes
from radar.analise.exigencias import Exigencias, esquema_resposta
from radar.analise.extracao import (
    PRAZO_MAXIMO_S,
    ErroExtracao,
    TextoExtraido,
    eh_docx,
    eh_pdf,
    extrair_paginas,
    extrair_paginas_docx,
    status_do_texto,
)
from radar.analise.extrator import SISTEMA, extrair_exigencias
from radar.analise.hifenizacao import paginas_sem_hifenizacao
from radar.analise.modelos import AnaliseEdital, DocumentoEdital, StatusDocumento
from radar.analise.normalizacao import VERSAO_DO_POS_PROCESSAMENTO, sem_acento
from radar.analise.pacotes import (
    base_do_nome,
    escolher_no_pacote,
    legivel,
    ler_entrada,
    ler_pacote,
)
from radar.analise.perfil import Perfil
from radar.analise.provedor import ConfigIA, Provedor, Resposta
from radar.analise.trechos import sem_cabecalho_e_rodape
from radar.analise.verificacao import (
    VERSAO_VERIFICACAO,
    ConfigVerificacao,
    carregar_config_verificacao,
    familia,
    verificar_exigencias,
)

logger = logging.getLogger(__name__)


class Baixador(Protocol):
    def baixar(self, url: str) -> bytes: ...


ZIP_SEM_DOCUMENTO_UTIL = "ZIP sem edital, termo de referência ou habilitação em PDF ou Word"
ZIP_CORROMPIDO = "ZIP baixado, mas corrompido ou ilegível"
# O que o zipfile levanta com ZIP corrompido, ao abrir ou ao ler uma entrada (`ValueError`
# cobre `UnicodeDecodeError` do nome e "negative seek value"). `GrandeDemais` e `ErroArquivos`
# não herdam destes.
_ENTRADA_ILEGIVEL = (
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    NotImplementedError,
    RuntimeError,
    ValueError,
    OSError,
    struct.error,
)
# Status com texto que entra na análise. `parcial`: o PDF foi lido só até o prazo; o texto lido
# entra, mas a análise fica incompleta (nunca "apto" por omissão).
COM_TEXTO = ("extraido", "parcial")
# Mínimo de prazo de um PDF quando ainda sobra orçamento do edital (lê ao menos o começo).
PRAZO_MINIMO_S = 30.0
# Orçamento do edital esgotado: os documentos seguintes não são baixados (a análise fica
# incompleta; o texto já guardado de antes ainda é usado).
SEM_ORCAMENTO = "não lido: o tempo dos documentos do edital acabou antes dele"
# Erro gravado pela extração antiga, que jogava fora o texto lido quando passava de 120 s.
# Edital com documento assim é analisado de novo uma vez (`ja_analisado`).
ERRO_PRAZO_ANTIGO = "extração passou do prazo de %"
_relogio_documentos = time.monotonic


class SemDocumentos(Exception):
    """A fonte ainda não tem edital nem termo de referência: nada é gravado, fica para a
    próxima rodada (a Compesa sobe a pasta da obra dias depois do aviso, por exemplo)."""


@dataclass(frozen=True)
class AlvoAnalise:
    fonte: str
    id_na_fonte: str
    valor_estimado: Decimal | None
    # Registro bruto da fonte, para quem tira os documentos dele (Sanepar: `detalhe.anexos`).
    # Quem monta o alvo lê do banco (`radar.editais.bruto_do_edital`): analise não importa editais.
    bruto: dict[str, Any] | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class Dependencias:
    cliente_arquivos: ClienteArquivosPNCP
    armazem: Armazem
    provedor: Provedor
    config: ConfigIA
    perfil: Perfil
    modelo: str
    # Documentos da Sanepar: outro cliente, preso a www.sanepar.com.br. Sem ele, edital da
    # Sanepar falha com ValueError (a CLI sempre passa; testes do PNCP não precisam).
    documentos_sanepar: DocumentosSanepar | None = None
    # Compesa: portal SCL (porta 8743) e nuvem.
    documentos_compesa: DocumentosCompesa | None = None
    # Caesb: o ZIP do edital no Portal de Compras Públicas.
    documentos_caesb: DocumentosCaesb | None = None
    # Verificação cruzada (`[verificacao]` de config/ia.toml). None ou desligada: não roda.
    verificacao: ConfigVerificacao | None = None
    # Arbitragem dos conflitos (`[arbitragem_conflitos]` de config/ia.toml). None ou desligada:
    # não roda (o campo em conflito fica com o mais restritivo e dá `verificar`).
    arbitragem: ConfigArbitragem | None = None
    # Teto do prazo de extração de um PDF (`RADAR_PRAZO_EXTRACAO_MAX_S`); o prazo de cada um é
    # proporcional às páginas (`extracao.prazo_para`).
    prazo_extracao_max_s: float = PRAZO_MAXIMO_S
    # Tempo dos documentos de um edital (downloads e extrações): o prazo de cada PDF não passa
    # do que sobra dele (`RADAR_ORCAMENTO_DOCUMENTOS_EDITAL_S`).
    orcamento_documentos_s: float = 1200.0


# dae_jundiai ainda não entra de propósito: os anexos dela se baixam por postback
# (`grdArquivos`) e a análise dos PDFs é trabalho futuro; até lá os NE ficam sem prazo.
FONTES_ANALISADAS = ("pncp", "sanepar", "compesa", "caesb")
# Padrão de `radar analisar` sem `--fontes`; a agenda da AWS pede as quatro explicitamente.
FONTES_PADRAO = ("pncp", "sanepar")


@dataclass(frozen=True)
class AnaliseLida:
    analise: AnaliseEdital
    documentos: list[DocumentoEdital]


@dataclass(frozen=True)
class _Documento:
    """O que o pipeline precisa de um documento, sem objeto ORM (que recarregaria do banco)."""

    sequencial: int
    sha256: str | None
    status: str
    # ZIP só com anexos que a análise não lê (memorial, planilha, BDI): não falta nada nele, então
    # não deixa a análise incompleta.
    sem_documento_util: bool = False
    # Minuta do contrato: só alimenta a ficha de risco. Se falhar, a análise não fica incompleta.
    informativo: bool = False
    # Comunicado ou errata: sozinho, sem edital nem termo de referência, não é analisado.
    comunicado: bool = False
    # Onde o documento entra no texto juntado desta rodada: (`pagina_inicial`, `paginas`).
    # Só é gravado junto com a análise (`_gravar_numeracao`); None = linha não lida agora.
    numeracao: tuple[int | None, int | None] | None = None


@dataclass
class _Documentos:
    linhas: list[_Documento] = field(default_factory=list)
    paginas: list[str] = field(default_factory=list)
    # Páginas (do texto juntado) de comunicado, errata ou resposta a impugnação.
    retificacao: frozenset[int] = frozenset()
    # Páginas da minuta do contrato.
    informativas: frozenset[int] = frozenset()


def eh_minuta(arquivo: ArquivoPNCP) -> bool:
    """Tipo "Minuta do Contrato" do PNCP ou "Minuta do contrato" dos ZIPs."""
    return "minuta" in arquivo.tipo_nome.lower()


def _paginas_do_tipo(
    arquivos: list[tuple[ArquivoPNCP, int]], do_tipo: Callable[[ArquivoPNCP], bool]
) -> frozenset[int]:
    paginas: set[int] = set()
    inicio = 1
    for arquivo, quantas in arquivos:
        if do_tipo(arquivo):
            paginas.update(range(inicio, inicio + quantas))
        inicio += quantas
    return frozenset(paginas)


def eh_comunicado(arquivo: ArquivoPNCP) -> bool:
    return arquivo.tipo_nome == TIPO_COMUNICADO


def paginas_de_retificacao(arquivos: list[tuple[ArquivoPNCP, int]]) -> frozenset[int]:
    """As páginas do texto juntado que vêm de comunicado ou errata, dados os documentos na
    ordem em que entram e quantas páginas cada um trouxe."""
    return _paginas_do_tipo(arquivos, eh_comunicado)


# Norma anexada ao comunicado (o Comunicado 1 da LE 269/2026 tem 1 página de comunicado e 11 da
# Resolução 689/2026, com a tabela de patrimônio e índices de TODAS as categorias de compra).
# Só norma: "Anexo" e "Parecer" podem ser o próprio texto alterado ("fica alterado o Anexo II,
# conforme a página seguinte") e ficam.
_INICIO_DE_ANEXO = re.compile(r"^(resolucao|lei\b|decreto|instrucao normativa|portaria)")


def sem_anexo_normativo(paginas: list[str]) -> list[str]:
    """As páginas de um comunicado sem a norma anexa: da primeira página (depois da 1ª) que
    começa por "Resolução", "Lei", "Decreto", "Portaria" ou "Instrução normativa" em diante, o
    texto fica vazio (e o corte é logado). A quantidade de páginas não muda. O que a norma diz
    para outras categorias de compra não é exigência deste edital, e o modelo não tem como
    saber qual linha da tabela vale."""
    for indice, pagina in enumerate(paginas):
        if indice and _INICIO_DE_ANEXO.match(sem_acento(pagina)[:200]):
            logger.info(
                "norma_anexa_cortada", extra={"a_partir_de": indice + 1, "paginas": len(paginas)}
            )
            return paginas[:indice] + [""] * (len(paginas) - indice)
    return paginas


@dataclass(frozen=True)
class PaginasPreparadas:
    """O texto que vai para a extração e as páginas de comunicado e de minuta dentro dele."""

    paginas: list[str]
    retificacao: frozenset[int]
    informativas: frozenset[int]


def preparar_paginas(lidos: list[tuple[ArquivoPNCP, list[str]]]) -> PaginasPreparadas:
    """Dos documentos lidos, na ordem, ao texto juntado: o comunicado perde a norma anexa e
    cada documento perde o cabeçalho e o rodapé repetidos e a hifenização de fim de linha
    (`paginas_sem_hifenizacao`, com o vocabulário do próprio documento; o texto guardado no
    armazém fica cru). A quantidade de páginas de cada documento não muda."""
    paginas: list[str] = []
    for arquivo, do_documento in lidos:
        if eh_comunicado(arquivo):
            do_documento = sem_anexo_normativo(do_documento)
        paginas.extend(paginas_sem_hifenizacao(sem_cabecalho_e_rodape(do_documento)))
    quantas = [(arquivo, len(do_documento)) for arquivo, do_documento in lidos]
    return PaginasPreparadas(
        paginas, paginas_de_retificacao(quantas), _paginas_do_tipo(quantas, eh_minuta)
    )


def leitura_parcial_de_comunicados(documentos: DocumentosSanepar | None) -> bool:
    """Havia mais comunicados do que vagas: algum que altera o edital pode ter ficado de fora."""
    return documentos is not None and documentos.comunicados_nao_lidos > 0


def versao_prompt_atual(
    verificacao: ConfigVerificacao | None = None, arbitragem: ConfigArbitragem | None = None
) -> str:
    """A versão da análise: o prompt, o esquema e o pós-processamento (guardas e limpeza em
    código). Mudou qualquer um, os editais abertos são analisados de novo; as respostas pagas
    têm chave própria (`chave_cache`) e continuam valendo quando o prompt não mudou.

    Com a verificação cruzada ou a arbitragem de conflitos ligada, o modelo e a versão dela
    entram também: ligar (ou mudar o prompt dela) reanalisa os abertos, com a extração vinda do
    cache. Desligadas, a versão é a de sempre."""
    base = f"{SISTEMA}\n{VERSAO_DO_POS_PROCESSAMENTO}"
    if verificacao is not None and verificacao.ativa:
        base += f"\nverificacao:{verificacao.modelo}:{VERSAO_VERIFICACAO}"
    if arbitragem is not None and arbitragem.ativa:
        base += f"\narbitragem:{arbitragem.modelo}:{VERSAO_ARBITRAGEM}"
    return versao_prompt(base, esquema_resposta())


def versao_prompt_configurada(caminho_ia: Path, config_ia: ConfigIA) -> str:
    """A versão da análise com a verificação e a arbitragem como estão em `config/ia.toml`:
    a da rodada com o modelo padrão, para quem só lê as análises (saúde da IA, amostra)."""
    return versao_prompt_atual(
        carregar_config_verificacao(caminho_ia, config_ia),
        carregar_config_arbitragem(caminho_ia, config_ia),
    )


def ja_analisado(sessao: Session, alvo: AlvoAnalise, modelo: str, versao: str) -> bool:
    """Já tem análise do modelo na versão, não marcada como desatualizada pela coleta.

    Exceção: documento que falhou por prazo na extração antiga (texto jogado fora) na rodada
    dessa análise ou depois: analisa de novo, uma vez (a nova rodada regrava o documento ou, se
    ele saiu da lista, ele fica com data anterior)."""
    criada_em = sessao.scalar(
        select(AnaliseEdital.criada_em).where(
            AnaliseEdital.fonte == alvo.fonte,
            AnaliseEdital.id_na_fonte == alvo.id_na_fonte,
            AnaliseEdital.modelo == modelo,
            AnaliseEdital.versao_prompt == versao,
            AnaliseEdital.desatualizada_em.is_(None),
        )
    )
    if criada_em is None:
        return False
    prazo_antigo = sessao.scalar(
        select(DocumentoEdital.id)
        .where(
            DocumentoEdital.fonte == alvo.fonte,
            DocumentoEdital.id_na_fonte == alvo.id_na_fonte,
            DocumentoEdital.status == "falha",
            DocumentoEdital.erro.like(ERRO_PRAZO_ANTIGO),
            DocumentoEdital.baixado_em >= criada_em,
        )
        .limit(1)
    )
    return prazo_antigo is None


def _hash_documentos(linhas: list[_Documento]) -> str:
    return hashlib.sha256(
        "|".join(f"{d.sequencial}:{d.sha256 or ''}" for d in linhas).encode()
    ).hexdigest()


def _desatualizada_com_mesmos_documentos(
    sessao: Session, alvo: AlvoAnalise, modelo: str, versao: str, hash_documentos: str
) -> AnaliseEdital | None:
    """A análise marcada pela coleta cujos documentos, relidos, não mudaram: só tira a marca.

    A coleta marca quando os documentos *podem* ter mudado (anexo novo, edital do PNCP
    atualizado); se o hash dos documentos é o mesmo, refazer só gastaria. Commita.
    """
    analise = sessao.scalar(
        select(AnaliseEdital).where(
            AnaliseEdital.fonte == alvo.fonte,
            AnaliseEdital.id_na_fonte == alvo.id_na_fonte,
            AnaliseEdital.modelo == modelo,
            AnaliseEdital.versao_prompt == versao,
            AnaliseEdital.desatualizada_em.is_not(None),
            AnaliseEdital.hash_documentos == hash_documentos,
        )
    )
    if analise is None:
        sessao.commit()
        return None
    analise.desatualizada_em = None
    sessao.commit()
    logger.info(
        "analise_documentos_iguais",
        extra={"fonte": alvo.fonte, "id_na_fonte": alvo.id_na_fonte, "modelo": modelo},
    )
    return analise


def com_analise_desatualizada(sessao: Session, modelo: str, versao: str) -> set[tuple[str, str]]:
    """(fonte, id_na_fonte) dos editais com análise do modelo, mas nenhuma na `versao`."""
    atuais = select(AnaliseEdital.fonte, AnaliseEdital.id_na_fonte).where(
        AnaliseEdital.modelo == modelo, AnaliseEdital.versao_prompt == versao
    )
    linhas = sessao.execute(
        select(AnaliseEdital.fonte, AnaliseEdital.id_na_fonte)
        .where(AnaliseEdital.modelo == modelo)
        .except_(atuais)
    ).all()
    return {(fonte, id_na_fonte) for fonte, id_na_fonte in linhas}


def _chave_pdf(sha: str) -> str:
    return f"documentos/{sha}.pdf"


def _chave_texto(sha: str) -> str:
    return f"textos/{sha}.json"


# A numeração do documento no texto juntado (`pagina_inicial` e `paginas`, que
# `pagina_no_documento` usa para achar a página de uma evidência) é da análise gravada, não da
# leitura: a análise antiga aponta para páginas do texto juntado com que ela foi feita. Se a
# releitura muda a quantidade de páginas lidas (PDF `parcial` lido com outro prazo) e a análise
# nova falha depois (Bedrock, `TetoAtingido`), gravar a numeração nova na hora deixaria a análise
# antiga apontando para páginas deslocadas. Por isso ela só muda na transação da análise.
_NUMERACAO = ("pagina_inicial", "paginas")


def _upsert_documento(sessao: Session, valores: dict[str, Any]) -> None:
    """Transação curta própria: grava e commita antes de qualquer rede ou chamada paga.

    A numeração (`_NUMERACAO`) não entra: linha nova fica sem `pagina_inicial` e linha que já
    existia mantém a da análise gravada até `_gravar_numeracao`."""
    valores = {**valores, "pagina_inicial": None}
    atualizar = {k: v for k, v in valores.items() if k not in ("fonte", "id_na_fonte", *_NUMERACAO)}
    sessao.execute(
        insert(DocumentoEdital)
        .values(**valores)
        .on_conflict_do_update(constraint="uq_documento_edital", set_=atualizar)
    )
    sessao.commit()


def _texto_guardado(
    sessao: Session, alvo: AlvoAnalise, arquivo: ArquivoPNCP, armazem: Armazem, pagina: int
) -> tuple[_Documento, list[str]] | None:
    """Documento já extraído antes e com o texto no armazém: não baixa de novo.

    `parcial` só vale como guardado na Caesb, que nunca baixa de novo uma URL tentada: sem
    isso o texto lido sumiria da reanálise. Nas outras fontes o parcial é baixado e lido de
    novo (com o PDFium, em geral inteiro)."""
    anterior = sessao.execute(
        select(DocumentoEdital.status, DocumentoEdital.sha256, DocumentoEdital.url)
        .where(
            DocumentoEdital.fonte == alvo.fonte,
            DocumentoEdital.id_na_fonte == alvo.id_na_fonte,
            DocumentoEdital.sequencial == arquivo.sequencial,
        )
    ).first()  # fmt: skip
    sessao.commit()  # fecha a leitura antes de ir ao armazém (S3)
    aceitos = COM_TEXTO if alvo.fonte == "caesb" else ("extraido",)
    if anterior is None or anterior.status not in aceitos or not anterior.sha256:
        return None
    if anterior.url != arquivo.url:
        return None
    bruto = armazem.ler(_chave_texto(anterior.sha256))
    if bruto is None:
        return None
    paginas: list[str] = json.loads(bruto)
    # A numeração (`pagina` nesta rodada) só é gravada com a análise: ver `_NUMERACAO`.
    documento = _Documento(arquivo.sequencial, anterior.sha256, anterior.status)
    return replace(documento, numeracao=(pagina, len(paginas))), paginas


def _processar_documento(
    sessao: Session,
    alvo: AlvoAnalise,
    arquivo: ArquivoPNCP,
    dep: Dependencias,
    agora: datetime,
    pagina: int,
    cliente: Baixador,
    teto_extracao_s: float | None = PRAZO_MAXIMO_S,
) -> tuple[_Documento, list[str]]:
    """Baixa, extrai e grava um documento. `pagina` = onde ele começaria no texto juntado.
    `teto_extracao_s`: teto do prazo de leitura do PDF; None = orçamento do edital esgotado
    (não baixa; só o texto já guardado vale)."""
    guardado = _texto_guardado(sessao, alvo, arquivo, dep.armazem, pagina)
    if guardado is not None:
        return guardado
    valores: dict[str, Any] = {
        "fonte": alvo.fonte,
        "id_na_fonte": alvo.id_na_fonte,
        "sequencial": arquivo.sequencial,
        "titulo": arquivo.titulo,
        "tipo_nome": arquivo.tipo_nome,
        "url": arquivo.url,
        "sha256": None,
        "tamanho": None,
        "paginas": None,
        "paginas_sem_texto": None,
        "paginas_total": None,
        "pagina_inicial": None,
        "erro": None,
        "baixado_em": agora,
    }
    paginas: list[str] = []
    status: StatusDocumento
    baixado: bytes | None = None
    try:
        if teto_extracao_s is None:
            raise ErroArquivos(SEM_ORCAMENTO)
        baixado = cliente.baixar(arquivo.url)
        dados = _abrir_se_pacote(baixado, valores, eh_minuta(arquivo))
    except (GrandeDemais, ErroArquivos) as erro:
        grande = isinstance(erro, GrandeDemais)
        status, valores["erro"] = "grande_demais" if grande else "falha", str(erro)
        if baixado is not None:
            # Baixou e não abriu (ZIP corrompido, entrada grande demais): o hash do arquivo
            # baixado diz que o download funcionou, e a tela não mostra "falhou ao baixar".
            sha_baixado = hashlib.sha256(baixado).hexdigest()
            valores.update(sha256=sha_baixado, tamanho=len(baixado))
    else:
        sha = hashlib.sha256(dados).hexdigest()
        valores.update(sha256=sha, tamanho=len(dados))
        extrator = _extrator(dados, teto_extracao_s)
        if extrator is None:
            status = "nao_pdf"
        else:
            try:
                texto = extrator(dados)
            except ErroExtracao as erro:
                status, valores["erro"] = "falha", str(erro)
            else:
                status = status_do_texto(texto)
                # `paginas`: as lidas (as que entram no texto juntado; `pagina_no_documento`
                # depende disso). Leitura parcial: `paginas_total` diz quantas o PDF tem.
                valores.update(
                    paginas=len(texto.paginas),
                    paginas_sem_texto=texto.paginas_sem_texto,
                    paginas_total=texto.paginas_total if texto.parcial else None,
                )
                dep.armazem.guardar(_chave_pdf(sha), dados)
                corpo = json.dumps(texto.paginas, ensure_ascii=False).encode("utf-8")
                dep.armazem.guardar(_chave_texto(sha), corpo)
                if status in COM_TEXTO:
                    paginas = texto.paginas
                    valores["pagina_inicial"] = pagina
    valores["status"] = status
    if status == "falha":
        logger.warning(
            "documento_falhou",
            extra={
                "fonte": alvo.fonte,
                "id_na_fonte": alvo.id_na_fonte,
                "sequencial": arquivo.sequencial,
                "erro": valores["erro"],
            },
        )
    _upsert_documento(sessao, valores)
    sem_util = status == "nao_pdf" and valores["erro"] == ZIP_SEM_DOCUMENTO_UTIL
    numeracao = (valores["pagina_inicial"], valores["paginas"])
    documento = _Documento(arquivo.sequencial, valores["sha256"], status, sem_util)
    return replace(documento, numeracao=numeracao), paginas


def _abrir_se_pacote(dados: bytes, valores: dict[str, Any], minuta: bool = False) -> bytes:
    """Documento que é ZIP (não .docx): o edital, TR ou habilitação de dentro dele.

    O PNCP aceita ZIP como documento: a Prefeitura de Patrocínio Paulista publicou a
    Concorrência 03/2026 em 12 ZIPs, todos do tipo "Edital", com o PDF do edital dentro do 1º.
    Sem nada que sirva dentro, os bytes voltam como estão e o documento fica `nao_pdf`. ZIP só
    com a minuta do contrato não serve de edital: só é aberto quando o documento pedido é a
    minuta (`minuta`).
    """
    if dados[:4] != b"PK" or eh_docx(dados):
        return dados
    try:
        pacote = ler_pacote(dados)
    except _ENTRADA_ILEGIVEL as erro:
        # O construtor do zipfile também quebra fora do `BadZipFile` (seek negativo, versão
        # de ZIP não suportada, nome de entrada que não decodifica): falha deste documento.
        raise ErroArquivos(f"{ZIP_CORROMPIDO}: {type(erro).__name__}: {erro}") from erro
    if pacote is None:
        # Assinatura de ZIP que não abre: arquivo corrompido ou cortado, não "ZIP sem edital"
        # (que não deixaria a análise incompleta).
        raise ErroArquivos(ZIP_CORROMPIDO)
    escolhidos = escolher_no_pacote(pacote.namelist(), limite=1, minuta_sozinha=minuta)
    if not escolhidos:
        valores["erro"] = ZIP_SEM_DOCUMENTO_UTIL
        return dados
    nome = escolhidos[0].nome
    valores["titulo"] = f"{valores['titulo']} › {base_do_nome(legivel(nome))}"
    try:
        return ler_entrada(pacote, nome)
    except _ENTRADA_ILEGIVEL as erro:
        # CRC errado, deflate quebrado, entrada cifrada ou compressão desconhecida.
        raise ErroArquivos(f"{ZIP_CORROMPIDO}: {type(erro).__name__}: {erro}") from erro


def _extrator(
    dados: bytes, teto_s: float = PRAZO_MAXIMO_S
) -> Callable[[bytes], TextoExtraido] | None:
    """PDF (lido com prazo de até `teto_s`) ou Word (.docx, edital de obra da Compesa); o resto
    fica como `nao_pdf`."""
    if eh_pdf(dados):
        return partial(extrair_paginas, teto_s=teto_s)
    if eh_docx(dados):
        return extrair_paginas_docx
    return None


def abrir_documento(
    dados: bytes, titulo: str
) -> tuple[bytes, str, Callable[[bytes], TextoExtraido] | None]:
    """O que o pipeline lê de um documento baixado: abre ZIP, devolve título e extrator.

    Usado também por `radar avaliar preparar`, para o texto do eval ser o mesmo que o modelo
    recebe. Extrator None = documento sem texto útil (`nao_pdf`).
    """
    valores: dict[str, Any] = {"titulo": titulo}
    aberto = _abrir_se_pacote(dados, valores)
    return aberto, str(valores["titulo"]), _extrator(aberto)


def _anteriores(sessao: Session, alvo: AlvoAnalise) -> list[Anterior]:
    """As linhas já gravadas do edital (para a Caesb nunca baixar de novo uma URL tentada)."""
    linhas = sessao.execute(
        select(
            DocumentoEdital.sequencial,
            DocumentoEdital.titulo,
            DocumentoEdital.tipo_nome,
            DocumentoEdital.url,
            DocumentoEdital.status,
        ).where(
            DocumentoEdital.fonte == alvo.fonte,
            DocumentoEdital.id_na_fonte == alvo.id_na_fonte,
        )
    ).all()
    sessao.commit()  # fecha a leitura antes da rede
    return [
        Anterior(ArquivoPNCP(s, titulo, tipo, url), status)
        for s, titulo, tipo, url, status in linhas
    ]


def _gravar_tentativas(
    sessao: Session, alvo: AlvoAnalise, tentativas: list[Tentativa], agora: datetime
) -> None:
    """Download da Caesb que não deu documento: uma linha com a URL, a data e o motivo,
    para a URL não ser baixada de novo (exceção ao robots.txt: nunca duas vezes)."""
    for tentativa in tentativas:
        valores = {
            "fonte": alvo.fonte,
            "id_na_fonte": alvo.id_na_fonte,
            "sequencial": tentativa.sequencial,
            "titulo": "Edital (ZIP)",
            "tipo_nome": "Edital",
            "url": tentativa.url,
            "status": tentativa.status,
            "erro": tentativa.erro,
            "baixado_em": agora,
        }
        sessao.execute(
            insert(DocumentoEdital)
            .values(**valores)
            .on_conflict_do_update(constraint="uq_documento_edital", set_=valores)
        )
    sessao.commit()


def _ultimo_baixado_se_desatualizada(sessao: Session, alvo: AlvoAnalise, modelo: str) -> int | None:
    """O maior sequencial já baixado do edital, se a coleta marcou a análise (documento novo).

    Só os documentos diretos: os de dentro de um ZIP (`url#nome`) são numerados 1, 2, 3.
    Sem marca, None: a seleção é a de sempre.
    """
    marcada = sessao.scalar(
        select(AnaliseEdital.id).where(
            AnaliseEdital.fonte == alvo.fonte,
            AnaliseEdital.id_na_fonte == alvo.id_na_fonte,
            AnaliseEdital.modelo == modelo,
            AnaliseEdital.desatualizada_em.is_not(None),
        )
    )
    ultimo = (
        None
        if marcada is None
        else sessao.scalar(
            select(func.max(DocumentoEdital.sequencial)).where(
                DocumentoEdital.fonte == alvo.fonte,
                DocumentoEdital.id_na_fonte == alvo.id_na_fonte,
                DocumentoEdital.url.not_like("%#%"),
            )
        )
    )
    sessao.commit()  # fecha a leitura antes da rede
    return ultimo


def _arquivos_da_fonte(
    sessao: Session, alvo: AlvoAnalise, dep: Dependencias, agora: datetime
) -> tuple[Baixador, list[ArquivoPNCP]]:
    """Quem baixa e o quê: API do PNCP, anexos da Sanepar, portal/nuvem da Compesa, ZIP da Caesb."""
    if alvo.fonte == "pncp":
        chave = chave_pncp(alvo.id_na_fonte)
        if chave is None:
            raise ValueError(f"id do PNCP fora do formato: {alvo.id_na_fonte}")
        depois_de = _ultimo_baixado_se_desatualizada(sessao, alvo, dep.modelo)
        listados = dep.cliente_arquivos.listar(*chave)
        return dep.cliente_arquivos, escolher_documentos(listados, depois_de)
    if alvo.fonte == "sanepar":
        if dep.documentos_sanepar is None:
            raise ValueError("sem cliente de documentos da Sanepar")
        depois_de = _ultimo_baixado_se_desatualizada(sessao, alvo, dep.modelo)
        return dep.documentos_sanepar, dep.documentos_sanepar.listar(alvo.bruto, depois_de)
    if alvo.fonte == "compesa":
        if dep.documentos_compesa is None:
            raise ValueError("sem cliente de documentos da Compesa")
        return dep.documentos_compesa, dep.documentos_compesa.listar(alvo.bruto)
    if alvo.fonte == "caesb":
        if dep.documentos_caesb is None:
            raise ValueError("sem cliente de documentos da Caesb")
        listados = dep.documentos_caesb.listar(alvo.bruto, _anteriores(sessao, alvo))
        _gravar_tentativas(sessao, alvo, dep.documentos_caesb.tentativas, agora)
        return dep.documentos_caesb, listados
    raise ValueError(f"fonte sem análise: {alvo.fonte}~{alvo.id_na_fonte}")


def _documentos(
    sessao: Session, alvo: AlvoAnalise, dep: Dependencias, agora: datetime
) -> _Documentos:
    cliente, escolhidos = _arquivos_da_fonte(sessao, alvo, dep, agora)
    if not escolhidos:
        raise SemDocumentos(f"{alvo.fonte}~{alvo.id_na_fonte}")
    resultado = _Documentos()
    lidos: list[tuple[ArquivoPNCP, list[str]]] = []
    comeco = _relogio_documentos()
    for arquivo in escolhidos:
        inicio = sum(len(paginas) for _, paginas in lidos) + 1
        # O prazo de cada PDF não passa do que sobra do orçamento do edital (a trava da análise
        # dura 60 min e precisa cobrir downloads, extrações e o Bedrock).
        restante = dep.orcamento_documentos_s - (_relogio_documentos() - comeco)
        teto = (
            max(PRAZO_MINIMO_S, min(dep.prazo_extracao_max_s, restante)) if restante > 0 else None
        )
        documento, paginas = _processar_documento(
            sessao, alvo, arquivo, dep, agora, inicio, cliente, teto
        )
        resultado.linhas.append(
            replace(documento, informativo=eh_minuta(arquivo), comunicado=eh_comunicado(arquivo))
        )
        lidos.append((arquivo, paginas))
    if alvo.fonte == "caesb":
        vistos = {d.sequencial for d in resultado.linhas}
        resultado.linhas += _caesb_nao_lidos(sessao, alvo, vistos)
    preparadas = preparar_paginas(lidos)
    resultado.paginas = preparadas.paginas
    resultado.retificacao = preparadas.retificacao
    resultado.informativas = preparadas.informativas
    return resultado


def _caesb_nao_lidos(sessao: Session, alvo: AlvoAnalise, vistos: set[int]) -> list[_Documento]:
    """Documentos da Caesb gravados sem texto (falha, sem texto, grande demais) que a listagem
    não devolve: a Caesb nunca baixa de novo uma URL tentada, então eles sumiriam da análise e
    ela sairia completa (até "apto"). Entram como linhas não lidas: a análise fica incompleta.
    ZIP só com anexos (memorial, planilha) não falta: fica de fora."""
    linhas = sessao.execute(
        select(
            DocumentoEdital.sequencial,
            DocumentoEdital.sha256,
            DocumentoEdital.status,
            DocumentoEdital.erro,
            DocumentoEdital.tipo_nome,
        ).where(
            DocumentoEdital.fonte == alvo.fonte,
            DocumentoEdital.id_na_fonte == alvo.id_na_fonte,
            DocumentoEdital.status.not_in(COM_TEXTO),
        )
    ).all()
    sessao.commit()
    return [
        _Documento(sequencial, sha, status, informativo="minuta" in tipo.lower())
        for sequencial, sha, status, erro, tipo in linhas
        if sequencial not in vistos and not (status == "nao_pdf" and erro == ZIP_SEM_DOCUMENTO_UTIL)
    ]


def _gravar_numeracao(sessao: Session, alvo: AlvoAnalise, linhas: list[_Documento]) -> None:
    """A numeração desta rodada, na mesma transação da análise (ver `_NUMERACAO`). Não commita.

    Documento do edital que ficou fora da rodada (reanálise com `depois_de`, errata antiga que
    deixou de ser escolhida) perde a `pagina_inicial`: a análise nova numera o texto desde 1, e
    a numeração antiga dele capturaria páginas dela em `pagina_no_documento`. As linhas não
    lidas da Caesb (`_caesb_nao_lidos`) estão em `linhas`, sem numeração: ficam como estão."""
    da_rodada = [linha.sequencial for linha in linhas]
    sessao.execute(
        update(DocumentoEdital)
        .where(
            DocumentoEdital.fonte == alvo.fonte,
            DocumentoEdital.id_na_fonte == alvo.id_na_fonte,
            DocumentoEdital.sequencial.not_in(da_rodada),
            DocumentoEdital.pagina_inicial.is_not(None),
        )
        .values(pagina_inicial=None)
    )
    for linha in linhas:
        if linha.numeracao is None:
            continue
        pagina_inicial, paginas = linha.numeracao
        sessao.execute(
            update(DocumentoEdital)
            .where(
                DocumentoEdital.fonte == alvo.fonte,
                DocumentoEdital.id_na_fonte == alvo.id_na_fonte,
                DocumentoEdital.sequencial == linha.sequencial,
            )
            .values(pagina_inicial=pagina_inicial, paginas=paginas)
        )


def _colunas_dados_do_edital(exigencias: Exigencias) -> dict[str, Any]:
    """Valor e município tirados do edital, para as colunas que a leitura usa. Em conflito
    (valores ou municípios diferentes) ficam nulos: o card mostra "—" em vez de um palpite;
    a evidência continua em `exigencias`."""
    valor, municipio = exigencias.valor_estimado, exigencias.municipio_execucao
    return {
        "valor_estimado_edital": None if valor is None or valor.conflito else valor.numero,
        "orcamento_sigiloso": exigencias.orcamento_sigiloso is not None,
        "municipio_edital": None if municipio is None or municipio.conflito else municipio.valor,
    }


def _custo_da_rodada(provedor: Provedor) -> Decimal | None:
    valor = getattr(provedor, "custo_usd", None)
    return valor if isinstance(valor, Decimal) else None


def analisar_edital(
    sessao: Session, alvo: AlvoAnalise, dep: Dependencias, agora: datetime
) -> AnaliseEdital:
    """Analisa e grava. Nenhuma transação da sessão fica aberta durante rede ou Bedrock.

    Cada passo que toca o banco é uma transação curta commitada na hora (o Neon derruba
    transação ociosa por `idle_in_transaction_session_timeout`): leitura do documento
    anterior, gravação de cada documento, gravação da análise. As respostas pagas vão para
    `resposta_llm` pelo `CacheBanco`, em conexão própria, logo após cada chamada: uma falha
    no meio do edital (inclusive `TetoAtingido`, que propaga) não apaga gasto nem cache.
    Quem chama não deve ter mudanças pendentes na sessão (elas seriam commitadas). O objeto
    devolvido já foi commitado (com `expire_on_commit`, ler um atributo abre transação nova).
    """
    versao = versao_prompt_atual(dep.verificacao, dep.arbitragem)
    custo_antes = _custo_da_rodada(dep.provedor)
    try:
        documentos = _documentos(sessao, alvo, dep, agora)
        extraidos = [d for d in documentos.linhas if d.status in COM_TEXTO]
        if all(d.comunicado for d in documentos.linhas):
            # Só comunicados: o edital não está entre os documentos. Espera por ele.
            raise SemDocumentos(f"{alvo.fonte}~{alvo.id_na_fonte}")
        if not extraidos and all(d.sem_documento_util for d in documentos.linhas):
            # Só ZIPs de anexos (memorial, planilha): o edital ainda não está publicado.
            raise SemDocumentos(f"{alvo.fonte}~{alvo.id_na_fonte}")
        hash_documentos = _hash_documentos(documentos.linhas)
        igual = _desatualizada_com_mesmos_documentos(
            sessao, alvo, dep.modelo, versao, hash_documentos
        )
        if igual is not None:
            return igual
        docs_incompletos = any(
            d.status != "extraido" and not d.sem_documento_util and not d.informativo
            for d in documentos.linhas
        )
        ficha_incompleta = any(d.status != "extraido" and d.informativo for d in documentos.linhas)
        if not extraidos:
            logger.info(
                "analise_sem_texto",
                extra={
                    "fonte": alvo.fonte,
                    "id_na_fonte": alvo.id_na_fonte,
                    "status": [d.status for d in documentos.linhas],
                },
            )
            exigencias = Exigencias()
            trechos = invalidos = descartados = entrada = saida = 0
            truncado = False
            incompleta = True
        else:
            extracao = extrair_exigencias(
                documentos.paginas,
                dep.provedor,
                dep.modelo,
                dep.config,
                alvo.valor_estimado,
                paginas_de_retificacao=documentos.retificacao,
                paginas_informativas=documentos.informativas,
            )
            ficha_incompleta = ficha_incompleta or extracao.ficha_incompleta
            exigencias = extracao.exigencias
            trechos, invalidos = extracao.trechos, extracao.trechos_invalidos
            descartados, truncado = extracao.achados_descartados, extracao.truncado
            entrada, saida = extracao.tokens_entrada, extracao.tokens_saida
            incompleta = extracao.incompleta or docs_incompletos
        if alvo.fonte == "sanepar" and leitura_parcial_de_comunicados(dep.documentos_sanepar):
            # Mais comunicados do que vagas: o que ficou de fora pode alterar a habilitação.
            incompleta = True
        if (
            dep.arbitragem is not None
            and dep.arbitragem.ativa
            and extraidos
            # O mesmo modelo que extraiu (`--modelo` à mão) não é segunda opinião.
            and dep.arbitragem.modelo != dep.modelo
        ):
            # Depois da normalização, antes da comparação: os campos que decidem o veredito em
            # conflito vão a um 2º modelo, que escolhe entre os valores do edital (ou deixa o
            # conflito). Nunca levanta por causa do modelo.
            config_arbitragem = dep.arbitragem

            def gasto_arbitragem() -> Decimal:
                with engine_da_sessao(sessao).connect() as conexao:
                    return gasto_do_mes(conexao, agora, config_arbitragem.modelo)

            arbitragem = arbitrar_conflitos(
                exigencias,
                documentos.paginas,
                dep.provedor,
                dep.config,
                config_arbitragem,
                gasto_arbitragem,
                documentos.retificacao,
                documentos.informativas,
            )
            if arbitragem.incompleta:
                # Falha, teto ou falta de cache: grava sem a arbitragem na versão, para a
                # próxima rodada (`ja_analisado` na versão com ela) tentar de novo, com a
                # extração do cache. Uma queda do Sonnet ou o teto do mês na reanálise em massa
                # não deixam o edital sem arbitragem para sempre.
                versao = versao_prompt_atual(dep.verificacao)
                logger.info(
                    "arbitragem_a_refazer",
                    extra={"fonte": alvo.fonte, "id_na_fonte": alvo.id_na_fonte},
                )
        comparacao = comparar(exigencias, dep.perfil, incompleta)
        if (
            dep.verificacao is not None
            and dep.verificacao.ativa
            and extraidos
            # Mesma família do modelo que extraiu não é segunda leitura (a CLI já recusa).
            and familia(dep.verificacao.modelo) != familia(dep.modelo)
        ):
            # Depois da normalização, antes da comparação final: marca as evidências que
            # decidem o veredito e compara de novo. Nunca levanta por causa do modelo.
            config_verificacao = dep.verificacao

            def gasto_verificacao() -> Decimal:
                with engine_da_sessao(sessao).connect() as conexao:
                    return gasto_do_mes(conexao, agora, config_verificacao.modelo)

            verificar_exigencias(
                exigencias,
                comparacao,
                documentos.paginas,
                dep.provedor,
                dep.config,
                config_verificacao,
                gasto_verificacao,
            )
            comparacao = comparar(exigencias, dep.perfil, incompleta)
        custo_depois = _custo_da_rodada(dep.provedor)
        if custo_antes is not None and custo_depois is not None:
            custo_usd = custo_depois - custo_antes
        else:
            usados = Resposta(texto="", tokens_entrada=entrada, tokens_saida=saida, latencia_ms=0)
            custo_usd = custo(usados, dep.config.preco(dep.modelo))
        valores: dict[str, Any] = {
            "fonte": alvo.fonte,
            "id_na_fonte": alvo.id_na_fonte,
            "modelo": dep.modelo,
            "versao_prompt": versao,
            "hash_documentos": hash_documentos,
            "veredito": comparacao.veredito,
            "incompleta": incompleta,
            "exigencias": exigencias.model_dump(mode="json"),
            "comparacao": comparacao.model_dump(mode="json"),
            "trechos": trechos,
            "trechos_invalidos": invalidos,
            "achados_descartados": descartados,
            "truncado": truncado,
            "tokens_entrada": entrada,
            "tokens_saida": saida,
            "custo_usd": custo_usd,
            **_colunas_dados_do_edital(exigencias),
            "desatualizada_em": None,
            "documentos_lidos": len(extraidos),
            "documentos_disponiveis": sum(not d.sem_documento_util for d in documentos.linhas),
            "criada_em": agora,
        }
        atualizar: dict[str, Any] = {
            k: v for k, v in valores.items() if k not in ("fonte", "id_na_fonte", "modelo")
        }
        # Reanálise na mesma versão sobrescreve a linha: o contador é o rastro dela.
        atualizar["execucoes"] = AnaliseEdital.execucoes + 1
        _gravar_numeracao(sessao, alvo, documentos.linhas)
        analise: AnaliseEdital = sessao.scalars(
            insert(AnaliseEdital)
            .values(**valores)
            .on_conflict_do_update(constraint="uq_analise_edital", set_=atualizar)
            .returning(AnaliseEdital),
            execution_options={"populate_existing": True},
        ).one()
        sessao.commit()
    except Exception:
        sessao.rollback()
        raise
    logger.info(
        "analise_concluida",
        extra={
            "fonte": alvo.fonte,
            "id_na_fonte": alvo.id_na_fonte,
            "modelo": dep.modelo,
            "veredito": comparacao.veredito,
            "incompleta": incompleta,
            # A minuta do contrato falhou ou foi cortada: não muda o veredito, só a ficha.
            "ficha_incompleta": ficha_incompleta,
            "trechos": trechos,
            "custo_usd": str(custo_usd),
        },
    )
    return analise


def pagina_no_documento(
    documentos: list[DocumentoEdital], pagina: int | None
) -> tuple[DocumentoEdital, int] | None:
    """A página do texto juntado → (documento, página dentro do PDF dele)."""
    if pagina is None:
        return None
    for documento in documentos:
        inicio, total = documento.pagina_inicial, documento.paginas
        if inicio is not None and total and inicio <= pagina < inicio + total:
            return documento, pagina - inicio + 1
    return None


def obter_analise(sessao: Session, fonte: str, id_na_fonte: str, modelo: str) -> AnaliseLida | None:
    """A análise mais nova do edital para o modelo, com os documentos."""
    analise = sessao.scalar(
        select(AnaliseEdital)
        .where(
            AnaliseEdital.fonte == fonte,
            AnaliseEdital.id_na_fonte == id_na_fonte,
            AnaliseEdital.modelo == modelo,
        )
        .order_by(AnaliseEdital.criada_em.desc(), AnaliseEdital.id.desc())
        .limit(1)
    )
    if analise is None:
        return None
    documentos = list(
        sessao.scalars(
            select(DocumentoEdital)
            .where(DocumentoEdital.fonte == fonte, DocumentoEdital.id_na_fonte == id_na_fonte)
            .order_by(DocumentoEdital.sequencial)
        )
    )
    return AnaliseLida(analise=analise, documentos=documentos)


class Recomparacao(NamedTuple):
    analises: int
    mudaram: int
    # Análises que não deu para recomparar (ficam como estavam).
    puladas: int


def recomparar(sessao: Session, perfil: Perfil, lote: int = 200) -> Recomparacao:
    """Refaz comparação e veredito de todas as análises com `perfil`, sem chamar a IA.

    As exigências extraídas ficam gravadas; só a comparação depende do perfil. Devolve
    (análises, quantas mudaram de veredito, quantas foram puladas). Commita a cada lote
    (transações curtas).

    A análise que não recompara (exigências gravadas num formato que o esquema de hoje recusa,
    por exemplo) é pulada: fica como estava, conta em `puladas` e sai no log só com o id e o
    tipo do erro (a mensagem traria texto do edital). Uma análise ruim não impede as outras.
    """
    ids = list(sessao.scalars(select(AnaliseEdital.id).order_by(AnaliseEdital.id)))
    sessao.commit()
    mudaram = puladas = 0
    for inicio in range(0, len(ids), lote):
        analises = sessao.scalars(
            select(AnaliseEdital).where(AnaliseEdital.id.in_(ids[inicio : inicio + lote]))
        ).all()
        for analise in analises:
            try:
                exigencias = Exigencias.model_validate(analise.exigencias)
                comparacao = comparar(exigencias, perfil, analise.incompleta)
            except Exception as erro:
                puladas += 1
                logger.warning(
                    "recomparacao_pulada",
                    extra={"analise_id": analise.id, "erro": type(erro).__name__},
                )
                continue
            if comparacao.veredito != analise.veredito:
                mudaram += 1
            analise.veredito = comparacao.veredito
            analise.comparacao = comparacao.model_dump(mode="json")
        sessao.commit()
    return Recomparacao(len(ids), mudaram, puladas)


def analises_recentes(
    sessao: Session, modelo: str, n: int, versao: str | None = None
) -> list[AnaliseEdital]:
    """As `n` análises mais novas do modelo (uma por edital; só da `versao`, se dada)."""
    consulta = select(AnaliseEdital).where(AnaliseEdital.modelo == modelo)
    if versao is not None:
        consulta = consulta.where(AnaliseEdital.versao_prompt == versao)
    consulta = consulta.order_by(AnaliseEdital.criada_em.desc(), AnaliseEdital.id.desc())
    vistos: set[tuple[str, str]] = set()
    saida: list[AnaliseEdital] = []
    for analise in sessao.scalars(consulta.limit(n * 5)):
        chave = (analise.fonte, analise.id_na_fonte)
        if chave in vistos:
            continue
        vistos.add(chave)
        saida.append(analise)
        if len(saida) >= n:
            break
    return saida
