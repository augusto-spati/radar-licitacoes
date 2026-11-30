"""Divisão do texto em trechos com marcadores de página e 1 página de sobreposição; e a
limpeza do cabeçalho e do rodapé repetidos de cada documento."""

import math
import re
from collections import Counter
from dataclasses import dataclass

CARACTERES_POR_TRECHO = 60_000


@dataclass(frozen=True)
class Trecho:
    texto: str
    pagina_inicial: int
    pagina_final: int


def _marcador(pagina: int) -> str:
    return f"[[pagina {pagina}]]\n"


def _unidades(paginas: list[str], caracteres: int) -> list[tuple[int, str]]:
    """Cada página com seu marcador; página maior que o limite vira pedaços, cada um marcado."""
    unidades: list[tuple[int, str]] = []
    for numero, texto in enumerate(paginas, start=1):
        marcador = _marcador(numero)
        if len(marcador) + len(texto) <= caracteres:
            unidades.append((numero, marcador + texto))
            continue
        tamanho = max(1, caracteres - len(marcador))
        for inicio in range(0, len(texto), tamanho):
            unidades.append((numero, marcador + texto[inicio : inicio + tamanho]))
    return unidades


def dividir(paginas: list[str], caracteres: int = CARACTERES_POR_TRECHO) -> list[Trecho]:
    """Trechos de até `caracteres`, cortados em fim de página, com 1 página de sobreposição.

    O trecho seguinte começa na última página do anterior (a junção absorve o achado repetido).
    """
    unidades = _unidades(paginas, caracteres)
    trechos: list[Trecho] = []
    inicio = 0
    sobreposto = False  # `inicio` é a última unidade do trecho anterior
    while inicio < len(unidades):
        fim = inicio
        tamanho = len(unidades[inicio][1])
        while fim + 1 < len(unidades) and tamanho + 1 + len(unidades[fim + 1][1]) <= caracteres:
            fim += 1
            tamanho += 1 + len(unidades[fim][1])
        if sobreposto and fim == inicio:
            # Só caberia a unidade já enviada inteira no trecho anterior: não repete.
            inicio, sobreposto = inicio + 1, False
            continue
        janela = unidades[inicio : fim + 1]
        trechos.append(
            Trecho(
                texto="\n".join(texto for _, texto in janela),
                pagina_inicial=janela[0][0],
                pagina_final=janela[-1][0],
            )
        )
        if fim == len(unidades) - 1:
            break
        inicio, sobreposto = (fim, True) if fim > inicio else (fim + 1, False)
    return trechos


# --- Cabeçalho e rodapé repetidos ----------------------------------------------------------
# Os PDFs da Sanepar trazem, em toda página, o título do edital no alto e três linhas de
# assinatura digital embaixo ("Assinatura Qualificada realizada por: ... código: 6121ad...").
# Eles caem no meio de qualquer frase que atravessa a quebra de página, e a exigência citada
# pelo modelo (sem o rodapé) não ancorava. Sai o que se repete nas bordas das páginas de um
# mesmo documento; o miolo nunca é tocado.
LINHAS_DE_BORDA = 6
MINIMO_DE_PAGINAS = 3
FRACAO_DAS_PAGINAS = 0.3
_DIGITO = re.compile(r"\d")
# Linha que é só numeração: "54", "12", "Página 3 de 67", "fls. 108".
_SO_NUMERACAO = re.compile(
    r"^(p[aá]gina|p[aá]g\.?|folha|fls?\.?)?\s*\d+[a-z]?(\s*(de|/)\s*\d+)?$", re.IGNORECASE
)


def _chave_da_linha(linha: str) -> str:
    """A linha sem diferença de espaço nem de caixa. Só a linha de numeração (página, folha)
    perde os números: linha de conteúdo que muda só no número ("Item 12 ... R$ 1.234,00") é
    outra linha e fica."""
    plana = " ".join(linha.split()).casefold()
    return _DIGITO.sub("#", plana) if _SO_NUMERACAO.match(plana) else plana


def _bordas(linhas: list[str]) -> set[int]:
    cheias = [i for i, linha in enumerate(linhas) if linha.strip()]
    return set(cheias[:LINHAS_DE_BORDA]) | set(cheias[-LINHAS_DE_BORDA:])


def sem_cabecalho_e_rodape(paginas: list[str]) -> list[str]:
    """As páginas de UM documento sem as linhas de borda que se repetem.

    Linha de borda: uma das `LINHAS_DE_BORDA` primeiras ou últimas linhas não vazias da página.
    Sai a que aparece (igual, a menos dos números) na borda de pelo menos `MINIMO_DE_PAGINAS`
    páginas e de `FRACAO_DAS_PAGINAS` do documento. A quantidade de páginas não muda (a
    numeração é a do PDF); documento com menos de `MINIMO_DE_PAGINAS` páginas volta como veio.
    """
    if len(paginas) < MINIMO_DE_PAGINAS:
        return paginas
    por_pagina = [pagina.split("\n") for pagina in paginas]
    contagem: Counter[str] = Counter()
    for linhas in por_pagina:
        contagem.update({_chave_da_linha(linhas[i]) for i in _bordas(linhas)})
    minimo = max(MINIMO_DE_PAGINAS, math.ceil(len(paginas) * FRACAO_DAS_PAGINAS))
    repetidas = {chave for chave, vezes in contagem.items() if vezes >= minimo}
    if not repetidas:
        return paginas
    limpas: list[str] = []
    for linhas in por_pagina:
        fora = {i for i in _bordas(linhas) if _chave_da_linha(linhas[i]) in repetidas}
        limpas.append("\n".join(linha for i, linha in enumerate(linhas) if i not in fora))
    return limpas
