"""Documentos e nomes de pessoa física em texto de diário oficial (LGPD, Querido Diário).

Regra do coletor de diários: nada de texto livre do diário é gravado nem mostrado; só campos
estruturados e o objeto, recortado da cláusula "Objeto:" e conferido aqui. Esta máscara é
mais larga que a dos evals (`radar.analise.evals`, que fica como estava) e que a do dossiê
(`radar.editais.fornecedor`): o texto do diário vem de PDF e OCR, com o CPF em qualquer grafia,
e qualquer sequência que pareça documento é tratada como documento.

- `mascarar_documentos`: troca CPF e RG por máscara (idempotente).
- `tem_documento`: o texto, mesmo depois da máscara, ainda mostra documento ou máscara.
- `tem_nome_de_pessoa`: duas ou mais palavras capitalizadas seguidas sem nenhum termo de
  empresa, órgão, lugar ou de contratação (um nome próprio de gente, provavelmente).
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


# Palavras que tiram a cara de nome de gente de uma sequência capitalizada: empresa, órgão,
# lugar e o vocabulário de contratação e saneamento.
_VOCABULARIO = frozenset(
    _sem_acento(
        """
        ltda limitada eireli epp me mei cia companhia consorcio cooperativa associacao instituto
        fundacao empresa empresas grupo engenharia construtora construcoes construcao servico
        servicos comercio comercial industria saneamento obra obras empreendimentos tecnologia
        ambiental projetos projeto solucoes distribuidora hidraulica terraplenagem pavimentacao
        sistemas sistema locacao transportes eletrica sa
        saae semae daae daev dae sabesp sanepar copasa compesa caesb sanasa prefeitura municipio
        municipal camara secretaria departamento autonomo autarquia governo estado estadual
        federal uniao superintendencia diretoria divisao setor unidade fundo
        rua avenida av estrada rodovia bairro bairros jardim vila parque distrito residencial
        centro conjunto loteamento lote quadra praca travessa alameda zona rural urbana regiao
        execucao contratacao especializada prestacao fornecimento aquisicao manutencao
        implantacao instalacao substituicao ampliacao reforma construcao recuperacao
        elaboracao operacao leitura entrega ligacao ligacoes religacao corte rede redes agua
        aguas esgoto esgotos esgotamento sanitario sanitaria adutora adutoras tubulacao
        tubulacoes hidrometro hidrometros medidores macromedicao pitometria vazamento
        vazamentos perdas setorizacao estacao elevatoria tratamento reservatorio reservatorios
        poco pocos captacao abastecimento distribuicao coleta material materiais equipamento
        equipamentos pecas registro precos ata contrato pregao concorrencia tomada dispensa
        lote item itens edital objeto plano programa consultoria cadastro contas
        eletronico eletronica presencial publico publica tratada bruta potavel implementacao
        nova novo para com sem por pelo pela pelos pelas no na nos nas em ao aos sob entre
        conforme todos todas diversos diversas geral gerais
        """
    ).split()
)
_CONECTORES = frozenset("de da do das dos e del di du a o".split())
_PALAVRA = re.compile(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’-]*|\S")


def tem_nome_de_pessoa(texto: str) -> bool:
    """Há 2+ palavras capitalizadas seguidas (com "de", "da"... no meio) fora do vocabulário
    de empresa, órgão, lugar e contratação? Ex.: "JOÃO DA SILVA", "Maria Souza"."""
    seguidas = 0
    for token in _PALAVRA.findall(texto):
        palavra = _sem_acento(token).lower()
        if palavra in _CONECTORES:
            continue
        maiuscula = token[:1].isupper() and token[:1].isalpha()
        if maiuscula and len(palavra) >= 2 and palavra not in _VOCABULARIO:
            seguidas += 1
            if seguidas >= 2:
                return True
        else:
            seguidas = 0
    return False
