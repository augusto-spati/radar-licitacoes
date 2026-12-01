"""Garantia em percentual acima do teto legal é leitura errada, não garantia.

pncp 60509015000101-1-000224/2026 (FDE, conjunto `ajuste`), com o Haiku 5.5: a garantia
contratual saiu 85% em conflito com 5%. O 85 é o limiar da garantia adicional da proposta
inexequível (Lei 14.133, art. 59, § 5º: "proposta inferior a 85% do valor orçado"), não o
percentual da garantia. A lei limita a garantia contratual a 5%, 10% com justificativa (art. 98)
e 30% no seguro-garantia de obra de grande vulto (art. 99); a da proposta, a 1% (art. 58).
"""

from decimal import Decimal

from radar.analise.exigencias import Achado, Exigencias
from radar.analise.normalizacao import ancorar, juntar

ADICIONAL = (
    "Nos casos em que o valor da proposta da licitante vencedora for inferior a 85% (oitenta e "
    "cinco por cento) do valor estimado pela FDE, será exigida da CONTRATADA garantia adicional"
)
CINCO = (
    "A CONTRATADA ofereceu, a título de garantia do contrato e conforme o artigo 98 da Lei "
    "Federal nº 14.133/2021, o montante de 5% (cinco por cento) do valor do mesmo."
)
TEXTO = f"[[pagina 1]]\n{CINCO}\n{ADICIONAL}, equivalente à diferença.\n"


def _juntar(*achados: Achado) -> tuple[Exigencias, int]:
    ancorados, descartados = ancorar(list(achados), TEXTO, 1)
    exigencias, fora = juntar(ancorados, None)
    return exigencias, descartados + fora


def _garantia(numero: float, trecho: str, campo: str = "garantia_contratual") -> Achado:
    return Achado(campo=campo, valor="", numero=numero, unidade="%", trecho=trecho)


def test_limiar_de_85_por_cento_nao_e_garantia_contratual() -> None:
    exigencias, descartados = _juntar(_garantia(5, CINCO), _garantia(85, ADICIONAL))
    garantia = exigencias.garantia_contratual_percentual
    assert garantia is not None
    assert garantia.numero == Decimal(5)
    assert not garantia.conflito
    assert descartados == 1


def test_garantia_acima_do_teto_legal_sozinha_some() -> None:
    exigencias, descartados = _juntar(_garantia(85, ADICIONAL))
    assert exigencias.garantia_contratual_percentual is None
    assert descartados == 1


def test_garantia_da_proposta_acima_do_teto_tambem_some() -> None:
    exigencias, _ = _juntar(_garantia(85, ADICIONAL, "garantia_proposta"))
    assert exigencias.garantia_proposta_percentual is None


def test_garantia_no_teto_do_grande_vulto_continua() -> None:
    trecho = "garantia, na modalidade seguro-garantia, em percentual equivalente a 30% do valor"
    texto = f"[[pagina 1]]\nSerá exigida a prestação de {trecho} inicial do contrato.\n"
    ancorados, _ = ancorar([_garantia(30, trecho)], texto, 1)
    exigencias, _ = juntar(ancorados, None)
    garantia = exigencias.garantia_contratual_percentual
    assert garantia is not None
    assert garantia.numero == Decimal(30)
