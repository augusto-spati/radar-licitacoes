"""Trava genérica de pertinência (`PERTINENCIA`): o trecho, ou a janela antes dele, tem o
vocabulário do campo; sem ele, o achado é descartado como `fora_do_campo`."""

import logging

import pytest

from radar.analise.exigencias import CAMPOS, Achado
from radar.analise.normalizacao import PERTINENCIA, ancorar, juntar


def _ancorar(
    campo: str, trecho: str, texto: str, caplog: pytest.LogCaptureFixture, valor: str = ""
) -> tuple[list[str], list[tuple[str, str]]]:
    achado = Achado(campo=campo, valor=valor, numero=None, unidade="", trecho=trecho)
    with caplog.at_level(logging.INFO, logger="radar.analise.normalizacao"):
        ancorados, _ = ancorar([achado], f"[[pagina 5]]\n{texto}", 5)
    motivos = [
        (getattr(r, "motivo", ""), getattr(r, "campo", ""))
        for r in caplog.records
        if r.msg == "achado_descartado"
    ]
    return [a.achado.trecho for a in ancorados], motivos


def test_todo_campo_tem_vocabulario_menos_o_municipio() -> None:
    """O município já exige o nome no trecho; os outros campos estão na tabela."""
    assert set(CAMPOS) - set(PERTINENCIA) == {"municipio_execucao"}


@pytest.mark.parametrize(
    ("campo", "trecho"),
    [
        # SeMAE São Carlos: medição de pressão não é condição de pagamento.
        (
            "pagamento",
            "a equipe da Contratada deverá efetuar a medição das pressões através de manômetros"
            " portáteis e verificar as vazões nos ramais",
        ),
        # Cláusula física de execução não é exigência operacional.
        (
            "exigencia_operacional",
            "30.14 A Contratada não poderá manter mais de 100 m de vala aberta sem o assentamento",
        ),
        # Atualização monetária pelo atraso da Administração não é penalidade nem reajuste.
        (
            "penalidade",
            "No caso de atraso pelo Contratante, os valores devidos ao contratado serão"
            " atualizados monetariamente, sem prejuízo da multa",
        ),
        (
            "reajuste",
            "Atraso no pagamento por culpa do Município acarretará a correção pelo IPCA/IBGE.",
        ),
        # Vigência da ata não é prazo de execução.
        ("prazo_execucao", "A presente Ata de Registro de Preços terá a validade de 12 meses,"),
        # Cessão do contrato não é subcontratação.
        ("subcontratacao", "É vedado à CONTRATADA ceder ou transferir os direitos do Contrato."),
    ],
)
def test_trecho_de_outro_assunto_e_fora_do_campo(
    campo: str, trecho: str, caplog: pytest.LogCaptureFixture
) -> None:
    ancorados, motivos = _ancorar(campo, trecho, trecho, caplog)
    assert ancorados == []
    assert motivos == [("fora_do_campo", campo)]


def test_alinea_da_multa_vale_pela_janela(caplog: pytest.LogCaptureFixture) -> None:
    """A alínea não repete "multa": o caput, logo antes, vale."""
    texto = (
        "11.2 A multa moratória será aplicada na seguinte proporção:\n"
        "a) de 0,5% (meio por cento) ao dia, para atraso de até 15 (quinze) dias corridos;"
    )
    alinea = "de 0,5% (meio por cento) ao dia, para atraso de até 15 (quinze) dias corridos;"
    ancorados, motivos = _ancorar("penalidade", alinea, texto, caplog, valor="multa")
    assert ancorados == [alinea] and motivos == []


def test_garantia_vale_pelo_titulo_logo_antes(caplog: pytest.LogCaptureFixture) -> None:
    texto = "12. DA GARANTIA DE EXECUÇÃO\n12.1 Em valor correspondente a 5% do valor total."
    trecho = "Em valor correspondente a 5% do valor total."
    ancorados, _ = _ancorar("garantia_contratual", trecho, texto, caplog)
    assert ancorados == [trecho]


def test_reajuste_pela_anualidade(caplog: pytest.LogCaptureFixture) -> None:
    trecho = (
        "mediante a aplicação do Índice Nacional de Preços ao Consumidor Amplo - IPCA,"
        " exclusivamente para as obrigações iniciadas e concluídas após a ocorrência da anualidade."
    )
    ancorados, _ = _ancorar("reajuste", trecho, trecho, caplog, valor="IPCA")
    assert ancorados == [trecho]


def test_vocabulario_de_pagamento_sem_janela(caplog: pytest.LogCaptureFixture) -> None:
    """Pagamento não olha a vizinhança: a cláusula técnica a poucas linhas de "pagamento"
    continua fora."""
    texto = (
        "O pagamento será feito em 30 dias. Após os serviços, a equipe deverá efetuar a medição"
        " das pressões através de manômetros portáteis nos ramais e cavaletes."
    )
    trecho = "a equipe deverá efetuar a medição das pressões através de manômetros portáteis"
    ancorados, motivos = _ancorar("pagamento", trecho, texto, caplog)
    assert ancorados == [] and motivos == [("fora_do_campo", "pagamento")]


def test_descricao_do_atestado_sem_lastro_vira_o_texto_do_edital() -> None:
    """O modelo devolve "atestado_tecnico" como descrição: vale o trecho; a quantidade fica."""
    texto = (
        "8.2 Qualificação técnica: atestado de capacidade técnica de execução de rede de"
        " distribuição de água com no mínimo 500 m de extensão."
    )
    trecho = (
        "atestado de capacidade técnica de execução de rede de distribuição de água com no"
        " mínimo 500 m de extensão."
    )
    achados = [
        Achado(
            campo="atestado_tecnico",
            valor="atestado_tecnico",
            numero=500,
            unidade="m",
            trecho=trecho,
        ),
        Achado(
            campo="atestado_tecnico",
            valor="rede de distribuição de água",
            numero=500,
            unidade="m",
            trecho=trecho,
        ),
    ]
    ancorados, _ = ancorar(achados, f"[[pagina 5]]\n{texto}", 5)
    exigencias, _ = juntar(ancorados, None)
    descricoes = sorted(a.descricao for a in exigencias.atestados)
    assert descricoes == [trecho, "rede de distribuição de água"]
    assert all(a.quantidade is not None for a in exigencias.atestados)
