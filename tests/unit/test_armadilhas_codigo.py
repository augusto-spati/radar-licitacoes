"""Falhas da bateria de armadilhas (evals/casos) com o Sonnet 5.5 e o Haiku 5.5 que eram do
código, não do modelo: a resposta gravada trazia o achado certo e a normalização o perdeu ou
estragou. Os trechos são cópias curtas das páginas dos casos (texto de editais públicos)."""

from decimal import Decimal

from radar.analise.exigencias import Achado, Exigencias
from radar.analise.normalizacao import ancorar, juntar


def _achado(
    campo: str, valor: str = "", numero: float | None = None, unidade: str = "", trecho: str = ""
) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


def _ancorar_e_juntar(texto: str, *achados: Achado) -> tuple[Exigencias, int]:
    ancorados, descartados = ancorar(list(achados), texto, 1)
    exigencias, _ = juntar(ancorados, None)
    return exigencias, descartados


# --- Prazo de impugnação com o nome do prazo antes do trecho citado ---------------------------
# impugnacao-3-dias-uteis (pncp 17888108000165-1-000076/2026, 11.1): o modelo cita só o fim da
# frase ("devendo protocolar o pedido até 3 (três) dias úteis antes ..."); "impugnar" está no
# começo dela. O lastro do valor olhava só o trecho e descartava (`dado_sem_lastro`).
IMPUGNACAO_076 = (
    "[[pagina 1]]\n11. DA IMPUGNAÇÃO AO EDITAL E DO PEDIDO DE ESCLARECIMENTO \n"
    "11.1. Qualquer pessoa é parte legítima para impugnar este Edital por irregularidade na "
    "aplicação da Lei nº \n14.133, de 2021, devendo protocolar o pedido até 3 (três) dias úteis "
    "antes da data da abertura do certame. \n"
    "11.2. A resposta à impugnação ou ao pedido de esclarecimento será divulgado em sítio "
    "eletrônico oficial \nno prazo de até 3 (três) dias úteis, limitado ao último dia útil "
    "anterior à data da abertura do certame. \n"
)
# impugnacao-3o-dia-util-com-data (Pains/MG, 4.1): "impugnar" e "esclarecimentos" no começo da
# frase, o ordinal no fim; o "e-mail:" no meio não corta a frase.
IMPUGNACAO_PAINS = (
    "[[pagina 1]]\n4. PEDIDOS DE ESCLARECIMENTO E IMPUGNAÇÕES\n4.1.Qualquer pessoa poderá "
    "impugnar este edital de licitação por irregularidade na \naplicação da Lei ou para "
    "solicitar esclarecimentos sobre os seus termos, através do e-\nmail: "
    "licitacao@pains.mg.gov.br ou através de carta protocolizada na Seção de Licitações \nda "
    "Prefeitura Municipal de Pains, até o 3º (terceiro) dia útil que anteceder a data de "
    "\nabertura do certame, isto é, até 27/01/2027 (art. 164 da Lei nº 14.133/2021).\n"
)


def test_impugnacao_com_o_nome_no_comeco_da_frase_fica() -> None:
    achado = _achado(
        "prazo_processo",
        "impugnacao",
        3,
        "dias uteis",
        "devendo protocolar o pedido até 3 (três) dias úteis antes da data da abertura do certame.",
    )
    exigencias, descartados = _ancorar_e_juntar(IMPUGNACAO_076, achado)
    assert descartados == 0
    assert [(p.tipo, p.dias_antes) for p in exigencias.prazos_processo] == [("impugnacao", 3)]


def test_ordinal_com_impugnacao_e_esclarecimento_no_comeco_da_frase() -> None:
    trecho = "até o 3º (terceiro) dia útil que anteceder a data de"
    exigencias, descartados = _ancorar_e_juntar(
        IMPUGNACAO_PAINS,
        _achado("prazo_processo", "impugnacao", 3, "dias uteis", trecho),
        _achado("prazo_processo", "esclarecimento", 3, "dias uteis", trecho),
    )
    assert descartados == 0
    assert sorted((p.tipo, p.dias_antes) for p in exigencias.prazos_processo) == [
        ("esclarecimento", 3),
        ("impugnacao", 3),
    ]


def test_prazo_de_resposta_do_orgao_nao_ganha_lastro_da_frase() -> None:
    # 11.2: o prazo é o da resposta do órgão; "impugnação" na frase não faz dele o prazo do
    # licitante.
    achado = _achado(
        "prazo_processo", "impugnacao", 3, "dias uteis", "no prazo de até 3 (três) dias úteis"
    )
    ancorados, descartados = ancorar([achado], IMPUGNACAO_076, 1)
    assert (ancorados, descartados) == ([], 1)


def test_prazo_sem_o_nome_na_frase_continua_descartado() -> None:
    texto = (
        "[[pagina 1]]\n5.1. A sessão pública será aberta no endereço eletrônico. 5.2. Os "
        "documentos deverão ser enviados até 3 (três) dias úteis antes da data da abertura. "
    )
    achado = _achado(
        "prazo_processo",
        "impugnacao",
        3,
        "dias uteis",
        "Os documentos deverão ser enviados até 3 (três) dias úteis antes da data da abertura",
    )
    ancorados, descartados = ancorar([achado], texto, 1)
    assert (ancorados, descartados) == ([], 1)


# --- Índice com o nome numa página e o limite na seguinte ------------------------------------
# indices-nome-e-limite-separados (16.6.3 e 16.6.3.1): "resultado IGUAL OU MAIOR A 1,00 (UM),
# nos índices acima referidos". O lastro do valor exigia o nome do índice no trecho.
INDICES_017 = (
    "[[pagina 1]]\n16.6.3 - A licitante deverá apresentar memorial de cálculo, com base no "
    "Balanço \ndo último exercício social, comprovando a boa situação financeira da empresa, de "
    "\nacordo com os seguintes índices: \n \n a) Liquidez Corrente LC = AC \nPC \n b) Liquidez "
    "Geral LG = AC + RLP \nPC + ELP \n c) Solvência Geral SG = AT \nPC+ELP \n  AC - Ativo "
    "Circulante   PC - Passivo Circulante \n  RLP - Realizável a Longo Prazo ELP - Exigível a "
    "Longo Prazo \n  PL - Patrimônio Líquido  AT - Ativo Total \n[[pagina 2]]\n \nET - "
    "Exigível Total \n \n16.6.3.1 - A empresa licitante deverá apresentar resultado IGUAL OU "
    "MAIOR A \n1,00 (UM), nos índices acima referidos. A empresa licitante que não apresentar "
    "o \nmemorial de cálculo dos índices, a pregoeira se reserva o direito de calcular. \n"
)
LIMITE_017 = (
    "A empresa licitante deverá apresentar resultado IGUAL OU MAIOR A 1,00 (UM), nos índices "
    "acima referidos."
)


def test_indices_acima_referidos_tem_lastro_no_nome_antes() -> None:
    exigencias, descartados = _ancorar_e_juntar(
        INDICES_017,
        *(_achado("indice_contabil", i, 1, ">=", LIMITE_017) for i in ("lc", "lg", "sg")),
    )
    assert descartados == 0
    assert sorted((i.indice, i.operador, i.numero) for i in exigencias.indices_contabeis) == [
        ("lc", ">=", Decimal(1)),
        ("lg", ">=", Decimal(1)),
        ("sg", ">=", Decimal(1)),
    ]


def test_indice_que_nao_esta_acima_continua_descartado() -> None:
    # O EG não é citado em lugar nenhum: "acima referidos" não dá lastro a ele.
    ancorados, descartados = ancorar(
        [_achado("indice_contabil", "eg", 1, ">=", LIMITE_017)], INDICES_017, 1
    )
    assert (ancorados, descartados) == ([], 1)


def test_indice_sem_remissao_continua_exigindo_o_nome_no_trecho() -> None:
    texto = (
        "[[pagina 1]]\nLiquidez Geral LG = AC + RLP / PC + ELP. 9.2. A licitante deverá "
        "apresentar resultado igual ou maior a 1,00 no balanço. "
    )
    achado = _achado(
        "indice_contabil",
        "lg",
        1,
        ">=",
        "A licitante deverá apresentar resultado igual ou maior a 1,00 no balanço.",
    )
    ancorados, descartados = ancorar([achado], texto, 1)
    assert (ancorados, descartados) == ([], 1)


# --- Atestado com o lote na descrição -------------------------------------------------------
# atestado-quantidades-por-lote: o Sonnet põe "(LOTE 01)" na descrição. O "01" não está no
# trecho do item ("a) Sub base ...: 530,40m³."), e a guarda do número da descrição
# (`_valor_do_atestado_no_literal`, feita para "DN1500" contra "DN150") zerava a quantidade.
ATESTADOS_POR_LOTE = (
    "[[pagina 1]]\nQUALIFICAÇÃO TÉCNICA: Comprovação de capacidade técnico-operacional, por "
    "meio de atestado(s) de execução de obra com as seguintes parcelas de maior relevância: "
    "\nLOTE 01:\na) Sub base ou base solo brita c/cim. 5% com transp. Jazida até o local da "
    "aplicação – espessura 20cm: 530,40m³.\n"
)


def test_lote_na_descricao_nao_zera_a_quantidade() -> None:
    achado = _achado(
        "atestado_tecnico",
        "Sub base ou base solo brita c/cim. 5% com transp. Jazida até o local da aplicação – "
        "espessura 20cm (LOTE 01)",
        530.4,
        "m³",
        "a) Sub base ou base solo brita c/cim. 5% com transp. Jazida até o local da aplicação – "
        "espessura 20cm: 530,40m³.",
    )
    exigencias, _ = _ancorar_e_juntar(ATESTADOS_POR_LOTE, achado)
    assert [(a.quantidade, a.quantidade_sem_lastro) for a in exigencias.atestados] == [
        (Decimal("530.4"), False)
    ]


def test_numero_da_descricao_que_nao_esta_no_trecho_continua_sem_lastro() -> None:
    achado = _achado(
        "atestado_tecnico",
        "Sub base ou base solo brita espessura 25cm (LOTE 01)",
        530.4,
        "m³",
        "a) Sub base ou base solo brita c/cim. 5% com transp. Jazida até o local da aplicação – "
        "espessura 20cm: 530,40m³.",
    )
    exigencias, _ = _ancorar_e_juntar(ATESTADOS_POR_LOTE, achado)
    assert [a.quantidade for a in exigencias.atestados] == [None]


# --- "01 (um) atestado" não é quantidade ---------------------------------------------------
# atestado-um-atestado-nao-e-quantidade: os dois modelos devolvem quantidade 1 "un" para
# "no mínimo, 01 (um) atestado de capacidade técnica". O número só conta atestados.
UM_ATESTADO = (
    "[[pagina 1]]\nQUALIFICAÇÃO TÉCNICA: Apresentação de, no mínimo, 01 (um) atestado de "
    "capacidade técnica, fornecido por pessoa jurídica de direito público ou privado, que "
    "comprove o fornecimento pertinente e compatível em características com o objeto desta "
    "licitação. Serão aceitos 2 (dois) atestados somando 300 m de rede.\n"
)


def test_quantidade_de_atestados_nao_e_quantidade_do_servico() -> None:
    achado = _achado(
        "atestado_tecnico",
        "fornecimento pertinente e compatível com o objeto",
        1,
        "un",
        "Apresentação de, no mínimo, 01 (um) atestado de capacidade técnica, fornecido por "
        "pessoa jurídica de direito público ou privado",
    )
    exigencias, descartados = _ancorar_e_juntar(UM_ATESTADO, achado)
    assert descartados == 0
    assert [a.quantidade for a in exigencias.atestados] == [None]


def test_quantidade_do_servico_ao_lado_da_contagem_de_atestados_fica() -> None:
    achado = _achado(
        "atestado_tecnico",
        "rede",
        300,
        "m",
        "Serão aceitos 2 (dois) atestados somando 300 m de rede.",
    )
    exigencias, _ = _ancorar_e_juntar(UM_ATESTADO, achado)
    assert [a.quantidade for a in exigencias.atestados] == [Decimal("0.3")]


# --- Garantia de proposta em reais não é percentual ----------------------------------------
# garantia-em-reais-e-indices-estritos: o Haiku devolve 15509,2 "reais" e a junção gravava em
# `garantia_proposta_percentual` (o campo só existe em percentual).
GARANTIA_EM_REAIS = (
    "[[pagina 1]]\nDocumento que comprove a garantia da proposta no valor de R$ 15.509,20 "
    "(quinze mil e quinhentos e nove reais e vinte centavos) para o LOTE 01\n"
)


def test_garantia_em_reais_nao_vira_percentual() -> None:
    achado = _achado(
        "garantia_proposta",
        "",
        15509.2,
        "reais",
        "Documento que comprove a garantia da proposta no valor de R$ 15.509,20 (quinze mil e "
        "quinhentos e nove reais e vinte centavos) para o LOTE 01",
    )
    exigencias, _ = _ancorar_e_juntar(GARANTIA_EM_REAIS, achado)
    garantia = exigencias.garantia_proposta_percentual
    assert garantia is not None
    assert (garantia.numero, garantia.numero_sem_lastro) == (None, True)


def test_percentual_acima_de_100_nao_e_garantia() -> None:
    achado = _achado(
        "garantia_proposta",
        "",
        15509.2,
        "%",
        "Documento que comprove a garantia da proposta no valor de R$ 15.509,20",
    )
    exigencias, _ = _ancorar_e_juntar(GARANTIA_EM_REAIS, achado)
    garantia = exigencias.garantia_proposta_percentual
    assert garantia is not None
    assert garantia.numero is None


def test_garantia_em_percentual_continua() -> None:
    texto = "[[pagina 1]]\nA garantia da proposta será de 1% (um por cento) do valor estimado.\n"
    achado = _achado(
        "garantia_proposta",
        "",
        1,
        "%",
        "A garantia da proposta será de 1% (um por cento) do valor estimado.",
    )
    exigencias, _ = _ancorar_e_juntar(texto, achado)
    garantia = exigencias.garantia_proposta_percentual
    assert garantia is not None
    assert garantia.numero == Decimal(1)
