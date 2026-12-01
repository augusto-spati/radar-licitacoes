"""Mede a arbitragem de conflitos nos editais de `evals/` (pré-requisito para ligar
`[arbitragem_conflitos] ativa = true`).

A extração vem das respostas gravadas do modelo padrão (replay, sem custo). Para cada campo que
decide o veredito e ficou em conflito, faz o pedido da arbitragem (o mesmo que o pipeline monta)
e compara a escolha com o gabarito de referência arbitrado (`evals/referencia/`):

- resolvido certo: o candidato escolhido tem o valor do gabarito;
- resolvido ERRADO: escolheu um valor que o gabarito não tem (o risco que importa);
- ambíguo, recusada (escolha inválida em código) ou falha: fica como hoje (o mais restritivo e
  `verificar`);
- sem gabarito: o gabarito não traz o campo, ou nenhum candidato tem o valor dele.

Mostra também quantas vezes o mais restritivo (o que fica hoje) já era o valor do gabarito. As
respostas do árbitro ficam em `evals/respostas/<modelo>/` (cache por hash: repetir não paga).

Uso:
    uv run python scripts/medir_arbitragem.py --dry-run
    uv run python scripts/medir_arbitragem.py --modo gravar --teto-usd 1.0 --saida medida.md
    uv run python scripts/medir_arbitragem.py            # replay das respostas gravadas
"""

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

from radar.analise.arbitragem import (
    Conflito,
    arbitrar_conflitos,
    carregar_config_arbitragem,
    em_conflito,
    montar_pedido,
    rotulo,
)
from radar.analise.cache import CacheArquivos, ProvedorComCache
from radar.analise.custos import TetoAtingido, estimar
from radar.analise.evals import Gabarito, _gabaritos, ler_texto
from radar.analise.exigencias import (
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    Subcontratacao,
    ValorEvidencia,
)
from radar.analise.extrator import extrair_exigencias
from radar.analise.provedor import Pedido, ProvedorRoteado, carregar_config_ia

RAIZ = Path(__file__).resolve().parent.parent
# Conflitos nos campos decisivos que `em_conflito` deixa de fora (candidato sem número conferido,
# divergência de comunicado, só de comunicado): ficam como hoje, sem chamar o árbitro.
FORA: list[str] = []
_DECISIVOS = (
    "capital_social_minimo",
    "patrimonio_liquido_minimo",
    "garantia_proposta_percentual",
    "garantia_contratual_percentual",
    "visita_tecnica",
    "consorcio",
    "me_epp",
    "subcontratacao",
)


def todos_em_conflito(exigencias: Exigencias) -> list[str]:
    campos = [c for c in _DECISIVOS if getattr(getattr(exigencias, c), "conflito", False)]
    return campos + [f"indice_{i.indice}" for i in exigencias.indices_contabeis if i.conflito]


TOLERANCIA = Decimal("0.01")


def _perto(a: Decimal | None, b: Decimal | None) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= abs(b) * TOLERANCIA if b else a == 0


def do_gabarito(exigencias: Exigencias, campo: str) -> Any:
    if campo.startswith("indice_"):
        sigla = campo.removeprefix("indice_")
        return next((i for i in exigencias.indices_contabeis if i.indice == sigla), None)
    return getattr(exigencias, campo)


def mesmo_valor(candidato: Any, esperado: Any) -> bool:
    if esperado is None:
        return False
    if isinstance(candidato, IndiceContabil):
        return _perto(candidato.numero, esperado.numero)
    if isinstance(candidato, Subcontratacao):
        if candidato.valor != esperado.valor:
            return False
        teto = getattr(esperado, "percentual_maximo", None)
        return (
            teto is None
            or candidato.percentual_maximo is None
            or _perto(candidato.percentual_maximo, teto)
        )
    if isinstance(candidato, CategoriaEvidencia):
        return bool(candidato.valor == esperado.valor)
    assert isinstance(candidato, ValorEvidencia)
    return _perto(candidato.numero, esperado.numero) or (
        candidato.percentual is not None and _perto(candidato.percentual, esperado.percentual)
    )


@dataclass
class Linha:
    edital: str
    conjunto: str
    campo: str
    candidatos: list[str]
    gabarito: str
    restritivo_certo: bool
    algum_certo: bool
    desfecho: str
    escolhido: str = ""
    certo: bool | None = None
    motivo: str = ""


def _texto_esperado(campo: str, esperado: Any) -> str:
    return "ausente" if esperado is None else rotulo(campo, esperado)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--raiz", type=Path, default=RAIZ / "evals")
    parser.add_argument("--modo", choices=("replay", "gravar"), default="replay")
    parser.add_argument("--teto-usd", type=Decimal, default=Decimal("1.0"))
    parser.add_argument("--modelo-extracao", default=None)
    parser.add_argument("--modelo", default=None, help="árbitro (padrão: o do ia.toml)")
    parser.add_argument("--saida", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true", help="só conta pedidos e estima")
    args = parser.parse_args()

    caminho_ia = RAIZ / "config" / "ia.toml"
    config_ia = carregar_config_ia(caminho_ia)
    config = replace(carregar_config_arbitragem(caminho_ia, config_ia), ativa=True)
    if args.modelo:
        config = replace(config, modelo=args.modelo)
    preco = config_ia.preco(config.modelo)
    modelo_extracao = args.modelo_extracao or config_ia.modelo_padrao
    cache = CacheArquivos(args.raiz / "respostas")
    extracao = ProvedorComCache(None, cache, "replay", config_ia)

    def teto_da_rodada(pedido: Pedido) -> None:
        previsto = arbitro.custo_usd + estimar(pedido, preco)
        if previsto > args.teto_usd:
            raise TetoAtingido(f"teto da rodada: US$ {previsto:.4f} > US$ {args.teto_usd}")

    real = ProvedorRoteado(config_ia) if args.modo == "gravar" and not args.dry_run else None
    arbitro = ProvedorComCache(real, cache, args.modo, config_ia, teto_da_rodada)

    linhas: list[Linha] = []
    estimado = Decimal(0)
    pedidos = 0
    for _, gabarito in _gabaritos(args.raiz, "referencia"):
        linhas.extend(
            _medir_edital(gabarito, args, config_ia, config, modelo_extracao, extracao, arbitro)
            if not args.dry_run
            else []
        )
        if args.dry_run:
            exigencias = _extrair(gabarito, args.raiz, extracao, modelo_extracao, config_ia)
            for conflito in [] if exigencias is None else em_conflito(exigencias):
                texto = ler_texto(args.raiz, gabarito.edital)
                pedido = montar_pedido(conflito, texto.paginas, config).pedido
                estimado += estimar(pedido, preco)
                pedidos += 1
    if args.dry_run:
        print(f"{pedidos} pedidos; pior caso estimado US$ {estimado:.4f} (sem o raciocínio)")
        return 0
    relatorio = _relatorio(linhas, config.modelo, modelo_extracao, arbitro.custo_usd)
    if args.saida:
        args.saida.write_text(relatorio, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(relatorio)
    return 0


def _extrair(
    gabarito: Gabarito, raiz: Path, provedor: Any, modelo: str, config_ia: Any
) -> Exigencias | None:
    texto = ler_texto(raiz, gabarito.edital)
    try:
        return extrair_exigencias(
            texto.paginas,
            provedor,
            modelo,
            config_ia,
            texto.valor_estimado,
            paginas_de_retificacao=frozenset(texto.paginas_de_retificacao),
            paginas_informativas=frozenset(texto.paginas_informativas),
        ).exigencias
    except Exception as erro:  # resposta ausente no replay: o edital fica de fora
        print(f"{gabarito.edital}: extração indisponível ({type(erro).__name__})", file=sys.stderr)
        return None


def _medir_edital(
    gabarito: Gabarito,
    args: argparse.Namespace,
    config_ia: Any,
    config: Any,
    modelo_extracao: str,
    extracao: Any,
    arbitro: Any,
) -> list[Linha]:
    exigencias = _extrair(gabarito, args.raiz, extracao, modelo_extracao, config_ia)
    if exigencias is None:
        return []
    texto = ler_texto(args.raiz, gabarito.edital)
    conflitos: list[Conflito] = em_conflito(exigencias)
    arbitraveis = {c.campo for c in conflitos}
    FORA.extend(
        f"{gabarito.edital} {campo}"
        for campo in todos_em_conflito(exigencias)
        if campo not in arbitraveis
    )
    antes: dict[str, Linha] = {}
    for conflito in conflitos:
        esperado = do_gabarito(gabarito.exigencias, conflito.campo)
        antes[conflito.campo] = Linha(
            edital=gabarito.edital,
            conjunto=gabarito.conjunto,
            campo=conflito.campo,
            candidatos=[rotulo(conflito.campo, c) for c in conflito.candidatos],
            gabarito=_texto_esperado(conflito.campo, esperado),
            restritivo_certo=mesmo_valor(conflito.evidencia, esperado),
            algum_certo=any(mesmo_valor(c, esperado) for c in conflito.candidatos),
            desfecho="",
        )
    resultado = arbitrar_conflitos(
        exigencias,
        texto.paginas,
        arbitro,
        config_ia,
        replace(config, teto_edital_usd=Decimal(1), teto_mensal_usd=Decimal(1000)),
        lambda: Decimal(0),
        frozenset(texto.paginas_de_retificacao),
        frozenset(texto.paginas_informativas),
    )
    for campo, desfecho in resultado.desfechos:
        linha = antes[campo]
        linha.desfecho = desfecho
        if desfecho == "resolvido":
            novo = do_gabarito(exigencias, campo)
            esperado = do_gabarito(gabarito.exigencias, campo)
            linha.escolhido = rotulo(campo, novo)
            linha.motivo = novo.arbitragem
            linha.certo = mesmo_valor(novo, esperado) if linha.algum_certo else None
    return list(antes.values())


def _relatorio(linhas: list[Linha], modelo: str, extracao: str, custo: Decimal) -> str:
    desfechos = Counter(linha.desfecho for linha in linhas)
    resolvidos = [linha for linha in linhas if linha.desfecho == "resolvido"]
    medidos = [linha for linha in resolvidos if linha.certo is not None]
    certos = sum(1 for linha in medidos if linha.certo)
    errados = sum(1 for linha in medidos if linha.certo is False)
    com_gabarito = [linha for linha in linhas if linha.algum_certo]
    restritivo = sum(1 for linha in com_gabarito if linha.restritivo_certo)
    saida = [
        f"# Arbitragem de conflitos: {modelo} sobre a extração de {extracao}",
        "",
        f"Conflitos nos campos decisivos: {len(linhas) + len(FORA)}; fora da arbitragem"
        f" (candidato sem número conferido, divergência ou só de comunicado): {len(FORA)}"
        + "".join(f"\n- {f}" for f in FORA),
        "",
        "| Arbitrados | Resolvidos | Certos | Errados | Sem gabarito p/ conferir | Ambíguos |"
        " Recusados | Falhas | Custo (US$) |",
        "|---|---|---|---|---|---|---|---|---|",
        f"| {len(linhas)} | {len(resolvidos)} | {certos} | {errados} |"
        f" {len(resolvidos) - len(medidos)} | {desfechos['ambiguo']} | {desfechos['recusada']} |"
        f" {desfechos['falhou'] + desfechos['teto'] + desfechos['sem_cache']} | {custo:.4f} |",
        "",
        f"Conflitos em que algum candidato tem o valor do gabarito: {len(com_gabarito)}; neles,"
        f" o mais restritivo (o que fica hoje) já era o do gabarito em {restritivo}.",
        "",
        "| Edital | Conj. | Campo | Candidatos | Gabarito | Restritivo certo? | Desfecho |"
        " Escolhido | Certo? | Motivo |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for linha in linhas:
        certo = "" if linha.certo is None else ("sim" if linha.certo else "**NÃO**")
        saida.append(
            f"| {linha.edital} | {linha.conjunto} | {linha.campo} | {' / '.join(linha.candidatos)}"
            f" | {linha.gabarito} | {'sim' if linha.restritivo_certo else 'não'} |"
            f" {linha.desfecho} | {linha.escolhido} | {certo} | {linha.motivo.replace('|', '/')} |"
        )
    return "\n".join(saida) + "\n"


if __name__ == "__main__":
    sys.exit(main())
