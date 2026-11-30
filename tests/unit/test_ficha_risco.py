"""Ficha de risco e caixa (pagamento, penalidades, mobilização, exigências operacionais,
reajuste, critério, modo de disputa, BDI e prazos do processo): cada item com trecho literal e
página, e nada disso muda o veredito."""

from datetime import date
from decimal import Decimal

import pytest

from radar.analise.comparacao import comparar
from radar.analise.datas import datas_do_texto, horas_do_texto
from radar.analise.exigencias import Achado, Exigencias, ItemRisco
from radar.analise.normalizacao import (
    MAX_RISCOS_POR_CAMPO,
    PERTINENCIA,
    ancorar,
    juntar,
    resumo_sustentado,
    sem_acento,
)
from radar.analise.perfil import Perfil

PERFIL = Perfil(
    porte="demais",
    garantia_maxima_percentual=Decimal("5"),
    faz_visita_tecnica=True,
    depende_de_consorcio=False,
    documentos=[],
)


def _achado(campo: str, valor: str, numero: float | None, unidade: str, trecho: str) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


def _extrair(texto: str, achados: list[Achado]) -> tuple[Exigencias, int]:
    ancorados, descartados = ancorar(achados, f"[[pagina 3]]\n{texto}", 3)
    exigencias, fora = juntar(ancorados, None)
    return exigencias, descartados + fora


def _risco(exigencias: Exigencias, campo: str) -> ItemRisco:
    (item,) = [r for r in exigencias.riscos if r.campo == campo]
    return item


PAGAMENTO = (
    "9.1. O pagamento será efetuado em até 30 (trinta) dias após a aprovação da medição mensal"
    " dos serviços executados."
)
MULTA = "14.2. Multa de 0,5% (cinco décimos por cento) por dia de atraso, sobre o valor da parcela."
RESCISAO = (
    "14.5. A paralisação dos serviços por mais de 10 (dez) dias, sem justa causa, ensejará a"
    " rescisão do contrato."
)
MOBILIZACAO = (
    "6.1. A contratada deverá iniciar os serviços em até 15 (quinze) dias corridos após a"
    " emissão da ordem de serviço."
)
EQUIPE = "6.3. Equipe mínima de 4 (quatro) equipes de pesquisa, cada uma com geofone eletrônico."
GPS = "7.2. Os veículos deverão dispor de rastreamento por GPS, com acesso da fiscalização."
PRODUTIVIDADE = "7.4. Produtividade mínima de 120 km de rede pesquisada por mês, por equipe."
REAJUSTE = (
    "11.1. Os preços serão reajustados pelo INCC, após 12 (doze) meses contados da data do"
    " orçamento estimado."
)
CRITERIO = "1.2. O critério de julgamento será o de menor preço global."
MODO = "1.3. O modo de disputa será aberto e fechado, nos termos do regulamento."
BDI = "O orçamento de referência adotou BDI de 24,18% para os serviços."
IMPUGNACAO = (
    "3.1. Qualquer pessoa poderá impugnar este edital até 3 (três) dias úteis antes da data de"
    " abertura da sessão."
)
ESCLARECIMENTO = "3.2. Os pedidos de esclarecimento deverão ser enviados até 04/12/2026."
SESSAO = "2.1. A sessão pública será aberta às 09h30 do dia 10/12/2026, horário de Brasília."
VISITA = "5.1. A visita técnica poderá ser feita de 01/12/2026 a 05/12/2026, das 8h às 17h."


def test_cada_campo_da_ficha_com_lastro_e_pagina() -> None:
    texto = "\n".join(
        [PAGAMENTO, MULTA, RESCISAO, MOBILIZACAO, EQUIPE, GPS, PRODUTIVIDADE, REAJUSTE, CRITERIO]
        + [MODO, BDI]
    )
    exigencias, descartados = _extrair(
        texto,
        [
            _achado("pagamento", "medição mensal", 30, "dias", PAGAMENTO),
            _achado("penalidade", "multa por dia de atraso", 0.5, "%", MULTA),
            _achado("penalidade", "rescisão por paralisação", None, "", RESCISAO),
            _achado("mobilizacao", "prazo", 15, "dias", MOBILIZACAO),
            _achado("mobilizacao", "equipe", 4, "equipes", EQUIPE),
            _achado("exigencia_operacional", "gps", None, "", GPS),
            _achado("exigencia_operacional", "produtividade", 120, "km", PRODUTIVIDADE),
            _achado("reajuste", "INCC", 12, "meses", REAJUSTE),
            _achado("criterio_julgamento", "menor_preco", None, "", CRITERIO),
            _achado("modo_disputa", "aberto_fechado", None, "", MODO),
            _achado("bdi_referencia", "", 24.18, "%", BDI),
        ],
    )
    assert descartados == 0
    assert {r.pagina for r in exigencias.riscos} == {3}
    pagamento = _risco(exigencias, "pagamento")
    assert (pagamento.descricao, pagamento.numero, pagamento.unidade, pagamento.trecho) == (
        "medição mensal",
        Decimal("30"),
        "dias",
        PAGAMENTO,
    )
    multa, rescisao = [r for r in exigencias.riscos if r.campo == "penalidade"]
    assert (multa.tipo, multa.numero, multa.unidade) == ("multa", Decimal("0.5"), "%")
    assert (rescisao.tipo, rescisao.numero) == ("rescisao", None)
    prazo, equipe = [r for r in exigencias.riscos if r.campo == "mobilizacao"]
    assert (prazo.tipo, prazo.numero, prazo.unidade) == ("prazo", Decimal("15"), "dias")
    assert (equipe.tipo, equipe.numero, equipe.unidade) == ("equipe", Decimal("4"), "equipes")
    gps, produtividade = [r for r in exigencias.riscos if r.campo == "exigencia_operacional"]
    assert (gps.tipo, gps.numero) == ("gps", None)
    assert (produtividade.numero, produtividade.unidade) == (Decimal("120"), "km")
    reajuste = _risco(exigencias, "reajuste")
    assert (reajuste.descricao, reajuste.numero, reajuste.unidade, reajuste.tipo) == (
        "INCC",
        Decimal("12"),
        "meses",
        "orcamento",
    )
    assert _risco(exigencias, "criterio_julgamento").tipo == "menor_preco"
    assert _risco(exigencias, "modo_disputa").tipo == "aberto_fechado"
    bdi = _risco(exigencias, "bdi_referencia")
    assert (bdi.numero, bdi.unidade) == (Decimal("24.18"), "%")


def test_ficha_nao_muda_o_veredito() -> None:
    """Multa pesada, pagamento em 90 dias, prazos: nenhum item de comparação, veredito igual."""
    texto = "\n".join([PAGAMENTO, MULTA, RESCISAO, SESSAO])
    exigencias, _ = _extrair(
        texto,
        [
            _achado("pagamento", "medição mensal", 30, "dias", PAGAMENTO),
            _achado("penalidade", "multa por dia de atraso", 0.5, "%", MULTA),
            _achado("penalidade", "rescisão", None, "", RESCISAO),
            _achado("prazo_processo", "sessao", None, "", SESSAO),
        ],
    )
    assert len(exigencias.riscos) == 3 and len(exigencias.prazos_processo) == 1
    comparacao = comparar(exigencias, PERFIL, False)
    assert comparacao.itens == [] and comparacao.veredito == "apto"
    assert comparacao == comparar(Exigencias(), PERFIL, False)


@pytest.mark.parametrize(
    ("campo", "valor", "numero", "unidade", "texto"),
    [
        ("pagamento", "medição mensal", 30, "dias", PAGAMENTO),
        ("penalidade", "multa por atraso", 0.5, "%", MULTA),
        ("mobilizacao", "prazo", 15, "dias", MOBILIZACAO),
        ("exigencia_operacional", "gps", None, "", GPS),
        ("reajuste", "INCC", 12, "meses", REAJUSTE),
        ("criterio_julgamento", "menor_preco", None, "", CRITERIO),
        ("modo_disputa", "aberto_fechado", None, "", MODO),
        ("bdi_referencia", "", 24.18, "%", BDI),
        ("prazo_processo", "sessao", None, "", SESSAO),
    ],
)
def test_trecho_que_nao_esta_no_edital_e_descartado(
    campo: str, valor: str, numero: float | None, unidade: str, texto: str
) -> None:
    inventado = "Cláusula que o modelo inventou e que não existe em nenhum lugar do edital."
    exigencias, descartados = _extrair(texto, [_achado(campo, valor, numero, unidade, inventado)])
    assert exigencias.riscos == [] and exigencias.prazos_processo == []
    assert descartados == 1


@pytest.mark.parametrize(
    ("campo", "valor", "errado", "unidade", "texto"),
    [
        ("pagamento", "medição mensal", 60, "dias", PAGAMENTO),
        ("penalidade", "multa por dia de atraso", 5, "%", MULTA),
        ("mobilizacao", "prazo", 5, "dias", MOBILIZACAO),
        ("exigencia_operacional", "produtividade", 200, "km", PRODUTIVIDADE),
        ("reajuste", "INCC", 24, "meses", REAJUSTE),
        ("bdi_referencia", "", 30, "%", BDI),
    ],
)
def test_numero_divergente_fica_sem_numero_e_marcado(
    campo: str, valor: str, errado: float, unidade: str, texto: str
) -> None:
    """Número que não está no trecho: o item fica (o trecho é o lastro), sem o número."""
    exigencias, _ = _extrair(texto, [_achado(campo, valor, errado, unidade, texto)])
    item = _risco(exigencias, campo)
    assert item.numero is None and item.numero_sem_lastro and item.trecho == texto
    assert comparar(exigencias, PERFIL, False).veredito == "apto"


def test_lastro_do_assunto_no_trecho() -> None:
    """O trecho existe, mas fala de outra coisa: penalidade num trecho de pagamento, GPS num
    trecho sem GPS, modo fechado onde o texto diz aberto e fechado, critério que o texto não
    afirma, BDI sem a palavra."""
    texto = "\n".join([PAGAMENTO, CRITERIO, MODO, EQUIPE])
    exigencias, descartados = _extrair(
        texto,
        [
            _achado("penalidade", "multa", None, "", PAGAMENTO),
            _achado("exigencia_operacional", "gps", None, "", EQUIPE),
            _achado("modo_disputa", "fechado", None, "", MODO),
            _achado("criterio_julgamento", "maior_desconto", None, "", CRITERIO),
            _achado("bdi_referencia", "", 30, "%", PAGAMENTO),
            _achado("reajuste", "IPCA", None, "", PAGAMENTO),
        ],
    )
    assert exigencias.riscos == [] and descartados == 6


def test_valor_fora_do_vocabulario_e_descartado() -> None:
    texto = "\n".join([MOBILIZACAO, GPS, CRITERIO, MODO])
    exigencias, descartados = _extrair(
        texto,
        [
            _achado("mobilizacao", "canteiro", None, "", MOBILIZACAO),
            _achado("exigencia_operacional", "drone", None, "", GPS),
            _achado("criterio_julgamento", "sorteio", None, "", CRITERIO),
            _achado("modo_disputa", "misto", None, "", MODO),
        ],
    )
    assert exigencias.riscos == [] and descartados == 4


def test_resumo_e_unidade_do_modelo_so_valem_se_estao_no_trecho() -> None:
    """Resumo com número que o trecho não tem, índice que o trecho não cita e unidade
    inventada ficam vazios; o item continua, com o trecho."""
    texto = "\n".join([MULTA, PRODUTIVIDADE, REAJUSTE])
    exigencias, _ = _extrair(
        texto,
        [
            _achado("penalidade", "multa de 10% do contrato", 0.5, "%", MULTA),
            _achado("exigencia_operacional", "produtividade", 120, "ligações", PRODUTIVIDADE),
            _achado("reajuste", "IPCA", 12, "meses", REAJUSTE),
        ],
    )
    assert _risco(exigencias, "penalidade").descricao == ""
    assert _risco(exigencias, "exigencia_operacional").unidade == ""
    assert _risco(exigencias, "reajuste").descricao == ""


def test_criterio_em_conflito_fica_com_o_mais_citado() -> None:
    outro = "Será vencedora a proposta de maior desconto sobre a tabela de referência."
    exigencias, _ = _extrair(
        f"{CRITERIO}\n{outro}",
        [
            _achado("criterio_julgamento", "menor_preco", None, "", CRITERIO),
            _achado("criterio_julgamento", "maior_desconto", None, "", outro),
            _achado("criterio_julgamento", "menor_preco", None, "", CRITERIO),
        ],
    )
    criterio = _risco(exigencias, "criterio_julgamento")
    assert (criterio.tipo, criterio.conflito) == ("menor_preco", True)


def test_repeticao_entre_pedacos_nao_duplica_e_ha_teto_por_campo() -> None:
    multas = [
        f"14.{n}. Multa de {n}% sobre o valor do contrato pela infração {n}." for n in range(1, 13)
    ]
    achados = [_achado("penalidade", "multa", n, "%", m) for n, m in enumerate(multas, start=1)]
    exigencias, _ = _extrair("\n".join(multas), achados + achados[:3])
    assert len(exigencias.riscos) == MAX_RISCOS_POR_CAMPO


# --- prazos do processo ------------------------------------------------------------------------


def test_prazos_com_data_e_hora_tiradas_do_trecho() -> None:
    texto = "\n".join([IMPUGNACAO, ESCLARECIMENTO, SESSAO, VISITA])
    exigencias, descartados = _extrair(
        texto,
        [
            _achado("prazo_processo", "sessao", None, "", SESSAO),
            _achado("prazo_processo", "visita_tecnica", None, "", VISITA),
            _achado("prazo_processo", "esclarecimento", None, "", ESCLARECIMENTO),
            _achado("prazo_processo", "impugnacao", 3, "dias uteis", IMPUGNACAO),
        ],
    )
    assert descartados == 0
    impugnacao, esclarecimento, sessao, visita = exigencias.prazos_processo
    assert (impugnacao.tipo, impugnacao.data, impugnacao.dias_antes, impugnacao.dias_uteis) == (
        "impugnacao",
        None,
        3,
        True,
    )
    assert (esclarecimento.data, esclarecimento.hora) == (date(2026, 12, 4), None)
    assert (sessao.data, sessao.hora, sessao.pagina) == (date(2026, 12, 10), "09:30", 3)
    assert (visita.data, visita.data_fim, visita.hora) == (
        date(2026, 12, 1),
        date(2026, 12, 5),
        None,
    )
    assert sessao.model_dump(mode="json")["data"] == "2026-12-10"


def test_prazo_sem_data_nem_prazo_relativo_e_descartado() -> None:
    texto = "A sessão pública ocorrerá na data e no horário indicados no preâmbulo deste edital."
    exigencias, descartados = _extrair(
        texto, [_achado("prazo_processo", "sessao", None, "", texto)]
    )
    assert exigencias.prazos_processo == [] and descartados == 1


def test_prazo_com_duas_datas_fora_da_visita_fica_sem_data() -> None:
    """Duas datas no trecho da sessão: o código não escolhe uma. Sem prazo relativo, sai."""
    texto = "Propostas até 09/12/2026; a sessão de disputa será aberta em 10/12/2026 às 9h."
    exigencias, descartados = _extrair(
        texto, [_achado("prazo_processo", "sessao", None, "", texto)]
    )
    assert exigencias.prazos_processo == [] and descartados == 1


def test_prazo_relativo_com_numero_divergente_nao_vira_prazo() -> None:
    """O modelo diz 5 dias e o edital 3: sem data e sem o número, não há prazo a mostrar."""
    exigencias, descartados = _extrair(
        IMPUGNACAO, [_achado("prazo_processo", "impugnacao", 5, "dias uteis", IMPUGNACAO)]
    )
    assert exigencias.prazos_processo == [] and descartados == 1


def test_prazo_em_trecho_que_nao_fala_do_tipo_e_descartado() -> None:
    exigencias, descartados = _extrair(
        ESCLARECIMENTO, [_achado("prazo_processo", "impugnacao", None, "", ESCLARECIMENTO)]
    )
    assert exigencias.prazos_processo == [] and descartados == 1


@pytest.mark.parametrize(
    ("texto", "datas"),
    [
        ("até 04/12/2026", [date(2026, 12, 4)]),
        ("em 4/12/26, às 10h", [date(2026, 12, 4)]),
        ("dia 10.12.2026", [date(2026, 12, 10)]),
        ("no dia 1º de dezembro de 2026", [date(2026, 12, 1)]),
        ("10 de MARÇO de 2027 e 10/03/2027", [date(2027, 3, 10)]),
        ("item 10.1.25 do edital, processo 123/2026, Lei 14.133/2021", []),
        ("31/02/2026", []),
    ],
)
def test_datas_do_texto(texto: str, datas: list[date]) -> None:
    assert datas_do_texto(texto) == datas


@pytest.mark.parametrize(
    ("texto", "horas"),
    [
        ("às 09h30 do dia 10/12/2026", ["09:30"]),
        ("às 9h", ["09:00"]),
        ("10:00:00 (horário de Brasília)", ["10:00"]),
        ("14h30min", ["14:30"]),
        ("das 8h às 17h", ["08:00", "17:00"]),
        ("em até 24 horas, ou 12 horas úteis", []),
        ("10.12.2026 e 10/12/2026", []),
    ],
)
def test_horas_do_texto(texto: str, horas: list[str]) -> None:
    assert horas_do_texto(texto) == horas


# SeMAE São Carlos (30/11/2026): cláusula técnica com "medição" (de pressão) virou pagamento.
MEDICAO_DE_PRESSAO = (
    "Após a conclusão dos serviços hidráulicos, a equipe da Contratada deverá, obrigatoriamente,"
    " efetuar a medição das pressões através de manômetros portáteis e verificar as vazões nos"
    " ramais, cavaletes e nas caixas de proteção de hidrômetro. Estas atividades já estão"
    " previstas nas composições de preços dos serviços e não acarretarão custos adicionais."
)
MEDICAO_MENSAL = (
    "As medições serão em período mensal, contemplando somente os serviços efetivamente"
    " executados, com base nos relatórios aceitos pela Fiscalização de Serviços."
)
PRAZO_DE_PAGAMENTO = (
    "Prazo de pagamento Mensalmente, em até 30 (trinta) dias do recebimento da nota fiscal."
)


def test_pagamento_sem_condicao_de_pagamento_e_descartado(caplog: pytest.LogCaptureFixture) -> None:
    """Medição de grandeza física não é pagamento; a medição periódica dos serviços (base do
    pagamento na obra) e o prazo de pagamento ficam."""
    texto = "\n".join([MEDICAO_DE_PRESSAO, MEDICAO_MENSAL, PRAZO_DE_PAGAMENTO])
    with caplog.at_level("INFO"):
        exigencias, descartados = _extrair(
            texto,
            [
                _achado("pagamento", "medição mensal", None, "", MEDICAO_DE_PRESSAO),
                _achado("pagamento", "medição mensal", None, "", MEDICAO_MENSAL),
                _achado(
                    "pagamento", "Mensalmente; prazo de 30 dias", 30, "dias", PRAZO_DE_PAGAMENTO
                ),
            ],
        )
    assert descartados == 1
    assert [r.trecho for r in exigencias.riscos] == [MEDICAO_MENSAL, PRAZO_DE_PAGAMENTO]
    motivos = [getattr(r, "motivo", None) for r in caplog.records if r.msg == "achado_descartado"]
    assert motivos == ["fora_do_campo"]


@pytest.mark.parametrize(
    "trecho",
    [
        "O pagamento será efetuado em até 30 dias.",
        "A fatura será paga mediante crédito em conta corrente da contratada.",
        "Os serviços serão medidos mensalmente pela fiscalização.",
        "O boletim de medição será aprovado pela fiscalização em 5 dias.",
        "Mensalmente será feita a medição dos serviços.",
        "A medição das quantidades efetivamente executadas no período.",
    ],
)
def test_vocabulario_de_pagamento(trecho: str) -> None:
    assert PERTINENCIA["pagamento"].vocabulario.search(sem_acento(trecho))


@pytest.mark.parametrize(
    "trecho",
    [
        "Efetuar a medição das pressões através de manômetros portáteis.",
        "A medição de vazão será feita com equipamento ultrassônico aferido.",
        "O nível do reservatório será objeto de medição contínua por telemetria.",
    ],
)
def test_fora_do_vocabulario_de_pagamento(trecho: str) -> None:
    assert not PERTINENCIA["pagamento"].vocabulario.search(sem_acento(trecho))


def test_suspensao_da_operacao_nao_e_penalidade() -> None:
    """ "Suspensão do abastecimento" não é sanção; "suspensão temporária de participação em
    licitação" é."""
    operacao = (
        "A suspensão do abastecimento deverá ser comunicada aos usuários com 48 horas de"
        " antecedência."
    )
    sancao = (
        "Suspensão temporária de participação em licitação e impedimento de contratar com a"
        " Administração por até 2 anos."
    )
    exigencias, descartados = _extrair(
        "\n".join([operacao, sancao]),
        [
            _achado("penalidade", "suspensão", None, "", operacao),
            _achado("penalidade", "suspensão temporária", None, "", sancao),
        ],
    )
    assert descartados == 1
    assert [r.trecho for r in exigencias.riscos] == [sancao]


def test_resumo_do_modelo_so_com_palavras_do_trecho() -> None:
    """ "meção mensal" (palavra corrompida pelo modelo) e "medição mensal" num trecho que não
    fala de medição (o exemplo do prompt copiado) não aparecem; o resumo sustentado fica."""
    exigencias, _ = _extrair(
        "\n".join([MEDICAO_MENSAL, PRAZO_DE_PAGAMENTO]),
        [
            _achado("pagamento", "meção mensal", None, "", MEDICAO_MENSAL),
            _achado("pagamento", "medição mensal", 30, "dias", PRAZO_DE_PAGAMENTO),
        ],
    )
    assert [r.descricao for r in exigencias.riscos] == ["", ""]
    exigencias, _ = _extrair(
        "\n".join([MEDICAO_MENSAL, PRAZO_DE_PAGAMENTO]),
        [
            _achado("pagamento", "medição mensal", None, "", MEDICAO_MENSAL),
            _achado("pagamento", "Mensalmente; prazo de 30 dias", 30, "dias", PRAZO_DE_PAGAMENTO),
        ],
    )
    assert [r.descricao for r in exigencias.riscos] == [
        "medição mensal",
        "Mensalmente; prazo de 30 dias",
    ]


@pytest.mark.parametrize(
    ("valor", "sustentado"),
    [
        ("multa por dia de atraso", True),
        ("rejeição do objeto", True),
        ("multa de mora", True),
        ("meção mensal", False),
        ("boleto ou depósito em conta", False),
        ("multa de 10% do contrato", False),
    ],
)
def test_resumo_sustentado(valor: str, sustentado: bool) -> None:
    trecho = (
        "Multa moratória de 0,5% por dia de atraso; os objetos poderão ser rejeitados, no todo"
        " ou em parte, e a medição será mensal."
    )
    assert resumo_sustentado(valor, trecho) is sustentado
