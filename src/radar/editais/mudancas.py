"""O que mudou no edital: diferenças entre o gravado e o que a coleta trouxe.

O upsert da coleta sobrescreve o edital. Antes dele, `ler_anteriores` trava e lê as linhas que
já existem; depois, `diferencas` e `documentos_novos` comparam o antigo com o novo e
`gravar_mudancas` grava uma linha de `edital_mudanca` por diferença, atualiza `edital.mudou_em`
(só com as relevantes) e marca a análise como desatualizada quando os documentos podem ter
mudado. Tudo na transação de quem chama: reprocessar a mesma mensagem compara o edital com ele
mesmo e não grava nada.

Não geram mudança: a primeira vez que o edital é visto; o registro gravado com o detalhe falho
(`registro.registrar_normalizados` nem compara); e, a partir de `anexos` nulo (desconhecido),
nenhum documento novo: a primeira lista boa só vira a referência.

Relevante (acende `mudou_em`, o selo "alterado"): prazo (menos de nulo para uma data, que é
dado atrasado), valor, objeto, modalidade, documento novo e situação fora do ciclo normal
(suspensa, revogada, anulada, adiada, impugnada, republicada, ou reaberta).
Abertura → julgamento → encerrada e o fechamento pela reconciliação
ficam no histórico, sem acender.

TODO(notificação): quando houver consumidor, emitir `edital_mudou` na outbox junto das
relevantes (tipo novo em `comum.outbox.TipoMensagem` e no CHECK `ck_outbox_tipo`, rota em
`comum.fila`, despacho no consumidor). Até lá nada é enfileirado: um evento sem consumidor
ficaria parado na outbox. O registro durável é `edital_mudanca`.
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

from radar.editais.modelos import (
    CampoMudanca,
    Edital,
    EditalMudanca,
    OrigemMudanca,
    TipoDocumento,
)

type Chave = tuple[str, str]

# Campo da mudança → coluna do edital. A situação é comparada pela original sem caixa nem acento
# e pela normalizada; a gravada é a original (o texto da fonte).
CAMPOS_COMPARADOS: dict[CampoMudanca, str] = {
    "data_encerramento_proposta": "data_encerramento_proposta",
    "data_abertura_proposta": "data_abertura_proposta",
    "situacao": "situacao_original",
    "valor_estimado": "valor_estimado",
    "objeto": "objeto",
    "modalidade": "modalidade_nome",
}
_COLUNAS_LIDAS = sorted(
    {
        *CAMPOS_COMPARADOS.values(),
        "situacao_normalizada",
        "anexos",
        "hash_conteudo",
        "detalhe_ausente",
    }
)

# `editais` não importa `analise`: a marca vai pelo nome da tabela e das colunas.
_ANALISE = table(
    "analise_edital", column("fonte"), column("id_na_fonte"), column("desatualizada_em")
)

# Sobre o nome sem acento e em minúsculas; palavras inteiras ("recursos hídricos" e "República"
# não casam). Ordem importa: "resposta à impugnação" é resposta. A impugnação sozinha é o
# pedido de alguém, não ato do órgão: não tem tipo.
_TIPOS_DOCUMENTO: tuple[tuple[TipoDocumento, re.Pattern[str]], ...] = (
    (
        "resposta",
        re.compile(r"\b(respostas?|decisao|julgamento da impugnacao|esclarecimentos?)\b"),
    ),
    ("errata", re.compile(r"\berratas?\b")),
    ("retificacao", re.compile(r"\bretifica(cao|coes|do|da|tivo)\b")),
    ("adendo", re.compile(r"\b(adendos?|aditamentos?|comunicados?|aviso de alteracao)\b")),
    ("republicacao", re.compile(r"\b(republica(cao|do|da)|nova publicacao|novo edital)\b")),
)

_DATAS = frozenset({"data_encerramento_proposta", "data_abertura_proposta"})

# Situação fora do ciclo normal (sobre o texto sem acento e em minúsculas).
_SITUACAO_ANORMAL = re.compile(
    r"\b(suspens\w*|revogad\w*|revogacao|anulad\w*|anulacao|adiad\w*|adiamento|impugna\w*|"
    r"republica(cao|do|da)|cancelad\w*|a confirmar|reabert\w*)\b"
)


@dataclass(frozen=True)
class Diferenca:
    campo: CampoMudanca
    valor_anterior: str | None
    valor_novo: str | None
    tipo_documento: TipoDocumento | None = None
    relevante: bool = True


@dataclass(frozen=True)
class MudancaLida:
    momento: datetime
    campo: CampoMudanca
    valor_anterior: str | None
    valor_novo: str | None
    tipo_documento: TipoDocumento | None
    origem: OrigemMudanca
    relevante: bool


def _sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


def tipo_documento(nome: str) -> TipoDocumento | None:
    """A classe do anexo pelo nome: resposta, errata, retificacao, adendo, republicacao."""
    simples = " ".join(re.split(r"[\W_]+", _sem_acento(nome)))
    for tipo, padrao in _TIPOS_DOCUMENTO:
        if padrao.search(simples):
            return tipo
    return None


def situacao_anormal(situacao: str | None) -> bool:
    return situacao is not None and _SITUACAO_ANORMAL.search(_sem_acento(situacao)) is not None


def _texto(valor: object) -> str | None:
    """Forma canônica do valor gravado em `edital_mudanca`."""
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.isoformat()
    if isinstance(valor, Decimal | float | int) and not isinstance(valor, bool):
        return format(Decimal(str(valor)).normalize(), "f")
    if isinstance(valor, str):
        return " ".join(valor.split())
    return str(valor)


def _igual(antes: object, depois: object) -> bool:
    if isinstance(antes, str) and isinstance(depois, str):
        return " ".join(antes.split()) == " ".join(depois.split())
    numeros = (Decimal, float, int)
    if isinstance(antes, numeros) or isinstance(depois, numeros):
        if antes is None or depois is None:
            return antes is depois
        return Decimal(str(antes)) == Decimal(str(depois))
    return antes == depois


def _situacao_igual(antes: Mapping[str, Any], depois: Mapping[str, Any]) -> bool:
    original_antes = _sem_acento(" ".join(str(antes.get("situacao_original") or "").split()))
    original_depois = _sem_acento(" ".join(str(depois.get("situacao_original") or "").split()))
    return original_antes == original_depois and antes.get("situacao_normalizada") == depois.get(
        "situacao_normalizada"
    )


def _situacao_relevante(antes: Mapping[str, Any], depois: Mapping[str, Any]) -> bool:
    """Fora do ciclo normal: situação nova anormal, ou o edital voltou a ficar aberto."""
    reaberto = depois.get("situacao_normalizada") == "aberta" and antes.get(
        "situacao_normalizada"
    ) in ("encerrada", "em_julgamento")
    return reaberto or situacao_anormal(depois.get("situacao_original"))


def diferencas(antes: Mapping[str, Any], depois: Mapping[str, Any]) -> list[Diferenca]:
    """Os campos comparados que mudaram (espaços no texto e escala do decimal não contam)."""
    resultado: list[Diferenca] = []
    for campo, coluna in CAMPOS_COMPARADOS.items():
        de, para = antes.get(coluna), depois.get(coluna)
        if campo == "situacao":
            if _situacao_igual(antes, depois):
                continue
            relevante = _situacao_relevante(antes, depois)
        elif _igual(de, para):
            continue
        else:
            # Data que chegou atrasada (nula → data: a DAE lê o prazo do PDF numa rodada
            # seguinte) é dado novo, não mudança: fica no histórico sem acender.
            relevante = not (campo in _DATAS and de is None)
        resultado.append(Diferenca(campo, _texto(de), _texto(para), relevante=relevante))
    return resultado


def _ids(anexos: Iterable[Mapping[str, Any]]) -> set[str]:
    return {str(a.get("id")) for a in anexos if a.get("id")}


def documentos_novos(
    antes: Sequence[Mapping[str, Any]] | None, depois: Sequence[Mapping[str, Any]] | None
) -> list[Diferenca]:
    """Anexos de `depois` cujo id não estava em `antes`, na ordem da fonte.

    `antes` nulo é lista desconhecida (de antes da 0022 ou só vista com o detalhe falho): não
    há comparação, a lista de agora vira a referência. `depois` nulo: o detalhe falhou.
    """
    if antes is None or depois is None:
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
    """O conjunto de anexos mudou (entrou ou saiu um)? Lista desconhecida dos dois lados: não."""
    if antes is None or depois is None:
        return False
    return _ids(antes) != _ids(depois)


def ler_anteriores(sessao: Session, chaves: Iterable[Chave]) -> dict[Chave, dict[str, Any]]:
    """As colunas comparadas (e anexos, hash, detalhe ausente) dos editais que já existem,
    travados até o commit.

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
    """Grava as diferenças, `mudou_em` (só com relevante) e a marca na análise. Sem commit.

    A reconciliação (`origem="reconciliacao"`) nunca é relevante: o edital sumiu da lista, não
    mudou. `desatualizar`: editais cujos documentos podem ter mudado; a análise deles (de
    qualquer modelo) ganha `desatualizada_em`, se ainda não tinha. Devolve as linhas gravadas.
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
            "relevante": d.relevante and origem != "reconciliacao",
        }
        for (fonte, id_na_fonte), lista in sorted(mudancas.items())
        for d in lista
    ]
    if linhas:
        sessao.execute(insert(EditalMudanca), linhas)
        acesas = sorted(
            {(linha["fonte"], linha["id_na_fonte"]) for linha in linhas if linha["relevante"]}
        )
        if acesas:
            sessao.execute(
                update(Edital)
                .where(tuple_(Edital.fonte, Edital.id_na_fonte).in_(acesas))
                .values(mudou_em=agora)
            )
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
            EditalMudanca.relevante,
        )
        .where(EditalMudanca.fonte == fonte, EditalMudanca.id_na_fonte == id_na_fonte)
        .order_by(EditalMudanca.momento.desc(), EditalMudanca.id.asc())
    )
    return [
        MudancaLida(
            m,
            cast(CampoMudanca, c),
            a,
            n,
            cast(TipoDocumento | None, t),
            cast(OrigemMudanca, o),
            r,
        )
        for m, c, a, n, t, o, r in linhas
    ]
