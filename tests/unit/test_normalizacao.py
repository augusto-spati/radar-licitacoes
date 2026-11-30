from decimal import Decimal

import pytest

from radar.analise.exigencias import Achado
from radar.analise.normalizacao import (
    AchadoAncorado,
    ancorar,
    juntar,
    normalizar_unidade,
    numeros_do_texto,
)


def _achado(
    campo: str, valor: str = "", numero: float | None = None, unidade: str = "", trecho: str = "t"
) -> Achado:
    return Achado.model_validate(
        {"campo": campo, "valor": valor, "numero": numero, "unidade": unidade, "trecho": trecho}
    )


def _ancorado(
    campo: str, valor: str = "", numero: float | None = None, unidade: str = "", pagina: int = 1
) -> AchadoAncorado:
    return AchadoAncorado(_achado(campo, valor, numero, unidade, f"trecho de {campo}"), pagina)


TEXTO = (
    "[[pagina 6]]\nItem 8.1. Exige-se capital  social\nmínimo de R$ 100.000,00.\n"
    "[[pagina 7]]\nA visita técnica é obrigatória."
)


def test_trecho_parafraseado_descartado() -> None:
    ancorados, descartados = ancorar(
        [_achado("capital_social_minimo", trecho="o capital mínimo é de cem mil reais")], TEXTO, 6
    )
    assert ancorados == []
    assert descartados == 1


def test_trecho_vazio_descartado() -> None:
    ancorados, descartados = ancorar([_achado("consorcio", "vedado", trecho="  ")], TEXTO, 6)
    assert ancorados == []
    assert descartados == 1


def test_trecho_com_quebra_de_linha_ancora() -> None:
    ancorados, descartados = ancorar(
        [_achado("capital_social_minimo", trecho="Capital social mínimo")], TEXTO, 6
    )
    assert descartados == 0
    assert ancorados[0].pagina == 6


def test_pagina_vem_do_marcador() -> None:
    ancorados, _ = ancorar(
        [_achado("visita_tecnica", "obrigatoria", trecho="A visita técnica é obrigatória.")],
        TEXTO,
        6,
    )
    assert ancorados[0].pagina == 7


def test_sem_marcador_usa_pagina_inicial() -> None:
    texto = "é vedada a participação em consórcio"
    ancorados, _ = ancorar(
        [_achado("consorcio", "vedado", trecho="vedada a participação em consórcio")], texto, 12
    )
    assert ancorados[0].pagina == 12


def test_numeros_diferentes_ficam_com_maior_e_conflito() -> None:
    exigencias, _ = juntar(
        [
            _ancorado("capital_social_minimo", numero=100000, pagina=3),
            _ancorado("capital_social_minimo", numero=150000, pagina=9),
        ],
        None,
    )
    assert exigencias.capital_social_minimo is not None
    assert exigencias.capital_social_minimo.numero == Decimal("150000")
    assert exigencias.capital_social_minimo.pagina == 9
    assert exigencias.capital_social_minimo.conflito is True


def test_mesmo_numero_sem_conflito() -> None:
    exigencias, _ = juntar(
        [
            _ancorado("garantia_contratual", "seguro", 5, "%"),
            _ancorado("garantia_contratual", "seguro", 5, "%"),
        ],
        None,
    )
    assert exigencias.garantia_contratual_percentual is not None
    assert exigencias.garantia_contratual_percentual.numero == Decimal("5")
    assert exigencias.garantia_contratual_percentual.conflito is False


def test_duplicata_da_sobreposicao_conta_uma_vez() -> None:
    atestado = _ancorado("atestado_tecnico", "Pesquisa de vazamentos", 500, "km")
    exigencias, _ = juntar([atestado, atestado], None)
    assert len(exigencias.atestados) == 1


def test_atestados_diferentes_por_uniao() -> None:
    exigencias, _ = juntar(
        [
            _ancorado("atestado_tecnico", "Pesquisa de vazamentos", 500, "km"),
            _ancorado("atestado_tecnico", "Troca de hidrômetros", 2000, "hidrometros"),
        ],
        None,
    )
    assert [(a.unidade, a.quantidade) for a in exigencias.atestados] == [
        ("km", Decimal("500")),
        ("un", Decimal("2000")),
    ]


def test_precedencia_visita() -> None:
    exigencias, _ = juntar(
        [_ancorado("visita_tecnica", "facultativa"), _ancorado("visita_tecnica", "obrigatoria")],
        None,
    )
    assert exigencias.visita_tecnica is not None
    assert exigencias.visita_tecnica.valor == "obrigatoria"
    assert exigencias.visita_tecnica.conflito is True


@pytest.mark.parametrize(
    ("campo", "valores", "esperado"),
    [
        ("consorcio", ["permitido", "vedado"], "vedado"),
        # Exclusivos + cota = edital misto: `cota` (critério 8 de evals/revisao).
        ("me_epp", ["ampla", "exclusiva", "cota"], "cota"),
        ("me_epp", ["exclusiva", "cota"], "cota"),
        ("me_epp", ["ampla", "exclusiva"], "exclusiva"),
        ("me_epp", ["ampla", "cota"], "cota"),
        ("visita_tecnica", ["Não exigida", "facultativa"], "facultativa"),
    ],
)
def test_precedencia_categorias(campo: str, valores: list[str], esperado: str) -> None:
    exigencias, descartados = juntar([_ancorado(campo, v) for v in valores], None)
    categoria = getattr(exigencias, campo)
    assert descartados == 0
    assert categoria.valor == esperado
    assert categoria.conflito is True


def test_percentual_vira_reais_com_valor_estimado() -> None:
    exigencias, _ = juntar(
        [_ancorado("patrimonio_liquido_minimo", "percentual", 10, "%")], Decimal("2000000")
    )
    assert exigencias.patrimonio_liquido_minimo is not None
    assert exigencias.patrimonio_liquido_minimo.numero == Decimal("200000")
    assert "10%" in exigencias.patrimonio_liquido_minimo.observacao


def test_percentual_sem_valor_estimado() -> None:
    exigencias, _ = juntar([_ancorado("capital_social_minimo", "percentual", 10, "%")], None)
    assert exigencias.capital_social_minimo is not None
    assert exigencias.capital_social_minimo.numero is None
    assert "10%" in exigencias.capital_social_minimo.observacao


def test_capital_com_valor_em_texto_fica_em_reais() -> None:
    # Na sonda, os modelos puseram "250.000,00" no `valor` em vez de "".
    exigencias, descartados = juntar(
        [_ancorado("capital_social_minimo", "250.000,00", 250000, "reais")], None
    )
    assert descartados == 0
    assert exigencias.capital_social_minimo is not None
    assert exigencias.capital_social_minimo.numero == Decimal("250000")


def test_meses_viram_dias() -> None:
    exigencias, _ = juntar([_ancorado("prazo_execucao", "", 12, "meses")], None)
    assert exigencias.prazo_execucao_dias is not None
    assert exigencias.prazo_execucao_dias.numero == Decimal("360")


def test_prazo_em_dias() -> None:
    exigencias, _ = juntar([_ancorado("prazo_execucao", "", 90, "dias corridos")], None)
    assert exigencias.prazo_execucao_dias is not None
    assert exigencias.prazo_execucao_dias.numero == Decimal("90")


def test_metros_viram_km() -> None:
    exigencias, _ = juntar([_ancorado("atestado_tecnico", "Rede de água", 5000, "metros")], None)
    assert exigencias.atestados[0].quantidade == Decimal("5")
    assert exigencias.atestados[0].unidade == "km"


@pytest.mark.parametrize(
    ("unidade", "esperado"),
    [
        ("metros", ("km", Decimal("0.001"))),
        ("m", ("km", Decimal("0.001"))),
        ("km", ("km", Decimal("1"))),
        ("Quilômetros", ("km", Decimal("1"))),
        ("un", ("un", Decimal("1"))),
        ("unidades", ("un", Decimal("1"))),
        ("hidrômetros", ("un", Decimal("1"))),
        ("leituras", ("leitura", Decimal("1"))),
        ("ligações", ("ligacao", Decimal("1"))),
        ("Pontos", ("pontos", Decimal("1"))),
    ],
)
def test_normalizar_unidade(unidade: str, esperado: tuple[str, Decimal]) -> None:
    assert normalizar_unidade(unidade) == esperado


def test_valor_fora_do_vocabulario_descartado() -> None:
    exigencias, descartados = juntar([_ancorado("visita_tecnica", "talvez")], None)
    assert exigencias.visita_tecnica is None
    assert descartados == 1


def test_documento_desconhecido_descartado() -> None:
    exigencias, descartados = juntar(
        [
            _ancorado("documento_habilitacao", "certidao_fgts"),
            _ancorado("documento_habilitacao", "alvara_de_funcionamento"),
            _ancorado("documento_habilitacao", "certidao_fgts"),
        ],
        None,
    )
    assert [d.valor for d in exigencias.documentos] == ["certidao_fgts"]
    assert descartados == 1


def test_prazo_com_unidade_desconhecida_descartado() -> None:
    exigencias, descartados = juntar([_ancorado("prazo_execucao", "", 3, "semestres")], None)
    assert exigencias.prazo_execucao_dias is None
    assert descartados == 1


# Revisão final: trecho curto demais ancora em qualquer lugar ("de" está em todo edital) e o
# número pode ser inventado mesmo com trecho literal.
EDITAL_NUMEROS = (
    "[[pagina 3]]\nO capital social mínimo exigido é de R$ 250.000,00 (duzentos e cinquenta mil"
    " reais). O patrimônio líquido mínimo será de R$ 250 mil. Garantia contratual de 5% do"
    " valor do contrato. Prazo de execução: 6 (seis) meses. Atestado de pesquisa de"
    " vazamentos em no mínimo 500 km de rede. Capital integralizado de 250.000 reais."
)


def test_trecho_curto_demais_descartado_mesmo_existindo() -> None:
    ancorados, descartados = ancorar(
        [_achado("capital_social_minimo", numero=999999, unidade="reais", trecho="de")],
        EDITAL_NUMEROS,
        3,
    )
    assert ancorados == []
    assert descartados == 1


@pytest.mark.parametrize(
    ("campo", "numero", "unidade", "trecho"),
    [
        ("capital_social_minimo", 250000, "reais", "capital social mínimo exigido é de R$ 250.000,00"),  # noqa: E501
        ("capital_social_minimo", 250000, "reais", "Capital integralizado de 250.000 reais"),
        ("patrimonio_liquido_minimo", 250000, "reais", "patrimônio líquido mínimo será de R$ 250 mil"),  # noqa: E501
        ("garantia_contratual", 5, "%", "Garantia contratual de 5% do valor do contrato"),
        ("prazo_execucao", 6, "meses", "Prazo de execução: 6 (seis) meses."),
        ("atestado_tecnico", 500, "km", "pesquisa de vazamentos em no mínimo 500 km de rede"),
        # o modelo converteu para metros: vale o número já normalizado (500 km)
        ("atestado_tecnico", 500000, "metros", "pesquisa de vazamentos em no mínimo 500 km de rede"),  # noqa: E501
    ],
)  # fmt: skip
def test_numero_presente_no_trecho_mantido(
    campo: str, numero: float, unidade: str, trecho: str
) -> None:
    [ancorado], descartados = ancorar(
        [_achado(campo, numero=numero, unidade=unidade, trecho=trecho)], EDITAL_NUMEROS, 3
    )
    assert descartados == 0
    assert ancorado.achado.numero == numero


def test_numero_inventado_vira_nulo_e_verificar() -> None:
    trecho = "capital social mínimo exigido é de R$ 250.000,00"
    [ancorado], descartados = ancorar(
        [_achado("capital_social_minimo", numero=999999, unidade="reais", trecho=trecho)],
        EDITAL_NUMEROS,
        3,
    )
    assert descartados == 0
    assert ancorado.achado.numero is None
    exigencias, _ = juntar([ancorado], None)
    assert exigencias.capital_social_minimo is not None
    assert exigencias.capital_social_minimo.numero is None  # a comparação dá `verificar`


def test_numero_de_categoria_nao_e_conferido() -> None:
    trecho = "Licitação de ampla participação, sem cota de 25% para ME/EPP"
    texto = f"[[pagina 3]]\n{trecho}. Garantia contratual de 5% do valor do contrato."
    [ancorado], _ = ancorar([_achado("me_epp", "ampla", trecho=trecho)], texto, 3)
    assert ancorado.achado.numero is None


def test_me_epp_misto_fica_cota_com_conflito() -> None:
    exigencias, _ = juntar(
        [_ancorado("me_epp", "exclusiva"), _ancorado("me_epp", "cota")],
        None,
    )
    assert exigencias.me_epp is not None
    assert exigencias.me_epp.valor == "cota"
    assert exigencias.me_epp.conflito is True


# --- Valor estimado, orçamento sigiloso e município tirados do edital ---------------------

TEXTO_SANEPAR = (
    "[[pagina 3]]\nO valor estimado da contratação é de R$ 2.500.000,00 (dois milhões e "
    "quinhentos mil reais).\n[[pagina 4]]\nLocal de execução das obras: município de "
    "SÃO JOSÉ DOS PINHAIS/PR.\nO orçamento estimado da contratação é sigiloso, nos termos do "
    "art. 34 da Lei 13.303/2016."
)
TRECHO_VALOR = "O valor estimado da contratação é de R$ 2.500.000,00"
TRECHO_LOCAL = "Local de execução das obras: município de SÃO JOSÉ DOS PINHAIS/PR."


def test_valor_estimado_com_numero_no_trecho_ancora() -> None:
    ancorados, descartados = ancorar(
        [_achado("valor_estimado", numero=2500000, unidade="reais", trecho=TRECHO_VALOR)],
        TEXTO_SANEPAR,
        1,
    )
    assert descartados == 0
    exigencias, _ = juntar(ancorados, None)
    assert exigencias.valor_estimado is not None
    assert exigencias.valor_estimado.numero == Decimal("2500000")
    assert exigencias.valor_estimado.pagina == 3


def test_valor_estimado_inventado_some() -> None:
    """Número fora do trecho vira nulo na ancoragem; valor sem número é descartado na junção."""
    ancorados, _ = ancorar(
        [_achado("valor_estimado", numero=3100000, unidade="reais", trecho=TRECHO_VALOR)],
        TEXTO_SANEPAR,
        1,
    )
    exigencias, descartados = juntar(ancorados, None)
    assert exigencias.valor_estimado is None
    assert exigencias.orcamento_sigiloso is None
    assert descartados == 1


def test_orcamento_sigiloso_precisa_da_palavra_no_trecho() -> None:
    sigiloso = _achado(
        "valor_estimado", "sigiloso", trecho="O orçamento estimado da contratação é sigiloso"
    )
    inventado = _achado("valor_estimado", "sigiloso", trecho=TRECHO_VALOR)
    ancorados, descartados = ancorar([sigiloso, inventado], TEXTO_SANEPAR, 1)
    assert descartados == 1
    exigencias, _ = juntar(ancorados, None)
    assert exigencias.orcamento_sigiloso is not None
    assert exigencias.orcamento_sigiloso.pagina == 4
    assert exigencias.valor_estimado is None


def test_valor_escrito_vence_sigiloso() -> None:
    exigencias, _ = juntar(
        [_ancorado("valor_estimado", "sigiloso"), _ancorado("valor_estimado", "", 500000)], None
    )
    assert exigencias.valor_estimado is not None
    assert exigencias.orcamento_sigiloso is None


def _valores(*numeros: float) -> list[AchadoAncorado]:
    return [_ancorado("valor_estimado", "", n, "reais") for n in numeros]


def test_valores_diferentes_ficam_com_o_mais_citado_e_conflito() -> None:
    """Um valor maior citado uma vez (seguro, contrato de referência) não vence."""
    exigencias, _ = juntar(_valores(2500000, 2500000, 5000000), None)
    assert exigencias.valor_estimado is not None
    assert exigencias.valor_estimado.numero == Decimal("2500000")
    assert exigencias.valor_estimado.conflito


def test_empate_de_citacoes_fica_com_o_maior_e_conflito() -> None:
    exigencias, _ = juntar(_valores(400000, 1000000), None)
    assert exigencias.valor_estimado is not None
    assert exigencias.valor_estimado.numero == Decimal("1000000")
    assert exigencias.valor_estimado.conflito


def test_total_que_e_a_soma_dos_lotes_sem_conflito() -> None:
    exigencias, _ = juntar(_valores(300000, 700000, 1000000, 700000), None)
    assert exigencias.valor_estimado is not None
    assert exigencias.valor_estimado.numero == Decimal("1000000")
    assert not exigencias.valor_estimado.conflito


def test_valor_abaixo_do_minimo_e_descartado() -> None:
    """Abaixo de R$ 1.000 ("13.303" lido como decimal, "art. 999") não é valor estimado; o ano
    "2026" cai antes, por não estar num trecho de valor."""
    exigencias, descartados = juntar(_valores(999, 13.303), None)
    assert exigencias.valor_estimado is None
    assert descartados == 2


@pytest.mark.parametrize(
    "trecho",
    [
        "Garantia contratual de 5% do valor estimado, R$ 125.000,00",
        "seguro de responsabilidade civil com valor total de R$ 5.000.000,00",
        "capital social da Companhia: valor total de R$ 9.000.000.000,00",
        "multa de R$ 50.000,00 sobre o valor global do contrato",
        "atestado de obra com valor global de R$ 3.000.000,00",
        # Re-revisão 2: abreviatura, item numerado, texto depois do número, "; ou seja".
        "Garantia de 5% do valor estimado, nos termos do art. 96 da Lei 14.133, no valor de "
        "R$ 125.000,00",
        "A garantia contratual, prevista no item 8. 2, corresponde a 5% do valor estimado: "
        "R$ 125.000,00",
        "R$ 125.000,00 (cento e vinte e cinco mil reais), correspondente a 5% do valor "
        "estimado, a título de garantia",
        "Capital social mínimo correspondente a 10% do valor estimado da contratação; ou seja, "
        "R$ 250.000,00",
        "O seguro deverá cobrir o valor total da obra. Importância segurada de R$ 5.000.000,00",
    ],
)
def test_valor_de_outra_coisa_e_descartado(trecho: str) -> None:
    numero = max(numeros_do_texto(trecho))
    texto = f"[[pagina 1]]\n{trecho}"
    ancorados, descartados = ancorar(
        [_achado("valor_estimado", numero=float(numero), unidade="reais", trecho=trecho)], texto, 1
    )
    assert (ancorados, descartados) == ([], 1)


def test_trecho_sem_palavra_de_valor_e_descartado() -> None:
    trecho = "O prazo de execução é de 2026 dias corridos a contar da ordem"
    ancorados, descartados = ancorar(
        [_achado("valor_estimado", numero=2026, unidade="reais", trecho=trecho)], trecho, 1
    )
    assert (ancorados, descartados) == ([], 1)


@pytest.mark.parametrize(
    "trecho",
    [
        "O valor estimado da contratação é de R$ 2.500.000,00",
        "O orçamento estimado para a obra é de R$ 2.500.000,00",
        "preço máximo aceitável de R$ 2.500.000,00 para o lote único",
        # Obra da Sanepar: o valor vem "com BDI"; o BDI só é mencionado, não é o número.
        "O valor estimado da obra é de R$ 2.500.000,00, com BDI de 24,5%",
        "Valor estimado: R$ 2.500.000,00 (data-base: orçamento Sanepar), incluso BDI",
        "O valor global estimado, incluído o BDI, é de R$ 2.500.000,00",
        "Valor estimado com BDI: R$ 2.500.000,00",
    ],
)
def test_trecho_de_valor_estimado_ancora(trecho: str) -> None:
    ancorados, descartados = ancorar(
        [_achado("valor_estimado", numero=2500000, unidade="reais", trecho=trecho)], trecho, 1
    )
    assert (len(ancorados), descartados) == (1, 0)


@pytest.mark.parametrize(
    "trecho",
    [
        "O valor estimado de R$ 2.500.000,00 inclui o valor do BDI de R$ 500.000,00",
        "Valor estimado da obra: R$ 2.500.000,00; capital social mínimo de R$ 250.000,00",
        "O valor estimado é de R$ 2.500.000,00; a garantia contratual será de 5%",
    ],
)
def test_trecho_com_outro_valor_nao_sustenta_nenhum_numero(trecho: str) -> None:
    """Na dúvida, nada: o trecho que também fala de BDI, capital ou garantia não sustenta nem o
    valor estimado (o card fica "—" em vez de arriscar o número errado)."""
    for numero in numeros_do_texto(trecho):
        ancorados, descartados = ancorar(
            [_achado("valor_estimado", numero=float(numero), unidade="reais", trecho=trecho)],
            trecho,
            1,
        )
        assert (ancorados, descartados) == ([], 1)


@pytest.mark.parametrize(
    "trecho",
    [
        "Os preços ofertados serão mantidos sigilosos até o encerramento dos lances",
        "O valor das propostas é sigiloso até a abertura",
        "Será mantido o sigilo das propostas, ainda que o orçamento seja público",
        "O orçamento é público; as propostas serão sigilosas até a abertura",
    ],
)
def test_preco_ou_valor_das_propostas_sigiloso_nao_e_orcamento(trecho: str) -> None:
    ancorados, descartados = ancorar(
        [_achado("valor_estimado", "sigiloso", trecho=trecho)], trecho, 1
    )
    assert (ancorados, descartados) == ([], 1)


@pytest.mark.parametrize(
    "trecho",
    [
        "O orçamento estimado da contratação é sigiloso, nos termos do art. 34",
        "O valor estimado tem caráter sigiloso, conforme a Lei 13.303",
        "ORÇAMENTO SIGILOSO (art. 34 da Lei 13.303)",
        "Nos termos do art. 34 da Lei 13.303, o valor estimado da contratação é sigiloso",
        # Re-revisão 2: o texto padrão cita a proposta ou o lance como momento da divulgação.
        "O valor estimado do contrato a ser celebrado pela Sanepar será sigiloso, facultando-se "
        "à contratante, mediante justificação, conferir publicidade ao valor estimado, sem "
        "prejuízo da divulgação do detalhamento dos quantitativos e das demais informações "
        "necessárias para a elaboração das propostas",
        "O orçamento estimado da contratação terá caráter sigiloso e será tornado público apenas "
        "e imediatamente após o encerramento da fase de lances",
        "O orçamento de referência é sigiloso, sendo divulgado após a fase de propostas",
    ],
)
def test_orcamento_sigiloso_ancora(trecho: str) -> None:
    ancorados, descartados = ancorar(
        [_achado("valor_estimado", "sigiloso", trecho=trecho)], trecho, 1
    )
    assert (len(ancorados), descartados) == (1, 0)


def test_lotes_de_mesmo_valor_que_somam_o_total_sem_conflito() -> None:
    valores = [
        AchadoAncorado(_achado("valor_estimado", numero=n, unidade="reais", trecho=t), 1)
        for n, t in (
            (1000000, "Lote 1: valor estimado de R$ 1.000.000,00"),
            (1000000, "Lote 2: valor estimado de R$ 1.000.000,00"),
            (1000000, "Lote 2: valor estimado de R$ 1.000.000,00"),  # sobreposição
            (2000000, "Valor global estimado: R$ 2.000.000,00"),
        )
    ]
    exigencias, _ = juntar(valores, None)
    assert exigencias.valor_estimado is not None
    assert exigencias.valor_estimado.numero == Decimal("2000000")
    assert not exigencias.valor_estimado.conflito


def test_sigilo_das_propostas_nao_e_orcamento_sigiloso() -> None:
    trecho = "As propostas serão mantidas em sigilo até a abertura da sessão pública"
    ancorados, descartados = ancorar(
        [_achado("valor_estimado", "sigiloso", trecho=trecho)], trecho, 1
    )
    assert (ancorados, descartados) == ([], 1)
    trecho = "Será mantido o caráter sigiloso das propostas até a fase de lances"
    ancorados, descartados = ancorar(
        [_achado("valor_estimado", "sigiloso", trecho=trecho)], trecho, 1
    )
    assert (ancorados, descartados) == ([], 1)


def test_municipio_precisa_estar_no_trecho() -> None:
    certo = _achado("municipio_execucao", "São José dos Pinhais", trecho=TRECHO_LOCAL)
    inventado = _achado("municipio_execucao", "Curitiba", trecho=TRECHO_LOCAL)
    ancorados, descartados = ancorar([certo, inventado], TEXTO_SANEPAR, 1)
    assert descartados == 1
    exigencias, _ = juntar(ancorados, None)
    assert exigencias.municipio_execucao is not None
    assert exigencias.municipio_execucao.valor == "São José dos Pinhais"
    assert not exigencias.municipio_execucao.conflito


def test_municipio_em_caixa_alta_e_com_uf_fica_so_o_nome() -> None:
    exigencias, _ = juntar([_ancorado("municipio_execucao", "SÃO JOSÉ DOS PINHAIS/PR")], None)
    assert exigencias.municipio_execucao is not None
    assert exigencias.municipio_execucao.valor == "São José dos Pinhais"


def _municipio(valor: str, trecho: str) -> AchadoAncorado:
    return AchadoAncorado(_achado("municipio_execucao", valor, trecho=trecho), 1)


def test_trecho_de_execucao_vence_a_frequencia() -> None:
    exigencias, _ = juntar(
        [
            _municipio("Curitiba", "Rua Engenheiros Rebouças, 1376, Curitiba"),
            _municipio("Curitiba", "Diretoria da Companhia em Curitiba, Paraná"),
            _municipio("Cambé", "Local da obra: município de Cambé, Estado do Paraná"),
        ],
        None,
    )
    assert exigencias.municipio_execucao is not None
    assert exigencias.municipio_execucao.valor == "Cambé"
    assert not exigencias.municipio_execucao.conflito


def test_varios_municipios_de_execucao_ficam_em_conflito() -> None:
    exigencias, _ = juntar(
        [
            _municipio("Cambé", "Obras executadas no município de Cambé"),
            _municipio("Ibiporã", "Obras executadas no município de Ibiporã"),
        ],
        None,
    )
    assert exigencias.municipio_execucao is not None
    assert exigencias.municipio_execucao.conflito


def test_sem_trecho_de_execucao_nomes_diferentes_ficam_em_conflito() -> None:
    exigencias, _ = juntar(
        [_municipio("Londrina", "Prefeitura de Londrina"), _municipio("Cambé", "rede de Cambé")],
        None,
    )
    assert exigencias.municipio_execucao is not None
    assert exigencias.municipio_execucao.conflito


@pytest.mark.parametrize(
    ("valor", "trecho"),
    [
        ("Curitiba", "Fica eleito o foro da Comarca de Curitiba para dirimir questões"),
        ("Curitiba", "A sessão pública será realizada na sede da Sanepar em Curitiba"),
        ("Cambé e Ibiporã", "Obras executadas nos municípios de Cambé e Ibiporã"),
        ("Curitiba", "Abertura na sala de licitações, em Curitiba, às 9h"),
    ],
)
def test_municipio_de_sede_foro_ou_varios_e_descartado(valor: str, trecho: str) -> None:
    ancorados, descartados = ancorar(
        [_achado("municipio_execucao", valor, trecho=trecho)], trecho, 1
    )
    assert (ancorados, descartados) == ([], 1)


def test_sala_tecnica_no_canteiro_nao_e_sede() -> None:
    trecho = "Serviço executado no município de Cambé, com sala técnica no canteiro"
    ancorados, descartados = ancorar(
        [_achado("municipio_execucao", "Cambé", trecho=trecho)], trecho, 1
    )
    assert (len(ancorados), descartados) == (1, 0)


def test_diretoria_executiva_nao_e_trecho_de_execucao() -> None:
    """ "Executiva" não é "execução": a assinatura não vence nem empata com o local da obra."""
    exigencias, _ = juntar(
        [
            _municipio("Curitiba", "Curitiba, 10 de novembro de 2026. Diretoria Executiva"),
            _municipio("Cambé", "As obras serão executadas no município de Cambé"),
        ],
        None,
    )
    assert exigencias.municipio_execucao is not None
    assert exigencias.municipio_execucao.valor == "Cambé"
    assert not exigencias.municipio_execucao.conflito


CAPITAL_PERCENTUAL = _ancorado("capital_social_minimo", "percentual", 10, "%")


def test_percentual_usa_valor_do_edital_sem_valor_da_fonte() -> None:
    exigencias, _ = juntar(
        [CAPITAL_PERCENTUAL, _ancorado("valor_estimado", "", 2500000, "reais")], None
    )
    capital = exigencias.capital_social_minimo
    assert capital is not None
    assert capital.numero == Decimal("250000")
    assert capital.observacao == "10% do valor estimado tirado do edital"
    assert not capital.conflito


def test_percentual_valor_da_fonte_vence_o_do_edital() -> None:
    exigencias, _ = juntar(
        [CAPITAL_PERCENTUAL, _ancorado("valor_estimado", "", 2500000, "reais")],
        Decimal("1000000"),
    )
    capital = exigencias.capital_social_minimo
    assert capital is not None
    assert capital.numero == Decimal("100000")
    assert capital.observacao == "10% do valor estimado"


def test_percentual_nao_usa_valor_do_edital_em_conflito() -> None:
    exigencias, _ = juntar([CAPITAL_PERCENTUAL, *_valores(400000, 1000000)], None)
    capital = exigencias.capital_social_minimo
    assert capital is not None
    assert capital.numero is None
    assert capital.observacao == "10% do valor estimado, que o edital traz com valores diferentes"


@pytest.mark.parametrize("da_fonte", [Decimal(0), Decimal(-1)])
def test_valor_da_fonte_zero_ou_negativo_vale_como_ausente(da_fonte: Decimal) -> None:
    exigencias, _ = juntar([CAPITAL_PERCENTUAL, *_valores(2500000)], da_fonte)
    capital = exigencias.capital_social_minimo
    assert capital is not None
    assert capital.numero == Decimal("250000")
    assert capital.observacao == "10% do valor estimado tirado do edital"
    exigencias, _ = juntar([CAPITAL_PERCENTUAL], da_fonte)
    assert exigencias.capital_social_minimo is not None
    assert exigencias.capital_social_minimo.numero is None


def test_percentual_com_orcamento_sigiloso() -> None:
    exigencias, _ = juntar([CAPITAL_PERCENTUAL, _ancorado("valor_estimado", "sigiloso")], None)
    capital = exigencias.capital_social_minimo
    assert capital is not None
    assert capital.numero is None
    assert capital.observacao == "10% do valor estimado, que o edital diz ser sigiloso"


# Edital Sanepar LE 306/2026 (público), páginas 5 e 12: o Nova Lite cita a cláusula com uma
# letra a menos ("detção") ou sem acento, e a ancoragem exata descartava o atestado.
TEXTO_LE306 = (
    "[[pagina 5]]\n12.2. Não poderão participar da presente Licitação empresas:\n"
    "d) com registro no Cadastro Nacional de Condenações Cíveis;\n"
    "e) que estejam constituídas sob a forma de consórcio.\n"
    "[[pagina 12]]\n22.2.2.1 Atestados de capacidade técnica que comprovem a execução de:\n"
    "QUADRO A\n"
    "• Execução de no mínimo 4.500.000 m de pesquisa e detecção de vazamentos em redes de \n"
    "distribuição de água.\n"
    "39. SUBCONTRATAÇÃO\n39.1. A subcontratação não será permitida.\n"
)
LITERAL_LE306 = (
    "Execução de no mínimo 4.500.000 m de pesquisa e detecção de vazamentos em redes de"
    " distribuição de água."
)


@pytest.mark.parametrize(
    "citado",
    [
        # letras perdidas na cópia (respostas gravadas do OE-306/26)
        "Execução de no mínimo 4.500.000 m de pesquisa e detção de vazamentos em redes de"
        " distribuição de água.",
        # sem acento
        "Execucao de no minimo 4.500.000 m de pesquisa e detecao de vazamentos em redes de"
        " distribuicao de agua.",
    ],
)
def test_trecho_quase_literal_ancora_com_o_texto_do_edital(citado: str) -> None:
    achado = _achado("atestado_tecnico", "detecção de vazamentos", 4500000, "m", citado)
    [ancorado], descartados = ancorar([achado], TEXTO_LE306, 5)
    assert descartados == 0
    assert ancorado.pagina == 12
    assert ancorado.achado.trecho == LITERAL_LE306  # o trecho guardado é o do edital
    assert ancorado.achado.numero == 4500000


def test_trecho_com_muitas_diferencas_continua_descartado() -> None:
    citado = "Execução mínima de 4.500.000 metros de detecção de vazamento na rede de água."
    achado = _achado("atestado_tecnico", "detecção", 4500000, "m", citado)
    assert ancorar([achado], TEXTO_LE306, 5) == ([], 1)


def test_consorcio_vedado_em_lista_de_impedidos_ancora() -> None:
    achado = _achado(
        "consorcio", "vedado", trecho="que estejam constituídas sob a forma de consórcio."
    )
    ancorados, descartados = ancorar([achado], TEXTO_LE306, 5)
    assert descartados == 0
    exigencias, _ = juntar(ancorados, None)
    assert exigencias.consorcio is not None
    assert (exigencias.consorcio.valor, exigencias.consorcio.pagina) == ("vedado", 5)


def test_consorcio_sem_falar_de_consorcio_e_descartado() -> None:
    # OE-345/26: "vedado" tirado da cláusula de subcontratação, que não é consórcio.
    achado = _achado("consorcio", "vedado", trecho="A subcontratação não será permitida.")
    assert ancorar([achado], TEXTO_LE306, 5) == ([], 1)
