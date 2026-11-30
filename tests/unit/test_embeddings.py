import io
import json
import math
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from radar.analise.embeddings import (
    ConfigEmbeddings,
    ProvedorTitan,
    carregar_config_embeddings,
    custo_embedding,
    estimar_embedding,
    hash_texto,
    normalizar,
    texto_do_objeto,
)
from radar.editais.talvez import pontuar

RAIZ = Path(__file__).resolve().parents[2]


def _config(**mudancas: Any) -> ConfigEmbeddings:
    base = ConfigEmbeddings(
        modelo="amazon.titan-embed-text-v2:0",
        dimensao=256,
        entrada_usd_mtok=Decimal("0.02"),
        teto_mensal_usd=Decimal("0.10"),
        teto_mensal_ia_usd=Decimal("10"),
        max_por_rodada=2000,
        janela_dias=30,
        max_caracteres=2000,
        lote=50,
        minimo_rotulos_centroides=20,
    )
    return replace(base, **mudancas)


class BedrockFalso:
    """Só `invoke_model`; devolve um vetor sem normalizar para provar a norma refeita."""

    def __init__(self, dimensao: int = 256, tokens: int = 12) -> None:
        self.dimensao = dimensao
        self.tokens = tokens
        self.chamadas: list[dict[str, Any]] = []

    def invoke_model(self, **kwargs: Any) -> dict[str, Any]:
        self.chamadas.append(kwargs)
        corpo = {"embedding": [2.0] * self.dimensao, "inputTextTokenCount": self.tokens}
        return {"body": io.BytesIO(json.dumps(corpo).encode())}


def test_config_do_repositorio_e_titan_in_region() -> None:
    config = carregar_config_embeddings(RAIZ / "config" / "ia.toml")

    assert config.modelo == "amazon.titan-embed-text-v2:0"
    assert config.dimensao == 256
    assert config.entrada_usd_mtok == Decimal("0.02")
    assert config.teto_mensal_usd <= config.teto_mensal_ia_usd


@pytest.mark.parametrize(
    ("trecho", "erro"),
    [
        ('modelo = "us.amazon.titan-embed-text-v2:0"', "cross-region"),
        ("dimensao = 300", "dimensao"),
        ("teto_mensal_usd = 50.0", "teto"),
    ],
)
def test_config_recusa_cross_region_dimensao_e_teto(
    tmp_path: Path, trecho: str, erro: str
) -> None:
    texto = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    chave = trecho.split(" = ")[0]
    inicio = texto.index("[embeddings]")
    secao = texto[inicio:]
    linha = next(li for li in secao.splitlines() if li.startswith(f"{chave} = "))
    caminho = tmp_path / "ia.toml"
    caminho.write_text(texto[:inicio] + secao.replace(linha, trecho), encoding="utf-8")

    with pytest.raises(ValueError, match=erro):
        carregar_config_embeddings(caminho)


def test_titan_pede_256_normalizado_e_devolve_norma_1() -> None:
    falso = BedrockFalso()
    provedor = ProvedorTitan(_config(), cliente=falso)

    embedding = provedor.embedar("Obras de esgotamento sanitário")

    chamada = falso.chamadas[0]
    assert chamada["modelId"] == "amazon.titan-embed-text-v2:0"
    assert json.loads(chamada["body"]) == {
        "inputText": "Obras de esgotamento sanitário",
        "dimensions": 256,
        "normalize": True,
    }
    assert len(embedding.vetor) == 256
    assert math.isclose(math.sumprod(embedding.vetor, embedding.vetor), 1.0)
    assert embedding.tokens == 12


def test_titan_recusa_dimensao_errada_e_regiao_fora() -> None:
    with pytest.raises(ValueError, match="dimensão"):
        ProvedorTitan(_config(), cliente=BedrockFalso(dimensao=512)).embedar("x")
    with pytest.raises(ValueError, match="região"):
        ProvedorTitan(_config(), cliente=BedrockFalso(), regiao="us-east-1")


def test_texto_hash_e_custo() -> None:
    assert texto_do_objeto("  Rede \n de   esgoto ", 9) == "Rede de e"
    assert hash_texto("a") == hash_texto("a") != hash_texto("b")
    assert custo_embedding(1_000_000, _config()) == Decimal("0.02")
    # 300 caracteres = 100 tokens no pior caso.
    assert estimar_embedding(["x" * 300], _config()) == Decimal("0.000002")


def _v(*valores: float) -> list[float]:
    return normalizar(valores)


def test_pontuar_vizinho_ordena_e_diz_o_parecido() -> None:
    positivos = {("pncp", "rede"): _v(1, 0, 0), ("pncp", "perdas"): _v(0, 1, 0)}
    candidatos = {
        ("pncp", "perto"): _v(0.9, 0.1, 0),
        ("pncp", "longe"): _v(0, 0, 1),
        ("pncp", "meio"): _v(0.1, 0.7, 0.7),
    }

    pontos = pontuar(candidatos, positivos, {}, "vizinho")

    assert [p.chave[1] for p in pontos] == ["perto", "meio", "longe"]
    assert pontos[0].parecido == ("pncp", "rede")
    assert pontos[1].parecido == ("pncp", "perdas")
    assert math.isclose(pontos[0].score, pontos[0].similaridade)


def test_pontuar_desconta_quem_fica_mais_perto_de_nao_vamos() -> None:
    positivos = {("pncp", "rede"): _v(1, 0, 0)}
    negativos = {("pncp", "almox"): _v(0, 1, 0)}
    candidatos = {("pncp", "a"): _v(0.6, 0.8, 0), ("pncp", "b"): _v(0.6, 0, 0.8)}

    pontos = pontuar(candidatos, positivos, negativos, "vizinho")

    # Mesma similaridade com o positivo (0,6); "a" é 0,8 parecido com o "não vamos".
    assert [p.chave[1] for p in pontos] == ["b", "a"]
    assert math.isclose(pontos[1].score, 0.6 - (0.8 - 0.6))
    assert math.isclose(pontos[0].score, 0.6)


def test_pontuar_centroides_e_sem_positivos() -> None:
    positivos = {("pncp", "p1"): _v(1, 0), ("pncp", "p2"): _v(0.8, 0.6)}
    negativos = {("pncp", "n1"): _v(0, 1)}
    candidatos = {("pncp", "c"): _v(1, 0)}

    (ponto,) = pontuar(candidatos, positivos, negativos, "centroides")
    centro = normalizar([1.8, 0.6])

    assert math.isclose(ponto.score, centro[0] - 0.0)
    assert ponto.parecido == ("pncp", "p1")
    assert pontuar(candidatos, {}, negativos, "vizinho") == []
