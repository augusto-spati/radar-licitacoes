"""GET /api/contratos-a-vencer: janela de meses, UF, ordem e formato."""

from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_api import (
    AGORA,
    cliente,  # noqa: F401 (fixture)
    config_filtro,  # noqa: F401 (fixture)
)

from radar.coleta.modelos import Contrato

HOJE = AGORA.date()


def gravar_contrato(
    sessao: Session, id_pncp: str, uf: str, fim: date, **campos: object
) -> Contrato:
    contrato = Contrato(
        id_pncp=id_pncp,
        orgao_cnpj="00000000000191",
        orgao_nome="SAAE Exemplo",
        unidade_nome="Sede",
        uf=uf,
        municipio="Exemplo",
        ano=2026,
        sequencial=7,
        objeto="Leitura de hidrômetros",
        fornecedor_cnpj="11222333000144",
        fornecedor_nome="Leituras Exemplo Ltda",
        valor_global=campos.pop("valor_global", None),
        vigencia_inicio=HOJE - timedelta(days=200),
        vigencia_fim=fim,
        linhas=["comercial"],
        bruto={},
        primeiro_visto_em=AGORA,
        atualizado_em=AGORA,
        **campos,
    )
    sessao.add(contrato)
    sessao.flush()
    return contrato


def test_a_vencer_ordenado_com_vigencia_efetiva_e_fornecedor_atual(
    cliente: TestClient,  # noqa: F811
    sessao: Session,
) -> None:
    gravar_contrato(sessao, "x-1/2026", "SP", HOJE + timedelta(days=300), valor_global="879496.0")
    gravar_contrato(
        sessao,
        "x-2/2026",
        "PR",
        HOJE - timedelta(days=10),  # vencido, mas um aditivo prorrogou
        vigencia_fim_termos=HOJE + timedelta(days=40),
        aditivos=2,
        fornecedor_termo_cnpj="99888777000166",
        fornecedor_termo_nome="Nova Ltda",
        termos_consultados_em=AGORA,
    )
    gravar_contrato(sessao, "x-3/2026", "SP", HOJE + timedelta(days=900))

    resposta = cliente.get("/api/contratos-a-vencer")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["hoje"] == "2026-11-26" and corpo["meses"] == 24
    assert corpo["total"] == 2 and corpo["limite"] == 1000
    assert [c["id_pncp"] for c in corpo["contratos"]] == ["x-2/2026", "x-1/2026"]
    prorrogado, normal = corpo["contratos"]
    assert prorrogado["vigencia_fim_efetiva"] == (HOJE + timedelta(days=40)).isoformat()
    assert prorrogado["aditivos"] == 2 and prorrogado["termos_consultados"] is True
    assert prorrogado["fornecedor_nome"] == "Nova Ltda"
    assert normal["valor_original"] == "879496.0" and normal["valor_atual"] is None
    assert normal["rescindido_em"] is None
    assert normal["termos_consultados"] is False
    assert normal["link_pncp"] == "https://pncp.gov.br/app/contratos/00000000000191/2026/7"


def test_a_vencer_filtra_meses_e_uf(cliente: TestClient, sessao: Session) -> None:  # noqa: F811
    gravar_contrato(sessao, "x-1/2026", "SP", HOJE + timedelta(days=300))
    gravar_contrato(sessao, "x-2/2026", "PR", HOJE + timedelta(days=40))

    seis = cliente.get("/api/contratos-a-vencer", params={"meses": 6}).json()
    assert [c["id_pncp"] for c in seis["contratos"]] == ["x-2/2026"]
    so_sp = cliente.get("/api/contratos-a-vencer", params={"uf": ["SP"]}).json()
    assert [c["id_pncp"] for c in so_sp["contratos"]] == ["x-1/2026"]


def test_a_vencer_valida_meses_e_uf(cliente: TestClient) -> None:  # noqa: F811
    assert cliente.get("/api/contratos-a-vencer", params={"meses": 25}).status_code == 422
    assert cliente.get("/api/contratos-a-vencer", params={"meses": 0}).status_code == 422
    assert cliente.get("/api/contratos-a-vencer", params={"uf": "RJ"}).status_code == 422


def test_a_vencer_traz_rescindido_e_avisa_corte(
    cliente: TestClient,  # noqa: F811
    sessao: Session,
) -> None:
    gravar_contrato(sessao, "x-1/2026", "SP", HOJE + timedelta(days=30))
    gravar_contrato(sessao, "x-2/2026", "SP", HOJE + timedelta(days=60))
    gravar_contrato(
        sessao, "x-3/2026", "SP", HOJE + timedelta(days=300), rescindido_em=HOJE - timedelta(days=5)
    )

    corpo = cliente.get("/api/contratos-a-vencer", params={"limite": 2}).json()

    assert corpo["total"] == 3 and corpo["limite"] == 2
    assert [c["id_pncp"] for c in corpo["contratos"]] == ["x-3/2026", "x-1/2026"]
    assert corpo["contratos"][0]["rescindido_em"] == (HOJE - timedelta(days=5)).isoformat()
