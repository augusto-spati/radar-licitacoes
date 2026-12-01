"""Evals da extração: gabarito feito à mão, precisão e recall por campo, replay sem custo."""

import hashlib
import json
import random
import re
import statistics
import tomllib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, ValidationError

from radar.analise.cache import RespostaAusente
from radar.analise.comparacao import comparar
from radar.analise.custos import custo
from radar.analise.exigencias import (
    CAMPOS_RISCO,
    DOCUMENTOS,
    QUALIFICACOES,
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    ItemRisco,
    PrazoProcesso,
)
from radar.analise.extracao import MINIMO_CARACTERES, TextoExtraido, status_do_texto
from radar.analise.extrator import Chamada, extrair_exigencias
from radar.analise.normalizacao import normalizar_unidade, numeros_do_texto, sem_acento
from radar.analise.perfil import Perfil
from radar.analise.provedor import ConfigIA, Pedido, Provedor, Resposta

Conjunto = Literal["ajuste", "teste"]
TOLERANCIA = Decimal("0.01")
ESCALARES = (
    "capital_social_minimo",
    "patrimonio_liquido_minimo",
    "garantia_proposta_percentual",
    "garantia_contratual_percentual",
    "prazo_execucao_dias",
    "valor_estimado",
)
CATEGORICOS = ("visita_tecnica", "consorcio", "me_epp", "subcontratacao", "municipio_execucao")
# Os campos que os 12 gabaritos feitos à mão anotam (antes dos campos novos de 29/11/2026).
# Gabarito sem `campos` só é medido nestes: o resto ele não anotou, e o modelo que acerta um
# campo novo não pode contar como alucinação.
CAMPOS_ORIGINAIS = (*ESCALARES[:5], *CATEGORICOS[:3], "atestados", "documentos")
RISCOS_EVAL = tuple(f"riscos.{campo}" for campo in CAMPOS_RISCO)
CAMPOS_EVAL = (
    *ESCALARES,
    *CATEGORICOS,
    "atestados",
    "documentos",
    "qualificacao_pessoal",
    "indices_contabeis",
    *RISCOS_EVAL,
    "prazos_processo",
)
# Cada campo do achado (`exigencias.Campo`) → a métrica do eval que o mede. Campo novo no
# esquema sem entrada aqui faz o teste de cobertura falhar (tests/unit/test_cobertura_evals.py).
METRICA_DO_CAMPO: dict[str, str] = {
    "atestado_tecnico": "atestados",
    "capital_social_minimo": "capital_social_minimo",
    "patrimonio_liquido_minimo": "patrimonio_liquido_minimo",
    "garantia_proposta": "garantia_proposta_percentual",
    "garantia_contratual": "garantia_contratual_percentual",
    "visita_tecnica": "visita_tecnica",
    "consorcio": "consorcio",
    "me_epp": "me_epp",
    "prazo_execucao": "prazo_execucao_dias",
    "documento_habilitacao": "documentos",
    "valor_estimado": "valor_estimado",
    "municipio_execucao": "municipio_execucao",
    "subcontratacao": "subcontratacao",
    "qualificacao_pessoal": "qualificacao_pessoal",
    "indice_contabil": "indices_contabeis",
    **{campo: f"riscos.{campo}" for campo in CAMPOS_RISCO},
    "prazo_processo": "prazos_processo",
}
INSTRUCAO_GRAVAR = "rode `radar avaliar rodar --modo gravar`"


CPF_MASCARADO = "***.***.***-**"
RG_MASCARADO = "**.***.***-*"
# CPF formatado (000.000.000-00) ou com barra (000000000/00), fora de números maiores.
_CPF_FORMATADO = re.compile(r"(?<![\d./])(?:\d{3}\.\d{3}\.\d{3}|\d{9})[-/]\d{2}(?![\d/-]|\.\d)")
# "CPF ... 00000000000": 11 dígitos colados logo depois da palavra CPF.
_CPF_ROTULADO = re.compile(r"(\bCPF\b[^\d\n]{0,25})\d{11}(?!\d)", re.IGNORECASE)
# Assinatura digital ICP-Brasil: "NOME DO SIGNATARIO:00000000000".
_CPF_ASSINATURA = re.compile(r"(?<=[A-Za-zÀ-ÿ]):\d{11}(?!\d)")
# RG formatado (00.000.000-0) ou rotulado ("RG nº 000000000", "RG: 4.123.456").
_RG_FORMATADO = re.compile(r"(?<![\d./])\d{1,2}\.\d{3}\.\d{3}-[\dXx](?![\d/-]|\.\d)")
_RG_ROTULADO = re.compile(r"(\b(?:RG|R\.G\.)[^\d\n]{0,15})\d[\d.]{4,}(?:-[\dXx])?(?![\d])")


def mascarar_dados_pessoais(texto: str) -> str:
    """Troca CPF e RG de pessoas por máscara: os textos dos evals ficam no repositório."""
    texto = _CPF_FORMATADO.sub(CPF_MASCARADO, texto)
    texto = _CPF_ROTULADO.sub(lambda m: m.group(1) + CPF_MASCARADO, texto)
    texto = _CPF_ASSINATURA.sub(":" + "*" * 11, texto)
    texto = _RG_FORMATADO.sub(RG_MASCARADO, texto)
    return _RG_ROTULADO.sub(lambda m: m.group(1) + RG_MASCARADO, texto)


class Proveniencia(BaseModel):
    """De onde veio um item do gabarito de referência e o que a revisão disse dele.

    `fonte`: "auditoria" (auditor independente) ou "humano" (`radar avaliar aplicar`).
    `veredito`: "confirma", "corrige", "acrescenta" ou "duvida". Item em `duvida` fica no
    gabarito, mas fora da métrica (nem VP nem FN) até a decisão humana."""

    fonte: str
    veredito: str
    motivo: str = ""


class DocumentoGabarito(BaseModel):
    sequencial: int
    url: str
    sha256: str


class Gabarito(BaseModel):
    edital: str
    documentos: list[DocumentoGabarito]
    conjunto: Conjunto
    conferido: bool
    conferido_por: str | None
    conferido_em: date | None
    observacoes: str
    exigencias: Exigencias
    # "" = feito à mão (evals/gabarito/); "referencia:<modelo>" = rascunho do modelo forte
    # (evals/referencia/), que só vale como régua relativa enquanto não conferido.
    origem: str = ""
    # As métricas (CAMPOS_EVAL) que o gabarito anota; None = CAMPOS_ORIGINAIS.
    campos: list[str] | None = None
    # Conferência por amostragem (`radar avaliar aplicar`): ids dos itens que o humano olhou
    # (`conferencia.id_item`) e as métricas já conferidas por inteiro (todo item e a ausência).
    itens_conferidos: list[str] = []
    campos_conferidos: list[str] = []
    # Proveniência por item (`id_item` → `Proveniencia`); item sem entrada veio só do modelo.
    auditoria: dict[str, Proveniencia] = {}
    # Fora da métrica (o motivo): o edital fica no corpus, mas `avaliar` o pula.
    fora_da_metrica: str = ""

    def ids_em_duvida(self) -> set[str]:
        return {i for i, p in self.auditoria.items() if p.veredito == "duvida"}

    def cobertos(self) -> tuple[str, ...]:
        if self.campos is None:
            return CAMPOS_ORIGINAIS
        return tuple(c for c in CAMPOS_EVAL if c in self.campos)

    def campo_conferido(self, campo: str) -> bool:
        return self.conferido or campo in self.campos_conferidos


# Campos de `Exigencias` que são listas: os que um caso pode limitar (`CasoEval.maximo`).
CAMPOS_LISTA = tuple(
    nome
    for nome, info in Exigencias.model_fields.items()
    if getattr(info.annotation, "__origin__", None) is list
)


class Regra(BaseModel):
    """Uma expectativa por valor de um caso (`CasoEval.esperado`).

    `campo`: um campo de `Exigencias` (escalar, categórico, lista ou extra auditado) ou
    `riscos.<campo>`. As demais chaves são filtros sobre os atributos do item: valor exato
    (texto sem acento e sem caixa; número com a tolerância da métrica; `null` = nulo; lista =
    um dos valores) ou limite numérico com sufixo `_min` (>=) e `_max` (<=). Nos atestados,
    `quantidade` e `unidade` são comparadas na unidade canônica (`normalizar_unidade`).
    `minimo`/`maximo`: quantos itens do campo casam com os filtros. Sem nenhum dos dois, pelo
    menos 1; só com `maximo`, o mínimo é 0 (`"maximo": 0` = nenhum item assim)."""

    model_config = ConfigDict(extra="allow")

    campo: str
    minimo: int | None = None
    maximo: int | None = None

    @property
    def filtros(self) -> dict[str, Any]:
        return dict(self.model_extra or {})

    @property
    def piso(self) -> int:
        if self.minimo is not None:
            return self.minimo
        return 0 if self.maximo is not None else 1


class CasoEval(BaseModel):
    """`evals/casos/<nome>.json`: um trecho curto com o que a extração pode e precisa devolver.

    O gabarito mede um edital inteiro; o caso fixa um erro conhecido. `maximo`: campo-lista
    de `Exigencias` → quantos itens no máximo (0 = nenhum: cláusula de execução lida como
    atestado). `minimo`: quantos no mínimo (o atestado verdadeiro que uma regra nova não pode
    derrubar). `esperado`: expectativas por valor (`Regra`), para o que a contagem não diz
    (consórcio vedado, garantia de 5%, atestado com quantidade). `edital`: o `id_publico` de
    onde o texto saiu, quando é real. Entra junto do conjunto `ajuste` (pode olhar ao mexer no
    prompt): texto real só de edital do `ajuste`.
    """

    nome: str
    origem: str
    observacoes: str
    edital: str | None = None
    paginas: list[str]
    maximo: dict[str, int] = {}
    minimo: dict[str, int] = {}
    esperado: list[Regra] = []
    # Falha que já se sabe de onde vem, com o motivo: do modelo, ou do código ("código, não o
    # modelo: ...", quando nem a resposta ideal passa). O relatório a mostra como "falha
    # conhecida" e o `rodar` não sai com erro por ela. Vazio: sem limite.
    limite_conhecido: str = ""


class TextoEval(BaseModel):
    """`evals/textos/<slug>.json`: as páginas extraídas (dado público) e o valor estimado."""

    edital: str
    valor_estimado: Decimal | None = None
    documentos: list[dict[str, object]] = []
    paginas: list[str]
    # Como no pipeline (`preparar_paginas`): páginas de comunicado ou errata (Sanepar) e da
    # minuta do contrato. Textos antigos não têm: vazio.
    paginas_de_retificacao: list[int] = []
    paginas_informativas: list[int] = []


def slug(id_publico: str) -> str:
    return id_publico.replace("~", "_").replace("/", "_")


@dataclass
class Contagem:
    vp: int = 0
    fp: int = 0
    fn: int = 0
    # Casos em que o gabarito não traz o campo (ou o item); alucinação = FP num desses.
    ausentes: int = 0
    alucinacoes: int = 0

    def somar(self, outra: "Contagem") -> None:
        self.vp += outra.vp
        self.fp += outra.fp
        self.fn += outra.fn
        self.ausentes += outra.ausentes
        self.alucinacoes += outra.alucinacoes

    @property
    def precisao(self) -> float | None:
        return None if self.vp + self.fp == 0 else self.vp / (self.vp + self.fp)

    @property
    def recall(self) -> float | None:
        return None if self.vp + self.fn == 0 else self.vp / (self.vp + self.fn)

    @property
    def f1(self) -> float | None:
        total = 2 * self.vp + self.fp + self.fn
        return None if total == 0 else 2 * self.vp / total

    @property
    def taxa_alucinacao(self) -> float | None:
        return None if self.ausentes == 0 else self.alucinacoes / self.ausentes


def id_item(metrica: str, trecho: str, pagina: int) -> str:
    plano = " ".join(trecho.split()).casefold()
    return hashlib.sha256(f"{metrica}|{pagina}|{plano}".encode()).hexdigest()[:12]


def itens_por_metrica(exigencias: Exigencias) -> Iterator[tuple[str, int, Any]]:
    """(métrica, índice na lista ou -1, objeto) de cada valor das exigências."""
    for metrica in (*ESCALARES, *CATEGORICOS):
        valor = getattr(exigencias, metrica)
        if valor is not None:
            yield metrica, -1, valor
    for metrica in ("atestados", "documentos", "qualificacao_pessoal", "indices_contabeis"):
        for indice, item in enumerate(getattr(exigencias, metrica)):
            yield metrica, indice, item
    for indice, risco in enumerate(exigencias.riscos):
        yield f"riscos.{risco.campo}", indice, risco
    for indice, prazo in enumerate(exigencias.prazos_processo):
        yield "prazos_processo", indice, prazo


# Campos de `Exigencias` fora das métricas, mas que a auditoria revisa.
EXTRAS_AUDITADOS = ("soma_em_consorcio", "alternativa_aos_indices", "orcamento_sigiloso")


def todos_os_itens(exigencias: Exigencias) -> Iterator[tuple[str, int, Any]]:
    """`itens_por_metrica` e os itens dos campos fora da métrica (`EXTRAS_AUDITADOS`)."""
    yield from itens_por_metrica(exigencias)
    for campo in EXTRAS_AUDITADOS:
        valor = getattr(exigencias, campo)
        if isinstance(valor, list):
            yield from ((campo, i, item) for i, item in enumerate(valor))
        elif valor is not None:
            yield campo, -1, valor


def itens_com_id(exigencias: Exigencias) -> list[tuple[str, int, Any, str]]:
    """(métrica, índice, item, id) de todo item (`todos_os_itens`). O id é `id_item`; dois
    itens com a mesma métrica, página e trecho (documentos ou soma em consórcio que dividem a
    frase) ganham um sufixo pela ordem ("-2", "-3")."""
    vistos: dict[str, int] = {}
    saida = []
    for metrica, indice, item in todos_os_itens(exigencias):
        base = id_item(metrica, item.trecho, item.pagina)
        vistos[base] = vistos.get(base, 0) + 1
        ident = base if vistos[base] == 1 else f"{base}-{vistos[base]}"
        saida.append((metrica, indice, item, ident))
    return saida


def _perto(previsto: Decimal | None, esperado: Decimal | None) -> bool:
    if previsto is None or esperado is None:
        return previsto is esperado
    if esperado == 0:
        return previsto == 0
    return abs(previsto - esperado) <= abs(esperado) * TOLERANCIA


def _contar(presente_m: bool, presente_g: bool, iguais: bool) -> Contagem:
    c = Contagem()
    if not presente_g:
        c.ausentes = 1
    if presente_m and presente_g and iguais:
        c.vp = 1
        return c
    if presente_m:
        c.fp = 1
        if not presente_g:
            c.alucinacoes = 1
    if presente_g:
        c.fn = 1
    return c


def _par_atestado(a: Atestado) -> tuple[str | None, Decimal | None]:
    if a.unidade is None:
        return None, a.quantidade
    unidade, fator = normalizar_unidade(a.unidade)
    return unidade, None if a.quantidade is None else a.quantidade * fator


def _contar_atestados(previstos: list[Atestado], esperados: list[Atestado]) -> Contagem:
    c = Contagem(ausentes=0 if esperados else 1)
    restantes = [_par_atestado(a) for a in esperados]
    for atestado in previstos:
        unidade, quantidade = _par_atestado(atestado)
        par = next((p for p in restantes if p[0] == unidade and _perto(quantidade, p[1])), None)
        if par is None:
            c.fp += 1
        else:
            c.vp += 1
            restantes.remove(par)
    c.fn = len(restantes)
    if not esperados and previstos:
        c.alucinacoes = 1
    return c


def _contar_itens[T](
    previstos: Sequence[T], esperados: Sequence[T], iguais: Callable[[T, T], bool]
) -> Contagem:
    """Pareia cada previsto com um esperado igual ainda livre (como nos atestados)."""
    c = Contagem(ausentes=0 if esperados else 1)
    restantes = list(esperados)
    for item in previstos:
        par = next((e for e in restantes if iguais(item, e)), None)
        if par is None:
            c.fp += 1
        else:
            c.vp += 1
            restantes.remove(par)
    c.fn = len(restantes)
    if not esperados and previstos:
        c.alucinacoes = 1
    return c


def _contar_conjunto(
    previstos: set[str], esperados: set[str], vocabulario: tuple[str, ...]
) -> Contagem:
    return Contagem(
        vp=len(previstos & esperados),
        fp=len(previstos - esperados),
        fn=len(esperados - previstos),
        ausentes=len(set(vocabulario) - esperados),
        alucinacoes=len(previstos - esperados),
    )


def _texto_igual(a: str, b: str) -> bool:
    return sem_acento(_colapsar(a)) == sem_acento(_colapsar(b))


def _mesmo_indice(a: IndiceContabil, b: IndiceContabil) -> bool:
    return a.indice == b.indice and a.operador == b.operador and _perto(a.numero, b.numero)


def _mesmo_risco(a: ItemRisco, b: ItemRisco) -> bool:
    """Pagamento e BDI: o número; reajuste: o índice e a periodicidade; os demais: a
    categoria (`tipo`) e o número."""
    if a.campo in ("pagamento", "bdi_referencia"):
        return _perto(a.numero, b.numero)
    if a.campo == "reajuste":
        return _texto_igual(a.descricao, b.descricao) and _perto(a.numero, b.numero)
    return a.tipo == b.tipo and _perto(a.numero, b.numero)


def _mesmo_prazo(a: PrazoProcesso, b: PrazoProcesso) -> bool:
    return a.tipo == b.tipo and a.data == b.data and a.dias_antes == b.dias_antes


def _valor_categorico(campo: str, item: CategoriaEvidencia) -> str:
    return sem_acento(_colapsar(item.valor)) if campo == "municipio_execucao" else item.valor


_IGUAIS_NA_LISTA: dict[str, Callable[[Any, Any], bool]] = {
    "atestados": lambda a, b: _mesmo_par_atestado(a, b),
    "indices_contabeis": lambda a, b: _mesmo_indice(a, b),
    "prazos_processo": lambda a, b: _mesmo_prazo(a, b),
    "riscos": lambda a, b: a.campo == b.campo and _mesmo_risco(a, b),
    "documentos": lambda a, b: a.valor == b.valor,
    "qualificacao_pessoal": lambda a, b: a.valor == b.valor,
}


def _mesmo_par_atestado(a: Atestado, b: Atestado) -> bool:
    (ua, qa), (ub, qb) = _par_atestado(a), _par_atestado(b)
    return ua == ub and _perto(qa, qb)


def sem_duvidas(
    previsto: Exigencias, gabarito: Gabarito
) -> tuple[Exigencias, Exigencias, set[str]]:
    """Tira da métrica os itens em `duvida`: escalar em dúvida pula a métrica no edital; item de
    lista sai do gabarito e leva junto o primeiro previsto igual a ele (nem VP nem FN, e o
    acerto do modelo nele também não vira FP). Devolve (previsto, gabarito, métricas puladas)."""
    duvidas = gabarito.ids_em_duvida()
    esperado = gabarito.exigencias
    if not duvidas:
        return previsto, esperado, set()
    pular: set[str] = set()
    tirar: dict[str, list[Any]] = {}
    for metrica, indice, item, ident in itens_com_id(esperado):
        if ident not in duvidas or metrica in EXTRAS_AUDITADOS:
            continue
        if indice < 0:
            pular.add(metrica)
        else:
            tirar.setdefault(metrica.split(".")[0], []).append(item)
    for atributo, itens in tirar.items():
        restantes_g = [i for i in getattr(esperado, atributo) if all(i is not t for t in itens)]
        restantes_p = list(getattr(previsto, atributo))
        for item in itens:
            par = next((p for p in restantes_p if _IGUAIS_NA_LISTA[atributo](p, item)), None)
            if par is None:
                continue
            ainda = any(_IGUAIS_NA_LISTA[atributo](par, g) for g in restantes_g)
            if atributo in ("documentos", "qualificacao_pessoal") and ainda:
                continue  # o mesmo valor segue no gabarito por outro item: o previsto conta
            restantes_p.remove(par)
        esperado = esperado.model_copy(update={atributo: restantes_g})
        previsto = previsto.model_copy(update={atributo: restantes_p})
    return previsto, esperado, pular


def comparar_com_gabarito(
    previsto: Exigencias, gabarito: Exigencias, campos: Sequence[str] = CAMPOS_EVAL
) -> dict[str, Contagem]:
    """Contagem por métrica de `CAMPOS_EVAL`, só nas `campos` pedidas (as que o gabarito
    anota)."""
    contagens: dict[str, Contagem] = {}
    for campo in ESCALARES:
        m, g = getattr(previsto, campo), getattr(gabarito, campo)
        iguais = m is not None and g is not None and _perto(m.numero, g.numero)
        contagens[campo] = _contar(m is not None, g is not None, iguais)
    for campo in CATEGORICOS:
        m, g = getattr(previsto, campo), getattr(gabarito, campo)
        iguais = (
            m is not None
            and g is not None
            and _valor_categorico(campo, m) == _valor_categorico(campo, g)
        )
        contagens[campo] = _contar(m is not None, g is not None, iguais)
    contagens["atestados"] = _contar_atestados(previsto.atestados, gabarito.atestados)
    contagens["documentos"] = _contar_conjunto(
        {d.valor for d in previsto.documentos}, {d.valor for d in gabarito.documentos}, DOCUMENTOS
    )
    contagens["qualificacao_pessoal"] = _contar_conjunto(
        {q.valor for q in previsto.qualificacao_pessoal},
        {q.valor for q in gabarito.qualificacao_pessoal},
        QUALIFICACOES,
    )
    contagens["indices_contabeis"] = _contar_itens(
        previsto.indices_contabeis, gabarito.indices_contabeis, _mesmo_indice
    )
    for campo in CAMPOS_RISCO:
        contagens[f"riscos.{campo}"] = _contar_itens(
            [r for r in previsto.riscos if r.campo == campo],
            [r for r in gabarito.riscos if r.campo == campo],
            _mesmo_risco,
        )
    contagens["prazos_processo"] = _contar_itens(
        previsto.prazos_processo, gabarito.prazos_processo, _mesmo_prazo
    )
    return {campo: contagens[campo] for campo in campos}


PASTA_GABARITO = "gabarito"
PASTA_REFERENCIA = "referencia"
PREFIXO_ORIGEM_REFERENCIA = "referencia:"
Contra = Literal["gabarito", "referencia"]


@dataclass
class Relatorio:
    modelo: str
    # Contra o quê: "gabarito" (feito à mão, evals/gabarito/) ou "referencia" (rascunho do
    # modelo forte, evals/referencia/). `estrategia`: "unica" ou "dividida".
    contra: str = PASTA_GABARITO
    estrategia: str = "unica"
    # As `origem` dos gabaritos usados ("referencia:<modelo>").
    origens: set[str] = field(default_factory=set)
    # Custo só dos editais (sem os casos), para o custo por edital.
    custo_editais_usd: Decimal = Decimal(0)
    editais_medidos: int = 0
    por_campo: dict[str, dict[str, Contagem]] = field(default_factory=dict)
    # id do edital → contagens dele (conferidas e não): a unidade do bootstrap do comparativo.
    por_edital: dict[str, dict[str, Contagem]] = field(default_factory=dict)
    nao_conferidos: dict[str, Contagem] = field(default_factory=dict)
    custo_usd: Decimal = Decimal(0)
    latencias_ms: list[int] = field(default_factory=list)
    achados_descartados: int = 0
    # Gabaritos pulados (`fora_da_metrica`) e itens em dúvida tirados da métrica.
    fora_da_metrica: list[str] = field(default_factory=list)
    itens_em_duvida: int = 0
    trechos_invalidos: int = 0
    ausentes: list[str] = field(default_factory=list)
    editais: dict[str, int] = field(default_factory=dict)
    # nome do caso → o que passou do máximo ("atestados: 1 > 0"); lista vazia = passou.
    casos: dict[str, list[str]] = field(default_factory=dict)
    # nome do caso → motivo do limite conhecido do modelo (`CasoEval.limite_conhecido`).
    limites_conhecidos: dict[str, str] = field(default_factory=dict)

    @property
    def casos_falhos(self) -> list[str]:
        """Os que falharam fora de um limite conhecido: fazem o `rodar` sair com erro."""
        return [
            nome
            for nome, falhas in self.casos.items()
            if falhas and nome not in self.limites_conhecidos
        ]

    @property
    def falhas_conhecidas(self) -> list[str]:
        return [n for n, falhas in self.casos.items() if falhas and n in self.limites_conhecidos]


class _Medidor:
    """Mede o que passa pelo provedor e, em replay, junta as respostas ausentes sem parar."""

    def __init__(self, interno: Provedor, config: ConfigIA, coletar_ausentes: bool) -> None:
        self._interno = interno
        self._config = config
        self._coletar = coletar_ausentes
        self.latencias_ms: list[int] = []
        self.custo_usd = Decimal(0)
        self.ausentes: list[str] = []

    def gerar(self, pedido: Pedido) -> Resposta:
        try:
            resposta = self._interno.gerar(pedido)
        except RespostaAusente as falta:
            if not self._coletar:
                raise
            self.ausentes.append(falta.chave)
            return Resposta(
                texto='{"achados": []}', tokens_entrada=0, tokens_saida=0, latencia_ms=0
            )
        self.latencias_ms.append(resposta.latencia_ms)
        self.custo_usd += custo(resposta, self._config.preco(pedido.modelo))
        return resposta


def _gabaritos(raiz: Path, pasta: str = PASTA_GABARITO) -> Iterator[tuple[Path, Gabarito]]:
    for caminho in sorted((raiz / pasta).glob("*.json")):
        yield caminho, Gabarito.model_validate_json(caminho.read_text(encoding="utf-8"))


def ler_texto(raiz: Path, id_publico: str) -> TextoEval:
    caminho = raiz / "textos" / f"{slug(id_publico)}.json"
    return TextoEval.model_validate_json(caminho.read_text(encoding="utf-8"))


def ler_casos(raiz: Path) -> list[CasoEval]:
    return [
        CasoEval.model_validate_json(c.read_text(encoding="utf-8"))
        for c in sorted((raiz / "casos").glob("*.json"))
    ]


def conferir_caso(caso: CasoEval, previsto: Exigencias) -> list[str]:
    """O que passou do máximo ou ficou abaixo do mínimo do caso, e as regras de `esperado`
    que não bateram; vazio = passou."""
    falhas: list[str] = []
    for campo, maximo in sorted(caso.maximo.items()):
        itens = getattr(previsto, campo)
        if len(itens) > maximo:
            trechos = "; ".join(getattr(i, "trecho", "")[:80] for i in itens)
            falhas.append(f"{campo}: {len(itens)} > {maximo} ({trechos})")
    for campo, minimo in sorted(caso.minimo.items()):
        itens = getattr(previsto, campo)
        if len(itens) < minimo:
            falhas.append(f"{campo}: {len(itens)} < {minimo}")
    for regra in caso.esperado:
        falha = _conferir_regra(regra, previsto)
        if falha:
            falhas.append(falha)
    return falhas


_SUFIXOS_LIMITE = ("_min", "_max")


def _itens_do_campo(previsto: Exigencias, campo: str) -> list[Any]:
    if campo.startswith("riscos."):
        return [r for r in previsto.riscos if r.campo == campo.removeprefix("riscos.")]
    valor = getattr(previsto, campo)
    if isinstance(valor, list):
        return valor
    return [] if valor is None else [valor]


def _tipo_do_item(campo: str) -> type[BaseModel] | None:
    """O modelo do item de um campo da regra; None = campo desconhecido."""
    if campo.startswith("riscos."):
        return ItemRisco if campo.removeprefix("riscos.") in CAMPOS_RISCO else None
    info = Exigencias.model_fields.get(campo)
    if info is None:
        return None
    tipos = [t for t in get_args(info.annotation) if t is not type(None)]
    tipo = tipos[0] if tipos else info.annotation
    return tipo if isinstance(tipo, type) and issubclass(tipo, BaseModel) else None


def _nome_base(chave: str) -> tuple[str, str]:
    """("quantidade", "_min") para "quantidade_min"; (chave, "") sem sufixo de limite."""
    for sufixo in _SUFIXOS_LIMITE:
        if chave.endswith(sufixo):
            return chave.removesuffix(sufixo), sufixo
    return chave, ""


def _filtros_canonicos(regra: Regra) -> dict[str, Any]:
    """Os filtros da regra; nos atestados, quantidade e unidade na unidade canônica."""
    filtros = regra.filtros
    if regra.campo != "atestados" or not isinstance(filtros.get("unidade"), str):
        return filtros
    unidade, fator = normalizar_unidade(filtros["unidade"])
    filtros["unidade"] = unidade
    for chave in ("quantidade", "quantidade_min", "quantidade_max"):
        if _numerico(filtros.get(chave)):
            filtros[chave] = Decimal(str(filtros[chave])) * fator
    return filtros


def _numerico(valor: object) -> bool:
    return isinstance(valor, int | float | Decimal) and not isinstance(valor, bool)


def _atributo(campo: str, item: Any, nome: str) -> Any:
    if campo == "atestados" and nome in ("quantidade", "unidade"):
        unidade, quantidade = _par_atestado(item)
        return unidade if nome == "unidade" else quantidade
    return getattr(item, nome)


def _bate(atual: Any, esperado: Any) -> bool:
    if isinstance(esperado, list):
        return any(_bate(atual, e) for e in esperado)
    if esperado is None or atual is None:
        return atual is esperado
    if isinstance(esperado, bool) or isinstance(atual, bool):
        return atual is esperado
    if _numerico(esperado):
        return _numerico(atual) and _perto(Decimal(str(atual)), Decimal(str(esperado)))
    if isinstance(atual, date):
        atual = atual.isoformat()
    if isinstance(atual, str) and isinstance(esperado, str):
        return sem_acento(_colapsar(atual)) == sem_acento(_colapsar(esperado))
    return False


def _no_limite(atual: Any, limite: Any, sufixo: str) -> bool:
    if not _numerico(atual):
        return False
    a, e = Decimal(str(atual)), Decimal(str(limite))
    return a >= e if sufixo == "_min" else a <= e


def _casa(campo: str, item: Any, filtros: dict[str, Any]) -> bool:
    for chave, esperado in filtros.items():
        nome, sufixo = _nome_base(chave)
        atual = _atributo(campo, item, nome)
        if not (_no_limite(atual, esperado, sufixo) if sufixo else _bate(atual, esperado)):
            return False
    return True


def _mostrar(valor: Any) -> str:
    if isinstance(valor, Decimal):
        return f"{valor.normalize():f}"
    if isinstance(valor, list):
        return "|".join(_mostrar(v) for v in valor)
    if isinstance(valor, date):
        return valor.isoformat()
    return str(valor)


def _conferir_regra(regra: Regra, previsto: Exigencias) -> str:
    """A falha da regra ("consorcio valor=vedado: 0 < 1 (devolvido: valor=permitido)"), ou ""."""
    itens = _itens_do_campo(previsto, regra.campo)
    filtros = _filtros_canonicos(regra)
    n = sum(1 for item in itens if _casa(regra.campo, item, filtros))
    if n < regra.piso:
        conta = f"{n} < {regra.piso}"
    elif regra.maximo is not None and n > regra.maximo:
        conta = f"{n} > {regra.maximo}"
    else:
        return ""
    nomes = list(dict.fromkeys(_nome_base(c)[0] for c in filtros))
    if not itens:
        devolvido = "nada"
    elif not nomes:
        devolvido = f"{len(itens)} {'item' if len(itens) == 1 else 'itens'}"
    else:
        devolvido = "; ".join(
            " ".join(f"{nome}={_mostrar(_atributo(regra.campo, i, nome))}" for nome in nomes)
            for i in itens
        )
    descricao = " ".join([regra.campo, *(f"{c}={_mostrar(v)}" for c, v in regra.filtros.items())])
    return f"{descricao}: {conta} (devolvido: {devolvido})"


def _sem_texto(paginas: list[str]) -> bool:
    vazias = sum(1 for p in paginas if len(p.strip()) < MINIMO_CARACTERES)
    return status_do_texto(TextoExtraido(paginas=paginas, paginas_sem_texto=vazias)) == "sem_texto"


def avaliar(
    raiz: Path,
    provedor: Provedor,
    modelo: str,
    config: ConfigIA,
    conjunto: Literal["ajuste", "teste", "todos", "casos"],
    replay: bool = True,
    contra: Contra = "gabarito",
    chamadas: list[Chamada] | None = None,
    estrategia: str = "unica",
) -> Relatorio:
    """Roda a extração sobre o corpus e compara com o gabarito (`contra`: os feitos à mão em
    evals/gabarito/ ou os de referência em evals/referencia/).

    Com `replay`, junta todas as respostas ausentes em `ausentes` em vez de parar na primeira
    (o edital com falta fica fora das métricas). Cada métrica de um gabarito vai para o
    conjunto dele se estiver conferida (o gabarito inteiro ou o campo, `campos_conferidos`),
    senão para `nao_conferidos`. `chamadas`: a extração dividida (`chamadas_divididas`).
    """
    relatorio = Relatorio(modelo=modelo, contra=contra, estrategia=estrategia)
    medidor = _Medidor(provedor, config, coletar_ausentes=replay)
    for _, gabarito in _gabaritos(raiz, contra):
        if conjunto == "casos" or (conjunto != "todos" and gabarito.conjunto != conjunto):
            continue  # "casos": só a bateria de evals/casos, nenhum edital
        if gabarito.fora_da_metrica:
            relatorio.fora_da_metrica.append(gabarito.edital)
            continue
        texto = ler_texto(raiz, gabarito.edital)
        custo_antes = medidor.custo_usd
        if _sem_texto(texto.paginas):
            previsto = Exigencias()  # como no pipeline: sem texto, sem chamada
        else:
            faltas_antes = len(medidor.ausentes)
            extracao = extrair_exigencias(
                texto.paginas,
                medidor,
                modelo,
                config,
                texto.valor_estimado,
                paginas_de_retificacao=frozenset(texto.paginas_de_retificacao),
                paginas_informativas=frozenset(texto.paginas_informativas),
                chamadas=chamadas,
            )
            if len(medidor.ausentes) > faltas_antes:
                continue
            previsto = extracao.exigencias
            relatorio.achados_descartados += extracao.achados_descartados
            relatorio.trechos_invalidos += extracao.trechos_invalidos
        relatorio.custo_editais_usd += medidor.custo_usd - custo_antes
        relatorio.editais_medidos += 1
        if gabarito.origem:
            relatorio.origens.add(gabarito.origem)
        previsto, esperado, pular = sem_duvidas(previsto, gabarito)
        relatorio.itens_em_duvida += len(gabarito.ids_em_duvida())
        campos = [c for c in gabarito.cobertos() if c not in pular]
        contagens = comparar_com_gabarito(previsto, esperado, campos)
        relatorio.por_edital[gabarito.edital] = contagens
        for campo, contagem in contagens.items():
            destino = (
                relatorio.por_campo.setdefault(gabarito.conjunto, {})
                if gabarito.campo_conferido(campo)
                else relatorio.nao_conferidos
            )
            destino.setdefault(campo, Contagem()).somar(contagem)
        chave_editais = gabarito.conjunto if gabarito.conferido else "nao_conferido"
        relatorio.editais[chave_editais] = relatorio.editais.get(chave_editais, 0) + 1
    if conjunto != "teste":
        for caso in ler_casos(raiz):
            faltas_antes = len(medidor.ausentes)
            extracao = extrair_exigencias(
                caso.paginas, medidor, modelo, config, None, chamadas=chamadas
            )
            if len(medidor.ausentes) > faltas_antes:
                continue
            relatorio.casos[caso.nome] = conferir_caso(caso, extracao.exigencias)
            if caso.limite_conhecido:
                relatorio.limites_conhecidos[caso.nome] = caso.limite_conhecido
    relatorio.custo_usd = medidor.custo_usd
    relatorio.latencias_ms = medidor.latencias_ms
    relatorio.ausentes = medidor.ausentes
    return relatorio


def _fmt(valor: float | None) -> str:
    return "-" if valor is None else f"{valor:.2f}"


def _tabela(contagens: dict[str, Contagem]) -> list[str]:
    linhas = [
        "| campo | VP | FP | FN | precisão | recall | F1 | alucinação |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    total = Contagem()
    for campo in (c for c in CAMPOS_EVAL if c in contagens):
        c = contagens[campo]
        total.somar(c)
        linhas.append(
            f"| {campo} | {c.vp} | {c.fp} | {c.fn} | {_fmt(c.precisao)} | {_fmt(c.recall)} "
            f"| {_fmt(c.f1)} | {_fmt(c.taxa_alucinacao)} |"
        )
    linhas.append(
        f"| **total (micro)** | {total.vp} | {total.fp} | {total.fn} | {_fmt(total.precisao)} "
        f"| {_fmt(total.recall)} | {_fmt(total.f1)} | {_fmt(total.taxa_alucinacao)} |"
    )
    return linhas


def _percentil(valores: list[int], p: float) -> str:
    if not valores:
        return "-"
    if len(valores) == 1:
        return str(valores[0])
    return f"{statistics.quantiles(valores, n=100, method='inclusive')[int(p) - 1]:.0f}"


def custo_por_edital(r: Relatorio) -> Decimal | None:
    return None if r.editais_medidos == 0 else r.custo_editais_usd / r.editais_medidos


def rotulo_nao_conferido(r: Relatorio) -> str:
    if r.contra == PASTA_REFERENCIA:
        origens = ", ".join(sorted(r.origens)) or "referência"
        return (
            f"Contra referência, não conferido ({origens}): régua relativa para comparar "
            "modelos, não acerto absoluto"
        )
    return "Rascunho não conferido: métrica sem valor"


def para_markdown(r: Relatorio) -> str:
    por_edital = custo_por_edital(r)
    estrategia = "" if r.estrategia == "unica" else f" (extração {r.estrategia})"
    linhas = [
        f"# Evals: {r.modelo}{estrategia}, contra {r.contra}",
        "",
        f"- custo das respostas: US$ {r.custo_usd:.4f}"
        + ("" if por_edital is None else f" (US$ {por_edital:.4f} por edital)"),
        f"- latência por trecho: p50 {_percentil(r.latencias_ms, 50)} ms, "
        f"p95 {_percentil(r.latencias_ms, 95)} ms ({len(r.latencias_ms)} trechos)",
        f"- achados descartados: {r.achados_descartados}; trechos inválidos: {r.trechos_invalidos}",
    ]
    for conjunto in ("ajuste", "teste"):
        if conjunto in r.por_campo:
            linhas += [
                "",
                f"## Conjunto {conjunto} ({r.editais.get(conjunto, 0)} editais conferidos)",
                "",
                *_tabela(r.por_campo[conjunto]),
            ]
    if r.nao_conferidos:
        linhas += [
            "",
            f"## {rotulo_nao_conferido(r)} ({r.editais.get('nao_conferido', 0)} editais)",
            "",
            *_tabela(r.nao_conferidos),
        ]
    if r.casos:
        conhecidas = len(r.falhas_conhecidas)
        extra = f"; {conhecidas} falha(s) conhecida(s)" if conhecidas else ""
        titulo = f"## Casos ({len(r.casos_falhos)} de {len(r.casos)} falharam{extra})"
        linhas += ["", titulo, ""]
        for nome, falhas in r.casos.items():
            if not falhas:
                situacao = "ok"
            elif nome in r.limites_conhecidos:
                motivo = r.limites_conhecidos[nome]
                situacao = f"falha conhecida ({motivo}): " + "; ".join(falhas)
            else:
                situacao = "FALHOU: " + "; ".join(falhas)
            linhas.append(f"- {nome}: {situacao}")
    if r.itens_em_duvida or r.fora_da_metrica:
        linhas += [
            "",
            f"- itens do gabarito em dúvida, fora da métrica até decisão humana: "
            f"{r.itens_em_duvida}; editais fora da métrica: "
            f"{', '.join(r.fora_da_metrica) or 'nenhum'}",
        ]
    if r.ausentes:
        linhas += [
            "",
            f"## {len(r.ausentes)} respostas ausentes no cache ({INSTRUCAO_GRAVAR})",
            "",
            *(f"- {chave}" for chave in r.ausentes),
        ]
    return "\n".join(linhas) + "\n"


def _colapsar(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip().casefold()


def _evidencias(exigencias: Exigencias) -> Iterator[tuple[str, str, int]]:
    for campo in (*ESCALARES, *CATEGORICOS):
        valor = getattr(exigencias, campo)
        if valor is not None:
            yield campo, valor.trecho, valor.pagina
    for atestado in exigencias.atestados:
        yield "atestados", atestado.trecho, atestado.pagina
    for documento in exigencias.documentos:
        yield f"documentos.{documento.valor}", documento.trecho, documento.pagina
    for qualificacao in exigencias.qualificacao_pessoal:
        yield f"qualificacao_pessoal.{qualificacao.valor}", qualificacao.trecho, qualificacao.pagina
    for indice in exigencias.indices_contabeis:
        yield f"indices_contabeis.{indice.indice}", indice.trecho, indice.pagina
    for risco in exigencias.riscos:
        yield f"riscos.{risco.campo}", risco.trecho, risco.pagina
    for prazo in exigencias.prazos_processo:
        yield f"prazos_processo.{prazo.tipo}", prazo.trecho, prazo.pagina
    for campo, _, item in todos_os_itens(exigencias):
        if campo in EXTRAS_AUDITADOS:
            yield campo, item.trecho, item.pagina


def validar_gabaritos(raiz: Path) -> list[str]:
    """Esquema, slug × `edital`, documentos válidos e todo trecho na página que o gabarito diz
    (nos feitos à mão e nos de referência)."""
    erros: list[str] = []
    for pasta in (PASTA_GABARITO, PASTA_REFERENCIA):
        erros += _validar_pasta(raiz, pasta)
    return erros + _validar_casos(raiz)


def _validar_pasta(raiz: Path, pasta: str) -> list[str]:
    erros: list[str] = []
    for caminho in sorted((raiz / pasta).glob("*.json")):
        nome = caminho.name if pasta == PASTA_GABARITO else f"{pasta}/{caminho.name}"
        try:
            gabarito = Gabarito.model_validate_json(caminho.read_text(encoding="utf-8"))
        except ValidationError as erro:
            erros.append(f"{nome}: esquema inválido: {erro.error_count()} erros: {erro}")
            continue
        if slug(gabarito.edital) != caminho.stem:
            erros.append(f"{nome}: slug não bate com o edital {gabarito.edital}")
        if gabarito.conferido and (not gabarito.conferido_por or not gabarito.conferido_em):
            erros.append(f"{nome}: conferido sem conferido_por/conferido_em")
        for documento in gabarito.exigencias.documentos:
            if documento.valor not in DOCUMENTOS:
                erros.append(f"{nome}: documento desconhecido {documento.valor}")
        try:
            texto = ler_texto(raiz, gabarito.edital)
        except FileNotFoundError:
            erros.append(f"{nome}: falta textos/{caminho.name}")
            continue
        paginas = [_colapsar(p) for p in texto.paginas]
        for campo, trecho, pagina in _evidencias(gabarito.exigencias):
            alvo = _colapsar(trecho)
            if not alvo:
                erros.append(f"{nome}: {campo} com trecho vazio")
            elif not _na_pagina(alvo, pagina, paginas):
                onde = [i for i, p in enumerate(paginas, start=1) if alvo in p]
                dica = f" (está na página {onde[0]})" if onde else " (não existe no texto)"
                erros.append(f"{nome}: {campo}: trecho não está na página {pagina}{dica}")
        erros += _validar_marcas(nome, pasta, gabarito)
    return erros


def _na_pagina(alvo: str, pagina: int, paginas: list[str]) -> bool:
    """O trecho (já colapsado) está na página, ou começa nela e termina na seguinte: a âncora
    aceita a frase que atravessa a quebra de página (o modelo recebe o texto corrido), e a
    página dela é a do começo."""
    if not 1 <= pagina <= len(paginas):
        return False
    if alvo in paginas[pagina - 1]:
        return True
    if pagina == len(paginas) or alvo in paginas[pagina]:
        return False
    return alvo in f"{paginas[pagina - 1]} {paginas[pagina]}"


def _validar_marcas(nome: str, pasta: str, gabarito: Gabarito) -> list[str]:
    """Origem coerente com a pasta e campos conhecidos."""
    erros: list[str] = []
    referencia = gabarito.origem.startswith(PREFIXO_ORIGEM_REFERENCIA)
    if pasta == PASTA_REFERENCIA and not referencia:
        erros.append(f"{nome}: origem precisa começar com {PREFIXO_ORIGEM_REFERENCIA!r}")
    if pasta == PASTA_GABARITO and referencia:
        erros.append(f"{nome}: gabarito de referência fora de {PASTA_REFERENCIA}/")
    atuais = {ident for _, _, _, ident in itens_com_id(gabarito.exigencias)}
    for ident in sorted(gabarito.ids_em_duvida() - atuais):
        erros.append(f"{nome}: item em dúvida {ident} não existe mais no gabarito")
    listas = {"campos": gabarito.campos or [], "campos_conferidos": gabarito.campos_conferidos}
    for rotulo, lista in listas.items():
        for campo in lista:
            if campo not in CAMPOS_EVAL:
                erros.append(f"{nome}: {rotulo} com campo desconhecido {campo}")
    return erros


def _validar_casos(raiz: Path) -> list[str]:
    erros: list[str] = []
    # Os casos rodam com o conjunto `ajuste`: texto de edital do `teste` vazaria nele.
    # Nos de referência também: há edital do `teste` que só tem gabarito de referência.
    conjuntos: dict[str, str] = {}
    for pasta in (PASTA_REFERENCIA, PASTA_GABARITO):
        for caminho in sorted((raiz / pasta).glob("*.json")):
            try:
                g = Gabarito.model_validate_json(caminho.read_text(encoding="utf-8"))
            except ValidationError:
                continue
            if conjuntos.get(g.edital) != "teste":
                conjuntos[g.edital] = g.conjunto
    for caminho in sorted((raiz / "casos").glob("*.json")):
        try:
            caso = CasoEval.model_validate_json(caminho.read_text(encoding="utf-8"))
        except ValidationError as erro:
            erros.append(f"casos/{caminho.name}: esquema inválido: {erro}")
            continue
        if caso.nome != caminho.stem:
            erros.append(f"casos/{caminho.name}: nome não bate com o arquivo ({caso.nome})")
        if not caso.paginas:
            erros.append(f"casos/{caminho.name}: sem páginas")
        if caso.edital is not None and conjuntos.get(caso.edital) == "teste":
            erros.append(f"casos/{caminho.name}: texto do conjunto teste ({caso.edital})")
        elif caso.edital is not None:
            erros += _validar_paginas_do_caso(raiz, caminho.name, caso)
        if not caso.maximo and not caso.minimo and not caso.esperado:
            erros.append(f"casos/{caminho.name}: sem maximo, minimo nem esperado")
        erros += [f"casos/{caminho.name}: esperado: {e}" for e in _validar_regras(caso.esperado)]
        for limites in (caso.maximo, caso.minimo):
            for campo, limite in limites.items():
                if campo not in CAMPOS_LISTA:
                    erros.append(f"casos/{caminho.name}: campo que não é lista: {campo}")
                if limite < 0:
                    erros.append(f"casos/{caminho.name}: limite negativo em {campo}")
        for campo, minimo in caso.minimo.items():
            if campo in caso.maximo and caso.maximo[campo] < minimo:
                erros.append(f"casos/{caminho.name}: minimo maior que maximo em {campo}")
    return erros


def _validar_paginas_do_caso(raiz: Path, nome: str, caso: CasoEval) -> list[str]:
    """Texto real: cada página do caso é cópia de uma página do texto do eval do edital. Sem a
    pasta `textos/` (só os casos), não confere."""
    assert caso.edital is not None
    arquivo = f"textos/{slug(caso.edital)}.json"
    if not (raiz / "textos").is_dir():
        return []
    try:
        texto = ler_texto(raiz, caso.edital)
    except FileNotFoundError:
        return [f"casos/{nome}: falta {arquivo}"]
    originais = set(texto.paginas)
    return [
        f"casos/{nome}: página {i} não é cópia de nenhuma página de {arquivo}"
        for i, pagina in enumerate(caso.paginas, start=1)
        if pagina not in originais
    ]


def _validar_regras(regras: list[Regra]) -> list[str]:
    erros: list[str] = []
    for regra in regras:
        tipo = _tipo_do_item(regra.campo)
        if tipo is None:
            erros.append(f"campo desconhecido {regra.campo}")
            continue
        for chave, valor in regra.filtros.items():
            nome, sufixo = _nome_base(chave)
            if nome not in tipo.model_fields:
                erros.append(f"{regra.campo} não tem {chave}")
            elif sufixo and not _numerico(valor):
                erros.append(f"{regra.campo}: {chave} precisa de número")
        if (regra.minimo or 0) < 0 or (regra.maximo or 0) < 0:
            erros.append(f"limite negativo em {regra.campo}")
        elif regra.maximo is not None and regra.piso > regra.maximo:
            erros.append(f"minimo maior que maximo em {regra.campo}")
    return erros


QUEDA_MAXIMA_F1 = 0.05


@dataclass(frozen=True)
class LinhaDeBase:
    """`evals/linha_de_base.json`: F1 por campo de um modelo num conjunto."""

    modelo: str
    conjunto: str
    f1: dict[str, float]


def ler_linha_de_base(caminho: Path) -> LinhaDeBase | None:
    """`{"modelo": ..., "conjunto": "ajuste", "f1": {campo: valor}}`; ausente ou `{}` → None."""
    if not caminho.is_file():
        return None
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    if not dados:
        return None
    return LinhaDeBase(
        modelo=str(dados["modelo"]),
        conjunto=str(dados.get("conjunto", "ajuste")),
        f1={str(k): float(v) for k, v in dados.get("f1", {}).items()},
    )


def regressoes(base: LinhaDeBase, relatorio: Relatorio) -> list[str]:
    """O que piorou em relação à linha de base; vazio = sem regressão.

    Falha também quando não dá para comparar: outro modelo, o conjunto da base sumiu do
    relatório (gabaritos desmarcados ou mudados de conjunto) ou um campo da base sem F1.
    """
    if relatorio.modelo != base.modelo:
        return [f"linha de base é do modelo {base.modelo}, o relatório é de {relatorio.modelo}"]
    atual = relatorio.por_campo.get(base.conjunto)
    if atual is None:
        return [f"conjunto {base.conjunto} ausente do relatório (nenhum gabarito conferido nele)"]
    erros: list[str] = []
    for campo, f1_base in sorted(base.f1.items()):
        contagem = atual.get(campo)
        f1 = None if contagem is None else contagem.f1
        if f1 is None:
            erros.append(f"{campo}: sem F1 no conjunto {base.conjunto} (base {f1_base:.2f})")
        elif f1 < f1_base - QUEDA_MAXIMA_F1:
            erros.append(f"{campo}: F1 caiu de {f1_base:.2f} para {f1:.2f}")
    return erros


# --- Relatório das análises gravadas (sem chamar o modelo) -------------------------------


@dataclass(frozen=True)
class AnaliseParaEval:
    """O que o relatório precisa de uma análise gravada (`analise_edital`)."""

    exigencias: Exigencias
    incompleta: bool
    versao_prompt: str
    hash_documentos: str
    veredito: str


def hash_dos_documentos(texto: TextoEval) -> str:
    """O `hash_documentos` que o pipeline gravaria para os documentos do texto do eval.

    O pipeline usa o sha256 do conteúdo depois de abrir o ZIP; `preparar` grava esse em
    `sha256_aberto` (textos antigos só têm o do arquivo baixado: ZIP aberto não bate e o edital
    sai como incomparável, nunca comparado com o texto errado).
    """
    partes = []
    for d in texto.documentos:
        sha = d.get("sha256_aberto") or d.get("sha256") or ""
        partes.append(f"{d.get('sequencial')}:{sha}")
    return hashlib.sha256("|".join(partes).encode()).hexdigest()


@dataclass
class RelatorioGravadas:
    conjunto: str = "ajuste"
    conferidos: int = 0
    # id_publico de gabarito conferido sem análise gravada do modelo (fica fora das métricas).
    sem_analise: list[str] = field(default_factory=list)
    # id_publico → motivo: análise que não corresponde ao texto do gabarito (fora das métricas).
    incomparaveis: dict[str, str] = field(default_factory=dict)
    por_campo: dict[str, Contagem] = field(default_factory=dict)
    editais: int = 0
    # Lastro: nos pares (mesmo campo na IA e no gabarito), o número do gabarito está escrito no
    # trecho que a IA citou e a página está certa: a do gabarito ou outra ocorrência válida (o
    # trecho da IA está nessa página do texto do eval). Categóricos e documentos: só a página.
    lastro_pares: int = 0
    lastro_certo: int = 0
    pagina_pares: int = 0
    pagina_certa: int = 0
    # Integridade (não é qualidade): o trecho gravado está na página dele no texto do eval.
    # O pipeline já garante isso no texto de produção; cair aqui = os textos divergiram.
    integridade_trechos: int = 0
    integridade_ok: int = 0
    # Falso apto causado pela extração: a IA (refeita com o perfil atual) diz apto e o
    # gabarito, com o mesmo perfil e o mesmo comparador, não diz.
    aptos_ia: int = 0
    falsos_aptos: list[str] = field(default_factory=list)
    # Veredito gravado diferente do refeito com o perfil atual (falta `radar recomparar`).
    veredito_desatualizado: list[str] = field(default_factory=list)

    @property
    def precisao_lastro(self) -> float | None:
        return None if self.lastro_pares == 0 else self.lastro_certo / self.lastro_pares

    @property
    def acerto_pagina(self) -> float | None:
        return None if self.pagina_pares == 0 else self.pagina_certa / self.pagina_pares

    @property
    def integridade_lastro(self) -> float | None:
        n = self.integridade_trechos
        return None if n == 0 else self.integridade_ok / n


def gabaritos_conferidos(raiz: Path) -> list[Gabarito]:
    return [g for _, g in _gabaritos(raiz) if g.conferido]


def _numero_no_trecho(trecho: str, esperados: set[Decimal]) -> bool:
    return any(_perto(n, e) for n in numeros_do_texto(trecho) for e in esperados)


def _mesmo_atestado(a: Atestado, b: Atestado) -> bool:
    (ua, qa), (ub, qb) = _par_atestado(a), _par_atestado(b)
    return ua == ub and _perto(qa, qb)


def _pagina_certa(trecho: str, pagina: int, esperada: int, paginas: list[str]) -> bool:
    """A página do gabarito, ou outra onde o trecho citado está (cláusula repetida no edital)."""
    if pagina == esperada:
        return True
    alvo = sem_acento(_colapsar(trecho))
    return bool(alvo) and 1 <= pagina <= len(paginas) and alvo in paginas[pagina - 1]


def _lastro(r: RelatorioGravadas, ia: Exigencias, gab: Exigencias, paginas: list[str]) -> None:
    """`paginas` = texto do eval já colapsado e sem acento."""
    for campo in ESCALARES:
        m, g = getattr(ia, campo), getattr(gab, campo)
        if m is not None and g is not None and g.numero is not None:
            r.lastro_pares += 1
            r.lastro_certo += _pagina_certa(m.trecho, m.pagina, g.pagina, paginas) and (
                _numero_no_trecho(m.trecho, {g.numero})
            )
    restantes = list(ia.atestados)
    for g_at in gab.atestados:
        m_at = next((a for a in restantes if _mesmo_atestado(a, g_at)), None)
        if m_at is None:
            continue
        restantes.remove(m_at)
        if g_at.quantidade is None:
            continue
        canonica = _par_atestado(g_at)[1]
        esperados = {g_at.quantidade} | ({canonica} if canonica is not None else set())
        r.lastro_pares += 1
        r.lastro_certo += _pagina_certa(m_at.trecho, m_at.pagina, g_at.pagina, paginas) and (
            _numero_no_trecho(m_at.trecho, esperados)
        )
    for campo in CATEGORICOS:
        m, g = getattr(ia, campo), getattr(gab, campo)
        if m is not None and g is not None and m.valor == g.valor:
            r.pagina_pares += 1
            r.pagina_certa += _pagina_certa(m.trecho, m.pagina, g.pagina, paginas)
    paginas_gab = {d.valor: d.pagina for d in gab.documentos}
    for d in ia.documentos:
        if d.valor in paginas_gab:
            r.pagina_pares += 1
            r.pagina_certa += _pagina_certa(d.trecho, d.pagina, paginas_gab[d.valor], paginas)


def _integridade(r: RelatorioGravadas, ia: Exigencias, paginas: list[str]) -> None:
    for _, trecho, pagina in _evidencias(ia):
        r.integridade_trechos += 1
        alvo = sem_acento(_colapsar(trecho))
        r.integridade_ok += bool(
            alvo and 1 <= pagina <= len(paginas) and alvo in paginas[pagina - 1]
        )


def relatorio_gravadas(
    raiz: Path,
    gabaritos: list[Gabarito],
    analises: dict[str, AnaliseParaEval],
    perfil: Perfil,
    versao_atual: str,
    conjunto: Literal["ajuste", "teste"] = "ajuste",
) -> RelatorioGravadas:
    """Recall por campo, lastro e falso apto das análises gravadas, num conjunto só.

    `analises` por id_publico. Entram só gabaritos conferidos do `conjunto`, e só análises na
    `versao_atual` do prompt e feitas sobre os mesmos documentos do texto do eval; as outras
    ficam em `incomparaveis`, com o motivo.
    """
    r = RelatorioGravadas(conjunto=conjunto)
    for gabarito in gabaritos:
        if not gabarito.conferido or gabarito.conjunto != conjunto:
            continue
        r.conferidos += 1
        analise = analises.get(gabarito.edital)
        if analise is None:
            r.sem_analise.append(gabarito.edital)
            continue
        try:
            texto = ler_texto(raiz, gabarito.edital)
        except FileNotFoundError:
            r.incomparaveis[gabarito.edital] = "sem texto do eval"
            continue
        if analise.versao_prompt != versao_atual:
            r.incomparaveis[gabarito.edital] = f"versão do prompt {analise.versao_prompt}"
            continue
        if analise.hash_documentos != hash_dos_documentos(texto):
            r.incomparaveis[gabarito.edital] = "documentos diferentes dos do texto do eval"
            continue
        r.editais += 1
        for campo, contagem in comparar_com_gabarito(
            analise.exigencias, gabarito.exigencias, gabarito.cobertos()
        ).items():
            r.por_campo.setdefault(campo, Contagem()).somar(contagem)
        paginas = [sem_acento(_colapsar(p)) for p in texto.paginas]
        _lastro(r, analise.exigencias, gabarito.exigencias, paginas)
        _integridade(r, analise.exigencias, paginas)
        veredito_ia = comparar(analise.exigencias, perfil, analise.incompleta).veredito
        if veredito_ia != analise.veredito:
            r.veredito_desatualizado.append(gabarito.edital)
        if veredito_ia == "apto":
            r.aptos_ia += 1
            if comparar(gabarito.exigencias, perfil, incompleta=False).veredito != "apto":
                r.falsos_aptos.append(gabarito.edital)
    return r


def gravadas_para_texto(r: RelatorioGravadas, modelo: str) -> str:
    if r.conferidos == 0:
        return (
            f"Nenhum gabarito conferido no conjunto {r.conjunto} (evals/gabarito/*.json com "
            '"conferido": true): não há recall, lastro nem falso apto para calcular. '
            'Veja evals/README.md, seção "Conferir um gabarito".\n'
        )
    linhas = [
        f"# Evals das análises gravadas: {modelo}, conjunto {r.conjunto}",
        "",
        f"- gabaritos conferidos: {r.conferidos}; comparados: {r.editais}",
    ]
    if r.sem_analise:
        linhas.append(f"- sem análise gravada (fora das métricas): {', '.join(r.sem_analise)}")
    for edital, motivo in r.incomparaveis.items():
        linhas.append(f"- incomparável: {edital} ({motivo})")
    if r.editais:
        linhas += [
            f"- precisão do lastro: {_fmt(r.precisao_lastro)} ({r.lastro_certo} de "
            f"{r.lastro_pares} números do gabarito no trecho citado, na página certa)",
            f"- página certa (categóricos e documentos): {_fmt(r.acerto_pagina)} "
            f"({r.pagina_certa} de {r.pagina_pares})",
            f"- falso apto causado pela extração: {len(r.falsos_aptos)} de {r.aptos_ia} aptos"
            + (f" ({', '.join(r.falsos_aptos)})" if r.falsos_aptos else ""),
            "",
            "Diagnóstico (não é qualidade):",
            f"- integridade do lastro: {_fmt(r.integridade_lastro)} ({r.integridade_ok} de "
            f"{r.integridade_trechos} trechos na página deles no texto do eval)",
        ]
        if r.veredito_desatualizado:
            linhas.append(
                "- veredito gravado diferente do refeito com o perfil atual (rode "
                f"`radar recomparar`): {', '.join(r.veredito_desatualizado)}"
            )
        linhas += ["", "## Recall por campo", "", *_tabela(r.por_campo)]
    return "\n".join(linhas) + "\n"


# --- Comparação de modelos -----------------------------------------------------------------


def nome_da_rodada(r: Relatorio) -> str:
    return r.modelo if r.estrategia == "unica" else f"{r.modelo} ({r.estrategia})"


def _juntas(r: Relatorio) -> tuple[dict[str, Contagem], bool]:
    """Todas as contagens da rodada somadas (conferidas e não) e se há alguma não conferida."""
    soma: dict[str, Contagem] = {}
    for contagens in (*r.por_campo.values(), r.nao_conferidos):
        for campo, contagem in contagens.items():
            soma.setdefault(campo, Contagem()).somar(contagem)
    return soma, bool(r.nao_conferidos)


# --- Estatística do comparativo ------------------------------------------------------------
# O conjunto de ajuste tem poucos editais (~17): diferença pequena entre modelos pode ser sorte
# de quais editais entraram. O bootstrap reamostra EDITAIS (não itens: os itens de um edital
# andam juntos) e mede quanto o F1 varia; o pareado sorteia os mesmos editais para os dois
# modelos. Os pesos (`[evals.pesos]` em config/ia.toml) dão mais valor aos campos que decidem
# se a empresa pode participar.

REAMOSTRAS = 2000
SEMENTE_BOOTSTRAP = 20261130
Pesos = dict[str, float]


def carregar_pesos(caminho: Path) -> Pesos:
    """Peso de cada métrica de `CAMPOS_EVAL`, da seção `[evals.pesos]` do config/ia.toml.

    As chaves são os nomes de `Campo` (exigencias.py), os mesmos de `[campos_medidos]`,
    traduzidos para a métrica por `METRICA_DO_CAMPO`. Campo fora da seção pesa 1; seção ausente,
    tudo pesa 1. Nome desconhecido ou peso que não é número positivo falha.
    """
    with caminho.open("rb") as arquivo:
        dados = tomllib.load(arquivo)
    brutos: dict[str, Any] = dados.get("evals", {}).get("pesos", {})
    desconhecidos = sorted(set(brutos) - set(METRICA_DO_CAMPO))
    if desconhecidos:
        raise ValueError(
            f"[evals.pesos]: campos desconhecidos {desconhecidos} (use os nomes de `Campo` em "
            "exigencias.py)"
        )
    pesos: Pesos = {metrica: 1.0 for metrica in CAMPOS_EVAL}
    for campo, peso in brutos.items():
        if isinstance(peso, bool) or not isinstance(peso, int | float) or peso <= 0:
            raise ValueError(f"[evals.pesos]: peso de {campo} precisa ser número > 0: {peso!r}")
        pesos[METRICA_DO_CAMPO[campo]] = float(peso)
    return pesos


def _peso(pesos: Pesos | None, metrica: str) -> float:
    return 1.0 if pesos is None else pesos.get(metrica, 1.0)


def _criticos(pesos: Pesos | None) -> set[str]:
    """As métricas acima do peso 1: as que decidem se a empresa pode participar."""
    return set() if pesos is None else {m for m, p in pesos.items() if p > 1}


def _somas_ponderadas(contagens: dict[str, Contagem], pesos: Pesos | None) -> tuple[float, float]:
    """(2·VP, 2·VP + FP + FN), cada contagem multiplicada pelo peso da métrica."""
    acertos = total = 0.0
    for metrica, c in contagens.items():
        peso = _peso(pesos, metrica)
        acertos += peso * 2 * c.vp
        total += peso * (2 * c.vp + c.fp + c.fn)
    return acertos, total


def f1_ponderado(contagens: dict[str, Contagem], pesos: Pesos | None = None) -> float | None:
    """F1 micro com VP, FP e FN de cada métrica multiplicados pelo peso dela (sem pesos, o F1
    micro de sempre)."""
    acertos, total = _somas_ponderadas(contagens, pesos)
    return None if total == 0 else acertos / total


def _quantil(ordenados: list[float], q: float) -> float:
    """Quantil com interpolação linear (o padrão do numpy)."""
    posicao = q * (len(ordenados) - 1)
    baixo = int(posicao)
    alto = min(baixo + 1, len(ordenados) - 1)
    return ordenados[baixo] + (ordenados[alto] - ordenados[baixo]) * (posicao - baixo)


def _ic95(valores: list[float]) -> tuple[float, float]:
    ordenados = sorted(valores)
    return _quantil(ordenados, 0.025), _quantil(ordenados, 0.975)


def _sorteios(n: int, reamostras: int, semente: int) -> Iterator[list[int]]:
    """Os índices de cada reamostra (com reposição), sempre os mesmos para a mesma semente."""
    sorteio = random.Random(semente)
    for _ in range(reamostras):
        yield [sorteio.randrange(n) for _ in range(n)]


def _f1_da_amostra(somas: list[tuple[float, float]], indices: list[int]) -> float | None:
    acertos = sum(somas[i][0] for i in indices)
    total = sum(somas[i][1] for i in indices)
    return None if total == 0 else acertos / total


def intervalo_f1(
    por_edital: dict[str, dict[str, Contagem]],
    pesos: Pesos | None = None,
    reamostras: int = REAMOSTRAS,
    semente: int = SEMENTE_BOOTSTRAP,
) -> tuple[float, float] | None:
    """IC 95% do F1 (ponderado por `pesos`, ou micro sem eles) por bootstrap de editais."""
    somas = [_somas_ponderadas(por_edital[e], pesos) for e in sorted(por_edital)]
    if not somas:
        return None
    valores = [
        f1
        for indices in _sorteios(len(somas), reamostras, semente)
        if (f1 := _f1_da_amostra(somas, indices)) is not None
    ]
    return _ic95(valores) if valores else None


@dataclass
class Pareado:
    """`melhor` menos o outro modelo, nos mesmos editais sorteados para os dois."""

    diferenca: float
    ic: tuple[float, float]
    # Fração das reamostras em que o melhor fica estritamente à frente.
    fracao_a_frente: float
    editais: int

    @property
    def empate(self) -> bool:
        """Empate técnico: o IC 95% da diferença contém o zero."""
        return self.ic[0] <= 0 <= self.ic[1]


def comparar_pareado(
    melhor: dict[str, dict[str, Contagem]],
    outro: dict[str, dict[str, Contagem]],
    pesos: Pesos | None = None,
    reamostras: int = REAMOSTRAS,
    semente: int = SEMENTE_BOOTSTRAP,
) -> Pareado | None:
    """Diferença de F1 ponderado (melhor − outro) com IC 95% por bootstrap pareado, só nos
    editais medidos nos dois (edital com resposta ausente num deles fica de fora)."""
    comuns = sorted(set(melhor) & set(outro))
    a = [_somas_ponderadas(melhor[e], pesos) for e in comuns]
    b = [_somas_ponderadas(outro[e], pesos) for e in comuns]
    pontual_a = _f1_da_amostra(a, list(range(len(comuns))))
    pontual_b = _f1_da_amostra(b, list(range(len(comuns))))
    if pontual_a is None or pontual_b is None:
        return None
    diferencas: list[float] = []
    for indices in _sorteios(len(comuns), reamostras, semente):
        f1_a, f1_b = _f1_da_amostra(a, indices), _f1_da_amostra(b, indices)
        if f1_a is not None and f1_b is not None:
            diferencas.append(f1_a - f1_b)
    if not diferencas:
        return None
    return Pareado(
        diferenca=pontual_a - pontual_b,
        ic=_ic95(diferencas),
        fracao_a_frente=sum(1 for d in diferencas if d > 0) / len(diferencas),
        editais=len(comuns),
    )


def erros_graves_por_edital(r: Relatorio, pesos: Pesos | None) -> float | None:
    """Média por edital de falsos negativos + alucinações nas métricas críticas (peso > 1)."""
    if not r.por_edital:
        return None
    criticos = _criticos(pesos)
    erros = sum(
        c.fn + c.alucinacoes
        for contagens in r.por_edital.values()
        for metrica, c in contagens.items()
        if metrica in criticos
    )
    return erros / len(r.por_edital)


def _fmt_ic(ic: tuple[float, float] | None) -> str:
    return "-" if ic is None else f"[{ic[0]:.2f}, {ic[1]:.2f}]"


def _fmt_diferenca(pareado: Pareado | None) -> str:
    if pareado is None:
        return "-"
    texto = (
        f"{-pareado.diferenca:+.2f} {_fmt_ic((-pareado.ic[1], -pareado.ic[0]))} "
        f"em {pareado.editais} editais"
    )
    return texto + (", empate técnico" if pareado.empate else "")


def _resumo(relatorios: list[Relatorio], pesos: Pesos | None) -> list[str]:
    """A tabela-resumo do topo: F1 ponderado com IC, diferença para o melhor, erros graves e
    custo-benefício, do maior F1 ponderado para o menor."""
    juntas = {id(r): _juntas(r)[0] for r in relatorios}
    f1s = {id(r): f1_ponderado(juntas[id(r)], pesos) for r in relatorios}
    # Do maior F1 ponderado para o menor; rodada sem F1 (nenhum edital medido) vai para o fim.
    ordem = sorted(relatorios, key=lambda r: (f1s[id(r)] is None, -(f1s[id(r)] or 0.0)))
    melhor = ordem[0]
    linhas = [
        "## Resumo",
        "",
        f"IC 95% por bootstrap: {REAMOSTRAS} reamostras dos editais (não dos itens), semente "
        f"{SEMENTE_BOOTSTRAP}. F1 ponderado: VP, FP e FN de cada campo multiplicados pelo peso "
        "dele (`[evals.pesos]` em config/ia.toml); erros graves = falsos negativos + "
        "alucinações nos campos de peso maior que 1. Δ vs melhor = este modelo menos o "
        f"melhor ({nome_da_rodada(melhor)}), só nos editais medidos nos dois e com os mesmos "
        "editais sorteados para os dois; por isso pode não bater com a diferença das colunas "
        "de F1 quando um modelo tem respostas ausentes.",
        "",
        "| modelo | F1 ponderado | IC 95% | F1 micro [IC 95%] | Δ vs melhor [IC 95%] "
        "| P(melhor à frente) | erros graves/edital | alucinação | US$/edital "
        "| US$ por ponto (US$/edital ÷ F1 pond.) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in ordem:
        f1 = f1s[id(r)]
        total = Contagem()
        for c in juntas[id(r)].values():
            total.somar(c)
        if r is melhor:
            diferenca, a_frente = "melhor", "-"
        else:
            pareado = comparar_pareado(melhor.por_edital, r.por_edital, pesos)
            diferenca = _fmt_diferenca(pareado)
            a_frente = "-" if pareado is None else f"{pareado.fracao_a_frente:.0%}"
        por_edital = custo_por_edital(r)
        custo = "-" if por_edital is None else f"{por_edital:.4f}"
        por_ponto = "-" if por_edital is None or not f1 else f"{float(por_edital) / f1:.4f}"
        linhas.append(
            f"| {nome_da_rodada(r)} | {_fmt(f1)} | {_fmt_ic(intervalo_f1(r.por_edital, pesos))} "
            f"| {_fmt(total.f1)} {_fmt_ic(intervalo_f1(r.por_edital))} | {diferenca} "
            f"| {a_frente} | {_fmt(erros_graves_por_edital(r, pesos))} "
            f"| {_fmt(total.taxa_alucinacao)} | {custo} | {por_ponto} |"
        )
    linhas += [
        "",
        "**Empate técnico**: a diferença para o melhor é pequena para tão poucos editais (o IC "
        "95% da diferença passa pelo zero): trocando os editais sorteados, ora um ganha, ora o "
        "outro. Não dá para dizer qual dos dois é melhor; só mais editais desempatam.",
    ]
    return linhas


def comparativo_para_markdown(relatorios: list[Relatorio], pesos: Pesos | None = None) -> str:
    """A tabela-resumo estatística no topo (`_resumo`), depois uma de custo, latência e falhas
    e uma por métrica (precisão, recall, F1 e alucinação de cada modelo), contra o mesmo
    gabarito. Sem `pesos`, todo campo pesa 1."""
    if not relatorios:
        return "Nenhuma rodada para comparar.\n"
    contra = relatorios[0].contra
    juntas = [_juntas(r) for r in relatorios]
    nao_conferido = any(tem for _, tem in juntas)
    aviso = (
        f"**{rotulo_nao_conferido(relatorios[0])}.** As métricas abaixo somam campos conferidos "
        "e não conferidos; quem é o modelo da referência leva vantagem."
        if nao_conferido
        else "Só campos conferidos por humano."
    )
    linhas = [
        f"# Comparação de modelos, contra {contra}",
        "",
        aviso,
        "",
        *_resumo(relatorios, pesos),
        "",
        "## Custo e latência",
        "",
        "| modelo | editais | custo/edital (US$) | custo total (US$) | latência p50/p95 por "
        "chamada (ms) | trechos inválidos | achados descartados | respostas ausentes | F1 micro |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r, (soma, _) in zip(relatorios, juntas, strict=True):
        total = Contagem()
        for c in soma.values():
            total.somar(c)
        por_edital = custo_por_edital(r)
        linhas.append(
            f"| {nome_da_rodada(r)} | {r.editais_medidos} "
            f"| {'-' if por_edital is None else f'{por_edital:.4f}'} | {r.custo_usd:.4f} "
            f"| {_percentil(r.latencias_ms, 50)}/{_percentil(r.latencias_ms, 95)} "
            f"| {r.trechos_invalidos} | {r.achados_descartados} | {len(r.ausentes)} "
            f"| {_fmt(total.f1)} |"
        )
    campos = [c for c in CAMPOS_EVAL if any(c in soma for soma, _ in juntas)]
    nomes = [nome_da_rodada(r) for r in relatorios]
    medidas: list[tuple[str, Callable[[Contagem], float | None]]] = [
        ("F1", lambda c: c.f1),
        ("Precisão", lambda c: c.precisao),
        ("Recall", lambda c: c.recall),
        ("Alucinação (valor onde o gabarito não tem)", lambda c: c.taxa_alucinacao),
    ]
    for titulo, metrica in medidas:
        linhas += [
            "",
            f"## {titulo} por campo",
            "",
            "| campo | " + " | ".join(nomes) + " |",
            "|---|" + "---:|" * len(nomes),
        ]
        for campo in campos:
            valores = [_fmt(metrica(soma.get(campo, Contagem()))) for soma, _ in juntas]
            linhas.append(f"| {campo} | " + " | ".join(valores) + " |")
    falhas = [(nome_da_rodada(r), r.casos_falhos) for r in relatorios if r.casos_falhos]
    if falhas:
        linhas += ["", "## Casos que falharam", ""]
        linhas += [f"- {nome}: {', '.join(casos)}" for nome, casos in falhas]
    return "\n".join(linhas) + "\n"
