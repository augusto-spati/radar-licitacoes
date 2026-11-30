"""Mapa de prospecção: leitura do CSV, nota de potencial de perdas, vencimento e ordem."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from radar.editais.mercado import (
    ErroCsv,
    MunicipioMercado,
    anos_ate,
    chave_municipio,
    ler_arquivo,
    ler_csv,
    ordenar_mercado,
    potencial_perdas,
)

FICTICIOS = Path(__file__).resolve().parents[1] / "dados" / "mercado" / "indicadores_ficticios.csv"


def test_chave_municipio_sem_acento_apostrofo_nem_hifen() -> None:
    assert chave_municipio("Pau D'Alho") == "pau dalho"
    assert chave_municipio("  EMBU-GUAÇU ") == "embu guacu"
    assert chave_municipio("São José do Exemplo") == chave_municipio("SAO JOSE DO EXEMPLO")


def test_le_o_csv_ficticio_e_pula_linha_sem_codigo() -> None:
    linhas = ler_arquivo(FICTICIOS)

    assert len(linhas) == 5
    primeira = linhas[0]
    assert primeira.codigo_ibge == 3599901
    assert primeira.ano == 2023
    assert primeira.perdas_distribuicao == Decimal("48.5")
    assert primeira.perdas_por_ligacao == Decimal("520.3")
    assert primeira.hidrometracao == Decimal("72.1")
    assert primeira.termino_delegacao is None
    vila = linhas[2]
    assert vila.municipio == "Vila D'Água Fictícia"
    assert vila.termino_delegacao == date(2028, 6, 1)
    porto = linhas[3]
    assert porto.perdas_faturamento is None  # "Não Calc.- Dados Não Inf."
    assert porto.termino_delegacao == date(2045, 12, 31)


def test_aceita_ponto_e_virgula_virgula_decimal_e_codigos_do_snis() -> None:
    texto = [
        "id_municipio;ano;sigla_uf;municipio;IN049;IN051;IN009;IN013;fonte",
        "3599905;2022;sp;Cidade Fictícia;42,3;1.234,5;88;10;SNIS 2022",
    ]

    (linha,) = ler_csv(texto)

    assert linha.uf == "SP"
    assert linha.perdas_distribuicao == Decimal("42.3")
    assert linha.perdas_por_ligacao == Decimal("1234.5")
    assert linha.hidrometracao == Decimal("88")
    assert linha.perdas_faturamento == Decimal("10")


def test_percentual_fora_de_0_a_100_vira_nulo() -> None:
    texto = [
        "codigo_ibge,ano,uf,municipio,perdas_distribuicao,hidrometracao,perdas_por_ligacao",
        "3599906,2023,SP,Fictícia,-5,130,-1",
    ]

    (linha,) = ler_csv(texto, fonte_padrao="SINISA 2023")

    assert linha.perdas_distribuicao is None
    assert linha.hidrometracao is None
    assert linha.perdas_por_ligacao is None
    assert linha.fonte == "SINISA 2023"


def test_fonte_e_ano_padrao_quando_o_csv_nao_traz() -> None:
    (linha,) = ler_csv(
        ["codigo_ibge,uf,municipio", "3599907,SP,Fictícia"], fonte_padrao="X", ano_padrao=2021
    )
    assert (linha.ano, linha.fonte) == (2021, "X")


def test_csv_sem_colunas_obrigatorias_e_erro() -> None:
    with pytest.raises(ErroCsv, match="ano, fonte"):
        list(ler_csv(["codigo_ibge,uf,municipio", "3599907,SP,X"]))
    with pytest.raises(ErroCsv):
        list(ler_csv([]))


def test_potencial_nos_extremos() -> None:
    assert potencial_perdas(Decimal(50), Decimal(450), Decimal(70), 1_000_000) == 100
    assert potencial_perdas(Decimal(20), Decimal(150), Decimal(100), 10_000) == 0
    assert potencial_perdas(Decimal(80), Decimal(900), Decimal(0), 50_000_000) == 100


def test_potencial_renormaliza_sem_componente_e_e_nulo_sem_perdas() -> None:
    # Só perdas: 35% fica no meio da faixa de 20 a 50.
    assert potencial_perdas(Decimal(35), None, None, None) == 50
    # População sozinha não dá nota.
    assert potencial_perdas(None, None, None, 1_000_000) is None
    # Mais perdas, mais nota (o resto igual).
    assert potencial_perdas(Decimal(45), None, Decimal(90), 100_000) > potencial_perdas(
        Decimal(30), None, Decimal(90), 100_000
    )


def test_anos_ate_o_fim_da_delegacao() -> None:
    hoje = date(2026, 11, 29)
    assert anos_ate(date(2028, 6, 1), hoje) == Decimal("1.5")
    assert anos_ate(date(2025, 1, 1), hoje) == Decimal("-1.9")
    assert anos_ate(None, hoje) is None


def _m(nome: str, **campos: object) -> MunicipioMercado:
    base = MunicipioMercado(
        codigo_ibge=3599999,
        ano=2023,
        uf="SP",
        municipio=nome,
        fonte="SINISA 2023",
        prestador=None,
        sigla_prestador=None,
        natureza_juridica=None,
        populacao_total=None,
        populacao_atendida=None,
        perdas_distribuicao=None,
        perdas_por_ligacao=None,
        hidrometracao=None,
        perdas_faturamento=None,
        instrumento_delegacao=None,
        termino_delegacao=None,
        anos_ate_termino=None,
        potencial=None,
        editais_abertos=0,
        editais_total=0,
    )
    return replace(base, **campos)  # type: ignore[arg-type]


def test_ordem_com_nulos_por_ultimo_e_sentidos() -> None:
    a = _m("A", potencial=80, hidrometracao=Decimal(95), anos_ate_termino=Decimal("3"))
    b = _m("B", potencial=40, hidrometracao=Decimal(60), anos_ate_termino=Decimal("-1"))
    c = _m("C")

    assert [m.municipio for m in ordenar_mercado([c, b, a], "potencial")] == ["A", "B", "C"]
    assert [m.municipio for m in ordenar_mercado([c, a, b], "hidrometracao")] == ["B", "A", "C"]
    assert [m.municipio for m in ordenar_mercado([c, a, b], "vencimento")] == ["B", "A", "C"]
    with pytest.raises(ValueError):
        ordenar_mercado([a], "nome")
