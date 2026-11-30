"""Casamento: o item do PCA virou edital? Refeito do zero a cada rodada (pode desfazer).

Candidatos: editais do mesmo CNPJ publicados no ano do PCA (de 1º de janeiro até o fim de
março do ano seguinte, para o que atrasa). Contrato recorrente publicado no ano anterior, pelo
PCA anterior, não conta.

Força do par (item, edital):
- `publicado`: item com descrição que divide com o objeto do edital um termo específico da
  linha (ex.: "setorizacao", não só "perdas") e tem palavras parecidas (Jaccard >= 0,25);
- `possivel`: termo comum com Jaccard >= 0,1, palavras muito parecidas sem termo comum
  (Jaccard >= 0,35), ou item sem descrição com edital de alguma linha e valor a até 30%.
Na dúvida fica `possivel`: a tela mostra o link e não esconde o item.

Atribuição gulosa: os pares mais fortes primeiro e, entre eles, o edital publicado mais perto
da data desejada; cada item fica com um edital e cada edital com um item.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from radar.editais import Criterios
from radar.editais.modelos import Edital
from radar.pca.coleta import normalizar, termos_do_texto
from radar.pca.modelos import PcaItem

JACCARD_PUBLICADO = 0.25
JACCARD_POSSIVEL_COM_TERMO = 0.1
JACCARD_POSSIVEL_SEM_TERMO = 0.35
DIFERENCA_VALOR_MAXIMA = Decimal("0.3")
_PALAVRA = re.compile(r"[a-z0-9]{4,}")
_VAZIAS = frozenset(
    {
        "para",
        "contratacao",
        "empresa",
        "especializada",
        "servico",
        "servicos",
        "prestacao",
        "execucao",
        "municipio",
        "municipal",
        "aquisicao",
        "registro",
        "precos",
        "eventual",
        "futura",
        "conforme",
        "atender",
        "demanda",
        "objeto",
        "visando",
        "sistema",
    }
)


def palavras(texto: str) -> frozenset[str]:
    return frozenset(p for p in _PALAVRA.findall(normalizar(texto)) if p not in _VAZIAS)


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _termos(texto: str, criterios: Criterios) -> set[str]:
    return {t for termos in termos_do_texto(normalizar(texto), criterios).values() for t in termos}


@dataclass(frozen=True)
class EditalCandidato:
    fonte: str
    id_na_fonte: str
    objeto: str
    valor_estimado: Decimal | None
    data_publicacao: datetime | None


@dataclass(frozen=True)
class Avaliacao:
    forca: str  # "publicado" | "possivel"
    pontos: float


def avaliar(
    descricao: str | None,
    valor_item: Decimal | None,
    edital: EditalCandidato,
    criterios: Criterios,
) -> Avaliacao | None:
    """Quão parecido o item é do edital; None se não é."""
    if descricao:
        comuns = _termos(descricao, criterios) & _termos(edital.objeto, criterios)
        semelhanca = jaccard(palavras(descricao), palavras(edital.objeto))
        if comuns and semelhanca >= JACCARD_PUBLICADO:
            return Avaliacao("publicado", semelhanca)
        if (comuns and semelhanca >= JACCARD_POSSIVEL_COM_TERMO) or (
            semelhanca >= JACCARD_POSSIVEL_SEM_TERMO
        ):
            return Avaliacao("possivel", semelhanca)
        return None
    if not _termos(edital.objeto, criterios) or not valor_item or not edital.valor_estimado:
        return None
    if valor_item <= 0 or edital.valor_estimado <= 0:
        return None
    diferenca = abs(edital.valor_estimado - valor_item) / valor_item
    if diferenca > DIFERENCA_VALOR_MAXIMA:
        return None
    return Avaliacao("possivel", float(1 - diferenca))


def janela(ano: int) -> tuple[datetime, datetime]:
    """Editais que contam para o PCA do `ano`: de 1º/jan dele até 1º/abr do ano seguinte."""
    return datetime(ano, 1, 1), datetime(ano + 1, 4, 1)


def _distancia(desejada: date | None, publicado: datetime | None) -> int:
    if desejada is None or publicado is None:
        return 10**6
    return abs((publicado.date() - desejada).days)


@dataclass(frozen=True)
class ResumoCasamento:
    publicados: int
    possiveis: int
    desfeitos: int


def marcar_publicados(sessao: Session, criterios: Criterios, agora: datetime) -> ResumoCasamento:
    """Refaz o casamento de todos os itens; grava só o que mudou (marca ou desfaz)."""
    # Ordem pela chave natural: o desempate entre itens iguais não pode depender da ordem
    # física das linhas (o UPDATE e o upsert a mudam), senão a marca oscila entre gêmeos.
    itens = sessao.scalars(
        select(PcaItem).order_by(
            PcaItem.orgao_cnpj, PcaItem.ano, PcaItem.sequencial, PcaItem.numero_item
        )
    ).all()
    if not itens:
        return ResumoCasamento(0, 0, 0)
    cnpjs = sorted({i.orgao_cnpj for i in itens})
    inicio = janela(min(i.ano for i in itens))[0]
    por_orgao: dict[str, list[EditalCandidato]] = {}
    consulta = (
        select(
            Edital.orgao_cnpj,
            Edital.fonte,
            Edital.id_na_fonte,
            Edital.objeto,
            Edital.valor_estimado,
            Edital.data_publicacao,
        )
        .where(Edital.orgao_cnpj.in_(cnpjs))
        .where(Edital.data_publicacao >= inicio)
    )
    for cnpj, fonte, id_na_fonte, objeto, valor, publicado in sessao.execute(consulta):
        if cnpj is not None:
            por_orgao.setdefault(cnpj, []).append(
                EditalCandidato(fonte, id_na_fonte, objeto, valor, publicado)
            )

    pares: list[tuple[tuple[int, int, float], int, EditalCandidato, Avaliacao]] = []
    for indice, item in enumerate(itens):
        de, ate = janela(item.ano)
        for edital in por_orgao.get(item.orgao_cnpj, []):
            if edital.data_publicacao is None or not de <= edital.data_publicacao < ate:
                continue
            avaliacao = avaliar(item.descricao, item.valor_estimado, edital, criterios)
            if avaliacao is None:
                continue
            chave = (
                0 if avaliacao.forca == "publicado" else 1,
                _distancia(item.data_desejada, edital.data_publicacao),
                -avaliacao.pontos,
            )
            pares.append((chave, indice, edital, avaliacao))
    # `indice` segue a chave natural (consulta ordenada): desempate estável entre rodadas.
    pares.sort(key=lambda p: (p[0], p[1], p[2].fonte, p[2].id_na_fonte))

    escolha: dict[int, tuple[EditalCandidato, Avaliacao]] = {}
    usados: set[tuple[str, str]] = set()
    for _chave, indice, edital, avaliacao in pares:
        chave_edital = (edital.fonte, edital.id_na_fonte)
        if indice in escolha or chave_edital in usados:
            continue
        escolha[indice] = (edital, avaliacao)
        usados.add(chave_edital)

    publicados = possiveis = desfeitos = 0
    for indice, item in enumerate(itens):
        novo = escolha.get(indice)
        alvo = (novo[1].forca, novo[0].fonte, novo[0].id_na_fonte) if novo else (None, None, None)
        atual = (item.casamento, item.publicado_fonte, item.publicado_id_na_fonte)
        if novo:
            publicados += novo[1].forca == "publicado"
            possiveis += novo[1].forca == "possivel"
        if alvo == atual:
            continue
        desfeitos += novo is None
        mesmo_edital = atual[1:] == alvo[1:]
        sessao.execute(
            update(PcaItem)
            .where(
                PcaItem.orgao_cnpj == item.orgao_cnpj,
                PcaItem.ano == item.ano,
                PcaItem.sequencial == item.sequencial,
                PcaItem.numero_item == item.numero_item,
            )
            .values(
                casamento=alvo[0],
                publicado_fonte=alvo[1],
                publicado_id_na_fonte=alvo[2],
                publicado_em=item.publicado_em if mesmo_edital else (agora if novo else None),
            )
        )
    return ResumoCasamento(publicados, possiveis, desfeitos)
