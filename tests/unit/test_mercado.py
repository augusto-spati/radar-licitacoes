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
    percentil,
    potencial_perdas,
)

FICTICIOS = Path(__file__).resolve().parents[1] / "dados" / "mercado" / "indicadores_ficticios.csv"


def test_chave_municipio_sem_acento_apostrofo_nem_hifen() -> None:
    assert chave_municipio("Pau D'Alho") == "pau d alho"
    assert chave_municipio("  EMBU-GUAÇU ") == "embu guacu"
    assert chave_municipio("São José do Exemplo") == chave_municipio("SAO JOSE DO EXEMPLO")


def test_familia_d_oeste_casa_entre_sinisa_e_pncp() -> None:
    # O SINISA grafa o apóstrofo como espaço; o PNCP e o IBGE usam "d'Oeste".
    assert chave_municipio("Santa Bárbara D Oeste") == chave_municipio("Santa Bárbara d'Oeste")
    assert chave_municipio("Olhos-d Água") == chave_municipio("Olhos-d'Água")
    assert chave_municipio("Santa Bárbara d’Oeste") == "santa barbara d oeste"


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


def test_termino_absurdo_vira_nulo() -> None:
    (linha,) = ler_csv(
        [
            "codigo_ibge,ano,uf,municipio,termino_delegacao,fonte",
            "3599906,2023,SP,Fictícia,01/01/2104,SINISA 2023",
        ]
    )
    assert linha.termino_delegacao is None


def test_percentual_em_fracao_aborta_a_carga(tmp_path: Path) -> None:
    linhas = ["codigo_ibge,ano,uf,municipio,perdas_distribuicao,fonte"] + [
        f"35999{i:02d},2023,SP,Fictícia {i},0.{40 + i},X" for i in range(12)
    ]
    arquivo = tmp_path / "fracao.csv"
    arquivo.write_text("\n".join(linhas), "utf-8")
    with pytest.raises(ErroCsv, match="fração"):
        ler_arquivo(arquivo)


def test_csv_sem_colunas_obrigatorias_e_erro() -> None:
    with pytest.raises(ErroCsv, match="ano, fonte"):
        list(ler_csv(["codigo_ibge,uf,municipio", "3599907,SP,X"]))
    with pytest.raises(ErroCsv):
        list(ler_csv([]))


def test_potencial_nos_extremos() -> None:
    assert potencial_perdas(Decimal(50), 1.0, Decimal(70), 1_000_000).nota == 100
    assert potencial_perdas(Decimal(20), 0.0, Decimal(100), 3_000).nota == 0


def test_dados_insuficientes_sem_um_dos_tres_componentes() -> None:
    # Perdas (% ou por ligação), hidrometração e população: os três são obrigatórios.
    assert potencial_perdas(Decimal(45), 0.9, None, 100_000).nota is None
    assert potencial_perdas(None, None, Decimal(50), 100_000).nota is None
    assert potencial_perdas(Decimal(45), 0.9, Decimal(50), None).nota is None
    # Só a hidrometração 0% e a população: antes dava nota cheia.
    assert potencial_perdas(None, None, Decimal(0), 692).nota is None
    # Perdas por ligação sozinha já vale pelo componente de perdas.
    assert potencial_perdas(None, 0.9, Decimal(90), 100_000).nota is not None


def test_perdas_e_por_ligacao_contam_como_um_sinal() -> None:
    so_percentual = potencial_perdas(Decimal(50), None, Decimal(90), 100_000).nota
    os_dois = potencial_perdas(Decimal(50), 1.0, Decimal(90), 100_000).nota
    assert so_percentual == os_dois


def test_perdas_implausiveis_abaixo_de_5_nao_contam() -> None:
    assert potencial_perdas(Decimal("0.06"), None, Decimal(90), 100_000).nota is None


def test_hidrometracao_quase_zero_marca_perdas_estimadas_com_peso_menor() -> None:
    medida = potencial_perdas(Decimal(50), None, Decimal(69), 20_000)
    estimada = potencial_perdas(Decimal(50), None, Decimal(5), 20_000)
    assert not medida.perdas_estimadas
    assert estimada.perdas_estimadas
    assert estimada.nota is not None and medida.nota is not None
    # A hidrometração baixa vale 1 nas duas; só o peso das perdas muda.
    assert estimada.nota < medida.nota


def test_cidade_minuscula_sem_hidrometro_nao_passa_da_capital_com_perdas_altas() -> None:
    # Porto Barreiro/PR (692 hab., 53,7%, hidrometração 0) contra Recife (48%, 878 l/lig/dia).
    minuscula = potencial_perdas(Decimal("53.7"), None, Decimal(0), 692).nota
    capital = potencial_perdas(Decimal("48.2"), 0.97, Decimal("85"), 1_233_290).nota
    assert minuscula is not None and capital is not None
    assert minuscula < capital
    assert minuscula < 60


def test_percentil_na_base() -> None:
    base = [Decimal(v) for v in (100, 200, 300, 400)]
    assert percentil(Decimal(250), base) == 0.5
    assert percentil(Decimal(400), base) == 1.0
    assert percentil(None, base) is None
    assert percentil(Decimal(1), []) is None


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
        termino_generico=False,
        delegacao_vencida=False,
        anos_ate_termino=None,
        potencial=None,
        perdas_estimadas=False,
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
