"""Documentos de pessoa física em texto de diário oficial (LGPD, Querido Diário).

Regra do coletor de diários: nada de texto livre do diário é gravado nem mostrado, nem o
objeto; só campos estruturados. Estas funções decidem quando um ato cita pessoa física (e
então não é gravado). Esta máscara é mais larga que a dos evals (`radar.analise.evals`, que
fica como estava) e que a do dossiê (`radar.editais.fornecedor`): o texto do diário vem
de PDF e OCR, com o CPF em qualquer grafia, e qualquer sequência que pareça documento é
tratada como documento.

- `mascarar_documentos`: troca CPF e RG por máscara (idempotente).
- `tem_documento`: o texto, mesmo depois da máscara, ainda mostra documento ou máscara.
- `tem_marca_de_empresa`: as marcas de empresa do dossiê (LTDA, ENGENHARIA...).
"""

import re
import unicodedata

CPF_MASCARADO = "***.***.***-**"
RG_MASCARADO = "**.***.***-*"

# Separador entre os grupos do CPF: ponto, barra, hífen, meia-risca ou travessão, com até dois
# espaços (ou quebra de linha) em volta: "123.456.789 - 01", "123.456.789–01",
# "123 . 456 . 789 - 01" (OCR), "123.456.\n789-01".
_SEP = r"\s{0,2}[./\-–—]?\s{0,2}"
CPF = re.compile(
    rf"(?<!\d)(?<!\d[\s./\-–—])\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{2}}"
    rf"(?!\s{{0,2}}[./\-–—]?\s{{0,2}}\d)"
)
# "CPF ... <11 dígitos com qualquer separador>": até 25 caracteres sem dígito entre a palavra e
# o número, e o número com exatamente 11 dígitos.
_CPF_ROTULADO = re.compile(
    r"(\bC\.?\s?P\.?\s?F\.?(?:\s*/\s*MF)?[^\d\n]{0,25})([\d\s./\-–—]{11,26})", re.IGNORECASE
)
# Assinatura digital ICP-Brasil: "NOME DO SIGNATARIO:00000000000".
_CPF_ASSINATURA = re.compile(r"(?<=[A-Za-zÀ-ÿ]):\s?\d{11}(?!\d)")
# RG formatado (00.000.000-0, com espaço ou meia-risca no dígito) ou rotulado: "RG", "R.G.",
# "Carteira de Identidade", "identidade", "C.I.".
_RG_FORMATADO = re.compile(r"(?<![\d./])\d{1,2}\.\d{3}\.\d{3}\s?[-–—]\s?[\dXx](?![\d/-]|\.\d)")
_RG_ROTULADO = re.compile(
    r"(\b(?:RG|R\.\s?G\.|carteira de identidade|identidade|C\.\s?I\.)[^\d\n]{0,15})"
    r"\d[\d.\s]{4,14}\d(?:\s?[-–—]\s?[\dXx])?(?![\d])",
    re.IGNORECASE,
)
_MASCARA = re.compile(r"\*{2,}")
_ROTULO_DOCUMENTO = re.compile(
    r"\b(?:C\.?\s?P\.?\s?F|RG|R\.\s?G\.|carteira de identidade|identidade|C\.\s?I\.)\b"
    r"[^\n]{0,25}\d",
    re.IGNORECASE,
)


def _mascarar_rotulado(m: re.Match[str]) -> str:
    numero = m.group(2)
    digitos = re.sub(r"\D", "", numero)
    if len(digitos) != 11:
        return m.group(0)
    sobra = numero[len(numero.rstrip()) :]
    return m.group(1) + CPF_MASCARADO + sobra


def mascarar_documentos(texto: str) -> str:
    """Troca CPF (qualquer grafia: pontuação, espaço, meia-risca, barra, quebra de linha) e RG
    (inclusive "Carteira de Identidade") por máscara. Idempotente."""
    texto = _CPF_ASSINATURA.sub(":" + "*" * 11, texto)
    texto = _CPF_ROTULADO.sub(_mascarar_rotulado, texto)
    texto = CPF.sub(CPF_MASCARADO, texto)
    texto = _RG_FORMATADO.sub(RG_MASCARADO, texto)
    return _RG_ROTULADO.sub(lambda m: m.group(1) + RG_MASCARADO, texto)


def tem_documento(texto: str) -> bool:
    """O texto mostra documento de pessoa: máscara, CPF, RG ou rótulo de documento com número."""
    return bool(
        _MASCARA.search(texto)
        or CPF.search(texto)
        or _CPF_ROTULADO.search(texto)
        or _RG_FORMATADO.search(texto)
        or _ROTULO_DOCUMENTO.search(texto)
    )


def _sem_acento(texto: str) -> str:
    base = unicodedata.normalize("NFD", texto)
    return "".join(c for c in base if not unicodedata.combining(c))


# Marcas de empresa: as do dossiê (`radar.editais.fornecedor`, que `comum` não importa).
_MARCAS_EMPRESA = re.compile(
    r"\b(LTDA|LIMITADA|EIRELI|EPP|ME|MEI|CIA|COMPANHIA|CONSORCIO|COOPERATIVA|"
    r"ASSOCIACAO|INSTITUTO|FUNDACAO|EMPRESA|GRUPO|ENGENHARIA|CONSTRUTORA|CONSTRUCOES|"
    r"CONSTRUCAO|SERVICOS|COMERCIO|COMERCIAL|INDUSTRIA|SANEAMENTO|OBRAS|EMPREENDIMENTOS|"
    r"TECNOLOGIA|AMBIENTAL|PROJETOS|SOLUCOES|DISTRIBUIDORA|HIDRAULICA|TERRAPLENAGEM|"
    r"PAVIMENTACAO|INCORPORADORA|SISTEMAS|LOCACAO|TRANSPORTES|ELETRICA|MINERACAO|"
    r"PARTICIPACOES|HOLDING|INTERNATIONAL|INC|CORP|LLC|GMBH)\b"
)


def tem_marca_de_empresa(nome: str | None) -> bool:
    maiusculo = _sem_acento(str(nome or "")).upper()
    if re.search(r"\bS\s*[./]\s*A\b", maiusculo):  # S/A, S.A. (e não o sobrenome Sá)
        return True
    return _MARCAS_EMPRESA.search(re.sub(r"[^A-Z0-9]+", " ", maiusculo)) is not None
