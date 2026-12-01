"""Auditoria independente dos gabaritos de referência (`radar avaliar auditar`).

Um JSON por edital (`<slug>.json`): `itens` com o veredito de cada item do gabarito, na ordem
dos campos de `Exigencias` (`indice` null nos escalares), e `faltantes` no formato do gabarito.

- `confirma`: o item fica e é marcado como auditado.
- `corrige`: a correção substitui o item (campos que ela não traz ficam como estavam).
- `remove`: o item sai; fica registrado nas observações.
- `duvida`: o item fica como o modelo gravou, marcado `duvida` com o motivo (e a correção que o
  auditor sugeriu, se houver): sai da métrica até a decisão humana.
- `faltantes`: entram no fim da lista (ou no escalar vazio; escalar já preenchido não é
  trocado e vira aviso).

Correção e faltante seguem a convenção do pipeline, senão a métrica fica injusta: a quantidade
de atestado vai para a unidade canônica (`normalizar_unidade`: metro vira km), o `tipo` da
penalidade sai do trecho como no pipeline (rescisão, multa ou outra), e o índice de reajuste
fica na `descricao` (o `tipo` do reajuste é a data-base). Cada ajuste vira nota no relatório.
"""

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, get_args

from pydantic import BaseModel, TypeAdapter

from radar.analise.evals import (
    Gabarito,
    Proveniencia,
    itens_com_id,
)
from radar.analise.exigencias import Exigencias
from radar.analise.normalizacao import (
    TIPOS_DE_MOBILIZACAO,
    TIPOS_OPERACIONAIS,
    normalizar_unidade,
    sem_acento,
)

ORIGEM_AUDITADA = "referencia:sonnet-4-6+auditoria:opus"
VEREDITOS = ("confirma", "corrige", "remove", "duvida")
_DATAS_BASE = {"orcamento": "orcament", "proposta": "proposta", "assinatura": "assinatura"}
_TIPOS = {"mobilizacao": TIPOS_DE_MOBILIZACAO, "exigencia_operacional": TIPOS_OPERACIONAIS}


class ItemAuditado(BaseModel):
    campo: str
    indice: int | None = None
    veredito: str
    motivo: str = ""
    correcao: dict[str, Any] | None = None
    pagina_verificada: int | None = None


class Faltante(BaseModel):
    campo: str
    item: dict[str, Any]
    motivo: str = ""


class AuditoriaEdital(BaseModel):
    edital: str
    itens: list[ItemAuditado]
    faltantes: list[Faltante] = []
    observacoes: str = ""


@dataclass
class ResultadoAuditoria:
    edital: str
    vereditos: Counter[str] = field(default_factory=Counter)
    # (campo, veredito) → quantos; faltantes como veredito "acrescenta".
    por_campo: Counter[tuple[str, str]] = field(default_factory=Counter)
    convencao: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    duvidas: list[dict[str, str]] = field(default_factory=list)


def _metrica(campo: str, item: Any) -> str:
    return f"riscos.{item.campo}" if campo == "riscos" else campo


def _tipo_do_campo(campo: str) -> Any:
    anotacao = Exigencias.model_fields[campo].annotation
    argumentos = [a for a in get_args(anotacao) if a is not type(None)]
    return argumentos[0] if argumentos else anotacao


def _validar(campo: str, dados: dict[str, Any]) -> Any:
    """O item no tipo do campo (o do elemento, nos campos-lista)."""
    tipo = _tipo_do_campo(campo)
    if getattr(tipo, "__origin__", None) is list:
        tipo = get_args(tipo)[0]
    return TypeAdapter(tipo).validate_python(dados)


def _tipo_da_penalidade(trecho: str, unidade: str = "") -> str:
    """A regra de `normalizacao` (PR #85): percentual é multa; sem ele, a palavra do trecho."""
    if "%" in unidade or sem_acento(unidade).startswith("percent"):
        return "multa"
    plano = sem_acento(" ".join(trecho.split()))
    return "rescisao" if "rescis" in plano else "multa" if "multa" in plano else "outra"


def _convencao(campo: str, item: Any, notas: list[str], rotulo: str) -> Any:
    """O item na convenção do pipeline (ver o docstring do módulo)."""
    if campo == "atestados" and item.unidade:
        unidade, fator = normalizar_unidade(item.unidade)
        if unidade != item.unidade or fator != 1:
            quantidade = None if item.quantidade is None else item.quantidade * fator
            notas.append(
                f"{rotulo}: atestado {item.quantidade} {item.unidade} → {quantidade} {unidade} "
                "(unidade canônica do pipeline)"
            )
            item = item.model_copy(update={"quantidade": quantidade, "unidade": unidade})
    if campo != "riscos":
        return item
    if item.campo == "penalidade":
        tipo = _tipo_da_penalidade(item.trecho, item.unidade or "")
        if tipo != item.tipo:
            notas.append(
                f"{rotulo}: penalidade tipo {item.tipo!r} → {tipo!r} (o pipeline tira o tipo das "
                "palavras do trecho)"
            )
            item = item.model_copy(update={"tipo": tipo})
    elif item.campo == "reajuste" and item.tipo not in ("", *_DATAS_BASE):
        plano = sem_acento(item.trecho)
        bases = [nome for nome, raiz in _DATAS_BASE.items() if raiz in plano]
        tipo = bases[0] if len(bases) == 1 else ""
        # Como no pipeline: a descricao é o nome do índice como o trecho escreve (até 40
        # caracteres); a explicação longa do auditor não é comparável.
        nome = " ".join(item.tipo.split())
        no_trecho = sem_acento(nome) in sem_acento(" ".join(item.trecho.split()))
        descricao = nome if len(nome) <= 40 and no_trecho else ""
        notas.append(
            f"{rotulo}: reajuste tipo {item.tipo!r} → descricao {descricao!r}, tipo {tipo!r} (o "
            "índice fica na descricao; o tipo é a data-base)"
        )
        item = item.model_copy(update={"tipo": tipo, "descricao": descricao})
    elif item.campo in _TIPOS and item.tipo not in _TIPOS[item.campo]:
        notas.append(f"{rotulo}: {item.campo} tipo fora do vocabulário: {item.tipo!r}")
    return item


def _resumo(item: Any) -> str:
    for chave in ("valor", "descricao", "tipo"):
        valor = getattr(item, chave, None)
        if valor:
            numero = getattr(item, "numero", None) or getattr(item, "quantidade", None)
            return f"{valor}" + (f" ({numero})" if numero is not None else "")
    numero = getattr(item, "numero", None)
    return "" if numero is None else str(numero)


def _lista(exigencias: Exigencias, campo: str) -> list[Any] | None:
    valor = getattr(exigencias, campo)
    return list(valor) if isinstance(valor, list) else None


def aplicar_auditoria(
    gabarito: Gabarito, auditoria: AuditoriaEdital
) -> tuple[Gabarito, ResultadoAuditoria]:
    """Aplica a auditoria de um edital (ver o docstring do módulo). ValueError se os itens da
    auditoria não fecham com os do gabarito (auditoria de outra versão dele)."""
    r = ResultadoAuditoria(edital=gabarito.edital)
    exigencias = gabarito.exigencias
    vistos: Counter[str] = Counter(a.campo for a in auditoria.itens)
    esperados: Counter[str] = Counter()
    for campo, valor in exigencias:
        if isinstance(valor, list):
            esperados[campo] += len(valor)
        elif valor is not None:
            esperados[campo] += 1
    if +vistos != +esperados:
        diferenca = {c: (esperados[c], vistos[c]) for c in set(vistos) | set(esperados)
                     if vistos[c] != esperados[c]}  # fmt: skip
        raise ValueError(f"{gabarito.edital}: auditoria não fecha com o gabarito {diferenca}")
    # Proveniência por objeto (o id depende da posição, que muda): vira id no fim.
    por_objeto: dict[int, Proveniencia] = {}
    for _, _, item, ident in itens_com_id(exigencias):
        if ident in gabarito.auditoria:
            por_objeto[id(item)] = gabarito.auditoria[ident]
    removidos: list[str] = []
    novos: dict[str, Any] = {}
    listas: dict[str, list[Any]] = {}
    for a in auditoria.itens:
        if a.veredito not in VEREDITOS:
            raise ValueError(f"{gabarito.edital}: veredito desconhecido {a.veredito!r}")
        original = getattr(exigencias, a.campo)
        item = original if a.indice is None else original[a.indice]
        rotulo = f"{gabarito.edital} {a.campo}[{a.indice}]"
        metrica = _metrica(a.campo, item)
        r.vereditos[a.veredito] += 1
        r.por_campo[(metrica, a.veredito)] += 1
        final: Any = item
        if a.veredito == "remove":
            removidos.append(f"{metrica}: {_resumo(item)} ({a.motivo})")
            final = None
        elif a.veredito == "corrige":
            if not a.correcao:
                raise ValueError(f"{rotulo}: corrige sem correção")
            dados = {**item.model_dump(mode="json"), **a.correcao}
            final = _convencao(a.campo, _validar(a.campo, dados), r.convencao, rotulo)
            por_objeto[id(final)] = Proveniencia(
                fonte="auditoria",
                veredito="corrige",
                motivo=f"{a.motivo} (antes: {_resumo(item)})",
            )
        else:
            motivo = a.motivo
            if a.veredito == "duvida":
                if a.correcao:
                    sugerido = _validar(a.campo, {**item.model_dump(mode="json"), **a.correcao})
                    motivo += f" Sugestão do auditor: {_resumo(sugerido)}."
                r.duvidas.append(
                    {
                        "edital": gabarito.edital,
                        "campo": metrica,
                        "valor": _resumo(item),
                        "trecho": item.trecho,
                        "pagina": str(item.pagina),
                        "motivo": motivo,
                    }
                )
            por_objeto[id(item)] = Proveniencia(
                fonte="auditoria", veredito=a.veredito, motivo=motivo
            )
        if a.indice is None:
            novos[a.campo] = final
        else:
            listas.setdefault(a.campo, [None] * len(original))[a.indice] = final
    for f in auditoria.faltantes:
        rotulo = f"{gabarito.edital} faltante {f.campo}"
        try:
            item = _convencao(f.campo, _validar(f.campo, f.item), r.convencao, rotulo)
        except ValueError as erro:
            r.avisos.append(f"{rotulo}: não aplicado, formato inválido ({erro})")
            continue
        metrica = _metrica(f.campo, item)
        if _lista(exigencias, f.campo) is not None:
            base = listas.get(f.campo, list(getattr(exigencias, f.campo)))
            listas[f.campo] = [*base, item]
        else:
            atual = novos.get(f.campo, getattr(exigencias, f.campo))
            if atual is not None:
                r.avisos.append(
                    f"{rotulo}: não aplicado, o campo já tem {_resumo(atual)!r} e é um só "
                    f"(faltou: {_resumo(item)!r}, p. {item.pagina})"
                )
                continue
            novos[f.campo] = item
        r.vereditos["acrescenta"] += 1
        r.por_campo[(metrica, "acrescenta")] += 1
        por_objeto[id(item)] = Proveniencia(
            fonte="auditoria", veredito="acrescenta", motivo=f.motivo
        )
    atualizar: dict[str, Any] = dict(novos)
    for campo, itens in listas.items():
        atualizar[campo] = [i for i in itens if i is not None]
    nova = exigencias.model_copy(update=atualizar)
    proveniencia = {
        ident: por_objeto[id(item)]
        for _, _, item, ident in itens_com_id(nova)
        if id(item) in por_objeto
    }
    contagem = ", ".join(f"{n} {v}" for v, n in sorted(r.vereditos.items()))
    partes = [
        gabarito.observacoes,
        f"Auditoria independente (Opus): {contagem}.",
        *(f"Removido pela auditoria: {t}." for t in removidos),
        *(f"Auditoria, não aplicado: {t}." for t in r.avisos),
    ]
    if auditoria.observacoes:
        partes.append(f"Nota do auditor: {auditoria.observacoes}")
    return (
        gabarito.model_copy(
            update={
                "exigencias": nova,
                "origem": ORIGEM_AUDITADA,
                "auditoria": proveniencia,
                "observacoes": " ".join(p for p in partes if p),
            }
        ),
        r,
    )


def fora_da_metrica(gabarito: Gabarito, motivo: str) -> Gabarito:
    return gabarito.model_copy(update={"fora_da_metrica": motivo})


def total_decimal(valor: Decimal | None) -> str:
    return "" if valor is None else f"{valor:f}"


def relatorio_auditoria(resultados: list[ResultadoAuditoria], fora: dict[str, str]) -> str:
    """Totais por veredito e por campo, ajustes de convenção, avisos e as dúvidas."""
    total: Counter[str] = Counter()
    por_campo: Counter[tuple[str, str]] = Counter()
    for r in resultados:
        total.update(r.vereditos)
        por_campo.update(r.por_campo)
    colunas = ("confirma", "corrige", "remove", "duvida", "acrescenta")
    linhas = [
        f"## Totais ({len(resultados)} editais)",
        "",
        "| " + " | ".join(colunas) + " |",
        "|" + "---:|" * len(colunas),
        "| " + " | ".join(str(total[c]) for c in colunas) + " |",
        "",
        "## Por campo",
        "",
        "| campo | " + " | ".join(colunas) + " |",
        "|---|" + "---:|" * len(colunas),
    ]
    for campo in sorted({c for c, _ in por_campo}):
        linhas.append(
            f"| {campo} | " + " | ".join(str(por_campo[(campo, v)]) for v in colunas) + " |"
        )
    convencao = [n for r in resultados for n in r.convencao]
    avisos = [n for r in resultados for n in r.avisos]
    duvidas = [d for r in resultados for d in r.duvidas]
    linhas += ["", f"## Ajustes à convenção do pipeline ({len(convencao)})", ""]
    linhas += [f"- {n}" for n in convencao] or ["- nenhum"]
    linhas += ["", f"## Faltantes não aplicados ({len(avisos)})", ""]
    linhas += [f"- {n}" for n in avisos] or ["- nenhum"]
    linhas += ["", "## Fora da métrica", ""]
    linhas += [f"- {e}: {m}" for e, m in sorted(fora.items())] or ["- nenhum"]
    linhas += ["", f"## Itens em dúvida, para decisão humana ({len(duvidas)})", ""]
    for d in duvidas:
        trecho = " ".join(d["trecho"].split())
        trecho = trecho if len(trecho) <= 180 else trecho[:179] + "…"
        linhas.append(
            f"- **{d['edital']}**, {d['campo']} = {d['valor']!r} (p. {d['pagina']}): "
            f"“{trecho}”. Pergunta: {d['motivo']}"
        )
    return "\n".join(linhas) + "\n"
