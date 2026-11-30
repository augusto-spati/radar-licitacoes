"""Máscara de documentos de pessoa física (CPF e RG) em texto que sai do processo (LGPD).

Uma regra só para quem grava ou mostra texto de terceiros: os textos dos evals (repositório),
o nome do fornecedor pessoa física (dossiê) e os excertos dos diários oficiais (Querido
Diário). Os padrões vieram do PR #67 (evals e `editais.fornecedor`) e ficaram aqui para serem
o mesmo nos três lugares.
"""

import re

CPF_MASCARADO = "***.***.***-**"
RG_MASCARADO = "**.***.***-*"

# 11 dígitos de CPF, juntos ou separados por ponto, hífen, barra ou espaço entre os grupos, que
# não fazem parte de um número maior (um CNPJ).
_SEP = r"[\s./-]?"
CPF = re.compile(
    rf"(?<!\d)(?<!\d[\s./-])\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{2}}(?![\s./-]?\d)"
)
# "CPF ... 00000000000": até 25 caracteres sem dígito entre a palavra e o número, que pode vir
# com qualquer separador (o CPF genérico acima já pega a maioria; este pega o que sobrar).
_CPF_ROTULADO = re.compile(
    r"(\bCPF\b[^\d\n]{0,25})\d{3}[\s./-]?\d{3}[\s./-]?\d{3}[\s./-]?\d{2}(?!\d)", re.IGNORECASE
)
# Assinatura digital ICP-Brasil: "NOME DO SIGNATARIO:00000000000".
_CPF_ASSINATURA = re.compile(r"(?<=[A-Za-zÀ-ÿ]):\d{11}(?!\d)")
# RG formatado (00.000.000-0) ou rotulado ("RG nº 000000000", "RG: 4.123.456").
_RG_FORMATADO = re.compile(r"(?<![\d./])\d{1,2}\.\d{3}\.\d{3}-[\dXx](?![\d/-]|\.\d)")
_RG_ROTULADO = re.compile(r"(\b(?:RG|R\.G\.)[^\d\n]{0,15})\d[\d.]{4,}(?:-[\dXx])?(?![\d])")


def mascarar_documentos(texto: str) -> str:
    """Troca CPF (em qualquer grafia: com ou sem pontuação, com espaço ou barra) e RG por
    máscara. Idempotente: a máscara não casa com nenhum padrão."""
    texto = _CPF_ASSINATURA.sub(":" + "*" * 11, texto)
    texto = _CPF_ROTULADO.sub(lambda m: m.group(1) + CPF_MASCARADO, texto)
    texto = CPF.sub(CPF_MASCARADO, texto)
    texto = _RG_FORMATADO.sub(RG_MASCARADO, texto)
    return _RG_ROTULADO.sub(lambda m: m.group(1) + RG_MASCARADO, texto)
