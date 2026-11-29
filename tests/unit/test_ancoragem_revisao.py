"""Re-revisão do PR #65: categóricos só com encaixe exato; nos outros campos, só erro de
digitação da mesma palavra; o "não" antes do trecho só derruba o valor que ele contradiz."""

import pytest

from radar.analise.exigencias import Achado
from radar.analise.normalizacao import ancorar


def _achado(
    campo: str, valor: str = "", numero: float | None = None, unidade: str = "", trecho: str = ""
) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


PERMITIDA_ART15 = (
    "5.1. Será permitida a participação de empresas reunidas em consórcio, observadas as regras"
    " do art. 15 da Lei 14.133/2021."
)
SEMELHANTES = (
    "Atestado de execução de serviços de características semelhantes, com no mínimo 4.500.000 m"
    " de pesquisa de vazamentos."
)


@pytest.mark.parametrize(
    ("campo", "valor", "texto", "citado"),
    [
        (
            "visita_tecnica",
            "facultativa",
            "7.1. A visita técnica deverá ser realizada pelo responsável técnico da licitante até o"
            " dia anterior à sessão pública.",
            "7.1. A visita técnica poderá ser realizada pelo responsável técnico da licitante até o"
            " dia anterior à sessão pública.",
        ),
        (
            "consorcio",
            "permitido",
            "8.2. As empresas reunidas em consórcio serão impedidas de participar deste certame,"
            " conforme justificativa no processo administrativo.",
            "8.2. As empresas reunidas em consórcio serão habilitadas a participar deste certame,"
            " conforme justificativa no processo administrativo.",
        ),
        (
            "consorcio",
            "permitido",
            "8.3. A participação de empresas em consórcio fica desautorizada nesta licitação, tendo"
            " em vista a baixa complexidade do objeto.",
            "8.3. A participação de empresas em consórcio fica autorizada nesta licitação, tendo em"
            " vista a baixa complexidade do objeto.",
        ),
        # categórico com erro de digitação: sem encaixe aproximado, descartado
        (
            "consorcio",
            "permitido",
            PERMITIDA_ART15,
            PERMITIDA_ART15.replace("permitida", "permitda"),
        ),
        (
            "garantia_contratual",
            "",
            "Garantia contratual de cinco por cento do valor do contrato, prestada em qualquer das"
            " modalidades legais previstas.",
            "Garantia contratual de dez por cento do valor do contrato, prestada em qualquer das"
            " modalidades legais previstas.",
        ),
    ],
)
def test_antonimo_ou_categorico_aproximado_nao_ancora(
    campo: str, valor: str, texto: str, citado: str
) -> None:
    assert ancorar([_achado(campo, valor, trecho=citado)], texto, 1) == ([], 1)


def test_numero_por_extenso_parecido_nunca_fica_com_o_numero_do_modelo() -> None:
    texto = (
        "Prazo de execução de doze meses, contados da emissão da ordem de serviço, podendo ser"
        " prorrogado nos termos da lei."
    )
    citado = texto.replace("doze", "dois")
    ancorados, _ = ancorar([_achado("prazo_execucao", "", 2, "meses", citado)], texto, 1)
    assert all(a.achado.numero is None for a in ancorados)


def test_categorico_sem_acento_ancora_pelo_encaixe_exato_dobrado() -> None:
    citado = (
        "5.1. Sera permitida a participacao de empresas reunidas em consorcio, observadas as"
        " regras do art. 15 da Lei 14.133/2021."
    )
    ancorados, descartados = ancorar(
        [_achado("consorcio", "permitido", trecho=citado)], PERMITIDA_ART15, 1
    )
    assert (len(ancorados), descartados) == (1, 0)


@pytest.mark.parametrize(
    ("texto", "citado"),
    [
        (SEMELHANTES, SEMELHANTES.replace("semelhantes", "semelhntes")),
        (SEMELHANTES, SEMELHANTES.replace("mínimo", "mínmo")),
        (
            "Será exigida comprovação de execução de no mínimo 2.000 m de rede de distribuição de"
            " água tratada.",
            "Será exigda comprovação de execução de no mínimo 2.000 m de rede de distribuição de"
            " água tratada.",
        ),
    ],
)
def test_erro_de_digitacao_legitimo_ancora_com_o_literal(texto: str, citado: str) -> None:
    numero = 4500000 if "4.500.000" in texto else 2000
    achado = _achado("atestado_tecnico", "rede", numero, "m", citado)
    [ancorado], descartados = ancorar([achado], texto, 1)
    assert descartados == 0
    assert ancorado.achado.trecho == texto
    assert ancorado.achado.numero == numero


def test_palavra_inteira_inserida_ou_apagada_nao_ancora() -> None:
    citado = SEMELHANTES.replace("com no mínimo", "no mínimo")
    achado = _achado("atestado_tecnico", "pesquisa", 4500000, "m", citado)
    assert ancorar([achado], SEMELHANTES, 1) == ([], 1)


@pytest.mark.parametrize(
    ("campo", "valor", "texto", "citado", "guardado"),
    [
        # o "não" confirma o valor
        (
            "visita_tecnica",
            "nao_exigida",
            "Não será exigida visita técnica, sendo facultado à licitante vistoriar o local por"
            " conta própria.",
            "será exigida visita técnica",
            "Não será exigida visita técnica",
        ),
        (
            "visita_tecnica",
            "facultativa",
            "A vistoria não é obrigatória, sendo facultativa a visita técnica ao local das obras.",
            "obrigatória, sendo facultativa a visita técnica ao local das obras.",
            "não é obrigatória, sendo facultativa a visita técnica ao local das obras.",
        ),
        # a vírgula fecha a oração: o "não" de antes não é deste trecho
        (
            "consorcio",
            "permitido",
            "Empresas isoladas ou não, inclusive reunidas em consórcio, poderão participar desta"
            " licitação.",
            "inclusive reunidas em consórcio, poderão participar desta licitação.",
            "inclusive reunidas em consórcio, poderão participar desta licitação.",
        ),
        (
            "consorcio",
            "permitido",
            "5.1. Não se exige visita, permitida a participação de empresas reunidas em consórcio"
            " nesta licitação.",
            "permitida a participação de empresas reunidas em consórcio nesta licitação.",
            "permitida a participação de empresas reunidas em consórcio nesta licitação.",
        ),
        (
            "consorcio",
            "permitido",
            "d) empresas que não tenham sede no país\nÉ permitida a participação de empresas"
            " reunidas em consórcio, limitado a três consorciadas.",
            "É permitida a participação de empresas reunidas em consórcio, limitado a três"
            " consorciadas.",
            "É permitida a participação de empresas reunidas em consórcio, limitado a três"
            " consorciadas.",
        ),
    ],
)
def test_negacao_que_confirma_ou_de_outra_oracao_mantem_o_valor(
    campo: str, valor: str, texto: str, citado: str, guardado: str
) -> None:
    [ancorado], descartados = ancorar([_achado(campo, valor, trecho=citado)], texto, 1)
    assert descartados == 0
    assert ancorado.achado.trecho == guardado


def test_citacao_cortada_com_ponto_final_ancora_no_categorico() -> None:
    # adv65b: o modelo corta a frase e fecha com ponto ("...vistoriar o local.").
    texto = (
        "Não será exigida visita técnica, sendo facultado à licitante vistoriar o local por"
        " conta própria."
    )
    citado = "Não será exigida visita técnica, sendo facultado à licitante vistoriar o local."
    [ancorado], descartados = ancorar(
        [_achado("visita_tecnica", "nao_exigida", trecho=citado)], texto, 1
    )
    assert descartados == 0
    assert ancorado.achado.trecho == citado.removesuffix(".")


def test_dupla_negacao_contradiz_o_vedado() -> None:
    texto = "Não será vedada a participação de empresas reunidas em consórcio, observado o art. 15."
    citado = "será vedada a participação de empresas reunidas em consórcio, observado o art. 15."
    assert ancorar([_achado("consorcio", "vedado", trecho=citado)], texto, 1) == ([], 1)


def test_categorico_com_hifenizacao_no_edital_ancora_pelo_exato() -> None:
    texto = "Não será admitida a participação de consór-\ncios nesta licitação."
    citado = "Não será admitida a participação de consórcios nesta licitação."
    ancorados, descartados = ancorar([_achado("consorcio", "vedado", trecho=citado)], texto, 1)
    assert (len(ancorados), descartados) == (1, 0)
