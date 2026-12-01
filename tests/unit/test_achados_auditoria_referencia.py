"""Achados da auditoria independente do gabarito de referência (30/11/2026): erros do código
que normaliza a resposta do modelo, não do modelo. Os trechos são cópias curtas do texto
extraído dos PDFs de editais públicos do PNCP."""

import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from radar.analise.datas import horas_do_texto
from radar.analise.exigencias import Achado, Exigencias, ItemRisco
from radar.analise.extrator import extrair_exigencias
from radar.analise.normalizacao import (
    AchadoAncorado,
    ancorar,
    juntar,
    numeros_do_texto,
    sinais_do_texto,
)
from radar.analise.provedor import Pedido, Resposta, carregar_config_ia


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


def test_impedimento_responsavel_pelo_projeto_basico_tambem_e_do_autor() -> None:
    texto = (
        "[[pagina 3]]\n3.5 Não poderão participar: 3.5.8 empresa, isoladamente ou em consórcio,"
        " responsável pelo projeto básico ou executivo; "
    )
    assert [s for s in sinais_do_texto(texto, 3) if s.tipo == "consorcio"] == []
    ancorados, descartados = ancorar(
        [_achado("consorcio", "permitido", trecho="isoladamente ou em consórcio")], texto, 3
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
        # Revisão do PR #85: diâmetro ou largura citados perto da extensão não a fazem medida.
        ("rede", 3000, "rede de esgoto: extensão de 3.000 m e diâmetro de 300 mm", "3"),
        ("adutora", 1200, "adutora com 1.200 m com diâmetro mínimo de 150 mm", "1.2"),
        ("rede", 2500, "rede coletora de 2.500 metros de qualquer diâmetro", "2.5"),
        (
            "tubos",
            2000,
            "assentamento de tubos de qualquer diâmetro em extensão de 2.000 m",
            "2",
        ),
        ("rede", 1500, "rede de diâmetro variável extensão de 1.500 m", "1.5"),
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
        # "mil" logo depois do algarismo é multiplicador, não 1000 sozinho (revisão do PR #85).
        ("R$ 250 mil", {250, 250_000}),
        ("2 mil metros", {2, 2000}),
        # O "e" só junta a parte menor depois da maior: "cinco e dez" são dois números.
        ("entre cinco e dez metros", {5, 10}),
        ("duzentos e trinta e cinco", {235}),
    ],
)
def test_numeros_por_extenso(texto: str, esperados: set[Decimal | int]) -> None:
    assert numeros_do_texto(texto) == {Decimal(n) for n in esperados}


# --- 5) Armadilhas em que o código erra com a resposta ideal do modelo -----------------------
# As páginas são as dos casos da bateria de armadilhas (evals/casos), copiadas em
# tests/dados/armadilhas_codigo: texto público do eval, com a máscara de CPF/RG.
RAIZ = Path(__file__).resolve().parents[2]
ARMADILHAS = RAIZ / "tests" / "dados" / "armadilhas_codigo"
CONFIG = carregar_config_ia(RAIZ / "config" / "ia.toml")
_MARCADOR = re.compile(r"\[\[pagina \d+\]\]")


class _Fixo:
    """Devolve os achados cujo trecho está no texto do pedido (sem os marcadores de página)."""

    def __init__(self, achados: list[Achado]) -> None:
        self.achados = achados

    def gerar(self, pedido: Pedido) -> Resposta:
        texto = " ".join(_MARCADOR.sub(" ", pedido.texto).split())
        presentes = [a.model_dump() for a in self.achados if " ".join(a.trecho.split()) in texto]
        corpo = json.dumps({"achados": presentes}, ensure_ascii=False)
        return Resposta(texto=corpo, tokens_entrada=1, tokens_saida=1, latencia_ms=1)


def _extrair(nome: str, *achados: Achado) -> Exigencias:
    caso = json.loads((ARMADILHAS / f"{nome}.json").read_text(encoding="utf-8"))
    extracao = extrair_exigencias(
        caso["paginas"], _Fixo(list(achados)), CONFIG.modelo_padrao, CONFIG, None
    )
    return extracao.exigencias


@pytest.mark.parametrize(
    "nome", ["consorcio-art14-sem-clausula", "consorcio-art14-e-consorcio-publico"]
)
def test_art_14_sem_resposta_do_modelo_nao_da_consorcio(nome: str) -> None:
    # pncp 000249 (p. 3, 3.2.4) e 000284 (p. 2, 2.5.3; p. 9, consórcio público de municípios).
    assert _extrair(nome).consorcio is None


def test_soma_condicional_nao_vale_em_edital_que_veda_consorcio() -> None:
    # pncp 001039: 2.6.8 veda ("Pessoas jurídicas reunidas em consórcio"); 7.3 é o texto
    # padrão "Quando permitida a participação de consórcio de empresas, ... somatório".
    exigencias = _extrair(
        "consorcio-vedado-com-soma-condicional",
        _achado("consorcio", "vedado", trecho="2.6.8. Pessoas jurídicas reunidas em consórcio;"),
    )
    assert exigencias.consorcio is not None and exigencias.consorcio.valor == "vedado"
    assert exigencias.soma_em_consorcio == []


SOMA_CONDICIONAL = (
    "[[pagina 13]]\n7.3. Quando permitida a participação de consórcio de empresas, a habilitação"
    " técnica, quando exigida, será feita por meio do somatório dos quantitativos de cada"
    " consorciado e, para efeito de habilitação econômico-financeira, quando exigida, será"
    " observado o somatório dos valores de cada consorciado. \n"
)


def test_soma_condicional_vale_com_consorcio_permitido() -> None:
    permitido = (
        "[[pagina 6]]\n4.1 Admitir-se-á a participação de empresas isoladamente ou reunidas em"
        " consórcio. \n"
    )
    exigencias, _ = juntar([], None, sinais_do_texto(permitido + SOMA_CONDICIONAL, 6))
    assert exigencias.consorcio is not None and exigencias.consorcio.valor == "permitido"
    assert {s.valor for s in exigencias.soma_em_consorcio} == {
        "patrimonio_liquido_minimo",
        "capital_social_minimo",
    }


def test_soma_condicional_sem_consorcio_no_edital_nao_vale() -> None:
    exigencias, _ = juntar([], None, sinais_do_texto(SOMA_CONDICIONAL, 13))
    assert exigencias.soma_em_consorcio == []


def test_soma_sem_condicao_continua_valendo() -> None:
    texto = (
        "[[pagina 16]]\n22.6.3.3. O Patrimônio Líquido exigido no subitem 22.3.3 poderá ser"
        " comprovado pelo somatório do \nPatrimônio Líquido das empresas consorciadas. \n"
    )
    exigencias, _ = juntar([], None, sinais_do_texto(texto, 16))
    assert [s.valor for s in exigencias.soma_em_consorcio] == ["patrimonio_liquido_minimo"]


def test_hora_da_sessao_colada_nos_dois_pontos() -> None:
    # sanepar OE-299/26, 7.3 (p. 3): "sessão pública:10h do dia 17/12/2026".
    trecho = "Dia e hora da Abertura da sessão pública:10h do dia 17/12/2026."
    exigencias = _extrair(
        "sessao-hora-sem-minutos", _achado("prazo_processo", "sessao", trecho=trecho)
    )
    [sessao] = [p for p in exigencias.prazos_processo if p.tipo == "sessao"]
    assert (sessao.data, sessao.hora) == (date(2026, 12, 17), "10:00")


@pytest.mark.parametrize(
    ("texto", "horas"),
    [
        ("sessão pública:10h do dia 17/12/2026", ["10:00"]),
        # pncp 000284 (p. 1): "DATA DA SESSÃO PÚBLICA: 23/03/2026 ÀS 08H00M".
        ("DATA DA SESSÃO PÚBLICA: 23/03/2026 ÀS 08H00M", ["08:00"]),
        ("às 14h30min", ["14:30"]),
        # Segundos e duração continuam fora.
        ("10:00:00", ["10:00"]),
        ("prazo de 24 horas", []),
    ],
)
def test_horas_do_texto(texto: str, horas: list[str]) -> None:
    assert horas_do_texto(texto) == horas


def test_custo_estimado_sigiloso_e_orcamento_sigiloso() -> None:
    # pncp 002388, TR 9.1 (p. 55); o "valor final mínimo ... sigiloso" do 3.12 é do lance.
    trecho = (
        "O custo estimado da contratação possui caráter sigiloso e será tornado público apenas e"
        " imediatamente após o julgamento das propostas."
    )
    exigencias = _extrair(
        "orcamento-sigiloso", _achado("valor_estimado", "sigiloso", trecho=trecho)
    )
    assert exigencias.orcamento_sigiloso is not None
    assert exigencias.valor_estimado is None


def test_valor_final_minimo_do_lance_sigiloso_nao_e_orcamento() -> None:
    trecho = (
        "O valor final mínimo parametrizado na forma do item 3.10 possuirá caráter sigiloso para"
        " os demais fornecedores"
    )
    exigencias = _extrair(
        "orcamento-sigiloso", _achado("valor_estimado", "sigiloso", trecho=trecho)
    )
    assert exigencias.orcamento_sigiloso is None
