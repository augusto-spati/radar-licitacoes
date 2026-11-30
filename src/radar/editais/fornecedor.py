"""Quem é o fornecedor vencedor: pessoa física (que não se mostra) ou empresa, e a chave dele.

Regras (LGPD e agrupamento; decisões em `docs/etapas/07-historico.md`, dossiê):
- Pessoa física: `tipoPessoa` PF; documento com 11 dígitos; ou documento mascarado/ausente
  (nem 11 nem 14 dígitos) com CPF no nome ou nome sem marca de empresa (LTDA, ENGENHARIA...).
  Pessoa física aparece como "Pessoa física", sem nome nem CPF.
- Empresa com CNPJ (14 dígitos) e CPF no nome é MEI (a razão social do MEI é nome + CPF): o
  CPF sai do nome exibido.
- Chave: o CNPJ raiz (8 primeiros dígitos: matriz e filiais juntas); sem CNPJ, o nome
  normalizado (sem acento, caixa, pontuação e sufixos LTDA/EIRELI/ME/EPP/S.A.).
"""

import re
import unicodedata

PESSOA_FISICA = "Pessoa física"

# 11 dígitos de CPF, juntos ou separados por ponto, hífen, barra ou espaço entre os grupos, que
# não fazem parte de um número maior (um CNPJ).
_SEP = r"[\s./-]?"
_CPF = re.compile(
    rf"(?<!\d)(?<!\d[\s./-])\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{2}}(?![\s./-]?\d)"
)

_SUFIXOS = {"LTDA", "LIMITADA", "EIRELI", "ME", "EPP", "SA", "MEI", "SS"}
_MARCAS_EMPRESA = re.compile(
    r"\b(LTDA|LIMITADA|EIRELI|EPP|ME|MEI|CIA|COMPANHIA|CONSORCIO|COOPERATIVA|"
    r"ASSOCIACAO|INSTITUTO|FUNDACAO|EMPRESA|GRUPO|ENGENHARIA|CONSTRUTORA|CONSTRUCOES|"
    r"CONSTRUCAO|SERVICOS|COMERCIO|COMERCIAL|INDUSTRIA|SANEAMENTO|OBRAS|EMPREENDIMENTOS|"
    r"TECNOLOGIA|AMBIENTAL|PROJETOS|SOLUCOES|DISTRIBUIDORA|HIDRAULICA|TERRAPLENAGEM|"
    r"PAVIMENTACAO|INCORPORADORA|SISTEMAS|LOCACAO|TRANSPORTES|ELETRICA|MINERACAO|"
    r"PARTICIPACOES|HOLDING|INTERNATIONAL|INC|CORP|LLC|GMBH)\b"
)


def digitos(texto: object) -> str:
    return "".join(c for c in str(texto or "") if c.isdigit())


def _maiusculo_sem_acento(texto: str) -> str:
    base = unicodedata.normalize("NFD", texto)
    return "".join(c for c in base if not unicodedata.combining(c)).upper()


def tem_cpf(nome: str | None) -> bool:
    return bool(nome) and _CPF.search(str(nome)) is not None


def sem_cpf(nome: str) -> str:
    """O nome sem o CPF ("FULANO 123.456.789-09" → "FULANO"), sem separador sobrando."""
    limpo = _CPF.sub(" ", nome)
    limpo = re.sub(r"\s+", " ", limpo).strip(" -–—,.;:/")
    return limpo or nome.strip()


def tem_marca_de_empresa(nome: str | None) -> bool:
    maiusculo = _maiusculo_sem_acento(str(nome or ""))
    if re.search(r"\bS\s*[./]\s*A\b", maiusculo):  # S/A, S.A. (e não o sobrenome Sá)
        return True
    texto = re.sub(r"[^A-Z0-9]+", " ", maiusculo)
    return _MARCAS_EMPRESA.search(texto) is not None


def eh_pessoa_fisica(ni: object, nome: str | None, tipo: object = None) -> bool:
    tipo_texto = str(tipo or "").strip().upper()
    if tipo_texto == "PF":
        return True
    documento = digitos(ni)
    if len(documento) == 11:
        return True
    if len(documento) == 14:
        return False
    # Mascarado ("***.456.789-**") ou ausente: o nome decide.
    if tem_cpf(nome):
        return True
    return tipo_texto != "PJ" and not tem_marca_de_empresa(nome)


def cnpj(ni: object) -> str | None:
    documento = digitos(ni)
    return documento if len(documento) == 14 else None


def nome_exibido(ni: object, nome: str | None, tipo: object = None) -> str | None:
    """O nome que pode sair na tela: "Pessoa física" para PF; o do MEI sem o CPF."""
    if nome is None:
        return None
    if nome == PESSOA_FISICA or eh_pessoa_fisica(ni, nome, tipo):
        return PESSOA_FISICA
    return sem_cpf(nome)


def nome_normalizado(nome: str) -> str:
    """ "Alfa Saneamento Ltda." → "ALFA SANEAMENTO"; sem acento, pontuação e sufixo societário."""
    texto = _maiusculo_sem_acento(sem_cpf(nome))
    texto = re.sub(r"\bS\s*/\s*A\b|\bS\s*\.\s*A\b\.?", " SA ", texto)
    palavras = re.sub(r"[^A-Z0-9]+", " ", texto).split()
    while palavras and palavras[-1] in _SUFIXOS:
        palavras.pop()
    return " ".join(palavras)


def chave_fornecedor(ni: object, nome: str) -> tuple[str, str]:
    """("raiz", 8 dígitos) com CNPJ; senão ("nome", nome normalizado)."""
    documento = cnpj(ni)
    if documento is not None:
        return ("raiz", documento[:8])
    return ("nome", nome_normalizado(nome))
