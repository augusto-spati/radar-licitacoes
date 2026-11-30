"""O que mudou no edital: diferenças entre o gravado e o que a coleta trouxe.

O upsert da coleta sobrescreve o edital. Antes dele, `ler_anteriores` trava e lê as linhas que
já existem; depois, `diferencas` e `documentos_novos` comparam o antigo com o novo e
`gravar_mudancas` grava uma linha de `edital_mudanca` por diferença, atualiza `edital.mudou_em`,
põe um evento `edital_mudou` na outbox (um por edital) e marca a análise como desatualizada
quando os documentos podem ter mudado. Tudo na transação de quem chama: reprocessar a mesma
mensagem compara o edital com ele mesmo e não grava nada.

A primeira vez que um edital é visto não gera mudança (não há antigo). Edital com `anexos` nulo
(PNCP, ou gravado antes da 0022) não gera documento novo: a lista só passa a ser comparada
depois de guardada uma vez.
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import column, insert, select, table, tuple_, update
from sqlalchemy.orm import Session

from radar.comum import enfileirar
from radar.editais.modelos import CampoMudanca, Edital, EditalMudanca, OrigemMudanca

type Chave = tuple[str, str]

# Campo da mudança → coluna do edital. A situação comparada é a original (o texto da fonte):
# "Suspensa", "Impugnação", "Republicada" dizem mais que a normalizada.
CAMPOS_COMPARADOS: dict[CampoMudanca, str] = {
    "data_encerramento_proposta": "data_encerramento_proposta",
    "data_abertura_proposta": "data_abertura_proposta",
    "situacao": "situacao_original",
    "valor_estimado": "valor_estimado",
    "objeto": "objeto",
    "modalidade": "modalidade_nome",
}
_COLUNAS_LIDAS = sorted({*CAMPOS_COMPARADOS.values(), "anexos"})

# `editais` não importa `analise`: a marca vai pelo nome da tabela e das colunas.
_ANALISE = table(
    "analise_edital", column("fonte"), column("id_na_fonte"), column("desatualizada_em")
)

# Ordem importa: o primeiro que casar vence ("resposta ao pedido de impugnação" é resposta).
_TIPOS_DOCUMENTO: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("resposta", re.compile(r"\bresposta|\besclarecimento|\bimpugnac|\bquestionamento|\brecurso")),
    ("errata", re.compile(r"\berrata")),
    ("retificacao", re.compile(r"\bretifica")),
    ("adendo", re.compile(r"\badendo|\baditamento|\bcomunicado|\baviso de alteracao")),
    ("republicacao", re.compile(r"\brepublica|\bnova publicacao|\bnovo edital")),
)


@dataclass(frozen=True)
class Diferenca:
    campo: CampoMudanca
    valor_anterior: str | None
    valor_novo: str | None
    tipo_documento: str | None = None


@dataclass(frozen=True)
class MudancaLida:
    momento: datetime
    campo: CampoMudanca
    valor_anterior: str | None
    valor_novo: str | None
    tipo_documento: str | None
    origem: OrigemMudanca


def _sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).lower()


def tipo_documento(nome: str) -> str | None:
    """A classe do anexo pelo nome: resposta, errata, retificacao, adendo, republicacao."""
    simples = _sem_acento(nome)
    for tipo, padrao in _TIPOS_DOCUMENTO:
        if padrao.search(simples):
            return tipo
    return None


def _texto(valor: object) -> str | None:
    """Forma canônica do valor gravado em `edital_mudanca`."""
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return format(valor.normalize(), "f")
    if isinstance(valor, str):
        return " ".join(valor.split())
    return str(valor)


def _igual(antes: object, depois: object) -> bool:
    if isinstance(antes, str) and isinstance(depois, str):
        return " ".join(antes.split()) == " ".join(depois.split())
    if isinstance(antes, Decimal) or isinstance(depois, Decimal):
        if antes is None or depois is None:
            return antes is depois
        return Decimal(str(antes)) == Decimal(str(depois))
    return antes == depois


def diferencas(antes: Mapping[str, Any], depois: Mapping[str, Any]) -> list[Diferenca]:
    """Os campos relevantes que mudaram (espaços repetidos no objeto não contam)."""
    return [
        Diferenca(campo, _texto(antes.get(coluna)), _texto(depois.get(coluna)))
        for campo, coluna in CAMPOS_COMPARADOS.items()
        if not _igual(antes.get(coluna), depois.get(coluna))
    ]


def _ids(anexos: Iterable[Mapping[str, Any]]) -> set[str]:
    return {str(a.get("id")) for a in anexos if a.get("id")}


def documentos_novos(
    antes: Sequence[Mapping[str, Any]] | None, depois: Sequence[Mapping[str, Any]] | None
) -> list[Diferenca]:
    """Anexos de `depois` cujo id não estava em `antes`, na ordem da fonte.

    Sem lista antiga (nula) não há comparação; lista nova vazia é falha do detalhe (a Sanepar
    cai para os dados da lista sem anexos), não remoção: também não gera nada.
    """
    if antes is None or not depois:
        return []
    vistos = _ids(antes)
    novos: list[Diferenca] = []
    for anexo in depois:
        ident = str(anexo.get("id") or "")
        if not ident or ident in vistos:
            continue
        vistos.add(ident)
        nome = _texto(anexo.get("nome")) or ident
        novos.append(Diferenca("documento_novo", None, nome, tipo_documento(nome)))
    return novos


def anexos_mudaram(
    antes: Sequence[Mapping[str, Any]] | None, depois: Sequence[Mapping[str, Any]] | None
) -> bool:
    """O conjunto de anexos mudou (entrou ou saiu um)? Nulo ou lista nova vazia: não."""
    if antes is None or not depois:
        return False
    return _ids(antes) != _ids(depois)


def ler_anteriores(sessao: Session, chaves: Iterable[Chave]) -> dict[Chave, dict[str, Any]]:
    """As colunas comparadas (e os anexos) dos editais que já existem, travados até o commit.

    `FOR UPDATE` em ordem de chave: duas gravações do mesmo edital não leem o mesmo antigo, e
    a ordem fixa evita deadlock entre lotes que se cruzam.
    """
    lista = sorted(set(chaves))
    if not lista:
        return {}
    colunas = [getattr(Edital, nome) for nome in _COLUNAS_LIDAS]
    anteriores: dict[Chave, dict[str, Any]] = {}
    for inicio in range(0, len(lista), 1000):
        lote = lista[inicio : inicio + 1000]
        linhas = sessao.execute(
            select(Edital.fonte, Edital.id_na_fonte, *colunas)
            .where(tuple_(Edital.fonte, Edital.id_na_fonte).in_(lote))
            .order_by(Edital.fonte, Edital.id_na_fonte)
            .with_for_update()
        )
        for linha in linhas:
            dados = dict(linha._mapping)
            anteriores[(dados.pop("fonte"), dados.pop("id_na_fonte"))] = dados
    return anteriores


def gravar_mudancas(
    sessao: Session,
    mudancas: Mapping[Chave, Sequence[Diferenca]],
    agora: datetime,
    origem: OrigemMudanca = "coleta",
    desatualizar: Iterable[Chave] = (),
) -> int:
    """Grava as diferenças, `mudou_em`, o evento `edital_mudou` e a marca na análise. Sem commit.

    `desatualizar`: editais cujos documentos podem ter mudado; a análise deles (de qualquer
    modelo) ganha `desatualizada_em`, se ainda não tinha. Devolve quantas linhas gravou.
    """
    linhas = [
        {
            "fonte": fonte,
            "id_na_fonte": id_na_fonte,
            "momento": agora,
            "campo": d.campo,
            "valor_anterior": d.valor_anterior,
            "valor_novo": d.valor_novo,
            "tipo_documento": d.tipo_documento,
            "origem": origem,
        }
        for (fonte, id_na_fonte), lista in sorted(mudancas.items())
        for d in lista
    ]
    if linhas:
        gravadas = sessao.execute(
            insert(EditalMudanca).returning(
                EditalMudanca.id,
                EditalMudanca.fonte,
                EditalMudanca.id_na_fonte,
                sort_by_parameter_order=True,
            ),
            linhas,
        ).all()
        primeira: dict[Chave, int] = {}
        for ident, fonte, id_na_fonte in gravadas:
            primeira.setdefault((fonte, id_na_fonte), ident)
        sessao.execute(
            update(Edital)
            .where(tuple_(Edital.fonte, Edital.id_na_fonte).in_(sorted(primeira)))
            .values(mudou_em=agora)
        )
        # Um evento por edital: o consumidor futuro lê as mudanças irmãs pelo `momento`.
        for chave in sorted(primeira):
            enfileirar(sessao, "edital_mudou", {"mudanca_id": primeira[chave]})
    marcar = sorted(set(desatualizar))
    if marcar:
        sessao.execute(
            update(_ANALISE)
            .where(
                tuple_(_ANALISE.c.fonte, _ANALISE.c.id_na_fonte).in_(marcar),
                _ANALISE.c.desatualizada_em.is_(None),
            )
            .values(desatualizada_em=agora)
        )
    return len(linhas)


def mudancas_do_edital(sessao: Session, fonte: str, id_na_fonte: str) -> list[MudancaLida]:
    """As mudanças do edital, da mais nova para a mais velha (empate: ordem gravada)."""
    linhas = sessao.execute(
        select(
            EditalMudanca.momento,
            EditalMudanca.campo,
            EditalMudanca.valor_anterior,
            EditalMudanca.valor_novo,
            EditalMudanca.tipo_documento,
            EditalMudanca.origem,
        )
        .where(EditalMudanca.fonte == fonte, EditalMudanca.id_na_fonte == id_na_fonte)
        .order_by(EditalMudanca.momento.desc(), EditalMudanca.id.asc())
    )
    return [
        MudancaLida(m, cast(CampoMudanca, c), a, n, t, cast(OrigemMudanca, o))
        for m, c, a, n, t, o in linhas
    ]
