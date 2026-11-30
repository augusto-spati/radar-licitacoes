"""`planilha_linha` (gravação idempotente) e `GET /api/planilhas/{id}` (tabela de custos)."""

from dataclasses import replace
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
    TipoLinha,
    bdi_do_rodape,
    gravar_linhas,
    ler_planilha,
    linhas_completas,
    planilha_do_edital,
    planilhas_para_regravar,
    registrar_planilha,
    total_declarado,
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
    assert (corpo["total_linhas"], corpo["linhas_conta_exata"], corpo["linhas_com_servico"]) == (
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


def _gravar_com_rodape(
    sessao: Session,
    linhas: list[PlanilhaLinhaNova],
    total_declarado: str | None = None,
    bdi_rodape: str | None = None,
) -> None:
    registrar_planilha(sessao, ALVO, "extraida", metodo="deterministico", documento="PO.pdf")
    gravar_linhas(
        sessao,
        ALVO,
        documento="PO.pdf",
        sha256="a" * 64,
        metodo="deterministico",
        linhas=linhas,
        total_declarado=None if total_declarado is None else Decimal(total_declarado),
        bdi_rodape=None if bdi_rodape is None else Decimal(bdi_rodape),
    )


def _sem_bdi(ordem: int, total: str, tipo: TipoLinha = "item") -> PlanilhaLinhaNova:
    return replace(_nova(ordem, total), bdi=None, tipo=tipo)


def test_agrupadoras_ficam_fora_das_somas_e_soma_confere(sessao: Session) -> None:
    """C1: etapa com filhos, linha de BDI e subtotal ficam gravadas, mas fora da ABC e do
    total; a soma dos itens confere com o total declarado (com o BDI do rodapé)."""
    _gravar_com_rodape(
        sessao,
        [
            _sem_bdi(1, "15000", "agrupadora"),
            _sem_bdi(2, "10000"),
            _sem_bdi(3, "5000"),
            _sem_bdi(4, "3750", "bdi"),
            _sem_bdi(5, "15000", "total"),
        ],
        total_declarado="18750",
        bdi_rodape="0.25",
    )

    tabela = planilha_do_edital(sessao, ALVO, Decimal("18750"))

    assert tabela.total_planilha == Decimal(15000)
    assert (tabela.total_linhas, tabela.linhas_fora_das_somas) == (5, 3)
    assert sum(r.linhas for r in tabela.abc) == 2
    assert [c.classe for c in tabela.linhas] == ["A", "A", None, None, None]
    assert tabela.bdi_nos_precos == "nao"
    assert tabela.bdi_fora_das_linhas == Decimal("0.25")
    assert tabela.total_com_bdi == Decimal("18750.00")
    assert tabela.soma_confere is True
    assert tabela.razao_estimado == Decimal(1)


def test_soma_que_nao_bate_com_o_total_declarado(sessao: Session) -> None:
    # A etapa não foi marcada (ex.: sem filhos lidos): a soma passa do total declarado.
    _gravar_com_rodape(sessao, [_nova(1, "15000"), _nova(2, "15000")], total_declarado="15000")

    tabela = planilha_do_edital(sessao, ALVO, Decimal("15000"))

    assert tabela.soma_confere is False
    assert tabela.bdi_nos_precos == "sim"  # as linhas declaram BDI
    assert tabela.bdi_fora_das_linhas is None
    assert tabela.razao_estimado == Decimal(2)
    assert tabela.confere_estimado is False


def test_bdi_do_rodape_nao_se_aplica_quando_a_soma_ja_bate(sessao: Session) -> None:
    _gravar_com_rodape(sessao, [_sem_bdi(1, "1000")], total_declarado="1000", bdi_rodape="0.25")

    tabela = planilha_do_edital(sessao, ALVO, None)

    assert tabela.bdi_fora_das_linhas is None
    assert tabela.bdi_nos_precos == "desconhecido"
    assert tabela.soma_confere is True
    assert tabela.total_com_bdi == Decimal(1000)


# N1 (re-revisão): BDI no cabeçalho, PU já com BDI, sem total declarado.
CABECALHO_COM_BDI = """PLANILHA ORCAMENTARIA - PRECOS COM BDI DE 25%
ITEM DESCRICAO UN QTD PU TOTAL
1.1 ESCAVACAO MECANICA DE VALA M3 10,00 150,00 1.500,00
1.2 PLACA DE OBRA EM CHAPA M2 10,00 100,00 1.000,00
"""


def test_bdi_citado_sem_total_declarado_e_so_dica(sessao: Session) -> None:
    paginas = [CABECALHO_COM_BDI]
    assert total_declarado(paginas) is None
    assert bdi_do_rodape(paginas) == Decimal("0.2500")
    registrar_planilha(sessao, ALVO, "extraida", metodo="deterministico", documento="PO.pdf")
    gravar_linhas(
        sessao,
        ALVO,
        documento="PO.pdf",
        sha256="a" * 64,
        metodo="deterministico",
        linhas=linhas_completas("obra", ler_planilha(paginas)),
        total_declarado=total_declarado(paginas),
        bdi_rodape=bdi_do_rodape(paginas),
    )

    tabela = planilha_do_edital(sessao, ALVO, Decimal(2500))

    assert tabela.total_planilha == Decimal("2500.00")
    assert tabela.bdi_nos_precos == "desconhecido"
    assert tabela.bdi_fora_das_linhas is None
    assert tabela.bdi_citado == Decimal("0.2500")
    assert tabela.total_com_bdi == Decimal("2500.00")
    assert tabela.razao_estimado == Decimal(1)
    assert tabela.soma_confere is None


def test_bdi_citado_que_nao_fecha_com_o_total_declarado_nao_se_aplica(sessao: Session) -> None:
    # Soma 1.000, declarado 1.100: nem a soma nem soma × 1,25 batem; o BDI fica desconhecido.
    _gravar_com_rodape(sessao, [_sem_bdi(1, "1000")], total_declarado="1100", bdi_rodape="0.25")

    tabela = planilha_do_edital(sessao, ALVO, None)

    assert (tabela.bdi_nos_precos, tabela.bdi_fora_das_linhas) == ("desconhecido", None)
    assert tabela.total_com_bdi == Decimal(1000)
    assert tabela.soma_confere is False
