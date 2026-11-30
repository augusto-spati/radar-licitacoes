"""Divisão do texto em trechos com marcadores de página e 1 página de sobreposição; e a
limpeza do cabeçalho e do rodapé repetidos de cada documento."""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

CARACTERES_POR_TRECHO = 60_000
# Quanto do texto anterior ao trecho fica em `Trecho.antes`: folga sobre a maior janela das
# guardas do atestado (`normalizacao.JANELA_LONGA`, 20 mil caracteres já dobrados).
CONTEXTO_ANTERIOR = 40_000


@dataclass(frozen=True)
class Trecho:
    texto: str
    pagina_inicial: int
    pagina_final: int
    # O texto real que vem antes do trecho (as unidades anteriores, inclusive as partes
    # anteriores de uma página maior que o trecho), até `CONTEXTO_ANTERIOR` caracteres. Só
    # para a janela das guardas do atestado na ancoragem: nunca vai ao modelo.
    antes: str = field(default="", compare=False, repr=False)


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


def _antes(unidades: list[tuple[int, str]], inicio: int) -> str:
    """As unidades antes de `inicio`, de trás para a frente, até `CONTEXTO_ANTERIOR`."""
    partes: list[str] = []
    tamanho = 0
    for _, texto in reversed(unidades[:inicio]):
        partes.append(texto)
        tamanho += len(texto) + 1
        if tamanho >= CONTEXTO_ANTERIOR:
            break
    return "\n".join(reversed(partes))[-CONTEXTO_ANTERIOR:]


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
                antes=_antes(unidades, inicio),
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
# pelo modelo (sem o rodapé) não ancorava. A limpeza é conservadora: tirar conteúdo esconde a
# exigência do modelo sem deixar rastro ("apto" por omissão), e deixar um cabeçalho só custa
# uma âncora que não atravessa a página.
LINHAS_DE_BORDA = 6
MINIMO_DE_PAGINAS = 3
FRACAO_DAS_PAGINAS = 0.6
MAXIMO_DA_LINHA = 120
_DIGITO = re.compile(r"\d")
# Linha que é só numeração: "54", "12", "Página 3 de 67", "fls. 108".
_SO_NUMERACAO = re.compile(
    r"^(p[aá]gina|p[aá]g\.?|folha|fls?\.?)?\s*\d+[a-z]?(\s*(de|/)\s*\d+)?$", re.IGNORECASE
)
# Rodapé de assinatura digital: sai com qualquer tamanho (as linhas da Sanepar têm ~170).
_ASSINATURA = re.compile(
    r"assinatura (qualificada|avancada|digital|eletronica|simples)"
    r"|assinado (digitalmente|eletronicamente)|autenticidade deste documento|validardocumento"
    r"|inserido ao (protocolo|documento)|demais assinaturas|^codigo: [0-9a-f]{16,}$"
)
# Cara de conteúdo: percentual, valor, quantidade com unidade ou palavra de exigência. Linha
# assim nunca sai, por mais que se repita (ficha por lote, quadro de atestados no alto do TR).
_CONTEUDO = re.compile(
    r"%|r\$|\d\s*(m|km|m2|m3|m²|m³|un|und|cv|kva|kw|l/s|dias?|mes|meses|anos?|horas?)\b"
    r"|minim|maxim|exig|obrigat|atestad|patrimoni|capital|garantia|visita|vistoria|consorci"
    r"|subcontrat|vedad|proibid|prazo|valor|\blotes?\b|indice|liquidez|multa|penalidade"
)


def _plana(linha: str) -> str:
    sem = "".join(c for c in unicodedata.normalize("NFKD", linha) if not unicodedata.combining(c))
    return " ".join(sem.split()).casefold()


def _chave_da_linha(linha: str) -> str | None:
    """A chave de repetição da linha, ou None se ela nunca pode sair. Só a linha de numeração
    (página, folha) é comparada sem os números; a assinatura digital sai com qualquer tamanho;
    as outras, só curtas (até `MAXIMO_DA_LINHA`) e sem cara de conteúdo."""
    plana = _plana(linha)
    if _SO_NUMERACAO.match(plana):
        return _DIGITO.sub("#", plana)
    if _ASSINATURA.search(plana):
        return plana
    if len(plana) > MAXIMO_DA_LINHA or _CONTEUDO.search(plana):
        return None
    return plana


def _bordas(linhas: list[str]) -> list[tuple[str, int]]:
    """(zona, índice) das linhas de borda: `alto` (as primeiras não vazias) e `pe` (as últimas)."""
    cheias = [i for i, linha in enumerate(linhas) if linha.strip()]
    return [("alto", i) for i in cheias[:LINHAS_DE_BORDA]] + [
        ("pe", i) for i in cheias[-LINHAS_DE_BORDA:]
    ]


def sem_cabecalho_e_rodape(paginas: list[str]) -> list[str]:
    """As páginas de UM documento sem o cabeçalho e o rodapé repetidos.

    Sai a linha de borda (uma das `LINHAS_DE_BORDA` primeiras ou últimas não vazias) que se
    repete na MESMA borda de pelo menos `FRACAO_DAS_PAGINAS` das páginas (e de
    `MINIMO_DE_PAGINAS`), e que pode sair (`_chave_da_linha`): numeração, assinatura digital ou
    linha curta sem cara de conteúdo. A quantidade de páginas não muda (a numeração é a do
    PDF); documento com menos de `MINIMO_DE_PAGINAS` páginas volta como veio.
    """
    if len(paginas) < MINIMO_DE_PAGINAS:
        return paginas
    por_pagina = [pagina.split("\n") for pagina in paginas]
    contagem: Counter[tuple[str, str]] = Counter()
    for linhas in por_pagina:
        da_pagina = {
            (zona, chave)
            for zona, i in _bordas(linhas)
            if (chave := _chave_da_linha(linhas[i])) is not None
        }
        contagem.update(da_pagina)
    minimo = max(MINIMO_DE_PAGINAS, math.ceil(len(paginas) * FRACAO_DAS_PAGINAS))
    repetidas = {par for par, vezes in contagem.items() if vezes >= minimo}
    if not repetidas:
        return paginas
    limpas: list[str] = []
    for linhas in por_pagina:
        fora = {i for zona, i in _bordas(linhas) if (zona, _chave_da_linha(linhas[i])) in repetidas}
        limpas.append("\n".join(linha for i, linha in enumerate(linhas) if i not in fora))
    return limpas
