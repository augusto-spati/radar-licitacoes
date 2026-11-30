"""Conferência humana por amostragem dos gabaritos de referência, e a amostra legível das
análises para revisão em PR.

- `cartoes`: cada item de um gabarito (valor + trecho + página + link do PDF) e cada campo
  vazio ("o edital não exige?") vira um cartão com id estável (`id_item`: métrica, página e
  trecho; a correção do valor não muda o id).
- `pagina_html`: página estática, sem rede, para o celular: certo / errado / corrigir em cada
  cartão e um botão que baixa o JSON das respostas.
- `aplicar_respostas`: aplica esse JSON aos gabaritos de `evals/referencia/` e marca o que foi
  conferido por item e por campo (`campos_conferidos`); com todos os campos conferidos, o
  gabarito inteiro fica `conferido`.
"""

import html
import json
import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from importlib import resources
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from radar.analise.evals import (
    CAMPOS_EVAL,
    CATEGORICOS,
    ESCALARES,
    EXTRAS_AUDITADOS,
    PASTA_REFERENCIA,
    Gabarito,
    Proveniencia,
    TextoEval,
    id_item,
    itens_por_metrica,
    ler_texto,
    slug,
    todos_os_itens,
)
from radar.analise.exigencias import (
    DOCUMENTOS,
    INDICES,
    QUALIFICACOES,
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    ItemRisco,
    PrazoProcesso,
    Subcontratacao,
    ValorEvidencia,
)
from radar.analise.normalizacao import sem_acento

_MODELO_HTML: str = (
    resources.files("radar.analise").joinpath("conferencia.html").read_text(encoding="utf-8")
)
VAZIO = "#vazio"
VEREDITOS = ("certo", "errado", "corrigir", "faltou")
# Campos da ficha de risco cuja correção em texto vai para `tipo` (os demais, `descricao`).
_RISCO_COM_TIPO = (
    "penalidade",
    "mobilizacao",
    "exigencia_operacional",
    "criterio_julgamento",
    "modo_disputa",
)
ROTULOS: dict[str, str] = {
    "capital_social_minimo": "Capital social mínimo (R$ ou %)",
    "patrimonio_liquido_minimo": "Patrimônio líquido mínimo (R$ ou %)",
    "garantia_proposta_percentual": "Garantia de proposta (%)",
    "garantia_contratual_percentual": "Garantia contratual (%)",
    "prazo_execucao_dias": "Prazo de execução (dias)",
    "valor_estimado": "Valor estimado (R$)",
    "visita_tecnica": "Visita técnica",
    "consorcio": "Consórcio",
    "me_epp": "ME/EPP",
    "subcontratacao": "Subcontratação",
    "municipio_execucao": "Município de execução",
    "atestados": "Atestado técnico",
    "documentos": "Documento de habilitação",
    "qualificacao_pessoal": "Qualificação do profissional",
    "indices_contabeis": "Índice contábil",
    "riscos.pagamento": "Pagamento",
    "riscos.penalidade": "Penalidade",
    "riscos.mobilizacao": "Mobilização",
    "riscos.exigencia_operacional": "Exigência operacional",
    "riscos.reajuste": "Reajuste",
    "riscos.criterio_julgamento": "Critério de julgamento",
    "riscos.modo_disputa": "Modo de disputa",
    "riscos.bdi_referencia": "BDI de referência (%)",
    "prazos_processo": "Prazo do processo",
    "soma_em_consorcio": "Soma em consórcio",
    "alternativa_aos_indices": "Alternativa aos índices",
    "orcamento_sigiloso": "Orçamento sigiloso",
}


def _num(valor: Decimal | None) -> str:
    if valor is None:
        return "sem número"
    texto = f"{valor:f}"
    return texto.rstrip("0").rstrip(".") if "." in texto else texto


def _descrever(metrica: str, item: Any) -> str:
    if metrica in ESCALARES:
        v: ValorEvidencia = item
        extra = (
            f" ({_num(v.percentual)}% {v.base_percentual or 'do valor'})" if v.percentual else ""
        )
        conflito = " [conflito]" if v.conflito else ""
        return f"{_num(v.numero)}{extra}{conflito}"
    if metrica in (*CATEGORICOS, *EXTRAS_AUDITADOS):
        c: CategoriaEvidencia = item
        teto = ""
        if isinstance(c, Subcontratacao) and c.percentual_maximo is not None:
            teto = f" (até {_num(c.percentual_maximo)}%)"
        return f"{c.valor}{teto}{' [conflito]' if c.conflito else ''}"
    if metrica == "atestados":
        a: Atestado = item
        quantidade = "sem quantidade" if a.quantidade is None else f"{_num(a.quantidade)}"
        return f"{a.descricao}: {quantidade} {a.unidade or ''}".strip()
    if metrica in ("documentos", "qualificacao_pessoal"):
        return str(item.valor)
    if metrica == "indices_contabeis":
        i: IndiceContabil = item
        return f"{i.indice.upper()} {i.operador or '?'} {_num(i.numero)}"
    if metrica.startswith("riscos."):
        r: ItemRisco = item
        partes = [r.tipo, r.descricao]
        if r.numero is not None:
            partes.append(f"{_num(r.numero)} {r.unidade}".strip())
        return " · ".join(p for p in partes if p) or "(sem resumo)"
    if metrica == "prazos_processo":
        p: PrazoProcesso = item
        partes = [p.tipo]
        if p.data:
            partes.append(p.data.strftime("%d/%m/%Y") + (f" {p.hora}" if p.hora else ""))
        if p.dias_antes is not None:
            partes.append(f"{p.dias_antes} dias{' úteis' if p.dias_uteis else ''} antes")
        return " · ".join(partes)
    return str(item)


@dataclass(frozen=True)
class Cartao:
    edital: str
    metrica: str
    id: str
    valor: str
    trecho: str
    pagina: int | None
    pdf: str | None
    pagina_pdf: int | None
    vazio: bool = False
    # O que a auditoria disse do item ("Dúvida do auditor: ...", "Corrigido pela auditoria").
    nota: str = ""

    def para_json(self) -> dict[str, object]:
        return {
            "edital": self.edital,
            "metrica": self.metrica,
            "rotulo": ROTULOS.get(self.metrica, self.metrica),
            "id": self.id,
            "valor": self.valor,
            "trecho": self.trecho,
            "pagina": self.pagina,
            "pdf": self.pdf,
            "pagina_pdf": self.pagina_pdf,
            "vazio": self.vazio,
            "nota": self.nota,
        }


def pdf_da_pagina(texto: TextoEval | None, pagina: int) -> tuple[str | None, int | None]:
    """O documento (url) e a página dentro dele, pela `pagina_inicial` do texto do eval."""
    if texto is None:
        return None, None
    for d in texto.documentos:
        inicio, total = d.get("pagina_inicial"), d.get("paginas")
        if isinstance(inicio, int) and isinstance(total, int) and inicio <= pagina < inicio + total:
            return str(d.get("url") or "") or None, pagina - inicio + 1
    if len(texto.documentos) == 1:  # texto antigo, sem `pagina_inicial`: o único documento
        url = texto.documentos[0].get("url")
        return (str(url) if url else None), (pagina if "paginas" in texto.documentos[0] else None)
    return None, None


def cartoes(gabarito: Gabarito, texto: TextoEval | None) -> list[Cartao]:
    """Um cartão por item e um por métrica vazia (das métricas que o gabarito anota)."""
    saida: list[Cartao] = []
    com_item: set[str] = set()
    for metrica, _, item in todos_os_itens(gabarito.exigencias):
        if metrica not in gabarito.cobertos() and metrica not in EXTRAS_AUDITADOS:
            continue
        com_item.add(metrica)
        url, pagina_pdf = pdf_da_pagina(texto, item.pagina)
        ident = id_item(metrica, item.trecho, item.pagina)
        saida.append(
            Cartao(
                edital=gabarito.edital,
                metrica=metrica,
                id=ident,
                valor=_descrever(metrica, item),
                trecho=item.trecho,
                pagina=item.pagina,
                pdf=url,
                pagina_pdf=pagina_pdf,
                nota=_nota(gabarito.auditoria.get(ident)),
            )
        )
    for metrica in gabarito.cobertos():
        if metrica not in com_item:
            primeiro = texto.documentos[0].get("url") if texto and texto.documentos else None
            saida.append(
                Cartao(
                    edital=gabarito.edital,
                    metrica=metrica,
                    id=f"{metrica}{VAZIO}",
                    valor="(vazio: o edital não exige?)",
                    trecho="",
                    pagina=None,
                    pdf=str(primeiro) if primeiro else None,
                    pagina_pdf=None,
                    vazio=True,
                )
            )
    return saida


_NOTAS = {
    "duvida": "Dúvida do auditor",
    "corrige": "Corrigido pela auditoria",
    "acrescenta": "Acrescentado pela auditoria",
}


def _nota(proveniencia: Proveniencia | None) -> str:
    if proveniencia is None or proveniencia.veredito not in _NOTAS:
        return ""
    return f"{_NOTAS[proveniencia.veredito]}: {proveniencia.motivo}".strip()


# Campos que decidem a participação (a amostra da auditoria para o humano sai deles).
DECISIVOS = (
    "atestados",
    "capital_social_minimo",
    "patrimonio_liquido_minimo",
    "indices_contabeis",
    "garantia_proposta_percentual",
    "garantia_contratual_percentual",
    "visita_tecnica",
    "consorcio",
    "me_epp",
    "subcontratacao",
    "documentos",
    "qualificacao_pessoal",
)


def cartoes_da_auditoria(raiz: Path, n: int, semente: int) -> list[Cartao]:
    """Todo item em dúvida e uma amostra de `n` itens corrigidos ou acrescentados pela
    auditoria nos campos que decidem a participação."""
    duvidas: list[Cartao] = []
    revisados: list[Cartao] = []
    for _, gabarito in ler_referencias(raiz):
        if gabarito.fora_da_metrica:
            continue
        try:
            texto: TextoEval | None = ler_texto(raiz, gabarito.edital)
        except FileNotFoundError:
            texto = None
        for cartao in cartoes(gabarito, texto):
            proveniencia = gabarito.auditoria.get(cartao.id)
            if proveniencia is None or cartao.id in gabarito.itens_conferidos:
                continue
            if proveniencia.veredito == "duvida":
                duvidas.append(cartao)
            elif proveniencia.veredito in ("corrige", "acrescenta") and cartao.metrica in DECISIVOS:
                revisados.append(cartao)
    return duvidas + amostrar(revisados, n, semente)


def amostrar(todos: list[Cartao], n: int | None, semente: int) -> list[Cartao]:
    """Amostra estratificada por métrica (rodízio entre as métricas, ordem sorteada)."""
    if n is None or n >= len(todos):
        return list(todos)
    sorteio = random.Random(semente)
    por_metrica: dict[str, list[Cartao]] = {}
    for cartao in todos:
        por_metrica.setdefault(cartao.metrica, []).append(cartao)
    for lista in por_metrica.values():
        sorteio.shuffle(lista)
    ordem = list(por_metrica)
    sorteio.shuffle(ordem)
    escolhidos: list[Cartao] = []
    while len(escolhidos) < n:
        for metrica in ordem:
            if por_metrica[metrica] and len(escolhidos) < n:
                escolhidos.append(por_metrica[metrica].pop())
    return sorted(escolhidos, key=lambda c: (c.edital, _ordem(c.metrica)))


def _ordem(metrica: str) -> int:
    return CAMPOS_EVAL.index(metrica) if metrica in CAMPOS_EVAL else len(CAMPOS_EVAL)


def ler_referencias(raiz: Path, editais: list[str] | None = None) -> list[tuple[Path, Gabarito]]:
    pares = []
    for caminho in sorted((raiz / PASTA_REFERENCIA).glob("*.json")):
        gabarito = Gabarito.model_validate_json(caminho.read_text(encoding="utf-8"))
        if editais is None or gabarito.edital in editais:
            pares.append((caminho, gabarito))
    return pares


def cartoes_do_lote(
    raiz: Path,
    editais: list[str] | None,
    n: int | None,
    semente: int,
    incluir_conferidos: bool = False,
) -> list[Cartao]:
    todos: list[Cartao] = []
    for _, gabarito in ler_referencias(raiz, editais):
        try:
            texto: TextoEval | None = ler_texto(raiz, gabarito.edital)
        except FileNotFoundError:
            texto = None
        ja = set(gabarito.itens_conferidos)
        todos += [c for c in cartoes(gabarito, texto) if incluir_conferidos or c.id not in ja]
    return amostrar(todos, n, semente)


def _json_no_html(dados: object) -> str:
    """JSON seguro dentro de <script>: sem `</` nem `<!--` literais."""
    texto = json.dumps(dados, ensure_ascii=False)
    return texto.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def pagina_html(lote: str, lista: list[Cartao], gerado_em: date) -> str:
    dados = {
        "lote": lote,
        "gerado_em": gerado_em.isoformat(),
        "cartoes": [c.para_json() for c in lista],
    }
    return (
        _MODELO_HTML.replace("__TITULO__", html.escape(f"Conferência {lote}"))
        .replace("__LOTE__", html.escape(lote))
        .replace("__DADOS__", _json_no_html(dados))
    )


# --- Aplicar as respostas ------------------------------------------------------------------


class Resposta(BaseModel):
    edital: str
    metrica: str
    id: str
    veredito: str
    valor: str = ""


class Respostas(BaseModel):
    lote: str = ""
    conferido_por: str = ""
    respostas: list[Resposta]


@dataclass
class ResultadoAplicacao:
    aplicadas: int = 0
    erros: list[str] = field(default_factory=list)
    arquivos: list[str] = field(default_factory=list)
    completos: list[str] = field(default_factory=list)


_NUMERO = re.compile(r"-?\d[\d.,]*")


def _decimal(texto: str) -> Decimal:
    """ "1.234,56", "1234.56", "5%", "R$ 250.000,00" → Decimal."""
    casamento = _NUMERO.search(texto)
    if casamento is None:
        raise ValueError(f"sem número em {texto!r}")
    bruto = casamento.group(0).rstrip(".,")
    if "," in bruto:
        bruto = bruto.replace(".", "").replace(",", ".")
    elif bruto.count(".") > 1 or re.fullmatch(r"\d{1,3}(\.\d{3})+", bruto):
        bruto = bruto.replace(".", "")
    try:
        return Decimal(bruto)
    except InvalidOperation as erro:
        raise ValueError(f"número inválido: {texto!r}") from erro


def _data(texto: str) -> date | None:
    casamento = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", texto)
    if casamento is None:
        return None
    dia, mes, ano = (int(g) for g in casamento.groups())
    return date(ano, mes, dia)


def _corrigido(metrica: str, item: Any, valor: str) -> Any:
    """O item com o valor corrigido (texto da página); ValueError se não dá para ler."""
    valor = valor.strip()
    if not valor:
        raise ValueError("correção vazia")
    if metrica in ESCALARES:
        return item.model_copy(update={"numero": _decimal(valor), "numero_sem_lastro": False})
    if metrica in (*CATEGORICOS, *EXTRAS_AUDITADOS):
        return item.model_copy(update={"valor": valor, "conflito": False, "duvida": False})
    if metrica == "atestados":
        if sem_acento(valor).startswith("sem quantidade"):
            return item.model_copy(update={"quantidade": None, "quantidade_sem_lastro": False})
        quantidade = _decimal(valor)
        unidade = _NUMERO.sub("", valor, count=1).strip() or item.unidade
        return item.model_copy(
            update={"quantidade": quantidade, "unidade": unidade, "quantidade_sem_lastro": False}
        )
    if metrica == "documentos":
        if valor not in DOCUMENTOS:
            raise ValueError(f"documento fora da lista: {valor}")
        return item.model_copy(update={"valor": valor})
    if metrica == "qualificacao_pessoal":
        if valor not in QUALIFICACOES:
            raise ValueError(f"qualificação fora da lista: {valor}")
        return item.model_copy(update={"valor": valor})
    if metrica == "indices_contabeis":
        casamento = re.match(r"\s*(lg|lc|sg|eg)?\s*(>=|<=|>|<)?", sem_acento(valor))
        indice, operador = casamento.groups() if casamento else (None, None)
        if indice is not None and indice not in INDICES:
            raise ValueError(f"índice desconhecido: {indice}")
        resto = valor[casamento.end() :] if casamento else valor
        return item.model_copy(
            update={
                "indice": indice or item.indice,
                "operador": operador or item.operador,
                "numero": _decimal(resto),
                "numero_sem_lastro": False,
            }
        )
    if metrica.startswith("riscos."):
        try:
            return item.model_copy(update={"numero": _decimal(valor), "numero_sem_lastro": False})
        except ValueError:
            chave = "tipo" if item.campo in _RISCO_COM_TIPO else "descricao"
            return item.model_copy(update={chave: valor})
    if metrica == "prazos_processo":
        data = _data(valor)
        if data is not None:
            return item.model_copy(update={"data": data})
        return item.model_copy(update={"dias_antes": int(_decimal(valor))})
    raise ValueError(f"métrica desconhecida: {metrica}")


def _trocar(exigencias: Exigencias, metrica: str, indice: int, novo: Any | None) -> Exigencias:
    """Troca (ou remove, com `novo` None) o item `indice` da métrica."""
    if indice < 0:
        return exigencias.model_copy(update={metrica: novo})
    atributo = metrica.split(".")[0]
    lista = list(getattr(exigencias, atributo))
    if novo is None:
        del lista[indice]
    else:
        lista[indice] = novo
    return exigencias.model_copy(update={atributo: lista})


def _localizar(exigencias: Exigencias, metrica: str, id_: str) -> tuple[int, Any] | None:
    for m, indice, item in todos_os_itens(exigencias):
        if m == metrica and id_item(m, item.trecho, item.pagina) == id_:
            return indice, item
    return None


def campos_conferidos(gabarito: Gabarito) -> list[str]:
    """As métricas com todos os itens conferidos (ou, vazias, com a ausência confirmada)."""
    vistos = set(gabarito.itens_conferidos)
    ids: dict[str, list[str]] = {}
    for m, _, item in itens_por_metrica(gabarito.exigencias):
        ids.setdefault(m, []).append(id_item(m, item.trecho, item.pagina))
    saida = []
    for metrica in gabarito.cobertos():
        lista = ids.get(metrica, [])
        if (lista and all(i in vistos for i in lista)) or (
            not lista and f"{metrica}{VAZIO}" in vistos
        ):
            saida.append(metrica)
    return saida


def aplicar_ao_gabarito(
    gabarito: Gabarito, respostas: list[Resposta], quem: str, hoje: date
) -> tuple[Gabarito, int, list[str]]:
    """Aplica as respostas de um edital; devolve o gabarito novo, quantas e os erros."""
    exigencias = gabarito.exigencias
    vistos = list(gabarito.itens_conferidos)
    auditoria = dict(gabarito.auditoria)
    notas: list[str] = []
    erros: list[str] = []
    aplicadas = 0
    for r in respostas:
        rotulo = f"{gabarito.edital} {r.metrica} {r.id}"
        if r.veredito not in VEREDITOS:
            erros.append(f"{rotulo}: veredito desconhecido {r.veredito!r}")
            continue
        if r.id.endswith(VAZIO):
            if r.veredito == "certo":
                vistos.append(r.id)
            elif r.veredito == "faltou":
                vistos = [v for v in vistos if v != r.id]
                notas.append(f"FALTA {r.metrica}: {r.valor.strip() or '(sem nota)'}")
            else:
                erros.append(f"{rotulo}: campo vazio aceita só certo ou faltou")
                continue
            aplicadas += 1
            continue
        achado = _localizar(exigencias, r.metrica, r.id)
        if achado is None:
            erros.append(f"{rotulo}: item não encontrado (gabarito mudou depois da página?)")
            continue
        indice, item = achado
        anterior = auditoria.pop(r.id, None)
        if r.veredito == "certo":
            vistos.append(r.id)
            if anterior is not None:
                auditoria[r.id] = Proveniencia(
                    fonte="humano", veredito="confirma", motivo=f"antes: {anterior.veredito}"
                )
        elif r.veredito == "errado":
            exigencias = _trocar(exigencias, r.metrica, indice, None)
            notas.append(f"REMOVIDO {r.metrica}: {_descrever(r.metrica, item)}")
        elif r.veredito == "corrigir":
            try:
                novo = _corrigido(r.metrica, item, r.valor)
            except ValueError as erro:
                erros.append(f"{rotulo}: {erro}")
                continue
            exigencias = _trocar(exigencias, r.metrica, indice, novo)
            vistos.append(r.id)
            auditoria[r.id] = Proveniencia(fonte="humano", veredito="corrige", motivo=r.valor)
            notas.append(
                f"CORRIGIDO {r.metrica}: {_descrever(r.metrica, item)} → "
                f"{_descrever(r.metrica, novo)}"
            )
        else:
            if anterior is not None:
                auditoria[r.id] = anterior
            erros.append(f"{rotulo}: 'faltou' só vale para campo vazio")
            continue
        aplicadas += 1
    novo_gabarito = gabarito.model_copy(
        update={
            "exigencias": exigencias,
            "itens_conferidos": sorted(set(vistos)),
            "auditoria": auditoria,
            "observacoes": gabarito.observacoes
            + "".join(f" [{hoje.isoformat()} {quem}] {n}." for n in notas),
        }
    )
    conferidos = campos_conferidos(novo_gabarito)
    completo = set(conferidos) >= set(novo_gabarito.cobertos())
    novo_gabarito = novo_gabarito.model_copy(
        update={
            "campos_conferidos": conferidos,
            "conferido": completo,
            "conferido_por": quem if completo else gabarito.conferido_por,
            "conferido_em": hoje if completo else gabarito.conferido_em,
        }
    )
    return novo_gabarito, aplicadas, erros


def aplicar_respostas(
    raiz: Path,
    respostas: Respostas,
    hoje: date,
    escrever: Callable[[Path, Gabarito], None],
    quem: str = "",
) -> ResultadoAplicacao:
    """Aplica o JSON da página aos gabaritos de `evals/referencia/`. Nunca toca nos feitos à
    mão (`evals/gabarito/`): esses se corrigem no arquivo, como diz o evals/README.md."""
    resultado = ResultadoAplicacao()
    quem = quem or respostas.conferido_por
    if not quem.strip():
        resultado.erros.append("falta quem conferiu (conferido_por na página ou --por)")
        return resultado
    por_edital: dict[str, list[Resposta]] = {}
    for r in respostas.respostas:
        por_edital.setdefault(r.edital, []).append(r)
    for edital, lista in sorted(por_edital.items()):
        caminho = raiz / PASTA_REFERENCIA / f"{slug(edital)}.json"
        if not caminho.is_file():
            resultado.erros.append(f"{edital}: sem gabarito de referência")
            continue
        gabarito = Gabarito.model_validate_json(caminho.read_text(encoding="utf-8"))
        novo, aplicadas, erros = aplicar_ao_gabarito(gabarito, lista, quem.strip(), hoje)
        resultado.erros += erros
        if aplicadas:
            escrever(caminho, novo)
            resultado.aplicadas += aplicadas
            resultado.arquivos.append(caminho.name)
            if novo.conferido:
                resultado.completos.append(edital)
    return resultado


# --- Amostra legível para revisão em PR ------------------------------------------------------


@dataclass(frozen=True)
class AnaliseAmostra:
    id_publico: str
    modelo: str
    veredito: str
    incompleta: bool
    criada_em: str
    custo_usd: Decimal | None
    exigencias: Exigencias


def _celula(texto: str, limite: int = 160) -> str:
    plano = " ".join(texto.split()).replace("|", "\\|")
    return plano if len(plano) <= limite else plano[: limite - 1] + "…"


def amostra_para_markdown(analises: list[AnaliseAmostra], titulo: str) -> str:
    linhas = [
        f"# {titulo}",
        "",
        f"{len(analises)} editais. Para cada um, os valores que a extração gravou, com o trecho "
        "e a página do texto juntado. Revise campo a campo; o que estiver errado vira caso em "
        "evals/casos ou correção do gabarito.",
    ]
    for a in analises:
        custo = "" if a.custo_usd is None else f", US$ {a.custo_usd:.4f}"
        incompleta = ", INCOMPLETA" if a.incompleta else ""
        linhas += [
            "",
            f"## {a.id_publico}",
            "",
            f"{a.modelo}, {a.criada_em}, veredito **{a.veredito}**{incompleta}{custo}",
            "",
            "| campo | valor | trecho | pág. |",
            "|---|---|---|---:|",
        ]
        com_valor: set[str] = set()
        for metrica, _, item in sorted(
            itens_por_metrica(a.exigencias), key=lambda t: CAMPOS_EVAL.index(t[0])
        ):
            com_valor.add(metrica)
            linhas.append(
                f"| {ROTULOS.get(metrica, metrica)} | {_celula(_descrever(metrica, item), 80)} "
                f"| {_celula(item.trecho)} | {item.pagina} |"
            )
        vazios = [ROTULOS.get(m, m) for m in CAMPOS_EVAL if m not in com_valor]
        if vazios:
            linhas += ["", f"Sem valor: {', '.join(vazios)}."]
    return "\n".join(linhas) + "\n"


def metricas_presentes(exigencias: Exigencias) -> frozenset[str]:
    """As métricas (CAMPOS_EVAL) com algum valor nas exigências."""
    return frozenset(m for m, _, _ in itens_por_metrica(exigencias))
