"""Coletor do Querido Diário com fixtures reais reduzidas (tests/dados/querido_diario).

As fixtures vêm de chamadas reais de 29/11/2026 (busca por linha nos municípios cobertos e os
textos dos diários), cortadas no ato que interessa e com nomes de pessoas trocados.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from radar.coleta.diario_texto import (
    analisar_trecho,
    dobrar,
    frases_da_busca,
    mascarar,
    numero_normalizado,
    pode_ser_aviso,
    variantes,
)
from radar.coleta.modelos import AvisoDiario
from radar.coleta.querido_diario import (
    USER_AGENT,
    ClienteQueridoDiario,
    Diario,
    ErroQueridoDiario,
    _diario,
    avisos_do_diario,
    casar,
)

DADOS = Path(__file__).resolve().parents[1] / "dados" / "querido_diario"
PERDAS = ["vazamento", "perdas de agua", "setorizacao", "hidrometro", "macromedicao"]
REDES = [
    "rede de agua",
    "rede de esgoto",
    "ligacao de agua",
    "ligacao de esgoto",
    "adutora",
    "implantacao de rede",
]


def _json(nome: str) -> Any:
    return json.loads((DADOS / nome).read_text(encoding="utf-8"))


def _texto(nome: str) -> str:
    return (DADOS / nome).read_text(encoding="utf-8")


def _diario_de(busca: str, municipio: str) -> Diario:
    return next(_diario(g) for g in _json(busca)["gazettes"] if g["territory_name"] == municipio)


# ---------- termos ----------


def test_variantes_acentuam_o_termo_sem_acento_do_filtro() -> None:
    assert variantes("ligacao de agua") == ["ligacao de agua", "ligação de água"]
    assert variantes("hidrometro") == ["hidrometro", "hidrômetro"]
    assert variantes("macromedicao") == ["macromedicao", "macromedição"]
    assert variantes("adutora") == ["adutora"]
    # Termo já acentuado ganha a forma sem acento.
    assert variantes("detecção de vazamento") == [
        "detecção de vazamento",
        "deteccao de vazamento",
    ]


def test_frases_da_busca_vao_entre_aspas_sem_repetir() -> None:
    assert frases_da_busca(["rede de agua", "adutora", "adutora"]) == [
        '"rede de agua"',
        '"rede de água"',
        '"adutora"',
    ]


def test_numero_normalizado() -> None:
    assert numero_normalizado("1.310/2026") == "1310/2026"
    assert numero_normalizado("022/26") == "22/2026"
    assert numero_normalizado("2024.560101.24229") == "202456010124229"
    assert numero_normalizado(None) is None


@pytest.mark.parametrize(
    "cpf",
    [
        "002.768.088-60",
        "00276808860",
        "002 768 088 60",
        "002.768.088.60",
        "002768088/60",
        "002.768.088/60",
    ],
)
def test_mascarar_tira_cpf_em_qualquer_grafia(cpf: str) -> None:
    texto = f"JOÃO DA SILVA, inscrito no CPF sob o nº {cpf}, residente"
    mascarado = mascarar(texto)
    assert cpf not in mascarado
    assert "***.***.***-**" in mascarado
    assert mascarar(mascarado) == mascarado  # idempotente


def test_mascarar_tira_rg_e_preserva_cnpj_e_processo() -> None:
    texto = "RG nº 6.417.002, CNPJ 46.481.156/0001-32, processo 1.310/2026, R$ 1.677.542,72"
    mascarado = mascarar(texto)
    assert "6.417.002" not in mascarado
    assert "46.481.156/0001-32" in mascarado
    assert "1.310/2026" in mascarado and "1.677.542,72" in mascarado


# ---------- análise com o texto integral ----------


def test_aviso_de_licitacao_da_daev_valinhos() -> None:
    diario = _diario_de("busca-redes.json", "Valinhos")
    trecho = analisar_trecho("adutora", diario.excertos[0], _texto("valinhos-2026-11-19.txt"))

    assert trecho is not None
    assert trecho.tipo == "aviso_licitacao"
    # O ato tem dois itens; os números são os do item do termo, não os do primeiro.
    assert trecho.modalidade == "Concorrência eletrônica"
    assert trecho.numero_modalidade == "08/2026"
    assert trecho.processo == "485/2026"
    assert trecho.data_sessao == date(2026, 12, 15)
    assert trecho.objeto == "Execução de adutora de água tratada e rede de esgotos"
    assert "Concorrência Eletrônica n° 08/2026" in trecho.excerto


def test_extrato_de_contrato_do_daae_rio_claro() -> None:
    diario = _diario_de("busca-redes.json", "Rio Claro")
    trecho = analisar_trecho(
        "ligação de água", diario.excertos[0], _texto("rio-claro-2026-11-27.txt")
    )

    assert trecho is not None
    assert trecho.tipo == "extrato_contrato"
    # A modalidade vem depois do termo, no mesmo parágrafo (não a do contrato anterior).
    assert (trecho.modalidade, trecho.numero_modalidade) == ("Pregão eletrônico", "022/2026")
    assert trecho.data_sessao is None
    assert trecho.objeto is not None and trecho.objeto.endswith("liberação de ligação")


def test_extrato_de_ata_do_saae_salto_nao_e_a_ratificacao_anterior() -> None:
    diario = _diario_de("busca-perdas.json", "Salto")
    texto = _texto("salto-2026-11-09.txt")
    trechos = [analisar_trecho("vazamento", e, texto) for e in diario.excertos]

    assert all(t is not None for t in trechos)
    primeiro = trechos[0]
    assert primeiro is not None
    # O termo está na tabela de itens da ata: tipo, pregão e processo vêm do cabeçalho dela,
    # não do termo de ratificação da Câmara logo antes.
    assert primeiro.tipo == "extrato_contrato"
    assert primeiro.processo == "1.310/2026"
    assert primeiro.numero_modalidade == "19/2026"
    # Os três excertos são do mesmo ato.
    assert len({t.inicio_ato for t in trechos if t}) == 1


def test_sem_texto_integral_usa_o_excerto() -> None:
    diario = _diario_de("busca-redes.json", "Lavínia")
    trecho = analisar_trecho("rede de esgoto", diario.excertos[0])

    assert trecho is not None
    assert trecho.tipo == "extrato_contrato"  # termo aditivo
    assert (trecho.modalidade, trecho.numero_modalidade) == ("Concorrência", "02/25")


@pytest.mark.parametrize(
    ("busca", "municipio", "termo"),
    [
        ("busca-perdas.json", "Campo Belo", "vazamento"),  # vazamento de óleo
        ("busca-perdas.json", "Paulínia", "vazamento"),  # vazamento de dados (decreto)
        ("busca-perdas.json", "Castro", "vazamento"),  # especificação de embalagem
        ("busca-perdas.json", "Itu", "hidrômetro"),  # conteúdo de concurso
        ("busca-perdas.json", "Santos", "vazamento"),  # intimação da fiscalização
        ("busca-redes.json", "Marília", "rede de esgoto"),  # loteamento
        ("busca-redes.json", "Ourinhos", "ligação de água"),  # tabela de tarifas
    ],
)
def test_ruido_fica_de_fora(busca: str, municipio: str, termo: str) -> None:
    diario = _diario_de(busca, municipio)
    # O termo está mesmo no excerto: quem descarta é a regra de ruído.
    assert any(dobrar(termo) in dobrar(e) for e in diario.excertos)
    assert all(analisar_trecho(termo, e) is None for e in diario.excertos)


def test_pre_filtro_barra_ruido_colado_e_falta_de_saneamento() -> None:
    oleo = _diario_de("busca-perdas.json", "Campo Belo").excertos[0]
    assert not pode_ser_aviso("vazamento", oleo)
    salto = _diario_de("busca-perdas.json", "Salto").excertos[0]
    assert pode_ser_aviso("vazamento", salto)


def test_avisos_do_diario_deduplicam_o_mesmo_ato() -> None:
    diario = _diario_de("busca-perdas.json", "Salto")
    avisos = avisos_do_diario(diario, "perdas", PERDAS, _texto("salto-2026-11-09.txt"))

    assert len(avisos) == 1
    assert avisos[0].linha == "perdas"
    assert avisos[0].trecho.termo == "vazamento"


# ---------- casamento ----------


def _aviso(**campos: Any) -> AvisoDiario:
    base: dict[str, Any] = {
        "territorio_ibge": "3556206",
        "municipio": "Valinhos",
        "uf": "SP",
        "data_diario": date(2026, 11, 19),
        "processo": "485/2026",
        "numero_modalidade": "08/2026",
        "objeto": "Execução de adutora de água tratada e rede de esgotos",
        "excerto": "Concorrência Eletrônica n° 08/2026 adutora",
        "modalidade": "Concorrência eletrônica",
        "orgao": "daev",
        "cnpjs": [],
    }
    return AvisoDiario(**(base | campos))


def _candidato(
    id_: str,
    objeto: str,
    bruto: dict[str, Any] | None = None,
    modalidade: str = "Concorrência - Eletrônica",
    orgao_nome: str = "DEPARTAMENTO DE AGUAS E ESGOTOS DE VALINHOS",
    orgao_cnpj: str | None = None,
) -> dict[str, Any]:
    return {
        "fonte": "pncp",
        "id_na_fonte": id_,
        "objeto": objeto,
        "bruto": bruto or {},
        "modalidade_nome": modalidade,
        "orgao_nome": orgao_nome,
        "orgao_cnpj": orgao_cnpj,
    }


def test_casa_pelo_processo_antes_do_objeto() -> None:
    candidatos = [
        _candidato("a", "Execução de adutora de água tratada e rede de esgotos residencial"),
        _candidato("b", "Outro objeto", {"processo": "485/2026"}),
    ]
    assert casar(_aviso(), candidatos) == ("pncp", "b", "processo")


def test_casa_pelo_numero_da_compra_so_com_a_mesma_modalidade() -> None:
    concorrencia = _candidato("c", "x", {"numeroCompra": "8", "anoCompra": 2026})
    dispensa = _candidato("d", "x", {"numeroCompra": "8", "anoCompra": 2026}, "Dispensa")
    assert casar(_aviso(processo=None), [dispensa, concorrencia]) == ("pncp", "c", "modalidade")
    assert casar(_aviso(processo=None), [dispensa]) is None


def test_nao_casa_com_edital_de_outro_orgao_do_municipio() -> None:
    # Aviso do SAAE (orgao citado no ato) x processo 485/2026 da prefeitura.
    prefeitura = _candidato(
        "p", "Outro", {"processo": "485/2026"}, orgao_nome="PREFEITURA MUNICIPAL DE VALINHOS"
    )
    assert casar(_aviso(), [prefeitura]) is None
    # O CNPJ do órgão do edital citado no ato vale mais que o tipo de órgão.
    citado = _candidato(
        "q",
        "Outro",
        {"processo": "485/2026"},
        orgao_nome="PREFEITURA MUNICIPAL DE VALINHOS",
        orgao_cnpj="46.247.808/0001-01",
    )
    assert casar(_aviso(cnpjs=["46247808000101"]), [citado]) == ("pncp", "q", "processo")


def test_casa_pelo_objeto_especifico_e_unico() -> None:
    objeto = "Execução de adutora de água tratada, Residencial Nova Valinhos, lote único"
    candidatos = [
        _candidato("d", "Pavimentação asfáltica de vias urbanas do centro"),
        _candidato("e", "EXECUÇÃO DE ADUTORA DE ÁGUA TRATADA - RESIDENCIAL NOVA VALINHOS"),
    ]
    aviso = _aviso(processo=None, numero_modalidade=None, objeto=objeto)
    assert casar(aviso, candidatos) == ("pncp", "e", "objeto")
    # Dois candidatos acima do limiar: ambíguo, não casa.
    gemeo = _candidato("f", "Adutora de água tratada no Residencial Nova Valinhos")
    assert casar(aviso, [*candidatos, gemeo]) is None


def test_objeto_generico_nao_casa() -> None:
    generico = _candidato("g", "Serviços de manutenção de rede de água e esgoto")
    aviso = _aviso(
        processo=None,
        numero_modalidade=None,
        objeto="Serviços de manutenção de rede de água e esgoto no bairro Jardim",
    )
    assert casar(aviso, [generico]) is None


def test_sem_casamento() -> None:
    candidatos = [_candidato("f", "Aquisição de merenda escolar para a rede municipal")]
    assert casar(_aviso(processo=None, numero_modalidade=None), candidatos) is None


# ---------- cliente HTTP ----------


class _Transporte:
    def __init__(self, respostas: list[httpx.Response]) -> None:
        self.respostas = respostas
        self.pedidos: list[httpx.Request] = []

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        return self.respostas.pop(0)


def _cliente(
    respostas: list[httpx.Response],
) -> tuple[ClienteQueridoDiario, _Transporte, list[float]]:
    transporte = _Transporte(respostas)
    esperas: list[float] = []
    relogio = iter(range(0, 10_000, 1))
    cliente = ClienteQueridoDiario(
        httpx.Client(transport=httpx.MockTransport(transporte)),
        intervalo_s=1.5,
        espera_base=2.0,
        dormir=esperas.append,
        relogio=lambda: float(next(relogio)),
    )
    return cliente, transporte, esperas


def test_municipios_filtra_nivel_3_e_ufs() -> None:
    cliente, transporte, _ = _cliente([httpx.Response(200, json=_json("cidades.json"))])
    municipios = cliente.municipios(["SP", "MG", "DF"])

    assert {m.nome for m in municipios} >= {"Salto", "Valinhos", "Campo Belo", "Brasília"}
    assert "Jaru" not in {m.nome for m in municipios}
    assert transporte.pedidos[0].headers["User-Agent"] == USER_AGENT
    assert transporte.pedidos[0].url.params["levels"] == "3"


def test_diarios_pede_frases_territorios_e_raspados_desde() -> None:
    cliente, transporte, _ = _cliente([httpx.Response(200, json=_json("busca-redes.json"))])
    diarios = cliente.diarios(
        ['"adutora"', '"rede de água"'], ["3556206", "3543907"], date(2026, 11, 26)
    )

    assert len(diarios) == 5
    assert diarios[0].raspado_em is not None and diarios[0].raspado_em.tzinfo is not None
    params = transporte.pedidos[0].url.params
    assert params["querystring"] == '"adutora" | "rede de água"'
    assert params.get_list("territory_ids") == ["3556206", "3543907"]
    assert params["scraped_since"] == "2026-11-26"


def test_520_e_retentado_com_espera_crescente_e_pausa_entre_pedidos() -> None:
    pagina = _json("busca-redes.json")
    cliente, transporte, esperas = _cliente(
        [httpx.Response(520, text="cloudflare"), httpx.Response(200, json=pagina)]
    )
    assert len(cliente.diarios(['"adutora"'], ["1"], date(2026, 11, 26))) == 5
    assert len(transporte.pedidos) == 2
    assert esperas and esperas[0] >= 2.0  # backoff antes da 2ª tentativa
    assert cliente.requisicoes == 2


def test_falha_persistente_vira_erro() -> None:
    cliente, transporte, _ = _cliente([httpx.Response(520)] * 2)
    with pytest.raises(ErroQueridoDiario, match="2 tentativas"):
        cliente.diarios(['"adutora"'], ["1"], date(2026, 11, 26))


def test_erro_4xx_nao_e_retentado() -> None:
    cliente, transporte, _ = _cliente([httpx.Response(422, text="ruim")])
    with pytest.raises(ErroQueridoDiario, match="422"):
        cliente.municipios(["SP"])
    assert len(transporte.pedidos) == 1


def test_diario_sem_fuso_no_scraped_at_vira_utc() -> None:
    g = _json("busca-perdas.json")["gazettes"][0]
    assert _diario(g).raspado_em == datetime.fromisoformat(g["scraped_at"]).replace(tzinfo=UTC)


# Falsos positivos da rodada real de 29/11/2026 (dias=3): o cabeçalho de contratação existia
# no diário, mas o termo era de outra coisa.
CURITIBA = (
    "EXTRATO DA ATA DE REGISTRO DE PREÇOS Nº 10/2026 Pregão Eletrônico nº 049/2025. Partes: "
    "MUNICÍPIO DE CURITIBA EMPRESA: XWC ATACADISTA SERVIÇOS E TRANSPORTES LTDA Item 4: "
    "CADEIRA ADUTORA/ABDUTORA demais especificações inseridas no termo de referência Valor "
    "unitário: R$ 11.000,00; Quantidade: 10; abastecimento de água no ginásio."
)
BIRIGUI = (
    "HOMOLOGAÇÃO Pregão Presencial nº 01/2026 permissão onerosa de uso dos quiosques. "
    "AUTORIZAÇÃO DE SUPRESSÃO DE ÁRVORE substituição das árvores abaixo: Localização: Área "
    "Verde Quantidade: (01) Espécie: Ficus, árvore inapropriada para o meio urbano e raízes "
    "danificando a rede de esgoto Responsável pela execução do serviço: Funcionários Públicos."
)


@pytest.mark.parametrize(("termo", "texto"), [("adutora", CURITIBA), ("rede de esgoto", BIRIGUI)])
def test_falsos_positivos_da_rodada_real(termo: str, texto: str) -> None:
    assert analisar_trecho(termo, texto) is None
