"""Consórcio "permitido" lido de texto hipotético ou condicional (01/12/2026, Haiku 5.5 em
produção). Nos editais da Sanepar que vedam consórcio (12.2 e), um "permitido" a mais deixava
o campo em conflito, e o edital ia para `verificar` em vez de `inapto`. "No caso de a
Proponente utilizar atestado de contrato executado sob o regime de consórcio", "Na hipótese de
participação sob o regime de consórcio" e "Quando permitida a participação de consórcio" não
dizem que o consórcio é admitido. Os trechos são cópias do texto extraído dos editais públicos
do conjunto de evals."""

import pytest

from radar.analise.exigencias import Achado
from radar.analise.normalizacao import ancorar, juntar

# sanepar OE-299/26, p. 5, 12.2 e (a vedação de verdade).
VEDACAO_SANEPAR = (
    "12.2. Não poderão participar da presente Licitação empresas:\n"
    "d) com registro no Cadastro Nacional de Condenações Cíveis por Ato de Improbidade \n"
    "Administrativa;\n"
    "e) que estejam constituídas sob a forma de consórcio.\n"
    "13. INFORMAÇÕES E CONSULTAS\n"
)
# sanepar OE-299/26, p. 12, 22.2.2.1.3 (mesmo texto em OE-301, OE-330, OE-337 e OE-345).
ATESTADO_EM_CONSORCIO = (
    "22.2.2.1.3. No caso de a Proponente utilizar para comprovação das exigências mínimas,"
    " atestado(s) \nde obras, referente(s) a contratos executados sob o regime de consórcio, as"
    " quantidades consideradas \nserão apenas aquelas relativas à parcela de participação da"
    " Proponente na composição do consórcio, \nconforme estiver discriminado no atestado. \n"
)
# sanepar OE-337/26, p. 79: Resolução de habilitação econômico-financeira anexada ao edital.
RESOLUCAO_SANEPAR = (
    "faturamento.\nNa hipótese de participação sob o \nregime de consórcio, para as \nempresas"
    " que serão responsáveis \napenas pelo fornecimento \n(empresas fornecedoras) de \n"
    "material/equipamentos, e que não \nse enquadrem como empresa da \nEngenharia (executoras),"
    " devem \nser exigidos parâmetros \nequivalentes aos prestadores de \nserviços terceirizados"
    " sem mão de \nobra dedicada para os indicadores \nde Liquidez Corrente, Geral e \n"
    "Endividamento, conforme item \n“D”."
)
# pncp 44498467000189-1-001039/2026, p. 13, 7.3: texto-padrão num edital que veda consórcio.
CONDICIONAL_001039 = (
    "7.3. Quando permitida a participação de consórcio de empresas, a habilitação técnica,"
    " quando exigida, será feita por meio do somatório dos quantitativos de cada consorciado e,"
    " para efeito de habilitação econômico-financeira, quando exigida, será observado o"
    " somatório dos valores de cada consorciado. "
)
# sanepar OE-307/26, p. 5 e 16: edital que admite consórcio.
ADMISSAO_SANEPAR = (
    "12.1.1. A participação nesta Licitação se dará isoladamente ou sob o regime de consórcio.\n"
    "12.1.2. Não será permitida a participação em consórcio de empresa que esteja participando"
    " como \nProponente isolada. \n"
    "22.6.1.2. Deverá ser apresentado compromisso de constituição do consórcio, público ou"
    " particular, \nsubscrito por todas as consorciadas, de acordo com a legislação vigente. \n"
)


def _consorcio(valor: str, trecho: str) -> Achado:
    return Achado(campo="consorcio", valor=valor, numero=None, unidade="", trecho=trecho)


@pytest.mark.parametrize(
    ("texto", "trecho"),
    [
        (
            ATESTADO_EM_CONSORCIO,
            "atestado(s) de obras, referente(s) a contratos executados sob o regime de consórcio",
        ),
        (ATESTADO_EM_CONSORCIO, "contratos executados sob o regime de consórcio"),
        (RESOLUCAO_SANEPAR, "Na hipótese de participação sob o regime de consórcio"),
        (
            CONDICIONAL_001039,
            "Quando permitida a participação de consórcio de empresas, a habilitação técnica,"
            " quando exigida, será feita por meio do somatório dos quantitativos de cada"
            " consorciado e, ",
        ),
    ],
)
def test_consorcio_permitido_de_texto_hipotetico_e_descartado(texto: str, trecho: str) -> None:
    ancorados, descartados = ancorar(
        [_consorcio("permitido", trecho)], f"[[pagina 12]]\n{texto}", 12
    )
    assert (ancorados, descartados) == ([], 1)


@pytest.mark.parametrize("texto", [ATESTADO_EM_CONSORCIO, RESOLUCAO_SANEPAR])
def test_vedacao_da_sanepar_sem_conflito_com_o_texto_hipotetico(texto: str) -> None:
    pagina = f"[[pagina 5]]\n{VEDACAO_SANEPAR}{texto}"
    achados = [
        _consorcio("vedado", "e) que estejam constituídas sob a forma de consórcio."),
        _consorcio("permitido", "sob o regime de consórcio"),
    ]
    ancorados, _ = ancorar(achados, pagina, 5)
    exigencias, _ = juntar(ancorados, None)
    assert exigencias.consorcio is not None
    assert (exigencias.consorcio.valor, exigencias.consorcio.conflito) == ("vedado", False)


@pytest.mark.parametrize(
    "trecho",
    [
        "A participação nesta Licitação se dará isoladamente ou sob o regime de consórcio.",
        "Deverá ser apresentado compromisso de constituição do consórcio, público ou particular,"
        " subscrito por todas as consorciadas",
    ],
)
def test_admissao_de_verdade_continua_permitido(trecho: str) -> None:
    ancorados, descartados = ancorar(
        [_consorcio("permitido", trecho)], f"[[pagina 5]]\n{ADMISSAO_SANEPAR}", 5
    )
    assert descartados == 0
    [item] = ancorados
    assert item.achado.valor == "permitido"


def test_vedado_em_texto_hipotetico_nao_muda() -> None:
    # A guarda é só do "permitido": a vedação segue as regras dela.
    ancorados, descartados = ancorar(
        [_consorcio("vedado", "e) que estejam constituídas sob a forma de consórcio.")],
        f"[[pagina 5]]\n{VEDACAO_SANEPAR}{ATESTADO_EM_CONSORCIO}",
        5,
    )
    assert descartados == 0
    [item] = ancorados
    assert item.achado.valor == "vedado"
