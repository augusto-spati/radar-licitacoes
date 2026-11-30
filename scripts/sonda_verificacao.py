"""Sonda do modo ferramenta do modelo da verificação cruzada (Qwen3 235B), uma chamada.

Confirma, antes de ligar `[verificacao] ativa = true`, que o modelo de `config/ia.toml`
responde in-region em us-east-2 com a ferramenta forçada (`toolChoice`) e devolve um
`toolUse.input` que valida como `RespostaVerificacao` e passa na comparação em código. Mostra os
tipos de bloco da resposta crua (texto, raciocínio, toolUse), o `stopReason` e os tokens.

Custo: ~2 mil tokens de entrada e ~100 de saída, ~US$ 0,001. Uma chamada, sem cache.

Uso (perfil AWS com acesso ao Bedrock em us-east-2):
    AWS_PROFILE=radar uv run python scripts/sonda_verificacao.py

Se o modelo recusar a ferramenta, troque `modo_saida` dele para "json_schema" em
`config/ia.toml` e rode de novo (o esquema já está nas regras do Bedrock).
"""

import json
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

from radar.analise.custos import custo
from radar.analise.exigencias import ValorEvidencia
from radar.analise.provedor import ProvedorBedrock, _criar_cliente, carregar_config_ia
from radar.analise.verificacao import (
    ItemVerificavel,
    RespostaVerificacao,
    avaliar_resposta,
    carregar_config_verificacao,
    montar_pedido,
)

RAIZ = Path(__file__).resolve().parent.parent
# Edital sintético (nenhum dado real): o capital está na página 2.
PAGINAS = [
    "EDITAL DE CONCORRÊNCIA. Objeto: execução de rede de esgoto.",
    "8.3 Qualificação econômico-financeira: comprovação de capital social mínimo de"
    " R$ 250.000,00 (duzentos e cinquenta mil reais), registrado na Junta Comercial.",
    "9. Da visita técnica: facultativa.",
]


class Espiao:
    """Guarda a resposta crua do Converse."""

    def __init__(self, cliente: Any) -> None:
        self.cliente = cliente
        self.bruto: dict[str, Any] = {}

    def converse(self, **argumentos: Any) -> dict[str, Any]:
        self.bruto = self.cliente.converse(**argumentos)
        return self.bruto


def main() -> int:
    caminho = RAIZ / "config" / "ia.toml"
    config_ia = carregar_config_ia(caminho)
    config = replace(carregar_config_verificacao(caminho, config_ia), ativa=True)
    print(f"modelo {config.modelo}, modo {config_ia.preco(config.modelo).modo_saida}")
    item = ItemVerificavel(
        "capital_social_minimo", ValorEvidencia(numero=Decimal("250000"), trecho="", pagina=2)
    )
    montado = montar_pedido(item, PAGINAS, config)
    espiao = Espiao(_criar_cliente(config_ia.regiao))
    try:
        resposta = ProvedorBedrock(config_ia, cliente=espiao).gerar(montado.pedido)
    except Exception as erro:
        print(f"falhou: {type(erro).__name__}: {erro}")
        if espiao.bruto:
            print(json.dumps(espiao.bruto.get("output", {}), ensure_ascii=False, indent=2))
        return 1
    blocos = espiao.bruto.get("output", {}).get("message", {}).get("content", [])
    print("blocos:", [next(iter(b)) for b in blocos])
    print("stopReason:", espiao.bruto.get("stopReason"))
    gasto = custo(resposta, config_ia.preco(config.modelo))
    print(
        f"tokens: {resposta.tokens_entrada} + {resposta.tokens_saida}, latência"
        f" {resposta.latencia_ms} ms, US$ {gasto:.6f}"
    )
    print("resposta:", resposta.texto)
    lida = RespostaVerificacao.model_validate_json(resposta.texto)
    marca = avaliar_resposta(item, lida, montado.enviado) or "sem selo"
    print(f"comparação em código: {marca} (esperado: confirmada)")
    return 0 if marca == "confirmada" else 1


if __name__ == "__main__":
    sys.exit(main())
