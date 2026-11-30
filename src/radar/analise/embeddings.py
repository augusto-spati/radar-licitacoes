"""Embedding do objeto do edital ("talvez interesse"): Titan Text Embeddings V2 em us-east-2.

Mesma disciplina do `provedor`: só foundation model in-region (`validar_modelo`), cache por hash
do texto (na própria `edital_embedding`) e o gasto em `resposta_llm`, que o teto mensal da IA
soma. Cada lote grava os vetores e o gasto juntos, com commit logo depois das chamadas pagas.
"""

import json
import logging
import math
import time
import tomllib
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from radar.analise.custos import CARACTERES_POR_TOKEN, MILHAO, _inicio_do_mes, gasto_do_mes
from radar.analise.modelos import EditalEmbedding, RespostaLLM
from radar.analise.provedor import REGIAO, _criar_cliente, validar_modelo
from radar.comum.textos import hash_texto, texto_do_objeto

logger = logging.getLogger(__name__)

DIMENSOES_TITAN = (256, 512, 1024)
# Falhas seguidas que encerram a rodada (rede, permissão): o resto fica para a próxima.
FALHAS_SEGUIDAS_MAX = 3
MICRODOLAR = Decimal("0.000001")


@dataclass(frozen=True)
class ConfigEmbeddings:
    modelo: str
    dimensao: int
    entrada_usd_mtok: Decimal
    teto_mensal_usd: Decimal
    teto_mensal_ia_usd: Decimal
    max_por_rodada: int
    janela_dias: int
    max_caracteres: int
    lote: int
    k_vizinhos: int
    peso_sementes: float
    minimo_por_classe: int


def carregar_config_embeddings(caminho: Path) -> ConfigEmbeddings:
    """Seção `[embeddings]` de `config/ia.toml`."""
    with caminho.open("rb") as arquivo:
        dados = tomllib.load(arquivo)
    secao = dados.get("embeddings")
    if not isinstance(secao, dict):
        raise ValueError(f"[embeddings] ausente em {caminho}")
    regiao = str(dados["regiao"])
    config = ConfigEmbeddings(
        modelo=str(secao["modelo"]),
        dimensao=int(secao["dimensao"]),
        entrada_usd_mtok=Decimal(str(secao["entrada_usd_mtok"])),
        teto_mensal_usd=Decimal(str(secao["teto_mensal_usd"])),
        teto_mensal_ia_usd=Decimal(str(dados["teto_mensal_usd"])),
        max_por_rodada=int(secao["max_por_rodada"]),
        janela_dias=int(secao["janela_dias"]),
        max_caracteres=int(secao["max_caracteres"]),
        lote=int(secao["lote"]),
        k_vizinhos=int(secao["k_vizinhos"]),
        peso_sementes=float(secao["peso_sementes"]),
        minimo_por_classe=int(secao["minimo_por_classe"]),
    )
    validar_modelo(config.modelo, regiao)
    if config.dimensao not in DIMENSOES_TITAN:
        raise ValueError(f"dimensao {config.dimensao} fora de {DIMENSOES_TITAN}")
    if not Decimal(0) < config.teto_mensal_usd <= config.teto_mensal_ia_usd:
        raise ValueError("teto dos embeddings precisa caber: 0 < embeddings <= mês da IA")
    if min(config.lote, config.max_por_rodada, config.max_caracteres, config.k_vizinhos) < 1:
        raise ValueError("lote, max_por_rodada, max_caracteres e k_vizinhos precisam ser >= 1")
    if not 0 < config.peso_sementes <= 1 or config.minimo_por_classe < 1:
        raise ValueError("peso_sementes em (0, 1] e minimo_por_classe >= 1")
    return config


@dataclass(frozen=True)
class Embedding:
    vetor: list[float]
    tokens: int
    latencia_ms: int


class ProvedorEmbedding(Protocol):
    def embedar(self, texto: str) -> Embedding: ...


def normalizar(vetor: Sequence[float]) -> list[float]:
    norma = math.sqrt(math.sumprod(vetor, vetor))
    if norma == 0:
        raise ValueError("vetor nulo")
    return [v / norma for v in vetor]


class ProvedorTitan:
    """InvokeModel do Titan V2 com `dimensions` e `normalize`; a norma é refeita aqui."""

    def __init__(
        self, config: ConfigEmbeddings, cliente: Any | None = None, regiao: str = REGIAO
    ) -> None:
        validar_modelo(config.modelo, regiao)
        self._config = config
        self._regiao = regiao
        self._cliente = cliente

    def embedar(self, texto: str) -> Embedding:
        if self._cliente is None:
            self._cliente = _criar_cliente(self._regiao)
        corpo = {"inputText": texto, "dimensions": self._config.dimensao, "normalize": True}
        inicio = time.monotonic()
        resposta = self._cliente.invoke_model(
            modelId=self._config.modelo,
            body=json.dumps(corpo),
            contentType="application/json",
            accept="application/json",
        )
        latencia_ms = int((time.monotonic() - inicio) * 1000)
        dados = json.loads(resposta["body"].read())
        vetor = dados.get("embedding")
        if not isinstance(vetor, list) or len(vetor) != self._config.dimensao:
            raise ValueError("embedding ausente ou com dimensão errada")
        return Embedding(
            vetor=normalizar([float(v) for v in vetor]),
            # Sem a contagem (não devia faltar), a estimativa do pior caso: nunca custo zero.
            tokens=int(
                dados.get("inputTextTokenCount") or -(-len(texto) // CARACTERES_POR_TOKEN)
            ),
            latencia_ms=latencia_ms,
        )


def custo_embedding(tokens: int, config: ConfigEmbeddings) -> Decimal:
    return tokens * config.entrada_usd_mtok / MILHAO


def estimar_embedding(textos: Sequence[str], config: ConfigEmbeddings) -> Decimal:
    """Pior caso: caracteres/3 tokens (a mesma regra do `estimar` da extração)."""
    caracteres = sum(len(t) for t in textos)
    return Decimal(caracteres) / CARACTERES_POR_TOKEN * config.entrada_usd_mtok / MILHAO


def gasto_embeddings_do_mes(sessao: Session, agora: datetime, modelo: str) -> Decimal:
    """Só as linhas do modelo de embedding em `resposta_llm` no mês UTC de `agora` [início, fim)."""
    inicio = _inicio_do_mes(agora)
    fim = (inicio.replace(year=inicio.year + 1, month=1) if inicio.month == 12
           else inicio.replace(month=inicio.month + 1))  # fmt: skip
    total = sessao.scalar(
        select(func.coalesce(func.sum(RespostaLLM.custo_usd), 0)).where(
            RespostaLLM.modelo == modelo,
            RespostaLLM.criada_em >= inicio,
            RespostaLLM.criada_em < fim,
        )
    )
    return Decimal(total or 0)


@dataclass(frozen=True)
class ObjetoParaEmbedar:
    fonte: str
    id_na_fonte: str
    objeto: str


@dataclass
class ResultadoEmbeddings:
    novos: int = 0
    reaproveitados: int = 0
    ja_atuais: int = 0
    falhas: int = 0
    tokens: int = 0
    custo_usd: Decimal = Decimal(0)
    teto: bool = False
    motivo_parada: str | None = None
    pendentes: int = 0


def _gravar(
    sessao: Session,
    config: ConfigEmbeddings,
    linhas: list[tuple[ObjetoParaEmbedar, str, list[float]]],
) -> None:
    if not linhas:
        return
    valores = [
        {
            "fonte": item.fonte,
            "id_na_fonte": item.id_na_fonte,
            "modelo": config.modelo,
            "dim": config.dimensao,
            "vetor": vetor,
            "hash_texto": hash_,
        }
        for item, hash_, vetor in linhas
    ]
    comando = insert(EditalEmbedding).values(valores)
    sessao.execute(
        comando.on_conflict_do_update(
            constraint="pk_edital_embedding",
            set_={
                "dim": comando.excluded.dim,
                "vetor": comando.excluded.vetor,
                "hash_texto": comando.excluded.hash_texto,
                "criado_em": func.now(),
            },
        )
    )


def _registrar_gasto(
    sessao: Session, config: ConfigEmbeddings, textos: int, tokens: int, latencia_ms: int
) -> Decimal:
    """Uma linha por lote em `resposta_llm` (chave própria, nunca lida como cache de LLM).

    O custo é arredondado para cima na 6ª casa (a escala da coluna): o lote de poucos tokens
    não vira zero no gasto do mês.
    """
    custo_usd = custo_embedding(tokens, config).quantize(MICRODOLAR, rounding=ROUND_CEILING)
    sessao.add(
        RespostaLLM(
            chave=f"embedding:{config.modelo}:{uuid.uuid4().hex}",
            modelo=config.modelo,
            resposta=json.dumps({"textos": textos}),
            tokens_entrada=tokens,
            tokens_saida=0,
            custo_usd=custo_usd,
            latencia_ms=latencia_ms,
        )
    )
    return custo_usd


def _existentes(
    sessao: Session, config: ConfigEmbeddings, itens: Sequence[ObjetoParaEmbedar]
) -> dict[tuple[str, str], str]:
    chaves = [(i.fonte, i.id_na_fonte) for i in itens]
    if not chaves:
        return {}
    linhas = sessao.execute(
        select(EditalEmbedding.fonte, EditalEmbedding.id_na_fonte, EditalEmbedding.hash_texto)
        .where(EditalEmbedding.modelo == config.modelo, EditalEmbedding.dim == config.dimensao)
        .where(tuple_(EditalEmbedding.fonte, EditalEmbedding.id_na_fonte).in_(chaves))
    )
    return {(f, i): h for f, i, h in linhas}


def _por_hash(
    sessao: Session, config: ConfigEmbeddings, hashes: set[str]
) -> dict[str, list[float]]:
    if not hashes:
        return {}
    linhas = sessao.execute(
        select(EditalEmbedding.hash_texto, EditalEmbedding.vetor)
        .where(EditalEmbedding.modelo == config.modelo, EditalEmbedding.dim == config.dimensao)
        .where(EditalEmbedding.hash_texto.in_(hashes))
    )
    return {h: list(v) for h, v in linhas}


def embedar_objetos(
    sessao: Session,
    itens: Sequence[ObjetoParaEmbedar],
    provedor: ProvedorEmbedding,
    config: ConfigEmbeddings,
    agora: Callable[[], datetime],
    limite: int | None = None,
) -> ResultadoEmbeddings:
    """Embeda os objetos na ordem dada; para no limite da rodada, no teto ou em falhas seguidas.

    Objeto igual ao já gravado (mesmo hash) não é refeito; texto igual ao de outro edital
    reaproveita o vetor. Antes de cada lote, gasto do mês (IA inteira e só embeddings) mais a
    estimativa do lote acima do teto → para, sem chamar. Commit ao fim de cada lote.
    """
    resultado = ResultadoEmbeddings()
    maximo = min(limite or config.max_por_rodada, config.max_por_rodada)
    preparados = [
        (item, texto, hash_texto(texto))
        for item in itens
        if (texto := texto_do_objeto(item.objeto, config.max_caracteres))
    ]
    existentes = _existentes(sessao, config, [p[0] for p in preparados])
    faltam: list[tuple[ObjetoParaEmbedar, str, str]] = []
    for item, texto, hash_ in preparados:
        if existentes.get((item.fonte, item.id_na_fonte)) == hash_:
            resultado.ja_atuais += 1
        else:
            faltam.append((item, texto, hash_))
    conhecidos = _por_hash(sessao, config, {h for _, _, h in faltam})
    reaproveitados = [(i, h, conhecidos[h]) for i, _, h in faltam if h in conhecidos]
    _gravar(sessao, config, reaproveitados)
    resultado.reaproveitados = len(reaproveitados)
    sessao.commit()
    a_chamar = [(i, t, h) for i, t, h in faltam if h not in conhecidos]

    seguidas = chamadas = processados = 0
    calculados: dict[str, list[float]] = {}
    while processados < len(a_chamar) and resultado.motivo_parada is None:
        if chamadas >= maximo:
            resultado.motivo_parada = "limite da rodada"
            break
        lote = a_chamar[processados : processados + min(config.lote, maximo - chamadas)]
        estimativa = estimar_embedding([t for _, t, h in lote if h not in calculados], config)
        momento = agora()
        mes_ia = gasto_do_mes(sessao, momento)
        mes_emb = gasto_embeddings_do_mes(sessao, momento, config.modelo)
        sessao.commit()  # nada aberto durante as chamadas ao Bedrock
        if (
            mes_ia + estimativa > config.teto_mensal_ia_usd
            or mes_emb + estimativa > config.teto_mensal_usd
        ):
            logger.error(
                "teto_embeddings_atingido",
                extra={
                    "gasto_mes_ia_usd": str(mes_ia),
                    "gasto_mes_embeddings_usd": str(mes_emb),
                    "estimativa_usd": str(estimativa),
                },
            )
            resultado.teto = True
            resultado.motivo_parada = "teto mensal"
            break
        gravar: list[tuple[ObjetoParaEmbedar, str, list[float]]] = []
        tokens = latencia = textos = 0
        for item, texto, hash_ in lote:
            processados += 1
            if hash_ in calculados:
                gravar.append((item, hash_, calculados[hash_]))
                resultado.reaproveitados += 1
                continue
            chamadas += 1
            try:
                embedding = provedor.embedar(texto)
            except Exception as erro:  # rede, permissão, throttling: conta e segue
                resultado.falhas += 1
                seguidas += 1
                logger.warning(
                    "embedding_falhou",
                    extra={
                        "fonte": item.fonte,
                        "id_na_fonte": item.id_na_fonte,
                        "erro": repr(erro),
                    },
                )
                if seguidas >= FALHAS_SEGUIDAS_MAX:
                    resultado.motivo_parada = "falhas seguidas"
                    break
                continue
            seguidas = 0
            calculados[hash_] = embedding.vetor
            gravar.append((item, hash_, embedding.vetor))
            tokens += embedding.tokens
            latencia += embedding.latencia_ms
            textos += 1
        _gravar(sessao, config, gravar)
        if textos:
            resultado.custo_usd += _registrar_gasto(sessao, config, textos, tokens, latencia)
        resultado.novos += textos
        resultado.tokens += tokens
        sessao.commit()
    resultado.pendentes = len(a_chamar) - processados
    return resultado
