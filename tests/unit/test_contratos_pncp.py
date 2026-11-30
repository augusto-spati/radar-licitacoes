"""Parser, filtro, termos e cliente dos contratos do PNCP (respostas reais reduzidas)."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from radar.cli import _criterios_contrato
from radar.coleta.contratos_pncp import (
    USER_AGENT,
    ClienteContratosPNCP,
    CriteriosContrato,
    ErroContratos,
    OrcamentoEsgotado,
    interpretar_contrato,
    linhas_do_objeto,
    link_contrato,
    resumir_termos,
    somar_meses,
)
from radar.editais import carregar_criterios

RAIZ = Path(__file__).resolve().parents[2]
DADOS = RAIZ / "tests" / "dados" / "pncp_contratos"


def _json(nome: str) -> Any:
    return json.loads((DADOS / nome).read_text(encoding="utf-8"))


def _criterios() -> CriteriosContrato:
    return _criterios_contrato(carregar_criterios(RAIZ / "config" / "filtro.toml"))


def test_pagina_real_fica_com_os_contratos_de_servico_nas_ufs() -> None:
    pagina = _json("contratos_pagina.json")
    linhas = [interpretar_contrato(r, _criterios()) for r in pagina["data"]]
    guardados = {linha["id_pncp"]: linha for linha in linhas if linha is not None}
    # Fora: empenho (tipo 7), contrato da PB (UF fora do filtro) e alienação (sem termo).
    assert set(guardados) == {"60509015000101-2-003760/2026", "48971139000109-2-000016/2025"}
    saae = guardados["48971139000109-2-000016/2025"]
    assert saae["uf"] == "SP"
    assert saae["orgao_cnpj"] == "48971139000109"
    assert saae["ano"] == 2025 and saae["sequencial"] == 16
    assert saae["fornecedor_cnpj"] and saae["fornecedor_nome"]
    assert saae["vigencia_fim"] == date(2027, 8, 11)
    assert saae["data_publicacao"] == date(2026, 11, 10)
    assert str(saae["valor_global"]) == "879496.0"
    assert saae["linhas"] == ["perdas", "comercial"]  # leitura de hidrômetros
    assert guardados["60509015000101-2-003760/2026"]["linhas"] == ["redes"]


def test_empenho_e_compra_ficam_de_fora_mesmo_casando() -> None:
    base = _json("contratos_pagina.json")["data"][0]
    assert interpretar_contrato(base, _criterios()) is not None
    empenho = {**base, "tipoContrato": {"id": 7, "nome": "Empenho"}}
    compra = {**base, "categoriaProcesso": {"id": 2, "nome": "Compras"}}
    assert interpretar_contrato(empenho, _criterios()) is None
    assert interpretar_contrato(compra, _criterios()) is None


def test_termo_extra_casa_sem_linha() -> None:
    criterios = _criterios()
    assert linhas_do_objeto("Serviços de engenharia sanitária e fossas", criterios) == []
    assert linhas_do_objeto("Locação de veículos", criterios) is None
    assert linhas_do_objeto("Pesquisa de VAZAMENTOS não visíveis", criterios) == ["perdas"]


@pytest.mark.parametrize(
    ("objeto", "linhas"),
    [
        # Formas comuns do objeto de contrato de saneamento (antes caíam fora).
        ("Execução de redes de distribuição de água no bairro Centro", ["redes"]),
        ("Ampliação da rede coletora de esgoto sanitário", ["redes"]),
        ("Execução de ligações domiciliares de água e esgoto", ["redes"]),
        ("Operação do sistema de abastecimento de água", ["redes"]),
        ("Manutenção de rede de água e esgoto", ["redes"]),
        ("Assentamento de adutora de água bruta", ["redes"]),
        ("Serviços de esgotamento sanitário", ["redes"]),
        ("Pesquisa e detecção de vazamentos não visíveis com geofone", ["perdas"]),
        # Termos que o filtro de editais passou para [[regras]] voltam por [contratos.linhas].
        ("Substituição de hidrômetros nos ramais", ["perdas"]),
        ("Serviços de religação de água", ["comercial"]),
        ("Reparo de vazamentos na rede de água", ["redes", "perdas"]),
        # Micromedição também é termo da linha comercial no filtro de editais (frente aderencia).
        ("Programa de redução de perdas de água e micromedição", ["perdas", "comercial"]),
        (
            "Prestação de serviços de leitura de hidrômetros e entrega de contas",
            ["perdas", "comercial"],
        ),
        ("Serviços de corte e religação de água", ["comercial"]),
        ("Substituição de ramais prediais de água", ["redes"]),
        # Exclusão fraca não vale com termo forte de saneamento no objeto.
        ("Manutenção de redes de água e esgoto e rede elétrica da ETA", ["redes"]),
        ("Corte e religação de água, inclusive energia da elevatória", ["comercial"]),
    ],
)
def test_filtro_acha_as_formas_comuns_do_objeto(objeto: str, linhas: list[str]) -> None:
    assert linhas_do_objeto(objeto, _criterios()) == linhas


@pytest.mark.parametrize(
    "objeto",
    [
        # Ruído visto na revisão: rede sem saneamento, energia, cursos, telhado, pluviais.
        "Implantação de rede lógica e cabeamento estruturado",
        "Manutenção da rede elétrica de média tensão",
        "Religação de energia elétrica das unidades",
        "Religação de energia das escolas municipais",
        "Curso de prevenção a fraudes",
        "Reparo de vazamentos no telhado da escola",
        "Implantação de rede de águas pluviais e drenagem",
        "IMPLANTAÇÃO DE REDES FRIGORÍGENAS",
        "Implantação de rede de computadores",
        "Ampliação da rede municipal de ensino",
        # Fronteira de palavra: "rede" dentro de outra palavra não conta.
        "Aquisição de redes de proteção (redinhas) para quadras",
    ],
)
def test_filtro_nao_pega_ruido(objeto: str) -> None:
    assert linhas_do_objeto(objeto, _criterios()) is None


def test_tipos_e_categorias_que_nao_sao_servico_ficam_de_fora() -> None:
    base = _json("contratos_pagina.json")["data"][0]
    for tipo in ("Comodato", "Convênio", "Acordo de Cooperação Técnica", "Termo de Compromisso"):
        assert (
            interpretar_contrato({**base, "tipoContrato": {"id": 99, "nome": tipo}}, _criterios())
            is None
        )
    tic = {**base, "categoriaProcesso": {"id": 3, "nome": "Informática (TIC)"}}
    assert interpretar_contrato(tic, _criterios()) is None


def test_termos_reais_dao_a_vigencia_do_ultimo_aditivo() -> None:
    resumo = resumir_termos(_json("termos.json"))
    # 2 aditivos (o 1º leva a 26/11/2026, o 2º a 26/11/2027) e 2 apostilamentos sem vigência.
    assert resumo.aditivos == 2
    assert resumo.vigencia_fim == date(2027, 11, 26)
    assert resumo.fornecedor_cnpj is None
    assert [t["sequencialTermoContrato"] for t in resumo.termos] == [1, 2, 3, 4]
    assert "orgaoEntidade" not in resumo.termos[0]


def test_termos_rescisao_e_troca_de_fornecedor() -> None:
    resumo = resumir_termos(
        [
            {
                "sequencialTermoContrato": 2,
                "tipoTermoContratoNome": "Termo de Rescisão",
                "dataAssinatura": "2026-03-01",
            },
            {
                "sequencialTermoContrato": 1,
                "tipoTermoContratoNome": "Termo Aditivo",
                "dataVigenciaFim": "2027-12-31",
                "qualificacaoFornecedor": True,
                "niFornecedor": "11222333000144",
                "nomeRazaoSocialFornecedor": "NOVA LTDA",
            },
        ]
    )
    assert resumo.rescindido_em == date(2026, 3, 1)
    assert resumo.vigencia_fim == date(2027, 12, 31)  # a prorrogação fica, a rescisão vence
    assert resumo.aditivos == 1
    assert (resumo.fornecedor_cnpj, resumo.fornecedor_nome) == ("11222333000144", "NOVA LTDA")


def test_aditivo_so_de_valor_nao_reduz_a_vigencia() -> None:
    resumo = resumir_termos(
        [
            {
                "sequencialTermoContrato": 1,
                "tipoTermoContratoNome": "Termo Aditivo",
                "dataVigenciaFim": "2027-12-31",
                "qualificacaoVigencia": True,
                "valorGlobal": 1000000.0,
            },
            {  # acréscimo de valor que repete a vigência antiga no formulário
                "sequencialTermoContrato": 2,
                "tipoTermoContratoNome": "Termo Aditivo",
                "dataVigenciaFim": "2026-12-31",
                "qualificacaoVigencia": False,
                "qualificacaoAcrescimoSupressao": True,
                "valorGlobal": 1250000.0,
            },
            {  # prorrogação mal preenchida com data menor: a maior continua valendo
                "sequencialTermoContrato": 3,
                "tipoTermoContratoNome": "Termo Aditivo",
                "dataVigenciaFim": "2027-06-30",
                "qualificacaoVigencia": True,
            },
        ]
    )
    assert resumo.vigencia_fim == date(2027, 12, 31)
    assert resumo.rescindido_em is None
    assert str(resumo.valor_atual) == "1250000.0"


def test_rescisao_com_vigencia_preenchida_vale_a_menor_data() -> None:
    resumo = resumir_termos(
        [
            {
                "sequencialTermoContrato": 1,
                "tipoTermoContratoNome": "Termo de Rescisão",
                "dataAssinatura": "2026-03-01",
                "dataVigenciaFim": "2027-12-31",  # vigência original repetida no formulário
                "qualificacaoVigencia": True,
            }
        ]
    )
    assert resumo.rescindido_em == date(2026, 3, 1)
    assert resumo.vigencia_fim is None  # a rescisão não conta como prorrogação


def test_troca_de_fornecedor_sem_nome() -> None:
    resumo = resumir_termos(
        [
            {
                "tipoTermoContratoNome": "Termo Aditivo",
                "qualificacaoFornecedor": True,
                "niFornecedor": "111",
            }
        ]
    )
    assert (resumo.fornecedor_cnpj, resumo.fornecedor_nome) == ("111", None)


def test_somar_meses_e_link() -> None:
    assert somar_meses(date(2026, 11, 29), 24) == date(2028, 11, 29)
    assert somar_meses(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert somar_meses(date(2026, 12, 15), 1) == date(2027, 1, 15)
    assert somar_meses(date(2026, 11, 29), -12) == date(2025, 11, 29)
    assert link_contrato("48971139000109", 2025, 16) == (
        "https://pncp.gov.br/app/contratos/48971139000109/2025/16"
    )


class _Relogio:
    def __init__(self) -> None:
        self.agora = 0.0
        self.esperas: list[float] = []

    def dormir(self, segundos: float) -> None:
        self.esperas.append(segundos)
        self.agora += segundos

    def __call__(self) -> float:
        return self.agora


def _cliente(
    respostas: list[httpx.Response], limite: int = 10
) -> tuple[ClienteContratosPNCP, list[httpx.Request], _Relogio]:
    pedidos: list[httpx.Request] = []
    fila = list(respostas)

    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido)
        return fila.pop(0)

    relogio = _Relogio()
    http = httpx.Client(
        transport=httpx.MockTransport(responder), headers={"User-Agent": USER_AGENT}
    )
    cliente = ClienteContratosPNCP(
        http, limite_requisicoes=limite, dormir=relogio.dormir, relogio=relogio
    )
    return cliente, pedidos, relogio


def test_cliente_pede_o_dia_em_500_com_pausa_entre_requisicoes() -> None:
    pagina = _json("contratos_pagina.json")
    cliente, pedidos, relogio = _cliente([httpx.Response(200, json=pagina), httpx.Response(204)])
    lida = cliente.pagina_contratos(date(2026, 11, 10), 1)
    assert lida.total_paginas == 1 and len(lida.registros) == len(pagina["data"])
    assert cliente.pagina_contratos(date(2026, 11, 11), 2).registros == []
    params = dict(pedidos[0].url.params)
    assert params == {
        "dataInicial": "20261110",
        "dataFinal": "20261110",
        "pagina": "1",
        "tamanhoPagina": "500",
    }
    assert pedidos[0].url.path == "/api/consulta/v1/contratos"
    assert pedidos[0].headers["User-Agent"].startswith("radar-licitacoes")
    assert relogio.esperas == [1.5]  # a segunda esperou a pausa mínima
    assert cliente.requisicoes == 2


def test_cliente_termos_e_404() -> None:
    cliente, pedidos, _ = _cliente(
        [httpx.Response(200, json=_json("termos.json")), httpx.Response(404)]
    )
    assert len(cliente.termos("83074302000131", 2024, 2957)) == 4
    assert cliente.termos("1", 2026, 1) == []
    assert pedidos[0].url.path == "/pncp-api/v1/orgaos/83074302000131/contratos/2024/2957/termos"


def test_cliente_retenta_429_e_gasta_o_orcamento() -> None:
    cliente, _, relogio = _cliente([httpx.Response(429), httpx.Response(200, json=[])], limite=2)
    assert cliente.termos("1", 2026, 1) == []
    assert 30.0 in relogio.esperas  # 429 espera ao menos 30 s
    with pytest.raises(OrcamentoEsgotado):
        cliente.termos("1", 2026, 2)


def test_cliente_desiste_apos_tentativas_e_recusa_formato() -> None:
    cliente, _, _ = _cliente([httpx.Response(503)] * 3)
    with pytest.raises(ErroContratos, match="3 tentativas"):
        cliente.termos("1", 2026, 1)
    cliente, _, _ = _cliente([httpx.Response(200, json={"data": "x"})])
    with pytest.raises(ErroContratos, match="formato"):
        cliente.pagina_contratos(date(2026, 11, 10), 1)


def test_cliente_respeita_retry_after() -> None:
    cliente, _, relogio = _cliente(
        [httpx.Response(429, headers={"Retry-After": "45"}), httpx.Response(200, json=[])]
    )
    assert cliente.termos("1", 2026, 1) == []
    assert 45.0 in relogio.esperas


def test_retry_after_longo_demais_desiste_da_rodada() -> None:
    cliente, pedidos, _ = _cliente([httpx.Response(503, headers={"Retry-After": "3600"})])
    with pytest.raises(ErroContratos, match="Retry-After"):
        cliente.termos("1", 2026, 1)
    assert len(pedidos) == 1


def test_vigencia_implausivel_do_termo_e_descartada(caplog: pytest.LogCaptureFixture) -> None:
    resumo = resumir_termos(
        [
            {
                "sequencialTermoContrato": 1,
                "tipoTermoContratoNome": "Termo Aditivo",
                "dataAssinatura": "2026-01-10",
                "dataVigenciaFim": "2027-01-10",
            },
            {  # ano digitado errado: 2205
                "sequencialTermoContrato": 2,
                "tipoTermoContratoNome": "Termo Aditivo",
                "dataAssinatura": "2026-06-10",
                "dataVigenciaFim": "2205-06-10",
            },
            {  # abaixo de 1990
                "sequencialTermoContrato": 3,
                "tipoTermoContratoNome": "Termo Aditivo",
                "dataVigenciaFim": "0026-06-10",
            },
            {  # 15 anos à frente da assinatura ainda vale
                "sequencialTermoContrato": 4,
                "tipoTermoContratoNome": "Termo Aditivo",
                "dataAssinatura": "2012-01-01",
                "dataVigenciaFim": "2027-01-01",
            },
        ]
    )
    assert resumo.vigencia_fim == date(2027, 1, 10)
    descartes = [r for r in caplog.records if r.message == "contratos_termo_vigencia_descartada"]
    assert len(descartes) == 2
