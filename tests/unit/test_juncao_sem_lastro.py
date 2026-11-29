"""Re-revisão 2 do PR #65: o número que não confere dá `verificar` também depois da junção."""

from decimal import Decimal

import pytest

from radar.analise.comparacao import comparar
from radar.analise.exigencias import Achado
from radar.analise.normalizacao import ancorar, juntar
from radar.analise.perfil import AtestadoPerfil, Perfil

# Perfil fictício que atende tudo o que é correto nos cenários: só a dúvida dá `verificar`.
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


def _achado(
    campo: str, valor: str = "", numero: float | None = None, unidade: str = "", trecho: str = ""
) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


def _situacoes(achados: list[Achado], texto: str, item: str) -> tuple[list[str], str]:
    ancorados, _ = ancorar(achados, texto, 1)
    exigencias, _ = juntar(ancorados, None)
    comparacao = comparar(exigencias, PERFIL, False)
    return [i.situacao for i in comparacao.itens if i.campo == item], comparacao.veredito


AT = "Atestado de execução de rede de água com extensão mínima de 2.000 m em PEAD."
AT_SEM_QTD = (
    "Atestado de execução de rede de água, em qualquer extensão, comprovando a experiência da"
    " licitante."
)


@pytest.mark.parametrize("ordem", [1, -1])
def test_atestado_sem_quantidade_nao_esconde_o_de_quantidade_trocada(ordem: int) -> None:
    achados = [
        _achado("atestado_tecnico", "rede de água", None, "m", AT_SEM_QTD),
        _achado("atestado_tecnico", "rede de água", 20000, "m", AT.replace("2.000", "20.000")),
    ][::ordem]
    situacoes, veredito = _situacoes(achados, AT_SEM_QTD + "\n" + AT, "atestados")
    assert "verificar" in situacoes
    assert "atende" not in situacoes
    assert veredito != "apto"


P1 = "Patrimônio líquido mínimo de R$ 1.000.000,00 para o lote 1, comprovado por balanço."
P2 = (
    "Patrimônio líquido mínimo de R$ 60.000.000,00 para o lote 2, comprovado por balanço"
    " patrimonial."
)
C1 = "Capital social mínimo de R$ 1.000.000,00 para o lote 1, comprovado pelo contrato."
C2 = "Capital social mínimo de R$ 60.000.000,00 para o lote 2, comprovado pelo contrato."
G1 = "Garantia contratual de 5% (cinco por cento) do valor do contrato do lote 1."
G2 = "Garantia contratual de 10% (dez por cento) do valor do contrato do lote 2."
PZ1 = "Prazo de execução de 12 (doze) meses para o lote 1, contados da ordem de serviço."
PZ2 = "Prazo de execução de 18 (dezoito) meses para o lote 2, contados da ordem de serviço."


@pytest.mark.parametrize(
    ("campo", "item", "unidade", "certo", "numero_certo", "outro", "velho", "novo", "trocado"),
    [
        ("patrimonio_liquido_minimo", "patrimonio_liquido_minimo", "reais",
         P1, 1000000, P2, "60.000.000", "6.000.000", 6000000),
        ("capital_social_minimo", "capital_social_minimo", "reais",
         C1, 1000000, C2, "60.000.000", "6.000.000", 6000000),
        ("garantia_contratual", "garantia_contratual_percentual", "%",
         G1, 5, G2, "10%", "1%", 1),
        ("prazo_execucao", "prazo_execucao_dias", "meses",
         PZ1, 12, PZ2, "18 (dezoito)", "8 (dezoito)", 8),
    ],
)  # fmt: skip
def test_valor_sem_lastro_em_outro_trecho_vira_conflito(
    campo: str,
    item: str,
    unidade: str,
    certo: str,
    numero_certo: float,
    outro: str,
    velho: str,
    novo: str,
    trocado: float,
) -> None:
    achados = [
        _achado(campo, "", numero_certo, unidade, certo),
        _achado(campo, "", trocado, unidade, outro.replace(velho, novo)),
    ]
    ancorados, _ = ancorar(achados, certo + "\n" + outro, 1)
    exigencias, _ = juntar(ancorados, None)
    valor = getattr(exigencias, item)
    assert valor is not None and valor.conflito
    situacoes = [i.situacao for i in comparar(exigencias, PERFIL, False).itens if i.campo == item]
    if item != "prazo_execucao_dias":  # prazo é informativo
        assert situacoes == ["verificar"]
