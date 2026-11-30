"""Texto dos diários oficiais (Querido Diário): termos, ruído, tipo do ato e números do processo.

Tudo aqui é função pura sobre texto, sem rede nem banco. O coletor (`querido_diario`) chama
`analisar_trecho` para cada excerto que casou com uma linha de serviço; com o texto integral
do diário (`txt_url`), a análise usa a publicação inteira em volta do termo, e não só o
excerto (que costuma cortar o número do processo e a data da sessão).

Regras (todas sem IA):
- **Termo**: o índice do Querido Diário não ignora acento ("rede de agua" não acha "rede de
  água"), e o `config/filtro.toml` grava os termos sem acento. `variantes` devolve o termo
  como está e a forma acentuada provável; a busca pede as duas.
- **Ruído**: vazamento de óleo, gás ou dados, especificação de embalagem, concurso, processo
  seletivo, lei, indicação de vereador, tabela de tarifa... O ato só fica se (a) há contexto de
  saneamento perto do termo, (b) nenhum marcador de ruído está colado nele e (c) o cabeçalho
  de ato mais próximo antes dele é de contratação (aviso, extrato, homologação, dispensa,
  ratificação), e não de ruído (lei, concurso, indicação).
- **Tipo**: o do cabeçalho de contratação mais próximo antes do termo.
- **Processo, modalidade, data da sessão e objeto**: no parágrafo do termo; sem eles ali, o
  mais próximo antes do termo dentro do ato; e por fim o primeiro depois dele.
"""

import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Literal

TipoAviso = Literal["aviso_licitacao", "extrato_contrato", "homologacao", "dispensa", "ratificacao"]
TIPOS: tuple[TipoAviso, ...] = (
    "aviso_licitacao",
    "extrato_contrato",
    "homologacao",
    "dispensa",
    "ratificacao",
)

# Quanto do texto, antes e depois do termo, vale como "o ato" (o diário inteiro tem centenas
# de atos; o cabeçalho do ato do termo costuma estar a menos de 3 mil caracteres).
ANTES_ATO = 4000
DEPOIS_ATO = 900
PERTO_RUIDO = 160  # marcador de ruído colado no termo
PERTO_SANEAMENTO = 450
EXCERTO_MAX = 700

# ---------- dobra (minúsculas, sem acento, espaços colapsados) com mapa de posições ----------


def dobrar(texto: str) -> str:
    return _dobrar_com_mapa(texto)[0]


@lru_cache(maxsize=8)
def _dobrar_com_mapa(texto: str) -> tuple[str, tuple[int, ...]]:
    """Texto dobrado e, para cada caractere dele, a posição de origem no texto original."""
    saida: list[str] = []
    mapa: list[int] = []
    espaco = False
    for posicao, caractere in enumerate(texto):
        if caractere.isspace():
            if saida and not espaco:
                saida.append(" ")
                mapa.append(posicao)
            espaco = True
            continue
        espaco = False
        for parte in unicodedata.normalize("NFKD", caractere):
            if unicodedata.combining(parte):
                continue
            saida.append(parte.lower())
            mapa.append(posicao)
    return "".join(saida), tuple(mapa)


# ---------- variantes acentuadas dos termos ----------

_PALAVRAS = {
    "agua": "água",
    "aguas": "águas",
    "hidraulico": "hidráulico",
    "hidraulica": "hidráulica",
    "eletronico": "eletrônico",
    "eletronica": "eletrônica",
    "publico": "público",
    "publica": "pública",
    "tecnico": "técnico",
    "tecnica": "técnica",
    "acustica": "acústica",
    "eletrica": "elétrica",
    "basico": "básico",
    "servico": "serviço",
    "servicos": "serviços",
    "poco": "poço",
    "pocos": "poços",
    "estacao": "estação",
    "medicao": "medição",
}
_SUFIXOS = (
    ("coes", "ções"),
    ("cao", "ção"),
    ("ometros", "ômetros"),
    ("ometro", "ômetro"),
    ("encia", "ência"),
    ("ancia", "ância"),
    ("avel", "ável"),
    ("ivel", "ível"),
    ("orio", "ório"),
    ("oria", "ória"),
    ("ario", "ário"),
)


def _acentuar_palavra(palavra: str) -> str:
    if palavra in _PALAVRAS:
        return _PALAVRAS[palavra]
    for sem, com in _SUFIXOS:
        if palavra.endswith(sem) and len(palavra) > len(sem) + 1:
            return palavra[: -len(sem)] + com
    return palavra


def variantes(termo: str) -> list[str]:
    """O termo como está e, se diferente, a forma acentuada provável (ex.: `ligacao de agua`
    → `ligação de água`). Termo que já vem acentuado também ganha a forma sem acento."""
    limpo = " ".join(termo.split())
    acentuado = " ".join(_acentuar_palavra(p) for p in limpo.split(" "))
    sem_acento = dobrar(limpo)
    return list(dict.fromkeys([limpo, acentuado, sem_acento]))


def frases_da_busca(termos: list[str]) -> list[str]:
    """As frases (entre aspas) da consulta de uma linha: cada termo e suas variantes."""
    frases: list[str] = []
    for termo in termos:
        for variante in variantes(termo):
            frase = f'"{variante.replace(chr(34), "")}"'
            if frase not in frases:
                frases.append(frase)
    return frases


# ---------- padrões (sobre o texto dobrado) ----------

_N = r"(?:n\s*[.ºo°]*\s*[º°o]?\.?\s*)?"
# Cabeçalhos de contratação, por tipo. A ordem só desempata posições iguais.
_CABECALHOS: tuple[tuple[TipoAviso, re.Pattern[str]], ...] = (
    (
        "ratificacao",
        re.compile(r"\b(?:termo de ratificacao|ratificacao d[aeo]|ratifico)\b"),
    ),
    (
        "homologacao",
        re.compile(
            r"\b(?:homologacao|termo de homologacao|adjudicacao|homologo|adjudico"
            r"|resultado d[ae] (?:licitacao|julgamento|pregao|concorrencia))\b"
        ),
    ),
    (
        "extrato_contrato",
        re.compile(
            r"\b(?:extrato d[aeo]s? (?:contrato|termo|ata|arp)|extrato da arp"
            r"|termo aditivo|ata de registro de precos?\s+" + _N + r"\d"
            r"|contrato\s+(?:sma/\w+\s+)?" + _N + r"\d+\s*/\s*\d{2,4}\s*[-–—])"
        ),
    ),
    (
        "dispensa",
        re.compile(
            r"\b(?:dispensa de licitacao|contratacao direta|inexigibilidade"
            r"|aviso de dispensa|dispensa eletronica)\b"
        ),
    ),
    (
        "aviso_licitacao",
        re.compile(
            r"\b(?:avisos? de licitac(?:ao|oes)|aviso de (?:pregao|concorrencia|edital)"
            r"|edital de (?:licitacao|pregao|concorrencia)"
            r"|encontra-se aberta|torna publico que (?:realizara|fara realizar|esta aberta))"
        ),
    ),
)
# Cabeçalho fraco: modalidade com número solto ("Pregão Eletrônico nº 19/2026"). Também
# aparece dentro de extratos e homologações; só vale (como aviso) sem cabeçalho forte no ato.
_CABECALHO_FRACO = re.compile(
    r"(?:pregao|concorrencia|tomada de precos)(?: eletronic[oa]| presencial| publica)?"
    r"(?: para registro de precos)?\s+" + _N + r"\d+\s*/\s*\d{2,4}"
)
_MESES = {
    "janeiro": 1,
    "fevereiro": 2,
    "marco": 3,
    "abril": 4,
    "maio": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "setembro": 9,
    "outubro": 10,
    "novembro": 11,
    "dezembro": 12,
}
# Cabeçalhos de ruído: um destes entre o cabeçalho de contratação e o termo descarta o ato.
# Lei, decreto e afins só pelo título ("LEI Nº 4.567, DE 10 DE NOVEMBRO DE 2026"): a citação
# ("Lei nº 14.133/2021") aparece em todo ato de contratação.
_TITULO_NORMA = (
    r"(?:lei|decreto|portaria|resolucao|deliberacao)(?: complementar| municipal| [a-z]{2,5})?\s+"
    + _N
    + r"[\d./]+,?\s+de\s+\d{1,2}\s+de\s+(?:"
    + "|".join(_MESES)
    + r")"
)
_CABECALHOS_RUIDO = re.compile(
    r"(?:" + _TITULO_NORMA + r"|concurso publico|processo seletivo|indicacao " + _N + r"\d"
    r"|requerimento " + _N + r"\d|solicitando|indico|intimacao " + _N + r"\d|auto de infracao"
    r"|notificacao|comunicado|edital de convocacao|sessao ordinaria|sessao extraordinaria"
    r"|reuniao ordinaria|reuniao extraordinaria|conselho municipal|supressao de arvore)"
)
# Ruído colado no termo (vazamento de óleo, embalagem que não vaza...).
_RUIDO_PERTO = re.compile(
    r"\b(?:oleo|oleos|combustive(?:l|is)|gas|gases|dados|informac(?:ao|oes)|telhado|calhas?"
    r"|embalage(?:m|ns)|frasco|produto quimico|ar das mangueiras|freios?|pneus?|tinta"
    r"|residuos? infectante|bolsa|anvisa|lgpd|quimico|cadeira|abdutora|musculacao|arvores?"
    r"|especie|poda|raizes)\b"
)
_SANEAMENTO = re.compile(
    r"\b(?:agua|aguas|esgoto|esgotos|esgotamento|saneamento|abastecimento|hidrometros?"
    r"|saae|semae|daae|dae|daev|sabesp|sanepar|copasa|compesa|caesb|sanasa|autarquia"
    r"|adutora|adutoras|ramal|ramais|cavalete|cavaletes|rede coletora|perdas|macromedi\w*"
    r"|pitometria|estacao elevatoria|ete|eta)\b"
)
_MODALIDADE = re.compile(
    r"\b(pregao eletronico|pregao presencial|pregao|concorrencia eletronica|concorrencia publica"
    r"|concorrencia|tomada de precos|convite|dispensa de licitacao|dispensa eletronica|dispensa"
    r"|inexigibilidade|chamamento publico|credenciamento|leilao)"
    r"(?: para registro de precos)?\s*" + _N + r"(\d[\d.]*\s*/\s*\d{2,4})"
)
_PROCESSO = re.compile(
    r"\bprocesso(?: administrativo| licitatorio| de compras?| digital| interno| sei)?\s*"
    r"(?:" + _N + r"|:\s*)(\d[\d.\-]*(?:/\d{2,4})?)"
)
_DATA = r"(\d{1,2})/(\d{1,2})/(\d{4})|(\d{1,2}) de (" + "|".join(_MESES) + r") de (\d{4})"
_SESSAO = re.compile(
    r"\b(?:sessao(?: publica)?|abertura(?: das propostas| da sessao| dos envelopes)?"
    r"|encerramento|recebimento (?:das |de )?propostas|data/hora|realizar-se-a|disputa)"
    r"[^.;]{0,80}?(?:" + _DATA + r")"
)
_OBJETO = re.compile(r"\bobjeto\s*:?\s*")
# Onde o objeto acaba: fim de frase ou o próximo rótulo do extrato.
_FIM_OBJETO = re.compile(
    r"\.\s|;|\s[-–—]\s|\b(?:contratante|contratada|contratado|valor|vigencia|prazo|modalidade"
    r"|data|assinatura|edital disponivel|fundamento)\b"
)
OBJETO_MAX = 400
_CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-\d{2}\b")
_RG = re.compile(r"\b(rg|r\.g\.)(\s*n?[º°.]*\s*)[\d.\-x]{5,}", re.IGNORECASE)
_MODALIDADES_NOMES = {
    "pregao eletronico": "Pregão eletrônico",
    "pregao presencial": "Pregão presencial",
    "pregao": "Pregão",
    "concorrencia eletronica": "Concorrência eletrônica",
    "concorrencia publica": "Concorrência",
    "concorrencia": "Concorrência",
    "tomada de precos": "Tomada de preços",
    "convite": "Convite",
    "dispensa de licitacao": "Dispensa",
    "dispensa eletronica": "Dispensa",
    "dispensa": "Dispensa",
    "inexigibilidade": "Inexigibilidade",
    "chamamento publico": "Chamamento público",
    "credenciamento": "Credenciamento",
    "leilao": "Leilão",
}


# ---------- resultado ----------


@dataclass(frozen=True)
class Trecho:
    """O que a análise tirou de um termo num diário (ou só no excerto, sem o texto integral)."""

    termo: str
    tipo: TipoAviso
    excerto: str
    processo: str | None
    modalidade: str | None
    numero_modalidade: str | None
    data_sessao: date | None
    objeto: str | None
    # Posição do cabeçalho do ato no texto: duas ocorrências no mesmo ato são o mesmo aviso.
    inicio_ato: int


@dataclass(frozen=True)
class _Achado:
    inicio: int
    fim: int
    grupos: tuple[str | None, ...]


def termo_no_texto(texto: str, termos: list[str]) -> tuple[str, int] | None:
    """O primeiro termo (pela posição) que aparece no texto, e a posição dele no texto dobrado."""
    dobrado = dobrar(texto)
    melhor: tuple[str, int] | None = None
    for termo in termos:
        achado = re.search(r"\b" + re.escape(dobrar(termo)) + r"\b", dobrado)
        if achado and (melhor is None or achado.start() < melhor[1]):
            melhor = (termo, achado.start())
    return melhor


def localizar(excerto: str, termo: str, texto: str) -> int | None:
    """Posição (no texto dobrado) do termo do excerto dentro do texto integral do diário.

    Procura o termo com um pedaço do excerto em volta (do maior para o menor); se nada bate e
    o termo aparece uma vez só no diário, fica essa.
    """
    excerto_d = dobrar(excerto)
    termo_d = dobrar(termo)
    texto_d = dobrar(texto)
    posicao = excerto_d.find(termo_d)
    if posicao < 0:
        return None
    for margem in (60, 30, 12):
        pedaco = excerto_d[max(0, posicao - margem) : posicao + len(termo_d) + margem]
        achado = texto_d.find(pedaco)
        if achado >= 0:
            return achado + (posicao - max(0, posicao - margem))
    ocorrencias = [m.start() for m in re.finditer(re.escape(termo_d), texto_d)]
    return ocorrencias[0] if len(ocorrencias) == 1 else None


def _achados(padrao: re.Pattern[str], texto: str, ini: int, fim: int) -> list[_Achado]:
    return [_Achado(m.start(), m.end(), m.groups()) for m in padrao.finditer(texto, ini, fim)]


def _paragrafo(original: str, mapa: tuple[int, ...], posicao: int) -> tuple[int, int]:
    """Início e fim (no texto dobrado) do parágrafo do original que contém `posicao`.

    Parágrafo = entre linhas em branco. Texto sem linha em branco (o excerto) vira uma janela
    de 400 caracteres para cada lado.
    """
    origem = mapa[posicao]
    antes = original.rfind("\n\n", 0, origem)
    depois = original.find("\n\n", origem)
    if antes < 0 and depois < 0:
        return max(0, posicao - 400), min(len(mapa), posicao + 400)
    ini_o = 0 if antes < 0 else antes
    fim_o = len(original) if depois < 0 else depois
    return bisect_left(mapa, ini_o), bisect_left(mapa, fim_o)


def _escolher(
    padrao: re.Pattern[str], dobrado: str, termo: int, paragrafo: tuple[int, int], ato: int
) -> _Achado | None:
    """No parágrafo do termo (o mais perto dele); senão o último antes dele no ato; senão o
    primeiro depois dele."""
    no_paragrafo = _achados(padrao, dobrado, *paragrafo)
    if no_paragrafo:
        return min(no_paragrafo, key=lambda a: abs(a.inicio - termo))
    antes = _achados(padrao, dobrado, ato, termo)
    if antes:
        return antes[-1]
    depois = _achados(padrao, dobrado, termo, min(len(dobrado), termo + DEPOIS_ATO))
    return depois[0] if depois else None


def _data(grupos: tuple[str | None, ...]) -> date | None:
    dia, mes, ano, dia_e, mes_e, ano_e = grupos[-6:]
    try:
        if dia and mes and ano:
            return date(int(ano), int(mes), int(dia))
        if dia_e and mes_e and ano_e:
            return date(int(ano_e), _MESES[mes_e], int(dia_e))
    except ValueError:
        return None
    return None


def _trecho_original(original: str, mapa: tuple[int, ...], ini: int, fim: int) -> str:
    if not mapa:
        return ""
    ini_o = mapa[max(0, min(ini, len(mapa) - 1))]
    fim_o = mapa[max(0, min(fim, len(mapa)) - 1)] + 1
    return " ".join(original[ini_o:fim_o].split())


def mascarar(texto: str) -> str:
    """Tira CPF e RG (pessoa física) do texto guardado."""
    return _RG.sub(r"\1\2***", _CPF.sub("***", texto))


def numero_normalizado(numero: str | None) -> str | None:
    """`1.310/2026` → `1310/2026`; `022/26` → `22/2026`; sem barra, só os dígitos."""
    if not numero:
        return None
    parte, _, ano = numero.partition("/")
    digitos = re.sub(r"\D", "", parte).lstrip("0") or "0"
    if not ano:
        return digitos
    ano_d = re.sub(r"\D", "", ano)
    if len(ano_d) == 2:
        ano_d = "20" + ano_d
    return f"{digitos}/{ano_d}"


def _sem_ruido_com_contexto(dobrado: str, posicao: int, fim_termo: int) -> bool:
    if _RUIDO_PERTO.search(dobrado, max(0, posicao - PERTO_RUIDO), fim_termo + PERTO_RUIDO):
        return False
    return bool(
        _SANEAMENTO.search(
            dobrado, max(0, posicao - PERTO_SANEAMENTO), fim_termo + PERTO_SANEAMENTO
        )
    )


def pode_ser_aviso(termo: str, texto: str) -> bool:
    """O termo está no texto, sem ruído colado e com contexto de saneamento por perto?

    É o pré-filtro antes de baixar o texto integral do diário: o excerto sozinho quase nunca
    traz o cabeçalho do ato, então não dá para exigir o cabeçalho aqui.
    """
    dobrado = dobrar(texto)
    termo_d = dobrar(termo)
    posicao = dobrado.find(termo_d)
    return posicao >= 0 and _sem_ruido_com_contexto(dobrado, posicao, posicao + len(termo_d))


def analisar_trecho(termo: str, excerto: str, texto_integral: str | None = None) -> Trecho | None:
    """O aviso de contratação que o termo marca, ou None se for ruído.

    Com `texto_integral`, o termo é procurado nele (pelo excerto em volta) e a análise usa o
    ato inteiro; se não achar (ou sem texto), usa só o excerto.
    """
    original = excerto
    posicao: int | None = None
    if texto_integral:
        posicao = localizar(excerto, termo, texto_integral)
        if posicao is not None:
            original = texto_integral
    dobrado, mapa = _dobrar_com_mapa(original)
    if posicao is None:
        posicao = dobrado.find(dobrar(termo))
        if posicao < 0:
            return None
    fim_termo = posicao + len(dobrar(termo))

    if not _sem_ruido_com_contexto(dobrado, posicao, fim_termo):
        return None

    inicio_janela = max(0, posicao - ANTES_ATO)
    cabecalhos = [
        (achado.start(), tipo)
        for tipo, padrao in _CABECALHOS
        for achado in padrao.finditer(dobrado, inicio_janela, fim_termo)
    ]
    if not cabecalhos:
        cabecalhos = [
            (achado.start(), "aviso_licitacao")
            for achado in _CABECALHO_FRACO.finditer(dobrado, inicio_janela, fim_termo)
        ]
    if not cabecalhos:
        return None
    inicio_ato, tipo = max(cabecalhos, key=lambda c: c[0])
    ruidos = [m.start() for m in _CABECALHOS_RUIDO.finditer(dobrado, inicio_ato, posicao)]
    if ruidos:
        return None

    paragrafo = _paragrafo(original, mapa, posicao)
    modalidade = _escolher(_MODALIDADE, dobrado, posicao, paragrafo, inicio_ato)
    processo = _escolher(_PROCESSO, dobrado, posicao, paragrafo, inicio_ato)
    sessao = _escolher(_SESSAO, dobrado, posicao, paragrafo, inicio_ato)
    objeto = _escolher(_OBJETO, dobrado, posicao, paragrafo, inicio_ato)

    ini_excerto = max(paragrafo[0], posicao - 300)
    excerto_final = _trecho_original(original, mapa, ini_excerto, fim_termo + 400)
    if len(excerto_final) > EXCERTO_MAX:
        excerto_final = excerto_final[:EXCERTO_MAX].rsplit(" ", 1)[0] + " …"
    texto_objeto = None
    if objeto is not None:
        fim_objeto = _FIM_OBJETO.search(dobrado, objeto.fim + 10, objeto.fim + OBJETO_MAX)
        texto_objeto = _trecho_original(
            original,
            mapa,
            objeto.fim,
            (objeto.fim + OBJETO_MAX) if fim_objeto is None else fim_objeto.start(),
        ).strip(" :-–—.;,")

    return Trecho(
        termo=termo,
        tipo=tipo,
        excerto=mascarar(excerto_final),
        processo=None if processo is None else (processo.grupos[0] or "").strip(".-") or None,
        modalidade=None if modalidade is None else _MODALIDADES_NOMES[modalidade.grupos[0] or ""],
        numero_modalidade=None
        if modalidade is None
        else re.sub(r"\s+", "", modalidade.grupos[1] or ""),
        data_sessao=None if sessao is None or tipo != "aviso_licitacao" else _data(sessao.grupos),
        objeto=None if not texto_objeto else mascarar(texto_objeto),
        inicio_ato=inicio_ato,
    )
