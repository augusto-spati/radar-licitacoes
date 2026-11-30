"""Hifenização de fim de linha do texto extraído do PDF, desfeita antes do modelo e da tela.

A extração devolve a palavra quebrada no fim da linha como "efe-\\ntuar" (U+FFFE do PDFium, ou o
hífen do pypdf). Esse texto ia assim para o modelo, que copiava "efe- tuar" no trecho, e para
o painel (SeMAE São Carlos, 30/11/2026). Só que no fim da linha também cai o hífen que é da
palavra: nos textos dos evals, quase todos são "econômico-\\nfinanceiro", "técnico-\\noperacional",
"seguro-\\ngarantia", "sexta-\\nfeira", "aplicar-\\nse".

Decisão para "E-\\nD" (letras dos dois lados, nada entre o hífen e a quebra):

1. D começa com maiúscula ("Físico-\\nFinanceiro", "CNDT-\\nCertidão", "Tietê-\\nJacaré"): o
   hífen fica.
2. Com o vocabulário do documento (`paginas_sem_hifenizacao`): "E-D" escrito numa linha só em
   outro lugar do documento, o hífen fica; "ED" escrito como palavra, junta.
3. Sem resposta do vocabulário, a regra local (`_hifen_da_palavra`): segunda parte "feira" ou
   "mail", primeira parte de uma letra ("e-\\nmail"), prefixo que pede hífen ("semi", "pós"),
   pronome depois do verbo ("aplica-se", "apresentá-lo", "dar-se-á") e primeiro elemento de
   composto ("econômico", "técnico", "físico", "seguro") ficam; o resto junta ("efe-\\ntuar",
   "executa-\\ndos", "tabe-\\nla").

O hífen que fica perde a quebra de linha ("econômico-financeiro"). O vocabulário é o do
documento inteiro, não o do pedaço enviado ao modelo: o mesmo trecho lido em dois pedaços (a
página de sobreposição) sai igual nos dois.

Hífen sem quebra logo depois ("pré-moldado", "e-mail", "R$ 10,00-") e item de lista ("\\n- item")
não mudam. "x- y" no meio da linha também não: nos textos dos evals é sempre hífen da palavra
com espaço do PDF ("econômico- financeiro", "incluir- se", "NF- e"), e juntar estragaria.
"""

import re
from collections.abc import Iterable

_QUEBRA_COM_HIFEN = re.compile(r"([^\W\d_]+)-[ \t]*\n\s*([^\W\d_]+)")
# Palavras com hífen escritas numa linha só, para o vocabulário.
_COMPOSTA = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)+")
_PALAVRA = re.compile(r"[^\W\d_]+")

_SEGUNDA_PARTE_COM_HIFEN = frozenset({"feira", "feiras", "mail", "mails"})
# Só os que não são começo de palavra comum quebrada na sílaba ("pró-prio", "auto-mático",
# "ex-terno" e "sub-meter" ficam de fora: o vocabulário do documento resolve esses).
_PREFIXOS_COM_HIFEN = frozenset({"semi", "pós", "vice", "recém", "além", "aquém"})
# Primeiro elemento de composto que não termina em "-ico".
_PRIMEIROS_ELEMENTOS = frozenset({"seguro", "sócio", "socio", "mão", "mao", "salário", "vale"})
_PRONOME_SE = frozenset({"se", "lhe", "lhes"})
_PRONOME_O = frozenset({"lo", "la", "los", "las"})
_MESOCLISE = frozenset({"á", "ão", "ia", "iam", "emos", "ei", "ás"})
_PRONOMES = _PRONOME_SE | _PRONOME_O | frozenset({"nos", "me", "te"})
_VOGAL_TONICA = frozenset("áéíóúâêô")


class Vocabulario:
    """As palavras do documento (minúsculas) e os pares "e-d" escritos numa linha só."""

    def __init__(self, textos: Iterable[str]) -> None:
        self.palavras: set[str] = set()
        self.pares: set[str] = set()
        for texto in textos:
            sem_quebras = _QUEBRA_COM_HIFEN.sub(" ", texto)
            self.palavras.update(p.casefold() for p in _PALAVRA.findall(sem_quebras))
            for composta in _COMPOSTA.findall(sem_quebras):
                partes = composta.casefold().split("-")
                self.pares.update(f"{a}-{b}" for a, b in zip(partes, partes[1:], strict=False))


def _hifen_da_palavra(esquerda: str, direita: str) -> bool:
    """Regra local: o hífen antes da quebra de linha é da palavra?"""
    e, d = esquerda.casefold(), direita.casefold()
    if d in _SEGUNDA_PARTE_COM_HIFEN or len(e) == 1 or e in _PREFIXOS_COM_HIFEN:
        return True
    if d in _MESOCLISE and e in _PRONOMES:
        return True  # "dar-se-\nÁ" e "far-se-\ná"
    if d in _PRONOME_SE:
        # "aplica-se", "fazem-se", "realizar-se", "dá-se"; "ba-se", "clas-se", "análi-se" e
        # "cri-se" são sílabas.
        return e[-1] in _VOGAL_TONICA or (len(e) >= 4 and e[-1] in "aemr")
    if d in _PRONOME_O:
        # "apresentá-lo", "fazê-la"; "tabe-la" e "esco-la" são sílabas.
        return e[-1] in _VOGAL_TONICA
    # Primeiro elemento de composto: "econômico-", "técnico-", "físico-", "seguro-"; a segunda
    # parte tem palavra inteira ("fornecedo-res" e "medido-res" são sílabas).
    return len(d) >= 4 and (e.endswith("ico") or e in _PRIMEIROS_ELEMENTOS)


def _hifen_fica(esquerda: str, direita: str, vocabulario: Vocabulario | None) -> bool:
    if not direita[0].islower():
        return True
    if vocabulario is not None:
        e, d = esquerda.casefold(), direita.casefold()
        if f"{e}-{d}" in vocabulario.pares:
            return True
        if e + d in vocabulario.palavras:
            return False
    return _hifen_da_palavra(esquerda, direita)


def sem_hifenizacao(texto: str, vocabulario: Vocabulario | None = None) -> str:
    """Desfaz a hifenização de fim de linha ("efe-\\ntuar" vira "efetuar"); o hífen da palavra
    fica, sem a quebra ("segunda-\\nfeira" vira "segunda-feira"). Sem `vocabulario`, só a regra
    local decide."""

    def trocar(casamento: re.Match[str]) -> str:
        esquerda, direita = casamento.group(1), casamento.group(2)
        hifen = "-" if _hifen_fica(esquerda, direita, vocabulario) else ""
        return f"{esquerda}{hifen}{direita}"

    return _QUEBRA_COM_HIFEN.sub(trocar, texto)


def tem_hifenizacao(texto: str) -> bool:
    return _QUEBRA_COM_HIFEN.search(texto) is not None


def paginas_sem_hifenizacao(paginas: list[str]) -> list[str]:
    """As páginas de um documento sem a hifenização de fim de linha, com o vocabulário do
    documento inteiro. A quantidade de páginas não muda."""
    if not any(tem_hifenizacao(p) for p in paginas):
        return paginas
    vocabulario = Vocabulario(paginas)
    return [sem_hifenizacao(p, vocabulario) for p in paginas]
