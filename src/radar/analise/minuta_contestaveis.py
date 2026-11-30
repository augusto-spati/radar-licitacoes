"""Minuta de impugnação / pedido de esclarecimento, por template (sem LLM).

O texto sai só de três lugares: as frases fixas deste arquivo, as entradas do catálogo
(`config/catalogo_contestaveis.toml`) e os trechos literais do edital. Os trechos do edital vão
sempre em linha de citação (`> ...`); todo o resto passa pelo validador, que reprova qualquer
artigo, súmula ou acórdão que não esteja no catálogo.
"""

from dataclasses import dataclass
from datetime import date

from radar.analise.contestaveis import (
    Catalogo,
    Contestaveis,
    Evidencia,
    PontoContestavel,
    citacoes_fora_do_catalogo,
)

CABECALHO = "Rascunho — revisão jurídica obrigatória antes de protocolar"
_ROTULO_REGIME = {
    "14133": "Lei nº 14.133/2021",
    "13303-analogia": (
        "Lei nº 13.303/2016 e regulamento interno de licitações do órgão; os dispositivos da"
        " Lei nº 14.133/2021 são invocados por analogia"
    ),
}
_FORCA = {"forte": "forte", "media": "média", "fraca": "fraca"}


class CitacaoForaDoCatalogo(ValueError):
    """A minuta montada traria citação que não está no catálogo: não sai."""

    def __init__(self, citacoes: list[str]) -> None:
        super().__init__(f"citação fora do catálogo: {', '.join(citacoes)}")
        self.citacoes = citacoes


@dataclass(frozen=True)
class DadosMinuta:
    """O que identifica o edital na minuta."""

    orgao_nome: str
    identificacao: str
    objeto: str
    link: str | None = None


def _citar(texto: str) -> str:
    """Texto do edital numa linha de citação: fora do alcance do validador, e sem quebrar o
    bloco (uma linha só)."""
    return f"> {' '.join(texto.split())}"


def _data(dia: date) -> str:
    return dia.strftime("%d/%m/%Y")


def _evidencia(evidencia: Evidencia) -> list[str]:
    onde = f"página {evidencia.pagina}" if evidencia.pagina else "página não informada"
    linhas = [f"Trecho do edital ({onde}):", ""]
    if evidencia.documento:
        # O título do documento também é texto de fora: vai citado.
        linhas = ["Documento:", "", _citar(evidencia.documento), "", *linhas]
    return [*linhas, _citar(evidencia.trecho or "(sem trecho)"), ""]


def _ponto(numero: int, ponto: PontoContestavel) -> list[str]:
    linhas = [f"### {numero}. {ponto.titulo}", ""]
    linhas.append(f"Força estimada da tese: {_FORCA[ponto.forca]}.")
    linhas.append("")
    for evidencia in ponto.evidencias:
        linhas.extend(_evidencia(evidencia))
    linhas.extend([ponto.argumento, ""])
    verificados = [f for f in ponto.fundamentos if f.status == "verificado"]
    secundarios = [f for f in ponto.fundamentos if f.status != "verificado"]
    if verificados:
        linhas.append("Fundamento (conferido na fonte oficial):")
        linhas.append("")
        for f in verificados:
            analogia = " (por analogia)" if f.por_analogia else ""
            linhas.append(f"- {f.texto}{analogia}: {f.resumo}")
        linhas.append("")
    if secundarios:
        linhas.append(
            "A conferir no inteiro teor antes de citar (o Radar NÃO verificou o texto integral;"
            " apague o que não for conferido):"
        )
        linhas.append("")
        for f in secundarios:
            analogia = " (por analogia)" if f.por_analogia else ""
            linhas.append(f"- {f.texto}{analogia}: {f.resumo}")
        linhas.append("")
    return linhas


def _secao(titulo: str, pontos: list[PontoContestavel], inicio: int) -> list[str]:
    if not pontos:
        return []
    linhas = [f"## {titulo}", ""]
    for deslocamento, ponto in enumerate(pontos):
        linhas.extend(_ponto(inicio + deslocamento, ponto))
    return linhas


def gerar_minuta(
    contestaveis: Contestaveis,
    dados: DadosMinuta,
    catalogo: Catalogo,
    hoje: date,
) -> str | None:
    """A minuta em Markdown; `None` se não há ponto contestável.

    Levanta `CitacaoForaDoCatalogo` se o texto montado trouxer citação
    que o catálogo não tem.
    """
    if not contestaveis.pontos:
        return None
    firmes = [p for p in contestaveis.pontos if not p.condicional]
    esclarecimentos = [p for p in firmes if p.tipo_pedido == "esclarecimento"]
    impugnacoes = [p for p in firmes if p.tipo_pedido == "impugnacao"]
    condicionais = [p for p in contestaveis.pontos if p.condicional]
    prazo = contestaveis.prazo

    linhas = [
        f"# {CABECALHO}",
        "",
        "Este texto foi montado automaticamente pelo Radar a partir de um catálogo fechado de"
        " teses e dos trechos extraídos do edital por IA. Não é peça pronta: confira cada trecho"
        " no edital, cada citação na fonte e o prazo no próprio edital. A decisão de impugnar e"
        " a assinatura são da empresa.",
        "",
        f"Catálogo: versão {contestaveis.versao_catalogo}. Gerado em {_data(hoje)}.",
        "",
        "---",
        "",
        "Ao órgão licitante:",
        "",
        _citar(dados.orgao_nome),
        "",
        "Edital:",
        "",
        _citar(dados.identificacao),
        "",
        "Objeto:",
        "",
        _citar(dados.objeto),
        "",
    ]
    if dados.link:
        linhas.extend(["Página do edital:", "", _citar(dados.link), ""])
    linhas.extend(
        [
            f"Regime jurídico considerado: {_ROTULO_REGIME[contestaveis.regime]}.",
            "",
            "[RAZÃO SOCIAL DA EMPRESA], inscrita no CNPJ sob o nº [CNPJ], por seu representante"
            " legal, vem apresentar o que segue.",
            "",
        ]
    )
    if prazo.data_limite is not None:
        situacao = "PRAZO ESTIMADO JÁ VENCIDO. " if prazo.vencido else ""
        linhas.extend(
            [
                f"Prazo-limite estimado para protocolar: {_data(prazo.data_limite)}"
                f" ({prazo.dias_uteis_antes} dias úteis antes da abertura)."
                f" {situacao}{prazo.aviso}",
                "",
            ]
        )
    else:
        linhas.extend([f"Prazo-limite: data de abertura não informada. {prazo.aviso}", ""])

    linhas.extend(_secao("Pedido de esclarecimento", esclarecimentos, 1))
    linhas.extend(_secao("Impugnação", impugnacoes, 1 + len(esclarecimentos)))
    if firmes:
        linhas.extend(
            [
                "## Pedido",
                "",
                "Diante do exposto, requer-se o recebimento desta manifestação, a resposta aos"
                " pontos acima e, acolhidos os pontos de impugnação, a retificação do edital com"
                " a reabertura do prazo de apresentação das propostas.",
                "",
                "[Local e data]",
                "",
                "[Nome e assinatura do representante legal]",
                "",
            ]
        )
    linhas.extend(
        _secao(
            "Pontos a verificar antes de protocolar (não fazem parte do pedido)",
            condicionais,
            1 + len(firmes),
        )
    )
    texto = "\n".join(linhas).rstrip() + "\n"
    fora = citacoes_fora_do_catalogo(texto, catalogo)
    if fora:
        raise CitacaoForaDoCatalogo(fora)
    return texto
