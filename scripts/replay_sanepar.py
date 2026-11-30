"""Replay da extração nos editais da Sanepar, com o prompt e o pós-processamento atuais.

Para que serve: medir o que não dá para medir com fakes, antes do merge de uma mudança de
prompt ou de guarda. Por edital, o relatório mostra

- os documentos lidos (comunicados, edital, TR, minuta) e as páginas de comunicado com texto;
- os tokens de saída de cada trecho (o maior e a média) e quantos foram cortados em
  `max_tokens` ou vieram inválidos;
- o que o modelo devolveu das páginas de comunicado (campo, valor, número, se é alteração);
- as exigências que entram no veredito e a comparação com o perfil.

NÃO grava nada no banco de análises: lê `edital.bruto` (os anexos que a coleta guardou), baixa
os documentos da Sanepar (2 s entre requisições, User-Agent do projeto) e guarda textos e
respostas numa pasta local. Rodar de novo com a mesma pasta não baixa nem paga de novo.

Uso (precisa de sessão da AWS para o Bedrock e do banco no ambiente, como `radar analisar`):

    RADAR_IA_PROVEDOR=bedrock uv run python scripts/replay_sanepar.py \\
        --editais "OE-306/26,OE-269/26" --saida ../replay-sanepar --teto-usd 0.50

    # sem --editais: os 6 editais da Sanepar analisados mais recentemente
    # --modo replay: só o que já está na pasta (sem Bedrock; falta de resposta aparece no fim)

Custo: cerca de US$ 0,01 a 0,02 por edital no Nova Lite (pior caso US$ 0,06); o teto da
rodada (`--teto-usd`) para antes da chamada que o estouraria. O gasto não entra em
`resposta_llm` (não conta no teto mensal do banco): é uma rodada avulsa, do controlador.

O que olhar no resultado:

1. `saída máx` perto de `max_tokens` (4.096) ou trecho `cortado`: subir `max_tokens` em
   `config/ia.toml` (6.144 ou 8.192) antes do merge, porque em temperatura 0 um trecho que
   corta, corta sempre, e todos os achados dele se perdem.
2. Achados em página de comunicado sem `alteração`: são comuns (não substituem o edital).
   Se o modelo devolve pergunta de licitante ou linha de norma, a regra 20 do prompt não pegou.
3. Os vereditos da OE-306/26 e da OE-269/26 contra o gabarito-rascunho da auditoria.
"""

import argparse
import json
import statistics
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from radar.analise.arquivos_pncp import ArquivoPNCP
from radar.analise.comparacao import Comparacao, comparar
from radar.analise.exigencias import RespostaExtracao
from radar.analise.extrator import Extracao, extrair_exigencias
from radar.analise.normalizacao import ancorar
from radar.analise.perfil import Perfil
from radar.analise.pipeline import PaginasPreparadas, preparar_paginas
from radar.analise.provedor import ConfigIA, ErroProvedor, Pedido, Provedor, Resposta
from radar.analise.trechos import dividir

MAX_EDITAIS_PADRAO = 6
# Saída acima disto está perto do corte (max_tokens = 4.096).
SAIDA_ALTA = 3500


class TetoDaRodada(Exception):
    pass


@dataclass
class Medidor:
    """Provedor que repassa ao interno e guarda, por chamada, tokens e desfecho."""

    interno: Provedor
    saidas: list[int] = field(default_factory=list)
    cortados: int = 0
    falhas: int = 0
    ausentes: int = 0

    def gerar(self, pedido: Pedido) -> Resposta:
        try:
            resposta = self.interno.gerar(pedido)
        except ErroProvedor as erro:
            if "max_tokens" in str(erro):
                self.cortados += 1
            else:
                self.falhas += 1
            if erro.resposta is not None:
                self.saidas.append(erro.resposta.tokens_saida)
            raise
        self.saidas.append(resposta.tokens_saida)
        return resposta


@dataclass(frozen=True)
class ReplayDoEdital:
    edital: str
    documentos: list[tuple[str, str, int]]  # (tipo, título, páginas)
    preparadas: PaginasPreparadas
    extracao: Extracao
    comparacao: Comparacao
    medidor: Medidor
    de_comunicado: list[tuple[str, str, float | None, int, bool]]


def _achados_de_comunicado(
    preparadas: PaginasPreparadas, provedor: Provedor, modelo: str, config: ConfigIA
) -> list[tuple[str, str, float | None, int, bool]]:
    """(campo, valor, número, página, alteração) do que o modelo devolveu nas páginas de
    comunicado. Refaz a ancoragem com as respostas já em cache (não paga de novo)."""
    from radar.analise.exigencias import esquema_resposta
    from radar.analise.extrator import SISTEMA, delimitar

    saida: list[tuple[str, str, float | None, int, bool]] = []
    trechos = dividir(preparadas.paginas, config.caracteres_por_trecho)[: config.max_trechos]
    for trecho in trechos:
        if not any(
            p in preparadas.retificacao
            for p in range(trecho.pagina_inicial, trecho.pagina_final + 1)
        ):
            continue
        pedido = Pedido(
            modelo=modelo,
            sistema=SISTEMA,
            texto=delimitar(trecho.texto),
            esquema=esquema_resposta(),
            max_tokens=config.max_tokens,
            recusar_truncada=True,
        )
        try:
            achados = RespostaExtracao.model_validate_json(provedor.gerar(pedido).texto).achados
        except Exception:  # resposta inválida, cortada ou ausente: já contada pelo medidor
            continue
        ancorados, _ = ancorar(achados, trecho.texto, trecho.pagina_inicial)
        saida.extend(
            (a.achado.campo, a.achado.valor, a.achado.numero, a.pagina, a.alteracao)
            for a in ancorados
            if a.pagina in preparadas.retificacao
        )
    return saida


def replay_do_edital(
    edital: str,
    lidos: list[tuple[ArquivoPNCP, list[str]]],
    provedor: Provedor,
    modelo: str,
    config: ConfigIA,
    perfil: Perfil,
) -> ReplayDoEdital:
    """A extração e a comparação de um edital, como o pipeline faz, sem banco."""
    preparadas = preparar_paginas(lidos)
    medidor = Medidor(provedor)
    extracao = extrair_exigencias(
        preparadas.paginas,
        medidor,
        modelo,
        config,
        None,  # a Sanepar não publica o valor: sai do edital, como em produção
        paginas_de_retificacao=preparadas.retificacao,
        paginas_informativas=preparadas.informativas,
    )
    return ReplayDoEdital(
        edital=edital,
        documentos=[(a.tipo_nome, a.titulo, len(p)) for a, p in lidos],
        preparadas=preparadas,
        extracao=extracao,
        comparacao=comparar(extracao.exigencias, perfil, extracao.incompleta),
        medidor=medidor,
        de_comunicado=_achados_de_comunicado(preparadas, provedor, modelo, config),
    )


def em_markdown(replay: ReplayDoEdital, max_tokens: int) -> str:
    m, e = replay.medidor, replay.extracao
    linhas = [f"## {replay.edital}", ""]
    linhas += [f"- {tipo}: {titulo} ({paginas} p.)" for tipo, titulo, paginas in replay.documentos]
    com_texto = [
        n for n in sorted(replay.preparadas.retificacao) if replay.preparadas.paginas[n - 1].strip()
    ]
    linhas.append(f"- páginas de comunicado com texto: {com_texto or 'nenhuma'}")
    if m.saidas:
        media = statistics.mean(m.saidas)
        altos = sum(1 for s in m.saidas if s >= SAIDA_ALTA)
        linhas.append(
            f"- trechos: {e.trechos}; saída máx: {max(m.saidas)} de {max_tokens}; média:"
            f" {media:.0f}; acima de {SAIDA_ALTA}: {altos}; cortados: {m.cortados};"
            f" outras falhas: {m.falhas}; inválidos: {e.trechos_invalidos}"
        )
    linhas.append(
        f"- achados descartados: {e.achados_descartados}; incompleta: {e.incompleta};"
        f" ficha incompleta: {e.ficha_incompleta}; tokens: {e.tokens_entrada} de entrada,"
        f" {e.tokens_saida} de saída"
    )
    linhas += ["", "Achados em página de comunicado:", ""]
    if not replay.de_comunicado:
        linhas.append("- nenhum")
    for campo, valor, numero, pagina, alteracao in replay.de_comunicado:
        marca = "alteração" if alteracao else "comum"
        linhas.append(f"- p. {pagina} `{campo}` valor={valor!r} número={numero} ({marca})")
    linhas += ["", f"Veredito: **{replay.comparacao.veredito}**", ""]
    linhas += ["| campo | situação | exigido | motivo | p. |", "|---|---|---|---|---|"]
    for item in replay.comparacao.itens:
        exigido = item.exigido.replace("|", "/")[:90]
        motivo = item.motivo.replace("|", "/")[:120]
        linhas.append(f"| {item.campo} | {item.situacao} | {exigido} | {motivo} | {item.pagina} |")
    return "\n".join(linhas) + "\n"


# --- Da linha de comando para baixo: rede, banco e Bedrock ------------------------------------
def _ler_documentos(bruto: dict[str, Any] | None, pasta: Path, edital: str) -> list[Any]:
    """Os documentos do edital como o pipeline os lê; o texto fica em `pasta/textos`."""
    from radar.analise.arquivos_sanepar import DocumentosSanepar, criar_cliente_sanepar
    from radar.analise.extracao import ErroExtracao, status_do_texto
    from radar.analise.pipeline import abrir_documento

    guardado = pasta / "textos" / f"{edital.replace('/', '-')}.json"
    if guardado.exists():
        dados = json.loads(guardado.read_text(encoding="utf-8"))
        return [(ArquivoPNCP(**d["arquivo"]), d["paginas"]) for d in dados]
    documentos = DocumentosSanepar(criar_cliente_sanepar())
    lidos: list[tuple[ArquivoPNCP, list[str]]] = []
    try:
        for arquivo in documentos.listar(bruto):
            dados_pdf, titulo, extrator = abrir_documento(
                documentos.baixar(arquivo.url), arquivo.titulo
            )
            paginas: list[str] = []
            if extrator is not None:
                try:
                    texto = extrator(dados_pdf)
                except ErroExtracao:
                    texto = None
                if texto is not None and status_do_texto(texto) == "extraido":
                    paginas = texto.paginas
            lidos.append(
                (ArquivoPNCP(arquivo.sequencial, titulo, arquivo.tipo_nome, arquivo.url), paginas)
            )
        if documentos.comunicados_nao_lidos:
            print(
                f"aviso: {edital} tem {documentos.comunicados_nao_lidos} comunicado(s) fora das"
                " vagas",
                file=sys.stderr,
            )
    finally:
        documentos.fechar()
    guardado.parent.mkdir(parents=True, exist_ok=True)
    guardado.write_text(
        json.dumps(
            [{"arquivo": a.__dict__, "paginas": p} for a, p in lidos], ensure_ascii=False, indent=1
        ),
        encoding="utf-8",
    )
    return lidos


def _editais(sessao: Any, pedidos: list[str]) -> list[str]:
    from sqlalchemy import select

    from radar.analise.modelos import AnaliseEdital

    if pedidos:
        return pedidos
    linhas = sessao.execute(
        select(AnaliseEdital.id_na_fonte)
        .where(AnaliseEdital.fonte == "sanepar")
        .order_by(AnaliseEdital.criada_em.desc())
        .limit(MAX_EDITAIS_PADRAO * 3)
    ).scalars()
    return list(dict.fromkeys(linhas))[:MAX_EDITAIS_PADRAO]


def main() -> int:
    from radar.analise import (
        CacheArquivos,
        ProvedorBedrock,
        ProvedorComCache,
        RespostaAusente,
        carregar_config_ia,
        carregar_perfil_de,
    )
    from radar.cli import _criar_sessao
    from radar.comum.config import obter_config
    from radar.editais import bruto_do_edital

    argumentos = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    argumentos.add_argument("--editais", default="", help='ids da Sanepar: "OE-306/26,OE-269/26"')
    argumentos.add_argument("--saida", type=Path, default=Path("replay-sanepar"))
    argumentos.add_argument("--modo", choices=("gravar", "replay"), default="gravar")
    argumentos.add_argument("--teto-usd", type=Decimal, default=Decimal("0.50"))
    argumentos.add_argument("--modelo", default=None)
    opcoes = argumentos.parse_args()

    ambiente = obter_config()
    config = carregar_config_ia(ambiente.config_ia)
    modelo = opcoes.modelo or config.modelo_padrao
    perfil = carregar_perfil_de(ambiente.config_perfil)
    interno = None
    if opcoes.modo == "gravar":
        if ambiente.ia_provedor != "bedrock":
            print("modo gravar chama o modelo: defina RADAR_IA_PROVEDOR=bedrock", file=sys.stderr)
            return 2
        interno = ProvedorBedrock(config)

    def teto(_pedido: Pedido) -> None:
        if provedor.custo_usd >= opcoes.teto_usd:
            raise TetoDaRodada(f"teto de US$ {opcoes.teto_usd} atingido")

    provedor = ProvedorComCache(
        interno, CacheArquivos(opcoes.saida / "respostas"), opcoes.modo, config, teto
    )
    pedidos = [e.strip() for e in opcoes.editais.split(",") if e.strip()]
    partes = [f"# Replay da Sanepar ({modelo})\n"]
    codigo = 0
    with _criar_sessao() as sessao:
        editais = _editais(sessao, pedidos)
        brutos = {e: bruto_do_edital(sessao, "sanepar", e) for e in editais}
    for edital in editais:
        try:
            lidos = _ler_documentos(brutos[edital], opcoes.saida, edital)
            if not any(paginas for _, paginas in lidos):
                partes.append(f"## {edital}\n\nsem documentos com texto\n")
                continue
            replay = replay_do_edital(edital, lidos, provedor, modelo, config, perfil)
            partes.append(em_markdown(replay, config.max_tokens))
        except RespostaAusente as erro:
            partes.append(
                f"## {edital}\n\nresposta ausente no cache ({erro.chave}): rode com --modo gravar\n"
            )
            codigo = 1
        except TetoDaRodada as erro:
            partes.append(f"## {edital}\n\n{erro}\n")
            codigo = 1
            break
    partes.append(
        f"\nGasto desta rodada: US$ {provedor.custo_usd:.4f} em {provedor.chamadas_reais}"
        " chamadas reais.\n"
    )
    relatorio = "\n".join(partes)
    opcoes.saida.mkdir(parents=True, exist_ok=True)
    (opcoes.saida / "relatorio.md").write_text(relatorio, encoding="utf-8")
    print(relatorio)
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
