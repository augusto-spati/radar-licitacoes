"""ZIP de documentos de edital (Compesa e Sanepar): escolha por nome e leitura com limites.

Escolha, na ordem: edital, termos de referência e documentos de habilitação (a Sanepar põe
capital e patrimônio mínimos numa "Resolução de Habilitação Econômico-Financeira"); PDF ou
.docx; até 3 no total. Depois deles, uma vaga a mais só para a minuta do contrato (penalidades,
medição, pagamento e reajuste moram lá). Planilhas, declarações, projetos e ZIP/RAR aninhados
ficam de fora.
"""

import io
import re
import zipfile
from dataclasses import dataclass

from radar.analise.arquivos_pncp import MAX_DOCUMENTOS, MAX_MINUTAS, ErroArquivos, GrandeDemais
from radar.analise.normalizacao import sem_acento

LIMITE_ENTRADA = 30_000_000  # descompactado, por documento escolhido
MAX_ENTRADAS = 5000

_EXTENSOES = (".pdf", ".docx")
_EDITAL = re.compile(r"(^|[^a-z])edita(l)?([^a-z]|$)")
_TERMO_REFERENCIA = re.compile(r"termo[\W_]*(de[\W_]*)?ref|(^|[\W_])tr([\W_]|$)")
_TR_FORA = re.compile(r"seguranca|projeto|proj[\W_]*executivo")
_HABILITACAO = re.compile(r"habilita|qualificacao[\W_]*(economic|tecnic)")
_HABILITACAO_FORA = re.compile(r"declara|modelo|carta")
# "Anexo VII - Minuta do Contrato", "MINUTA-CONTRATUAL"; minuta de ata, de proposta, de
# declaração ou de carta não.
_MINUTA_CONTRATO = re.compile(r"minuta[\W_]*(d[eo][\W_]*)?(instrumento[\W_]*)?contrat")
# Edital publicado com o nome da modalidade e o número ("Pregão Eletrônico nº 034.2026 ...",
# "Concorrência 03-2026"), sem dizer "edital"; planilha, planta e projeto ficam fora.
_MODALIDADE = re.compile(
    r"(pregao|concorrencia|tomada[\W_]*de[\W_]*precos?|dispensa|chamamento)[\W_]*"
    r"(eletronic[oa][\W_]*|presencial[\W_]*|publica[\W_]*)?(n[o\W_]*)?\d"
)
_MODALIDADE_FORA = re.compile(r"planilha|plan[\W_]|folha|projeto|planta|memorial|orcament")
_LIXO = re.compile(r"(^|/)(~\$|thumbs\.db$|__macosx/)")


@dataclass(frozen=True)
class Escolhido:
    nome: str  # o nome da entrada como o zipfile o lê (chave para ler)
    tipo: str


def base_do_nome(nome: str) -> str:
    return nome.rsplit("/", 1)[-1]


def legivel(nome: str) -> str:
    """Nome de entrada de ZIP sem a marca de UTF-8: o zipfile o lê em cp437. ZIP do Windows
    (o da LC 168/2026 da Compesa) grava mesmo na página OEM e já sai certo; quem grava UTF-8
    sem a marca sai embaralhado e volta pelos bytes."""
    try:
        return nome.encode("cp437").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return nome


def _eh_minuta(base: str) -> bool:
    """Minuta do contrato pelo nome. "Edital e Minuta do Contrato.pdf" é o edital (com a
    minuta anexa): "edital" antes de "minuta" no nome ganha."""
    minuta = _MINUTA_CONTRATO.search(base)
    if minuta is None:
        return False
    edital = _EDITAL.search(base)
    return edital is None or base.startswith("anexo") or edital.start() > minuta.start()


def escolher_no_pacote(
    nomes: list[str], limite: int = MAX_DOCUMENTOS, minuta_sozinha: bool = False
) -> list[Escolhido]:
    """Editais (pelo nome, depois pela modalidade e número), termos de referência, habilitação.

    PDF ou .docx; até `limite`. A minuta do contrato entra depois, numa vaga própria
    (`MAX_MINUTAS`), sem tirar o lugar de nenhum deles, e só acompanhada: pacote que só tem a
    minuta não tem documento de edital (devolve vazio, e quem chama espera o edital ou procura
    em outro lugar), salvo com `minuta_sozinha` (o documento pedido é a própria minuta).
    """
    editais: list[Escolhido] = []
    pela_modalidade: list[Escolhido] = []
    termos: list[Escolhido] = []
    habilitacao: list[Escolhido] = []
    minutas: list[Escolhido] = []
    for nome in sorted(nomes):
        if nome.endswith("/") or _LIXO.search(nome.lower()):
            continue
        base = sem_acento(base_do_nome(legivel(nome)))
        if not base.endswith(_EXTENSOES):
            continue
        if _eh_minuta(base):
            minutas.append(Escolhido(nome, "Minuta do contrato"))
        elif _EDITAL.search(base) and not base.startswith("anexo"):
            editais.append(Escolhido(nome, "Edital"))
        elif _MODALIDADE.search(base) and not _MODALIDADE_FORA.search(base):
            pela_modalidade.append(Escolhido(nome, "Edital"))
        elif _TERMO_REFERENCIA.search(base) and not _TR_FORA.search(base):
            termos.append(Escolhido(nome, "Termo de referência"))
        elif _HABILITACAO.search(base) and not _HABILITACAO_FORA.search(base):
            habilitacao.append(Escolhido(nome, "Habilitação"))
    principais = (editais + pela_modalidade + termos + habilitacao)[:limite]
    if not principais and not minuta_sozinha:
        return []
    return principais + minutas[:MAX_MINUTAS]


def ler_pacote(dados: bytes) -> zipfile.ZipFile | None:
    """O ZIP, ou None se os bytes não são ZIP. Mais de MAX_ENTRADAS arquivos → ErroArquivos."""
    try:
        pacote = zipfile.ZipFile(io.BytesIO(dados))
    except zipfile.BadZipFile:
        return None
    if len(pacote.infolist()) > MAX_ENTRADAS:
        raise ErroArquivos(f"pacote com mais de {MAX_ENTRADAS} arquivos")
    return pacote


def ler_entrada(pacote: zipfile.ZipFile, nome: str) -> bytes:
    """Bytes de uma entrada, com limite de tamanho descompactado (declarado e real)."""
    info = pacote.getinfo(nome)
    if info.file_size > LIMITE_ENTRADA:
        raise GrandeDemais(f"{base_do_nome(nome)}: {info.file_size} bytes descompactados")
    with pacote.open(info) as arquivo:
        dados = arquivo.read(LIMITE_ENTRADA + 1)
    if len(dados) > LIMITE_ENTRADA:  # tamanho declarado mentiroso
        raise GrandeDemais(f"{base_do_nome(nome)}: mais de {LIMITE_ENTRADA} bytes descompactados")
    return dados
