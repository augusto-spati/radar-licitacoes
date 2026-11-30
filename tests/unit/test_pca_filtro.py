"""PCA do PNCP: filtro dos itens (fixtures reais reduzidas), cliente e casamento com edital."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from radar.coleta.pca import TAMANHO_PAGINA, ClientePCA, ErroPCA
from radar.editais import Criterios, carregar_criterios
from radar.pca import interpretar_item, orgao_de_agua
from radar.pca.casamento import EditalCandidato, avaliar

RAIZ = Path(__file__).resolve().parent.parent.parent
DADOS = RAIZ / "tests" / "dados" / "pca"
CRITERIOS = carregar_criterios(RAIZ / "config" / "filtro.toml")
SEMAE = "SERVICO MUNICIPAL AUTONOMO DE AGUA E ESGOTO"
SAE_ITUIUTABA = "SUPERINTENDENCIA DE AGUA E ESGOTOS DE ITUIUTABA"


def _itens(nome: str) -> list[dict[str, Any]]:
    dados: list[dict[str, Any]] = json.loads((DADOS / nome).read_text(encoding="utf-8"))
    return dados


def test_filtro_de_um_semae_real() -> None:
    brutos = _itens("itens-semae-rio-preto-2026.json")
    itens = [i for b in brutos if (i := interpretar_item(b, 1, SEMAE, CRITERIOS))]

    # Material (hidrômetro, geofone, corante) fica de fora: a FR vende serviço.
    assert all(i.categoria != "Material" for i in itens)
    setorizacao = next(i for i in itens if "Setorização" in (i.descricao or ""))
    assert setorizacao.motivo == "termo"
    assert setorizacao.linhas == ["perdas"]
    assert setorizacao.valor_estimado == Decimal("5684829.0")
    assert setorizacao.data_desejada == date(2026, 10, 1)
    vazamento = next(i for i in itens if "detecção de vazamento" in (i.descricao or ""))
    assert vazamento.linhas == ["perdas"]
    # Serviço sem termo nenhum num SAAE só entra se for engenharia/obra.
    assert all(
        i.motivo != "orgao_agua"
        or "ngenharia" in (i.categoria or "")
        or "Obra" in (i.categoria or "")
        for i in itens
    )
    numeros = {b["numeroItem"] for b in brutos if b["categoriaItemPcaNome"] == "Material"}
    assert numeros.isdisjoint({i.numero_item for i in itens})


def test_pca_sem_descricao_entra_pelo_orgao_de_agua_e_nao_pela_limpeza_urbana() -> None:
    brutos = _itens("itens-sae-ituiutaba-2026.json")
    assert all(b["descricao"] is None for b in brutos)

    itens = [i for b in brutos if (i := interpretar_item(b, 1, SAE_ITUIUTABA, CRITERIOS))]

    # Num SAE, engenharia/obra sem descrição entra pelo órgão (a 943 também, como engenharia).
    assert {i.motivo for i in itens} == {"orgao_agua"}
    assert len(itens) == len(brutos)
    # Numa prefeitura, nada disso entra: a 943 é limpeza urbana, não esgoto.
    assert not [b for b in brutos if interpretar_item(b, 1, "MUNICIPIO DE MONTENEGRO", CRITERIOS)]


def test_classificacao_so_pela_lista_fechada_de_codigos() -> None:
    base = {
        "numeroItem": 1,
        "categoriaItemPcaNome": "Serviço",
        "descricao": None,
        "classificacaoSuperiorNome": "SERVIÇOS DE SANEAMENTO E SERVIÇOS SIMILARES",
        "classificacaoSuperiorCodigo": "943",
    }
    assert interpretar_item(base, 1, "PREFEITURA MUNICIPAL DE X", CRITERIOS) is None
    esgoto = {**base, "classificacaoSuperiorCodigo": "941", "classificacaoSuperiorNome": "ESGOTO"}
    item = interpretar_item(esgoto, 1, "PREFEITURA MUNICIPAL DE X", CRITERIOS)
    assert item is not None and item.motivo == "classificacao"
    # A conta de água paga à concessionária (1190) também não.
    conta = {**base, "classificacaoSuperiorCodigo": "1190", "classificacaoSuperiorNome": "Agua"}
    assert interpretar_item(conta, 1, "PREFEITURA MUNICIPAL DE X", CRITERIOS) is None


def test_orgao_de_agua_por_padrao_ancorado() -> None:
    assert orgao_de_agua("SERVICO AUTONOMO DE AGUA E ESGOTO DE CAPIVARI")
    assert orgao_de_agua("SERVICO DE AGUA E ESGOTO DO MUNICIPIO DE BARIRI SAEMBA")
    assert orgao_de_agua("DEPARTAMENTO MUNICIPAL DE AGUA ESGOTO E SANEAMENTO")
    assert orgao_de_agua("Superintendência de Água e Esgotos")
    assert orgao_de_agua("SERVICO AUTONOMO DE SANEAMENTO BASICO")
    assert orgao_de_agua("SAAE de Guarulhos")
    assert orgao_de_agua("DAE Jundiaí")
    assert not orgao_de_agua("MUNICIPIO DE AGUAS DE LINDOIA")
    assert not orgao_de_agua("PREFEITURA MUNICIPAL DE AGUAS BELAS")
    assert not orgao_de_agua("MUNICIPIO DE SANTOPOLIS DO AGUAPEI")
    assert not orgao_de_agua("SECRETARIA MUNICIPAL DE ASSISTENCIA SOCIAL - SAS")
    assert not orgao_de_agua(None)


def _cliente(respostas: dict[str, httpx.Response], chamadas: list[str]) -> ClientePCA:
    def tratar(pedido: httpx.Request) -> httpx.Response:
        chamadas.append(pedido.url.path)
        fila = respostas[pedido.url.path]
        return fila

    http = httpx.Client(
        base_url="https://pncp.gov.br/api/pncp/v1", transport=httpx.MockTransport(tratar)
    )
    return ClientePCA(http, pausa_s=0, espera_base=0, dormir=lambda _s: None)


def test_cliente_le_os_planos_ate_o_primeiro_204() -> None:
    base = "/api/pncp/v1/orgaos/04691691000178/pca/2026"
    itens = _itens("itens-semae-rio-preto-2026.json")
    chamadas: list[str] = []
    cliente = _cliente(
        {
            f"{base}/1/itens": httpx.Response(200, json=itens),
            f"{base}/2/itens": httpx.Response(204),
        },
        chamadas,
    )

    # Sem indício de segundo plano, só o seq 1.
    assert list(cliente.planos("04691691000178", 2026)) == [1]
    assert chamadas == [f"{base}/1/itens"]

    # Com indício (2 planos lidos antes, ou 2 unidades), pede o 2 e para no 204.
    planos = cliente.planos("04691691000178", 2026, sequenciais=3)
    assert list(planos) == [1]
    assert len(planos[1]) == len(itens)
    assert chamadas[1:] == [f"{base}/1/itens", f"{base}/2/itens"]
    assert cliente.requisicoes == 3


def test_cliente_pagina_ate_uma_pagina_incompleta() -> None:
    paginas: list[int] = []

    def tratar(pedido: httpx.Request) -> httpx.Response:
        pagina = int(pedido.url.params["pagina"])
        paginas.append(pagina)
        tamanho = int(pedido.url.params["tamanhoPagina"])
        inicio = (pagina - 1) * tamanho
        fim = min(inicio + tamanho, TAMANHO_PAGINA + 3)
        return httpx.Response(200, json=[{"numeroItem": n} for n in range(inicio + 1, fim + 1)])

    http = httpx.Client(base_url="https://x", transport=httpx.MockTransport(tratar))
    cliente = ClientePCA(http, pausa_s=0, espera_base=0, dormir=lambda _s: None)

    itens = cliente.itens("1", 2026, 1)

    assert itens is not None and len(itens) == TAMANHO_PAGINA + 3
    assert paginas == [1, 2]


def test_cliente_com_paginacao_sem_fim_e_erro() -> None:
    def tratar(pedido: httpx.Request) -> httpx.Response:
        pagina = int(pedido.url.params["pagina"])
        base = (pagina - 1) * TAMANHO_PAGINA
        return httpx.Response(200, json=[{"numeroItem": base + n} for n in range(TAMANHO_PAGINA)])

    http = httpx.Client(base_url="https://x", transport=httpx.MockTransport(tratar))
    cliente = ClientePCA(http, pausa_s=0, espera_base=0, dormir=lambda _s: None)
    with pytest.raises(ErroPCA):
        cliente.itens("1", 2026, 1)


def test_cliente_tenta_de_novo_no_429_e_desiste_com_erro() -> None:
    chamadas: list[str] = []
    estados = iter([429, 200])
    caminho = "/api/pncp/v1/orgaos/1/pca/2026/1/itens"

    def tratar(pedido: httpx.Request) -> httpx.Response:
        chamadas.append(pedido.url.path)
        status = next(estados, 500)
        return httpx.Response(status, json=[] if status == 200 else None)

    http = httpx.Client(
        base_url="https://pncp.gov.br/api/pncp/v1", transport=httpx.MockTransport(tratar)
    )
    cliente = ClientePCA(http, pausa_s=0, espera_base=0, dormir=lambda _s: None)
    assert cliente.itens("1", 2026, 1) == []
    assert chamadas == [caminho, caminho]

    with pytest.raises(ErroPCA):
        cliente.itens("1", 2026, 1)  # 500, 500, 500


def test_cliente_respeita_a_pausa_minima() -> None:
    esperas: list[float] = []

    def tratar(_pedido: httpx.Request) -> httpx.Response:
        return httpx.Response(204)

    http = httpx.Client(base_url="https://x", transport=httpx.MockTransport(tratar))
    cliente = ClientePCA(http, dormir=esperas.append)
    cliente.planos("1", 2026)
    cliente.planos("1", 2027)
    assert cliente.requisicoes == 2

    assert len(esperas) == 1 and 1.4 < esperas[0] <= 1.5


def _edital(objeto: str, valor: str | None = None) -> EditalCandidato:
    return EditalCandidato(
        "pncp", "x-1-000001/2027", objeto, None if valor is None else Decimal(valor), None
    )


CRITERIOS_CURTOS = Criterios(
    linhas={"perdas": ["vazamento", "setorizacao"], "redes": ["rede de agua"]},
    ufs=["SP"],
    modalidades=[6],
)


def test_publicado_exige_termo_especifico_comum_e_objeto_parecido() -> None:
    descricao = "Obras de Setorização e Integração de Redes no Sistema Alto Alegre"
    forte = avaliar(
        descricao,
        None,
        _edital("Obras de setorização e integração de redes do sistema Alto Alegre"),
        CRITERIOS_CURTOS,
    )
    assert forte is not None and forte.forca == "publicado"
    # Mesma linha (perdas), termo diferente (vazamento x setorização): não casa.
    assert (
        avaliar(descricao, None, _edital("Pesquisa de vazamento não visível"), CRITERIOS_CURTOS)
        is None
    )
    assert avaliar(descricao, None, _edital("Aquisição de uniformes"), CRITERIOS_CURTOS) is None
    # Termo comum, mas o resto do objeto é outro: só "possível".
    fraco = avaliar(
        "Setorização de redes",
        None,
        _edital(
            "Obras de setorização, reforço de adutora, reservatório "
            "e estação elevatória do bairro Jardim"
        ),
        CRITERIOS_CURTOS,
    )
    assert fraco is not None and fraco.forca == "possivel"


def test_item_sem_descricao_no_maximo_possivel() -> None:
    edital = _edital("Execução de rede de agua no bairro X", "800000")
    perto = avaliar(None, Decimal("1000000"), edital, CRITERIOS_CURTOS)
    assert perto is not None and perto.forca == "possivel"
    assert avaliar(None, Decimal("3000000"), edital, CRITERIOS_CURTOS) is None
    assert avaliar(None, None, edital, CRITERIOS_CURTOS) is None
    assert (
        avaliar(None, Decimal("800000"), _edital("Reforma da escola", "800000"), CRITERIOS_CURTOS)
        is None
    )


def test_datas_ruins_viram_nulo() -> None:
    bruto = {
        "numeroItem": 9,
        "categoriaItemPcaNome": "Serviço",
        "descricao": "Pesquisa de vazamento",
        "dataDesejada": "não sei",
        "dataInclusao": None,
        "valorTotal": "abc",
    }
    item = interpretar_item(bruto, 1, "Prefeitura", CRITERIOS)
    assert item is not None
    assert item.data_desejada is None and item.valor_estimado is None
    assert interpretar_item({"numeroItem": "1"}, 1, "x", CRITERIOS) is None


def test_pagina_repetida_e_erro() -> None:
    def tratar(_pedido: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"numeroItem": n} for n in range(TAMANHO_PAGINA)])

    http = httpx.Client(base_url="https://x", transport=httpx.MockTransport(tratar))
    cliente = ClientePCA(http, pausa_s=0, espera_base=0, dormir=lambda _s: None)
    with pytest.raises(ErroPCA, match="repetida"):
        cliente.itens("1", 2026, 1)


def test_termos_do_pca_seguem_as_regras_do_filtro() -> None:
    """Integração com a aderência: termos ambíguos do filtro.toml só contam com contexto."""
    from radar.pca.coleta import linhas_do_texto, normalizar

    def linhas(texto: str) -> list[str]:
        return sorted(linhas_do_texto(normalizar(texto), CRITERIOS))

    assert linhas("Serviço de detecção de vazamento na rede") == ["perdas"]
    assert linhas("Detecção de vazamento de gás na cozinha") == []
    assert linhas("Substituição de hidrômetros") == ["perdas"]
    assert linhas("Aquisição de hidrômetros multijato") == []
    assert linhas("Supressão de vegetação em área urbana") == []
    assert linhas("Água mineral para a equipe de leitura de hidrômetro") == []
