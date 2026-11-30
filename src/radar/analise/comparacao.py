"""Exigências × perfil por regras determinísticas. O LLM não decide a aptidão."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from radar.analise.exigencias import (
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    Subcontratacao,
    ValorEvidencia,
)
from radar.analise.modelos import Veredito
from radar.analise.normalizacao import normalizar_unidade, sem_acento
from radar.analise.perfil import Perfil

Situacao = Literal["atende", "nao_atende", "verificar", "informativo"]


class ItemComparacao(BaseModel):
    campo: str
    situacao: Situacao
    exigido: str
    perfil: str
    motivo: str
    trecho: str | None
    pagina: int | None


class Comparacao(BaseModel):
    veredito: Veredito
    itens: list[ItemComparacao]


_SEM_DADO = "o perfil não informa"


def _reais(valor: Decimal | None) -> str:
    if valor is None:
        return "não informado"
    inteiro, _, centavos = f"{valor:,.2f}".partition(".")
    return f"R$ {inteiro.replace(',', '.')},{centavos}"


def _numero(valor: Decimal) -> str:
    return f"{valor.normalize():f}"


def _motivo_conflito(evidencia: ValorEvidencia | CategoriaEvidencia) -> str:
    base = "conflito: o edital traz valores diferentes"
    if isinstance(evidencia, CategoriaEvidencia) and evidencia.valor == "cota":
        # `exclusiva` com `cota` fica `cota` (edital misto), que não é o mais restritivo.
        return f"{base}; ficou cota, edital com itens reservados e itens abertos"
    return f"{base}; ficou o mais restritivo"


def _item(
    campo: str,
    situacao: Situacao,
    exigido: str,
    perfil: str,
    motivo: str,
    evidencia: ValorEvidencia | CategoriaEvidencia | Atestado | IndiceContabil | None,
) -> ItemComparacao:
    if (
        isinstance(evidencia, ValorEvidencia | CategoriaEvidencia)
        and evidencia.conflito
        and situacao != "informativo"
    ):
        situacao = "verificar"
        motivo = f"{motivo} ({_motivo_conflito(evidencia)})"
    return ItemComparacao(
        campo=campo,
        situacao=situacao,
        exigido=exigido,
        perfil=perfil,
        motivo=motivo,
        trecho=None if evidencia is None else evidencia.trecho,
        pagina=None if evidencia is None else evidencia.pagina,
    )


def _monetario(campo: str, exigido: ValorEvidencia, do_perfil: Decimal | None) -> ItemComparacao:
    texto_exigido = _reais(exigido.numero)
    if exigido.observacao:
        texto_exigido = f"{texto_exigido} ({exigido.observacao})"
    if exigido.numero is None:
        return _item(
            campo, "verificar", texto_exigido, _reais(do_perfil), "valor exigido sem número",
            exigido,
        )  # fmt: skip
    if do_perfil is None:
        return _item(
            campo, "verificar", texto_exigido, _reais(None), "o perfil não informa", exigido
        )
    if do_perfil >= exigido.numero:
        return _item(campo, "atende", texto_exigido, _reais(do_perfil), "perfil ≥ exigido", exigido)
    return _item(campo, "nao_atende", texto_exigido, _reais(do_perfil), "perfil < exigido", exigido)


def _garantia(campo: str, exigido: ValorEvidencia, maxima: Decimal) -> ItemComparacao:
    texto_perfil = f"até {_numero(maxima)}%"
    if exigido.numero is None:
        return _item(
            campo, "verificar", "percentual não informado", texto_perfil,
            "garantia exigida sem percentual", exigido,
        )  # fmt: skip
    texto_exigido = f"{_numero(exigido.numero)}%"
    if exigido.numero <= maxima:
        return _item(
            campo, "atende", texto_exigido, texto_perfil, "dentro da garantia máxima", exigido
        )
    return _item(
        campo, "verificar", texto_exigido, texto_perfil,
        "acima da garantia máxima do perfil (decisão financeira)", exigido,
    )  # fmt: skip


def _visita(exigido: CategoriaEvidencia, perfil: Perfil) -> ItemComparacao:
    faz = "faz visita técnica" if perfil.faz_visita_tecnica else "não faz visita técnica"
    if exigido.valor == "obrigatoria" and not perfil.faz_visita_tecnica:
        return _item(
            "visita_tecnica", "nao_atende", exigido.valor, faz, "visita obrigatória", exigido
        )
    return _item("visita_tecnica", "atende", exigido.valor, faz, "sem impedimento", exigido)


def _consorcio(exigido: CategoriaEvidencia, perfil: Perfil) -> ItemComparacao:
    texto_perfil = "depende de consórcio" if perfil.depende_de_consorcio else "participa sozinha"
    if exigido.valor == "vedado" and perfil.depende_de_consorcio:
        return _item(
            "consorcio", "nao_atende", exigido.valor, texto_perfil, "consórcio vedado", exigido
        )
    return _item("consorcio", "atende", exigido.valor, texto_perfil, "sem impedimento", exigido)


def _me_epp(exigido: CategoriaEvidencia, perfil: Perfil) -> ItemComparacao:
    porte = f"porte {perfil.porte}"
    if exigido.valor == "exclusiva" and perfil.porte == "demais":
        return _item("me_epp", "nao_atende", exigido.valor, porte, "exclusiva para ME/EPP", exigido)
    if exigido.valor == "cota" and perfil.porte == "demais":
        return _item("me_epp", "atende", exigido.valor, porte, "concorre na cota ampla", exigido)
    return _item("me_epp", "atende", exigido.valor, porte, "sem impedimento", exigido)


def _subcontratacao(exigido: Subcontratacao, perfil: Perfil) -> ItemComparacao:
    """Vedada só atende quem não subcontrata; parcial, quem fica dentro do teto. Sem o dado
    no perfil (ou com o teto que não conferiu), `verificar`."""
    campo = "subcontratacao"
    precisa = perfil.subcontratacao_percentual
    teto = exigido.percentual_maximo
    texto_exigido = exigido.valor
    if exigido.valor == "parcial":
        texto_exigido = "parcial, sem teto informado" if teto is None else f"até {_numero(teto)}%"
    if precisa is None:
        return _item(campo, "verificar", texto_exigido, "não informado", _SEM_DADO, exigido)
    texto_perfil = (
        "não subcontrata" if precisa == 0 else f"subcontrata {_numero(precisa)}% do contrato"
    )
    if exigido.numero_sem_lastro:
        return _item(
            campo, "verificar", texto_exigido, texto_perfil,
            "o percentual citado não confere com o trecho do edital: confira", exigido,
        )  # fmt: skip
    if precisa == 0 or exigido.valor == "permitida":
        return _item(campo, "atende", texto_exigido, texto_perfil, "sem impedimento", exigido)
    if exigido.valor == "vedada":
        return _item(
            campo, "nao_atende", texto_exigido, texto_perfil, "subcontratação vedada", exigido
        )
    if teto is None:
        return _item(
            campo, "verificar", texto_exigido, texto_perfil,
            "subcontratação parcial sem teto extraído: confira", exigido,
        )  # fmt: skip
    if precisa <= teto:
        return _item(campo, "atende", texto_exigido, texto_perfil, "dentro do teto", exigido)
    return _item(campo, "nao_atende", texto_exigido, texto_perfil, "acima do teto", exigido)


def _qualificacao(exigidas: list[CategoriaEvidencia], perfil: Perfil) -> ItemComparacao:
    campo = "qualificacao_pessoal"
    exigido = ", ".join(q.valor for q in exigidas)
    primeira = exigidas[0]
    if perfil.qualificacoes is None:
        return _item(campo, "verificar", exigido, "não informado", _SEM_DADO, primeira)
    do_perfil = ", ".join(perfil.qualificacoes) or "nenhuma"
    faltam = [q.valor for q in exigidas if q.valor not in perfil.qualificacoes]
    if faltam:
        return _item(
            campo, "verificar", exigido, do_perfil,
            f"o perfil não lista: {', '.join(faltam)}", primeira,
        )  # fmt: skip
    return _item(
        campo, "atende", exigido, do_perfil,
        "todas as qualificações exigidas estão no perfil", primeira,
    )  # fmt: skip


_ATENDE_INDICE = {
    ">=": lambda perfil, limite: perfil >= limite,
    ">": lambda perfil, limite: perfil > limite,
    "<=": lambda perfil, limite: perfil <= limite,
    "<": lambda perfil, limite: perfil < limite,
}
_SIMBOLO = {">=": "≥", ">": ">", "<=": "≤", "<": "<"}


def _indice(exigido: IndiceContabil, perfil: Perfil) -> ItemComparacao:
    """Índice do perfil contra o limite do edital. Sem número ou operador confiável, com
    valores em conflito ou sem o índice no perfil, `verificar`. Perfil igual ao limite com
    operador estrito (">", "<") também: a diferença entre "superior" e "igual ou superior" é
    do modelo."""
    campo = f"indice_{exigido.indice}"
    nome = exigido.indice.upper()
    do_perfil: Decimal | None = getattr(perfil.indices_contabeis, exigido.indice, None)
    texto_perfil = "não informado" if do_perfil is None else f"{nome} = {_numero(do_perfil)}"
    if exigido.numero is None or exigido.operador is None:
        motivo = (
            "o número citado não confere com o trecho do edital: confira"
            if exigido.numero_sem_lastro or exigido.numero is None
            else "operador fora do usual para o índice: confira no trecho"
        )
        texto = nome if exigido.numero is None else f"{nome} {_numero(exigido.numero)}"
        return _item(campo, "verificar", texto, texto_perfil, motivo, exigido)
    texto_exigido = f"{nome} {_SIMBOLO[exigido.operador]} {_numero(exigido.numero)}"
    if exigido.conflito:
        return _item(
            campo, "verificar", texto_exigido, texto_perfil,
            "conflito: o edital traz valores diferentes; ficou o mais restritivo", exigido,
        )  # fmt: skip
    if do_perfil is None:
        return _item(campo, "verificar", texto_exigido, texto_perfil, _SEM_DADO, exigido)
    if do_perfil == exigido.numero and exigido.operador in (">", "<"):
        return _item(
            campo, "verificar", texto_exigido, texto_perfil,
            "perfil igual ao limite: confira se o edital aceita o valor igual", exigido,
        )  # fmt: skip
    if _ATENDE_INDICE[exigido.operador](do_perfil, exigido.numero):
        return _item(campo, "atende", texto_exigido, texto_perfil, "dentro do limite", exigido)
    return _item(campo, "nao_atende", texto_exigido, texto_perfil, "fora do limite", exigido)


def _documentos(exigidos: list[CategoriaEvidencia], perfil: Perfil) -> ItemComparacao:
    faltam = [d.valor for d in exigidos if d.valor not in perfil.documentos]
    exigido = ", ".join(d.valor for d in exigidos)
    primeiro = exigidos[0]
    if faltam:
        return _item(
            "documentos", "verificar", exigido, ", ".join(perfil.documentos),
            f"o perfil não lista: {', '.join(faltam)} (dá para tirar)", primeiro,
        )  # fmt: skip
    return _item(
        "documentos", "atende", exigido, ", ".join(perfil.documentos),
        "todos os documentos exigidos estão no perfil", primeiro,
    )  # fmt: skip


def _atestado(exigido: Atestado, perfil: Perfil) -> ItemComparacao:
    descricao = sem_acento(exigido.descricao)
    texto_exigido = exigido.descricao
    if exigido.quantidade_sem_lastro:
        return _item(
            "atestados", "verificar", texto_exigido, "-",
            "a quantidade citada não confere com o trecho do edital: confira", exigido,
        )  # fmt: skip
    if exigido.quantidade is not None:
        texto_exigido += f" ({_numero(exigido.quantidade)} {exigido.unidade or ''})".rstrip()
    for atestado in perfil.atestados:
        if not any(sem_acento(termo) in descricao for termo in atestado.termos):
            continue
        unidade, fator = normalizar_unidade(atestado.unidade)
        quantidade = atestado.quantidade * fator
        texto_perfil = f"{atestado.descricao} ({_numero(quantidade)} {unidade})"
        if exigido.quantidade is None:
            return _item(
                "atestados", "atende", texto_exigido, texto_perfil,
                "atestado do perfil casa pelo termo", exigido,
            )  # fmt: skip
        if unidade == exigido.unidade and quantidade >= exigido.quantidade:
            return _item(
                "atestados", "atende", texto_exigido, texto_perfil,
                "atestado do perfil casa pelo termo, mesma unidade e quantidade suficiente",
                exigido,
            )  # fmt: skip
    return _item(
        "atestados", "verificar", texto_exigido, "nenhum atestado do perfil casa",
        "casamento por termo é aproximado: confira", exigido,
    )  # fmt: skip


def comparar(exigencias: Exigencias, perfil: Perfil, incompleta: bool) -> Comparacao:
    """Um item por exigência presente e o veredito, segundo o que foi extraído.

    A ficha de risco e caixa (`riscos`, `prazos_processo`) não entra: é informativa."""
    itens: list[ItemComparacao] = []
    e = exigencias
    if e.capital_social_minimo is not None:
        itens.append(
            _monetario("capital_social_minimo", e.capital_social_minimo, perfil.capital_social)
        )
    if e.patrimonio_liquido_minimo is not None:
        itens.append(
            _monetario(
                "patrimonio_liquido_minimo", e.patrimonio_liquido_minimo, perfil.patrimonio_liquido
            )
        )
    itens.extend(_indice(indice, perfil) for indice in e.indices_contabeis)
    for campo, valor in (
        ("garantia_proposta_percentual", e.garantia_proposta_percentual),
        ("garantia_contratual_percentual", e.garantia_contratual_percentual),
    ):
        if valor is not None:
            itens.append(_garantia(campo, valor, perfil.garantia_maxima_percentual))
    if e.visita_tecnica is not None:
        itens.append(_visita(e.visita_tecnica, perfil))
    if e.consorcio is not None:
        itens.append(_consorcio(e.consorcio, perfil))
    if e.subcontratacao is not None:
        itens.append(_subcontratacao(e.subcontratacao, perfil))
    if e.me_epp is not None:
        itens.append(_me_epp(e.me_epp, perfil))
    if e.prazo_execucao_dias is not None:
        prazo = e.prazo_execucao_dias
        texto = "não informado" if prazo.numero is None else f"{_numero(prazo.numero)} dias"
        itens.append(
            _item("prazo_execucao_dias", "informativo", texto, "-", "prazo de execução", prazo)
        )
    if e.documentos:
        itens.append(_documentos(e.documentos, perfil))
    if e.qualificacao_pessoal:
        itens.append(_qualificacao(e.qualificacao_pessoal, perfil))
    itens.extend(_atestado(a, perfil) for a in e.atestados)

    situacoes = {i.situacao for i in itens}
    veredito: Veredito
    if "nao_atende" in situacoes:
        veredito = "inapto"
    elif "verificar" in situacoes or incompleta:
        veredito = "verificar"
    else:
        veredito = "apto"
    return Comparacao(veredito=veredito, itens=itens)
