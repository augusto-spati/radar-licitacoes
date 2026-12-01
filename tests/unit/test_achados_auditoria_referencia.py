"""Achados da auditoria independente do gabarito de referência (30/11/2026): erros do código
que normaliza a resposta do modelo, não do modelo. Os trechos são cópias curtas do texto
extraído dos PDFs de editais públicos do PNCP."""

from decimal import Decimal

import pytest

from radar.analise.exigencias import Achado, Exigencias, ItemRisco
from radar.analise.normalizacao import (
    AchadoAncorado,
    ancorar,
    juntar,
    numeros_do_texto,
    sinais_do_texto,
)


def _achado(
    campo: str, valor: str = "", numero: float | None = None, unidade: str = "", trecho: str = ""
) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


def _juntar(*achados: Achado) -> Exigencias:
    exigencias, _ = juntar([AchadoAncorado(a, 3) for a in achados], None)
    return exigencias


# --- 1) Consórcio lido do impedimento do art. 14 da Lei 14.133 ------------------------------
# pncp 01620744000171-1-000070/2026, 3.5.7 e 3.5.8 (p. 3): lista de quem não pode participar.
# "Isoladamente ou em consórcio" qualifica o autor do projeto; não diz se o consórcio é
# admitido. Mesmo texto em 677 (2.6.3), 249 (3.2.4), 284 (2.5.3), 1007 (3.3.5) e 076 (2.8.3).
IMPEDIDOS_ART_14 = (
    "3.5 Não poderão participar desta licitação: "
    "3.5.7 Pessoas jurídicas que tenham diretores, sócios ou representantes legais comuns, ou"
    " que utilizem recursos materiais, tecnológicos ou humanos em comum, exceto se demonstrado"
    " que não agem representando interesse econômico em comum; \n"
    "3.5.8 Empresa, isoladamente ou em consórcio, responsável pela elaboração do projeto básico"
    " ou do \nprojeto executivo, ou empresa da qual o autor do projeto seja dirigente, gerente,"
    " controlador, acionista; "
)
ART_14_CITADO = (
    "Empresa, isoladamente ou em consórcio, responsável pela elaboração do projeto básico ou do"
    " projeto executivo"
)
# pncp 17888108000165-1-000076/2026, 2.8.3 e 2.8.9 (p. 5): o mesmo edital veda consórcio.
VEDACAO_076 = (
    "2.8.3. empresa, isoladamente ou em consórcio, responsável pela elaboração do projeto básico"
    " ou do projeto executivo; "
    "2.8.9. pessoas jurídicas reunidas em consórcio, uma vez que existem empresas do ramo aptas"
    " a participar da licitação; "
)


def test_impedimento_do_art_14_nao_vira_sinal_de_consorcio_permitido() -> None:
    sinais = sinais_do_texto(f"[[pagina 3]]\n{IMPEDIDOS_ART_14}", 3)
    assert [s for s in sinais if s.tipo == "consorcio"] == []


def test_admissao_explicita_continua_sinal_de_consorcio_permitido() -> None:
    texto = "[[pagina 6]]\n12.1.1. A participação nesta Licitação se dará isoladamente ou sob o"
    texto += " regime de consórcio. "
    sinais = sinais_do_texto(texto, 6)
    assert [(s.tipo, s.valor) for s in sinais] == [("consorcio", "permitido")]


@pytest.mark.parametrize("valor", ["permitido", "vedado"])
def test_consorcio_lido_do_impedimento_do_art_14_e_descartado(valor: str) -> None:
    ancorados, descartados = ancorar(
        [_achado("consorcio", valor, trecho=ART_14_CITADO)], f"[[pagina 3]]\n{IMPEDIDOS_ART_14}", 3
    )
    assert (ancorados, descartados) == ([], 1)


def test_consorcio_citado_so_como_isoladamente_ou_em_consorcio_tambem_e_descartado() -> None:
    # O modelo cita só o pedaço; a frase do edital em volta é o impedimento do autor do projeto.
    ancorados, descartados = ancorar(
        [_achado("consorcio", "permitido", trecho="Empresa, isoladamente ou em consórcio")],
        f"[[pagina 3]]\n{IMPEDIDOS_ART_14}",
        3,
    )
    assert (ancorados, descartados) == ([], 1)


def test_vedacao_de_verdade_ao_lado_do_art_14_fica() -> None:
    trecho = (
        "pessoas jurídicas reunidas em consórcio, uma vez que existem empresas do ramo aptas a"
        " participar da licitação"
    )
    ancorados, descartados = ancorar(
        [_achado("consorcio", "vedado", trecho=trecho)], f"[[pagina 5]]\n{VEDACAO_076}", 5
    )
    assert descartados == 0
    [item] = ancorados
    assert (item.achado.valor, item.duvida) == ("vedado", False)


def test_trecho_com_art_14_e_vedacao_no_mesmo_bloco_fica_vedado() -> None:
    trecho = VEDACAO_076.strip().rstrip(";")
    ancorados, descartados = ancorar(
        [_achado("consorcio", "vedado", trecho=trecho)], f"[[pagina 5]]\n{VEDACAO_076}", 5
    )
    assert descartados == 0
    [item] = ancorados
    assert (item.achado.valor, item.duvida) == ("vedado", False)


# --- 2) Metro só vira quilômetro quando é extensão --------------------------------------------
# pncp 20920575000130-1-000039/2026, 14.9.2 (p. 20).
REDE_039 = "I – Construção de rede de distribuição de água: mínimo de 5.038,50 m de extensão;"
BARRAGEM_039 = "II – Construção de barragem de nível: mínimo de 2,90 m de altura;"
# pncp 45369220000125-1-000087/2026: o diâmetro está no trecho, mas a quantidade é extensão.
REDE_DN = (
    "execução de rede coletora de esgoto com tubulação de diâmetro nominal igual ou superior a"
    " DN 200 mm, com extensão mínima de 114,70 m"
)


def test_altura_em_metros_fica_em_metros() -> None:
    exigencias = _juntar(
        _achado("atestado_tecnico", "Construção de barragem de nível", 2.9, "m", BARRAGEM_039)
    )
    [atestado] = exigencias.atestados
    assert (atestado.quantidade, atestado.unidade) == (Decimal("2.9"), "m")


@pytest.mark.parametrize(
    ("trecho", "numero"),
    [
        ("Poço tubular com profundidade mínima de 150 m, revestido;", 150),
        ("Reservatório elevado com altura de 15,00 metros;", 15),
        ("Travessia com diâmetro de 1,20 m em aduela de concreto;", 1.2),
    ],
)
def test_profundidade_altura_e_diametro_nao_viram_km(trecho: str, numero: float) -> None:
    exigencias = _juntar(_achado("atestado_tecnico", "obra", numero, "m", trecho))
    [atestado] = exigencias.atestados
    assert (atestado.quantidade, atestado.unidade) == (Decimal(str(numero)), "m")


@pytest.mark.parametrize(
    ("descricao", "numero", "trecho", "km"),
    [
        ("Construção de rede de distribuição de água", 5038.5, REDE_039, "5.0385"),
        ("rede coletora de esgoto DN 200", 114.7, REDE_DN, "0.1147"),
    ],
)
def test_extensao_em_metros_vira_km(descricao: str, numero: float, trecho: str, km: str) -> None:
    exigencias = _juntar(_achado("atestado_tecnico", descricao, numero, "m", trecho))
    [atestado] = exigencias.atestados
    assert (atestado.quantidade, atestado.unidade) == (Decimal(km), "km")


# --- 3) Tipo da penalidade -------------------------------------------------------------------
# pncp 00037457000170-1-000034/2026 (p. 29): multa de 15% que cita a rescisão como hipótese.
MULTA_COM_RESCISAO = (
    "15% (quinze por cento) em caso de recusa injustificada do adjudicatário em assinar o"
    " contrato ou retirar o instrumento equivalente, dentro do prazo estabelecido pela NOVACAP,"
    " recusa parcial ou total na entrega do serviço, recusa na conclusão do serviço, ou rescisão"
    " do contrato ou da nota de empenho, calculado sobre a parte inadimplente;"
)
# pncp 44498467000189-1-001039/2026 (p. 39): multa moratória sem a palavra "multa".
MORATORIA = (
    "0,5% (meio por cento) ao dia, limitada a 30% (trinta por cento), sobre o valor total dos"
    " serviços, pelo atraso na entrega;"
)
RESCISAO = (
    "A inexecução total ou parcial do contrato poderá ensejar a sua rescisão, com as"
    " consequências cabíveis."
)


def _penalidade(exigencias: Exigencias) -> ItemRisco:
    [item] = [r for r in exigencias.riscos if r.campo == "penalidade"]
    return item


@pytest.mark.parametrize(
    ("numero", "trecho"), [(15, MULTA_COM_RESCISAO), (0.5, MORATORIA)], ids=["rescisao", "mora"]
)
def test_penalidade_em_percentual_e_multa(numero: float, trecho: str) -> None:
    exigencias = _juntar(_achado("penalidade", "multa", numero, "%", trecho))
    assert _penalidade(exigencias).tipo == "multa"


def test_rescisao_sem_percentual_continua_rescisao() -> None:
    exigencias = _juntar(_achado("penalidade", "rescisão por inexecução", None, "", RESCISAO))
    assert _penalidade(exigencias).tipo == "rescisao"


# --- 4) Quantidade com lastro em outros formatos ---------------------------------------------
@pytest.mark.parametrize(
    ("numero", "unidade", "trecho"),
    [
        (1500, "m", "execução de no mínimo 1.500 m de rede de distribuição"),
        (1.5, "km", "execução de no mínimo 1.500 m de rede de distribuição"),
        (1.5, "km", "execução de no mínimo 1,5 km de rede de distribuição"),
        (1500, "m", "execução de no mínimo 1,5 km de rede de distribuição"),
        (1500, "m", "execução de no mínimo 1500m de rede de distribuição"),
        (1500, "m", "execução de no mínimo 1.500,00m de rede de distribuição"),
        (2000, "m", "execução de no mínimo 2 mil metros de rede de distribuição"),
        # O modelo já converte para km o que o edital escreve em metros (o prompt aceita km).
        (5.0385, "km", REDE_039),
        (1.451, "km", "Construção de rede coletora: mínimo de 1.451,00 m de extensão;"),
        # Por extenso, sem algarismos.
        (500, "m", "execução de no mínimo quinhentos metros de rede de distribuição"),
        (1500, "m", "execução de no mínimo mil e quinhentos metros de rede de distribuição"),
        (2350, "m", "mínimo de dois mil trezentos e cinquenta metros de rede"),
    ],
)
def test_quantidade_escrita_no_trecho_nao_e_zerada(
    numero: float, unidade: str, trecho: str
) -> None:
    texto = f"[[pagina 12]]\n10.8 Qualificação técnica: atestado de capacidade técnica de {trecho}."
    ancorados, descartados = ancorar(
        [_achado("atestado_tecnico", "rede de distribuição", numero, unidade, trecho)], texto, 12
    )
    assert descartados == 0
    [item] = ancorados
    assert (item.numero_sem_lastro, item.achado.numero) == (False, numero)


def test_numero_que_nao_esta_no_trecho_continua_sem_lastro() -> None:
    trecho = "execução de no mínimo 1.500 m de rede de distribuição"
    texto = f"[[pagina 12]]\n10.8 Qualificação técnica: atestado de capacidade técnica de {trecho}."
    ancorados, _ = ancorar(
        [_achado("atestado_tecnico", "rede de distribuição", 2000, "m", trecho)], texto, 12
    )
    [item] = ancorados
    assert (item.numero_sem_lastro, item.achado.numero) == (True, None)


def test_artigo_um_sozinho_nao_e_numero() -> None:
    assert numeros_do_texto("apresentar um atestado de uma obra") == set()


@pytest.mark.parametrize(
    ("texto", "esperados"),
    [
        ("6 (seis) e mil e quinhentos", {6, 1500}),
        ("seis e mil e quinhentos", {6, 1500}),
        ("trinta e cinco dias", {35}),
        ("1.500 (mil e quinhentos) metros", {1500, Decimal("1.5")}),
        ("dois milhões e quinhentos mil", {2_500_000}),
        # Fração por extenso não é o inteiro: 0,5% não dá lastro a 5%.
        ("0,5% (cinco décimos por cento)", {Decimal("0.5")}),
        ("um vírgula cinco quilômetros", set()),
    ],
)
def test_numeros_por_extenso(texto: str, esperados: set[Decimal | int]) -> None:
    assert numeros_do_texto(texto) == {Decimal(n) for n in esperados}
