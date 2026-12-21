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

from radar.comum.textos import hash_texto, texto_do_objeto
from radar.editais.filtro import (
    _COLUNAS_RESUMO,
    _COLUNAS_TRIAGEM,
    FUSO,
    Criterios,
    EditalResumo,
    _aberto,
    _campos_resumo,
    _casamentos,
    _coluna_adiado,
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
    column("hash_texto"),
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
    sessao: Session,
    criterios: Criterios,
    agora: datetime,
    dias: int,
    modelo: str,
    limite: int,
    max_caracteres: int,
) -> list[ObjetoAlvo]:
    """Editais sem vetor do `modelo`, ou cujo objeto mudou desde o vetor, até `limite`:

    1. os triados (qualquer data): são os rótulos;
    2. os que o filtro pega na janela (sementes), do mais novo ao mais velho;
    3. os que o filtro não pega na janela (os candidatos), do mais novo ao mais velho.

    "Mudou" é o hash do texto embedado (`radar.comum.textos`) diferente do gravado: uma
    retificação do objeto volta para a fila, e o mesmo texto não paga de novo. Objeto vazio
    fica de fora já no SQL (não ocupa vaga da rodada).
    """
    gravado = select(_EMBEDDING.c.hash_texto).where(_do_edital(modelo)).scalar_subquery()
    com_objeto = func.btrim(Edital.objeto) != ""
    colunas = (Edital.fonte, Edital.id_na_fonte, Edital.objeto, gravado.label("gravado"))
    recente = (Edital.primeiro_visto_em.desc(), Edital.fonte, Edital.id_na_fonte)
    consultas = [
        select(*colunas)
        .select_from(_com_triagem())
        .where(Triagem.estado.is_not(None), com_objeto)
        .order_by(Triagem.alterado_em.desc(), Edital.fonte, Edital.id_na_fonte),
        select(*colunas)
        .where(*_universo(criterios, agora, dias), _casa_filtro(criterios), com_objeto)
        .order_by(*recente),
        select(*colunas)
        .where(*_universo(criterios, agora, dias), not_(_casa_filtro(criterios)), com_objeto)
        .order_by(*recente),
    ]
    alvos: dict[Chave, ObjetoAlvo] = {}
    for consulta in consultas:
        for fonte, id_na_fonte, objeto, hash_gravado in sessao.execute(consulta):
            if len(alvos) >= limite:
                return list(alvos.values())
            if hash_gravado == hash_texto(texto_do_objeto(objeto, max_caracteres)):
                continue
            alvos.setdefault((fonte, id_na_fonte), ObjetoAlvo(fonte, id_na_fonte, objeto))
    return list(alvos.values())


# --- Pontuação (Python puro: vetores normalizados, `math.sumprod` é o cosseno) ---


@dataclass(frozen=True)
class ParametrosTalvez:
    """`[embeddings]` de config/ia.toml (`editais` não importa `analise`: a CLI repassa)."""

    k_vizinhos: int = 3
    peso_sementes: float = 0.5
    minimo_por_classe: int = 5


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


def _vizinhos(
    vetor: Sequence[float],
    referencias: dict[Chave, list[float]],
    pesos: dict[Chave, float],
    k: int,
) -> tuple[float, float, Chave] | None:
    """(média das k maiores similaridades ponderadas, cosseno sem peso e chave da maior)."""
    if not referencias:
        return None
    sims = sorted(
        (
            (pesos.get(chave, 1.0) * math.sumprod(vetor, outro), chave, outro)
            for chave, outro in referencias.items()
        ),
        key=lambda t: (-t[0], t[1]),
    )
    topo = sims[:k]
    _, chave, outro = topo[0]
    return math.fsum(s for s, _, _ in topo) / len(topo), math.sumprod(vetor, outro), chave


def pontuar(
    candidatos: dict[Chave, list[float]],
    positivos: dict[Chave, list[float]],
    negativos: dict[Chave, list[float]],
    metodo: Metodo,
    k: int = 3,
    pesos: dict[Chave, float] | None = None,
) -> list[Pontuacao]:
    """Do maior score ao menor; sem positivos, lista vazia.

    - vizinho/sementes: média das `k` maiores similaridades com os positivos (cada uma vezes o
      peso da referência: a semente vale menos que o triado), menos o quanto a média dos `k`
      "não vamos" mais parecidos passa dela;
    - centroides: cosseno com o centroide dos positivos menos o com o dos negativos.
    `parecido` é a referência de maior similaridade ponderada; `similaridade`, o cosseno
    (sem peso) com ela: é o número que a tela mostra ao lado do "parecido com".
    """
    if not positivos:
        return []
    pesos = pesos or {}
    centro_pos = _centroide(list(positivos.values())) if metodo == "centroides" else None
    centro_neg = _centroide(list(negativos.values())) if metodo == "centroides" else None
    saida: list[Pontuacao] = []
    for chave, vetor in candidatos.items():
        achado = _vizinhos(vetor, positivos, pesos, k)
        assert achado is not None
        media, sim, parecido = achado
        if centro_pos is not None:
            score = math.sumprod(vetor, centro_pos)
            if centro_neg is not None:
                score -= math.sumprod(vetor, centro_neg)
        else:
            negativo = _vizinhos(vetor, negativos, {}, k)
            score = media - max(0.0, negativo[0] - media) if negativo else media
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
    parametros: ParametrosTalvez = ParametrosTalvez(),
) -> ResumoCalculo:
    """Recalcula `talvez_interesse` inteira (sem commit).

    Candidatos: com vetor, no universo da janela, fora do filtro de palavras e sem triagem.
    Referências: os triados "participar"/"avaliando" (peso 1) e, enquanto houver menos de
    `minimo_por_classe` deles, os editais sem triagem que o filtro pega na janela (sementes,
    peso `peso_sementes`): o primeiro "participar" não troca a lista inteira de uma vez.
    Centroides só com `minimo_por_classe` positivos e negativos.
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
    minimo = parametros.minimo_por_classe
    sementes: dict[Chave, list[float]] = {}
    if len(positivos) < minimo:
        sementes = _vetores(
            sessao,
            select(Edital.fonte, Edital.id_na_fonte, _EMBEDDING.c.vetor)
            .select_from(_com_triagem().join(_EMBEDDING, _do_edital(modelo)))
            .where(*_universo(criterios, agora, dias), _casa_filtro(criterios))
            .where(Triagem.estado.is_(None)),
        )
    metodo: Metodo
    if sementes:
        metodo = "sementes"
    elif len(positivos) >= minimo and len(negativos) >= minimo:
        metodo = "centroides"
    else:
        metodo = "vizinho"
    referencias = {**sementes, **positivos}
    pesos = {chave: parametros.peso_sementes for chave in sementes}
    candidatos = _vetores(
        sessao,
        select(Edital.fonte, Edital.id_na_fonte, _EMBEDDING.c.vetor)
        .select_from(_com_triagem().join(_EMBEDDING, _do_edital(modelo)))
        .where(*_universo(criterios, agora, dias), not_(_casa_filtro(criterios)))
        .where(Triagem.estado.is_(None)),
    )
    pontos = pontuar(
        candidatos, referencias, negativos, metodo, k=parametros.k_vizinhos, pesos=pesos
    )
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
        metodo=metodo if referencias else None,
        positivos=len(positivos),
        negativos=len(negativos),
        sementes=len(sementes),
        candidatos=len(pontos),
    )


# --- Leitura (API) ---

Nivel = Literal["alta", "media", "baixa"]
# Faixas do cosseno com o "parecido com", sem calibração (o Titan fica em geral entre 0,4 e
# 0,8 para textos do mesmo domínio). A tela mostra o nível com o número ao lado, nunca "%".
NIVEL_ALTA = 0.70
NIVEL_MEDIA = 0.50


def nivel_semelhanca(similaridade: float) -> Nivel:
    if similaridade >= NIVEL_ALTA:
        return "alta"
    return "media" if similaridade >= NIVEL_MEDIA else "baixa"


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
    nivel: Nivel
    parecido: Parecido


@dataclass(frozen=True)
class ListaTalvez:
    dias: int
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
    o que já foi triado depois do cálculo) fica, com a triagem atual. O corte (`limite`) é
    feito no SQL antes do lateral da análise: só as linhas que voltam pagam a junção pesada.
    """
    cabecalho = sessao.execute(
        select(TalvezInteresse.calculado_em, TalvezInteresse.metodo, TalvezInteresse.rotulos)
        .order_by(TalvezInteresse.calculado_em.desc())
        .limit(1)
    ).first()
    if cabecalho is None:
        return ListaTalvez(dias, None, None, 0, [])
    talvez = TalvezInteresse.__table__
    condicoes = [
        *_universo(criterios, agora, dias),
        not_(_casa_filtro(criterios)),
        Triagem.estado.is_distinct_from(NEGATIVO),
    ]
    if somente_abertos:
        condicoes.append(_aberto(agora))
    topo = (
        select(
            talvez.c.fonte,
            talvez.c.id_na_fonte,
            talvez.c.score,
            talvez.c.similaridade,
            talvez.c.parecido_fonte,
            talvez.c.parecido_id_na_fonte,
        )
        .select_from(
            talvez.join(
                _com_triagem(),
                and_(Edital.fonte == talvez.c.fonte, Edital.id_na_fonte == talvez.c.id_na_fonte),
            )
        )
        .where(*condicoes)
        .order_by(talvez.c.score.desc(), talvez.c.fonte, talvez.c.id_na_fonte)
        .limit(limite)
        .subquery("topo")
    )
    colunas, lateral = _colunas_analise(modelo_analise)
    parecido = Edital.__table__.alias("parecido")
    triagem_parecido = Triagem.__table__.alias("triagem_parecido")
    origem = (
        _origem(lateral)
        .join(topo, and_(topo.c.fonte == Edital.fonte, topo.c.id_na_fonte == Edital.id_na_fonte))
        .outerjoin(
            parecido,
            and_(
                parecido.c.fonte == topo.c.parecido_fonte,
                parecido.c.id_na_fonte == topo.c.parecido_id_na_fonte,
            ),
        )
        .outerjoin(
            triagem_parecido,
            and_(
                triagem_parecido.c.fonte == topo.c.parecido_fonte,
                triagem_parecido.c.id_na_fonte == topo.c.parecido_id_na_fonte,
            ),
        )
    )
    consulta = (
        select(
            *_COLUNAS_RESUMO,
            *_COLUNAS_TRIAGEM,
            _coluna_adiado(agora),
            *colunas,
            *_rotulos(_casamentos(criterios)),
            topo.c.score,
            topo.c.similaridade,
            topo.c.parecido_fonte,
            topo.c.parecido_id_na_fonte,
            parecido.c.objeto.label("parecido_objeto"),
            triagem_parecido.c.estado.label("parecido_triagem"),
        )
        .select_from(origem)
        .order_by(topo.c.score.desc(), Edital.fonte, Edital.id_na_fonte)
    )
    itens = []
    for linha in sessao.execute(consulta):
        mapa = linha._mapping
        similaridade = float(mapa["similaridade"])
        itens.append(
            ItemTalvez(
                edital=EditalResumo(**_campos_resumo(linha, criterios)),
                score=float(mapa["score"]),
                similaridade=similaridade,
                nivel=nivel_semelhanca(similaridade),
                parecido=Parecido(
                    id_publico=id_publico(mapa["parecido_fonte"], mapa["parecido_id_na_fonte"]),
                    objeto=mapa["parecido_objeto"],
                    triagem=mapa["parecido_triagem"],
                ),
            )
        )
    return ListaTalvez(dias, cabecalho.calculado_em, cabecalho.metodo, cabecalho.rotulos, itens)
