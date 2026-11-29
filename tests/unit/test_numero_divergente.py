"""Número citado diferente do edital: o achado fica, sem o número, e a comparação dá
`verificar` com o trecho do edital. Nunca some (campo vazio lê como "não exige")."""

from decimal import Decimal

import pytest

from radar.analise.comparacao import comparar
from radar.analise.exigencias import Achado
from radar.analise.normalizacao import ancorar, juntar
from radar.analise.perfil import AtestadoPerfil, Perfil


def _achado(campo: str, valor: str, numero: float, unidade: str, trecho: str) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


PERFIL = Perfil(
    porte="demais",
    capital_social=Decimal("50000000"),
    patrimonio_liquido=Decimal("50000000"),
    garantia_maxima_percentual=Decimal("5"),
    faz_visita_tecnica=True,
    depende_de_consorcio=False,
    documentos=[],
    atestados=[
        AtestadoPerfil(
            descricao="Rede de água", termos=["rede"], quantidade=Decimal("1"), unidade="km"
        )
    ],
)

CAPITAL = (
    "10.2. Capital social mínimo de R$ 1.000.000,00 (um milhão de reais), comprovado pelo"
    " contrato social."
)
PATRIMONIO = (
    "10.3. Comprovação de patrimônio líquido mínimo de R$ 1.000.000,00 (um milhão de reais),"
    " mediante balanço."
)
ATESTADO = "Atestado de execução de rede de água DN150 com extensão mínima de 2.000 m em PEAD."


@pytest.mark.parametrize(
    ("campo", "valor", "numero", "unidade", "texto", "citado", "item"),
    [
        (
            "capital_social_minimo", "", 10000000, "reais", CAPITAL,
            CAPITAL.replace("1.000.000,00", "10.000.000,00"), "capital_social_minimo",
        ),
        (
            "patrimonio_liquido_minimo", "", 10000000, "reais", PATRIMONIO,
            PATRIMONIO.replace("1.000.000,00", "10.000.000,00"), "patrimonio_liquido_minimo",
        ),
        (
            "atestado_tecnico", "rede de água", 20000, "m", ATESTADO,
            ATESTADO.replace("2.000 m", "20.000 m"), "atestados",
        ),
        (
            "atestado_tecnico", "rede de água DN1500", 2000, "m", ATESTADO,
            ATESTADO.replace("DN150", "DN1500"), "atestados",
        ),
    ],
)  # fmt: skip
def test_numero_trocado_fica_sem_numero_e_da_verificar(
    campo: str, valor: str, numero: float, unidade: str, texto: str, citado: str, item: str
) -> None:
    ancorados, descartados = ancorar([_achado(campo, valor, numero, unidade, citado)], texto, 1)
    assert descartados == 0
    [ancorado] = ancorados
    assert ancorado.achado.numero is None
    assert ancorado.achado.trecho == texto  # o trecho guardado é o do edital
    exigencias, _ = juntar(ancorados, None)
    itens = [i for i in comparar(exigencias, PERFIL, False).itens if i.campo == item]
    assert [i.situacao for i in itens] == ["verificar"]
    assert itens[0].trecho == texto


def test_atestado_com_numero_inventado_no_trecho_literal_da_verificar() -> None:
    # Encaixe exato, número que não está no trecho: antes virava "sem quantidade" e "atende".
    achado = _achado("atestado_tecnico", "rede de água", 20000, "m", ATESTADO)
    ancorados, _ = ancorar([achado], ATESTADO, 1)
    exigencias, _ = juntar(ancorados, None)
    [item] = [i for i in comparar(exigencias, PERFIL, False).itens if i.campo == "atestados"]
    assert item.situacao == "verificar"
