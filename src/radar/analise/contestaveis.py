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
"""

import re
import tomllib
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from importlib import resources
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

# Os dois regimes que o catálogo conhece (chaves de força, prazo e texto)...
Regime = Literal["lei_14133", "lei_13303"]
REGIMES: tuple[Regime, ...] = get_args(Regime)
# ...e o que se sabe do órgão do edital: quando não dá para dizer, não se presume nenhum.
RegimeDoEdital = Literal["lei_14133", "lei_13303", "nao_identificado"]
Forca = Literal["forte", "media", "fraca"]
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
AVISO_PRAZO_EDITAL_MAIS_CURTO = (
    " O trecho do edital indica menos antecedência que o prazo legal considerado; o Radar"
    " manteve o legal, mais restritivo. Confira no edital."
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
    regra: str
    condicao: str
    tipo_pedido: TipoPedido
    aplicabilidade: list[Regime]
    forca: dict[Regime, Forca]
    parametros: dict[str, Any] = {}
    fundamentos: list[str]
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
    if _SUSPEITO.search(entrada.titulo) or _SIGLA.search(entrada.titulo):
        raise CatalogoInvalido(f"entrada {entrada.id}: citação escrita à mão no título")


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


class PontoContestavel(BaseModel):
    id: str
    titulo: str
    forca: Forca
    # O Radar não tem o dado que decide (ex.: quantidade total da parcela): conferir antes.
    condicional: bool
    tipo_pedido: TipoPedido
    regime: Regime
    resumo: str
    argumento: str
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
    """Evidência em conflito ou com número sem lastro no edital não sustenta ponto nenhum."""
    return not (
        item.get("conflito") or item.get("numero_sem_lastro") or item.get("quantidade_sem_lastro")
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


@_regra
def atestado_acima_da_fracao(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    fracao_maxima = Decimal(str(entrada.parametros["fracao_maxima"]))
    disparos: list[Disparo] = []
    sem_total: list[tuple[Mapping[str, Any], Decimal]] = []
    for atestado in _lista(ctx.exigencias.get("atestados")):
        exigido = _decimal(atestado.get("quantidade"))
        if exigido is None or exigido <= 0 or not _confiavel(atestado):
            continue
        # `quantidade_total` ainda não sai da extração: hoje o caminho é sempre o condicional.
        total = _decimal(atestado.get("quantidade_total"))
        unidade = atestado.get("unidade")
        unidade_total = atestado.get("unidade_total") or unidade
        if total is None or total <= 0 or _plano(str(unidade_total)) != _plano(str(unidade)):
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
        exigidos = "; ".join(_quantidade(q, a.get("unidade")) for a, q in sem_total)
        disparos.append(
            Disparo(
                resumo=(
                    "Verificar quantidade total: o edital exige atestado com quantidade mínima"
                    f" ({exigidos}) e o Radar não tem o total da parcela para calcular o"
                    " percentual."
                ),
                evidencias=[_evidencia("atestados", a) for a, _ in sem_total],
                fatos={"exigido": exigidos},
                condicional=True,
            )
        )
    return disparos


# A frase trata do atestado (e não do objeto, do pagamento ou do local da obra).
_SOBRE_ATESTADO = re.compile(r"\batestad\w*|\bcertid\w* de acervo|\bexperiencia\b|\bcomprov\w*")
_LIMITE_TEMPO = re.compile(
    r"\bnos? ultimos? (?:\d+|\w+)(?: \(\w+\))? (?:anos|meses)\b"
    r"|\b(?:emitid|expedid|executad|realizad)\w* ha (?:menos de|no maximo|ate)\b"
)
# "executado no estado": particípio que qualifica o atestado. "será realizada no município" é
# o local de execução do objeto, não exigência de sede: o futuro passivo fica de fora.
_LIMITE_LOCAL = re.compile(
    r"(?<!sera )(?<!serao )(?<!ser )(?<!serem )(?<!for )(?<!forem )"
    r"\b(?:executad|realizad|prestad)[oa]s?"
    r"[^,]{0,40}?\b(?:no|neste|dentro do) (?:estado|municipio)\b"
)


@_regra
def atestado_com_limite_de_tempo_ou_local(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    disparos: list[Disparo] = []
    for atestado in _lista(ctx.exigencias.get("atestados")):
        if not _confiavel(atestado):
            continue
        limites: list[str] = []
        for frase in _frases(atestado):
            if not _SOBRE_ATESTADO.search(frase) or _NEGA.search(frase):
                continue
            if _LIMITE_TEMPO.search(frase):
                limites.append("limite de tempo")
            # "no Estado ou fora dele" não restringe local nenhum.
            if _LIMITE_LOCAL.search(frase) and "ou fora" not in frase:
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
)
# A proibição e o "somatório" na mesma oração (sem vírgula no meio): "não será aceito atestado
# sem registro, sendo admitido o somatório" não é vedação ao somatório.
_SEM_SOMATORIO = re.compile(
    r"\b(?:vedad[oa]|proibid[oa]|nao sera(?:o)? (?:admitid|aceit|permitid)\w*"
    r"|nao (?:se )?(?:admit|aceit|permit)\w*|nao e (?:admitid|aceit|permitid)\w*)"
    r"[^,]{0,50}?\bsomatorio\b"
    r"|\bsomatorio\b[^,]{0,40}?\b(?:nao sera(?:o)? (?:admitid|aceit|permitid)\w*"
    r"|nao e (?:admitid|aceit|permitid)\w*|e vedad[oa]|e proibid[oa])"
)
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


@_regra
def atestado_com_numero_minimo(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    disparos: list[Disparo] = []
    for atestado in _lista(ctx.exigencias.get("atestados")):
        if not _confiavel(atestado):
            continue
        restricoes: list[str] = []
        for frase in _frases(atestado):
            if _NEGA.search(frase):
                continue
            hipotese = _HIPOTESE.search(frase) and not _IMPOE.search(frase)
            if (m := _MINIMO_ATESTADOS.search(frase)) and not hipotese:
                minimo = int(m[1]) if m[1].isdigit() else _POR_EXTENSO.get(m[1], 0)
                if minimo >= 2:
                    restricoes.append(f"número mínimo de {minimo} atestados")
            # Oração a oração: "não é vedada a subcontratação, mas é vedado o somatório" veda.
            veda = any(
                _SEM_SOMATORIO.search(oracao)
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
                resumo=f"Atestados com {restricao}.",
                evidencias=[_evidencia("atestados", atestado)],
                fatos={"restricao": restricao},
            )
        )
    return _juntar(disparos, "restricao")


@_regra
def visita_obrigatoria_sem_declaracao(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    visita = _mapa(ctx.exigencias.get("visita_tecnica"))
    if visita is None or visita.get("valor") != "obrigatoria" or not _confiavel(visita):
        return []
    if any("declaracao" in frase for frase in _frases(visita)):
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


@_regra
def consorcio_vedado(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    consorcio = _mapa(ctx.exigencias.get("consorcio"))
    if consorcio is None or consorcio.get("valor") != "vedado" or not _confiavel(consorcio):
        return []
    return [
        Disparo(
            resumo=(
                "Consórcio vedado. O edital raramente traz a justificativa: peça que o órgão a"
                " indique antes de pensar em impugnar."
            ),
            evidencias=[_evidencia("consorcio", consorcio)],
        )
    ]


@_regra
def indices_contabeis_fora_do_usual(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    """`indices_contabeis[]`: `indice` (lg, lc, sg, eg), `operador` (>=, >, <=, <) e `numero`.
    Operador nulo (a extração achou o sentido contrário ao usual) não dispara."""
    minimos = entrada.parametros.get("limites_minimos", {})
    maximos = entrada.parametros.get("limites_maximos", {})
    achados: list[tuple[str, Mapping[str, Any]]] = []
    for item in _lista(ctx.exigencias.get("indices_contabeis")):
        indice = str(item.get("indice") or "").lower()
        numero = _decimal(item.get("numero"))
        operador = item.get("operador")
        if numero is None or not _confiavel(item):
            continue
        if indice in minimos and operador in (">=", ">"):
            if numero > Decimal(str(minimos[indice])):
                achados.append((f"{indice.upper()} {operador} {_numero(numero)}", item))
        elif indice in maximos and operador in ("<=", "<"):
            if numero < Decimal(str(maximos[indice])):
                achados.append((f"{indice.upper()} {operador} {_numero(numero)}", item))
    if not achados:
        return []
    indices = ", ".join(texto for texto, _ in achados)
    return [
        Disparo(
            resumo=(
                f"Índice contábil mais rigoroso que o parâmetro de triagem: {indices}."
                " O edital precisa trazer a justificativa do índice."
            ),
            evidencias=[_evidencia("indices_contabeis", item) for _, item in achados],
            fatos={"indices": indices},
        )
    ]


_PISO = re.compile(
    r"\bminim[oa]s?\b|\bnao inferior(?:es)? a\b|\bigual ou superior\b|\bno minimo\b"
    r"|\bsuperior(?:es)? a\b|\bpelo menos\b"
)
# "Faturamento" que não é requisito de habilitação: cobrança do contrato ou porte da empresa.
_FATURAMENTO_ALHEIO = re.compile(
    r"\bmedic\w*|\bnotas? fisca\w*|\bpagamento\w*|\btratamento diferenciado\b|\bmicroempresa\w*"
    r"|\bpequeno porte\b|\blimite legal\b|\bme/epp\b|\bepp\b|\bemitid\w*|\bemissao\b"
    r"|\bnao ultrapass\w*|\bnao exced\w*"
)
_RENTABILIDADE = re.compile(r"\b(?:indices?|grau|taxa) de (?:rentabilidade|lucratividade)\b")


@_regra
def faturamento_ou_rentabilidade(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    """Só os documentos de habilitação, e só a frase que exige um piso de faturamento ou um
    índice de rentabilidade. Sem campo estruturado para isso, texto ambíguo não dispara."""
    disparos: list[Disparo] = []
    for documento in _lista(ctx.exigencias.get("documentos")):
        if not _confiavel(documento):
            continue
        exigencias: list[str] = []
        for frase in _frases(documento):
            if _NEGA.search(frase) or not _EXIGE.search(frase):
                continue
            if (
                "faturamento" in frase
                and _PISO.search(frase)
                and not _FATURAMENTO_ALHEIO.search(frase)
            ):
                exigencias.append("faturamento mínimo")
            if _RENTABILIDADE.search(frase):
                exigencias.append("índice de rentabilidade ou lucratividade")
        if not exigencias:
            continue
        exigencia = " e ".join(dict.fromkeys(exigencias))
        disparos.append(
            Disparo(
                resumo=f"O trecho exige {exigencia}.",
                evidencias=[_evidencia("documentos", documento)],
                fatos={"exigencia": exigencia},
            )
        )
    return _juntar(disparos, "exigencia")


_ROTULOS_CAPITAL = {
    "capital_social_minimo": "capital social mínimo",
    "patrimonio_liquido_minimo": "patrimônio líquido mínimo",
}


@_regra
def capital_ou_pl_acima_do_teto(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    """Com `percentual` (o edital fixa em % do valor estimado), compara o percentual; sem ele,
    o valor em reais sobre o valor estimado do cadastro."""
    teto = Decimal(str(entrada.parametros["teto_percentual"])) / 100
    estimado = ctx.edital.valor_estimado
    disparos: list[Disparo] = []
    for campo, rotulo in _ROTULOS_CAPITAL.items():
        exigido = _mapa(ctx.exigencias.get(campo))
        if exigido is None or not _confiavel(exigido):
            continue
        # Percentual sobre o valor da PROPOSTA não é o da lei (que fala do valor estimado), e
        # costuma ser teto ("até 20% do valor da proposta"): sem base certa, não é ponto.
        if any("proposta" in frase for frase in _frases(exigido)):
            continue
        do_edital = _decimal(exigido.get("percentual"))
        numero = _decimal(exigido.get("numero"))
        if do_edital is not None:
            razao = do_edital / 100
            fatos = {
                "exigido": rotulo,
                "base": "valor estimado da contratação, percentual fixado no próprio edital",
            }
            resumo = f"{rotulo.capitalize()} de {{p}} do valor estimado, fixado no edital"
        elif numero is not None and estimado is not None and estimado > 0:
            razao = numero / estimado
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
        if razao <= teto:
            continue
        percentual = _percentual(razao, teto)
        disparos.append(
            Disparo(
                resumo=f"{resumo.format(p=percentual)}; limite de referência: {_percentual(teto)}.",
                evidencias=[_evidencia(campo, exigido)],
                fatos={**fatos, "percentual": percentual},
            )
        )
    return disparos


_VINCULO_DE_EMPREGO = re.compile(
    r"\bctps\b|\bcarteira de trabalho\b|\bvinculo empregaticio\b|\bregistro em carteira\b"
)
_OUTRO_VINCULO = re.compile(
    r"\bcontrato de prestacao\b|\bcontrato social\b|\bcontrato civil\b|\bsocio\w*"
    r"|\bcontratacao futura\b|\bdeclaracao\b|\bou\b"
)


@_regra
def vinculo_empregaticio_exigido(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    """`qualificacao_pessoal[]` com `valor = "vinculo_profissional"` (a forma de vínculo que o
    edital exige do profissional). Dispara só quando o trecho pede vínculo de emprego e não
    nega a exigência nem admite outra forma."""
    evidencias: list[Evidencia] = []
    for item in _lista(ctx.exigencias.get("qualificacao_pessoal")):
        if item.get("valor") != "vinculo_profissional" or not _confiavel(item):
            continue
        frases = _frases(item)
        if any(_NEGA.search(f) or _OUTRO_VINCULO.search(f) for f in frases):
            continue
        if any(_VINCULO_DE_EMPREGO.search(f) and _EXIGE.search(f) for f in frases):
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


class _Fatos(dict[str, Any]):
    """Fato que a regra não informou vira texto neutro, nunca erro na leitura."""

    def __missing__(self, chave: str) -> str:
        return "(não informado)"


def _argumento(entrada: Entrada, disparo: Disparo, regime: Regime, catalogo: Catalogo) -> str:
    modelo = entrada.modelo_para(regime, disparo.condicional) or entrada.texto_modelo
    citacoes = {chave: catalogo.citacoes[chave].texto() for chave in entrada.fundamentos}
    fatos = _Fatos({**disparo.fatos, "cit": citacoes})
    return " ".join(modelo.format_map(fatos).split())


_ORDEM_FORCA = {"forte": 0, "media": 1, "fraca": 2}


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
) -> Prazo:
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
    if do_edital is not None:
        limite_edital, dias_edital, aproveitavel = _limite_do_edital(do_edital, sessao, hoje)
        if not aproveitavel:
            do_edital = None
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
    )


def avaliar(
    exigencias: Mapping[str, Any] | BaseModel | None,
    edital: DadosEdital,
    catalogo: Catalogo,
    hoje: date,
) -> Contestaveis:
    """Os pontos contestáveis do edital e o prazo-limite estimado. Sem exigências (edital não
    analisado), só o prazo."""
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
            pontos.append(
                PontoContestavel(
                    id=entrada.id,
                    titulo=entrada.titulo,
                    forca="fraca" if disparo.condicional else entrada.forca[regime],
                    condicional=disparo.condicional,
                    tipo_pedido=entrada.tipo_pedido,
                    regime=regime,
                    resumo=disparo.resumo,
                    argumento=_argumento(entrada, disparo, regime, catalogo),
                    fundamentos=fundamentos,
                    evidencias=disparo.evidencias,
                )
            )
    pontos.sort(key=lambda p: (p.condicional, _ORDEM_FORCA[p.forca]))
    return Contestaveis(
        versao_catalogo=catalogo.versao,
        regime=do_edital,
        regime_origem=origem,
        prazo=calcular_prazo(dados, edital, do_edital, catalogo, hoje),
        pontos=pontos,
    )
