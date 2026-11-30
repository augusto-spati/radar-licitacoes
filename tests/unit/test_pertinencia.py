"""Trava genérica de pertinência (`PERTINENCIA`): o trecho, ou a janela antes dele, tem o
vocabulário do campo; sem ele, o achado é descartado como `fora_do_campo`."""

import logging
from decimal import Decimal

import pytest

from radar.analise.comparacao import comparar
from radar.analise.exigencias import CAMPOS, Achado
from radar.analise.normalizacao import PERTINENCIA, _dobrar, ancorar, juntar
from radar.analise.perfil import AtestadoPerfil, Perfil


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
            " atualizados monetariamente, mediante aplicação do INPC",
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


# Rodada 2 (revisão adversária): campos do veredito marcam, não descartam.
PERFIL = Perfil(
    porte="demais",
    capital_social=Decimal("1000000"),
    patrimonio_liquido=Decimal("1000000"),
    garantia_maxima_percentual=Decimal("10"),
    faz_visita_tecnica=False,
    depende_de_consorcio=False,
    documentos=["licenca_ambiental"],
    atestados=[
        AtestadoPerfil(descricao="rede", termos=["rede"], quantidade=Decimal("1"), unidade="km")
    ],
)
ENCHIMENTO = "Texto qualquer do edital sem o assunto. " * 15


def _situacoes(achados: list[Achado], texto: str) -> dict[str, str]:
    ancorados, _ = ancorar(achados, f"[[pagina 5]]\n{ENCHIMENTO}{texto}", 5)
    exigencias, _ = juntar(ancorados, None)
    return {i.campo: i.situacao for i in comparar(exigencias, PERFIL, False).itens}


@pytest.mark.parametrize(
    ("campo", "valor", "trecho", "item"),
    [
        (
            "visita_tecnica",
            "obrigatoria",
            "É obrigatório comparecer ao endereço das obras antes da proposta.",
            "visita_tecnica",
        ),
        (
            "me_epp",
            "exclusiva",
            "Itens reservados conforme o art. 48 da norma das contratações locais.",
            "me_epp",
        ),
        (
            "documento_habilitacao",
            "outro",
            "Recibo de quitação da taxa anual do órgão regulador do setor.",
            "documentos",
        ),
    ],
)
def test_campo_do_veredito_sem_vocabulario_fica_em_verificar(
    campo: str, valor: str, trecho: str, item: str, caplog: pytest.LogCaptureFixture
) -> None:
    achado = Achado(campo=campo, valor=valor, numero=None, unidade="", trecho=trecho)
    with caplog.at_level(logging.INFO, logger="radar.analise.normalizacao"):
        situacoes = _situacoes([achado], trecho)
    assert situacoes[item] == "verificar"
    assert any(r.msg == "fora_do_campo_marcado" for r in caplog.records)


def test_garantia_sem_vocabulario_fica_sem_numero() -> None:
    trecho = "A contratada prestará a importância de 5% do valor do contrato até a assinatura."
    achado = Achado(campo="garantia_contratual", valor="", numero=5, unidade="%", trecho=trecho)
    ancorados, descartados = ancorar([achado], f"[[pagina 5]]\n{ENCHIMENTO}{trecho}", 5)
    assert descartados == 0
    assert ancorados[0].numero_sem_lastro and ancorados[0].achado.numero is None


@pytest.mark.parametrize(
    ("campo", "trecho"),
    [
        (
            "capital_social_minimo",
            "valor mínimo de 10% do valor estimado, devidamente integralizado",
        ),
        ("patrimonio_liquido_minimo", "Comprovação de P.L. mínimo de 10% do valor estimado"),
        ("garantia_contratual", "apresentará apólice no valor de 5% do contrato"),
        ("garantia_contratual", "em uma das modalidades previstas no art. 96 da Lei 14.133"),
        ("garantia_proposta", "comprovação do recolhimento de quantia correspondente a 1%"),
        ("visita_tecnica", "declarar que tem pleno conhecimento do objeto e das condições"),
        ("visita_tecnica", "o reconhecimento prévio do local é obrigatório"),
        ("documento_habilitacao", "Licença de operação emitida pela CETESB, válida"),
        ("me_epp", "Aplicam-se os benefícios da LC nº 123/06 aos licitantes"),
        (
            "me_epp",
            "Não se aplica o disposto nos arts. 42 a 49 da Lei Complementar nº 123, de 2006",
        ),
        ("me_epp", "conforme a LC 123/06 e alterações"),
    ],
)
def test_redacoes_da_revisao_tem_vocabulario(campo: str, trecho: str) -> None:
    alvo = _dobrar(trecho)[0]
    assert PERTINENCIA[campo].vocabulario.search(alvo)


@pytest.mark.parametrize(
    "trecho",
    [
        "multa de 0,5% por dia em caso de atraso no pagamento dos salários dos empregados",
        "A multa aplicada será descontada da garantia ou cobrada judicialmente, com atualização"
        " monetária",
    ],
)
def test_excecao_da_penalidade_nao_vence_multa_escrita(
    trecho: str, caplog: pytest.LogCaptureFixture
) -> None:
    ancorados, motivos = _ancorar("penalidade", trecho, trecho, caplog, valor="multa")
    assert ancorados == [trecho] and motivos == []


def test_descricao_do_atestado_sem_lastro_nunca_da_atende() -> None:
    """Descrição trocada pelo trecho, sem quantidade: o termo "rede" do perfil casa no texto
    largo, mas a comparação fica em `verificar` (revisão I4)."""
    trecho = (
        "Atestado de capacidade técnica de execução de rede de distribuição de água; e ligações"
        " domiciliares."
    )
    texto = f"8.2 Qualificação técnica: {trecho}"
    achado = Achado(
        campo="atestado_tecnico", valor="atestado_tecnico", numero=None, unidade="", trecho=trecho
    )
    ancorados, _ = ancorar([achado], f"[[pagina 5]]\n{texto}", 5)
    exigencias, _ = juntar(ancorados, None)
    (atestado,) = exigencias.atestados
    assert atestado.descricao_sem_lastro
    assert atestado.descricao == (
        "Atestado de capacidade técnica de execução de rede de distribuição de água"
    )
    itens = [i for i in comparar(exigencias, PERFIL, False).itens if i.campo == "atestados"]
    assert [i.situacao for i in itens] == ["verificar"]


def test_plural_entre_parenteses_com_ou_sem_espaco_ancora() -> None:
    """O edital escreve "atestado (s)" e o modelo copia "atestado(s)" (rodada 2)."""
    texto = (
        "16.5 Qualificação técnica: apresentação de atestado (s) fornecido (s) por pessoas"
        " jurídicas."
    )
    trecho = "apresentação de atestado(s) fornecido(s) por pessoas jurídicas."
    achado = Achado(
        campo="atestado_tecnico", valor="atestado", numero=None, unidade="", trecho=trecho
    )
    ancorados, descartados = ancorar([achado], f"[[pagina 5]]\n{texto}", 5)
    assert descartados == 0 and len(ancorados) == 1
