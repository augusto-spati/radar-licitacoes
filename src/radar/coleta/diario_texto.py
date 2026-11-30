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
from array import array
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date
from typing import Literal

from radar.comum.dados_pessoais import (
    CPF,
    mascarar_documentos,
    tem_documento,
    tem_marca_de_empresa,
)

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
ATO_MAX = 3000  # o ato acaba no próximo cabeçalho ou, sem ele, isto depois do termo

# ---------- dobra (minúsculas, sem acento, espaços colapsados) com mapa de posições ----------


@dataclass(frozen=True)
class TextoDobrado:
    """O texto original, o dobrado e, para cada caractere dobrado, a posição no original.

    Dobrado uma vez por diário (o coletor guarda e repassa): o mapa é `array('I')`, 4 bytes
    por caractere, e não uma tupla de ints (que custava ~90 MB por MB de texto).
    """

    original: str
    dobrado: str
    mapa: "array[int]"


def dobrar_texto(texto: str) -> TextoDobrado:
    saida: list[str] = []
    mapa = array("I")
    espaco = False
    for posicao, caractere in enumerate(texto):
        if caractere.isspace():
            if saida and not espaco:
                saida.append(" ")
                mapa.append(posicao)
            espaco = True
            continue
        espaco = False
        if caractere.isascii():
            saida.append(caractere.lower())
            mapa.append(posicao)
            continue
        for parte in unicodedata.normalize("NFKD", caractere):
            if unicodedata.combining(parte):
                continue
            saida.append(parte.lower())
            mapa.append(posicao)
    return TextoDobrado(texto, "".join(saida), mapa)


def dobrar(texto: str) -> str:
    return dobrar_texto(texto).dobrado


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
# Cabeçalhos de contratação, por tipo. Só valem como cabeçalho no começo de linha ou em caixa
# alta no original (`_eh_cabecalho`): "homologação" solta no meio do aviso não troca o tipo.
_CABECALHOS: tuple[tuple[TipoAviso, re.Pattern[str]], ...] = (
    ("ratificacao", re.compile(r"\b(?:termo de ratificacao|ratificacao d[aeo]|ratifico)\b")),
    (
        "homologacao",
        re.compile(
            r"\b(?:termo de homologacao|termo de adjudicacao|adjudicacao e homologacao"
            r"|homologacao e adjudicacao|resultado d[ae] (?:licitacao|julgamento|pregao"
            r"|concorrencia))\b"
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
# "Homologação" ou "Adjudicação" sozinha só é cabeçalho em caixa alta E no começo da linha:
# "Homologação: após a disputa" no corpo do aviso não troca o tipo.
_HOMOLOGACAO_SOLTA = re.compile(r"\b(?:homologacao|adjudicacao)\b")
# Cabeçalho fraco: modalidade com número solto ("Pregão Eletrônico nº 19/2026"). Também
# aparece dentro de extratos e homologações; só vale (como aviso) sem cabeçalho forte no ato.
_CABECALHO_FRACO = re.compile(
    r"(?:pregao|concorrencia|tomada de precos)(?: eletronic[oa]| presencial| publica)?"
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
# Título de norma ou de ato de pessoal com número ("PORTARIA Nº 455/2026", ou "Portaria nº
# 12/2026" no começo da linha): em caixa alta ou no começo da linha do original, porque a
# citação no corpo ("Lei nº 14.133/2021", "Portaria n.º 289/2026") aparece em todo ato.
_TITULO_RUIDO = re.compile(
    r"\b(?:lei|lei complementar|decreto|portaria|resolucao|deliberacao|instrucao normativa)"
    r"(?: municipal| [a-z]{2,5})?\s+" + _N + r"\d"
)
# Ruído em qualquer caixa: entre o cabeçalho de contratação e o termo, descarta o ato.
_CABECALHOS_RUIDO = re.compile(
    r"\b(?:concurso publico|processo seletivo|indicacao " + _N + r"\d|requerimento " + _N + r"\d"
    r"|solicitando|indico|intimacao " + _N + r"\d|auto de infracao|edital de convocacao"
    r"|sessao (?:ordinaria|extraordinaria)|reuniao (?:ordinaria|extraordinaria)"
    r"|conselho municipal|supressao de arvore|abertura de inscric|nomei[ao]|nomear|nomeacao"
    r"|exoner\w*|gratifica\w*|readapta\w*|contratacao temporaria|prazo determinado)"
)
# Ato de pessoal no ato do termo (antes ou depois dele): descarta. Trazem nome de pessoa
# física: nomeação, exoneração, designação, gratificação, posse, convocação, lotação,
# admissão, readaptação, contratação por prazo determinado, férias, servidor, candidato...
_PESSOAL = re.compile(
    r"\b(?:nomei[ao]|nomear|nomeacao|exoner\w*|design(?:a|o|ar|ada|ado|acao)|ferias"
    r"|servidor(?:a|es|as)?|candidat\w*|inscric(?:ao|oes)|aposentadoria|licenca[- ]premio"
    r"|gratifica\w*|posse|convoc\w*|lotad[oa]s?|lotacao|admiti\w*|admissao|readapta\w*"
    r"|funcionari[oa]s?|matricula|cargo em comissao|prazo determinado|contratacao temporaria"
    r"|funcao de)\b"
)
# Pessoa física contratada: CPF no ato, "pessoa física", ou "em favor de" seguido de nome
# sem marca de empresa (`_em_favor_de_pessoa`).
_PESSOA_FISICA = re.compile(r"\bpessoas? fisicas?\b")
# "fraude" só conta com contexto comercial de água: ligação, hidrômetro, medidor, consumo.
_CONTEXTO_FRAUDE = re.compile(r"\b(?:ligac\w*|hidrometros?|medidor\w*|consumo|agua)\b")
# Ruído colado no termo. Sem palavras soltas comuns em aviso ("Informações:", "demais dados no
# edital"): só as frases que marcam outra coisa.
_RUIDO_PERTO = re.compile(
    r"\b(?:oleos?|combustive(?:l|is)|gas|gases|vazamento de dados|dados pessoais"
    r"|vazamento de informac\w*|telhado|calhas?|embalage(?:m|ns)|frascos?|produto quimico"
    r"|ar das mangueiras|freios?|pneus?|tinta|residuos? infectante|bolsa|anvisa|lgpd"
    r"|cadeira|musculacao|academia|arvores?|especie|poda"
    # cláusula anticorrupção ("não praticar fraude ou corrupção", Lei 12.846)
    r"|corrupcao|anticorrupcao|conluio|12\.846"
    # rede de TI
    r"|rede logica|rede de dados|rede de computadores|computadores|cabeamento|fibra optica"
    r"|telefonia|wi-fi|internet|informatica)\b"
)
# "raízes" só é ruído fora de desobstrução (a de Birigui era supressão de árvore).
_RAIZES = re.compile(r"\braizes\b")
_DESOBSTRUCAO = re.compile(r"\bdesobstru\w*")
# Compra de peça para hidrômetro (lacre, tubete, caixa) não é serviço da linha.
_PECAS_HIDROMETRO = re.compile(
    r"\b(?:pecas|lacres?|tubetes?|reposicao|caixas? (?:de protecao|para hidrometros?)|kit)\b"
)
# Contexto de saneamento: só termos fortes. "água" solta, "autarquia", "ramal" (do telefone),
# "perdas", "ete" e "eta" não valem.
_SANEAMENTO = re.compile(
    r"\b(?:saae|semae|daae|daev|dae|sabesp|sanepar|copasa|compesa|caesb|sanasa|saneamento"
    r"|aguas? e esgotos?|esgotos?|esgotamento sanitario|abastecimento(?: de agua| publico)?"
    r"|rede (?:de |publica de )?(?:agua|esgotos?|distribuicao)|redes de (?:agua|esgotos?)"
    r"|rede coletora|ligac(?:ao|oes) de (?:agua|esgoto)|ramal (?:predial|de agua|de esgoto)"
    r"|hidrometros?|adutoras?|cavaletes?|macromedi\w*|pitometria|estacao elevatoria"
    r"|estacao de tratamento)\b"
)
# Órgão de saneamento (casamento: aviso de autarquia não casa com edital da prefeitura). Vale
# para o `orgao_nome` do edital.
ORGAO_SANEAMENTO = re.compile(
    r"\b(?:saae|semae|daae|daev|dae|sabesp|sanepar|copasa|compesa|caesb|sanasa"
    r"|servico autonomo|departamento (?:autonomo )?de aguas?|aguas? e esgotos?|saneamento)\b"
)
# Lista de permissão do órgão do cabeçalho: só estes rótulos fixos são gravados e mostrados.
ORGAO_NAO_IDENTIFICADO = "órgão não identificado"
ORGAOS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(padrao), rotulo)
    for padrao, rotulo in (
        (r"\bsaae\b", "SAAE"),
        (r"\bsemae\b", "SEMAE"),
        (r"\bdaae\b", "DAAE"),
        (r"\bdaev\b", "DAEV"),
        (r"\bdae\b", "DAE"),
        (r"\bsabesp\b", "Sabesp"),
        (r"\bsanepar\b", "Sanepar"),
        (r"\bcopasa\b", "Copasa"),
        (r"\bcompesa\b", "Compesa"),
        (r"\bcaesb\b", "Caesb"),
        (r"\bsanasa\b", "Sanasa"),
        (r"\bservico autonomo de aguas? e esgotos?\b", "Serviço Autônomo de Água e Esgoto"),
        (r"\bdepartamento (?:autonomo )?de aguas? e esgotos?\b", "Departamento de Água e Esgoto"),
        (r"\bautarquia municipal\b", "Autarquia municipal"),
        (r"\bprefeitura (?:municipal|da estancia|do municipio)\b", "Prefeitura Municipal"),
        (r"\bcamara municipal\b", "Câmara Municipal"),
        (r"\bsecretaria municipal\b", "Secretaria Municipal"),
    )
)
ORGAOS_DE_SANEAMENTO = frozenset(
    {
        "SAAE",
        "SEMAE",
        "DAAE",
        "DAEV",
        "DAE",
        "Sabesp",
        "Sanepar",
        "Copasa",
        "Compesa",
        "Caesb",
        "Sanasa",
        "Serviço Autônomo de Água e Esgoto",
        "Departamento de Água e Esgoto",
    }
)
_CNPJ_FORMATADO = re.compile(r"(?<!\d)\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}(?!\d)")
# Rótulos de contratado: o nome que vem depois tem de ter marca de empresa (senão é pessoa
# física e o ato não é gravado), e o CNPJ logo depois deles não é o do órgão.
_ROTULO_CONTRATADO = re.compile(
    r"\b(?:contratad[oa]s?|favorecid[oa]s?|credor(?:a|es)?|beneficiari[oa]s?|adjudicad[oa]s?"
    r"|vencedor(?:a|es)?|empresa|mei|em favor d[aeo]s?|locador(?:a)?|proprietari[oa])\b"
)
_CONTRATADO = re.compile(
    r"\b(?:contratad[oa]|favorecid[oa]|credor(?:a)?|beneficiari[oa]|adjudicad[oa] (?:a|ao|a)"
    r"|em favor d[aeo]s?|locador(?:a)?|proprietari[oa])\s*:?\s*"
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
# Número do contrato ou da ata (o extrato sem processo ainda tem ele).
_CONTRATO = re.compile(
    r"\b(?:contrato|ata de registro de precos?|ata|termo aditivo)\s+" + _N + r"(\d+\s*/\s*\d{2,4})"
)
_DATA = r"(\d{1,2})/(\d{1,2})/(\d{4})|(\d{1,2}) de (" + "|".join(_MESES) + r") de (\d{4})"
# Data da sessão: só de sessão, abertura ou disputa. O encerramento das propostas só vale sem
# elas; o recebimento das propostas nunca.
_SESSAO = re.compile(
    r"\b(?:sessao(?: publica)?|abertura(?: das propostas| da sessao| dos envelopes)?|disputa"
    r"|realizar-se-a)[^.;]{0,80}?(?:" + _DATA + r")"
)
_SESSAO_ENCERRAMENTO = re.compile(r"\bencerramento[^.;]{0,60}?(?:" + _DATA + r")")
_OBJETO = re.compile(r"\bobjeto\s*:?\s*")
# Onde o objeto acaba: fim de frase ou o próximo rótulo do extrato.
_FIM_OBJETO = re.compile(
    r"\.\s|;|\s[-–—]\s|\b(?:contratante|contratada|contratado|valor|vigencia|prazo|modalidade"
    r"|data|assinatura|edital disponivel|fundamento)\b"
)
OBJETO_MAX = 300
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
    processo: str | None
    modalidade: str | None
    numero_modalidade: str | None
    numero_contrato: str | None
    data_sessao: date | None
    # Objeto do diário (dobrado), só para o casamento em memória: nunca gravado nem mostrado.
    objeto_casamento: str | None
    # Órgão do cabeçalho (rótulo da lista `ORGAOS` ou "órgão não identificado") e CNPJ dele.
    orgao: str
    orgao_cnpj: str | None
    # Posição do cabeçalho do ato no texto: duas ocorrências no mesmo ato são o mesmo aviso
    # (só dentro de um diário e de uma rodada; não entra na chave).
    inicio_ato: int
    # A análise usou o texto integral do diário (e não só o excerto da API)?
    no_texto_integral: bool = False


@dataclass(frozen=True)
class _Achado:
    inicio: int
    fim: int
    grupos: tuple[str | None, ...]


def _como_dobrado(texto: str | TextoDobrado) -> TextoDobrado:
    return texto if isinstance(texto, TextoDobrado) else dobrar_texto(texto)


def termo_no_texto(texto: str, termos: list[str]) -> tuple[str, int] | None:
    """O primeiro termo (pela posição) que aparece no texto, e a posição dele no texto dobrado."""
    dobrado = dobrar(texto)
    melhor: tuple[str, int] | None = None
    for termo in termos:
        achado = re.search(r"\b" + re.escape(dobrar(termo)) + r"\b", dobrado)
        if achado and (melhor is None or achado.start() < melhor[1]):
            melhor = (termo, achado.start())
    return melhor


def localizar(excerto: str, termo: str, texto: str | TextoDobrado) -> int | None:
    """Posição (no texto dobrado) do termo do excerto dentro do texto integral do diário.

    Procura o termo com um pedaço do excerto em volta (do maior para o menor); se nada bate e
    o termo aparece uma vez só no diário, fica essa.
    """
    excerto_d = dobrar(excerto)
    termo_d = dobrar(termo)
    texto_d = _como_dobrado(texto).dobrado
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


def _caixa_alta(t: TextoDobrado, ini: int, fim: int) -> bool:
    trecho = t.original[t.mapa[ini] : t.mapa[max(ini, fim - 1)] + 1]
    # Só letras com caixa: o "º" de "Nº" é letra sem maiúscula.
    letras = [c for c in trecho if c.lower() != c.upper()]
    return bool(letras) and all(c.isupper() for c in letras)


def _eh_cabecalho(t: TextoDobrado, ini: int, fim: int) -> bool:
    """Começo de linha (ou do texto) ou caixa alta no original."""
    origem = t.mapa[ini]
    inicio_linha = t.original.rfind("\n", 0, origem) + 1
    return t.original[inicio_linha:origem].strip() == "" or _caixa_alta(t, ini, fim)


def _no_comeco_da_linha(t: TextoDobrado, ini: int) -> bool:
    origem = t.mapa[ini]
    inicio_linha = t.original.rfind("\n", 0, origem) + 1
    return t.original[inicio_linha:origem].strip() == ""


def _cabecalhos_fortes(t: TextoDobrado, ini: int, fim: int) -> list[tuple[int, TipoAviso]]:
    fortes: list[tuple[int, TipoAviso]] = [
        (m.start(), tipo)
        for tipo, padrao in _CABECALHOS
        for m in padrao.finditer(t.dobrado, ini, fim)
        if _eh_cabecalho(t, m.start(), m.end())
    ]
    fortes += [
        (m.start(), "homologacao")
        for m in _HOMOLOGACAO_SOLTA.finditer(t.dobrado, ini, fim)
        if _no_comeco_da_linha(t, m.start()) and _caixa_alta(t, *m.span())
    ]
    return fortes


def _ruidos(t: TextoDobrado, ini: int, fim: int) -> list[int]:
    titulos = [
        m.start()
        for m in _TITULO_RUIDO.finditer(t.dobrado, ini, fim)
        if _eh_cabecalho(t, m.start(), m.end())
    ]
    return titulos + [m.start() for m in _CABECALHOS_RUIDO.finditer(t.dobrado, ini, fim)]


def _paragrafo(t: TextoDobrado, posicao: int) -> tuple[int, int]:
    """Início e fim (no texto dobrado) do parágrafo do original que contém `posicao`.

    Parágrafo = entre linhas em branco. Texto sem linha em branco (o excerto) vira uma janela
    de 400 caracteres para cada lado.
    """
    origem = t.mapa[posicao]
    antes = t.original.rfind("\n\n", 0, origem)
    depois = t.original.find("\n\n", origem)
    if antes < 0 and depois < 0:
        return max(0, posicao - 400), min(len(t.mapa), posicao + 400)
    ini_o = 0 if antes < 0 else antes
    fim_o = len(t.original) if depois < 0 else depois
    return bisect_left(t.mapa, ini_o), bisect_left(t.mapa, fim_o)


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


def _data_sessao(
    dobrado: str, termo: int, paragrafo: tuple[int, int], ato: int, fim_ato: int
) -> date | None:
    """Sessão, abertura ou disputa: no parágrafo, a maior data (a sessão vem depois do
    recebimento); fora dele, a mais próxima no ato. Sem elas, o encerramento das propostas."""
    for padrao in (_SESSAO, _SESSAO_ENCERRAMENTO):
        datas = [d for a in _achados(padrao, dobrado, *paragrafo) if (d := _data(a.grupos))]
        if datas:
            return max(datas)
        achado = _escolher(padrao, dobrado, termo, (termo, termo), ato)
        if achado is not None and achado.inicio < fim_ato:
            return _data(achado.grupos)
    return None


def _trecho_original(t: TextoDobrado, ini: int, fim: int) -> str:
    if not t.mapa:
        return ""
    ini_o = t.mapa[max(0, min(ini, len(t.mapa) - 1))]
    fim_o = t.mapa[max(0, min(fim, len(t.mapa)) - 1)] + 1
    return " ".join(t.original[ini_o:fim_o].split())


def mascarar(texto: str) -> str:
    """Tira CPF (qualquer grafia) e RG do texto guardado (`radar.comum.dados_pessoais`)."""
    return mascarar_documentos(texto)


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


def _sem_ruido_com_contexto(termo: str, dobrado: str, posicao: int, fim_termo: int) -> bool:
    ini, fim = max(0, posicao - PERTO_RUIDO), fim_termo + PERTO_RUIDO
    if _RUIDO_PERTO.search(dobrado, ini, fim):
        return False
    if _RAIZES.search(dobrado, ini, fim) and not _DESOBSTRUCAO.search(dobrado, ini, fim):
        return False
    termo_d = dobrar(termo)
    if "hidrometro" in termo_d and _PECAS_HIDROMETRO.search(dobrado, ini, fim):
        return False
    if "fraude" in termo_d and not _CONTEXTO_FRAUDE.search(dobrado, ini, fim):
        return False
    perto = (max(0, posicao - PERTO_SANEAMENTO), fim_termo + PERTO_SANEAMENTO)
    return bool(_SANEAMENTO.search(dobrado, *perto))


def pode_ser_aviso(termo: str, texto: str) -> bool:
    """O termo está no texto, sem ruído colado e com contexto de saneamento por perto?

    É o pré-filtro antes de baixar o texto integral do diário: o excerto sozinho quase nunca
    traz o cabeçalho do ato, então não dá para exigir o cabeçalho aqui.
    """
    dobrado = dobrar(texto)
    termo_d = dobrar(termo)
    posicao = dobrado.find(termo_d)
    if posicao < 0:
        return False
    return _sem_ruido_com_contexto(termo, dobrado, posicao, posicao + len(termo_d))


def _pessoa_fisica_contratada(t: TextoDobrado, ini: int, fim: int, tipo: TipoAviso) -> bool:
    """O ato contrata ou cita pessoa física: CPF ou documento, "pessoa física", ou um rótulo de
    contratado ("Contratado:", "em favor de", "Favorecido", "Credor", "Adjudicado a"...) com nome
    sem marca de empresa. O aviso de licitação sem documento é a exceção (ele pode dizer
    "vedada a participação de pessoa física")."""
    original = _trecho_original(t, ini, fim)
    documento = tem_documento(original)
    if tipo == "aviso_licitacao" and not documento:
        return False
    if documento or _PESSOA_FISICA.search(t.dobrado, ini, fim):
        return True
    for m in _CONTRATADO.finditer(t.dobrado, ini, fim):
        seguinte = _trecho_original(t, m.end(), min(fim, m.end() + 80))
        nome = re.split(r"[,;.(]|\bcnpj\b|\bvalor\b|\bobjeto\b", seguinte, flags=re.I)[0]
        # MEI é pessoa física (a razão social é o nome do titular), mesmo com CNPJ.
        if not tem_marca_de_empresa(nome) or _MEI.search(nome):
            return True
    return False


_MEI = re.compile(r"\bMEI\b|microempreendedor individual", re.IGNORECASE)


# Números só no formato número/ano (o processo também aceita o número do SEI): o que não casa
# fica nulo, para nunca levar um documento ("Processo nº 123.456.789-01") ou outro número.
_NUMERO_ANO = re.compile(r"\d{1,6}(?:[.\-]\d{1,6}){0,2}/(?:\d{4}|\d{2})")


def _numero(achado: _Achado | None, grupo: int) -> str | None:
    if achado is None:
        return None
    valor = re.sub(r"\s+", "", achado.grupos[grupo] or "").strip(".-")
    if not _NUMERO_ANO.fullmatch(valor) or CPF.search(valor):
        return None
    digitos = re.sub(r"\D", "", valor.partition("/")[0])
    return valor if len(digitos) <= 10 else None


def orgao_do_ato(t: TextoDobrado, inicio_ato: int, fim_ato: int) -> str:
    """O órgão público do cabeçalho do ato, por lista de permissão (`ORGAOS`); fora dela,
    "órgão não identificado". Procura no começo do ato e nas linhas logo antes do cabeçalho."""
    janela = t.dobrado[max(0, inicio_ato - 300) : min(fim_ato, inicio_ato + 600)]
    achados = [(m.start(), rotulo) for padrao, rotulo in ORGAOS for m in padrao.finditer(janela)]
    if not achados:
        return ORGAO_NAO_IDENTIFICADO
    return min(achados, key=lambda a: abs(a[0] - (inicio_ato - max(0, inicio_ato - 300))))[1]


def cnpj_do_orgao(t: TextoDobrado, inicio_ato: int, fim_ato: int) -> str | None:
    """O CNPJ do órgão: formatado (00.000.000/0000-00), dentro do ato, e não logo depois de
    rótulo de contratado (o de MEI é de pessoa física)."""
    for m in _CNPJ_FORMATADO.finditer(t.dobrado, inicio_ato, fim_ato):
        antes = t.dobrado[max(inicio_ato, m.start() - 120) : m.start()]
        if _ROTULO_CONTRATADO.search(antes):
            continue
        return re.sub(r"\D", "", m.group(0))
    return None


def analisar_trecho(
    termo: str, excerto: str, texto_integral: str | TextoDobrado | None = None
) -> Trecho | None:
    """O aviso de contratação que o termo marca, ou None se for ruído.

    Com `texto_integral` (de preferência já dobrado, uma vez por diário), o termo é procurado
    nele pelo excerto em volta e a análise usa o ato inteiro; se não achar (ou sem texto), usa
    só o excerto.
    """
    t: TextoDobrado | None = None
    posicao: int | None = None
    if texto_integral:
        integral = _como_dobrado(texto_integral)
        posicao = localizar(excerto, termo, integral)
        if posicao is not None:
            t = integral
    if t is None or posicao is None:
        t = dobrar_texto(excerto)
        posicao = t.dobrado.find(dobrar(termo))
        if posicao < 0:
            return None
    dobrado = t.dobrado
    fim_termo = posicao + len(dobrar(termo))

    if not _sem_ruido_com_contexto(termo, dobrado, posicao, fim_termo):
        return None

    inicio_janela = max(0, posicao - ANTES_ATO)
    cabecalhos = _cabecalhos_fortes(t, inicio_janela, fim_termo)
    if not cabecalhos:
        cabecalhos = [
            (m.start(), "aviso_licitacao")
            for m in _CABECALHO_FRACO.finditer(dobrado, inicio_janela, fim_termo)
        ]
    if not cabecalhos:
        return None
    inicio_ato, tipo = max(cabecalhos, key=lambda c: c[0])
    if _ruidos(t, inicio_ato, posicao):
        return None
    # O ato acaba no próximo cabeçalho (de contratação ou de ruído) depois do termo, e o
    # parágrafo do termo não passa do começo nem do fim do ato.
    limite = min(len(dobrado), fim_termo + ATO_MAX)
    seguintes = [p for p, _ in _cabecalhos_fortes(t, fim_termo, limite)]
    fim_ato = min([limite, *seguintes, *_ruidos(t, fim_termo, limite)])
    ini_par, fim_par = _paragrafo(t, posicao)
    paragrafo = (max(ini_par, inicio_ato), min(fim_par, fim_ato))
    if _PESSOAL.search(dobrado, inicio_ato, fim_ato):
        return None
    if _pessoa_fisica_contratada(t, inicio_ato, fim_ato, tipo):
        return None

    modalidade = _escolher(_MODALIDADE, dobrado, posicao, paragrafo, inicio_ato)
    processo = _escolher(_PROCESSO, dobrado, posicao, paragrafo, inicio_ato)
    contrato = _escolher(_CONTRATO, dobrado, posicao, paragrafo, inicio_ato)
    objeto = _escolher(_OBJETO, dobrado, posicao, paragrafo, inicio_ato)
    data_sessao = (
        _data_sessao(dobrado, posicao, paragrafo, inicio_ato, fim_ato)
        if tipo == "aviso_licitacao"
        else None
    )

    # O objeto do diário só serve ao casamento, em memória: nunca é gravado nem mostrado.
    objeto_casamento = None
    if objeto is not None and objeto.fim < fim_ato:
        teto = min(objeto.fim + OBJETO_MAX, fim_ato)
        fim_objeto = _FIM_OBJETO.search(dobrado, objeto.fim + 10, teto)
        objeto_casamento = dobrado[objeto.fim : teto if fim_objeto is None else fim_objeto.start()]

    return Trecho(
        termo=termo,
        tipo=tipo,
        processo=_numero(processo, 0),
        modalidade=None if modalidade is None else _MODALIDADES_NOMES[modalidade.grupos[0] or ""],
        numero_modalidade=_numero(modalidade, 1),
        numero_contrato=_numero(contrato, 0),
        data_sessao=data_sessao,
        objeto_casamento=objeto_casamento,
        orgao=orgao_do_ato(t, inicio_ato, fim_ato),
        orgao_cnpj=cnpj_do_orgao(t, inicio_ato, fim_ato),
        inicio_ato=inicio_ato,
        no_texto_integral=t.original is not excerto,
    )
