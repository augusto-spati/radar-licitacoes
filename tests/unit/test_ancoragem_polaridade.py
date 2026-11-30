"""Ancoragem quase literal sem trocar o sentido (revisão do PR #65): negação, números."""

import random

import pytest

from radar.analise.exigencias import Achado
from radar.analise.normalizacao import ancorar, juntar
from radar.analise.trechos import dividir


def _achado(
    campo: str, valor: str = "", numero: float | None = None, unidade: str = "", trecho: str = ""
) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


VEDADA_ART15 = (
    "Será vedada a participação de empresas em consórcio, conforme art. 15 da Lei 14.133/2021,"
    " por se tratar de serviço comum de baixa complexidade técnica."
)


@pytest.mark.parametrize(
    ("campo", "valor", "texto", "citado"),
    [
        # "não" apagado
        (
            "consorcio",
            "permitido",
            "5.1. A participação de empresas reunidas em consórcio não será admitida nesta"
            " licitação, conforme justificativa constante do Termo de Referência.",
            "A participação de empresas reunidas em consórcio será admitida nesta licitação,"
            " conforme justificativa constante do Termo de Referência.",
        ),
        # verbo trocado
        ("consorcio", "permitido", VEDADA_ART15, VEDADA_ART15.replace("vedada", "aceita")),
        ("consorcio", "permitido", VEDADA_ART15, VEDADA_ART15.replace("vedada", "permitida")),
        (
            "consorcio",
            "permitido",
            "É vedada a participação de empresas reunidas em consórcio nesta licitação.",
            "É aceita a participação de empresas reunidas em consórcio nesta licitação.",
        ),
        (
            "visita_tecnica",
            "obrigatoria",
            "6.2. A visita técnica não é obrigatória, podendo a licitante declarar que conhece as"
            " condições locais do serviço a ser executado.",
            "6.2. A visita técnica é obrigatória, podendo a licitante declarar que conhece as"
            " condições locais do serviço a ser executado.",
        ),
    ],
)
def test_aproximado_nao_aceita_troca_de_polaridade(
    campo: str, valor: str, texto: str, citado: str
) -> None:
    assert ancorar([_achado(campo, valor, trecho=citado)], texto, 1) == ([], 1)


@pytest.mark.parametrize(
    ("campo", "numero", "unidade", "texto", "citado"),
    [
        (
            "patrimonio_liquido_minimo",
            10000000,
            "reais",
            "10.3. Comprovação de patrimônio líquido mínimo de R$ 1.000.000,00 (um milhão de"
            " reais), mediante balanço.",
            "10.3. Comprovação de patrimônio líquido mínimo de R$ 10.000.000,00 (um milhão de"
            " reais), mediante balanço.",
        ),
        (
            "garantia_contratual",
            50,
            "%",
            "Garantia contratual de 5% (cinco por cento) do valor do contrato, prestada em"
            " qualquer modalidade.",
            "Garantia contratual de 50% (cinco por cento) do valor do contrato, prestada em"
            " qualquer modalidade.",
        ),
        (
            "atestado_tecnico",
            20000,
            "m",
            "Atestado de execução de rede de água DN150 com extensão mínima de 2.000 m em PEAD.",
            "Atestado de execução de rede de água DN150 com extensão mínima de 20.000 m em PEAD.",
        ),
        (
            "atestado_tecnico",
            2000,
            "m",
            "Atestado de execução de rede de água DN150 com extensão mínima de 2.000 m em PEAD.",
            "Atestado de execução de rede de água DN1500 com extensão mínima de 2.000 m em PEAD.",
        ),
    ],
)
def test_aproximado_com_numero_diferente_fica_sem_o_numero(
    campo: str, numero: float, unidade: str, texto: str, citado: str
) -> None:
    # Número trocado ancora com o trecho do edital e perde o número, explicitamente
    # (`numero_sem_lastro`), sem depender da ordem das linhas de `ancorar`. Sumir não pode:
    # campo vazio lê como "não exige" (test_numero_divergente).
    [ancorado], descartados = ancorar([_achado(campo, "rede", numero, unidade, citado)], texto, 1)
    assert descartados == 0
    assert ancorado.achado.numero is None
    assert ancorado.numero_sem_lastro
    assert ancorado.achado.trecho == texto


def test_valor_do_atestado_com_numero_fora_do_trecho_fica_para_conferir() -> None:
    texto = "Atestado de execução de rede de água DN150 com extensão mínima de 2.000 m em PEAD."
    citado = "Atestado de execucao de rede de agua DN150 com extensao minima de 2.000 m em PEAD."
    achado = _achado("atestado_tecnico", "rede de água DN1500", 2000, "m", citado)
    [ancorado], _ = ancorar([achado], texto, 1)
    assert ancorado.achado.numero is None
    assert ancorado.numero_sem_lastro


@pytest.mark.parametrize(
    "texto",
    [
        "Não será permitida a participação de empresas reunidas em consórcio nesta licitação.",
        "Nem será permitida a participação de empresas reunidas em consórcio nesta licitação.",
    ],
)
def test_exato_sem_a_negacao_do_comeco_e_descartado(texto: str) -> None:
    citado = "Será permitida a participação de empresas reunidas em consórcio nesta licitação."
    assert ancorar([_achado("consorcio", "permitido", trecho=citado)], texto, 1) == ([], 1)


def test_negacao_antes_de_vedacao_entra_no_trecho() -> None:
    texto = "12.2. Não poderão participar empresas reunidas em consórcio, nem as estrangeiras."
    citado = "poderão participar empresas reunidas em consórcio"
    [ancorado], descartados = ancorar([_achado("consorcio", "vedado", trecho=citado)], texto, 1)
    assert descartados == 0
    assert ancorado.achado.trecho == "Não poderão participar empresas reunidas em consórcio"
    exigencias, _ = juntar([ancorado], None)
    assert exigencias.consorcio is not None and exigencias.consorcio.valor == "vedado"


def test_negacao_de_outra_frase_nao_conta() -> None:
    texto = "A subcontratação não será admitida. Será permitida a participação em consórcio."
    citado = "Será permitida a participação em consórcio."
    [ancorado], descartados = ancorar([_achado("consorcio", "permitido", trecho=citado)], texto, 1)
    assert descartados == 0
    assert ancorado.achado.trecho == citado


@pytest.mark.parametrize(
    "texto",
    [
        "Não será admitida a participação de consór-\ncios nesta licitação.",
        "É vedada a participação de empresas reunidas em con sórcio.",
    ],
)
def test_consorcio_com_hifenizacao_do_pdf_ancora(texto: str) -> None:
    ancorados, descartados = ancorar([_achado("consorcio", "vedado", trecho=texto)], texto, 1)
    assert (len(ancorados), descartados) == (1, 0)


def test_aproximado_atravessa_marcador_de_pagina_e_fica_na_pagina_inicial() -> None:
    # Auditoria de 29/11/2026: a exigência partida pela quebra de página não ancorava e sumia
    # (falso "apto" por omissão). O marcador não conta; a página é a do começo do trecho.
    texto = (
        "[[pagina 3]]\nOs atestados deverão comprovar:\n"
        "Execução de no mínimo 4.500.000 m de pesquisa\n[[pagina 4]]\n"
        "e detecção de vazamentos em redes de distribuição de água."
    )
    citado = (
        "Execução de no mínimo 4.500.000 m de pesquisa e detção de vazamentos em redes de"
        " distribuição de água."
    )
    achado = _achado("atestado_tecnico", "vazamentos", 4500000, "m", citado)
    [ancorado], descartados = ancorar([achado], texto, 3)
    assert (descartados, ancorado.pagina, ancorado.achado.numero) == (0, 3, 4500000)
    assert "[[pagina" not in ancorado.achado.trecho


def test_trecho_longo_demais_nao_vai_ao_aproximado() -> None:
    frase = "Execução de rede de distribuição de água com extensão mínima conforme o projeto. "
    texto = frase * 10
    citado = (frase * 10).replace("distribuição", "distrbuição", 1).strip()
    assert len(citado) > 600
    assert ancorar([_achado("atestado_tecnico", "rede", trecho=citado)], texto, 1) == ([], 1)


def _paginas_simuladas() -> list[str]:
    sorteio = random.Random(65)
    return ["x" * sorteio.randint(2500, 4500) for _ in range(400)]


def _ultima_pagina(caracteres: int, max_trechos: int) -> int:
    return dividir(_paginas_simuladas(), caracteres)[:max_trechos][-1].pagina_final


def test_trechos_de_30_mil_cobrem_ao_menos_o_que_os_de_60_mil_cobriam() -> None:
    # A página repetida entre trechos come mais com trechos menores: 30 mil x 30 parava antes.
    from pathlib import Path

    from radar.analise.provedor import carregar_config_ia

    config = carregar_config_ia(Path(__file__).parents[2] / "config" / "ia.toml")
    antes = _ultima_pagina(60000, 15)
    agora = _ultima_pagina(config.caracteres_por_trecho, config.max_trechos)
    assert agora >= antes


def test_trecho_que_comeca_no_meio_da_palavra_fica_com_a_palavra_inteira() -> None:
    texto = "Atestado de: Execução de rede de água com extensão mínima de 2.000 m em PEAD."
    citado = "xecução de rede de água com extensão mínima de 2.000 m"
    achado = _achado("atestado_tecnico", "rede", 2000, "m", citado)
    [ancorado], _ = ancorar([achado], texto, 1)
    assert ancorado.achado.trecho == "Execução de rede de água com extensão mínima de 2.000 m"
