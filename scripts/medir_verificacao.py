"""Mede a verificação cruzada nos gabaritos de `evals/` com o Bedrock de verdade (pré-requisito
para ligar `[verificacao] ativa = true`).

Para cada evidência crítica de cada gabarito, faz a pergunta às cegas ao modelo da verificação
(o mesmo pedido que o pipeline monta) e compara a leitura, em código, com dois valores:

- o do gabarito: `confirmada` é acerto; `divergente` é falso alarme (se o gabarito estiver
  certo: só vale com `conferido: true`); sem selo é o que a verificação não conseguiu dizer;
- um valor errado de propósito (número x 1,5, outra categoria): `divergente` é erro pego;
  `confirmada` é FALSO CONFIRMADO, o erro que o selo não pode ter.

O pedido não leva o valor, então a mesma resposta serve às duas comparações: uma chamada por
item. As respostas ficam em `evals/respostas_verificacao/` (cache por hash: repetir não paga).

Uso (perfil AWS com acesso ao Bedrock em us-east-2):
    uv run python scripts/medir_verificacao.py --dry-run
    AWS_PROFILE=radar uv run python scripts/medir_verificacao.py --teto-usd 0.20
"""

import argparse
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from radar.analise.cache import CacheArquivos, ProvedorComCache
from radar.analise.custos import TetoAtingido, estimar
from radar.analise.evals import Gabarito, ler_texto
from radar.analise.exigencias import CategoriaEvidencia
from radar.analise.provedor import Pedido, ProvedorBedrock, carregar_config_ia
from radar.analise.verificacao import (
    ItemVerificavel,
    RespostaVerificacao,
    avaliar_resposta,
    carregar_config_verificacao,
    familia,
    montar_pedido,
    verificaveis,
)

RAIZ = Path(__file__).resolve().parent.parent
OPCOES = {
    "visita_tecnica": ("obrigatoria", "facultativa", "nao_exigida"),
    "consorcio": ("vedado", "permitido"),
    "me_epp": ("exclusiva", "cota", "ampla"),
    "subcontratacao": ("vedada", "parcial", "permitida"),
}
FATOR_ERRADO = Decimal("1.5")


def errado(item: ItemVerificavel) -> ItemVerificavel:
    """O mesmo item com um valor errado de propósito."""
    e = item.evidencia
    if isinstance(e, CategoriaEvidencia):
        outra = next(o for o in OPCOES[item.campo] if o != e.valor)
        return ItemVerificavel(item.campo, e.model_copy(update={"valor": outra}))
    mudancas = {
        nome: getattr(e, nome) * FATOR_ERRADO
        for nome in ("numero", "percentual", "quantidade")
        if getattr(e, nome, None) is not None
    }
    return ItemVerificavel(item.campo, e.model_copy(update=mudancas))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--raiz", type=Path, default=RAIZ / "evals")
    parser.add_argument("--teto-usd", type=Decimal, default=Decimal("0.20"))
    parser.add_argument("--dry-run", action="store_true", help="só conta pedidos e estima")
    args = parser.parse_args()

    caminho_ia = RAIZ / "config" / "ia.toml"
    config_ia = carregar_config_ia(caminho_ia)
    config = replace(carregar_config_verificacao(caminho_ia, config_ia), ativa=True)
    if familia(config.modelo) == familia(config_ia.modelo_padrao):
        print(f"modelo da verificação da mesma família da extração: {config.modelo}")
        return 2
    preco = config_ia.preco(config.modelo)

    gabaritos = sorted((args.raiz / "gabarito").glob("*.json"))
    plano: list[tuple[str, bool, ItemVerificavel, Pedido, str]] = []
    for caminho in gabaritos:
        gabarito = Gabarito.model_validate_json(caminho.read_text(encoding="utf-8"))
        paginas = ler_texto(args.raiz, gabarito.edital).paginas
        for item in verificaveis(gabarito.exigencias):
            montado = montar_pedido(item, paginas, config)
            plano.append((caminho.stem, gabarito.conferido, item, montado.pedido, montado.enviado))
    estimado = sum((estimar(p, preco) for _, _, _, p, _ in plano), Decimal(0))
    conferidos = len({slug for slug, conferido, *_ in plano if conferido})
    print(
        f"{len(plano)} pedidos em {len(gabaritos)} gabaritos ({conferidos} conferidos);"
        f" pior caso estimado US$ {estimado:.4f}; teto US$ {args.teto_usd}; modelo {config.modelo}"
    )
    if args.dry_run:
        return 0

    cache = CacheArquivos(args.raiz / "respostas_verificacao")
    provedor: ProvedorComCache

    def guarda(pedido: Pedido) -> None:
        if provedor.custo_usd + estimar(pedido, preco) > args.teto_usd:
            raise TetoAtingido(f"teto da medição: US$ {provedor.custo_usd:.4f} gastos")

    provedor = ProvedorComCache(ProvedorBedrock(config_ia), cache, "gravar", config_ia, guarda)
    real: dict[str, Counter[str]] = defaultdict(Counter)
    plantado: dict[str, Counter[str]] = defaultdict(Counter)
    for slug, _conferido, item, pedido, enviado in plano:
        campo = "indice_contabil" if item.indice else item.campo
        try:
            lida = RespostaVerificacao.model_validate_json(provedor.gerar(pedido).texto)
        except TetoAtingido as erro:
            print(f"parou: {erro}")
            break
        except Exception as erro:  # resposta inválida, modelo fora do ar: registra e segue
            print(f"{slug} {campo}: falhou ({type(erro).__name__})")
            real[campo]["falhou"] += 1
            continue
        real[campo][avaliar_resposta(item, lida, enviado) or "sem_selo"] += 1
        plantado[campo][avaliar_resposta(errado(item), lida, enviado) or "sem_selo"] += 1

    print()
    print("| campo | itens | confirmada | divergente (falso alarme) | sem selo | falhou |"
          " erro pego | FALSO CONFIRMADO |")  # fmt: skip
    print("|---|---|---|---|---|---|---|---|")
    for campo in sorted(real):
        r, p = real[campo], plantado[campo]
        print(
            f"| {campo} | {sum(r.values())} | {r['confirmada']} | {r['divergente']} |"
            f" {r['sem_selo']} | {r['falhou']} | {p['divergente']} | {p['confirmada']} |"
        )
    print(f"\ngasto real: US$ {provedor.custo_usd:.4f} em {provedor.chamadas_reais} chamadas")
    if conferidos < len(gabaritos):
        print("aviso: gabarito com `conferido: false` não serve de verdade para falso alarme")
    return 0


if __name__ == "__main__":
    sys.exit(main())
