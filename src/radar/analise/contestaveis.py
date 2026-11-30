"""Pontos contestáveis de um edital: detecção determinística sobre um catálogo fechado.

Sem IA e sem custo: as regras leem as exigências já extraídas e os dados do edital, e só citam
o que está em `config/catalogo_contestaveis.toml`. A minuta (`radar.analise.minuta_contestaveis`)
é montada por template com as mesmas entradas.

As exigências entram como o JSON gravado em `analise_edital.exigencias` (ou um `Exigencias`).
As regras preferem os campos estruturados da extração (`visita_tecnica.valor`,
`indices_contabeis[].operador`, `qualificacao_pessoal[].valor`, `percentual` do capital...).
Onde só há texto, leem o `trecho` literal do edital, frase a frase, e nunca `descricao` ou
`observacao` (texto da IA); frase com negação, alternativa ou sentido ambíguo não dispara.
Campo ausente ou em formato inesperado também não.

Toda regra confere que o trecho é de HABILITAÇÃO e fala do assunto da entrada: cláusula de
execução, segurança do trabalho, medição, penalidade ou reajuste que a extração tenha posto
no campo errado não vira ponto (auditorias de 2026-11-30; o caso de origem foi "cabos de aço
com mais de 5% de fios partidos" classificado como atestado).
"""

import re
import tomllib
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation
from importlib import resources
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from radar.analise.medicao import campos_medidos, medido
from radar.analise.normalizacao import base_do_percentual, classe_da_vedacao_de_consorcio

# Os dois regimes que o catálogo conhece (chaves de força, prazo e texto)...
Regime = Literal["lei_14133", "lei_13303"]
REGIMES: tuple[Regime, ...] = get_args(Regime)
# ...e o que se sabe do órgão do edital: quando não dá para dizer, não se presume nenhum.
RegimeDoEdital = Literal["lei_14133", "lei_13303", "nao_identificado"]
Forca = Literal["forte", "media", "fraca"]
# De onde vem o argumento: limite escrito na lei que rege a contratação, entendimento do TCU
# (súmula ou acórdão, em geral firmado sob a lei anterior) ou analogia com a Lei 14.133/2021
# (estatais). É o que a tela mostra no lugar de "tese forte/média".
Origem = Literal["lei", "tcu", "analogia"]
StatusCitacao = Literal["verificado", "secundario"]
TipoPedido = Literal["impugnacao", "esclarecimento"]
OrigemRegime = Literal["fonte", "nome_orgao", "padrao"]
DataDaSessao = Literal["abertura", "encerramento"]
OrigemSessao = Literal["abertura", "encerramento", "mais_cedo"]

AVISO_PRAZO = (
    "Estimativa. A contagem tira sábados, domingos, feriados nacionais, segunda e terça de"
    " Carnaval e Corpus Christi; não conhece feriado estadual ou municipal nem o expediente do"
    " órgão. Há leitura mais restritiva da contagem regressiva, que antecipa o limite em um dia"
    " útil: protocole até a data segura, em horário de expediente. O edital prevalece."
)
AVISO_PRAZO_ESTATAL = (
    " Nas estatais, o prazo de {dias} dias úteis antes da data fixada para a ocorrência do"
    " certame é o da impugnação ({fundamento}); o prazo do pedido de esclarecimento e o canal"
    " de protocolo são os do regulamento interno da empresa e do edital, que prevalecem."
)
AVISO_PRAZO_SEM_REGIME = (
    " O Radar não identificou se o órgão é estatal. Se for empresa pública ou sociedade de"
    " economia mista, o prazo é de {dias_estatal} dias úteis antes da data fixada para a"
    " ocorrência do certame ({fundamento_estatal}); se for administração direta, autarquia ou"
    " fundação, de {dias_direta} dias úteis ({fundamento_direta}). O limite e a data segura"
    " usam o mais restritivo. Confirme o regime no edital."
)
AVISO_PRAZO_LIDO_A_CONFERIR = (
    " A IA leu no edital um prazo de impugnação que ainda não tem acerto medido: o limite acima"
    " é o legal; confira o do edital no trecho."
)
AVISO_PRAZO_EDITAL_MAIS_CURTO = (
    " O trecho do edital indica menos antecedência que o prazo legal considerado; o Radar"
    " manteve o legal, mais restritivo. Confira no edital."
)


# Ponto que se apoia em campo lido pela IA sem acerto medido (`radar.analise.medicao`).
AVISO_NAO_MEDIDO = (
    "Hipótese a conferir: o dado foi lido pela IA e ainda não tem acerto medido. Se a leitura"
    " estiver certa:"
)
# Argumento do ponto contido: não pede nada nem cita fundamento (o Radar não decidiu).
TEXTO_NAO_MEDIDO = (
    "O Radar apontou este ponto a partir de um dado que a IA leu no edital e cuja leitura ainda"
    " não tem acerto medido. Antes de qualquer pedido, confira no edital o trecho transcrito e"
    " os valores do resumo; se o edital disser mesmo isso, avalie o pedido com os fundamentos"
    " do catálogo. Se não disser, não há o que contestar."
)


AVISO_RESSALVA_A_CONFERIR = (
    "(As decisões citadas nesta ressalva estão a conferir no inteiro teor: o Radar não leu o"
    " texto integral.)"
)


class CatalogoInvalido(ValueError):
    """O catálogo não fecha: chave solta, regra desconhecida, citação fora do catálogo."""


# --------------------------------------------------------------------------------------------
# Catálogo
# --------------------------------------------------------------------------------------------


class Citacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chave: str
    tipo: Literal["lei", "sumula", "acordao"]
    status: StatusCitacao
    resumo: str
    fonte: str
    verificado_em: date
    lei: str | None = None
    artigo: str | None = None
    # "§ 2º", "inciso I", "caput".
    dispositivo: str | None = None
    tribunal: str | None = None
    numero: str | None = None
    ano: str | None = None
    colegiado: str | None = None
    # Vazio: vale em todo regime (a Lei 14.133, nas estatais, só como analogia).
    regimes: list[Regime] = []

    def texto(self) -> str:
        """A citação por extenso, sempre montada daqui (nunca escrita à mão)."""
        if self.tipo == "lei":
            if self.dispositivo:
                return f"art. {self.artigo}, {self.dispositivo}, da Lei nº {self.lei}"
            return f"art. {self.artigo} da Lei nº {self.lei}"
        if self.tipo == "sumula":
            return f"Súmula {self.tribunal} nº {self.numero}"
        return f"Acórdão {self.tribunal} nº {self.numero}/{self.ano}-{self.colegiado}"

    def vale_em(self, regime: str) -> bool:
        return not self.regimes or regime in self.regimes


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    titulo: str
    # Título do ponto condicional (hipótese a conferir): nunca afirma o que não foi apurado.
    titulo_condicional: str | None = None
    # Título do ponto que se apoia em dado lido pela IA sem acerto medido (hipótese). Sem ele,
    # "A conferir: " + `titulo`.
    titulo_nao_medido: str | None = None
    regra: str
    condicao: str
    tipo_pedido: TipoPedido
    aplicabilidade: list[Regime]
    forca: dict[Regime, Forca]
    origem: dict[Regime, Origem]
    parametros: dict[str, Any] = {}
    fundamentos: list[str]
    # Decisões que limitam a tese (jurisprudência contrária, exceção legal): só a `ressalva`
    # as cita, e ela aparece nas notas internas da minuta e na tela, nunca na peça.
    contrarios: list[str] = []
    ressalva: str | None = None
    texto_modelo: str
    texto_modelo_13303: str | None = None
    texto_condicional: str | None = None
    texto_condicional_13303: str | None = None

    def modelo_para(self, regime: str, condicional: bool = False) -> str | None:
        estatal = regime == "lei_13303"
        if condicional:
            proprio = self.texto_condicional_13303 if estatal else None
            return proprio or self.texto_condicional
        return (self.texto_modelo_13303 if estatal else None) or self.texto_modelo


class ConfigRegimes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Estatais fora da lista compartilhada (`radar/editais/estatais.toml`), por nome.
    orgaos_13303: list[str]
    padroes_orgao_13303: list[str]
    # Administração direta, autarquias e fundações, pelo nome.
    padroes_orgao_14133: list[str]
    leis: dict[Regime, str]


class Estatais(BaseModel):
    """A lista explícita de estatais, compartilhada com `radar.editais` (uma fonte só da
    verdade): fontes que são portal de estatal e siglas procuradas no nome do órgão."""

    model_config = ConfigDict(extra="forbid")

    fontes: list[str]
    siglas: list[str]


class PrazoDoRegime(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dias_uteis_antes: int = Field(ge=1, le=30)
    fundamento: str


class ConfigPrazo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    margem_segura_dias_uteis: int = Field(ge=0, le=5)
    regimes: dict[Regime, PrazoDoRegime]
    sessao_por_fonte: dict[str, DataDaSessao]


class Catalogo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    versao: str
    regimes: ConfigRegimes
    prazo: ConfigPrazo
    estatais: Estatais
    citacoes: dict[str, Citacao]
    entradas: list[Entrada]

    def entrada(self, id_entrada: str) -> Entrada:
        return next(e for e in self.entradas if e.id == id_entrada)


_CAMPO_FORMATO = re.compile(r"\{([^{}]*)\}")
_CIT = re.compile(r"^cit\[([^\]]+)\]$")


def _chaves_citadas(texto: str) -> list[str]:
    return [m[1] for campo in _CAMPO_FORMATO.findall(texto) if (m := _CIT.match(campo))]


def _conferir_citacao(citacao: Citacao) -> None:
    exigidos = {
        "lei": ("lei", "artigo"),
        "sumula": ("tribunal", "numero"),
        "acordao": ("tribunal", "numero", "ano", "colegiado"),
    }[citacao.tipo]
    faltam = [campo for campo in exigidos if not getattr(citacao, campo)]
    if faltam:
        raise CatalogoInvalido(f"citação {citacao.chave}: falta {', '.join(faltam)}")
    # O resumo vai para a minuta ao lado da citação: não pode trazer outra citação dentro.
    if _SUSPEITO.search(citacao.resumo) or _SIGLA.search(citacao.resumo):
        raise CatalogoInvalido(f"citação {citacao.chave}: o resumo traz citação escrita à mão")


def _conferir_entrada(entrada: Entrada, catalogo: Catalogo) -> None:
    if entrada.regra not in REGRAS:
        raise CatalogoInvalido(f"entrada {entrada.id}: regra desconhecida {entrada.regra!r}")
    soltas = [chave for chave in entrada.fundamentos if chave not in catalogo.citacoes]
    if soltas:
        raise CatalogoInvalido(f"entrada {entrada.id}: citação fora do catálogo: {soltas}")
    if set(entrada.forca) != set(entrada.aplicabilidade):
        raise CatalogoInvalido(f"entrada {entrada.id}: `forca` e `aplicabilidade` não batem")
    if set(entrada.origem) != set(entrada.aplicabilidade):
        raise CatalogoInvalido(f"entrada {entrada.id}: `origem` e `aplicabilidade` não batem")
    if entrada.texto_condicional and not entrada.titulo_condicional:
        raise CatalogoInvalido(
            f"entrada {entrada.id}: texto condicional sem `titulo_condicional` (o título"
            " afirmativo não serve a uma hipótese)"
        )
    # Pedido de esclarecimento não afirma o que o Radar não apurou (ele não vê o processo).
    if entrada.tipo_pedido == "esclarecimento" and "sem justificativa" in entrada.titulo.lower():
        raise CatalogoInvalido(
            f'entrada {entrada.id}: título de esclarecimento afirma "sem justificativa"'
        )
    _conferir_ressalva(entrada, catalogo)
    textos = [
        (regime, texto)
        for regime in entrada.aplicabilidade
        for condicional in (False, True)
        if (texto := entrada.modelo_para(regime, condicional))
    ]
    for regime, texto in textos:
        for chave in _chaves_citadas(texto):
            citacao = catalogo.citacoes.get(chave)
            if citacao is None or chave not in entrada.fundamentos:
                raise CatalogoInvalido(
                    f"entrada {entrada.id}: o texto cita {chave!r}, fora de `fundamentos`"
                )
            # O argumento só afirma o que foi conferido na fonte.
            if citacao.status != "verificado":
                raise CatalogoInvalido(
                    f"entrada {entrada.id}: o texto cita {chave!r}, que não é verificada"
                )
            if not citacao.vale_em(regime):
                raise CatalogoInvalido(
                    f"entrada {entrada.id}: {chave!r} não vale no regime {regime}"
                )
        # Fora dos marcadores, o texto-modelo não pode trazer citação escrita à mão.
        solto = _CAMPO_FORMATO.sub(" ", texto)
        if _SUSPEITO.search(solto) or _SIGLA.search(solto):
            raise CatalogoInvalido(
                f"entrada {entrada.id}: citação escrita à mão no texto-modelo; use {{cit[chave]}}"
            )
        # Lei que não rege o regime só entra como analogia, e dita como tal.
        de_outra_lei = [
            chave
            for chave in _chaves_citadas(texto)
            if catalogo.citacoes[chave].tipo == "lei"
            and catalogo.citacoes[chave].lei != catalogo.regimes.leis[regime]
        ]
        if de_outra_lei and "analogia" not in texto:
            raise CatalogoInvalido(
                f"entrada {entrada.id}: no regime {regime}, {de_outra_lei} só como analogia"
            )
    for titulo in (entrada.titulo, entrada.titulo_condicional or ""):
        if _SUSPEITO.search(titulo) or _SIGLA.search(titulo):
            raise CatalogoInvalido(f"entrada {entrada.id}: citação escrita à mão no título")


def _conferir_ressalva(entrada: Entrada, catalogo: Catalogo) -> None:
    soltas = [chave for chave in entrada.contrarios if chave not in catalogo.citacoes]
    if soltas:
        raise CatalogoInvalido(f"entrada {entrada.id}: citação fora do catálogo: {soltas}")
    if entrada.contrarios and not entrada.ressalva:
        raise CatalogoInvalido(f"entrada {entrada.id}: `contrarios` sem `ressalva`")
    if not entrada.ressalva:
        return
    # A ressalva fica nas notas internas: pode citar o que ainda está "a conferir", mas só o
    # que é da entrada, e nunca à mão.
    permitidas = {*entrada.fundamentos, *entrada.contrarios}
    for chave in _chaves_citadas(entrada.ressalva):
        if chave not in permitidas:
            raise CatalogoInvalido(
                f"entrada {entrada.id}: a ressalva cita {chave!r}, fora da entrada"
            )
    solto = _CAMPO_FORMATO.sub(" ", entrada.ressalva)
    if _SUSPEITO.search(solto) or _SIGLA.search(solto):
        raise CatalogoInvalido(
            f"entrada {entrada.id}: citação escrita à mão na ressalva; use {{cit[chave]}}"
        )


def _estatais_compartilhadas() -> bytes:
    """`radar/editais/estatais.toml`, lido como arquivo do pacote: `analise` não importa
    `editais`, só lê a mesma lista."""
    return resources.files("radar").joinpath("editais", "estatais.toml").read_bytes()


def ler_catalogo(conteudo: bytes, estatais: bytes | None = None) -> Catalogo:
    dados = tomllib.loads(conteudo.decode("utf-8"))
    dados["estatais"] = tomllib.loads((estatais or _estatais_compartilhadas()).decode("utf-8"))
    dados["citacoes"] = {
        chave: {**valor, "chave": chave} for chave, valor in dados.get("citacoes", {}).items()
    }
    catalogo = Catalogo.model_validate(dados)
    for citacao in catalogo.citacoes.values():
        _conferir_citacao(citacao)
    if set(catalogo.prazo.regimes) != set(REGIMES):
        raise CatalogoInvalido("prazo: falta o prazo de algum regime")
    for regime, prazo in catalogo.prazo.regimes.items():
        base = catalogo.citacoes.get(prazo.fundamento)
        if base is None or base.status != "verificado" or not base.vale_em(regime):
            raise CatalogoInvalido(f"prazo {regime}: fundamento ausente ou não verificado")
    for padrao in [
        *catalogo.regimes.padroes_orgao_13303,
        *catalogo.regimes.padroes_orgao_14133,
    ]:
        try:
            re.compile(padrao)
        except re.error as erro:
            raise CatalogoInvalido(f"regimes: padrão inválido {padrao!r}") from erro
    ids = [e.id for e in catalogo.entradas]
    if len(ids) != len(set(ids)):
        raise CatalogoInvalido("id de entrada repetido")
    for entrada in catalogo.entradas:
        _conferir_entrada(entrada, catalogo)
    return catalogo


def carregar_catalogo(caminho: Path) -> Catalogo:
    """Lê e confere o catálogo; qualquer incoerência é `CatalogoInvalido`."""
    return ler_catalogo(caminho.read_bytes())


# --------------------------------------------------------------------------------------------
# Validador de citações
# --------------------------------------------------------------------------------------------

# Qualquer coisa com cara de citação jurídica. O validador tira do texto as citações do
# catálogo, por extenso e exatas; o que sobrar e casar aqui está fora do catálogo.
_SUSPEITO = re.compile(
    r"""
      \bart(?:igos?|s)?\b\.?\s*\d
    | §
    | \binciso\b | \bal[ií]nea\b | \bpar[áa]grafo\b | \bcaput\b
    | \blei\b(?:\s+(?:federal|complementar|estadual|municipal))?\s*(?:n[ºo°.]*\s*)?\d
    | \bs[úu]mula | \bac[óo]rd[ãa]o
    | \binstru[çc][ãa]o\s+normativa | \bdecreto | \bresolu[çc][ãa]o\b | \bportaria\b
    | \borienta[çc][ãa]o\s+normativa | \bconstitui[çc][ãa]o\b
    | \bc[óo]digo\s+(?:civil|penal|de\s+processo|tribut[áa]rio)
    | \bparecer\b\s*(?:\w+\s+)?(?:n[ºo°.]*\s*)?\d
    | \benunciado | \bjurisprud[êe]ncia | \bprecedente
    | \btema\s+(?:n[ºo°.]*\s*)?\d
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Siglas, com a caixa que têm: tribunais, classes processuais e "IN 5/2017".
_SIGLA = re.compile(
    r"\b(?:STF|STJ|TST|TCU|TCE|TCM|TRF\d?|TJ[A-Z]{2}|REsp|AREsp|AgRg|AgInt|RMS|ADI|ADPF)\b"
    r"|\bRE\s+(?:n[ºo°.]*\s*)?\d|\bMS\s+(?:n[ºo°.]*\s*)?\d"
    r"|\bIN\b\s*(?:[A-Z][\w/-]*\s+)?(?:n[ºo°.]*\s*)?\d"
    # "Ac 1234/2020", "Ac. 1234/2020", "LC 123/2006", "L. 8666", "CF", "RILC".
    r"|\bAc\b\.?\s*(?:n[ºo°.]*\s*)?\d|\bLC\b\s*(?:n[ºo°.]*\s*)?\d|\bL\.\s*\d"
    r"|\bCF\b|\bRILC\b"
)


def _digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto)


def _permitidas(catalogo: Catalogo) -> list[str]:
    """As formas exatas que podem aparecer: cada citação por extenso e o nome das leis."""
    formas = [c.texto() for c in catalogo.citacoes.values()]
    for lei in catalogo.regimes.leis.values():
        numero = lei.split("/")[0]
        formas.extend([f"Lei nº {lei}", f"Lei {lei}", f"Lei nº {numero}", f"Lei {numero}"])
    return sorted(set(formas), key=len, reverse=True)


def citacoes_fora_do_catalogo(texto: str, catalogo: Catalogo) -> list[str]:
    """As citações de `texto` que não estão no catálogo (vazio = texto aprovado).

    Só passa a citação escrita exatamente como o catálogo a monta (lei, artigo e dispositivo
    juntos; tribunal e número da súmula; número, ano e colegiado do acórdão). Qualquer outra
    menção a artigo, parágrafo, inciso, lei, súmula, acórdão, instrução normativa, recurso,
    tema ou "jurisprudência" é reprovada.

    Linhas de citação literal do edital (as que começam com `>`) ficam de fora: o edital pode
    citar o que quiser; quem não pode é o texto que o Radar escreve.
    """
    proprio = "\n".join(linha for linha in texto.splitlines() if not linha.lstrip().startswith(">"))
    for forma in _permitidas(catalogo):
        # Com fronteira: "Súmula TCU nº 2630" e "Lei nº 14.133/2022" não são as do catálogo.
        proprio = re.sub(rf"(?<!\w){re.escape(forma)}(?![\w/])", " ◦ ", proprio)
    fora = [m[0].strip() for m in _SUSPEITO.finditer(proprio)]
    fora.extend(m[0].strip() for m in _SIGLA.finditer(proprio))
    return fora


# --------------------------------------------------------------------------------------------
# Regime jurídico
# --------------------------------------------------------------------------------------------


def _plano(texto: str) -> str:
    """Minúsculas, sem acento e com espaços simples (para casar termos e padrões)."""
    sem = "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", sem.lower()).strip()


def regime_do_edital(
    fonte: str, orgao_nome: str | None, catalogo: Catalogo
) -> tuple[RegimeDoEdital, OrigemRegime]:
    """Estatal (Lei 13.303 + regulamento próprio), Lei 14.133 ou não identificado, e de onde
    veio a resposta.

    1. Estatal: a fonte ou a sigla da lista compartilhada (`radar/editais/estatais.toml`), as
       estatais a mais do catálogo e "Companhia/Empresa ... de Saneamento/Água/Esgoto".
    2. Lei 14.133: administração direta, autarquia ou fundação pelo nome.
    3. O resto não é presumido: sai `nao_identificado`, e o prazo usa o mais restritivo.
    """
    regras = catalogo.regimes
    if fonte in catalogo.estatais.fontes:
        return "lei_13303", "fonte"
    nome = _plano(orgao_nome or "")
    conhecido = any(
        re.search(rf"(?<![a-z0-9]){re.escape(_plano(orgao))}(?![a-z0-9])", nome)
        for orgao in [*catalogo.estatais.siglas, *regras.orgaos_13303]
    )
    if conhecido or any(re.search(padrao, nome) for padrao in regras.padroes_orgao_13303):
        return "lei_13303", "nome_orgao"
    if any(re.search(padrao, nome) for padrao in regras.padroes_orgao_14133):
        return "lei_14133", "nome_orgao"
    return "nao_identificado", "padrao"


# --------------------------------------------------------------------------------------------
# Prazo em dias úteis
# --------------------------------------------------------------------------------------------

_FERIADOS_FIXOS = (
    (1, 1),  # Confraternização Universal
    (4, 21),  # Tiradentes
    (5, 1),  # Dia do Trabalho
    (9, 7),  # Independência
    (10, 12),  # Nossa Senhora Aparecida
    (11, 2),  # Finados
    (11, 15),  # Proclamação da República
    (11, 20),  # Consciência Negra
    (12, 25),  # Natal
)
# Dias sem expediente contados a partir do domingo de Páscoa: segunda e terça de Carnaval,
# Sexta-feira Santa e Corpus Christi.
_MOVEIS = (-48, -47, -2, 60)


def _pascoa(ano: int) -> date:
    """Domingo de Páscoa (algoritmo de Meeus/Jones/Butcher)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (a + 11 * h) // 319
    r = (2 * e + 2 * i - h - k + m + 32) % 7
    mes = (h - m + r + 90) // 25
    dia = (h - m + r + mes + 19) % 32
    return date(ano, mes, dia)


def sem_expediente(dia: date) -> bool:
    """Feriado nacional fixo, Sexta-feira Santa, segunda e terça de Carnaval ou Corpus Christi.

    Carnaval e Corpus Christi são ponto facultativo, mas o órgão quase nunca abre: contá-los
    como úteis empurraria o limite para depois do prazo real. Feriado estadual e municipal
    ficam de fora (a "data segura" cobre).
    """
    if (dia.month, dia.day) in _FERIADOS_FIXOS:
        return True
    pascoa = _pascoa(dia.year)
    return any(dia == pascoa + timedelta(days=d) for d in _MOVEIS)


def dia_util(dia: date) -> bool:
    return dia.weekday() < 5 and not sem_expediente(dia)


def dias_uteis_antes(referencia: date, quantos: int) -> date:
    """O `quantos`-ésimo dia útil antes de `referencia` (o dia de referência não conta)."""
    dia = referencia
    faltam = quantos
    while faltam > 0:
        dia -= timedelta(days=1)
        if dia_util(dia):
            faltam -= 1
    return dia


def _util_ou_anterior(dia: date) -> date:
    while not dia_util(dia):
        dia -= timedelta(days=1)
    return dia


def dias_uteis_entre(hoje: date, limite: date) -> int:
    """Dias úteis de `hoje` a `limite`, contando os dois; 0 se o limite já passou."""
    total = 0
    dia = hoje
    while dia <= limite:
        total += dia_util(dia)
        dia += timedelta(days=1)
    return total


class Evidencia(BaseModel):
    campo: str
    trecho: str
    pagina: int | None
    # Título do documento (PDF) do trecho; quem conhece os documentos preenche (a API).
    documento: str | None = None


class FundamentoPonto(BaseModel):
    chave: str
    tipo: Literal["lei", "sumula", "acordao"]
    texto: str
    status: StatusCitacao
    resumo: str
    fonte: str
    por_analogia: bool


class OpcaoDePrazo(BaseModel):
    """O prazo legal de um regime (um só quando o regime é conhecido; os dois quando não é)."""

    regime: Regime
    dias_uteis_antes: int
    data_limite: date | None
    fundamento: FundamentoPonto


class Prazo(BaseModel):
    """Último dia para impugnar. Sempre estimativa: duas datas, a estimada e a segura."""

    # A sessão considerada e qual data do cadastro ela é.
    data_sessao: datetime | None
    origem_sessao: OrigemSessao | None
    # O limite pela contagem do catálogo (ou do edital) e a data segura, antes dele.
    data_limite: date | None
    data_segura: date | None
    # Nulo quando o edital dá a data do limite por extenso.
    dias_uteis_antes: int | None
    dias_uteis_restantes: int | None
    vencido: bool | None
    # `lei`: o número de dias do catálogo; `edital`: o que a extração leu no próprio edital.
    origem: Literal["lei", "edital"]
    fundamento: FundamentoPonto | None
    evidencia: Evidencia | None
    # Os prazos legais considerados; com regime não identificado, os dois, e `data_limite`
    # é o do mais restritivo.
    opcoes: list[OpcaoDePrazo]
    # O edital indicava prazo mais curto que o legal e o Radar ficou com o legal.
    edital_mais_curto: bool
    aviso: str
    # Prazo lido pela IA no edital sem acerto medido (`prazo_processo` fora do registro): nunca
    # vira o limite nem o "já passou"; vai à parte, a conferir, com a `evidencia`.
    limite_lido_a_conferir: date | None = None
    dias_lidos_a_conferir: int | None = None


class PontoContestavel(BaseModel):
    id: str
    titulo: str
    forca: Forca
    # De onde vem o argumento neste regime (lei, TCU ou analogia).
    origem: Origem
    # O Radar não tem o dado que decide (ex.: quantidade total da parcela): conferir antes.
    condicional: bool
    tipo_pedido: TipoPedido
    regime: Regime
    resumo: str
    argumento: str
    # O que limita a tese (jurisprudência contrária, exceção legal): para quem decide.
    ressalva: str | None = None
    # Vazio no ponto condicional: o Radar não decidiu nada, não há fundamento a mostrar.
    fundamentos: list[FundamentoPonto]
    evidencias: list[Evidencia]


class Contestaveis(BaseModel):
    versao_catalogo: str
    # Com `nao_identificado`, os pontos saem com o texto e a força do regime estatal (o que
    # afirma menos) e não há minuta.
    regime: RegimeDoEdital
    regime_origem: OrigemRegime
    prazo: Prazo
    pontos: list[PontoContestavel]


@dataclass(frozen=True)
class DadosEdital:
    fonte: str
    orgao_nome: str | None = None
    valor_estimado: Decimal | None = None
    # As duas datas do cadastro; `data_do_certame` escolhe a da sessão conforme a fonte.
    data_abertura: datetime | None = None
    data_encerramento: datetime | None = None
    # O valor estimado foi lido pela IA no edital (a fonte não publica): só sustenta ponto
    # firme se `valor_estimado` tiver acerto medido.
    valor_do_edital: bool = False


def data_do_certame(
    fonte: str, abertura: datetime | None, encerramento: datetime | None, catalogo: Catalogo
) -> tuple[datetime | None, OrigemSessao | None]:
    """A data da sessão e qual das duas datas do cadastro ela é.

    Cada fonte grava a sessão num campo (`prazo.sessao_por_fonte`): no PNCP e na Caesb a
    "abertura" é o início do recebimento das propostas e a sessão é o encerramento; na Sanepar
    a sessão é a abertura. Fonte fora da lista, ou data da sessão ausente: a mais cedo das
    duas, que é o lado seguro (o limite sai antes, nunca depois).
    """
    datas = {"abertura": abertura, "encerramento": encerramento}
    escolhida = catalogo.prazo.sessao_por_fonte.get(fonte)
    if escolhida is not None and datas[escolhida] is not None:
        return datas[escolhida], escolhida
    presentes = [d for d in datas.values() if d is not None]
    return (min(presentes), "mais_cedo") if presentes else (None, None)


def _fundamento(citacao: Citacao, regime: Regime, catalogo: Catalogo) -> FundamentoPonto:
    return FundamentoPonto(
        chave=citacao.chave,
        tipo=citacao.tipo,
        texto=citacao.texto(),
        status=citacao.status,
        resumo=citacao.resumo,
        fonte=citacao.fonte,
        por_analogia=citacao.tipo == "lei" and citacao.lei != catalogo.regimes.leis[regime],
    )


# --------------------------------------------------------------------------------------------
# Leitura tolerante das exigências
# --------------------------------------------------------------------------------------------


def _decimal(valor: Any) -> Decimal | None:
    if isinstance(valor, bool) or valor is None:
        return None
    try:
        numero = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    return numero if numero.is_finite() else None


def _mapa(valor: Any) -> Mapping[str, Any] | None:
    return valor if isinstance(valor, Mapping) else None


def _lista(valor: Any) -> list[Mapping[str, Any]]:
    return [item for item in valor if isinstance(item, Mapping)] if isinstance(valor, list) else []


def _confiavel(item: Mapping[str, Any]) -> bool:
    """Evidência em conflito, com número sem lastro, em dúvida (`duvida`: o trecho não
    sustenta o valor), que diverge de comunicado (`divergencia`) ou que o segundo modelo
    contestou (`verificacao = "divergente"`) não sustenta ponto nenhum."""
    return not (
        item.get("conflito")
        or item.get("numero_sem_lastro")
        or item.get("quantidade_sem_lastro")
        or item.get("duvida")
        or item.get("divergencia")
        or item.get("verificacao") == "divergente"
    )


def _evidencia(campo: str, item: Mapping[str, Any]) -> Evidencia:
    pagina = item.get("pagina")
    return Evidencia(
        campo=campo,
        trecho=str(item.get("trecho") or "").strip(),
        pagina=pagina if isinstance(pagina, int) and not isinstance(pagina, bool) else None,
    )


def _frases(item: Mapping[str, Any]) -> list[str]:
    """As frases do `trecho` literal (só dele: `descricao` e `observacao` são texto da IA),
    sem acento e em minúsculas. Ponto entre algarismos (4.500.000) não corta."""
    trecho = item.get("trecho")
    if not isinstance(trecho, str):
        return []
    partes = re.split(r"(?<!\d)[.;](?!\d)|[.;](?=\s|$)|\n", trecho)
    return [frase for parte in partes if (frase := _plano(parte))]


# A frase afasta a exigência em vez de fazê-la.
_NEGA = re.compile(
    r"\bnao (?:\w+ ){0,2}?(?:exig\w*|necessari\w*|obrigatori\w*)"
    r"|\bvedad[oa] (?:a )?exig\w*"
    r"|\be vedad[oa] exigir"
    r"|\bdispens\w*"
    r"|\bsem (?:a )?(?:exigencia|necessidade|obrigatoriedade)"
    r"|\bindependentemente de\b"
)
# A frase faz uma exigência.
_EXIGE = re.compile(r"\b(?:exig\w*|dever\w*|comprov\w*|demonstr\w*|apresent\w*|obrigatori\w*)")


def _numero(valor: Decimal) -> str:
    texto = f"{valor.normalize():f}"
    inteiro, _, fracao = texto.partition(".")
    grupos = f"{int(inteiro):,}".replace(",", ".")
    return f"{grupos},{fracao}" if fracao else grupos


def _reais(valor: Decimal) -> str:
    inteiro, _, centavos = f"{valor:,.2f}".partition(".")
    return f"R$ {inteiro.replace(',', '.')},{centavos}"


def _percentual(fracao: Decimal, limite: Decimal | None = None) -> str:
    """Percentual com uma casa; se o arredondamento o igualar ao `limite` que ele ultrapassa,
    ganha casas até a diferença aparecer (10,04% não vira "10%" ao lado de um teto de 10%)."""
    valor = fracao * 100
    for casas in (1, 2, 3, 4):
        arredondado = valor.quantize(Decimal(1).scaleb(-casas), rounding=ROUND_HALF_UP)
        if limite is None or arredondado != limite * 100:
            break
    return f"{_numero(arredondado)}%"


# Até três palavras de letras ("m", "m3", "unid.", "metros lineares", "ligações de água").
# Da segunda em diante só minúsculas e sem algarismo: "LC 123" e "CF 88" não são unidade.
_UNIDADE_SEGURA = re.compile(r"[A-Za-zÀ-ÿ²³/%]{1,12}[23]?\.?(?: [a-zà-ÿ²³/%]{1,12}){0,2}\.?")


def _quantidade(valor: Decimal, unidade: Any) -> str:
    """Número e unidade. A unidade vem da extração: só entra se for curta e sem nada que
    pareça citação; senão sai só o número."""
    texto = str(unidade or "").strip()
    seguro = (
        _UNIDADE_SEGURA.fullmatch(texto)
        and not _SUSPEITO.search(texto)
        and not _SIGLA.search(texto)
    )
    return f"{_numero(valor)} {texto}" if seguro else _numero(valor)


# --------------------------------------------------------------------------------------------
# Regras
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Contexto:
    exigencias: Mapping[str, Any]
    edital: DadosEdital
    regime: Regime


@dataclass(frozen=True)
class Disparo:
    resumo: str
    evidencias: list[Evidencia]
    # Só números, unidades e rótulos fixos do código: nunca texto do edital ou da IA.
    fatos: dict[str, str] = field(default_factory=dict)
    condicional: bool = False
    # Teto da força deste disparo (dado menos seguro que o do catálogo); nulo: a do catálogo.
    forca: Forca | None = None
    # A conta usa o valor estimado do edital (`DadosEdital.valor_estimado`).
    usa_valor_estimado: bool = False


Regra = Callable[[Contexto, Entrada], list[Disparo]]
REGRAS: dict[str, Regra] = {}


def _regra(funcao: Regra) -> Regra:
    REGRAS[funcao.__name__] = funcao
    return funcao


def _juntar(disparos: list[Disparo], fato: str) -> list[Disparo]:
    """Um ponto só por entrada: junta as evidências e os rótulos distintos."""
    if len(disparos) < 2:
        return disparos
    valores = list(dict.fromkeys(v for d in disparos for v in d.fatos[fato].split(" e ")))
    return [
        Disparo(
            resumo=" ".join(dict.fromkeys(d.resumo for d in disparos)),
            evidencias=[e for d in disparos for e in d.evidencias],
            fatos={fato: " e ".join(valores)},
        )
    ]


def _texto(item: Mapping[str, Any]) -> str:
    """O trecho inteiro, já plano (para o que vale no trecho todo, não frase a frase)."""
    return " ".join(_frases(item))


# Vocabulário de execução, segurança do trabalho, medição, penalidade, reajuste e garantia:
# trecho assim não é exigência de habilitação técnica, ainda que a extração o tenha posto em
# `atestados[]` ("cabos de aço ... mais de 5% de fios partidos", OE-306 30.13 "mais de 50
# funcionários").
_EXECUCAO = re.compile(
    r"\bcabos?\b|\bfios?\b|\bguindast|\bescavadeir|\bicamento\b|\bnr[- ]?\d"
    r"|\bseguranca do trabalho|\bfuncionarios\b|\btrabalhadores\b|\bempregados\b|\bepis?\b"
    r"|\bmulta\b|\bsancao|\bsancoes\b|\bpenalidade|\brescis|\bmedi(?:cao|coes|dos|das|r)\b"
    r"|\bboletim\b|\btoleranci|\breajust|\bipca\b|\bincc\b|\bbdi\b|\bgarantia\b|\bcaucao\b"
    r"|\bcronograma\b|\bmeta\b|\bremuneracao\b|\bacrescimos?\b|\bsupress|\bcontratada\b"
    r"|\bfiscalizacao\b|\bproctor\b|\bensaio\b|\bmao de obra\b|\bpagamentos?\b|\bnotas? fisca"
    r"|\badvertencia\b|\bem desacordo\b|\bcinto de seguranca\b|\btrabalhos? em altura\b"
)
# O trecho fala de habilitação técnica. "Execução de no mínimo 4.500.000 m de ..." é o bullet
# de um quadro de atestados (OE-306, Quadro A), que não repete a palavra "atestado".
# "Atestado da fiscalização" é o aceite da medição, não o atestado de capacidade técnica.
_HABILITACAO_TECNICA = re.compile(
    r"\batestad[oa]s?\b(?! (?:da|pela) fiscalizacao)|\bacervo\b|\bcat\b|\bcapacidade tecnic"
    r"|\bcapacitacao tecnic|\bexperiencia\b|\bqualificacao tecnic"
    r"|\bparcelas? de maior relevancia|\bquadro [a-z]\b"
)
_BULLET_DE_QUADRO = re.compile(
    r"\b(?:execucao|elaboracao|fornecimento|implantacao|assentamento) de"
    r" (?:no minimo|minimo de|\d)"
)
# O bullet não vale quando a frase é obrigação da contratada ou traz penalidade ou pagamento
# ("a Contratada deverá concluir a execução de 500 m de rede por mês, sob pena de multa").
_OBRIGACAO_DO_CONTRATO = re.compile(r"\bcontratada\b|\bmulta\b|\bpagamentos?\b|\bsob pena\b")


def _de_habilitacao_tecnica(texto: str) -> bool:
    if _HABILITACAO_TECNICA.search(texto):
        return True
    return bool(_BULLET_DE_QUADRO.search(texto)) and not _OBRIGACAO_DO_CONTRATO.search(texto)


# Unidade que não é quantidade física de serviço: percentual, tempo, dinheiro, pessoas e
# contagem de documentos ("no mínimo 2 atestados" gravado como quantidade 2).
_UNIDADE_NAO_FISICA = re.compile(
    r"(?:%|porcent\w*|percent\w*|dias?|dias uteis|mes(?:es)?|anos?|horas?|h|minutos?|r\$|reais"
    r"|funcionarios|trabalhadores|empregados|pessoas|profissionais|atestados?|vias?)\.?"
)
_UNIDADE_PERCENTUAL = re.compile(r"(?:%|porcent\w*|percent\w*)\.?")
# "60% das quantidades da parcela": o percentual já é a razão sobre o total.
# O percentual tem de ser DO quantitativo: "60% do prazo previsto" não é fração da parcela.
_PERCENTUAL_DO_QUANTITATIVO = re.compile(
    r"(\d+(?:[.,]\d+)?) ?%(?: \([^)]*\))? d[aoe]s?"
    r" (?:quantidades?|quantitativos?|parcelas?|objeto)\b"
)
# A frase nega a exigência ou não põe o percentual como piso ("somados, alcancem 100%", "até").
_NEGACAO = re.compile(r"\bnao\b|\bnem\b|\bsem\b|\bvedad\w*|\bdispens\w*")
_NAO_E_PISO = re.compile(r"\bsomad\w*|\balcanc\w*|\bate\b|\blimitad\w*|\bmaxim\w*|\bainda que\b")
_IMPOE_PISO = re.compile(
    r"\bno minimo\b|\bminim[oa]s?\b|\bpelo menos\b|\bao menos\b|\bcorrespondente a\b"
    r"|\bequivalente a\b|\bigual ou superior\b|\bcomprov\w* a execucao de\b|\bdever\w*|\bexig\w*"
)
ClasseDoAtestado = Literal["quantidade", "fracao"]

# Numeral como o edital escreve: "4.500.000", "1.202,50", "414,4", "01".
_NUMERAL = re.compile(r"\d+(?:\.\d+)*(?:,\d+)?")
_MILHAR = re.compile(r"\d{1,3}(?:\.\d{3})+")
# A extração guarda comprimento em km ("4.500.000 m" vira 4500 km, para comparar com o
# perfil). Na tela e na minuta vale o que o edital escreveu.
_FATOR_DA_UNIDADE_GRAVADA = {"km": Decimal(1000)}
_COMPRIMENTO_ESCRITO = re.compile(
    r"(?: \([^)]*\))? ?(km|quilometros?|metros?(?: lineares)?|ml|m)(?![\w²³/])"
)
# O que vem colado ao número: "m", "m³", "t", "un", "l/s" (nunca outro número ou "%").
_UNIDADE_COLADA = re.compile(r" ?([a-z²³/]{1,8}[23]?)(?![\w%])")


@dataclass(frozen=True)
class _Escrito:
    """A quantidade do atestado como está no trecho (plano): o numeral e onde ele fica."""

    texto: str
    numeral: str
    inicio: int
    fim: int


def _valores(numeral: str) -> set[Decimal]:
    """Os valores que o numeral pode ter ("4.500" é milhar ou decimal; com vírgula, um só)."""
    if "," in numeral:
        candidatos = [numeral.replace(".", "").replace(",", ".")]
    elif _MILHAR.fullmatch(numeral):
        candidatos = [numeral.replace(".", ""), numeral]
    else:
        candidatos = [numeral]
    valores: set[Decimal] = set()
    for candidato in candidatos:
        try:
            valores.add(Decimal(candidato))
        except InvalidOperation:  # "22.2.2.1" é número de item, não quantidade
            continue
    return valores


def _escrito(atestado: Mapping[str, Any]) -> _Escrito | None:
    """Onde a quantidade gravada está escrita no trecho, na unidade do edital."""
    quantidade = _decimal(atestado.get("quantidade"))
    trecho = atestado.get("trecho")
    if quantidade is None or not isinstance(trecho, str):
        return None
    aceitos = {quantidade}
    fator = _FATOR_DA_UNIDADE_GRAVADA.get(_plano(str(atestado.get("unidade") or "")))
    if fator is not None:
        aceitos.add(quantidade * fator)
    texto = _plano(trecho)
    for m in _NUMERAL.finditer(texto):
        if _valores(m[0]) & aceitos:
            return _Escrito(texto, m[0], m.start(), m.end())
    return None


def _quantidade_do_atestado(atestado: Mapping[str, Any], exigido: Decimal) -> str:
    """Número e unidade como o edital escreve. Comprimento gravado em km sai na unidade do
    trecho ("4.500.000 m", não "4.500 km"); se o trecho não traz a unidade ao lado do número
    (o modelo pode ter lido "M3" como metro), sai só o número, nunca uma unidade convertida."""
    unidade = atestado.get("unidade")
    if _plano(str(unidade or "")) not in _FATOR_DA_UNIDADE_GRAVADA:
        return _quantidade(exigido, unidade)
    escrito = _escrito(atestado)
    if escrito is None:
        return _quantidade(exigido, unidade)
    colada = _COMPRIMENTO_ESCRITO.match(escrito.texto, escrito.fim)
    return f"{escrito.numeral} {colada[1]}" if colada else escrito.numeral


# "No mínimo 01 (um) Atestado de Capacidade Técnica", "01 (uma) certidão ou atestado": o
# número conta documentos, não serviço (Louveira e Boa Esperança do Sul, 30/11/2026).
_CONTAGEM_DE_DOCUMENTOS = re.compile(
    r"\b(\d+)(?: \(\w+\))? (?:atestados?|certid(?:ao|oes)|declarac(?:ao|oes)|comprovantes?)\b"
)
_UNIDADE_DE_CONTAGEM = re.compile(r"(?:un|und|unid|unidades?|documentos?)?\.?")
# Capacidade de uma unidade (vazão, potência, diâmetro), e não quantidade de parcela: "com
# capacidade de tratamento igual ou superior a 300 L/s" (OE-211), "potência igual ou superior a
# 20 CV" (OE-263). Metade do quantitativo não faz sentido para ela.
_UNIDADE_DE_CAPACIDADE = re.compile(
    r"(?:l/s|l/h|l/min|m[3³]/[hsd]|m[3³]/dia|cv|hp|kw|kva|mva|mca|mm|pol|bar|kgf/cm[2²]|mpa)\.?"
)
_FALA_DE_CAPACIDADE = re.compile(
    r"\b(?:capacidade(?! tecnic| operacional)|potencia|vazao|diametro|dn"
    # Sem número nem vírgula no meio: em "DN 200 mm, em quantitativo mínimo de 114,70 m" a
    # quantidade é da rede, não do diâmetro.
    r"|volume (?:util|nominal|de reserv\w*)|altura manometrica)\b[^.;,\d]{0,60}$"
)
_ALCANCE_DA_CAPACIDADE = 90


def _conta_documentos(atestado: Mapping[str, Any], texto: str) -> bool:
    exigido = _decimal(atestado.get("quantidade"))
    unidade = _plano(str(atestado.get("unidade") or ""))
    if exigido is None or not _UNIDADE_DE_CONTAGEM.fullmatch(unidade):
        return False
    return any(Decimal(m[1]) == exigido for m in _CONTAGEM_DE_DOCUMENTOS.finditer(texto))


def _e_capacidade(atestado: Mapping[str, Any]) -> bool:
    if _UNIDADE_DE_CAPACIDADE.fullmatch(_plano(str(atestado.get("unidade") or ""))):
        return True
    escrito = _escrito(atestado)
    if escrito is None:
        return False
    antes = escrito.texto[max(0, escrito.inicio - _ALCANCE_DA_CAPACIDADE) : escrito.inicio]
    return bool(_FALA_DE_CAPACIDADE.search(antes))


def _e_faixa_de_produto(atestado: Mapping[str, Any]) -> bool:
    """ "FITA NUMERADA DE 50 A 400 METROS" (Turvo): o número abre uma faixa de especificação
    de produto, não é quantidade mínima de serviço."""
    escrito = _escrito(atestado)
    if escrito is None:
        return False
    abre = escrito.texto[: escrito.inicio].endswith("de ")
    return abre and re.match(r" a \d", escrito.texto[escrito.fim :]) is not None


def _dentro_da_fracao(exigido: Decimal, total: Decimal, fracao: Decimal) -> bool:
    """Exigido até a fração do total. Quantidade inteira pode ser a metade arredondada para
    cima (26 de 51 m, NOVACAP): não passa do limite por isso."""
    teto = total * fracao
    if exigido == exigido.to_integral_value():
        teto = teto.to_integral_value(rounding=ROUND_CEILING)
    return exigido <= teto


_ANTES_DO_TOTAL = re.compile(r"(?:\bdn|\bdiametro|ø) ?$")


def _trecho_ja_responde(atestado: Mapping[str, Any], fracao: Decimal) -> bool:
    """O próprio trecho mostra que a exigência não passa da fração: diz "correspondente a 50%
    do quantitativo" (São Simão), ou traz o total e o exigido lado a lado, na mesma unidade
    ("1.848,00 m 924,00 m", NOVACAP; quadro "QTDE ORÇADA / 50%" da FDE)."""
    percentuais = [_decimal(m[1]) for m in _PERCENTUAL_DO_QUANTITATIVO.finditer(_texto(atestado))]
    if percentuais and all(p is not None and p / 100 <= fracao for p in percentuais):
        return True
    escrito = _escrito(atestado)
    if escrito is None:
        return False
    anteriores = list(_NUMERAL.finditer(escrito.texto, 0, escrito.inicio))
    if not anteriores:
        return False
    anterior = anteriores[-1]
    if _ANTES_DO_TOTAL.search(escrito.texto[: anterior.start()]):
        return False
    # Entre o total e o exigido, só a unidade do total, igual à do exigido (ou nenhuma nas
    # duas, em quadro com a unidade em outra coluna).
    entre = escrito.texto[anterior.end() : escrito.inicio].strip()
    if entre and not _UNIDADE_COLADA.fullmatch(entre):
        return False
    depois = _UNIDADE_COLADA.match(escrito.texto, escrito.fim)
    if entre != (depois[1] if depois else ""):
        return False
    return any(
        total > 0 and _dentro_da_fracao(exigido, total, fracao)
        for total in _valores(anterior[0])
        for exigido in _valores(escrito.numeral)
    )


def _classe_do_atestado(atestado: Mapping[str, Any]) -> ClasseDoAtestado | None:
    """`quantidade`: exigência de habilitação com quantidade física de serviço. `fracao`: o
    edital dá a exigência em percentual do quantitativo. Nulo: não é quantidade de atestado
    (cláusula de execução, ou unidade que não mede serviço)."""
    texto = _texto(atestado)
    de_habilitacao = _de_habilitacao_tecnica(texto)
    if _EXECUCAO.search(texto) and not de_habilitacao:
        return None
    unidade = _plano(str(atestado.get("unidade") or ""))
    if not _UNIDADE_NAO_FISICA.fullmatch(unidade):
        if _conta_documentos(atestado, texto) or _e_capacidade(atestado):
            return None
        return None if _e_faixa_de_produto(atestado) else "quantidade"
    if (
        _UNIDADE_PERCENTUAL.fullmatch(unidade)
        and de_habilitacao
        and _PERCENTUAL_DO_QUANTITATIVO.search(texto)
    ):
        return "fracao"
    return None


def _piso_em_percentual(atestado: Mapping[str, Any], exigido: Decimal) -> bool | None:
    """A frase que traz o percentual gravado o impõe como piso do atestado? `True`: impõe
    ("no mínimo 70% do quantitativo"). `None`: fala do percentual do quantitativo, mas sem
    linguagem de exigência (dúvida: vira hipótese). `False`: nega, ou não é piso ("não se
    exigirá ... superior a 60%", "somados, alcancem 100%"), ou o número não está na frase."""
    for frase in _frases(atestado):
        for m in _PERCENTUAL_DO_QUANTITATIVO.finditer(frase):
            if _decimal(m[1]) != exigido:
                continue
            if _NEGACAO.search(frase) or _NAO_E_PISO.search(frase):
                return False
            return True if _IMPOE_PISO.search(frase) else None
    return False


@_regra
def atestado_acima_da_fracao(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    fracao_maxima = Decimal(str(entrada.parametros["fracao_maxima"]))
    disparos: list[Disparo] = []
    sem_total: list[tuple[Mapping[str, Any], Decimal]] = []
    for atestado in _lista(ctx.exigencias.get("atestados")):
        exigido = _decimal(atestado.get("quantidade"))
        if exigido is None or exigido <= 0 or not _confiavel(atestado):
            continue
        if _classe_do_atestado(atestado) != "quantidade":
            continue
        # `quantidade_total` ainda não sai da extração: hoje o caminho é sempre o condicional.
        total = _decimal(atestado.get("quantidade_total"))
        unidade = atestado.get("unidade")
        unidade_total = atestado.get("unidade_total") or unidade
        if total is None or total <= 0 or _plano(str(unidade_total)) != _plano(str(unidade)):
            # Sem o total gravado: hipótese, salvo se o trecho já mostra que não passa.
            if not _trecho_ja_responde(atestado, fracao_maxima):
                sem_total.append((atestado, exigido))
            continue
        razao = exigido / total
        if razao <= fracao_maxima:
            continue
        percentual = _percentual(razao, fracao_maxima)
        disparos.append(
            Disparo(
                resumo=(
                    f"Atestado de {_quantidade(exigido, unidade)}: {percentual} do total da"
                    f" parcela ({_quantidade(total, unidade)}); o limite é"
                    f" {_percentual(fracao_maxima)}."
                ),
                evidencias=[_evidencia("atestados", atestado)],
                fatos={
                    "exigido": _quantidade(exigido, unidade),
                    "percentual": percentual,
                    "total": _quantidade(total, unidade),
                },
            )
        )
    if sem_total and entrada.texto_condicional:
        # O mesmo quadro costuma vir duas vezes (edital e termo de referência): uma evidência.
        sem_total = list({(_texto(a), q): (a, q) for a, q in reversed(sem_total)}.values())[::-1]
        exigidos = "; ".join(dict.fromkeys(_quantidade_do_atestado(a, q) for a, q in sem_total))
        disparos.append(
            Disparo(
                resumo=(
                    "Verificar quantidade total: o trecho traz quantidade mínima"
                    f" ({exigidos}) que pode ser de atestado, e o Radar não tem o total da"
                    " parcela para calcular o percentual."
                ),
                evidencias=[_evidencia("atestados", a) for a, _ in sem_total],
                fatos={"exigido": exigidos},
                condicional=True,
            )
        )
    return disparos


@_regra
def atestado_em_percentual_acima_da_fracao(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    """ "Atestado de no mínimo 70% do quantitativo previsto": o percentual está escrito no
    edital, não depende do total da parcela. Até o limite (50%), nada a contestar.

    Só é ponto firme quando a frase impõe o percentual como piso, sem negação. Percentual do
    quantitativo sem linguagem de exigência é hipótese; frase que nega ou que não é piso
    ("somados, alcancem 100% do quantitativo") não é nada."""
    fracao_maxima = Decimal(str(entrada.parametros["fracao_maxima"]))
    firmes: list[Disparo] = []
    em_duvida: list[tuple[Mapping[str, Any], str]] = []
    for atestado in _lista(ctx.exigencias.get("atestados")):
        exigido = _decimal(atestado.get("quantidade"))
        if exigido is None or not 0 < exigido <= 100 or not _confiavel(atestado):
            continue
        if _classe_do_atestado(atestado) != "fracao" or exigido / 100 <= fracao_maxima:
            continue
        piso = _piso_em_percentual(atestado, exigido)
        if piso is False:
            continue
        percentual = _percentual(exigido / 100, fracao_maxima)
        if piso is None:
            em_duvida.append((atestado, percentual))
            continue
        firmes.append(
            Disparo(
                resumo=(
                    f"Atestado de {percentual} do quantitativo, percentual escrito no próprio"
                    f" edital; o limite é {_percentual(fracao_maxima)}."
                ),
                evidencias=[_evidencia("atestados", atestado)],
                fatos={"percentual": percentual},
            )
        )
    disparos = _juntar(firmes, "percentual")
    if em_duvida and entrada.texto_condicional:
        percentuais = " e ".join(dict.fromkeys(p for _, p in em_duvida))
        disparos.append(
            Disparo(
                resumo=(
                    f"O trecho fala de atestado e de {percentuais} do quantitativo, mas não"
                    " deixa claro que é exigência mínima. Leia o trecho no edital."
                ),
                evidencias=[_evidencia("atestados", a) for a, _ in em_duvida],
                fatos={"percentual": percentuais},
                condicional=True,
            )
        )
    return disparos


# A frase trata do atestado (e não do objeto, do pagamento ou do local da obra). "Comprovar"
# sozinho não basta: "comprovar a regularidade fiscal nos últimos 5 anos" e "serviços
# executados no município ... comprovados por medição" não são atestado.
_SOBRE_ATESTADO = re.compile(
    r"\batestad\w*|\bcertid\w* de acervo|\bacervo tecnic\w*|\bexperiencia\b|\bcapacidade tecnic"
)
# Medição, boletim e treinamento de segurança: cláusula de execução, não de habilitação.
_FRASE_DE_EXECUCAO = re.compile(r"\bmedic\w*|\bboletim\b|\btreinamento\b|\bnr[- ]?\d")
_LIMITE_TEMPO = re.compile(
    r"\bnos? ultimos? (?:\d+|\w+)(?: \(\w+\))? (?:anos|meses)\b"
    r"|\b(?:emitid|expedid|executad|realizad)\w* ha (?:menos de|no maximo|ate)\b"
)
# "Não serão aceitos atestados emitidos há mais de 5 anos": a negação da aceitação é a própria
# restrição (não é a negação de uma exigência).
_LIMITE_TEMPO_PELA_RECUSA = re.compile(
    r"\bnao ser(?:a|ao) (?:aceit|admitid|considerad)\w*[^;]{0,60}?"
    r"\b(?:emitid|expedid|executad|concluid|realizad)\w* ha mais de\b"
)
# "executado no estado": particípio que qualifica o atestado. "será realizada no município" é
# o local de execução do objeto, não exigência de sede: o futuro passivo fica de fora.
_LIMITE_LOCAL = re.compile(
    r"(?<!sera )(?<!serao )(?<!ser )(?<!serem )(?<!for )(?<!forem )"
    r"\b(?:executad|realizad|prestad)[oa]s?"
    r"[^,]{0,40}?\b(?:no|neste|dentro do) (?:estado|municipio)\b"
)


# "No município de Londrina ou em qualquer outro", "no Estado ou fora dele": local nenhum.
_QUALQUER_LOCAL = re.compile(r"\bou fora\b|\bou em (?:qualquer )?outr[oa]s?\b|\bqualquer local\b")
# "De qualquer época, não se limitando aos emitidos nos últimos 5 anos": tempo nenhum.
_QUALQUER_TEMPO = re.compile(r"\bqualquer epoca\b|\bnao se limit\w*")


@_regra
def atestado_com_limite_de_tempo_ou_local(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    disparos: list[Disparo] = []
    for atestado in _lista(ctx.exigencias.get("atestados")):
        if not _confiavel(atestado):
            continue
        limites: list[str] = []
        for frase in _frases(atestado):
            if not _SOBRE_ATESTADO.search(frase) or _FRASE_DE_EXECUCAO.search(frase):
                continue
            if _LIMITE_TEMPO_PELA_RECUSA.search(frase):
                limites.append("limite de tempo")
                continue
            if _NEGA.search(frase):
                continue
            if _LIMITE_TEMPO.search(frase) and not _QUALQUER_TEMPO.search(frase):
                limites.append("limite de tempo")
            # "Executados sob o regime de consórcio" fala do contrato, não do lugar.
            if (
                _LIMITE_LOCAL.search(frase)
                and not _QUALQUER_LOCAL.search(frase)
                and "regime de" not in frase
            ):
                limites.append("limite de local")
        if not limites:
            continue
        limite = " e ".join(dict.fromkeys(limites))
        disparos.append(
            Disparo(
                resumo=f"Atestado com {limite}.",
                evidencias=[_evidencia("atestados", atestado)],
                fatos={"limite": limite},
            )
        )
    return _juntar(disparos, "limite")


_POR_EXTENSO = {
    "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5,
    "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10,
}  # fmt: skip
_MINIMO_ATESTADOS = re.compile(
    r"\b(?:no minimo|minimo de|pelo menos|ao menos) (\d+|\w+)(?: \(\w+\))? atestados\b"
    # "2 (dois) atestados, no mínimo": o mínimo depois do número.
    r"|\b(\d+|\w+)(?: \(\w+\))? atestados,? (?:no minimo|pelo menos|ao menos)\b"
)
# "Somatória" (feminino) e "soma de atestados/quantidades" são o mesmo "somatório".
_SOMATORIA = re.compile(r"\bsomatoria\b")
_SOMA_DE = re.compile(r"\bsoma (?=d[eo]s? atestad|d[ea]s? quantidad)")
# Vedação restrita a capacidade de unidade localizada (vazão, potência, reservação: OE-269
# 22.2.2.1.1) ou a serviços não concomitantes: é a restrição que o tribunal de contas admite,
# não a vedação geral ao somatório.
_UNIDADE_LOCALIZADA = re.compile(
    r"\bunidades? localizad|\bvazao\b|\bpotencia\b|\bcapacidade de reserv"
)
_CONCOMITANTE = re.compile(r"\bconcomitan")
# A proibição e o "somatório" na mesma oração (sem vírgula no meio): "não será aceito atestado
# sem registro, sendo admitido o somatório" não é vedação ao somatório.
_SEM_SOMATORIO = re.compile(
    r"\b(?:vedad[oa]|proibid[oa]|nao sera(?:o)? (?:admitid|aceit|permitid)\w*"
    r"|nao (?:se )?(?:admit|aceit|permit)\w*|nao e (?:admitid|aceit|permitid)\w*)"
    r"[^,]{0,50}?\bsomatorio\b"
    r"|\bsomatorio\b[^,]{0,40}?\b(?:nao sera(?:o)? (?:admitid|aceit|permitid)\w*"
    r"|nao e (?:admitid|aceit|permitid)\w*|e vedad[oa]|e proibid[oa])"
)
# "Não se admitirá a recusa do somatório": o que se proíbe é recusar.
_RECUSA_DO_SOMATORIO = re.compile(r"\b(?:recus|rejei|impedi)\w*[^,]{0,30}?\bsomatorio\b")
# "Não é vedado o somatório", "não sendo vedado": a negação desfaz a vedação.
_NAO_VEDA = re.compile(
    r"\bnao (?:e|fica|ficara|sendo|sera|serao|esta|estara|ha|havera) (?:\w+ )?"
    r"(?:vedad|proibid|vedacao|proibicao)\w*"
    r"|\bnao se (?:veda|proibe)\b|\bsem vedacao\b"
)
# A frase permite o somatório (e, se veda algo, veda só uma parte).
_PERMITE_SOMATORIO = re.compile(
    r"(?<!nao )(?<!nao sera )(?<!nao serao )(?<!nao e )(?<!nao se )"
    r"\b(?:permitid[oa]|admitid[oa]|aceit[oa]|facultad[oa]|permite|admite|aceita)\b"
    r"[^,]{0,30}?\bsomatorio\b"
    r"|\bvedad[oa] (?:apenas|somente|so|unicamente|exclusivamente)\b"
)
# "Caso apresente no mínimo 2 atestados, poderá somá-los": hipótese, não exigência.
# Só quando a hipótese vem ANTES do mínimo e a frase não impõe nada ("deverá", "exige"):
# "deverá apresentar no mínimo 2 atestados, que poderão ser de obras distintas" é exigência.
_HIPOTESE = re.compile(
    r"\b(?:caso|se)\b[^,;]{0,60}?\b(?:no minimo|minimo de|pelo menos|ao menos) "
    r"(?:\d+|\w+)(?: \(\w+\))? atestados\b"
)
# Orações da frase: a negação de uma não desfaz a vedação da outra.
_ORACOES = re.compile(r",|\bmas\b|\bporem\b|\bcontudo\b|\btodavia\b|\bentretanto\b")
_ATESTADO_UNICO = re.compile(r"\bum unico atestado\b|\batestado unico\b")
# A frase abre alternativa: não é imposição.
_ALTERNATIVA = re.compile(r"\bsomatorio\b|\bpodera(?:o)?\b|\bfacultad\w*|\badmitid\w*|\bou\b")
_IMPOE = re.compile(r"\b(?:dever\w*|exig\w*|obrigatori\w*|somente|apenas|exclusivamente)\b")


def _frases_do_somatorio(atestado: Mapping[str, Any]) -> list[str]:
    return [_SOMA_DE.sub("somatorio ", _SOMATORIA.sub("somatorio", f)) for f in _frases(atestado)]


@_regra
def atestado_com_numero_minimo(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    disparos: list[Disparo] = []
    for atestado in _lista(ctx.exigencias.get("atestados")):
        if not _confiavel(atestado):
            continue
        restricoes: list[str] = []
        for frase in _frases_do_somatorio(atestado):
            # Frase a frase: a vedação restrita de uma frase não cala a exigência da outra.
            if _NEGA.search(frase) or _CONCOMITANTE.search(frase):
                continue
            if _UNIDADE_LOCALIZADA.search(frase):
                continue
            hipotese = _HIPOTESE.search(frase) and not _IMPOE.search(frase)
            if (m := _MINIMO_ATESTADOS.search(frase)) and not hipotese:
                numero = m[1] or m[2]
                minimo = int(numero) if numero.isdigit() else _POR_EXTENSO.get(numero, 0)
                if minimo >= 2:
                    restricoes.append(f"número mínimo de {minimo} atestados")
            # Oração a oração: "não é vedada a subcontratação, mas é vedado o somatório" veda.
            veda = any(
                _SEM_SOMATORIO.search(oracao)
                and not _RECUSA_DO_SOMATORIO.search(oracao)
                and not _NAO_VEDA.search(oracao)
                and not _PERMITE_SOMATORIO.search(oracao)
                for oracao in _ORACOES.split(frase)
            )
            if veda:
                restricoes.append("vedação ao somatório de atestados")
            elif _NAO_VEDA.search(frase) or _PERMITE_SOMATORIO.search(frase):
                continue
            elif (
                _ATESTADO_UNICO.search(frase)
                and _IMPOE.search(frase)
                and not _ALTERNATIVA.search(frase)
            ):
                restricoes.append("comprovação em um único atestado")
        if not restricoes:
            continue
        restricao = " e ".join(dict.fromkeys(restricoes))
        disparos.append(
            Disparo(
                resumo=(
                    f"Atestados com {restricao}. A restrição é admitida quando justificada:"
                    " peça a justificativa técnica."
                ),
                evidencias=[_evidencia("atestados", atestado)],
                fatos={"restricao": restricao},
            )
        )
    return _juntar(disparos, "restricao")


# A declaração que afasta o ponto é a ALTERNATIVA à visita (de conhecimento do local, do
# responsável técnico, "substituída por declaração"). "Declaração de Visita" ou "Atestado de
# Visita" emitido pelo órgão é o comprovante da própria visita: não é alternativa.
_DECLARACAO_ALTERNATIVA = re.compile(
    r"\bdeclaracao[^.;]{0,60}?\b(?:conhecimento|ciencia|dispensa|abr\w* mao|renuncia)"
    r"|\bsubstitu\w*[^.;]{0,40}?\bdeclaracao|\bdeclaracao[^.;]{0,40}?\b(?:substitu|em lugar)"
    r"|\b(?:alternativ\w*|opc\w*|optar)[^.;]{0,40}?\bdeclaracao"
    r"|\bdispens\w*|\bou (?:mediante |por |de |a )?declaracao\b"
    r"|\bdeclaracao[^.;]{0,40}?\bresponsave\w* tecnic"
)
_VISITA = re.compile(r"\b(?:visita|vistoria)s?\b")
# "..., não sendo aceita declaração de conhecimento", "não sendo dispensada em nenhuma
# hipótese": a alternativa aparece para ser recusada. O resto da frase não é alternativa.
_ALTERNATIVA_RECUSADA = re.compile(
    r"\bnao (?:sendo|sera|serao|se) (?:aceit|admit|dispens)\w*[^.;]*"
)
# Vistoria da fiscalização durante a execução do contrato não é a visita da licitação.
_VISITA_NA_EXECUCAO = re.compile(r"\bcontratada\b|\bdurante a execucao\b|\bacompanhar\b")
_DA_LICITACAO = re.compile(r"\blicitante|\bproponente|\bpropostas?\b|\blicitacao\b")


@_regra
def visita_obrigatoria_sem_declaracao(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    """`visita_tecnica.valor = "obrigatoria"` vem da IA: o trecho precisa sustentá-lo (dizer
    que a visita é obrigatória, e não que é facultativa) e não trazer a alternativa."""
    visita = _mapa(ctx.exigencias.get("visita_tecnica"))
    if visita is None or visita.get("valor") != "obrigatoria" or not _confiavel(visita):
        return []
    frases = [_ALTERNATIVA_RECUSADA.sub(" ", frase) for frase in _frases(visita)]
    texto = " ".join(frases)
    # "A visita não é obrigatória, mas é recomendada" não sustenta o valor.
    obrigatoria = any("obrigat" in frase and not _NEGA.search(frase) for frase in frases)
    if not _VISITA.search(texto) or not obrigatoria or "facultativ" in texto:
        return []
    if _VISITA_NA_EXECUCAO.search(texto) and not _DA_LICITACAO.search(texto):
        return []
    if _DECLARACAO_ALTERNATIVA.search(texto):
        return []
    return [
        Disparo(
            resumo=(
                "Visita técnica obrigatória. Verificar se o edital admite declaração do"
                " responsável técnico no lugar da visita: o Radar só leu o trecho abaixo, e a"
                " alternativa pode estar em outro item."
            ),
            evidencias=[_evidencia("visita_tecnica", visita)],
        )
    ]


# O próprio trecho traz a justificativa da vedação: não há o que perguntar.
# "Qualquer que seja o motivo" não é justificativa: só as fórmulas que introduzem uma.
_JUSTIFICA = re.compile(
    r"\bjustific\w*|\btendo em vista\b|\bem razao d|\bem virtude d|\bconsiderando\b"
    r"|\b(?:baixa|pequena|reduzida|menor) complexidade\b|\bpor motivo\b|\bmotivad[oa]\b"
    # Pains ("pelas seguintes razões: I – o objeto ...", "pelas razões expostas no item 5-A"),
    # CESAMA ("entende-se que é conveniente a vedação") e COHAB Santista ("já que se contrapõe
    # ao objetivo da licitação"), auditoria de produção de 30/11/2026.
    r"|\bpel[ao]s (?:seguintes )?(?:razoes|motivos)\b|\bpel[ao] (?:seguinte )?(?:razao|motivo)\b"
    r"|\bentende-se\b|\bconvenien\w*|\bja que\b|\buma vez que\b|\bvisto que\b"
    r"|\bhaja vista\b|\bdado que\b|\bporquanto\b|\bpois\b|\bem funcao d"
)
# Outro item extraído mostra que o edital admite consórcio: regra para consorciadas, soma das
# consorciadas, "isoladamente ou sob o regime de consórcio". Quem admite não veda.
_CONSORCIO_ADMITIDO = re.compile(
    r"\b(?:isoladamente|individualmente) ou (?:sob o regime de |reunid[ao]s em |na forma de |em )"
    r"consorcio"
    r"|\b(?:sera|e|fica|sendo) (?:permitida|admitida) a participacao de [^.;]{0,40}?consorcio"
    r"|\bconsorciad[ao]s?\b|\b(?:no|em) caso de consorcio|\bempresa lider\b"
    r"|\b(?:termo|compromisso) de (?:compromisso de )?constituicao d[eo] consorcio"
)
_VEDA_O_CONSORCIO = re.compile(r"\bvedad|\bproibid|\bnao (?:sera|serao|e|se|podera|poderao) ")
# A vedação traz a própria exceção: "reunido em consórcio, salvo se autorizado no quadro
# constante do preâmbulo deste edital" (São Simão 000087/2026, auditoria de 30/11/2026). Se o
# consórcio é admitido depende de outra parte do edital, que o Radar não leu: hipótese, não
# vedação firme. "Salvo" solto não basta ("salvo o disposto no art. 14" é outra coisa).
_RESSALVA = (
    r"\b(?:salvo|exceto|ressalvad[oa]s?)\s+(?:se|quando|caso|nos? casos?|na hipotese|mediante"
    r"|(?:as|nas) hipoteses)\b"
    r"|\b(?:salvo|exceto)\s+(?:expressa\s+|previa\s+)?"
    r"(?:autorizacao|permissao|previsao|disposicao em contrario|indicacao)\b"
    r"|\b(?:salvo|exceto)\s+(?:se\s+|quando\s+)?(?:expressamente\s+)?"
    r"(?:autorizad|permitid|admitid|previst)\w*"
    r"|\ba menos que\b"
)
# A ressalva tem de ser do consórcio: logo depois dele ("em consórcio, salvo se autorizado") ou
# abrindo a frase que o veda ("Salvo se autorizado no preâmbulo, é vedado o consórcio"). Em
# lista de impedidos, a ressalva de outro item ("b) estrangeiras, salvo se autorizadas";
# "recuperação judicial, salvo mediante plano"; "suspensas, a menos que reabilitadas") não conta
# (revisão adversária de 30/11/2026).
_VEDACAO_COM_RESSALVA = re.compile(
    rf"consorci\w*(?: de empresas)?\s*,?\s*(?:{_RESSALVA})"
    rf"|^\W*(?:[a-z]\)\s*)?(?:{_RESSALVA})[^,]{{0,160}},[^,]{{0,80}}consorci"
)


def _ressalva_do_consorcio(item: Mapping[str, Any]) -> bool:
    return any(_VEDACAO_COM_RESSALVA.search(frase) for frase in _frases(item))


def _admite_consorcio_em_outro_item(exigencias: Mapping[str, Any]) -> bool:
    """Algum trecho extraído, fora do campo `consorcio`, só existe porque o edital admite
    consórcio (OE-269/26: 12.1.1 admite, e o "vedado" veio da cláusula de subcontratação)."""
    if _lista(exigencias.get("soma_em_consorcio")):
        return True
    for campo, valor in exigencias.items():
        if campo == "consorcio":
            continue
        itens = _lista(valor) if isinstance(valor, list) else [m for m in [_mapa(valor)] if m]
        for item in itens:
            for frase in _frases(item):
                if _CONSORCIO_ADMITIDO.search(frase) and not _VEDA_O_CONSORCIO.search(frase):
                    return True
    return False


@_regra
def consorcio_vedado(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    consorcio = _mapa(ctx.exigencias.get("consorcio"))
    if consorcio is None or consorcio.get("valor") != "vedado" or not _confiavel(consorcio):
        return []
    # O trecho tem de vedar o consórcio em si: "A subcontratação não é permitida." (OE-269/26)
    # e trecho que fala de consórcio sem frase de vedação não sustentam o ponto. É a mesma
    # classificação da extração, refeita na leitura (análise gravada antes da guarda).
    if classe_da_vedacao_de_consorcio(str(consorcio.get("trecho") or "")) != "vedacao":
        return []
    if _JUSTIFICA.search(_texto(consorcio)):
        return []
    if _admite_consorcio_em_outro_item(ctx.exigencias):
        return []
    if _ressalva_do_consorcio(consorcio) and entrada.texto_condicional:
        return [
            Disparo(
                resumo=(
                    'O trecho restringe o consórcio com uma ressalva ("salvo se", "exceto'
                    ' quando"): se a exceção vale nesta licitação depende de outra parte do'
                    " edital, que o Radar não leu. Confira se o consórcio é admitido antes de"
                    " perguntar."
                ),
                evidencias=[_evidencia("consorcio", consorcio)],
                condicional=True,
            )
        ]
    return [
        Disparo(
            resumo=(
                "Consórcio vedado. A vedação é legítima quando motivada no processo, que o"
                " Radar não vê: peça que o órgão indique a justificativa antes de pensar em"
                " impugnar."
            ),
            evidencias=[_evidencia("consorcio", consorcio)],
        )
    ]


# A exigência é só do consórcio ("para consórcios", "cada consorciada"). "Vedada a
# participação de consórcios" e "inclusive para cada consorciada" não são regra de consórcio.
_PARA_CONSORCIO = re.compile(
    r"\bpara (?:o |os |cada |as |empresas? (?:em |reunidas em ))?consorci\w*"
    r"|\bconsorciadas?\b|\b(?:no|em) caso de consorcio"
)
_NAO_E_SO_DE_CONSORCIO = re.compile(
    r"\binclusive\b|\bvedad\w*|\bnao ser(?:a|ao) (?:admitid|permitid)\w*"
)


def _so_de_consorcio(texto: str) -> bool:
    return bool(_PARA_CONSORCIO.search(texto)) and not _NAO_E_SO_DE_CONSORCIO.search(texto)


_ROTULOS_CAPITAL = {
    "capital_social_minimo": "capital social mínimo",
    "patrimonio_liquido_minimo": "patrimônio líquido mínimo",
}


def _dentro_da_faixa(
    numero: Decimal, indice: str, operador: Any, parametros: Mapping[str, Any]
) -> bool:
    """LG, LC e SG: mínimo acima de `limites_minimos` e, se houver, até `ate_minimos`. EG:
    máximo abaixo de `limites_maximos` e, se houver, a partir de `desde_maximos`."""
    minimos = parametros.get("limites_minimos", {})
    maximos = parametros.get("limites_maximos", {})
    if indice in minimos and operador in (">=", ">"):
        ate = parametros.get("ate_minimos", {}).get(indice)
        return numero > Decimal(str(minimos[indice])) and (
            ate is None or numero <= Decimal(str(ate))
        )
    if indice in maximos and operador in ("<=", "<"):
        desde = parametros.get("desde_maximos", {}).get(indice)
        return numero < Decimal(str(maximos[indice])) and (
            desde is None or numero >= Decimal(str(desde))
        )
    return False


@_regra
def indices_contabeis_fora_do_usual(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    """`indices_contabeis[]`: `indice` (lg, lc, sg, eg), `operador` (>=, >, <=, <) e `numero`.
    Operador nulo (a extração achou o sentido contrário ao usual) não dispara. Índice exigido
    só de consorciada também não: o acréscimo para consórcio é previsto em lei.

    Duas entradas usam esta regra, cada uma com a sua faixa: a moderada (acima do piso usual,
    pedido de justificativa) e a extrema (impugnação)."""
    achados: list[tuple[str, Mapping[str, Any]]] = []
    for item in _lista(ctx.exigencias.get("indices_contabeis")):
        indice = str(item.get("indice") or "").lower()
        numero = _decimal(item.get("numero"))
        operador = item.get("operador")
        if numero is None or not _confiavel(item) or _so_de_consorcio(_texto(item)):
            continue
        if _dentro_da_faixa(numero, indice, operador, entrada.parametros):
            achados.append((f"{indice.upper()} {operador} {_numero(numero)}", item))
    if not achados:
        return []
    indices = ", ".join(texto for texto, _ in achados)
    if entrada.tipo_pedido == "esclarecimento":
        resumo = (
            f"Índice contábil acima do piso usual: {indices}. A exigência é legítima quando"
            " justificada no processo, que o Radar não vê: peça a justificativa."
        )
        # Índice acima de 1 junto com capital ou patrimônio líquido mínimo é cumulação que o
        # tribunal de contas admite quando motivada: reforça a pergunta, não a impugnação.
        if any(_mapa(ctx.exigencias.get(campo)) is not None for campo in _ROTULOS_CAPITAL):
            resumo += (
                " O edital também exige capital ou patrimônio líquido mínimo; a cumulação é"
                " admitida quando motivada."
            )
    else:
        resumo = (
            f"Índice contábil muito acima do usual: {indices}. O processo precisa trazer a"
            " justificativa do índice."
        )
    return [
        Disparo(
            resumo=resumo,
            evidencias=[_evidencia("indices_contabeis", item) for _, item in achados],
            fatos={"indices": indices},
        )
    ]


_PISO = re.compile(
    r"\bminim[oa]s?\b|\bnao inferior(?:es)? a\b|\bigual ou superior\b|\bno minimo\b"
    r"|\bpelo menos\b"
)
# O piso tem de ser explícito: um valor em reais ou um percentual.
_VALOR_DO_PISO = re.compile(r"r\$ ?\d|\d[\d.,]* ?%|\d[\d.,]* (?:mil|milh)")
# "Receita bruta" e "receita operacional" são o mesmo piso com outro nome.
_FATURAMENTO = re.compile(
    r"\bfaturamento\b|\breceita (?:operacional )?bruta\b|\breceita operacional\b"
)
# "Faturamento" que não é requisito de habilitação: cobrança do contrato, porte da empresa,
# pedido mínimo por ordem de fornecimento, base de imposto e o teste de compromissos
# assumidos (receita comparada com os contratos firmados), que a lei prevê.
_FATURAMENTO_ALHEIO = re.compile(
    r"\bmedic\w*|\bnotas? fisca\w*|\bpagamento\w*|\btratamento diferenciado\b|\bmicroempresa\w*"
    r"|\bpequeno porte\b|\blimite legal\b|\bme/epp\b|\bepp\b|\bemitid\w*|\bemissao\b"
    r"|\bnao ultrapass\w*|\bnao exced\w*"
    r"|\bcontratada\b|\bantecedencia\b|\bcompromissos assumidos\b"
    r"|\bcontratos firmados\b|\bpedidos?\b|\bordem de (?:fornecimento|servico)\b|\baliquota\b"
    # A conferência da declaração de contratos com a receita da DRE (cláusula-padrão dos
    # editais de terceirização): "caso a diferença ... seja superior a 10%, justificar".
    r"|\bdiferenca\b|\bdeclaracao\b|\bdre\b|\bdemonstracao do resultado\b|\bjustificativ\w*"
)
# "Faturamento mensal" é cobrança do contrato, salvo quando a frase o exige do licitante.
_MENSAL = re.compile(r"\bmensa(?:l|is)\b")
_DO_LICITANTE = re.compile(r"\blicitantes?\b|\bproponentes?\b")
_RENTABILIDADE = re.compile(r"\b(?:indices?|grau|taxa) de (?:rentabilidade|lucratividade)\b")


@_regra
def faturamento_ou_rentabilidade(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    """Só os documentos de habilitação, e só a frase que exige um piso de faturamento
    (`parametros.fato = "faturamento"`) ou um índice de rentabilidade (`"rentabilidade"`): são
    duas entradas, cada uma com o seu fundamento. Sem campo estruturado para isso, texto
    ambíguo não dispara."""
    fato = entrada.parametros.get("fato")
    evidencias: list[Evidencia] = []
    for documento in _lista(ctx.exigencias.get("documentos")):
        if not _confiavel(documento):
            continue
        for frase in _frases(documento):
            if _NEGA.search(frase) or not _EXIGE.search(frase):
                continue
            piso_de_faturamento = (
                _FATURAMENTO.search(frase)
                and _PISO.search(frase)
                and _VALOR_DO_PISO.search(frase)
                and not _FATURAMENTO_ALHEIO.search(frase)
                and (not _MENSAL.search(frase) or _DO_LICITANTE.search(frase))
            )
            if (fato == "faturamento" and piso_de_faturamento) or (
                fato == "rentabilidade" and _RENTABILIDADE.search(frase)
            ):
                evidencias.append(_evidencia("documentos", documento))
                break
    if not evidencias:
        return []
    exigencia = {
        "faturamento": "faturamento mínimo",
        "rentabilidade": "índice de rentabilidade ou lucratividade",
    }[str(fato)]
    return [
        Disparo(
            resumo=f"O trecho exige {exigencia}.",
            evidencias=evidencias,
            fatos={"exigencia": exigencia},
        )
    ]


# O trecho precisa falar de capital ou de patrimônio líquido: seguro-garantia, BDI, multa e
# "capital circulante" gravados nesses campos não são ponto.
_SOBRE_CAPITAL = re.compile(
    r"\bcapital (?:social|minimo|integralizad)|\bpatrimonio liquido\b|\bpl\b"
)
# Piso ("PL inferior a 20% ... inabilita", "mínimo de") e não teto ("de até 20%").
_PISO_DE_CAPITAL = re.compile(
    r"\binferior(?:es)? a\b|\bminim[oa]s?\b|\bigual ou superior\b|\bno minimo\b|\bpelo menos\b"
)
_TETO_DE_CAPITAL = re.compile(r"\bate\b")
# O percentual gravado tem de ser o do capital ou do patrimônio: "Capital Circulante Líquido de
# 16,66% ... e Patrimônio Líquido de 10%" e "multa de 15%, limitada ao capital social" trazem
# as duas palavras e um percentual que é de outra coisa.
_PERCENTUAL_ESCRITO = re.compile(r"(\d+(?:[.,]\d+)?) ?%")
_OUTRA_GRANDEZA = re.compile(r"\bcirculante\b|\bmulta\b|\bgarantia\b|\bseguro\b|\bbdi\b")
_OUTRA_ORACAO = re.compile(r",|;|\be\b")
_ALCANCE_DO_PERCENTUAL = 80


def _percentual_e_do_capital(texto: str, percentual: Decimal) -> bool:
    """O percentual vem logo depois de "capital social"/"patrimônio líquido" ("PL mínimo de
    20%"), ou logo antes, na mesma oração ("20% de patrimônio líquido"), sem outra grandeza
    no meio."""
    for m in _PERCENTUAL_ESCRITO.finditer(texto):
        if _decimal(m[1]) != percentual:
            continue
        antes = texto[max(0, m.start() - _ALCANCE_DO_PERCENTUAL) : m.start()]
        mencoes = list(_SOBRE_CAPITAL.finditer(antes))
        if mencoes and not _OUTRA_GRANDEZA.search(antes[mencoes[-1].end() :]):
            return True
        depois = texto[m.end() : m.end() + _ALCANCE_DO_PERCENTUAL]
        mencao = _SOBRE_CAPITAL.search(depois)
        if mencao is not None:
            meio = depois[: mencao.start()]
            if not _OUTRA_GRANDEZA.search(meio) and not _OUTRA_ORACAO.search(meio):
                return True
    return False


# Tolerância de arredondamento do valor em reais: até um real acima do teto não é excesso (o
# edital arredonda o teto no centavo). Só em reais: em percentual, 0,05 ponto de um contrato
# de R$ 100 milhões seriam R$ 50 mil.
_TOLERANCIA_EM_REAIS = Decimal("1.00")

_BASES_DO_PERCENTUAL = {
    "": ("valor estimado da contratação", "do valor estimado"),
    "lote": ("valor estimado do lote ou item", "do valor do lote ou item"),
}


@_regra
def capital_ou_pl_acima_do_teto(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    """Com `percentual` (o edital fixa em % do valor estimado ou do lote), compara o
    percentual; sem ele, o valor em reais sobre o valor estimado do cadastro (tese mais
    fraca: o cadastro pode somar lotes ou anos).

    Percentual sobre o valor da PROPOSTA com linguagem de piso (Sanepar, 22.3.3: "PL inferior
    a 20% do valor da sua proposta") é hipótese a conferir: passa do teto conforme o preço
    ofertado. "Proposta" como momento ("na data de apresentação da proposta") não é base.
    Para consórcio a lei manda acrescer de 10% a 30%: o teto sobe na mesma proporção."""
    teto = Decimal(str(entrada.parametros["teto_percentual"])) / 100
    acrescimo = Decimal(str(entrada.parametros.get("acrescimo_consorcio_percentual", 0))) / 100
    estimado = ctx.edital.valor_estimado
    disparos: list[Disparo] = []
    for campo, rotulo in _ROTULOS_CAPITAL.items():
        exigido = _mapa(ctx.exigencias.get(campo))
        if exigido is None or not _confiavel(exigido):
            continue
        texto = _texto(exigido)
        if not _SOBRE_CAPITAL.search(texto):
            continue
        limite = teto * (1 + acrescimo) if _so_de_consorcio(texto) else teto
        base = str(exigido.get("base_percentual") or "") or base_do_percentual(
            str(exigido.get("trecho") or "")
        )
        do_edital = _decimal(exigido.get("percentual"))
        numero = _decimal(exigido.get("numero"))
        if do_edital is not None and not _percentual_e_do_capital(texto, do_edital):
            continue
        forca: Forca | None = None
        if base == "proposta":
            piso = _PISO_DE_CAPITAL.search(texto) and not _TETO_DE_CAPITAL.search(texto)
            acima = do_edital is not None and do_edital / 100 > limite
            if do_edital is not None and acima and piso and entrada.texto_condicional:
                percentual = f"{_numero(do_edital)}%"
                limiar = _percentual(limite / (do_edital / 100))
                disparos.append(
                    Disparo(
                        resumo=(
                            f"{rotulo.capitalize()} de {percentual} do valor da proposta. O"
                            f" limite de referência é {_percentual(limite)} do valor estimado:"
                            f" a exigência passa dele se a proposta for maior que {limiar} do"
                            " valor estimado. Confira com o preço que a empresa pretende"
                            " ofertar."
                        ),
                        evidencias=[_evidencia(campo, exigido)],
                        fatos={"exigido": rotulo, "percentual": percentual, "limiar": limiar},
                        condicional=True,
                    )
                )
            continue
        if do_edital is not None:
            razao = do_edital / 100
            nome_da_base, da_base = _BASES_DO_PERCENTUAL.get(base, _BASES_DO_PERCENTUAL[""])
            fatos = {
                "exigido": rotulo,
                "base": f"{nome_da_base}, percentual fixado no próprio edital",
            }
            resumo = f"{rotulo.capitalize()} de {{p}} {da_base}, fixado no edital"
        elif numero is not None and estimado is not None and estimado > 0:
            razao = numero / estimado
            # O valor do cadastro pode ser o total de vários lotes, de uma ata ou plurianual.
            forca = "media"
            fatos = {
                "exigido": f"{rotulo} de {_reais(numero)}",
                "base": f"valor estimado informado para a contratação ({_reais(estimado)})",
            }
            resumo = (
                f"{rotulo.capitalize()} de {_reais(numero)}: {{p}} do valor estimado do cadastro"
                f" ({_reais(estimado)}). Confira a base: em edital por lotes ou com valor anual"
                " o percentual muda"
            )
        else:
            continue
        if razao <= limite:
            continue
        if do_edital is None and numero is not None and estimado is not None:
            # Valor em reais: o teto arredondado no centavo passa do limite por frações (10%
            # de R$ 445.737,47 são R$ 44.573,747, e Bituruna escreve R$ 44.573,75).
            if numero - limite * estimado <= _TOLERANCIA_EM_REAIS:
                continue
        percentual = _percentual(razao, limite)
        disparos.append(
            Disparo(
                resumo=(
                    f"{resumo.format(p=percentual)}; limite de referência: {_percentual(limite)}."
                ),
                evidencias=[_evidencia(campo, exigido)],
                fatos={**fatos, "percentual": percentual},
                forca=forca,
                usa_valor_estimado=do_edital is None,
            )
        )
    return disparos


_VINCULO_DE_EMPREGO = re.compile(
    r"\bctps\b|\bcarteira de trabalho\b|\bvinculo empregaticio\b|\bregistro em carteira\b"
    r"|\bquadro permanente\b"
)
_OUTRO_VINCULO = re.compile(
    r"\bcontrato de prestacao\b|\bcontrato social\b|\bcontrato civil\b|\bsocio\w*"
    r"|\bcontratacao futura\b|\bdeclaracao\b|\bou\b"
)
# "..., sendo vedado o contrato de prestação de serviço ou a condição de sócio": a alternativa
# aparece para ser proibida. O que vem depois da vedação, até o fim da frase, não é opção.
_VEDA_O_RESTO = re.compile(r"\b(?:vedad[oa]s?|nao ser(?:a|ao) (?:aceit|admitid)\w*)\b[^.;]*")
# A tese é sobre o responsável técnico na HABILITAÇÃO. Registro em carteira dos empregados
# alocados e comprovação na reunião de início do contrato são obrigações da execução.
_VINCULO_NA_EXECUCAO = re.compile(
    r"\bempregados\b|\btrabalhadores\b|\binicio d[eo] contrato\b|\bassinatura do contrato\b"
    r"|\bcontratada\b|\bdurante a execucao\b|\balocad[oa]s\b"
)
_SOBRE_O_PROFISSIONAL = re.compile(
    r"\bresponsave\w* tecnic|\bprofissiona\w*|\bquadro permanente\b|\bdetentor|\bequipe tecnic"
)
# A lista continua fora do trecho ("documentos abaixo relacionados:"): a alternativa costuma
# estar no item seguinte (OE-306 27.7.1).
_FALA_DE_VINCULO = re.compile(r"\bvinculo\b|\bquadro permanente\b")
_LISTA_CONTINUA = re.compile(r"\babaixo relacionad|\bseguintes documentos\b|\ba seguir\b")


@_regra
def vinculo_empregaticio_exigido(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    """`qualificacao_pessoal[]` com `valor = "vinculo_profissional"` (a forma de vínculo que o
    edital exige do profissional). Dispara só quando o trecho fala do profissional indicado na
    habilitação, pede vínculo de emprego e não nega a exigência nem admite outra forma."""
    evidencias: list[Evidencia] = []
    for item in _lista(ctx.exigencias.get("qualificacao_pessoal")):
        if item.get("valor") != "vinculo_profissional" or not _confiavel(item):
            continue
        texto = _texto(item)
        if _VINCULO_NA_EXECUCAO.search(texto) or not _SOBRE_O_PROFISSIONAL.search(texto):
            continue
        if _LISTA_CONTINUA.search(texto) or any(_NEGA.search(f) for f in _frases(item)):
            continue
        # CTPS pedida como prova de EXPERIÊNCIA do profissional não é exigência de vínculo.
        if "experiencia" in texto and not _FALA_DE_VINCULO.search(texto):
            continue
        # O "ou" solto continua afastando (conservador), salvo dentro de uma vedação.
        if any(_OUTRO_VINCULO.search(_VEDA_O_RESTO.sub(" ", f)) for f in _frases(item)):
            continue
        if _VINCULO_DE_EMPREGO.search(texto) and _EXIGE.search(texto):
            evidencias.append(_evidencia("qualificacao_pessoal", item))
    if not evidencias:
        return []
    return [
        Disparo(
            resumo=(
                "O trecho pede carteira de trabalho ou vínculo empregatício do profissional, sem"
                " admitir outra forma de vínculo. Confira se outro item do edital admite."
            ),
            evidencias=evidencias,
        )
    ]


# --------------------------------------------------------------------------------------------
# Avaliação
# --------------------------------------------------------------------------------------------


_ORDEM_FORCA: dict[str, int] = {"forte": 0, "media": 1, "fraca": 2}


class _Fatos(dict[str, Any]):
    """Fato que a regra não informou vira texto neutro, nunca erro na leitura."""

    def __missing__(self, chave: str) -> str:
        return "(não informado)"


def _argumento(entrada: Entrada, disparo: Disparo, regime: Regime, catalogo: Catalogo) -> str:
    modelo = entrada.modelo_para(regime, disparo.condicional) or entrada.texto_modelo
    citacoes = {chave: catalogo.citacoes[chave].texto() for chave in entrada.fundamentos}
    fatos = _Fatos({**disparo.fatos, "cit": citacoes})
    return " ".join(modelo.format_map(fatos).split())


def _ressalva(entrada: Entrada, catalogo: Catalogo) -> str | None:
    if not entrada.ressalva:
        return None
    chaves = [*entrada.fundamentos, *entrada.contrarios]
    citacoes = {chave: catalogo.citacoes[chave].texto() for chave in chaves}
    texto = " ".join(entrada.ressalva.format_map(_Fatos({"cit": citacoes})).split())
    # A ressalva pode citar decisão de que só o enunciado foi lido: o aviso vai junto, na tela
    # e nas notas da minuta, como nas demais citações "a conferir".
    a_conferir = any(
        catalogo.citacoes[chave].status != "verificado"
        for chave in _chaves_citadas(entrada.ressalva)
    )
    return f"{texto} {AVISO_RESSALVA_A_CONFERIR}" if a_conferir else texto


def _forca(entrada: Entrada, disparo: Disparo, regime: Regime) -> Forca:
    """A do catálogo, rebaixada pelo disparo (dado menos seguro); hipótese é sempre fraca."""
    if disparo.condicional:
        return "fraca"
    do_catalogo = entrada.forca[regime]
    if disparo.forca is None:
        return do_catalogo
    return max(do_catalogo, disparo.forca, key=lambda f: _ORDEM_FORCA[f])


@dataclass(frozen=True)
class _PrazoDoEdital:
    evidencia: Evidencia
    data: date | None = None
    dias_antes: int | None = None
    dias_uteis: bool = False


def _data(valor: Any) -> date | None:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    try:
        return date.fromisoformat(str(valor)[:10]) if valor else None
    except ValueError:
        return None


def _prazo_do_edital(exigencias: Mapping[str, Any]) -> _PrazoDoEdital | None:
    """O prazo de impugnação lido no próprio edital: `prazos_processo[]` com
    `tipo = "impugnacao"` e uma `data` ou `dias_antes` (com `dias_uteis`). Outros tipos
    (esclarecimento, sessão, visita) não servem de prazo de protocolo."""
    for item in _lista(exigencias.get("prazos_processo")):
        if item.get("tipo") != "impugnacao" or not isinstance(item.get("trecho"), str):
            continue
        evidencia = _evidencia("prazos_processo", item)
        data = _data(item.get("data"))
        if data is not None:
            return _PrazoDoEdital(evidencia, data=data)
        dias = item.get("dias_antes")
        if isinstance(dias, int) and not isinstance(dias, bool) and 1 <= dias <= 30:
            return _PrazoDoEdital(
                evidencia, dias_antes=dias, dias_uteis=bool(item.get("dias_uteis"))
            )
    return None


def _limite_do_edital(
    do_edital: _PrazoDoEdital, sessao: datetime | None, hoje: date
) -> tuple[date | None, int | None, bool]:
    """(limite, dias úteis antes, aproveitável) do prazo lido no edital."""
    if do_edital.data is not None:
        # Data por extenso depois da sessão, ou muito longe dela, é leitura errada.
        referencia = hoje if sessao is None else sessao.date()
        longe = abs((referencia - do_edital.data).days) > 60
        depois = sessao is not None and do_edital.data > sessao.date()
        return do_edital.data, None, not (longe or depois)
    dias = do_edital.dias_antes
    if dias is None:
        return None, None, False
    if do_edital.dias_uteis:
        return (None if sessao is None else dias_uteis_antes(sessao.date(), dias)), dias, True
    if sessao is None:
        return None, None, False
    # Dias corridos: se cair em dia sem expediente, o útil anterior.
    return _util_ou_anterior(sessao.date() - timedelta(days=dias)), None, True


def calcular_prazo(
    exigencias: Mapping[str, Any],
    edital: DadosEdital,
    regime: RegimeDoEdital,
    catalogo: Catalogo,
    hoje: date,
    prazo_medido: bool = True,
) -> Prazo:
    """O limite para impugnar. Com `prazo_medido` falso, o prazo lido no edital (pela IA) não
    entra na conta: o limite é o legal e o lido vai à parte, a conferir."""
    sessao, origem_sessao = data_do_certame(
        edital.fonte, edital.data_abertura, edital.data_encerramento, catalogo
    )
    considerados: tuple[Regime, ...] = REGIMES if regime == "nao_identificado" else (regime,)
    opcoes = [
        OpcaoDePrazo(
            regime=r,
            dias_uteis_antes=catalogo.prazo.regimes[r].dias_uteis_antes,
            data_limite=(
                None
                if sessao is None
                else dias_uteis_antes(sessao.date(), catalogo.prazo.regimes[r].dias_uteis_antes)
            ),
            fundamento=_fundamento(
                catalogo.citacoes[catalogo.prazo.regimes[r].fundamento], r, catalogo
            ),
        )
        for r in considerados
    ]
    # O prazo legal que vale: o mais restritivo dos considerados.
    legal = max(opcoes, key=lambda o: o.dias_uteis_antes)
    dias: int | None = legal.dias_uteis_antes
    limite = legal.data_limite
    origem: Literal["lei", "edital"] = "lei"
    mais_curto = False

    do_edital = _prazo_do_edital(exigencias)
    lido: tuple[date | None, int | None] | None = None
    if do_edital is not None:
        limite_edital, dias_edital, aproveitavel = _limite_do_edital(do_edital, sessao, hoje)
        if not aproveitavel:
            do_edital = None
        elif not prazo_medido:
            lido = (limite_edital, dias_edital)
        elif (limite_edital is not None and limite is not None and limite_edital > limite) or (
            limite_edital is None
            and dias_edital is not None
            and dias_edital < legal.dias_uteis_antes
        ):
            # O edital dá menos antecedência que a lei: prevalece o mais restritivo.
            mais_curto = True
        else:
            dias, limite, origem = dias_edital, limite_edital, "edital"

    aviso = AVISO_PRAZO
    if regime == "nao_identificado":
        por_regime = {o.regime: o for o in opcoes}
        aviso += AVISO_PRAZO_SEM_REGIME.format(
            dias_estatal=por_regime["lei_13303"].dias_uteis_antes,
            fundamento_estatal=por_regime["lei_13303"].fundamento.texto,
            dias_direta=por_regime["lei_14133"].dias_uteis_antes,
            fundamento_direta=por_regime["lei_14133"].fundamento.texto,
        )
    elif regime == "lei_13303" and origem == "lei":
        aviso += AVISO_PRAZO_ESTATAL.format(
            dias=legal.dias_uteis_antes, fundamento=legal.fundamento.texto
        )
    if mais_curto:
        aviso += AVISO_PRAZO_EDITAL_MAIS_CURTO
    if lido is not None:
        aviso += AVISO_PRAZO_LIDO_A_CONFERIR
    return Prazo(
        data_sessao=sessao,
        origem_sessao=origem_sessao,
        data_limite=limite,
        data_segura=(
            None
            if limite is None
            else dias_uteis_antes(limite, catalogo.prazo.margem_segura_dias_uteis)
        ),
        dias_uteis_antes=dias,
        dias_uteis_restantes=None if limite is None else dias_uteis_entre(hoje, limite),
        vencido=None if limite is None else hoje > limite,
        origem=origem,
        fundamento=legal.fundamento,
        evidencia=None if do_edital is None else do_edital.evidencia,
        opcoes=opcoes,
        edital_mais_curto=mais_curto,
        aviso=aviso,
        limite_lido_a_conferir=None if lido is None else lido[0],
        dias_lidos_a_conferir=None if lido is None else lido[1],
    )


def avaliar(
    exigencias: Mapping[str, Any] | BaseModel | None,
    edital: DadosEdital,
    catalogo: Catalogo,
    hoje: date,
    medidos: frozenset[str] | None = None,
) -> Contestaveis:
    """Os pontos contestáveis do edital e o prazo-limite estimado. Sem exigências (edital não
    analisado), só o prazo.

    Ponto que se apoia em campo sem acerto medido (fora de `medidos`; padrão: o registro de
    config/ia.toml) nunca sai firme: vira hipótese a conferir (`condicional`)."""
    if medidos is None:
        medidos = campos_medidos()
    if isinstance(exigencias, BaseModel):
        exigencias = exigencias.model_dump(mode="json")
    dados: Mapping[str, Any] = exigencias or {}
    do_edital, origem = regime_do_edital(edital.fonte, edital.orgao_nome, catalogo)
    # Sem saber o regime, vale o texto que afirma menos: o da estatal (analogia, pede
    # justificativa). A minuta não sai nesse caso.
    regime: Regime = "lei_13303" if do_edital == "nao_identificado" else do_edital
    ctx = Contexto(exigencias=dados, edital=edital, regime=regime)
    pontos: list[PontoContestavel] = []
    for entrada in catalogo.entradas:
        if regime not in entrada.aplicabilidade:
            continue
        fundamentos = [
            _fundamento(catalogo.citacoes[chave], regime, catalogo)
            for chave in entrada.fundamentos
            if catalogo.citacoes[chave].vale_em(regime)
        ]
        for disparo in REGRAS[entrada.regra](ctx, entrada):
            valor_lido = (
                disparo.usa_valor_estimado
                and edital.valor_do_edital
                and "valor_estimado" not in medidos
            )
            nao_medido = not disparo.condicional and (
                valor_lido or any(not medido(e.campo, medidos, dados) for e in disparo.evidencias)
            )
            argumento = TEXTO_NAO_MEDIDO
            if nao_medido:
                disparo = replace(
                    disparo, condicional=True, resumo=f"{AVISO_NAO_MEDIDO} {disparo.resumo}"
                )
                titulo = entrada.titulo_nao_medido or f"A conferir: {entrada.titulo}"
            else:
                argumento = _argumento(entrada, disparo, regime, catalogo)
                titulo = entrada.titulo
                if disparo.condicional and entrada.titulo_condicional:
                    titulo = entrada.titulo_condicional
            pontos.append(
                PontoContestavel(
                    id=entrada.id,
                    titulo=titulo,
                    forca=_forca(entrada, disparo, regime),
                    origem=entrada.origem[regime],
                    condicional=disparo.condicional,
                    tipo_pedido=entrada.tipo_pedido,
                    regime=regime,
                    resumo=disparo.resumo,
                    argumento=argumento,
                    ressalva=_ressalva(entrada, catalogo),
                    # Hipótese não tem "fundamento": o Radar não decidiu se há o que contestar.
                    fundamentos=[] if disparo.condicional else fundamentos,
                    evidencias=disparo.evidencias,
                )
            )
    pontos.sort(key=lambda p: (p.condicional, _ORDEM_FORCA[p.forca]))
    return Contestaveis(
        versao_catalogo=catalogo.versao,
        regime=do_edital,
        regime_origem=origem,
        prazo=calcular_prazo(
            dados, edital, do_edital, catalogo, hoje, medido("prazo_processo", medidos)
        ),
        pontos=pontos,
    )
