"""Leitura determinística da planilha orçamentária de um edital (texto do PDF, por página).

Uma linha da planilha vale quando tem uma unidade conhecida seguida da quantidade e termina
com 2 a 7 números em que `quantidade × unitário ≈ total` (tolerância de 0,3%). É a guarda
aritmética: linha que a própria conta não confirma não é gravada. Dos pares coerentes, o de
maior total é o preço com BDI; um unitário menor coerente (ou logo antes do com BDI, até 60%
abaixo) é o sem BDI; `%` na linha é o BDI dela.

Layouts medidos no spike (2026-11-27, `docs/superpowers/specs/2026-11-27-etapa-07b2-...`):
- código antes do item ("SINAPI-97132 4.4 ASSENTAMENTO ... m 2.142,00 23,02 28,59 61.239,78");
- código e fonte depois da descrição ("... fornec./assent. SINAPI 90701 m 33,00 90,52 ...");
- código, fonte e data-base da linha ("... HM07752 SABESP jul/26 M 2.866,62 284,07 ... 15,28% ...");
- memorial de cálculo entre a quantidade e os preços ("m³ 1487,20 Trecho linear 845m x ...").
Descrição quebrada em várias linhas: junta as linhas desde o último número de item ("4.4 ...",
"12" sozinho numa linha ou "1 67009 ACIONADOR ...", item inteiro seguido do código).
"""

import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation

from radar.precos.servicos import extrair_dn, normalizar_unidade, sem_acento

TOLERANCIA_RELATIVA = Decimal("0.003")
TOLERANCIA_ABSOLUTA = Decimal("0.05")
# BDI plausível de obra (fração): fora disso o "%" da linha é outra coisa ("Peso (%)" da
# curva ABC, encargos) e com ÷ sem − 1 é outro par (material e mão de obra, por exemplo).
BDI_MIN = Decimal("0.05")
BDI_MAX = Decimal("0.45")
MIN_NUMEROS = 2
MAX_NUMEROS = 7
MAX_LINHAS_DESCRICAO = 10

# Unidades vistas nas planilhas (sem acento, sem ponto nem espaço, como `normalizar_unidade`).
UNIDADES = frozenset(
    {
        "m", "m2", "m3", "ml", "mt", "mts", "metro", "metros", "km", "un", "und", "unid",
        "unidade", "ud", "u", "pc", "peca", "pca",
        "kg", "t", "ton", "h", "hr", "hh", "mes", "dia", "vb", "verba", "cj", "conj", "cjto",
        "jg", "l", "gl", "pt", "sc", "ha", "lig", "unmes", "un/mes", "unid/mes", "mxmes",
        "tkm", "txkm", "tonxkm", "m3xkm", "m3km", "kmxm3",
    }
)  # fmt: skip
_MESES = {
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
}  # fmt: skip
FONTES = (
    "sinapi", "sabesp", "cdhu", "sicro", "orse", "sbc", "fde", "cpos", "setop", "sudecap",
    "copasa", "siurb", "emop", "dnit", "der", "iopes", "agesul", "seinfra", "sanepar",
    "cotacao", "composicao", "cpu", "propria",
)  # fmt: skip

_NUMERO = re.compile(r"^(?:\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)$")
_ITEM = re.compile(r"^\d{1,3}(?:\.\d{1,3}){1,4}\.?$")
_INTEIRO_ITEM = re.compile(r"^\d{1,3}\.?$")
_SECAO = re.compile(r"^\s*(\d{1,2})(\.0)?\.?\s+(\D.*)$")
_FONTE_TOKEN = re.compile(r"^(" + "|".join(FONTES) + r")(?:[-/:](.*))?$")
_CODIGO = re.compile(
    r"^(?:\d{4,9}[a-z]?(?:/\d{1,3})?|[a-z]{1,3}-?\d{4,8}|\d{2}\.\d{2}\.\d{3}|cpu?-?\d{1,3}|"
    r"\d{2}\.\d{2}\.?\d{3}|cot-?\d{1,3})$"
)
_DATA_TOKEN = re.compile(r"^(jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)[a-z]*[-/.](\d{2,4})$")
_DATA_NUM = re.compile(r"^(\d{1,2})/(\d{4})$")
# Página de composição de preço unitário (CPU): insumo por hora não é serviço comparável.
_COMPOSICAO = re.compile(
    r"total da composi|^composic\w*\s+(?:descri|-)|composic\w* (?:de precos? )?unitari"
    r"|composic\w* de precos?|^cpu",
    re.MULTILINE,
)
_TOTAL = re.compile(r"^(?:sub-?\s?total|total)\b")
_CABECALHO_FONTE = re.compile(
    r"(" + "|".join(FONTES[:19]) + r")\W{0,14}?(?:ref\.?\s*)?"
    r"(?:(\d{1,2})/(\d{4})|(jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)[a-z]*\W{1,3}(\d{2,4}))"
)


@dataclass(frozen=True)
class LinhaPlanilha:
    """Uma linha de preço da planilha, já conferida pela conta."""

    item: str | None
    codigo: str | None
    fonte: str | None
    descricao: str
    unidade: str
    quantidade: Decimal
    preco_sem_bdi: Decimal | None
    preco_com_bdi: Decimal
    total: Decimal
    # Fração (0,2484); None quando a linha não diz.
    bdi: Decimal | None
    data_base: date | None
    # Título da seção da planilha em que a linha está ("EXECUÇÃO DE COLETOR DE ESGOTOS").
    secao: str | None
    pagina: int


def numero_br(texto: str) -> Decimal | None:
    """ "2.142,00" → 2142.00; "1487,20" → 1487.20; "6" → 6. Outro formato → None."""
    limpo = texto.strip().removeprefix("R$").strip()
    if not _NUMERO.match(limpo):
        return None
    try:
        return Decimal(limpo.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None


def coerente(quantidade: Decimal, unitario: Decimal, total: Decimal) -> bool:
    """`quantidade × unitário ≈ total` (0,3% ou 5 centavos). Valores não positivos → False."""
    if quantidade <= 0 or unitario <= 0 or total <= 0:
        return False
    tolerancia = max(TOLERANCIA_ABSOLUTA, total * TOLERANCIA_RELATIVA)
    return abs(quantidade * unitario - total) <= tolerancia


def _ano(texto: str) -> int:
    ano = int(texto)
    return ano + 2000 if ano < 100 else ano


ANO_MIN = 2000  # data-base anterior é texto estranho (ou data inventada pela IA)
ANO_MAX = 2100


def data_de_token(token: str) -> date | None:
    """ "ago/26", "jul-26", "07/2026" → dia 1 do mês. Ano fora de [2000, 2100] → None."""
    limpo = sem_acento(token).strip(" ;,.()")
    if m := _DATA_TOKEN.match(limpo):
        ano, mes = _ano(m.group(2)), _MESES[m.group(1)]
    elif (m := _DATA_NUM.match(limpo)) and 1 <= int(m.group(1)) <= 12:
        ano, mes = int(m.group(2)), int(m.group(1))
    else:
        return None
    return date(ano, mes, 1) if ANO_MIN <= ano <= ANO_MAX else None


def datas_do_cabecalho(texto: str) -> dict[str, date]:
    """Data-base por fonte ("SINAPI - 07/2026", "SINAPI ref. ago/26", "SBC (08/2026)")."""
    datas: dict[str, date] = {}
    for m in _CABECALHO_FONTE.finditer(sem_acento(texto)):
        fonte = m.group(1)
        if m.group(2):
            mes, ano = int(m.group(2)), int(m.group(3))
        else:
            mes, ano = _MESES[m.group(4)], _ano(m.group(5))
        if 1 <= mes <= 12 and 2000 <= ano <= 2100:
            datas.setdefault(fonte, date(ano, mes, 1))
    return datas


def _eh_numero(token: str) -> bool:
    return numero_br(token.removesuffix("%")) is not None


def _cauda(tokens: list[str]) -> int:
    """Índice do primeiro token da cauda de números (com `%` e `-` no meio)."""
    inicio = len(tokens)
    while inicio > 0 and (_eh_numero(tokens[inicio - 1]) or tokens[inicio - 1] == "-"):
        inicio -= 1
    return inicio


def _unidade_antes(tokens: list[str], fim: int) -> int | None:
    """Início da unidade que termina logo antes de `tokens[fim]` (até 3 tokens: "M3 X KM")."""
    for largura in (3, 2, 1):
        inicio = fim - largura
        if inicio >= 0 and normalizar_unidade(" ".join(tokens[inicio:fim])) in UNIDADES:
            return inicio
    return None


@dataclass(frozen=True)
class _Precos:
    quantidade: Decimal
    com_bdi: Decimal
    total: Decimal
    sem_bdi: Decimal | None
    bdi: Decimal | None


def _precos(quantidade: Decimal, tokens: list[str]) -> _Precos | None:
    numeros: list[Decimal] = []
    bdi: Decimal | None = None
    for token in tokens:
        if token.endswith("%"):
            valor = numero_br(token[:-1])
            if valor is not None and bdi is None:
                bdi = valor / 100
        elif (valor := numero_br(token)) is not None:
            numeros.append(valor)
    if not MIN_NUMEROS <= len(numeros) <= MAX_NUMEROS:
        return None
    pares = [
        (numeros[k], j)
        for j in range(len(numeros))
        for k in range(j + 1, len(numeros))
        if coerente(quantidade, numeros[j], numeros[k])
    ]
    if not pares:
        return None
    total, j_com = max(pares)
    com = numeros[j_com]
    sem = None
    menores = [numeros[j] for _, j in pares if numeros[j] < com]
    if menores:
        sem = max(menores)
    elif j_com > 0:
        sem = numeros[j_com - 1]
    # Sem positivo antes de dividir: uma coluna "0,00" (mão de obra, desoneração) antes do
    # preço não é o sem BDI; fica só o com BDI (e `bdi_desconhecido` na gravação).
    if sem is not None and (
        sem <= 0
        or not bdi_plausivel(com / sem - 1)
        or _material_mais_mao_de_obra(numeros[:j_com], com)
    ):
        sem = None
    if bdi is not None and not (
        bdi_plausivel(bdi) and (sem is None or _bdi_confere(bdi, com, sem))
    ):
        bdi = None
    return _Precos(quantidade, com, total, sem, bdi)


def bdi_plausivel(bdi: Decimal) -> bool:
    """BDI (fração) entre 5% e 45%."""
    return BDI_MIN <= bdi <= BDI_MAX


def _bdi_confere(bdi: Decimal, com: Decimal, sem: Decimal) -> bool:
    """`sem × (1 + bdi) ≈ com` (1% ou 2 centavos: o BDI vem arredondado)."""
    return abs(sem * (1 + bdi) - com) <= max(Decimal("0.02"), com * Decimal("0.01"))


def _material_mais_mao_de_obra(antes: list[Decimal], com: Decimal) -> bool:
    """Dois unitários antes do preço que somam o preço: material + mão de obra, não sem BDI."""
    tolerancia = max(TOLERANCIA_ABSOLUTA, com * TOLERANCIA_RELATIVA)
    return any(
        abs(antes[i] + antes[k] - com) <= tolerancia
        for i in range(len(antes))
        for k in range(i + 1, len(antes))
    )


def _fonte_e_codigo(tokens: list[str]) -> tuple[str | None, str | None, set[int]]:
    """Fonte, código e os índices usados (para tirá-los da descrição)."""
    normalizados = [sem_acento(t).strip(" ;,()") for t in tokens]
    for i, token in enumerate(normalizados):
        m = _FONTE_TOKEN.match(token)
        if m is None:
            continue
        fonte = m.group(1)
        usados = {i}
        if (m.group(2) or "").strip():
            return fonte, tokens[i][len(fonte) + 1 :].strip(" ;,()"), usados
        for vizinho in (i + 1, i - 1):
            if 0 <= vizinho < len(tokens) and _CODIGO.match(normalizados[vizinho]):
                usados.add(vizinho)
                return fonte, tokens[vizinho].strip(" ;,()"), usados
        return fonte, None, usados
    return None, None, set()


def _limpar_descricao(tokens: list[str]) -> tuple[str | None, list[str]]:
    """Tira o código prefixado ("SINAPI-93568"), "Cotação" e o número do item do começo."""
    resto = list(tokens)
    item = None
    for _ in range(3):
        if not resto:
            break
        primeiro = sem_acento(resto[0])
        if item is None and (_ITEM.match(resto[0]) or _INTEIRO_ITEM.match(resto[0])):
            item = resto.pop(0).rstrip(".")
        elif _FONTE_TOKEN.match(primeiro.strip(" ;,()")):
            resto.pop(0)
        else:
            break
    return item, resto


def _tirar_fim(tokens: list[str]) -> list[str]:
    """Tira do fim da descrição o que é fonte, código ou data ("SINAPI 90701", "jul/26")."""
    resto = list(tokens)
    while resto:
        ultimo = sem_acento(resto[-1]).strip(" ;,()")
        if _FONTE_TOKEN.match(ultimo) or _CODIGO.match(ultimo) or data_de_token(resto[-1]):
            resto.pop()
        else:
            break
    return resto


def _comeca_item(linha: str) -> bool:
    tokens = linha.split()
    for token in tokens[:3]:
        if _ITEM.match(token):
            return True
        if not _FONTE_TOKEN.match(sem_acento(token).strip(" ;,()")):
            return False
    return False


def _abre_item(linha: str) -> bool:
    """Linha onde começa a descrição de um item: `_comeca_item`, o número inteiro sozinho
    ("12", com a descrição nas linhas de baixo) ou inteiro seguido do código ("1 67009 ...")."""
    if _comeca_item(linha):
        return True
    tokens = linha.split()
    if not tokens or not _INTEIRO_ITEM.match(tokens[0]):
        return False
    return len(tokens) == 1 or (
        len(tokens) > 2 and _CODIGO.match(sem_acento(tokens[1])) is not None
    )


@dataclass(frozen=True)
class _Bruta:
    item: str | None
    codigo: str | None
    fonte: str | None
    descricao: str
    unidade: str
    precos: _Precos
    data_linha: date | None


_METRO_POR_EXTENSO = frozenset({"metro", "metros", "mts"})
_ANTES_DO_COMPRIMENTO = frozenset({"de", "barra", "barras", "com", "c/"})


def _comprimento_da_barra(tokens: list[str], i: int, unidade: str) -> bool:
    """ "BARRA DE 6 METROS 50 ...": "6 METROS" é o comprimento da barra, não a unidade."""
    return (
        normalizar_unidade(unidade) in _METRO_POR_EXTENSO
        and i >= 2
        and _eh_numero(tokens[i - 1])
        and sem_acento(tokens[i - 2]) in _ANTES_DO_COMPRIMENTO
    )


def _ler_linha(linha: str) -> tuple[_Bruta, list[str]] | None:
    """Linha de preço, ou None. Devolve também os tokens da descrição (antes da unidade)."""
    tokens = linha.replace("R$", " ").split()
    cauda = _cauda(tokens)
    if len(tokens) - cauda < MIN_NUMEROS:
        return None
    # A quantidade vem logo depois da unidade; da direita para a esquerda, o primeiro par
    # (unidade, quantidade) cujos números fecham a conta.
    for depois in range(min(cauda, len(tokens) - 2), 0, -1):
        quantidade = numero_br(tokens[depois])
        if quantidade is None or quantidade <= 0:
            continue
        i = _unidade_antes(tokens, depois)
        if i is None:
            continue
        bruta = " ".join(tokens[i:depois])
        if _comprimento_da_barra(tokens, i, bruta):
            continue
        numeros = tokens[max(depois + 1, cauda) :]
        precos = _precos(quantidade, numeros)
        if precos is None:
            continue
        meio = tokens[depois + 1 : max(depois + 1, cauda)]
        antes = tokens[:i]
        fonte, codigo, usados = _fonte_e_codigo(antes)
        if fonte is None:
            fonte, codigo, _ = _fonte_e_codigo(meio)
        data_linha = next((d for t in [*antes[-4:], *meio] if (d := data_de_token(t))), None)
        item, descricao = _limpar_descricao([t for j, t in enumerate(antes) if j not in usados])
        # "45 81797 PARAFUSO ...": o código logo depois do item inteiro.
        if (
            codigo is None
            and item is not None
            and "." not in item
            and len(descricao) > 1
            and _CODIGO.match(sem_acento(descricao[0]))
        ):
            codigo = descricao.pop(0)
        texto = " ".join(_tirar_fim(descricao))
        return _Bruta(item, codigo, fonte, texto, bruta, precos, data_linha), antes
    return None


_NAO_TITULO = frozenset(
    {
        "mm", "cm", "m", "km", "pol", "polegada", "polegadas", "kg", "g", "gramas", "l", "litros",
        "metro", "metros", "mca", "mpa", "kv", "kva", "hp", "cv", "kw", "un", "und", "pc", "pecas",
        "x", "de", "do", "da", "e", "ou", "a", "com", "para", "em",
    }
)  # fmt: skip


def _titulo_de_secao(linha: str) -> str | None:
    """ "4.0 EXECUÇÃO ADUTORA 2.578.505,98" → "EXECUÇÃO ADUTORA"; "2.0 Coletor" → "Coletor"."""
    m = _SECAO.match(linha)
    if m is None:
        return None
    tokens = m.group(3).split()
    while tokens and _eh_numero(tokens[-1]):
        tokens.pop()
    # "1 - SERVIÇOS PRELIMINARES", "4 – RAMAIS PREDIAIS", "4. RAMAL.".
    titulo = " ".join(tokens).strip().lstrip("-–—:. ").rstrip(".").strip()
    if len(titulo) < 4 or not any(c.isalpha() for c in titulo):
        return None
    # Continuação de descrição que começa com número não é seção: "75 GRAMAS", "2 E 15813-1",
    # "08 MM,UTILIZADA NA MANUTENÇÃO DAS REDES", "50 MM PARA REDE DE ESGOTO".
    primeira = re.match(r"[^\W\d_]+", titulo)
    if (
        not titulo[0].isupper()
        or primeira is None
        or len(primeira.group()) < 2
        or sem_acento(primeira.group()) in _NAO_TITULO
    ):
        return None
    return titulo


_DEPOIS_DO_NUMERO = frozenset({"mm", "cm", "m", "pol", "x", "un", "und", "m2", "m3", "kg"})


def _seguinte(item: str) -> str | None:
    """ "18" → "19"; "4.4" → "4.5"."""
    partes = item.rstrip(".").split(".")
    if not all(p.isdigit() for p in partes):
        return None
    return ".".join([*partes[:-1], str(int(partes[-1]) + 1)])


def _item_proprio(
    bruta: "_Bruta", antes: list[str], anteriores: list[str], ultimo: str | None
) -> bool:
    """O número no começo da linha de preço é o item dela, ou o resto de uma descrição de cima?

    Item com ponto ("4.4") sempre é. O inteiro não é quando vem seguido de medida ("100 MM",
    "110 MM m 10,00"); é quando não há item aberto nas linhas de cima ou quando segue o aberto
    (ou o último lido): "19" depois de "18".
    """
    item = bruta.item
    if item is None or _comeca_item(" ".join(antes)):
        return True
    depois = bruta.descricao.split()
    if not depois or sem_acento(depois[0]).strip(" ,.;:") in _DEPOIS_DO_NUMERO:
        return False
    abertos = [a.split()[0].rstrip(".") for a in anteriores if _abre_item(a)]
    if not abertos:
        return True
    return item in {_seguinte(abertos[-1]), _seguinte(ultimo) if ultimo else None}


def _numero_de_pagina(cheias: list[str], numero: int) -> bool:
    """Número sozinho no topo da página é o número dela quando é igual ao índice da página, vem
    antes de outro número sozinho ("36" / "1" / "Tubo ...") ou de continuação em minúscula
    ("35" / "circuito, acionamento"); "12" / "TUBO PVC ..." é o item 12."""
    if not _INTEIRO_ITEM.match(cheias[0]):
        return False
    if int(cheias[0].rstrip(".")) == numero or len(cheias) == 1:
        return True
    seguinte = cheias[1]
    return bool(_INTEIRO_ITEM.match(seguinte)) or seguinte[0].islower()


def _preco_nao_lido(linha: str) -> bool:
    """Linha com "R$" e 2+ números que não virou linha (unidade desconhecida: "Serviço 15 R$
    2.283,33 R$ 34.249,95"): fecha o item, para a descrição dele não passar ao seguinte."""
    if "R$" not in linha:
        return False
    return sum(1 for t in linha.replace("R$", " ").split() if _eh_numero(t)) >= MIN_NUMEROS


def pagina_de_composicao(texto: str) -> bool:
    """Página de composições de preço unitário ("TOTAL DA COMPOSIÇÃO", "COMPOSIÇÕES - ...")."""
    return _COMPOSICAO.search(sem_acento(texto)) is not None


def ler_planilha(paginas: list[str]) -> list[LinhaPlanilha]:
    """Linhas de preço coerentes, na ordem do texto; cópias repetidas no documento contam uma.

    Páginas de composição de preço unitário ficam de fora (`pagina_de_composicao`).
    """
    datas = datas_do_cabecalho("\n".join(paginas))
    linhas: list[LinhaPlanilha] = []
    vistas: set[tuple[object, ...]] = set()
    secao: str | None = None
    ultimo: str | None = None
    for numero, pagina in enumerate(paginas, start=1):
        if pagina_de_composicao(pagina):
            continue
        anteriores: list[str] = []
        cheias = [c.strip() for c in pagina.splitlines() if c.strip()]
        for posicao, linha in enumerate(cheias):
            if posicao == 0 and _numero_de_pagina(cheias, numero):
                continue
            lida = _ler_linha(linha)
            if lida is None:
                if _TOTAL.match(sem_acento(linha)) or _preco_nao_lido(linha):
                    anteriores = []
                    continue
                if (titulo := _titulo_de_secao(linha)) is not None:
                    secao = titulo
                    anteriores = []
                    continue
                anteriores = [*anteriores, linha][-MAX_LINHAS_DESCRICAO:]
                continue
            bruta, antes = lida
            # Item na própria linha ("19 Hidrometro ... Un 8 R$ ..."): a descrição é a dela. Mas
            # "100 MM PARA REDE ... m 10,00" embaixo de "1.1 TUBO PVC PBA JE DN" é continuação.
            if bruta.item is not None and not _item_proprio(bruta, antes, anteriores, ultimo):
                bruta = replace(bruta, item=None, descricao=f"{bruta.item} {bruta.descricao}")
            if bruta.item is None and not _comeca_item(" ".join(antes)) and anteriores:
                inicio = max(
                    (i for i, a in enumerate(anteriores) if _abre_item(a)),
                    default=len(anteriores) - 1,
                )
                juntas = " ".join([*anteriores[inicio:], bruta.descricao])
                item, tokens = _limpar_descricao(juntas.split())
                _, _, usados = _fonte_e_codigo(tokens[:2])
                tokens = [t for j, t in enumerate(tokens) if j not in usados]
                codigo = bruta.codigo
                # "1 67009 ACIONADOR ...": o código vem logo depois do item inteiro.
                if (
                    codigo is None
                    and item is not None
                    and "." not in item
                    and len(tokens) > 1
                    and _CODIGO.match(sem_acento(tokens[0]))
                ):
                    codigo = tokens.pop(0)
                bruta = replace(
                    bruta,
                    item=bruta.item or item,
                    codigo=codigo,
                    descricao=" ".join(_tirar_fim(tokens)),
                )
            anteriores = []
            ultimo = bruta.item or ultimo
            if len(bruta.descricao) < 3:
                continue
            data_base = bruta.data_linha or (datas.get(bruta.fonte) if bruta.fonte else None)
            nova = LinhaPlanilha(
                item=bruta.item,
                codigo=bruta.codigo,
                fonte=bruta.fonte,
                descricao=bruta.descricao,
                unidade=bruta.unidade,
                quantidade=bruta.precos.quantidade,
                preco_sem_bdi=bruta.precos.sem_bdi,
                preco_com_bdi=bruta.precos.com_bdi,
                total=bruta.precos.total,
                bdi=bruta.precos.bdi,
                data_base=data_base,
                secao=secao,
                pagina=numero,
            )
            # A seção entra na chave: lotes que repetem o mesmo item ("1.1 Mobilização VB 1"
            # em cada lote) não somem; a cópia repetida do mesmo trecho continua contando uma.
            chave = (
                nova.secao,
                nova.item,
                sem_acento(nova.descricao),
                normalizar_unidade(nova.unidade),
                nova.quantidade,
                nova.preco_com_bdi,
            )
            if chave in vistas:
                continue
            vistas.add(chave)
            linhas.append(nova)
    return linhas


# --- Rodapé da planilha: total geral e BDI declarados fora das linhas ---

_TOTAL_DECLARADO = re.compile(
    r"\b(?:total\s+geral|valor\s+global|preco\s+global|total\s+com\s+b\.?\s?d\.?\s?i|"
    r"total\s+do\s+orcamento|valor\s+total\s+(?:da\s+obra|do\s+orcamento|global|estimado))\b"
)
_VALOR_MONETARIO = re.compile(r"\d{1,3}(?:\.\d{3})*,\d{2}\b|\d+,\d{2}\b")
_BDI_RODAPE = re.compile(r"\bb\.?\s?d\.?\s?i\.?(?![a-z])[^%\n]{0,40}?(\d{1,2}(?:[.,]\d{1,4})?)\s*%")


def total_declarado(paginas: list[str]) -> Decimal | None:
    """O maior valor em linha de "TOTAL GERAL", "VALOR GLOBAL", "TOTAL COM BDI" e afins.

    Com e sem BDI no rodapé, o maior é o com BDI. None quando o documento não declara.
    """
    maior: Decimal | None = None
    for linha in "\n".join(paginas).splitlines():
        if not _TOTAL_DECLARADO.search(sem_acento(linha)):
            continue
        for bruto in _VALOR_MONETARIO.findall(linha):
            valor = numero_br(bruto)
            if valor is not None and valor > 0 and (maior is None or valor > maior):
                maior = valor
    return maior


def bdi_do_rodape(paginas: list[str]) -> Decimal | None:
    """BDI (fração) citado no texto fora das linhas de preço ("BDI ADOTADO = 24,23%").

    Só um valor plausível (5% a 45%); o primeiro que aparece. Páginas de composição do BDI
    citam ISS, lucro e risco com "%", mas não na mesma linha do "BDI".
    """
    for pagina in paginas:
        for linha in pagina.splitlines():
            achado = _BDI_RODAPE.search(sem_acento(linha))
            if achado is None:
                continue
            valor = numero_br(achado.group(1))
            if valor is not None and bdi_plausivel(valor / 100):
                return (valor / 100).quantize(Decimal("0.0001"))
    return None


# --- Linhas vindas da IA (texto picotado): a conta e o texto são a ancoragem ---

TOLERANCIA_TOTAL_PLANILHA = Decimal("0.02")
# Distância máxima (caracteres do texto corrido, sem espaços) entre a quantidade, o preço e
# o total da mesma linha, e quanto antes deles a descrição (DN, material) pode estar.
JANELA_NUMEROS = 250
JANELA_DESCRICAO = 400
_SEM_ESPACO = re.compile(r"\s+")
_NUMERO_CORRIDO = re.compile(r"\d[\d.,]*\d|\d")
# Material citado na descrição → como aparece no texto corrido (sem acento e sem espaço).
_MATERIAIS_IA = {
    "pvc": ("pvc",),
    "defofo": ("defofo",),
    "pba": ("pba",),
    "pead": ("pead", "polietileno"),
    "polietileno": ("pead", "polietileno"),
    "ferro fundido": ("ferrofundido", "fofo"),
    "fofo": ("ferrofundido", "fofo"),
    "ferro ductil": ("ferroductil", "fofo"),
    "ceramic": ("ceramic", "manilha"),
    "manilha": ("ceramic", "manilha"),
}


def _decimal_ia(valor: object) -> Decimal | None:
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        numero = Decimal(str(valor))
    else:
        texto = str(valor).strip()
        numero_lido = numero_br(texto)
        if numero_lido is None:
            try:
                numero_lido = Decimal(texto)
            except InvalidOperation:
                return None
        numero = numero_lido
    return numero if numero.is_finite() and numero > 0 else None


def formato_br(valor: Decimal) -> str:
    """2142.5 → "2.142,50" (duas casas)."""
    inteiro, _, decimais = f"{valor.quantize(Decimal('0.01')):f}".partition(".")
    grupos = f"{int(inteiro):,}".replace(",", ".")
    return f"{grupos},{decimais or '00'}"


def _minusculo_sem_acento(texto: str) -> str:
    """NFD (não NFKD: "m²" não pode virar "m2" e colar na quantidade "6,00")."""
    decomposto = unicodedata.normalize("NFD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).lower()


@dataclass(frozen=True)
class _Leitura:
    texto: str
    numeros: list[tuple[int, Decimal]]

    @classmethod
    def de(cls, texto: str) -> "_Leitura":
        numeros = [
            (m.start(), valor)
            for m in _NUMERO_CORRIDO.finditer(texto)
            if (valor := numero_br(m.group(0).rstrip(".,"))) is not None
        ]
        return cls(texto, numeros)

    def posicoes(self, valor: Decimal) -> list[int]:
        return [p for p, v in self.numeros if v == valor]


@dataclass(frozen=True)
class _TextoCorrido:
    """Duas leituras do texto, com os números em tokens inteiros ("1.088,69" não casa dentro
    de "11.088,69"): a com espaços (planilha normal: "6,00 870,95") e a corrida, sem espaços,
    para o texto picotado ("R$ 1.08 8,69" quebrado em linhas → "|1.088,69"). Basta casar
    numa delas."""

    leituras: tuple[_Leitura, ...]

    @classmethod
    def de(cls, bruto: str) -> "_TextoCorrido":
        normal = _minusculo_sem_acento(bruto)
        # "R$" separa: "3,0 0 R $ 1.94 1,48" quebrado em linhas vira "3,00|1.941,48", não
        # "3,001.941,48".
        com_espacos = re.sub(r"r\s*\$", " | ", normal)
        corrido = _SEM_ESPACO.sub("", normal).replace("r$", "|")
        return cls((_Leitura.de(com_espacos), _Leitura.de(corrido)))

    def tem(self, valor: Decimal) -> bool:
        return any(leitura.posicoes(valor) for leitura in self.leituras)


def _dn_no_texto(dn: int, trecho: str) -> bool:
    """O DN na forma de diâmetro ("DN 100", "DN100", "Ø100", "100 mm", "DE=110"), no trecho
    sem espaços: um número solto (a quantidade "100,00") não vale. "DE" só com "=" ou ":": sem
    espaços, "rede 100,00" vira "rede100,00" e não pode valer como diâmetro."""
    numero = str(dn)
    padrao = (
        rf"(?:dn[=:]?|de[=:]|ø|φ|diametro(?:nominal)?(?:de)?[=:]?){numero}(?![\d])"
        rf"|(?<![\d.,]){numero}mm"
    )
    return re.search(padrao, trecho) is not None


def _ancorada_em(
    leitura: _Leitura, descricao: str, quantidade: Decimal, com: Decimal, total: Decimal
) -> bool:
    pos_q, pos_p, pos_t = (leitura.posicoes(v) for v in (quantidade, com, total))
    janelas = [
        (min(q, p, t), max(q, p, t))
        for p in pos_p
        for t in pos_t
        for q in pos_q
        if max(q, p, t) - min(q, p, t) <= JANELA_NUMEROS
    ]
    if not janelas:
        return False
    normalizada = sem_acento(descricao)
    dn = extrair_dn(normalizada)
    materiais = [grafias for termo, grafias in _MATERIAIS_IA.items() if termo in normalizada]
    for inicio, fim in janelas:
        comeco = max(0, inicio - JANELA_DESCRICAO)
        trecho = _SEM_ESPACO.sub("", leitura.texto[comeco:fim])
        if dn is not None and not _dn_no_texto(dn, trecho):
            continue
        if all(any(g in trecho for g in grafias) for grafias in materiais):
            return True
    return False


def _ancorada(
    corrido: _TextoCorrido, descricao: str, quantidade: Decimal, com: Decimal, total: Decimal
) -> bool:
    """Quantidade, preço e total como números inteiros no texto, perto uns dos outros; DN e
    material da descrição no texto logo antes deles (numa das duas leituras)."""
    return any(
        _ancorada_em(leitura, descricao, quantidade, com, total) for leitura in corrido.leituras
    )


def linhas_da_ia(
    brutas: list[dict[str, object]], texto: str, total_planilha: object = None
) -> list[LinhaPlanilha]:
    """Linhas que a IA devolveu e que passam na guarda; vazia se a planilha não confere.

    Cada linha precisa de quantidade, preço com BDI e total com `quantidade × preço ≈ total`,
    os três como números inteiros no texto e perto uns dos outros (`JANELA_NUMEROS`), e o DN
    e o material da descrição no texto logo antes deles: um "TUBO PVC DN 200" colado no preço
    e no total de outra linha cai. O `total_planilha` é obrigatório: precisa estar no texto e
    a soma dos totais das linhas válidas tem de ficar a ±2% dele; sem isso, nenhuma linha
    vale (a IA pulou ou inventou linhas e não há como conferir).
    """
    corrido = _TextoCorrido.de(texto)
    declarado = _decimal_ia(total_planilha)
    if declarado is None or not corrido.tem(declarado):
        return []
    validas: list[LinhaPlanilha] = []
    for bruta in brutas:
        descricao = str(bruta.get("descricao") or "").strip()
        unidade = str(bruta.get("unidade") or "").strip()
        quantidade = _decimal_ia(bruta.get("quantidade"))
        com = _decimal_ia(bruta.get("preco_com_bdi"))
        sem = _decimal_ia(bruta.get("preco_sem_bdi"))
        total = _decimal_ia(bruta.get("total"))
        if com is None and sem is not None and total is not None and quantidade is not None:
            if coerente(quantidade, sem, total):
                com, sem = sem, None
        if (
            len(descricao) < 3
            or not unidade
            or quantidade is None
            or com is None
            or total is None
            or not coerente(quantidade, com, total)
            or not _ancorada(corrido, descricao, quantidade, com, total)
        ):
            continue
        if sem is not None and not (sem < com and corrido.tem(sem)):
            sem = None
        item = str(bruta.get("item") or "").strip() or None
        codigo = str(bruta.get("codigo") or "").strip() or None
        fonte_bruta = sem_acento(str(bruta.get("fonte") or "")).strip()
        fonte = next((f for f in FONTES if fonte_bruta.startswith(f)), None)
        validas.append(
            LinhaPlanilha(
                item=item,
                codigo=codigo,
                fonte=fonte,
                descricao=descricao,
                unidade=unidade,
                quantidade=quantidade,
                preco_sem_bdi=sem,
                preco_com_bdi=com,
                total=total,
                bdi=None,
                data_base=data_de_token(str(bruta.get("data_base") or "")),
                secao=str(bruta.get("secao") or "").strip() or None,
                pagina=0,  # a IA não diz a página
            )
        )
    soma = sum((linha.total for linha in validas), Decimal(0))
    if abs(soma - declarado) > declarado * TOLERANCIA_TOTAL_PLANILHA:
        return []
    return validas


def total_da_ia(valor: object) -> Decimal | None:
    """O `total_planilha` que a IA devolveu, como número (texto em pt-BR ou número)."""
    return _decimal_ia(valor)
