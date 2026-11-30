"""Pontos contestáveis de um edital: detecção determinística sobre um catálogo fechado.

Sem IA e sem custo: as regras leem as exigências já extraídas e os dados do edital, e só citam
o que está em `config/catalogo_contestaveis.toml`. A minuta (`radar.analise.minuta_contestaveis`)
é montada por template com as mesmas entradas.

As exigências entram como o JSON gravado em `analise_edital.exigencias` (ou um `Exigencias`).
Ler o dicionário, e não o modelo, deixa as regras prontas para campos que a extração ainda não
produz (`indices_contabeis`, `pl_percentual`, `qualificacao_pessoal`, `prazos_processo`,
`atestados[].quantidade_total`): campo ausente ou em formato inesperado não dispara nada.
"""

import re
import tomllib
import unicodedata
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

Regime = Literal["14133", "13303-analogia"]
REGIMES: tuple[str, ...] = get_args(Regime)
Forca = Literal["forte", "media", "fraca"]
StatusCitacao = Literal["verificado", "secundario"]
TipoPedido = Literal["impugnacao", "esclarecimento"]
OrigemRegime = Literal["fonte", "nome_orgao", "padrao"]

AVISO_PRAZO = (
    "Estimativa: dias úteis contados com os feriados nacionais (sem feriado estadual ou"
    " municipal, sem ponto facultativo). O prazo do edital e do regulamento do órgão prevalece."
)
AVISO_PRAZO_ESTATAL = (
    " Para estatais (Lei 13.303/2016), o prazo do regulamento interno não foi verificado:"
    " o cálculo usa o da Lei 14.133/2021 por analogia. Confira no edital."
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
    dispositivo: str | None = None
    tribunal: str | None = None
    numero: str | None = None
    ano: str | None = None
    colegiado: str | None = None
    # Vazio: vale em todo regime (a lei 14.133, nas estatais, "por analogia").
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

    def modelo_para(self, regime: str) -> str:
        if regime == "13303-analogia" and self.texto_modelo_13303:
            return self.texto_modelo_13303
        return self.texto_modelo


class ConfigRegimes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    padrao: Regime
    fontes_13303: list[str]
    termos_orgao_13303: list[str]
    leis: dict[Regime, str]


class ConfigPrazo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dias_uteis_antes: int = Field(ge=1, le=30)
    fundamento: str


class Catalogo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    versao: str
    regimes: ConfigRegimes
    prazo: ConfigPrazo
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


def _conferir_entrada(entrada: Entrada, catalogo: Catalogo) -> None:
    if entrada.regra not in REGRAS:
        raise CatalogoInvalido(f"entrada {entrada.id}: regra desconhecida {entrada.regra!r}")
    soltas = [chave for chave in entrada.fundamentos if chave not in catalogo.citacoes]
    if soltas:
        raise CatalogoInvalido(f"entrada {entrada.id}: citação fora do catálogo: {soltas}")
    if set(entrada.forca) != set(entrada.aplicabilidade):
        raise CatalogoInvalido(f"entrada {entrada.id}: `forca` e `aplicabilidade` não batem")
    textos = {
        "14133": entrada.texto_modelo,
        "13303-analogia": entrada.modelo_para("13303-analogia"),
    }
    condicional = entrada.texto_condicional
    for regime, texto in [*textos.items(), *((r, condicional) for r in REGIMES if condicional)]:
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
            if regime in entrada.aplicabilidade and not citacao.vale_em(regime):
                raise CatalogoInvalido(
                    f"entrada {entrada.id}: {chave!r} não vale no regime {regime}"
                )
        # Fora dos marcadores, o texto-modelo não pode trazer citação escrita à mão.
        livres = citacoes_fora_do_catalogo(_CAMPO_FORMATO.sub("", texto), catalogo)
        if livres or _CITACAO_QUALQUER.search(_CAMPO_FORMATO.sub("", texto)):
            raise CatalogoInvalido(
                f"entrada {entrada.id}: citação escrita à mão no texto-modelo; use {{cit[chave]}}"
            )


def ler_catalogo(conteudo: bytes) -> Catalogo:
    dados = tomllib.loads(conteudo.decode("utf-8"))
    dados["citacoes"] = {
        chave: {**valor, "chave": chave} for chave, valor in dados.get("citacoes", {}).items()
    }
    catalogo = Catalogo.model_validate(dados)
    for citacao in catalogo.citacoes.values():
        _conferir_citacao(citacao)
    if catalogo.prazo.fundamento not in catalogo.citacoes:
        raise CatalogoInvalido("prazo: fundamento fora do catálogo")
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

_ACORDAO = re.compile(
    r"\bAc(?:[óo]rd[ãa]o|\.)\s*(?:d[oa]\s+)?(?:TC[UE][\w-]*\s*)?(?:n[ºo°.]*\s*)?"
    r"(\d[\d.]*)\s*/\s*(\d{4})",
    re.IGNORECASE,
)
_SUMULA = re.compile(
    r"\bS[úu]mula(?:\s+vinculante)?(?:\s+d[oa])?(?:\s+(?:TC[UE][\w-]*|ST[FJ]))?\s*"
    r"(?:n[ºo°.]*\s*)?(\d+)",
    re.IGNORECASE,
)
_LEI = re.compile(
    r"\bLei(?:\s+(?:federal|complementar|estadual|municipal))?\s*(?:n[ºo°.]*\s*)?(\d[\d.]*\d)",
    re.IGNORECASE,
)
_ARTIGO = re.compile(r"\bart(?:igos?|s?\.)\s*(\d+)", re.IGNORECASE)
# Norma de tipo que o catálogo não tem.
_OUTRA_NORMA = re.compile(
    r"\b(?:Decreto(?:-Lei)?|Instru[çc][ãa]o Normativa|Resolu[çc][ãa]o|Portaria|Enunciado)"
    r"\s*(?:\w+\s+)?(?:n[ºo°.]*\s*)?\d[\d./-]*",
    re.IGNORECASE,
)
# Para o texto-modelo: qualquer menção a artigo, súmula ou acórdão, mesmo sem número.
_CITACAO_QUALQUER = re.compile(r"\b(?:art\.|artigo|s[úu]mula|ac[óo]rd[ãa]o)", re.IGNORECASE)


def _digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto)


def citacoes_fora_do_catalogo(texto: str, catalogo: Catalogo) -> list[str]:
    """As citações de `texto` que não estão no catálogo (vazio = texto aprovado).

    Linhas de citação literal do edital (as que começam com `>`) ficam de fora: o edital pode
    citar o que quiser; quem não pode é o texto que o Radar escreve.
    """
    proprio = "\n".join(linha for linha in texto.splitlines() if not linha.lstrip().startswith(">"))
    citacoes = catalogo.citacoes.values()
    acordaos = {(_digitos(c.numero or ""), c.ano) for c in citacoes if c.tipo == "acordao"}
    sumulas = {c.numero for c in citacoes if c.tipo == "sumula"}
    # Só o número (sem o ano): "Lei 14.133" e "Lei nº 14.133/2021" são a mesma.
    leis = {_digitos((c.lei or "").split("/")[0]) for c in citacoes if c.tipo == "lei"}
    leis |= {_digitos(lei.split("/")[0]) for lei in catalogo.regimes.leis.values()}
    artigos = {c.artigo for c in citacoes if c.tipo == "lei"}
    fora: list[str] = []
    for m in _ACORDAO.finditer(proprio):
        if (_digitos(m[1]), m[2]) not in acordaos:
            fora.append(m[0])
    for m in _SUMULA.finditer(proprio):
        if m[1] not in sumulas:
            fora.append(m[0])
    for m in _LEI.finditer(proprio):
        if _digitos(m[1]) not in leis:
            fora.append(m[0])
    for m in _ARTIGO.finditer(proprio):
        if m[1] not in artigos:
            fora.append(m[0])
    fora.extend(m[0] for m in _OUTRA_NORMA.finditer(proprio))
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
) -> tuple[Regime, OrigemRegime]:
    """Estatal (Lei 13.303 + regulamento próprio) ou Lei 14.133, e de onde veio a resposta."""
    if fonte in catalogo.regimes.fontes_13303:
        return "13303-analogia", "fonte"
    nome = _plano(orgao_nome or "")
    if any(
        re.search(rf"(?<![a-z0-9]){re.escape(termo)}(?![a-z0-9])", nome)
        for termo in catalogo.regimes.termos_orgao_13303
    ):
        return "13303-analogia", "nome_orgao"
    return catalogo.regimes.padrao, "padrao"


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


def feriado_nacional(dia: date) -> bool:
    """Feriados nacionais fixos e a Sexta-feira Santa. Carnaval e Corpus Christi (pontos
    facultativos) e feriados locais ficam de fora."""
    return (dia.month, dia.day) in _FERIADOS_FIXOS or dia == _pascoa(dia.year) - timedelta(days=2)


def dia_util(dia: date) -> bool:
    return dia.weekday() < 5 and not feriado_nacional(dia)


def dias_uteis_antes(abertura: date, quantos: int) -> date:
    """O `quantos`-ésimo dia útil antes de `abertura` (o dia da abertura não conta)."""
    dia = abertura
    faltam = quantos
    while faltam > 0:
        dia -= timedelta(days=1)
        if dia_util(dia):
            faltam -= 1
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


class Prazo(BaseModel):
    """Último dia para impugnar ou pedir esclarecimento. Sempre estimativa."""

    data_abertura: datetime | None
    data_limite: date | None
    dias_uteis_antes: int
    dias_uteis_restantes: int | None
    vencido: bool | None
    # `lei`: o número de dias do catálogo; `edital`: o que a extração leu no próprio edital.
    origem: Literal["lei", "edital"]
    fundamento: FundamentoPonto | None
    evidencia: Evidencia | None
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
    regime: Regime
    regime_origem: OrigemRegime
    prazo: Prazo
    pontos: list[PontoContestavel]


@dataclass(frozen=True)
class DadosEdital:
    fonte: str
    orgao_nome: str | None = None
    valor_estimado: Decimal | None = None
    # A sessão de abertura do certame. Quem chama escolhe a data (ver `data_do_certame`).
    data_abertura: datetime | None = None


def data_do_certame(abertura: datetime | None, encerramento: datetime | None) -> datetime | None:
    """A data da sessão: a mais tardia das duas.

    No PNCP e na Caesb, `data_abertura_proposta` é o início do recebimento das propostas e a
    sessão é no encerramento; na Sanepar a sessão é a "abertura"; na Compesa e no DAE as duas
    são iguais. A mais tardia é a sessão em todos esses casos.
    """
    datas = [d for d in (abertura, encerramento) if d is not None]
    return max(datas) if datas else None


def _fundamento(citacao: Citacao, regime: str, catalogo: Catalogo) -> FundamentoPonto:
    lei_do_regime = catalogo.regimes.leis.get(regime)  # type: ignore[call-overload]
    return FundamentoPonto(
        chave=citacao.chave,
        tipo=citacao.tipo,
        texto=citacao.texto(),
        status=citacao.status,
        resumo=citacao.resumo,
        fonte=citacao.fonte,
        por_analogia=citacao.tipo == "lei" and citacao.lei != lei_do_regime,
    )


# --------------------------------------------------------------------------------------------
# Leitura tolerante das exigências
# --------------------------------------------------------------------------------------------


def _decimal(valor: Any) -> Decimal | None:
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, Mapping):
        return _decimal(valor.get("numero", valor.get("valor")))
    try:
        numero = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    return numero if numero.is_finite() else None


def _mapa(valor: Any) -> Mapping[str, Any] | None:
    return valor if isinstance(valor, Mapping) else None


def _lista(valor: Any) -> list[Mapping[str, Any]]:
    """Lista de objetos, aceitando um objeto só ou `{nome: objeto}`."""
    if isinstance(valor, Mapping):
        if "trecho" in valor:
            return [valor]
        return [
            {"nome": chave, **item} if isinstance(item, Mapping) else {"nome": chave, "valor": item}
            for chave, item in valor.items()
        ]
    if isinstance(valor, list):
        return [item for item in valor if isinstance(item, Mapping)]
    return []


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


def _texto_de(item: Mapping[str, Any]) -> str:
    return _plano(" ".join(str(item.get(c) or "") for c in ("descricao", "trecho", "observacao")))


# Dados do edital, não exigências: não entram na busca por texto.
_FORA_DA_BUSCA = {"valor_estimado", "orcamento_sigiloso", "municipio_execucao", "prazos_processo"}


def _com_trecho(no: Any, campo: str) -> Iterator[tuple[str, Mapping[str, Any]]]:
    if isinstance(no, Mapping):
        if isinstance(no.get("trecho"), str):
            yield campo, no
            return
        for valor in no.values():
            yield from _com_trecho(valor, campo)
    elif isinstance(no, list):
        for valor in no:
            yield from _com_trecho(valor, campo)


def _trechos(
    exigencias: Mapping[str, Any], campos: tuple[str, ...] | None = None
) -> list[tuple[str, Mapping[str, Any]]]:
    """(campo, objeto com `trecho`) de todas as exigências, ou só de `campos`."""
    achados: list[tuple[str, Mapping[str, Any]]] = []
    for campo, valor in exigencias.items():
        if campo in _FORA_DA_BUSCA or (campos is not None and campo not in campos):
            continue
        achados.extend(item for item in _com_trecho(valor, campo) if _confiavel(item[1]))
    return achados


def _numero(valor: Decimal) -> str:
    texto = f"{valor.normalize():f}"
    inteiro, _, fracao = texto.partition(".")
    grupos = f"{int(inteiro):,}".replace(",", ".")
    return f"{grupos},{fracao}" if fracao else grupos


def _reais(valor: Decimal) -> str:
    inteiro, _, centavos = f"{valor:,.2f}".partition(".")
    return f"R$ {inteiro.replace(',', '.')},{centavos}"


def _percentual(fracao: Decimal) -> str:
    return f"{_numero((fracao * 100).quantize(Decimal('0.1')))}%"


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
    fatos: dict[str, str] = field(default_factory=dict)
    condicional: bool = False


Regra = Callable[[Contexto, Entrada], list[Disparo]]
REGRAS: dict[str, Regra] = {}


def _regra(funcao: Regra) -> Regra:
    REGRAS[funcao.__name__] = funcao
    return funcao


def _quantidade(valor: Decimal, unidade: Any) -> str:
    return f"{_numero(valor)} {unidade or ''}".strip()


def _descricao(atestado: Mapping[str, Any]) -> str:
    """A descrição do atestado entra no argumento; se ela trouxer citação (o edital cita o que
    quiser), fica um texto neutro: no texto do Radar só entra citação do catálogo."""
    descricao = " ".join(str(atestado.get("descricao") or "").split())
    if not descricao or _CITACAO_QUALQUER.search(descricao) or _LEI.search(descricao):
        return "serviço descrito no trecho do edital"
    return descricao


@_regra
def atestado_acima_da_fracao(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    fracao_maxima = Decimal(str(entrada.parametros["fracao_maxima"]))
    disparos: list[Disparo] = []
    sem_total: list[tuple[Mapping[str, Any], Decimal]] = []
    for atestado in _lista(ctx.exigencias.get("atestados")):
        exigido = _decimal(atestado.get("quantidade"))
        if exigido is None or exigido <= 0 or not _confiavel(atestado):
            continue
        total = _decimal(atestado.get("quantidade_total"))
        unidade = atestado.get("unidade")
        unidade_total = atestado.get("unidade_total") or unidade
        if total is None or total <= 0 or _plano(str(unidade_total)) != _plano(str(unidade)):
            sem_total.append((atestado, exigido))
            continue
        razao = exigido / total
        if razao <= fracao_maxima:
            continue
        texto_exigido = f"{_quantidade(exigido, unidade)} de {_descricao(atestado)}"
        disparos.append(
            Disparo(
                resumo=(
                    f"Atestado de {texto_exigido}: {_percentual(razao)} do total da parcela"
                    f" ({_quantidade(total, unidade)}); o limite é {_percentual(fracao_maxima)}."
                ),
                evidencias=[_evidencia("atestados", atestado)],
                fatos={
                    "exigido": texto_exigido,
                    "percentual": _percentual(razao),
                    "total": _quantidade(total, unidade),
                },
            )
        )
    if sem_total and entrada.texto_condicional:
        exigidos = "; ".join(
            f"{_quantidade(q, a.get('unidade'))} de {_descricao(a)}" for a, q in sem_total
        )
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


_LIMITE_TEMPO = re.compile(
    r"\bnos? ultimos? (?:\d+|\w+)(?: \(\w+\))? (?:anos|meses)\b"
    r"|\b(?:emitid|expedid|executad|realizad)\w* ha (?:menos de|no maximo|ate)\b"
    r"|\bnao superior(?:es)? a \d+ (?:anos|meses)\b"
)
_LIMITE_LOCAL = re.compile(
    r"\b(?:executad|realizad|prestad)\w*[^.;]{0,40}?\b(?:no|neste|dentro do) (?:estado|municipio)\b"
)


@_regra
def atestado_com_limite_de_tempo_ou_local(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    disparos: list[Disparo] = []
    for campo, item in _trechos(ctx.exigencias, ("atestados", "qualificacao_pessoal")):
        texto = _texto_de(item)
        limites = [
            nome
            for nome, padrao in (("tempo", _LIMITE_TEMPO), ("local", _LIMITE_LOCAL))
            if padrao.search(texto)
        ]
        if not limites:
            continue
        limite = " e ".join(f"limite de {nome}" for nome in limites)
        disparos.append(
            Disparo(
                resumo=f"Atestado com {limite}.",
                evidencias=[_evidencia(campo, item)],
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
_SEM_SOMATORIO = re.compile(
    r"\b(?:vedad[oa]|proibid[oa]|nao sera(?:o)? (?:admitid|aceit|permitid)\w*|nao se admit\w*)"
    r"[^.;]{0,60}?\bsomatorio\b"
    r"|\bsomatorio[^.;]{0,40}?\bnao sera(?:o)? (?:admitid|aceit|permitid)\w*"
)
_ATESTADO_UNICO = re.compile(r"\b(?:em )?um unico atestado\b|\batestado unico\b")


@_regra
def atestado_com_numero_minimo(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    disparos: list[Disparo] = []
    for campo, item in _trechos(ctx.exigencias, ("atestados", "qualificacao_pessoal")):
        texto = _texto_de(item)
        restricoes: list[str] = []
        if m := _MINIMO_ATESTADOS.search(texto):
            minimo = int(m[1]) if m[1].isdigit() else _POR_EXTENSO.get(m[1], 0)
            if minimo >= 2:
                restricoes.append(f"número mínimo de {minimo} atestados")
        if _SEM_SOMATORIO.search(texto):
            restricoes.append("vedação ao somatório de atestados")
        elif _ATESTADO_UNICO.search(texto):
            restricoes.append("comprovação em um único atestado")
        if not restricoes:
            continue
        restricao = " e ".join(restricoes)
        disparos.append(
            Disparo(
                resumo=f"Atestados com {restricao}.",
                evidencias=[_evidencia(campo, item)],
                fatos={"restricao": restricao},
            )
        )
    return _juntar(disparos, "restricao")


def _juntar(disparos: list[Disparo], fato: str) -> list[Disparo]:
    """Um ponto só por entrada: junta as evidências e os fatos distintos."""
    if len(disparos) < 2:
        return disparos
    valores = list(dict.fromkeys(v for d in disparos for v in d.fatos[fato].split(" e ")))
    evidencias = [e for d in disparos for e in d.evidencias]
    resumos = list(dict.fromkeys(d.resumo for d in disparos))
    return [
        Disparo(
            resumo=" ".join(resumos),
            evidencias=evidencias,
            fatos={fato: "; ".join(valores)},
        )
    ]


@_regra
def visita_obrigatoria_sem_declaracao(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    visita = _mapa(ctx.exigencias.get("visita_tecnica"))
    if visita is None or visita.get("valor") != "obrigatoria" or not _confiavel(visita):
        return []
    if "declaracao" in _texto_de(visita):
        return []
    return [
        Disparo(
            resumo=(
                "Visita técnica obrigatória; o trecho extraído não menciona a declaração do"
                " responsável técnico como alternativa. Confira o item inteiro no edital."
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


_OPERADORES_MINIMO = {">=", "≥", ">", "=>", "maior_ou_igual", "maior", "minimo", "min"}
_OPERADORES_MAXIMO = {"<=", "≤", "<", "=<", "menor_ou_igual", "menor", "maximo", "max"}
_NOMES_INDICE = {
    "LG": ("lg", "liquidez geral"),
    "LC": ("lc", "liquidez corrente"),
    "SG": ("sg", "solvencia geral"),
    "EG": ("eg", "endividamento geral", "grau de endividamento", "endividamento"),
}


def _sigla_do_indice(item: Mapping[str, Any]) -> str | None:
    nome = _plano(str(item.get("indice") or item.get("sigla") or item.get("nome") or ""))
    for sigla, nomes in _NOMES_INDICE.items():
        if nome in nomes:
            return sigla
    return None


def _indices(exigencias: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [i for i in _lista(exigencias.get("indices_contabeis")) if _confiavel(i)]


@_regra
def indices_contabeis_fora_do_usual(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    minimos = entrada.parametros.get("limites_minimos", {})
    maximos = entrada.parametros.get("limites_maximos", {})
    achados: list[tuple[str, Mapping[str, Any]]] = []
    for item in _indices(ctx.exigencias):
        sigla = _sigla_do_indice(item)
        valor = _decimal(item.get("valor"))
        if valor is None:
            valor = _decimal(item.get("numero"))
        if sigla is None or valor is None:
            continue
        operador = _plano(str(item.get("operador") or "")).replace(" ", "_")
        if sigla in minimos:
            if operador in _OPERADORES_MAXIMO or valor <= Decimal(str(minimos[sigla])):
                continue
            achados.append((f"{sigla} ≥ {_numero(valor)}", item))
        elif sigla in maximos:
            if operador in _OPERADORES_MINIMO or valor >= Decimal(str(maximos[sigla])):
                continue
            achados.append((f"{sigla} ≤ {_numero(valor)}", item))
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


_FATURAMENTO = re.compile(
    r"\bfaturamento (?:minimo|bruto|anual|medio|mensal)\b"
    r"|\b(?:minimo|comprovacao|comprovar|demonstracao) de faturamento\b"
    r"|\bfaturamento[^.;]{0,40}?\b(?:igual ou superior|nao inferior|de no minimo|superior a)\b"
)
_RENTABILIDADE = re.compile(r"\b(?:indices?|grau|taxa) de (?:rentabilidade|lucratividade)\b")


@_regra
def faturamento_ou_rentabilidade(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    disparos: list[Disparo] = []
    for campo, item in _trechos(ctx.exigencias):
        nome = _plano(str(item.get("indice") or item.get("sigla") or item.get("nome") or ""))
        texto = f"{_texto_de(item)} {nome}"
        if _FATURAMENTO.search(texto):
            exigencia = "faturamento mínimo"
        elif _RENTABILIDADE.search(texto) or re.search(r"rentabilidade|lucratividade", nome):
            exigencia = "índice de rentabilidade ou lucratividade"
        else:
            continue
        disparos.append(
            Disparo(
                resumo=f"O edital exige {exigencia}.",
                evidencias=[_evidencia(campo, item)],
                fatos={"exigencia": exigencia},
            )
        )
    return _juntar(disparos, "exigencia")


_BASES_PL = {
    "proposta": "valor da proposta",
    "estimad": "valor estimado da contratação",
    "orcad": "valor orçado",
}
_ROTULOS_CAPITAL = {
    "capital_social_minimo": "capital social mínimo",
    "patrimonio_liquido_minimo": "patrimônio líquido mínimo",
}


@_regra
def capital_ou_pl_acima_do_teto(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    teto = Decimal(str(entrada.parametros["teto_percentual"])) / 100
    disparos: list[Disparo] = []
    percentual = _mapa(ctx.exigencias.get("pl_percentual"))
    if percentual is not None and _confiavel(percentual):
        numero = _decimal(percentual)
        if numero is not None and numero / 100 > teto:
            # A base pode ser o valor da proposta, não o estimado: quem lê confere no trecho.
            texto_base = _plano(
                f"{percentual.get('base') or ''} {percentual.get('observacao') or ''}"
            ).replace("_", " ")
            base = next(
                (rotulo for termo, rotulo in _BASES_PL.items() if termo in texto_base), None
            )
            disparos.append(
                Disparo(
                    resumo=(
                        f"Patrimônio líquido mínimo de {_percentual(numero / 100)}"
                        f" (limite de referência: {_percentual(teto)})."
                    ),
                    evidencias=[_evidencia("pl_percentual", percentual)],
                    fatos={
                        "exigido": "patrimônio líquido mínimo",
                        "percentual": _percentual(numero / 100),
                        "base": base or "valor de referência indicado no edital",
                    },
                )
            )
    estimado = ctx.edital.valor_estimado
    for campo, rotulo in _ROTULOS_CAPITAL.items():
        exigido = _mapa(ctx.exigencias.get(campo))
        if exigido is None or not _confiavel(exigido) or estimado is None or estimado <= 0:
            continue
        # Com o percentual do PL já apontado, o valor em reais do PL seria o mesmo ponto.
        if campo == "patrimonio_liquido_minimo" and disparos:
            continue
        numero = _decimal(exigido)
        if numero is None or numero / estimado <= teto:
            continue
        disparos.append(
            Disparo(
                resumo=(
                    f"{rotulo.capitalize()} de {_reais(numero)}:"
                    f" {_percentual(numero / estimado)} do valor estimado ({_reais(estimado)});"
                    f" limite de referência: {_percentual(teto)}."
                ),
                evidencias=[_evidencia(campo, exigido)],
                fatos={
                    "exigido": f"{rotulo} de {_reais(numero)}",
                    "percentual": _percentual(numero / estimado),
                    "base": f"valor estimado da contratação ({_reais(estimado)})",
                },
            )
        )
    return disparos


@_regra
def capital_e_garantia_cumulados(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    garantia = _mapa(ctx.exigencias.get("garantia_proposta_percentual"))
    if garantia is None or not _confiavel(garantia):
        return []
    presentes = [
        (campo, rotulo, item)
        for campo, rotulo in (*_ROTULOS_CAPITAL.items(), ("pl_percentual", "patrimônio líquido"))
        if (item := _mapa(ctx.exigencias.get(campo))) is not None and _confiavel(item)
    ]
    if not presentes:
        return []
    rotulos = list(dict.fromkeys(rotulo.replace(" mínimo", "") for _, rotulo, _ in presentes))
    exigencias = " e ".join([*(f"{r} mínimo" for r in rotulos), "garantia de proposta"])
    return [
        Disparo(
            resumo=f"O edital exige {exigencias} ao mesmo tempo (tese fraca na prática).",
            evidencias=[
                *(_evidencia(campo, item) for campo, _, item in presentes),
                _evidencia("garantia_proposta_percentual", garantia),
            ],
            fatos={"exigencias": exigencias},
        )
    ]


_VINCULO = re.compile(r"\bctps\b|\bcarteira de trabalho\b|\bvinculo empregaticio\b")
_OUTRO_VINCULO = re.compile(
    r"\bcontrato de prestacao\b|\bcontrato social\b|\bcontrato civil\b|\bsocio\b"
    r"|\bcontratacao futura\b|\bdeclaracao de compromisso\b|\bdeclaracao de disponibilidade\b"
)


@_regra
def vinculo_empregaticio_exigido(ctx: Contexto, entrada: Entrada) -> list[Disparo]:
    evidencias = [
        _evidencia(campo, item)
        for campo, item in _trechos(
            ctx.exigencias, ("qualificacao_pessoal", "atestados", "documentos")
        )
        if _VINCULO.search(texto := _texto_de(item)) and not _OUTRO_VINCULO.search(texto)
    ]
    if not evidencias:
        return []
    return [
        Disparo(
            resumo=(
                "O edital pede carteira de trabalho ou vínculo empregatício do profissional, sem"
                " admitir outra forma de vínculo no trecho extraído."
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
    modelo = (
        entrada.texto_condicional
        if disparo.condicional and entrada.texto_condicional
        else entrada.modelo_para(regime)
    )
    citacoes = {chave: catalogo.citacoes[chave].texto() for chave in entrada.fundamentos}
    # Chave e fato do trecho do edital não são interpretados como formato.
    fatos = _Fatos({**disparo.fatos, "cit": citacoes})
    return " ".join(modelo.format_map(fatos).split())


_ORDEM_FORCA = {"forte": 0, "media": 1, "fraca": 2}


def _prazo_do_edital(exigencias: Mapping[str, Any]) -> tuple[int, Evidencia | None] | None:
    """Dias úteis para impugnar lidos no próprio edital (`prazos_processo`), se houver."""
    for item in _lista(exigencias.get("prazos_processo")):
        nome = _plano(" ".join(str(item.get(c) or "") for c in ("nome", "tipo", "campo")))
        if "impugn" not in nome or not _confiavel(item):
            continue
        unidade = _plano(str(item.get("unidade") or "dias uteis"))
        dias = _decimal(item.get("dias_uteis", item.get("numero", item.get("valor"))))
        if dias is None or dias != dias.to_integral_value() or not 1 <= dias <= 30:
            continue
        if "ute" not in unidade and "uti" not in unidade:
            continue
        return int(dias), _evidencia("prazos_processo", item) if item.get("trecho") else None
    return None


def calcular_prazo(
    exigencias: Mapping[str, Any],
    abertura: datetime | None,
    regime: Regime,
    catalogo: Catalogo,
    hoje: date,
) -> Prazo:
    do_edital = _prazo_do_edital(exigencias)
    dias, evidencia = do_edital or (catalogo.prazo.dias_uteis_antes, None)
    limite = None if abertura is None else dias_uteis_antes(abertura.date(), dias)
    aviso = AVISO_PRAZO
    if regime == "13303-analogia" and do_edital is None:
        aviso += AVISO_PRAZO_ESTATAL
    return Prazo(
        data_abertura=abertura,
        data_limite=limite,
        dias_uteis_antes=dias,
        dias_uteis_restantes=None if limite is None else dias_uteis_entre(hoje, limite),
        vencido=None if limite is None else hoje > limite,
        origem="lei" if do_edital is None else "edital",
        fundamento=_fundamento(catalogo.citacoes[catalogo.prazo.fundamento], regime, catalogo),
        evidencia=evidencia,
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
    regime, origem = regime_do_edital(edital.fonte, edital.orgao_nome, catalogo)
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
        regime=regime,
        regime_origem=origem,
        prazo=calcular_prazo(dados, edital.data_abertura, regime, catalogo, hoje),
        pontos=pontos,
    )
