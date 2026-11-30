"""Re-revisão da branch correcoes-auditoria (29/11/2026): a leitura de comunicados não pode
abrir caminho para "apto" sem lastro. Regra: nada que venha de comunicado promove a `atende`
sozinho; o comunicado só prevalece com alteração explícita; na dúvida, não descarta."""

import json
from decimal import Decimal
from functools import partial
from typing import Any

import pytest

from radar.analise.comparacao import Comparacao, ItemComparacao
from radar.analise.comparacao import comparar as _comparar
from radar.analise.exigencias import Achado, Exigencias
from radar.analise.extrator import extrair_exigencias
from radar.analise.medicao import TODOS
from radar.analise.normalizacao import (
    ancorar,
    base_do_percentual,
    classe_da_vedacao_de_consorcio,
    garantia_e_do_contrato,
    juntar,
)
from radar.analise.perfil import Perfil
from radar.analise.provedor import ConfigIA, Pedido, PrecoModelo, Resposta
from radar.analise.trechos import sem_cabecalho_e_rodape

# Estes testes medem a regra de cada campo; a contenção dos campos sem acerto medido tem
# teste próprio (test_contencao_campos_ia.py).
comparar = partial(_comparar, medidos=TODOS)

MODELO = "amazon.nova-lite-v1:0"
CONFIG = ConfigIA(
    regiao="us-east-2",
    modelo_padrao=MODELO,
    teto_mensal_usd=Decimal("2"),
    max_editais_por_rodada=10,
    caracteres_por_trecho=30000,
    max_trechos=34,
    max_tokens=4096,
    modelos={
        MODELO: PrecoModelo(
            modo_saida="ferramenta",
            entrada_usd_mtok=Decimal("0.06"),
            saida_usd_mtok=Decimal("0.24"),
        )
    },
)


def _achado(
    campo: str, valor: str = "", numero: float | None = None, unidade: str = "", trecho: str = ""
) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


def _perfil(**mudancas: Any) -> Perfil:
    base: dict[str, Any] = {
        "porte": "demais",
        "capital_social": Decimal("1000000"),
        "patrimonio_liquido": Decimal("600000"),
        "garantia_maxima_percentual": Decimal("5"),
        "faz_visita_tecnica": False,
        "depende_de_consorcio": False,
        "documentos": [],
    }
    base.update(mudancas)
    return Perfil(**base)


def _item(comparacao: Comparacao, campo: str) -> ItemComparacao:
    [item] = [i for i in comparacao.itens if i.campo == campo]
    return item


class _Provedor:
    """Devolve os achados cujo trecho (sem espaços) está no texto pedido."""

    def __init__(self, achados: list[Achado]) -> None:
        self.achados = achados

    def gerar(self, pedido: Pedido) -> Resposta:
        plano = "".join(pedido.texto.split())
        cabem = [a.model_dump() for a in self.achados if "".join(a.trecho.split()) in plano]
        return Resposta(
            texto=json.dumps({"achados": cabem}), tokens_entrada=10, tokens_saida=1, latencia_ms=1
        )


VEDADO = "É vedada a participação de empresas reunidas em consórcio"
PL_10 = "Patrimônio líquido mínimo de 10% (dez por cento) do valor estimado da contratação"
VISITA = "É obrigatória a visita técnica ao local das obras"
EDITAL = f"EDITAL\n12.1 {VEDADO}.\n22.3 {PL_10}.\n9.1 {VISITA}, a ser agendada.\n" + "texto. " * 30
DO_EDITAL = [
    _achado("consorcio", "vedado", trecho=VEDADO),
    _achado("patrimonio_liquido_minimo", "percentual", 10, "%", PL_10),
    _achado("visita_tecnica", "obrigatoria", trecho=VISITA),
]
VALOR = Decimal("10000000")


def _analisar(
    comunicado: str | None, achados: list[Achado], perfil: Perfil | None = None
) -> tuple[Exigencias, Comparacao]:
    paginas = ([comunicado] if comunicado else []) + [EDITAL]
    extracao = extrair_exigencias(
        paginas,
        _Provedor(achados),
        MODELO,
        CONFIG,
        VALOR,
        paginas_de_retificacao=frozenset({1}) if comunicado else frozenset(),
    )
    return extracao.exigencias, comparar(extracao.exigencias, perfil or _perfil(), False)


def test_controle_so_o_edital_e_inapto() -> None:
    _, comparacao = _analisar(None, DO_EDITAL)
    assert comparacao.veredito == "inapto"
    assert _item(comparacao, "patrimonio_liquido_minimo").situacao == "nao_atende"
    assert _item(comparacao, "visita_tecnica").situacao == "nao_atende"


# --- C1: "onde se lê" só descarta com o fecho correspondente ---------------------------------
PRAZO_NOVO = "O prazo de execução será de 360 dias"


def _errata(fecho: str) -> str:
    return (
        "ERRATA 01\nOnde se lê:\n4.1 O prazo de execução será de 300 dias.\n"
        f"{fecho}\n4.1 {PRAZO_NOVO}.\nAs demais condições permanecem inalteradas.\n"
    )


@pytest.mark.parametrize(
    "fecho",
    [
        "Leia-se:",
        "LEIA - SE:",
        "Lê-se:",
        "Leia–se:",
        "Passa a constar:",
        "Passa a vigorar:",
        "Fica alterado para:",
        "Um fecho que o código não conhece:",
        "",
    ],
)
def test_errata_na_frente_nunca_apaga_o_edital(fecho: str) -> None:
    achados = [*DO_EDITAL, _achado("prazo_execucao", "", 360, "dias", PRAZO_NOVO)]
    exigencias, comparacao = _analisar(_errata(fecho), achados)
    assert comparacao.veredito == "inapto"
    assert exigencias.consorcio is not None and exigencias.consorcio.valor == "vedado"
    assert _item(comparacao, "patrimonio_liquido_minimo").situacao == "nao_atende"
    assert _item(comparacao, "visita_tecnica").situacao == "nao_atende"


@pytest.mark.parametrize(
    "fecho",
    ["Leia-se:", "LEIA - SE:", "Lê-se:", "Leia–se:", "Passa a constar:", "Passa a vigorar:"],
)
def test_texto_antigo_sai_e_o_novo_fica_com_cada_fecho(fecho: str) -> None:
    texto = f"[[pagina 1]]\n{_errata(fecho)}"
    antigo = _achado("prazo_execucao", "", 300, "dias", "O prazo de execução será de 300 dias")
    novo = _achado("prazo_execucao", "", 360, "dias", PRAZO_NOVO)
    ancorados, descartados = ancorar([antigo, novo], texto, 1)
    assert descartados == 1
    [ancorado] = ancorados
    assert ancorado.achado.numero == 360 and not ancorado.comunicado


def test_onde_se_le_sem_fecho_nao_descarta() -> None:
    texto = f"[[pagina 1]]\n{_errata('Um fecho que o código não conhece:')}"
    antigo = _achado("prazo_execucao", "", 300, "dias", "O prazo de execução será de 300 dias")
    novo = _achado("prazo_execucao", "", 360, "dias", PRAZO_NOVO)
    ancorados, descartados = ancorar([antigo, novo], texto, 1)
    assert (len(ancorados), descartados) == (2, 0)


def test_onde_se_le_distante_nao_alcanca_o_texto() -> None:
    longe = "Onde se lê: prazo de 300 dias.\n" + "enchimento do documento. " * 100 + EDITAL
    ancorados, descartados = ancorar(DO_EDITAL, f"[[pagina 1]]\n{longe}\nLeia-se: fim.", 1)
    assert (len(ancorados), descartados) == (3, 0)


# --- C2: o comunicado só prevalece com alteração explícita -----------------------------------
PERGUNTAS = (
    "COMUNICADO 02 - RESPOSTA A ESCLARECIMENTO\n"
    "Pergunta 1: Entendemos que a exigência de patrimônio líquido mínimo de 5% do valor"
    " estimado da contratação seria suficiente. Está correto o entendimento?\n"
    "Resposta 1: Não. Permanece o disposto no item 22.3 do edital.\n"
    "Pergunta 2: Não é obrigatória a visita técnica ao local, podendo ser substituída por"
    " declaração?\nResposta 2: O entendimento não está correto. Mantém-se o edital.\n"
    "Pergunta 3: Solicitamos que seja permitida a participação de empresas em consórcio.\n"
    "Resposta 3: Indeferido.\n"
)
DAS_PERGUNTAS = [
    _achado(
        "patrimonio_liquido_minimo",
        "percentual",
        5,
        "%",
        "patrimônio líquido mínimo de 5% do valor estimado da contratação",
    ),
    _achado(
        "visita_tecnica",
        "facultativa",
        trecho="visita técnica ao local, podendo ser substituída por declaração",
    ),
    _achado(
        "consorcio", "permitido", trecho="seja permitida a participação de empresas em consórcio"
    ),
]


def test_pergunta_e_resposta_que_mantem_o_edital_nao_vira_apto() -> None:
    exigencias, comparacao = _analisar(PERGUNTAS, [*DO_EDITAL, *DAS_PERGUNTAS])
    assert comparacao.veredito != "apto"
    assert not [i for i in comparacao.itens if i.situacao == "atende"]
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None and pl.percentual == Decimal("10") and pl.conflito
    assert exigencias.visita_tecnica is not None and exigencias.visita_tecnica.valor == (
        "obrigatoria"
    )
    assert exigencias.consorcio is not None and exigencias.consorcio.valor == "vedado"


def test_pergunta_e_resposta_com_perfil_em_consorcio_nao_vira_apto() -> None:
    perfil = _perfil(depende_de_consorcio=True, faz_visita_tecnica=True)
    _, comparacao = _analisar(PERGUNTAS, [*DO_EDITAL, *DAS_PERGUNTAS], perfil)
    assert comparacao.veredito != "apto"
    assert _item(comparacao, "consorcio").situacao == "verificar"


def test_o_que_so_consta_de_comunicado_sem_alteracao_nao_promove_a_atende() -> None:
    # O edital não trouxe consórcio nem visita; a pergunta do licitante, sim.
    _, comparacao = _analisar(PERGUNTAS, DAS_PERGUNTAS, _perfil(depende_de_consorcio=True))
    for campo in ("consorcio", "visita_tecnica", "patrimonio_liquido_minimo"):
        item = _item(comparacao, campo)
        assert item.situacao == "verificar", campo
    assert "comunicado" in _item(comparacao, "consorcio").motivo
    assert comparacao.veredito == "verificar"


# Comunicado 1 da LE 269/2026: 1 página de comunicado, 1 de assinaturas e a Resolução 689/2026
# anexa, com a tabela de todas as categorias de compra.
RESOLUCAO_689 = (
    " \nResolução nº 689/2026 - 1/11 \n \nRESOLUÇÃO CONJUNTA nº 0689/2026 \n \n"
    "A Diretoria Executiva da Companhia de Saneamento do Paraná – Sanepar estabelece os"
    " parâmetros para comprovação da qualificação econômico financeira.\n"
    "B - Serviços: Patrimônio Líquido de 10% (dez por cento) do valor da proposta. \n"
    "LC - Liquidez Corrente ≥ 1,50 \n"
)
ASSINATURAS = "INFORMAÇÃO 7224/2026.\nDocumento: Comunicado_n_1.pdf.\nAssinatura Avançada.\n"


def test_anexo_normativo_do_comunicado_nao_e_lido() -> None:
    from radar.analise.pipeline import sem_anexo_normativo

    corpo = "COMUNICADO Nº 1 \nLICITAÇÃO ELETRÔNICA 269/2026 \nLeia-se: LC igual a 1,00. "
    paginas = [corpo, ASSINATURAS, RESOLUCAO_689, "Resolução nº 689/2026 - 2/11 \nPL de 5%"]
    assert sem_anexo_normativo(paginas) == [corpo, ASSINATURAS, "", ""]
    # Sem anexo, o documento volta como veio; a primeira página nunca é "anexo".
    assert sem_anexo_normativo([RESOLUCAO_689, corpo]) == [RESOLUCAO_689, corpo]


def test_resolucao_689_com_pl_de_10_nao_troca_o_do_edital() -> None:
    # Mesmo que a página do anexo chegasse ao modelo: 10% da tabela não prevalece sobre os 20%.
    pl_20 = (
        "Estarão inabilitadas as Proponentes que possuírem Patrimônio Líquido inferior a 20%"
        " (vinte por cento) do valor da sua proposta"
    )
    pl_tabela = "Patrimônio Líquido de 10% (dez por cento) do valor da proposta"
    paginas = [RESOLUCAO_689, f"EDITAL\n22.3.3. {pl_20}.\n" + "texto. " * 30]
    extracao = extrair_exigencias(
        paginas,
        _Provedor(
            [
                _achado("patrimonio_liquido_minimo", "percentual", 20, "%", pl_20),
                _achado("patrimonio_liquido_minimo", "percentual", 10, "%", pl_tabela),
                _achado("indice_contabil", "lc", 1.5, ">=", "LC - Liquidez Corrente ≥ 1,50"),
            ]
        ),
        MODELO,
        CONFIG,
        Decimal("59487404.09"),
        paginas_de_retificacao=frozenset({1}),
    )
    pl = extracao.exigencias.patrimonio_liquido_minimo
    assert pl is not None and pl.percentual == Decimal("20") and pl.conflito
    perfil = _perfil(patrimonio_liquido=Decimal("7000000"))
    comparacao = comparar(extracao.exigencias, perfil, False)
    assert _item(comparacao, "patrimonio_liquido_minimo").situacao == "verificar"
    # O índice que só consta do anexo não vira `atende` sozinho.
    assert _item(comparacao, "indice_lc").situacao == "verificar"


@pytest.mark.parametrize(
    ("nome", "entra"),
    [
        ("COMUNICADO 1", True),
        ("ERRATA 1", True),
        ("AVISO ALTERACAO E PRORROGACAO", True),
        ("RESPOSTA A IMPUGNACAO", True),
        ("RESPOSTA ESCLARECIMENTO 1", True),
        ("IMPUGNACAO EMPRESA XYZ", False),
        ("PEDIDO DE ESCLARECIMENTO 3", False),
        ("ESCLARECIMENTO 2", False),
        ("RESPOSTA RECURSO ADMINISTRATIVO", False),
        ("RELATORIO DE JULGAMENTO APOS RESPOSTA AO RECURSO", False),
        ("RESULTADO E ALTERACAO DE CLASSIFICACAO", False),
        ("RESOLUCAO 689 2026", False),
        ("AVISO LE 269 2026", False),
        ("ATA DE ABERTURA", False),
    ],
)
def test_so_ato_da_sanepar_entra_como_comunicado(nome: str, entra: bool) -> None:
    from radar.analise.arquivos_sanepar import comunicados_sanepar

    bruto = {"detalhe": {"anexos": [{"nome": nome, "id": "500"}]}}
    assert bool(comunicados_sanepar(bruto)) is entra


# --- I1: vedação de verdade com palavra da "regra de consorciada" -----------------------------
@pytest.mark.parametrize(
    "trecho",
    [
        "Não será admitida a participação de empresas em consórcio, nem a participação"
        " simultânea de empresas do mesmo grupo econômico",
        "Não poderão participar desta licitação empresas reunidas em consórcio, bem como mais"
        " de uma empresa sob o controle de um mesmo grupo",
        "É vedada a participação de empresas em consórcio, qualquer que seja sua forma de"
        " constituição, e de empresa que esteja em processo de falência",
        "É vedada a participação de pessoas jurídicas reunidas em consórcio e de pessoa física"
        " ou jurídica que seja controladora de mais de uma licitante",
        "É vedada a participação de empresas reunidas em consórcio. Não será permitida a"
        " participação de uma mesma empresa como consorciada em mais de 1 (um) consórcio",
    ],
)
def test_vedacao_do_consorcio_continua_vedacao(trecho: str) -> None:
    assert classe_da_vedacao_de_consorcio(trecho) == "vedacao"
    ancorados, descartados = ancorar(
        [_achado("consorcio", "vedado", trecho=trecho)], f"[[pagina 5]]\n{trecho}.", 5
    )
    assert descartados == 0
    exigencias, _ = juntar(ancorados, None)
    comparacao = comparar(exigencias, _perfil(depende_de_consorcio=True), False)
    assert _item(comparacao, "consorcio").situacao == "nao_atende"


@pytest.mark.parametrize(
    "trecho",
    [
        "Não será permitida a participação em consórcio de empresa que esteja participando como"
        " Proponente isolada",
        "Não será permitida, ainda, a participação de uma mesma empresa como consorciada em mais"
        " de 1 (um) consórcio",
        "É vedada a participação de empresa consorciada, na mesma licitação, em mais de um"
        " consórcio ou isoladamente",
    ],
)
def test_regra_de_consorciada_continua_descartada(trecho: str) -> None:
    assert classe_da_vedacao_de_consorcio(trecho) == "consorciada"


# --- I2 e I3: só comunicados; mais comunicados que vagas ---------------------------------------
def _documentos_sanepar() -> Any:
    import httpx

    from radar.analise.arquivos_pncp import ClienteArquivosPNCP
    from radar.analise.arquivos_sanepar import ORIGEM_SANEPAR, DocumentosSanepar

    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    return DocumentosSanepar(
        ClienteArquivosPNCP(http, pausa_s=0, espera_base=0, tentativas=1, origem=ORIGEM_SANEPAR)
    )


def test_so_comunicados_sem_edital_e_sem_documentos() -> None:
    anexos = [
        {"nome": "LE 269 2026", "id": "215655"},
        {"nome": "AVISO ALTERACAO E PRORROGACAO", "id": "220897"},
        {"nome": "COMUNICADO 1", "id": "220937"},
    ]
    assert _documentos_sanepar().listar({"detalhe": {"anexos": anexos}}) == []


def test_mais_comunicados_que_vagas_prioriza_o_que_altera_e_avisa() -> None:
    from radar.analise.arquivos_sanepar import comunicados_sanepar

    anexos = [
        {"nome": "EDITAL LE 1 2026", "id": "8"},
        {"nome": "COMUNICADO 1 ALTERA HABILITACAO", "id": "100"},
        {"nome": "RESPOSTA ESCLARECIMENTO 1", "id": "101"},
        {"nome": "RESPOSTA ESCLARECIMENTO 2", "id": "102"},
        {"nome": "RESPOSTA IMPUGNACAO", "id": "103"},
    ]
    bruto = {"detalhe": {"anexos": anexos}}
    assert [a.sequencial for a in comunicados_sanepar(bruto)] == [100, 103, 102]
    documentos = _documentos_sanepar()
    arquivos = documentos.listar(bruto)
    assert [a.sequencial for a in arquivos] == [100, 103, 102, 8]
    assert documentos.comunicados_nao_lidos == 1
    documentos.listar({"detalhe": {"anexos": anexos[:3]}})
    assert documentos.comunicados_nao_lidos == 0


def test_comunicado_nao_lido_deixa_a_analise_incompleta() -> None:
    from radar.analise.pipeline import leitura_parcial_de_comunicados

    documentos = _documentos_sanepar()
    assert not leitura_parcial_de_comunicados(documentos)
    documentos.comunicados_nao_lidos = 2
    assert leitura_parcial_de_comunicados(documentos)
    assert not leitura_parcial_de_comunicados(None)


# --- I4: a limpeza só tira linha curta, muito repetida, na mesma borda, sem cara de conteúdo ----
ASSINATURA = (
    "Assinatura Qualificada realizada por: Marcus Venicio Cavassin em 15/09/2026 17:48."
    " Inserido ao protocolo 26.323.279-8 por: Giorgia Luisa Roloff em: 11/09/2026 17:20.\n"
    "Demais assinaturas na folha 108a. A autenticidade deste documento pode ser validada no"
    " endereço: https://www.eprotocolo.pr.gov.br/spiweb/validarDocumento com o\n"
    "código: 6121ad50604cfd3dc8b727a8dbfd71d5"
)


def test_ficha_por_lote_fica_inteira() -> None:
    paginas = [
        f"Edital LE 9/2026 – Anexo II\nFICHA DO LOTE {n}\n"
        "Patrimônio líquido mínimo: 10% do valor estimado do lote\n"
        "Visita técnica obrigatória ao setor\n"
        f"Valor estimado do lote: R$ {n}.000.000,00\n{43 + n}\n16\n{ASSINATURA}\n"
        for n in range(1, 9)
    ]
    limpas = sem_cabecalho_e_rodape(paginas)
    for n, pagina in enumerate(limpas, start=1):
        assert "Patrimônio líquido mínimo: 10% do valor estimado do lote" in pagina
        assert "Visita técnica obrigatória ao setor" in pagina
        assert f"R$ {n}.000.000,00" in pagina
        assert "Assinatura Qualificada" not in pagina and "eprotocolo" not in pagina
        assert "Edital LE 9/2026 – Anexo II" not in pagina  # cabeçalho curto, sem conteúdo


def test_quadro_de_atestado_repetido_no_alto_fica() -> None:
    quadro = "Atestado de execução de no mínimo 5 km de rede de distribuição de água"
    paginas = [f"{quadro}\nitem {n} do termo de referência\n" + "linha\n" * 30 for n in range(10)]
    assert all(quadro in p for p in sem_cabecalho_e_rodape(paginas))


def test_linha_longa_repetida_que_nao_e_assinatura_fica() -> None:
    longa = "Esta linha de conteúdo é longa e se repete no alto de todas as páginas " * 2
    assert len(longa) > 120
    paginas = [f"{longa}\ncorpo {n}\n" + "linha\n" * 30 for n in range(10)]
    assert all(longa.strip() in p for p in sem_cabecalho_e_rodape(paginas))


def test_linha_repetida_em_menos_de_60_por_cento_fica() -> None:
    paginas = [
        ("Capítulo de habilitação\n" if n < 5 else "Outro capítulo qualquer\n")
        + f"corpo {n}\n"
        + "linha\n" * 30
        for n in range(10)
    ]
    limpas = sem_cabecalho_e_rodape(paginas)
    assert sum("Capítulo de habilitação" in p for p in limpas) == 5


def test_mesma_linha_no_alto_de_umas_e_no_pe_de_outras_nao_conta_junto() -> None:
    linha = "Companhia de Saneamento"
    paginas = [
        (f"{linha}\ncorpo {n}\n" + "x\n" * 30) if n % 2 else (f"corpo {n}\n" + "x\n" * 30 + linha)
        for n in range(10)
    ]
    assert all(linha in p for p in sem_cabecalho_e_rodape(paginas))


# --- Menores -----------------------------------------------------------------------------------
def test_garantia_para_participar_devolvida_apos_o_contrato_e_de_proposta() -> None:
    for trecho in (
        "Será exigida garantia de 1% (um por cento) do valor estimado, como requisito de"
        " pré-habilitação, a ser devolvida após a assinatura do contrato",
        "A licitante deverá prestar garantia de 1% do valor estimado da contratação para"
        " participar do certame, liberada após a assinatura do contrato pela contratada",
    ):
        assert not garantia_e_do_contrato(trecho)
    assert garantia_e_do_contrato(
        "correspondente a 5% (cinco por cento) do valor total do contrato, impostergável em até"
        " 10 (dez) dias úteis após a assinatura do contrato"
    )


@pytest.mark.parametrize(
    ("trecho", "base"),
    [
        ("10% do valor estimado da contratação, vedada a soma de parcelas", ""),
        ("10% do valor total estimado, conforme item 9.3", ""),
        ("10% do valor estimado do lote para o qual apresentar proposta", "lote"),
        ("10% do valor total estimado de cada item cotado", "lote"),
        ("10% do valor estimado para o grupo de itens", "lote"),
    ],
)
def test_base_lote_so_quando_o_valor_e_do_lote(trecho: str, base: str) -> None:
    assert base_do_percentual(f"Patrimônio líquido mínimo de {trecho}") == base


def test_teto_calculado_com_valor_tirado_do_edital_nao_da_atende() -> None:
    # Sem valor da fonte, o "teto" usa o valor que o modelo leu, que pode ser o de um lote.
    pl = "Patrimônio Líquido inferior a 20% (vinte por cento) do valor da sua proposta"
    valor = "O valor estimado da contratação é de R$ 1.000.000,00"
    texto = f"[[pagina 3]]\n{valor}.\n{pl}."
    ancorados, _ = ancorar(
        [
            _achado("valor_estimado", "", 1000000, "reais", valor),
            _achado("patrimonio_liquido_minimo", "percentual", 20, "%", pl),
        ],
        texto,
        3,
    )
    exigencias, _ = juntar(ancorados, None)
    comparacao = comparar(exigencias, _perfil(patrimonio_liquido=Decimal("900000")), False)
    item = _item(comparacao, "patrimonio_liquido_minimo")
    assert item.situacao == "verificar"
    assert "tirado do edital" in item.motivo
    com_fonte, _ = juntar(ancorados, Decimal("1000000"))
    perfil = _perfil(patrimonio_liquido=Decimal("900000"))
    assert _item(comparar(com_fonte, perfil, False), "patrimonio_liquido_minimo").situacao == (
        "atende"
    )


def test_trecho_que_comeca_em_pagina_nova_do_tr_nao_e_so_informativo() -> None:
    from radar.analise.extrator import _so_informativo
    from radar.analise.trechos import Trecho

    informativas = frozenset({4, 5})
    anterior_uma_pagina = Trecho("x", 2, 2)
    anterior_com_sobreposicao = Trecho("x", 1, 3)
    trecho = Trecho("x", 3, 5)
    assert not _so_informativo(trecho, informativas, anterior_uma_pagina)
    assert _so_informativo(trecho, informativas, anterior_com_sobreposicao)
    assert _so_informativo(Trecho("x", 4, 5), informativas, anterior_uma_pagina)


def test_versao_muda_com_o_pos_processamento(monkeypatch: pytest.MonkeyPatch) -> None:
    from radar.analise import pipeline

    antes = pipeline.versao_prompt_atual()
    monkeypatch.setattr(pipeline, "VERSAO_DO_POS_PROCESSAMENTO", "outra")
    assert pipeline.versao_prompt_atual() != antes


# --- Script de replay da Sanepar (para o controlador rodar com o Bedrock) -----------------------
def test_replay_sanepar_mede_trechos_e_separa_o_que_veio_de_comunicado() -> None:
    import importlib.util
    from pathlib import Path

    from radar.analise.arquivos_pncp import ArquivoPNCP

    caminho = Path(__file__).resolve().parents[2] / "scripts" / "replay_sanepar.py"
    spec = importlib.util.spec_from_file_location("replay_sanepar", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)

    lidos = [
        (ArquivoPNCP(9, "RESPOSTA ESCLARECIMENTO 1", "Comunicado", "u1"), [PERGUNTAS]),
        (ArquivoPNCP(1, "EDITAL LE 1 2026", "Edital", "u2"), [EDITAL]),
    ]
    replay = modulo.replay_do_edital(
        "OE-1/26", lidos, _Provedor([*DO_EDITAL, *DAS_PERGUNTAS]), MODELO, CONFIG, _perfil()
    )
    assert replay.comparacao.veredito != "apto"
    assert {campo for campo, _, _, _ in replay.de_comunicado} == {
        "patrimonio_liquido_minimo",
        "visita_tecnica",
        "consorcio",
    }
    texto = modulo.em_markdown(replay, CONFIG.max_tokens)
    assert "saída máx: 1 de 4096" in texto
    assert "páginas de comunicado com texto: [1]" in texto
    assert "`consorcio` valor='permitido'" in texto
    assert "comunicado diz permitido (p. 1); edital diz vedado" in texto


# --- Simplificação (2ª re-revisão): o comunicado nunca substitui o edital sozinho ---------------
PL_5 = "patrimônio líquido mínimo seja alterado para 5% (cinco por cento) do valor estimado"
PEDIDOS = [
    f"Pergunta 1: Solicitamos que o {PL_5} da contratação.\nResposta 1: Indeferido.\n",
    "A impugnante requer que a exigência passe a ser de patrimônio líquido mínimo de 5% (cinco"
    " por cento) do valor estimado da contratação. Resposta: improcedente.\n",
    "Onde se lê: prazo de execução de 300 dias. Leia-se: prazo de execução de 360 dias.\n"
    "Pergunta: Solicitamos que o patrimônio líquido mínimo seja de 5% (cinco por cento) do"
    " valor estimado da contratação. Resposta: Indeferido.\n",
    "Fica alterado o item 22.3, que passa a ter a seguinte redação: patrimônio líquido mínimo"
    " de 5% (cinco por cento) do valor estimado da contratação.\n",
]


@pytest.mark.parametrize("comunicado", PEDIDOS)
def test_pl_de_comunicado_nunca_substitui_o_do_edital(comunicado: str) -> None:
    import re as _re

    trecho = _re.search(
        r"patrimônio líquido mínimo[^.]*5% \(cinco\s+por cento\) do valor estimado", comunicado
    )
    assert trecho is not None
    novo = _achado("patrimonio_liquido_minimo", "percentual", 5, "%", trecho.group())
    exigencias, comparacao = _analisar(
        f"COMUNICADO 02\n{comunicado}", [*DO_EDITAL, novo], _perfil(faz_visita_tecnica=True)
    )
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None and pl.percentual == Decimal("10")
    item = _item(comparacao, "patrimonio_liquido_minimo")
    assert item.situacao == "verificar"
    # O motivo diz os dois valores.
    assert "comunicado" in item.motivo and "5%" in item.motivo and "10%" in item.motivo
    assert "conferir qual vale" in item.motivo
    assert comparacao.veredito == "verificar"


def test_comunicado_que_coincide_com_o_edital_nao_muda_nada() -> None:
    comunicado = f"COMUNICADO 02\nResposta: permanece a exigência do edital. {PL_10}.\n"
    exigencias, comparacao = _analisar(comunicado, DO_EDITAL)
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None and not pl.conflito and pl.divergencia == "" and pl.origem == ""
    assert _item(comparacao, "patrimonio_liquido_minimo").situacao == "nao_atende"
    assert comparacao.veredito == "inapto"


def test_achado_ancorado_nao_tem_mais_alteracao_nem_retificacao() -> None:
    from dataclasses import fields

    from radar.analise.normalizacao import AchadoAncorado

    nomes = {f.name for f in fields(AchadoAncorado)}
    assert "comunicado" in nomes and not nomes & {"alteracao", "retificacao"}


def test_so_norma_e_cortada_do_comunicado() -> None:
    from radar.analise.pipeline import sem_anexo_normativo

    corpo = "ERRATA 02\nFica alterado o Anexo II, conforme a página seguinte."
    for inicio in (
        "ANEXO II - REQUISITOS DE HABILITAÇÃO\nPatrimônio líquido mínimo de 20%",
        "Anexo ao Comunicado 02\nPatrimônio líquido mínimo de 20%",
        "PARECER TÉCNICO - RESPOSTA À IMPUGNAÇÃO\nmantém-se o edital",
    ):
        assert sem_anexo_normativo([corpo, inicio]) == [corpo, inicio]
    for inicio in (
        "RESOLUÇÃO CONJUNTA nº 0689/2026",
        "LEI Nº 13.303, DE 30 DE JUNHO DE 2016",
        "DECRETO Nº 2485/2019",
        "PORTARIA Nº 12/2026",
        "INSTRUÇÃO NORMATIVA Nº 5",
    ):
        assert sem_anexo_normativo([corpo, inicio, "continuação"]) == [corpo, "", ""]


@pytest.mark.parametrize(
    ("trecho", "base"),
    [
        ("10% do valor estimado do lote", "lote"),
        ("10% do valor estimado dos lotes", "lote"),
        ("10% do valor estimado do(s) lote(s)", "lote"),
        ("10% do valor estimado para o respectivo lote", "lote"),
        ("10% do valor orçado referente ao lote arrematado", "lote"),
        ("10% do valor estimado relativo ao lote", "lote"),
        ("10% do valor estimado correspondente ao(s) lote(s) ofertado(s)", "lote"),
        ("10% do valor estimado, por lote", "lote"),
        ("10% do valor estimado da contratação, vedada a soma de parcelas", ""),
        ("10% do valor total estimado, conforme item 9.3", ""),
        ("10% do valor estimado da contratação, referente ao lote 2", ""),
    ],
)
def test_variantes_de_lote(trecho: str, base: str) -> None:
    assert base_do_percentual(f"Patrimônio líquido mínimo de {trecho}") == base


@pytest.mark.parametrize(
    ("nome", "entra"),
    [
        ("RESPOSTA AO PEDIDO DE ESCLARECIMENTO 2", True),
        ("COMUNICADO 2 RESOLUCAO 689", True),
        ("PEDIDO DE ESCLARECIMENTO 3", False),
        ("RESOLUCAO 689 2026", False),
    ],
)
def test_resposta_ao_pedido_e_da_sanepar(nome: str, entra: bool) -> None:
    from radar.analise.arquivos_sanepar import comunicados_sanepar

    bruto = {"detalhe": {"anexos": [{"nome": nome, "id": "500"}]}}
    assert bool(comunicados_sanepar(bruto)) is entra


# --- 3ª re-revisão: R1 (valor estimado de comunicado), R2 (âncora com as guardas), R3 -----------
CAPITAL_10 = "Capital social mínimo de 10% (dez por cento) do valor estimado da contratação"
EDITAL_B = f"EDITAL\n22.3 {CAPITAL_10}.\n" + "texto. " * 30
VALOR_20 = "valor estimado da contratação é de R$ 20.000.000,00"
COMUNICADO_B = (
    "RESPOSTA 01\nPergunta: considerando o valor estimado de R$ 5.000.000,00 para o lote 1, o"
    " capital exigido seria proporcional?\nResposta: Não. Vale o valor total.\n"
)
DO_CAPITAL = _achado("capital_social_minimo", "percentual", 10, "%", CAPITAL_10)
VALOR_DO_COMUNICADO = _achado(
    "valor_estimado", "", 5000000, "R$", "valor estimado de R$ 5.000.000,00"
)


def _sem_valor_da_fonte(paginas: list[str], achados: list[Achado]) -> tuple[Exigencias, Comparacao]:
    extracao = extrair_exigencias(
        paginas,
        _Provedor(achados),
        MODELO,
        CONFIG,
        None,  # a Sanepar não publica o valor: a base do percentual sai do texto
        paginas_de_retificacao=frozenset({1}) if len(paginas) > 1 else frozenset(),
    )
    return extracao.exigencias, comparar(extracao.exigencias, _perfil(), False)


@pytest.mark.parametrize(
    "edital",
    [EDITAL_B, f"{EDITAL_B}\n1.1 O {VALOR_20}.\n"],  # B1 e B4 da sonda r1.py
)
def test_valor_estimado_so_de_comunicado_nao_e_base_do_percentual(edital: str) -> None:
    exigencias, comparacao = _sem_valor_da_fonte(
        [COMUNICADO_B, edital], [DO_CAPITAL, VALOR_DO_COMUNICADO]
    )
    assert exigencias.valor_estimado is None
    capital = exigencias.capital_social_minimo
    assert capital is not None and capital.numero is None
    assert _item(comparacao, "capital_social_minimo").situacao == "verificar"
    assert comparacao.veredito == "verificar"


def test_valor_estimado_do_edital_continua_sendo_a_base() -> None:
    valor = _achado("valor_estimado", "", 20000000, "R$", VALOR_20)
    exigencias, comparacao = _sem_valor_da_fonte(
        [COMUNICADO_B, f"{EDITAL_B}\n1.1 O {VALOR_20}.\n"],
        [DO_CAPITAL, VALOR_DO_COMUNICADO, valor],
    )
    assert exigencias.valor_estimado is not None
    assert (exigencias.valor_estimado.numero, exigencias.valor_estimado.conflito) == (
        Decimal("20000000"),
        False,
    )
    assert _item(comparacao, "capital_social_minimo").situacao == "nao_atende"


def test_frase_da_pergunta_contida_em_frase_negada_do_edital_nao_vira_achado_do_edital() -> None:
    # A1 da r1.py: a reancoragem no edital refaz a guarda de negação.
    edital = (
        "EDITAL\n12.1 Não será permitida a participação de empresas em consórcio nesta"
        " licitação.\n" + "texto. " * 30
    )
    comunicado = (
        "RESPOSTA A ESCLARECIMENTO 01\nPergunta 1: Entendemos que será permitida a participação"
        " de empresas em consórcio. Está correto?\nResposta 1: Não está correto.\n"
    )
    curto = _achado(
        "consorcio", "permitido", trecho="será permitida a participação de empresas em consórcio"
    )
    extracao = extrair_exigencias(
        [comunicado, edital],
        _Provedor([curto]),
        MODELO,
        CONFIG,
        VALOR,
        paginas_de_retificacao=frozenset({1}),
    )
    consorcio = extracao.exigencias.consorcio
    assert consorcio is not None and (consorcio.pagina, consorcio.origem) == (1, "comunicado")
    comparacao = comparar(extracao.exigencias, _perfil(depende_de_consorcio=True), False)
    assert _item(comparacao, "consorcio").situacao == "verificar"
    assert comparacao.veredito == "verificar"


def test_visita_facultativa_da_pergunta_contra_nao_e_facultativa_do_edital() -> None:
    # A2.1 da r1.py.
    edital = (
        "EDITAL\n9.1 Não é facultativa a visita técnica ao local das obras, devendo ser"
        " agendada.\n" + "texto. " * 30
    )
    comunicado = (
        "RESPOSTA 01\nPergunta: Entendemos que é facultativa a visita técnica ao local das"
        " obras. Correto?\nResposta: Não.\n"
    )
    facultativa = _achado(
        "visita_tecnica", "facultativa", trecho="é facultativa a visita técnica ao local das obras"
    )
    extracao = extrair_exigencias(
        [comunicado, edital],
        _Provedor([facultativa]),
        MODELO,
        CONFIG,
        VALOR,
        paginas_de_retificacao=frozenset({1}),
    )
    visita = extracao.exigencias.visita_tecnica
    assert visita is not None and visita.origem == "comunicado"
    comparacao = comparar(extracao.exigencias, _perfil(), False)
    assert _item(comparacao, "visita_tecnica").situacao == "verificar"


def test_achado_so_de_comunicado_tambem_nao_decide_nao_atende() -> None:
    # R3 (r2.py, bloco C): "o edital exigirá LC ≥ 2,0?" num campo que o edital não trouxe.
    comunicado = (
        "RESPOSTA 01\nPergunta: o edital exigirá Liquidez Corrente (LC) ≥ 2,00?\nResposta: Não.\n"
    )
    lc = _achado("indice_contabil", "lc", 2.0, ">=", "Liquidez Corrente (LC) ≥ 2,00")
    extracao = extrair_exigencias(
        [comunicado, EDITAL],
        _Provedor([lc]),
        MODELO,
        CONFIG,
        VALOR,
        paginas_de_retificacao=frozenset({1}),
    )
    perfil = _perfil(indices_contabeis={"lc": Decimal("0.9")})
    comparacao = comparar(extracao.exigencias, perfil, False)
    item = _item(comparacao, "indice_lc")
    assert item.situacao == "verificar"
    assert "só consta de comunicado" in item.motivo
    assert comparacao.veredito == "verificar"
