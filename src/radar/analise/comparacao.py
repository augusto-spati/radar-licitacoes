"""Exigências × perfil por regras determinísticas. O LLM não decide a aptidão."""

from collections.abc import Mapping
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel

from radar.analise.exigencias import (
    DOCUMENTOS_POR_TRECHO,
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    Subcontratacao,
    ValorEvidencia,
    Verificacao,
)
from radar.analise.medicao import campos_medidos, medido
from radar.analise.modelos import Veredito
from radar.analise.normalizacao import (
    alternativa_por_patrimonio,
    normalizar_unidade,
    sem_acento,
)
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
    # Verificação cruzada da evidência (`exigencias.Verificacao`): "confirmada" (um 2º modelo
    # releu às cegas e achou o mesmo), "divergente" (o item virou `verificar`) ou vazio (sem
    # selo).
    verificacao: Verificacao = ""
    # O campo tem acerto medido e aprovado (`[campos_medidos]` de config/ia.toml)? `False`:
    # lido pela IA, ainda não conferido; nunca fica em `nao_atende` (`conter`).
    medido: bool = True


class Comparacao(BaseModel):
    veredito: Veredito
    itens: list[ItemComparacao]


# O motivo de todo item que fica em `verificar` porque o perfil não tem o dado (pode vir seguido
# de um sufixo entre parênteses: conflito, consórcio, campo não medido). As pendências do perfil
# (`perfil_banco.pendencias_do_perfil`) reconhecem o item pelo começo do motivo.
MOTIVO_SEM_DADO_NO_PERFIL = "o perfil não informa"
# As outras duas marcas de "falta no perfil" que as pendências reconhecem. O texto gravado não
# muda (as análises existentes precisam continuar casando).
# No `motivo` de `qualificacao_pessoal` e de `documentos`, em qualquer posição: o perfil tem a
# lista, mas não o item exigido.
MARCA_PERFIL_NAO_LISTA = "o perfil não lista"
# No `perfil` do item de `atestados`: nenhum atestado do perfil casa com o serviço exigido.
PERFIL_SEM_ATESTADO_QUE_CASE = "nenhum atestado do perfil casa"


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
    divergencia = getattr(evidencia, "divergencia", "")
    if divergencia and situacao != "informativo":
        # O comunicado nunca substitui o edital sozinho: com valores diferentes, quem lê decide.
        # O texto diz os valores (mais útil que o aviso genérico de conflito).
        situacao = "verificar"
        motivo = f"{motivo} ({divergencia} — conferir qual vale)"
    elif (
        isinstance(evidencia, ValorEvidencia | CategoriaEvidencia)
        and evidencia.conflito
        and situacao != "informativo"
    ):
        situacao = "verificar"
        motivo = f"{motivo} ({_motivo_conflito(evidencia)})"
    if getattr(evidencia, "origem", "") == "comunicado" and situacao in ("atende", "nao_atende"):
        # O comunicado sozinho nunca decide, nem para `atende` nem para `nao_atende`: pode ser
        # a pergunta de um licitante ou uma norma citada, não o que o edital exige.
        situacao = "verificar"
        motivo = f"{motivo} (só consta de comunicado, o edital não traz: confira)"
    arbitragem = getattr(evidencia, "arbitragem", "")
    if arbitragem and situacao != "informativo":
        # O edital trazia valores diferentes e um 2º modelo escolheu este entre eles
        # (`arbitragem.py`): o valor é um dos que o edital traz, com o motivo à vista.
        motivo = f"{motivo} (conflito resolvido por 2º modelo: {arbitragem})"
    verificacao: Verificacao = getattr(evidencia, "verificacao", "")
    if verificacao == "divergente" and situacao in ("atende", "nao_atende"):
        # O 2º modelo leu outro valor, com trecho válido: nunca troca o número nem promove a
        # `atende`; quem lê confere na página.
        situacao = "verificar"
        motivo = f"{motivo} (divergência entre modelos: o 2º modelo leu outro valor no edital)"
    return ItemComparacao(
        campo=campo,
        situacao=situacao,
        exigido=exigido,
        perfil=perfil,
        motivo=motivo,
        trecho=None if evidencia is None else evidencia.trecho,
        pagina=None if evidencia is None else evidencia.pagina,
        verificacao=verificacao,
    )


# Referência para a faixa do patrimônio (ou capital) exigido em % da PROPOSTA: abaixo de 75% do
# valor orçado a proposta de obra ou serviço de engenharia é tida por inexequível (Lei 14.133,
# art. 59, § 4º; na Lei 13.303, art. 56, § 3º, o corte é de 70% e depende das outras propostas).
# É só referência para quem lê: nenhuma regra de veredito sai dela.
CORTE_PROVAVEL_DA_PROPOSTA = Decimal("0.75")


def _via_consorcio(campo: str, exigencias: Exigencias, perfil: Perfil) -> str:
    """Por que capital ou patrimônio abaixo do exigido não elimina: o texto que vai no motivo,
    ou "" quando elimina. Vale quando o consórcio não está vedado sem dúvida (permitido, em
    conflito, em dúvida ou não lido) e (a) o perfil disputa em consórcio, em que os valores das
    consorciadas se somam (Lei 14.133, art. 15, III), ou (b) o edital diz que soma."""
    consorcio = exigencias.consorcio
    vedado = (
        consorcio is not None
        and consorcio.valor == "vedado"
        and not consorcio.conflito
        and not consorcio.duvida
    )
    if vedado:
        return ""
    if any(s.valor == campo for s in exigencias.soma_em_consorcio):
        return "possível via consórcio (o edital soma o valor das consorciadas)"
    if perfil.depende_de_consorcio:
        return (
            "possível via consórcio (em consórcio os valores das consorciadas se somam, Lei"
            " 14.133, art. 15, III)"
        )
    return ""


def _monetario(
    campo: str, exigido: ValorEvidencia, do_perfil: Decimal | None, via_consorcio: str
) -> ItemComparacao:
    """Capital ou patrimônio do perfil contra o exigido. Abaixo do exigido é `nao_atende`,
    salvo quando o número não é o exigido de fato ou não é a empresa sozinha que o comprova:
    percentual sobre a proposta ou sobre o lote (o número é o teto, calculado com o valor
    estimado total) e disputa em consórcio (`_via_consorcio`). Nesses casos, `verificar`."""
    da_proposta = exigido.base_percentual == "proposta"
    do_lote = exigido.base_percentual == "lote"
    texto_exigido = _reais(exigido.numero)
    if da_proposta and exigido.numero is not None:
        referencia = exigido.numero * CORTE_PROVAVEL_DA_PROPOSTA
        corte = _numero(CORTE_PROVAVEL_DA_PROPOSTA * 100)
        texto_exigido = (
            f"até {texto_exigido} ({exigido.observacao}; {_reais(referencia)} com a proposta"
            f" a {corte}% do estimado)"
        )
    elif do_lote and exigido.numero is not None:
        texto_exigido = f"até {texto_exigido} ({exigido.observacao})"
    elif exigido.observacao:
        texto_exigido = f"{texto_exigido} ({exigido.observacao})"
    if exigido.numero is None:
        return _item(
            campo, "verificar", texto_exigido, _reais(do_perfil), "valor exigido sem número",
            exigido,
        )  # fmt: skip
    if do_perfil is None:
        return _item(
            campo, "verificar", texto_exigido, _reais(None), MOTIVO_SEM_DADO_NO_PERFIL,
            exigido,
        )  # fmt: skip
    if do_perfil >= exigido.numero and exigido.teto_do_edital:
        # O teto saiu do valor que o modelo leu no edital, que pode ser o de um lote.
        return _item(
            campo, "verificar", texto_exigido, _reais(do_perfil),
            "perfil ≥ teto, mas o teto usa o valor estimado tirado do edital: confira o valor",
            exigido,
        )  # fmt: skip
    if do_perfil >= exigido.numero:
        motivo = "perfil ≥ exigido"
        if da_proposta:
            motivo = "perfil ≥ teto (proposta igual ao valor estimado)"
        elif do_lote:
            motivo = "perfil ≥ teto (percentual do valor estimado total)"
        return _item(campo, "atende", texto_exigido, _reais(do_perfil), motivo, exigido)
    consorcio = f"; {via_consorcio}" if via_consorcio else ""
    if do_lote:
        # O exigido depende do lote disputado, que o radar não sabe qual é: nunca `nao_atende`.
        return _item(
            campo, "verificar", texto_exigido, _reais(do_perfil),
            "o percentual incide sobre o valor do lote ou item disputado, não sobre o total:"
            f" confira o lote{consorcio}",
            exigido,
        )  # fmt: skip
    if da_proposta and exigido.percentual:
        # O exigido depende da proposta, que ainda não existe: nunca `nao_atende`.
        cobre = do_perfil * 100 / exigido.percentual
        desconto = (1 - do_perfil / exigido.numero) * 100
        motivo = (
            "o percentual incide sobre a proposta, que ainda não existe: o perfil cobre"
            f" proposta de até {_reais(cobre)} ({desconto:.0f}% abaixo do estimado)"
        )
        if do_perfil < exigido.numero * CORTE_PROVAVEL_DA_PROPOSTA:
            motivo += ", abaixo do corte provável de inexequibilidade"
        return _item(
            campo, "verificar", texto_exigido, _reais(do_perfil), motivo + consorcio, exigido
        )
    if via_consorcio:
        return _item(
            campo, "verificar", texto_exigido, _reais(do_perfil),
            f"perfil < exigido para a empresa isolada{consorcio}", exigido,
        )  # fmt: skip
    return _item(campo, "nao_atende", texto_exigido, _reais(do_perfil), "perfil < exigido", exigido)


def _garantia(campo: str, exigido: ValorEvidencia, maxima: Decimal) -> ItemComparacao:
    texto_perfil = f"até {_numero(maxima)}%"
    if exigido.numero is None:
        # Sem o percentual não há o que comparar, e a garantia é decisão financeira (custo do
        # seguro-garantia), não requisito de habilitação: não trava o veredito.
        return _item(
            campo, "informativo", "percentual não informado", texto_perfil,
            "garantia exigida sem percentual no trecho (decisão financeira, não habilita nem"
            " inabilita)",
            exigido,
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


_FORA_DO_CAMPO = "o trecho não fala do assunto com clareza: confira"


def _visita(exigido: CategoriaEvidencia, perfil: Perfil) -> ItemComparacao:
    faz = "faz visita técnica" if perfil.faz_visita_tecnica else "não faz visita técnica"
    if exigido.duvida:
        return _item("visita_tecnica", "verificar", exigido.valor, faz, _FORA_DO_CAMPO, exigido)
    if exigido.valor == "obrigatoria" and not perfil.faz_visita_tecnica:
        return _item(
            "visita_tecnica", "nao_atende", exigido.valor, faz, "visita obrigatória", exigido
        )
    return _item("visita_tecnica", "atende", exigido.valor, faz, "sem impedimento", exigido)


def _consorcio(exigido: CategoriaEvidencia, perfil: Perfil) -> ItemComparacao:
    texto_perfil = "depende de consórcio" if perfil.depende_de_consorcio else "participa sozinha"
    if exigido.valor == "vedado" and perfil.depende_de_consorcio and exigido.duvida:
        return _item(
            "consorcio", "verificar", exigido.valor, texto_perfil,
            "o trecho não diz com clareza que o consórcio é vedado: confira", exigido,
        )  # fmt: skip
    if exigido.valor == "vedado" and perfil.depende_de_consorcio:
        return _item(
            "consorcio", "nao_atende", exigido.valor, texto_perfil, "consórcio vedado", exigido
        )
    return _item("consorcio", "atende", exigido.valor, texto_perfil, "sem impedimento", exigido)


def _me_epp(exigido: CategoriaEvidencia, perfil: Perfil) -> ItemComparacao:
    porte = f"porte {perfil.porte}"
    if exigido.duvida:
        return _item("me_epp", "verificar", exigido.valor, porte, _FORA_DO_CAMPO, exigido)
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
        return _item(
            campo, "verificar", texto_exigido, "não informado", MOTIVO_SEM_DADO_NO_PERFIL, exigido
        )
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


_QUALIFICACOES_GENERICAS = frozenset({"outra_certificacao", "vinculo_profissional"})


def _qualificacao(exigidas: list[CategoriaEvidencia], perfil: Perfil) -> ItemComparacao:
    campo = "qualificacao_pessoal"
    exigido = ", ".join(q.valor for q in exigidas)
    primeira = exigidas[0]
    if perfil.qualificacoes is None:
        return _item(
            campo, "verificar", exigido, "não informado", MOTIVO_SEM_DADO_NO_PERFIL, primeira
        )
    do_perfil = ", ".join(perfil.qualificacoes) or "nenhuma"
    faltam = [q.valor for q in exigidas if q.valor not in perfil.qualificacoes]
    if faltam:
        return _item(
            campo, "verificar", exigido, do_perfil,
            f"{MARCA_PERFIL_NAO_LISTA}: {', '.join(faltam)}", primeira,
        )  # fmt: skip
    genericas = [q for q in exigidas if q.valor in _QUALIFICACOES_GENERICAS]
    if genericas:
        # "Outra certificação" e "vínculo profissional" são categorias largas: ter uma
        # certificação não é ter a que o edital pede; contrato de prestação não é CTPS.
        return _item(
            campo, "verificar", exigido, do_perfil,
            f"confira no trecho qual é a exigência: {', '.join(q.valor for q in genericas)}",
            genericas[0],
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


def _indice(
    exigido: IndiceContabil, perfil: Perfil, alternativa: CategoriaEvidencia | None = None
) -> ItemComparacao:
    """Índice do perfil contra o limite do edital. Sem número ou operador confiável, com
    valores em conflito ou sem o índice no perfil, `verificar`. Perfil igual ao limite com
    operador estrito (">", "<") também: a diferença entre "superior" e "igual ou superior" é
    do modelo. Fora do limite é `nao_atende`, salvo quando o edital dá a alternativa de
    comprovar patrimônio líquido ou capital mínimo (`alternativa`, ou o próprio trecho)."""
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
        return _item(
            campo, "verificar", texto_exigido, texto_perfil, MOTIVO_SEM_DADO_NO_PERFIL, exigido
        )
    if do_perfil == exigido.numero and exigido.operador in (">", "<"):
        return _item(
            campo, "verificar", texto_exigido, texto_perfil,
            "perfil igual ao limite: confira se o edital aceita o valor igual", exigido,
        )  # fmt: skip
    if _ATENDE_INDICE[exigido.operador](do_perfil, exigido.numero):
        return _item(campo, "atende", texto_exigido, texto_perfil, "dentro do limite", exigido)
    if alternativa is not None or alternativa_por_patrimonio(exigido.trecho):
        # "As licitantes com LG inferior a 1,00 deverão comprovar patrimônio líquido mínimo de
        # 10%": índice abaixo do limite não elimina (Lei 14.133, art. 69).
        return _item(
            campo, "verificar", texto_exigido, texto_perfil,
            "fora do limite, mas o edital aceita patrimônio líquido ou capital mínimo como"
            " alternativa: confira",
            exigido,
        )  # fmt: skip
    return _item(campo, "nao_atende", texto_exigido, texto_perfil, "fora do limite", exigido)


# Documentos que qualquer empresa regular tira (certidões de regularidade, contrato social,
# balanço, declaração do art. 7º XXXIII): faltar no perfil não trava o veredito. Ficam de fora
# o registro no conselho (depende da empresa), o piso de faturamento e o `outro` (sem saber
# o que é, não dá para dizer que é rotina).
DOCUMENTOS_DE_ROTINA: frozenset[str] = frozenset(
    {
        "certidao_federal",
        "certidao_fgts",
        "certidao_trabalhista",
        "certidao_estadual",
        "certidao_municipal",
        "certidao_falencia",
        "balanco_patrimonial",
        "contrato_social",
        "declaracao_menor",
    }
)


def _em_disputa(exigidos: list[CategoriaEvidencia]) -> bool:
    """Algum trecho em conflito, com divergência entre fontes, só de comunicado ou com o 2º
    modelo discordando: aí o documento de rotina não sai informativo sem conferir."""
    return any(
        d.conflito
        or getattr(d, "divergencia", "")
        or getattr(d, "origem", "") == "comunicado"
        or getattr(d, "verificacao", "") == "divergente"
        for d in exigidos
    )


def _documentos(exigidos: list[CategoriaEvidencia], perfil: Perfil) -> ItemComparacao:
    # O mesmo valor pode vir em mais de um trecho (`DOCUMENTOS_POR_TRECHO`): listado uma vez.
    valores = list(dict.fromkeys(d.valor for d in exigidos))
    # Piso de faturamento ou índice de rentabilidade não é documento que se tira: sempre
    # `verificar`, mesmo com o valor no perfil (o perfil não guarda o faturamento).
    a_conferir = [v for v in valores if v in DOCUMENTOS_POR_TRECHO]
    faltam = [v for v in valores if v not in perfil.documentos and v not in a_conferir]
    # Documento de rotina que falta no perfil não trava: qualquer empresa regular o tira.
    faltam_rotina = [v for v in faltam if v in DOCUMENTOS_DE_ROTINA]
    faltam = [v for v in faltam if v not in DOCUMENTOS_DE_ROTINA]
    exigido = ", ".join(valores)
    primeiro = exigidos[0]
    motivos = []
    if faltam:
        motivos.append(f"{MARCA_PERFIL_NAO_LISTA}: {', '.join(faltam)} (dá para tirar)")
    if a_conferir:
        motivos.append("faturamento ou rentabilidade mínimos: confira o valor no trecho")
    em_duvida = [v for v in valores if any(d.duvida for d in exigidos if d.valor == v)]
    if em_duvida:
        motivos.append(f"trecho sem o assunto do documento: confira {', '.join(em_duvida)}")
    rotina = (
        f"documentos de rotina, que qualquer empresa regular tira: {', '.join(faltam_rotina)}"
        if faltam_rotina
        else ""
    )
    if motivos:
        return _item(
            "documentos", "verificar", exigido, ", ".join(perfil.documentos),
            "; ".join([*motivos, rotina] if rotina else motivos), primeiro,
        )  # fmt: skip
    if rotina:
        # `_item` não leva o informativo a `verificar` por conflito ou divergência: a disputa
        # entre trechos é checada aqui, e aí o documento de rotina também fica a conferir.
        situacao: Situacao = "verificar" if _em_disputa(exigidos) else "informativo"
        return _item(
            "documentos", situacao, exigido, ", ".join(perfil.documentos),
            f"{MARCA_PERFIL_NAO_LISTA} {rotina}", primeiro,
        )  # fmt: skip
    return _item(
        "documentos", "atende", exigido, ", ".join(perfil.documentos),
        "todos os documentos exigidos estão no perfil", primeiro,
    )  # fmt: skip


def _atestado(exigido: Atestado, perfil: Perfil) -> ItemComparacao:
    """Atestados do perfil que casam pelo termo contra a quantidade exigida. Um sozinho que
    cobre atende; os do mesmo serviço e da mesma unidade são somados e o resultado mostra o
    saldo ("tem X de Y; faltam Z"). Nunca `nao_atende`: o casamento por termo é aproximado."""
    descricao = sem_acento(exigido.descricao)
    texto_exigido = exigido.descricao
    if exigido.quantidade_sem_lastro:
        return _item(
            "atestados", "verificar", texto_exigido, "-",
            "a quantidade citada não confere com o trecho do edital: confira", exigido,
        )  # fmt: skip
    if exigido.descricao_sem_lastro:
        return _item(
            "atestados", "verificar", texto_exigido, "-",
            "o serviço exigido veio do trecho, sem descrição conferida: confira", exigido,
        )  # fmt: skip
    if exigido.quantidade is not None:
        texto_exigido += f" ({_numero(exigido.quantidade)} {exigido.unidade or ''})".rstrip()
    casam: list[tuple[str, Decimal, str]] = []  # (descrição, quantidade, unidade canônica)
    for atestado in perfil.atestados:
        if any(sem_acento(termo) in descricao for termo in atestado.termos):
            unidade, fator = normalizar_unidade(atestado.unidade)
            casam.append((atestado.descricao, atestado.quantidade * fator, unidade))
    if not casam:
        return _item(
            "atestados", "verificar", texto_exigido, PERFIL_SEM_ATESTADO_QUE_CASE,
            "casamento por termo é aproximado: confira", exigido,
        )  # fmt: skip

    def texto(itens: list[tuple[str, Decimal, str]]) -> str:
        return "; ".join(f"{d} ({_numero(q)} {u})" for d, q, u in itens)

    if exigido.quantidade is None:
        return _item(
            "atestados", "atende", texto_exigido, texto(casam[:1]),
            "atestado do perfil casa pelo termo", exigido,
        )  # fmt: skip
    mesma_unidade = [c for c in casam if c[2] == exigido.unidade]
    if not mesma_unidade:
        unidades = ", ".join(dict.fromkeys(c[2] for c in casam))
        return _item(
            "atestados", "verificar", texto_exigido, texto(casam),
            "casa pelo termo, mas com unidade diferente (exigido"
            f" {exigido.unidade or 'sem unidade'}, perfil {unidades}): confira",
            exigido,
        )  # fmt: skip
    maior = max(mesma_unidade, key=lambda c: c[1])
    if maior[1] >= exigido.quantidade:
        return _item(
            "atestados", "atende", texto_exigido, texto([maior]),
            "atestado do perfil casa pelo termo, mesma unidade e quantidade suficiente",
            exigido,
        )  # fmt: skip
    unidade = exigido.unidade or ""
    soma = sum((c[1] for c in mesma_unidade), Decimal(0))
    quantos = len(mesma_unidade)
    if soma >= exigido.quantidade:
        return _item(
            "atestados", "verificar", texto_exigido, texto(mesma_unidade),
            f"só com o somatório de {quantos} atestados ({_numero(soma)} {unidade}): confira se o"
            " edital aceita somatório",
            exigido,
        )  # fmt: skip
    falta = exigido.quantidade - soma
    saldo = (
        f"tem {_numero(soma)} {unidade} de {_numero(exigido.quantidade)} {unidade}; faltam"
        f" {_numero(falta)} {unidade}"
    )
    if quantos > 1:
        saldo += f" (soma de {quantos} atestados)"
    return _item(
        "atestados", "verificar", texto_exigido, texto(mesma_unidade),
        f"casa pelo termo, quantidade insuficiente: {saldo}", exigido,
    )  # fmt: skip


def comparar(
    exigencias: Exigencias,
    perfil: Perfil,
    incompleta: bool,
    medidos: frozenset[str] | None = None,
) -> Comparacao:
    """Um item por exigência presente e o veredito, segundo o que foi extraído.

    A ficha de risco e caixa (`riscos`, `prazos_processo`) não entra: é informativa. Campo
    fora de `medidos` (padrão: o registro de config/ia.toml) no máximo dá `verificar`."""
    itens: list[ItemComparacao] = []
    e = exigencias
    if e.capital_social_minimo is not None:
        itens.append(
            _monetario(
                "capital_social_minimo",
                e.capital_social_minimo,
                perfil.capital_social,
                _via_consorcio("capital_social_minimo", e, perfil),
            )
        )
    if e.patrimonio_liquido_minimo is not None:
        itens.append(
            _monetario(
                "patrimonio_liquido_minimo",
                e.patrimonio_liquido_minimo,
                perfil.patrimonio_liquido,
                _via_consorcio("patrimonio_liquido_minimo", e, perfil),
            )
        )
    itens.extend(
        _indice(indice, perfil, e.alternativa_aos_indices) for indice in e.indices_contabeis
    )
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

    if medidos is None:
        medidos = campos_medidos()
    itens = conter(itens, medidos, e.model_dump(mode="json"))
    return Comparacao(veredito=veredito_dos_itens(itens, incompleta), itens=itens)


MOTIVO_NAO_MEDIDO = (
    "campo lido pela IA, ainda sem acerto medido: não elimina sozinho, confira no trecho"
)


def conter(
    itens: list[ItemComparacao], medidos: frozenset[str], exigencias: Mapping[str, Any]
) -> list[ItemComparacao]:
    """Marca `medido` em cada item e tira do `nao_atende` o que não tem acerto medido: no
    máximo `verificar`. O `atende` fica no item, mas não leva a `apto` (`veredito_dos_itens`)."""
    contidos: list[ItemComparacao] = []
    for item in itens:
        if medido(item.campo, medidos, exigencias):
            contidos.append(item.model_copy(update={"medido": True}))
            continue
        mudanca: dict[str, Any] = {"medido": False}
        if item.situacao == "nao_atende":
            mudanca |= {"situacao": "verificar", "motivo": f"{item.motivo} ({MOTIVO_NAO_MEDIDO})"}
        contidos.append(item.model_copy(update=mudanca))
    return contidos


def veredito_dos_itens(itens: list[ItemComparacao], incompleta: bool) -> Veredito:
    """`inapto` com algum `nao_atende`; `apto` só se tudo atende e cada item que pesa (fora os
    informativos) tem acerto medido: campo lido pela IA sem medição nunca leva a `apto`."""
    situacoes = {i.situacao for i in itens}
    if "nao_atende" in situacoes:
        return "inapto"
    if "verificar" in situacoes or incompleta:
        return "verificar"
    if any(not i.medido and i.situacao != "informativo" for i in itens):
        return "verificar"
    return "apto"
