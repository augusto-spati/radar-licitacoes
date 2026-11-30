"""Talvez interesse: editais que o filtro de palavras não pegou, parecidos com os triados.

O universo é o do filtro (UFs e modalidades do `filtro.toml`) sem os termos, numa janela de
dias: embedar só o que passa no filtro daria viés de seleção. A pontuação é a similaridade de
cosseno (os vetores já vêm normalizados) com os editais triados "participar"/"avaliando",
descontada quando o candidato fica mais perto de um "não vamos". Com poucos rótulos, vale o
vizinho mais parecido; a partir de `minimo_rotulos`, a diferença entre os centroides. Sem
nenhum positivo triado, os editais que o filtro pega na janela servem de sementes.

Nada é descartado: a lista só ordena. `editais` não importa `analise`: a tabela dos vetores é
lida pelo nome, como `analise_edital` no filtro.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import (
    ColumnElement,
    and_,
    column,
    delete,
    exists,
    false,
    func,
    insert,
    not_,
    or_,
    select,
    table,
)
from sqlalchemy.dialects.postgresql import ARRAY, REAL
from sqlalchemy.orm import Session

from radar.editais.filtro import (
    _COLUNAS_RESUMO,
    _COLUNAS_TRIAGEM,
    FUSO,
    Criterios,
    EditalResumo,
    _aberto,
    _campos_resumo,
    _casamentos,
    _colunas_analise,
    _modalidade_aceita,
    _origem,
    _rotulos,
    id_publico,
)
from radar.editais.modelos import Edital, TalvezInteresse, Triagem

Metodo = Literal["vizinho", "sementes", "centroides"]
POSITIVOS = ("participar", "avaliando")
NEGATIVO = "nao_vamos"

_EMBEDDING = table(
    "edital_embedding",
    column("fonte"),
    column("id_na_fonte"),
    column("modelo"),
    column("vetor", ARRAY(REAL)),
)

Chave = tuple[str, str]


def _na_janela(agora: datetime, dias: int) -> ColumnElement[bool]:
    """Publicado nos últimos `dias` (Brasília, sem fuso); sem data, visto pela 1ª vez neles."""
    limite = agora - timedelta(days=dias)
    limite_brasilia = limite.astimezone(FUSO).replace(tzinfo=None)
    return or_(
        Edital.data_publicacao >= limite_brasilia,
        and_(Edital.data_publicacao.is_(None), Edital.primeiro_visto_em >= limite),
    )


def _casa_filtro(criterios: Criterios) -> ColumnElement[bool]:
    casamentos = _casamentos(criterios)
    return func.coalesce(or_(*casamentos), false()) if casamentos else false()


def _universo(criterios: Criterios, agora: datetime, dias: int) -> list[ColumnElement[bool]]:
    return [Edital.uf.in_(criterios.ufs), _modalidade_aceita(criterios), _na_janela(agora, dias)]


def _do_edital(modelo: str) -> ColumnElement[bool]:
    return and_(
        _EMBEDDING.c.fonte == Edital.fonte,
        _EMBEDDING.c.id_na_fonte == Edital.id_na_fonte,
        _EMBEDDING.c.modelo == modelo,
    )


def _com_triagem() -> Any:
    return Edital.__table__.outerjoin(
        Triagem.__table__,
        and_(Triagem.fonte == Edital.fonte, Triagem.id_na_fonte == Edital.id_na_fonte),
    )


@dataclass(frozen=True)
class ObjetoAlvo:
    fonte: str
    id_na_fonte: str
    objeto: str


def alvos_embedding(
    sessao: Session, criterios: Criterios, agora: datetime, dias: int, modelo: str, limite: int
) -> list[ObjetoAlvo]:
    """Editais ainda sem vetor do `modelo`, até `limite`, nesta ordem:

    1. os triados (qualquer data): são os rótulos;
    2. os que o filtro pega na janela (sementes), do mais novo ao mais velho;
    3. os que o filtro não pega na janela (os candidatos), do mais novo ao mais velho.
    """
    sem_vetor = not_(exists(select(1).select_from(_EMBEDDING).where(_do_edital(modelo))))
    colunas = (Edital.fonte, Edital.id_na_fonte, Edital.objeto)
    recente = (Edital.primeiro_visto_em.desc(), Edital.fonte, Edital.id_na_fonte)
    consultas = [
        select(*colunas)
        .select_from(_com_triagem())
        .where(Triagem.estado.is_not(None))
        .where(sem_vetor)
        .order_by(Triagem.alterado_em.desc()),
        select(*colunas)
        .where(*_universo(criterios, agora, dias), _casa_filtro(criterios), sem_vetor)
        .order_by(*recente),
        select(*colunas)
        .where(*_universo(criterios, agora, dias), not_(_casa_filtro(criterios)), sem_vetor)
        .order_by(*recente),
    ]
    alvos: dict[Chave, ObjetoAlvo] = {}
    for consulta in consultas:
        faltam = limite - len(alvos)
        if faltam <= 0:
            break
        for fonte, id_na_fonte, objeto in sessao.execute(consulta.limit(limite)):
            if len(alvos) >= limite:
                break
            if objeto and objeto.strip():
                alvos.setdefault((fonte, id_na_fonte), ObjetoAlvo(fonte, id_na_fonte, objeto))
    return list(alvos.values())


# --- Pontuação (Python puro: vetores normalizados, `math.sumprod` é o cosseno) ---


@dataclass(frozen=True)
class Pontuacao:
    chave: Chave
    score: float
    similaridade: float
    parecido: Chave


def _centroide(vetores: Sequence[Sequence[float]]) -> list[float] | None:
    if not vetores:
        return None
    soma = [math.fsum(coluna) for coluna in zip(*vetores, strict=True)]
    norma = math.sqrt(math.sumprod(soma, soma))
    return None if norma == 0 else [v / norma for v in soma]


def _mais_parecido(
    vetor: Sequence[float], referencias: dict[Chave, list[float]]
) -> tuple[float, Chave] | None:
    melhor: tuple[float, Chave] | None = None
    for chave, outro in referencias.items():
        sim = math.sumprod(vetor, outro)
        if melhor is None or sim > melhor[0]:
            melhor = (sim, chave)
    return melhor


def pontuar(
    candidatos: dict[Chave, list[float]],
    positivos: dict[Chave, list[float]],
    negativos: dict[Chave, list[float]],
    metodo: Metodo,
) -> list[Pontuacao]:
    """Do maior score ao menor; sem positivos, lista vazia.

    - vizinho/sementes: similaridade com o positivo mais parecido, menos o quanto o negativo
      mais parecido passa dela (um candidato mais perto de um "não vamos" desce);
    - centroides: cosseno com o centroide dos positivos menos o com o dos negativos.
    `similaridade` e `parecido` são sempre os do positivo mais parecido (o "parecido com").
    """
    if not positivos:
        return []
    centro_pos = _centroide(list(positivos.values())) if metodo == "centroides" else None
    centro_neg = _centroide(list(negativos.values())) if metodo == "centroides" else None
    saida: list[Pontuacao] = []
    for chave, vetor in candidatos.items():
        achado = _mais_parecido(vetor, positivos)
        assert achado is not None
        sim, parecido = achado
        if centro_pos is not None:
            score = math.sumprod(vetor, centro_pos)
            if centro_neg is not None:
                score -= math.sumprod(vetor, centro_neg)
        else:
            negativo = _mais_parecido(vetor, negativos)
            score = sim - max(0.0, negativo[0] - sim) if negativo else sim
        saida.append(Pontuacao(chave, score, sim, parecido))
    saida.sort(key=lambda p: (-p.score, p.chave))
    return saida


@dataclass(frozen=True)
class ResumoCalculo:
    metodo: Metodo | None
    positivos: int
    negativos: int
    sementes: int
    candidatos: int


def _vetores(sessao: Session, consulta: Any) -> dict[Chave, list[float]]:
    return {(f, i): list(v) for f, i, v in sessao.execute(consulta)}


def calcular_talvez(
    sessao: Session,
    criterios: Criterios,
    agora: datetime,
    dias: int,
    modelo: str,
    minimo_rotulos: int,
) -> ResumoCalculo:
    """Recalcula `talvez_interesse` inteira (sem commit).

    Candidatos: com vetor, no universo da janela, fora do filtro de palavras e sem triagem.
    """
    rotulados = sessao.execute(
        select(Triagem.estado, _EMBEDDING.c.fonte, _EMBEDDING.c.id_na_fonte, _EMBEDDING.c.vetor)
        .select_from(Triagem)
        .join(
            _EMBEDDING,
            and_(
                _EMBEDDING.c.fonte == Triagem.fonte,
                _EMBEDDING.c.id_na_fonte == Triagem.id_na_fonte,
                _EMBEDDING.c.modelo == modelo,
            ),
        )
    )
    positivos: dict[Chave, list[float]] = {}
    negativos: dict[Chave, list[float]] = {}
    for estado, fonte, id_na_fonte, vetor in rotulados:
        destino = negativos if estado == NEGATIVO else positivos
        destino[(fonte, id_na_fonte)] = list(vetor)
    reais = len(positivos) + len(negativos)
    sementes = 0
    metodo: Metodo
    if positivos:
        metodo = "centroides" if reais >= minimo_rotulos else "vizinho"
    else:
        metodo = "sementes"
        positivos = _vetores(
            sessao,
            select(Edital.fonte, Edital.id_na_fonte, _EMBEDDING.c.vetor)
            .select_from(_com_triagem().join(_EMBEDDING, _do_edital(modelo)))
            .where(*_universo(criterios, agora, dias), _casa_filtro(criterios))
            .where(Triagem.estado.is_distinct_from(NEGATIVO)),
        )
        sementes = len(positivos)
    candidatos = _vetores(
        sessao,
        select(Edital.fonte, Edital.id_na_fonte, _EMBEDDING.c.vetor)
        .select_from(_com_triagem().join(_EMBEDDING, _do_edital(modelo)))
        .where(*_universo(criterios, agora, dias), not_(_casa_filtro(criterios)))
        .where(Triagem.estado.is_(None)),
    )
    pontos = pontuar(candidatos, positivos, negativos, metodo)
    sessao.execute(delete(TalvezInteresse))
    if pontos:
        sessao.execute(
            insert(TalvezInteresse),
            [
                {
                    "fonte": p.chave[0],
                    "id_na_fonte": p.chave[1],
                    "score": p.score,
                    "similaridade": p.similaridade,
                    "parecido_fonte": p.parecido[0],
                    "parecido_id_na_fonte": p.parecido[1],
                    "metodo": metodo,
                    "rotulos": reais,
                    "calculado_em": agora,
                }
                for p in pontos
            ],
        )
    return ResumoCalculo(
        metodo=metodo if positivos else None,
        positivos=len(positivos) if metodo != "sementes" else 0,
        negativos=len(negativos),
        sementes=sementes,
        candidatos=len(pontos),
    )


# --- Leitura (API) ---


@dataclass(frozen=True)
class Parecido:
    id_publico: str
    objeto: str | None
    # Estado da triagem do parecido; None quando é semente do filtro (ou foi destriado).
    triagem: str | None


@dataclass(frozen=True)
class ItemTalvez:
    edital: EditalResumo
    score: float
    similaridade: float
    parecido: Parecido


@dataclass(frozen=True)
class ListaTalvez:
    calculado_em: datetime | None
    metodo: str | None
    rotulos: int
    itens: list[ItemTalvez]


def listar_talvez(
    sessao: Session,
    criterios: Criterios,
    agora: datetime,
    dias: int,
    limite: int,
    modelo_analise: str | None = None,
    somente_abertos: bool = True,
) -> ListaTalvez:
    """A lista calculada, do maior score ao menor, revista agora contra a janela e o filtro.

    Sai o que passou a casar com o filtro e o que foi triado "não vamos"; o resto (inclusive
    o que já foi triado depois do cálculo) fica, com a triagem atual.
    """
    cabecalho = sessao.execute(
        select(TalvezInteresse.calculado_em, TalvezInteresse.metodo, TalvezInteresse.rotulos)
        .order_by(TalvezInteresse.calculado_em.desc())
        .limit(1)
    ).first()
    if cabecalho is None:
        return ListaTalvez(None, None, 0, [])
    colunas, lateral = _colunas_analise(modelo_analise)
    parecido = Edital.__table__.alias("parecido")
    triagem_parecido = Triagem.__table__.alias("triagem_parecido")
    talvez = TalvezInteresse.__table__
    origem = (
        _origem(lateral)
        .join(
            talvez,
            and_(talvez.c.fonte == Edital.fonte, talvez.c.id_na_fonte == Edital.id_na_fonte),
        )
        .outerjoin(
            parecido,
            and_(
                parecido.c.fonte == talvez.c.parecido_fonte,
                parecido.c.id_na_fonte == talvez.c.parecido_id_na_fonte,
            ),
        )
        .outerjoin(
            triagem_parecido,
            and_(
                triagem_parecido.c.fonte == talvez.c.parecido_fonte,
                triagem_parecido.c.id_na_fonte == talvez.c.parecido_id_na_fonte,
            ),
        )
    )
    consulta = (
        select(
            *_COLUNAS_RESUMO,
            *_COLUNAS_TRIAGEM,
            *colunas,
            *_rotulos(_casamentos(criterios)),
            talvez.c.score,
            talvez.c.similaridade,
            talvez.c.parecido_fonte,
            talvez.c.parecido_id_na_fonte,
            parecido.c.objeto.label("parecido_objeto"),
            triagem_parecido.c.estado.label("parecido_triagem"),
        )
        .select_from(origem)
        .where(*_universo(criterios, agora, dias), not_(_casa_filtro(criterios)))
        .where(Triagem.estado.is_distinct_from(NEGATIVO))
        .order_by(talvez.c.score.desc(), Edital.fonte, Edital.id_na_fonte)
        .limit(limite)
    )
    if somente_abertos:
        consulta = consulta.where(_aberto(agora))
    itens = []
    for linha in sessao.execute(consulta):
        mapa = linha._mapping
        itens.append(
            ItemTalvez(
                edital=EditalResumo(**_campos_resumo(linha, criterios)),
                score=float(mapa["score"]),
                similaridade=float(mapa["similaridade"]),
                parecido=Parecido(
                    id_publico=id_publico(mapa["parecido_fonte"], mapa["parecido_id_na_fonte"]),
                    objeto=mapa["parecido_objeto"],
                    triagem=mapa["parecido_triagem"],
                ),
            )
        )
    return ListaTalvez(cabecalho.calculado_em, cabecalho.metodo, cabecalho.rotulos, itens)
