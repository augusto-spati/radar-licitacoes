"""`planilha_linha` (gravação idempotente) e `GET /api/planilhas/{id}` (tabela de custos)."""

from datetime import date
from decimal import Decimal

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, inspect, select
from sqlalchemy.orm import Session
from test_api import (
    _registro,
    cliente,  # noqa: F401 (fixture)
    config_filtro,  # noqa: F401 (fixture)
)

from radar.editais import registrar
from radar.precos import (
    PlanilhaLinha,
    PlanilhaLinhaNova,
    gravar_linhas,
    planilha_do_edital,
    planilhas_para_regravar,
    registrar_planilha,
)

ALVO = "alvo/2026"


def _nova(ordem: int, total: str, servico: str | None = None) -> PlanilhaLinhaNova:
    return PlanilhaLinhaNova(
        ordem=ordem,
        item=f"1.{ordem}",
        codigo_referencia="90701",
        fonte_referencia="SINAPI",
        data_base=date(2026, 8, 1),
        secao="Rede",
        descricao=f"Serviço {ordem}",
        unidade="m",
        quantidade=Decimal(1),
        preco_sem_bdi=None,
        preco_unitario=Decimal(total),
        preco_total=Decimal(total),
        bdi=Decimal("0.25"),
        conferida=True,
        servico=servico,
        pagina=2,
    )


def _gravar_planilha(
    sessao: Session, id_pncp: str, totais: tuple[str, ...] = ("900", "100")
) -> None:
    registrar_planilha(sessao, id_pncp, "extraida", metodo="deterministico", documento="PO.pdf")
    gravar_linhas(
        sessao,
        id_pncp,
        documento="PO.pdf",
        sha256="a" * 64,
        metodo="deterministico",
        linhas=[_nova(i, t, "hidrometro" if i == 1 else None) for i, t in enumerate(totais, 1)],
    )


def _contar(sessao: Session, id_pncp: str) -> int:
    return int(
        sessao.scalar(
            select(func.count()).select_from(PlanilhaLinha).where(PlanilhaLinha.id_pncp == id_pncp)
        )
        or 0
    )


def test_regravar_troca_as_linhas_do_edital(sessao: Session) -> None:
    _gravar_planilha(sessao, ALVO, ("1", "2", "3"))
    _gravar_planilha(sessao, "outro/2026", ("5",))
    _gravar_planilha(sessao, ALVO, ("7", "8"))

    assert _contar(sessao, ALVO) == 2
    assert _contar(sessao, "outro/2026") == 1


def test_planilhas_para_regravar_pula_as_que_ja_tem_linhas(sessao: Session) -> None:
    _gravar_planilha(sessao, ALVO)
    registrar_planilha(sessao, "sem/2026", "extraida", metodo="ia")
    registrar_planilha(sessao, "rep/2026", "republicada", metodo="deterministico")
    registrar_planilha(sessao, "nada/2026", "sem_planilha")
    sessao.flush()

    assert sorted(planilhas_para_regravar(sessao, None, False, 10)) == ["rep/2026", "sem/2026"]
    assert len(planilhas_para_regravar(sessao, None, True, 10)) == 3
    assert planilhas_para_regravar(sessao, ALVO, False, 10) == [ALVO]
    assert len(planilhas_para_regravar(sessao, None, True, 1)) == 1


def test_paginacao_so_corta_as_linhas(sessao: Session) -> None:
    _gravar_planilha(sessao, ALVO, ("1", "2", "3", "4", "5"))

    segunda = planilha_do_edital(sessao, ALVO, None, pagina=2, por_pagina=2)

    assert (segunda.paginas, segunda.total_linhas) == (3, 5)
    assert [c.linha.ordem for c in segunda.linhas] == [3, 2]  # curva: 5, 4 | 3, 2 | 1
    assert segunda.total_planilha == Decimal(15)
    assert sum(r.linhas for r in segunda.abc) == 5


def test_api_planilha_do_edital(cliente: TestClient, sessao: Session) -> None:  # noqa: F811
    # Estimado de R$ 1.000,00: a planilha (900 + 100) confere.
    registrar(sessao, [_registro(ALVO, "Troca de hidrometro", valor=1000.0)])
    _gravar_planilha(sessao, ALVO)

    resposta = cliente.get(f"/api/planilhas/pncp~{ALVO}")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["status"] == "extraida"
    assert (corpo["documento"], corpo["metodo"]) == ("PO.pdf", "deterministico")
    assert (corpo["total_linhas"], corpo["linhas_conferidas"], corpo["linhas_com_servico"]) == (
        2,
        2,
        1,
    )
    assert Decimal(corpo["total_planilha"]) == Decimal(1000)
    assert Decimal(corpo["razao_estimado"]) == Decimal(1)
    assert corpo["confere_estimado"] is True
    assert [(c["classe"], c["linhas"]) for c in corpo["abc"]] == [("A", 1), ("B", 1), ("C", 0)]
    assert corpo["bdis"] == [{"bdi": "0.2500", "linhas": 2}]
    assert (corpo["pagina"], corpo["paginas"], corpo["por_pagina"]) == (1, 1, 500)
    primeira = corpo["linhas"][0]
    assert primeira["ordem"] == 1
    assert primeira["codigo_referencia"] == "90701"
    assert primeira["fonte_referencia"] == "SINAPI"
    assert primeira["percentual"] == "0.9000"
    assert primeira["percentual_acumulado"] == "0.9000"
    assert primeira["classe"] == "A"
    assert primeira["servico"] == "hidrometro"
    assert primeira["data_base"] == "2026-08-01"


def test_api_planilha_vazia_e_404(cliente: TestClient, sessao: Session) -> None:  # noqa: F811
    registrar(sessao, [_registro(ALVO, "Troca de hidrometro", valor=None)])

    vazia = cliente.get(f"/api/planilhas/pncp~{ALVO}")
    assert vazia.status_code == 200
    corpo = vazia.json()
    assert (corpo["status"], corpo["total_linhas"], corpo["linhas"]) == (None, 0, [])
    assert (corpo["razao_estimado"], corpo["confere_estimado"]) == (None, None)

    assert cliente.get("/api/planilhas/pncp~nao-existe/2026").status_code == 404
    assert cliente.get(f"/api/planilhas/pncp~{ALVO}", params={"pagina": 0}).status_code == 422


def test_migracao_0021_sobe_e_desce(banco_migracao: tuple[AlembicConfig, Engine]) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "head")
    assert "planilha_linha" in inspect(alvo).get_table_names()
    command.downgrade(config, "0019")
    assert "planilha_linha" not in inspect(alvo).get_table_names()
    assert "planilha_edital" in inspect(alvo).get_table_names()
    command.upgrade(config, "head")
    assert "planilha_linha" in inspect(alvo).get_table_names()
