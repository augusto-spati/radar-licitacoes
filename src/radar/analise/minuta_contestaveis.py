"""Minuta de impugnação / pedido de esclarecimento, por template (sem LLM).

O texto sai só de três lugares: as frases fixas deste arquivo, as entradas do catálogo
(`config/catalogo_contestaveis.toml`) e os trechos literais do edital. Tudo o que vem de fora
(trecho, nome do órgão, objeto, título do documento) vai em linha de citação (`> ...`); todo o
resto passa pelo validador, que reprova qualquer citação que não esteja no catálogo.

A minuta tem duas partes: o texto a protocolar e, depois de um corte, as notas internas (prazo,
força e origem de cada tese, ressalvas, fundamentos conferidos e a conferir, hipóteses a
conferir), que não se protocolam.
"""

from dataclasses import dataclass
from datetime import date, datetime

from radar.analise.contestaveis import (
    Catalogo,
    Contestaveis,
    Evidencia,
    PontoContestavel,
    Prazo,
    citacoes_fora_do_catalogo,
)

CABECALHO = "Rascunho — revisão jurídica obrigatória antes de protocolar"
CORTE = "NOTAS INTERNAS — NÃO PROTOCOLAR (apague daqui para baixo)"
_ROTULO_REGIME = {
    "lei_14133": "Lei nº 14.133/2021",
    "lei_13303": (
        "Lei nº 13.303/2016 e regulamento interno de licitações da empresa; os dispositivos da"
        " Lei nº 14.133/2021 não regem diretamente a contratação e só são invocados como"
        " argumento por analogia"
    ),
}
_FORCA = {"forte": "forte", "media": "média", "fraca": "fraca"}
_ORIGEM = {
    "lei": "limite escrito na lei que rege a contratação",
    "tcu": "entendimento do tribunal de contas, em geral firmado sob a lei anterior",
    "analogia": "analogia com a lei das licitações da administração direta",
}
_SESSAO = {
    "abertura": "data de abertura do cadastro",
    "encerramento": "encerramento do recebimento das propostas",
    "mais_cedo": "a mais cedo das datas do cadastro",
}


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
    """Texto de fora numa linha de citação: fora do alcance do validador, e sem quebrar o
    bloco (uma linha só)."""
    return f"> {' '.join(texto.split())}"


def _data(dia: date) -> str:
    return dia.strftime("%d/%m/%Y")


def _data_hora(quando: datetime) -> str:
    return quando.strftime("%d/%m/%Y %H:%M")


def _evidencia(evidencia: Evidencia) -> list[str]:
    onde = f"página {evidencia.pagina}" if evidencia.pagina else "página não informada"
    linhas = [f"Trecho do edital ({onde}):", ""]
    if evidencia.documento:
        linhas = ["Documento:", "", _citar(evidencia.documento), "", *linhas]
    return [*linhas, _citar(evidencia.trecho or "(sem trecho)"), ""]


def _ponto(numero: int, ponto: PontoContestavel) -> list[str]:
    linhas = [f"### {numero}. {ponto.titulo}", ""]
    for evidencia in ponto.evidencias:
        linhas.extend(_evidencia(evidencia))
    return [*linhas, ponto.argumento, ""]


def _secao(titulo: str, pontos: list[PontoContestavel], inicio: int) -> list[str]:
    if not pontos:
        return []
    linhas = [f"## {titulo}", ""]
    for deslocamento, ponto in enumerate(pontos):
        linhas.extend(_ponto(inicio + deslocamento, ponto))
    return linhas


def _nota_do_prazo(prazo: Prazo) -> list[str]:
    linhas = ["### Prazo", ""]
    if prazo.data_sessao is not None and prazo.origem_sessao is not None:
        linhas.append(
            f"- Sessão considerada: {_data_hora(prazo.data_sessao)}"
            f" ({_SESSAO[prazo.origem_sessao]}). Confira no edital."
        )
    if prazo.data_limite is None or prazo.data_segura is None:
        linhas.append("- Limite: sem data de sessão conhecida, o Radar não calcula.")
    else:
        contagem = (
            "data lida no edital"
            if prazo.dias_uteis_antes is None
            else f"{prazo.dias_uteis_antes} dias úteis antes da sessão"
        )
        vencido = " PRAZO ESTIMADO JÁ VENCIDO." if prazo.vencido else ""
        linhas.append(f"- Limite estimado: {_data(prazo.data_limite)} ({contagem}).{vencido}")
        linhas.append(f"- Data segura para protocolar: {_data(prazo.data_segura)}.")
    if prazo.fundamento is not None and prazo.origem == "lei":
        linhas.append(f"- Fundamento do prazo: {prazo.fundamento.texto}.")
    linhas.extend([f"- {prazo.aviso}", ""])
    if prazo.evidencia is not None:
        linhas.extend(["Prazo lido no edital:", "", _citar(prazo.evidencia.trecho), ""])
    return linhas


def _nota_do_ponto(numero: int, ponto: PontoContestavel) -> list[str]:
    linhas = [f"### Ponto {numero}: {ponto.titulo}", ""]
    linhas.append(f"- Força estimada da tese: {_FORCA[ponto.forca]}.")
    linhas.append(f"- De onde vem o argumento: {_ORIGEM[ponto.origem]}.")
    linhas.append(f"- O que o Radar viu: {ponto.resumo}")
    if ponto.ressalva:
        linhas.append(
            f"- Ressalva (o que limita a tese; confira antes de protocolar): {ponto.ressalva}"
        )
    for f in ponto.fundamentos:
        analogia = " (argumento por analogia)" if f.por_analogia else ""
        if f.status == "verificado":
            linhas.append(f"- Conferido na fonte oficial: {f.texto}{analogia}. {f.resumo}")
        else:
            linhas.append(
                f"- A conferir no inteiro teor antes de citar (o Radar NÃO leu o texto integral):"
                f" {f.texto}{analogia}. {f.resumo}"
            )
    return [*linhas, ""]


def pontos_da_peca(pontos: list[PontoContestavel]) -> list[PontoContestavel]:
    """Os pontos que entram na minuta: a mesma regra de visibilidade da tela.

    Entram os pedidos de esclarecimento firmes (qualquer força: perguntar não afirma tese) e
    as impugnações firmes de tese forte ou média. Tese fraca de impugnação, que a tela
    esconde, não entra em parte nenhuma da minuta; hipótese a conferir não entra na peça (fica
    só nas notas internas, como na tela fica recolhida)."""
    return [
        p
        for p in pontos
        if not p.condicional and (p.tipo_pedido == "esclarecimento" or p.forca != "fraca")
    ]


def gerar_minuta(
    contestaveis: Contestaveis,
    dados: DadosMinuta,
    catalogo: Catalogo,
    hoje: date,
) -> str | None:
    """A minuta em Markdown; `None` se não há ponto para a peça (`pontos_da_peca`: hipótese
    e tese fraca de impugnação não fazem peça) ou se o regime do órgão não foi identificado.

    Levanta `CitacaoForaDoCatalogo` se o texto montado trouxer citação que o catálogo não tem.
    """
    firmes = pontos_da_peca(contestaveis.pontos)
    # Sem saber se o órgão é estatal não há como dizer que lei rege a peça: não sai.
    if not firmes or contestaveis.regime == "nao_identificado":
        return None
    esclarecimentos = [p for p in firmes if p.tipo_pedido == "esclarecimento"]
    impugnacoes = [p for p in firmes if p.tipo_pedido == "impugnacao"]
    condicionais = [p for p in contestaveis.pontos if p.condicional]
    ordenados = [*esclarecimentos, *impugnacoes]

    linhas = [
        f"# {CABECALHO}",
        "",
        "Este texto foi montado automaticamente pelo Radar a partir de um catálogo fechado de"
        " teses e dos trechos extraídos do edital por IA. Não é peça pronta: confira cada trecho"
        " no edital, cada citação na fonte e o prazo no próprio edital. A decisão de impugnar e"
        " a assinatura são da empresa. As notas internas, no fim, não se protocolam.",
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
        f"Regime jurídico considerado: {_ROTULO_REGIME[contestaveis.regime]}.",
        "",
        "[RAZÃO SOCIAL DA EMPRESA], inscrita no CNPJ sob o nº [CNPJ], por seu representante"
        " legal, vem apresentar o que segue.",
        "",
    ]
    linhas.extend(_secao("Pedido de esclarecimento", esclarecimentos, 1))
    linhas.extend(_secao("Impugnação", impugnacoes, 1 + len(esclarecimentos)))
    pedido = (
        "a resposta aos pontos acima e, acolhidos os pontos de impugnação, a retificação do"
        " edital com a reabertura do prazo de apresentação das propostas"
        if impugnacoes
        else "a resposta aos pontos acima"
    )
    linhas.extend(
        [
            "## Pedido",
            "",
            f"Diante do exposto, requer-se o recebimento desta manifestação e {pedido}.",
            "",
            "[Local e data]",
            "",
            "[Nome e assinatura do representante legal]",
            "",
            "---",
            "",
            f"## {CORTE}",
            "",
            f"Catálogo: versão {contestaveis.versao_catalogo}. Gerado em {_data(hoje)}.",
            "",
        ]
    )
    if dados.link:
        linhas.extend(["Página do edital:", "", _citar(dados.link), ""])
    linhas.extend(_nota_do_prazo(contestaveis.prazo))
    for numero, ponto in enumerate(ordenados, start=1):
        linhas.extend(_nota_do_ponto(numero, ponto))
    if condicionais:
        linhas.extend(["### Hipóteses a conferir antes de protocolar (fora do pedido)", ""])
        for ponto in condicionais:
            linhas.extend([f"**{ponto.titulo}**", ""])
            for evidencia in ponto.evidencias:
                linhas.extend(_evidencia(evidencia))
            linhas.extend([ponto.argumento, ""])
    texto = "\n".join(linhas).rstrip() + "\n"
    fora = citacoes_fora_do_catalogo(texto, catalogo)
    if fora:
        raise CitacaoForaDoCatalogo(fora)
    return texto
