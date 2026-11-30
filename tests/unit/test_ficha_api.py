"""A ficha de risco e os prazos do processo na resposta de `GET /api/analises/{id}`: texto em
pt-BR, documento e página dentro do PDF, datas ISO."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from radar.analise import (
    AnaliseEdital,
    AnaliseLida,
    DocumentoEdital,
    Exigencias,
    ItemRisco,
    PrazoProcesso,
    data_hora_iso,
    ler_ficha,
    texto_do_risco,
)
from radar.api.modelos import analise_out


def _risco(campo: str, **campos: Any) -> ItemRisco:
    return ItemRisco.model_validate({"campo": campo, "trecho": "t", "pagina": 1, **campos})


@pytest.mark.parametrize(
    ("item", "texto"),
    [
        (
            _risco("pagamento", descricao="medição mensal", numero=30, unidade="dias"),
            "medição mensal; prazo de 30 dias",
        ),
        (_risco("pagamento"), "Condição de pagamento"),
        (
            _risco(
                "penalidade",
                tipo="multa",
                descricao="multa por dia de atraso",
                numero="0.5",
                unidade="%",
            ),
            "multa por dia de atraso: 0,5%",
        ),  # fmt: skip
        (_risco("penalidade", tipo="rescisao"), "Rescisão"),
        (
            _risco("mobilizacao", tipo="prazo", numero=15, unidade="dias"),
            "Prazo para iniciar: 15 dias",
        ),
        (
            _risco("mobilizacao", tipo="equipe", numero=4, unidade="equipes"),
            "Equipe mínima: 4 equipes",
        ),
        (_risco("exigencia_operacional", tipo="gps"), "GPS ou rastreamento"),
        (
            _risco("exigencia_operacional", tipo="produtividade", numero=120, unidade="km"),
            "Produtividade mínima: 120 km",
        ),
        (
            _risco("reajuste", descricao="INCC", numero=12, unidade="meses", tipo="orcamento"),
            "Reajuste pelo INCC, a cada 12 meses, data-base: data do orçamento",
        ),
        (_risco("reajuste"), "Reajuste"),
        (_risco("criterio_julgamento", tipo="menor_preco"), "Menor preço"),
        (_risco("modo_disputa", tipo="aberto_fechado"), "Aberto e fechado"),
        (_risco("bdi_referencia", numero="24.18", unidade="%"), "BDI de referência: 24,18%"),
        (_risco("bdi_referencia", numero_sem_lastro=True), "BDI de referência"),
    ],
)
def test_texto_do_risco(item: ItemRisco, texto: str) -> None:
    assert texto_do_risco(item) == texto


def test_data_hora_iso_so_com_data_e_hora() -> None:
    assert data_hora_iso(date(2026, 12, 10), "09:30") == "2026-12-10T09:30:00-03:00"
    assert data_hora_iso(date(2026, 12, 10), None) is None
    assert data_hora_iso(None, "09:30") is None


def test_ler_ficha_tolera_analise_antiga_e_json_invalido() -> None:
    assert ler_ficha({}) == ([], [])
    assert ler_ficha({"riscos": [{"campo": "inexistente"}]}) == ([], [])


def _lida(exigencias: Exigencias) -> AnaliseLida:
    agora = datetime(2026, 11, 29, 12, tzinfo=UTC)
    analise = AnaliseEdital(
        fonte="pncp",
        id_na_fonte="1-1-1/2026",
        modelo="m",
        versao_prompt="v",
        hash_documentos="h",
        veredito="apto",
        incompleta=False,
        exigencias=exigencias.model_dump(mode="json"),
        comparacao={"veredito": "apto", "itens": []},
        criada_em=agora,
    )
    documentos = [
        DocumentoEdital(
            titulo=titulo,
            url=f"https://pncp.gov.br/{n}",
            paginas=paginas,
            pagina_inicial=inicio,
            status="extraido",
            sequencial=n,
        )  # fmt: skip
        for n, (titulo, paginas, inicio) in enumerate(
            [("edital.pdf", 12, 1), ("minuta.pdf", 8, 13)], start=1
        )
    ]
    return AnaliseLida(analise=analise, documentos=documentos)


def test_analise_out_expoe_riscos_e_prazos_estruturados() -> None:
    exigencias = Exigencias(
        riscos=[
            ItemRisco(
                campo="pagamento",
                descricao="medição mensal",
                numero=Decimal("30"),
                unidade="dias",
                trecho="pagamento em até 30 dias",
                pagina=15,
            ),  # fmt: skip
            ItemRisco(
                campo="bdi_referencia",
                unidade="%",
                trecho="BDI de 24,18%",
                pagina=3,
                numero_sem_lastro=True,
            ),  # fmt: skip
        ],
        prazos_processo=[
            PrazoProcesso(
                tipo="sessao", data=date(2026, 12, 10), hora="09:30", trecho="sessão", pagina=2
            ),
            PrazoProcesso(
                tipo="impugnacao", dias_antes=3, dias_uteis=True, trecho="impugnar", pagina=4
            ),
            PrazoProcesso(
                tipo="visita_tecnica",
                data=date(2026, 12, 1),
                data_fim=date(2026, 12, 5),
                trecho="visita",
                pagina=14,
            ),  # fmt: skip
        ],
    )
    saida = analise_out(_lida(exigencias), frozenset()).model_dump()
    assert saida["veredito"] == "apto" and saida["itens"] == []
    pagamento, bdi = saida["riscos"]
    assert pagamento == {
        "campo": "pagamento",
        "tipo": "",
        "texto": "medição mensal; prazo de 30 dias",
        "numero": "30",
        "unidade": "dias",
        "conflito": False,
        "numero_a_conferir": False,
        "trecho": "pagamento em até 30 dias",
        # Página 15 do texto juntado = página 3 do segundo documento.
        "documento": "minuta.pdf",
        "pagina": 3,
        # Sem acerto medido: a tela mostra em "Lido pela IA, ainda não conferido".
        "medido": False,
    }
    assert (bdi["numero"], bdi["numero_a_conferir"], bdi["documento"]) == (None, True, "edital.pdf")
    sessao, impugnacao, visita = saida["prazos_processo"]
    assert sessao == {
        "tipo": "sessao",
        "data": "2026-12-10",
        "hora": "09:30",
        "data_hora": "2026-12-10T09:30:00-03:00",
        "data_fim": None,
        "dias_antes": None,
        "dias_uteis": False,
        "trecho": "sessão",
        "documento": "edital.pdf",
        "pagina": 2,
        "medido": False,
    }
    assert (impugnacao["data"], impugnacao["dias_antes"], impugnacao["dias_uteis"]) == (
        None,
        3,
        True,
    )
    assert (visita["data"], visita["data_fim"], visita["data_hora"], visita["pagina"]) == (
        "2026-12-01",
        "2026-12-05",
        None,
        2,
    )


def test_analise_antiga_sem_ficha_devolve_listas_vazias() -> None:
    lida = _lida(Exigencias())
    lida.analise.exigencias = {}
    saida = analise_out(lida, frozenset())
    assert saida.riscos == [] and saida.prazos_processo == []
