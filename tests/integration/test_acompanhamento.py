"""Acompanhamento por etapa (depois de "Vamos participar") e checklist do edital, pela API."""

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from test_api import (
    AGORA,
    _gravar_analise,
    _registro,
    _SessaoEmprestada,
    config_filtro,  # noqa: F401 (fixture)
)

from radar.api.app import criar_app
from radar.api.identidade import Identidade
from radar.editais import Acompanhamento, ChecklistItem, registrar

ALVO = "alvo/2026"
ID_PUB = f"pncp~{ALVO}"
ETAPAS = ["avaliando", "participar", "proposta_enviada", "resultado"]


class _Relogio:
    """Relógio que o teste adianta (o resultado sai do quadro depois de 90 dias)."""

    def __init__(self) -> None:
        self.agora = AGORA

    def __call__(self) -> datetime:
        return self.agora


@pytest.fixture
def relogio() -> _Relogio:
    return _Relogio()


def _cliente(
    sessao: Session, config: Path, relogio: _Relogio, identidade: Identidade | None
) -> TestClient:
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    return TestClient(criar_app(fabrica, config, relogio=relogio, identidade_fixa=identidade))


@pytest.fixture
def ana(sessao: Session, config_filtro: Path, relogio: _Relogio) -> TestClient:  # noqa: F811
    return _cliente(sessao, config_filtro, relogio, Identidade("sub-ana", "ana@exemplo.com"))


@pytest.fixture
def bia(sessao: Session, config_filtro: Path, relogio: _Relogio) -> TestClient:  # noqa: F811
    return _cliente(sessao, config_filtro, relogio, Identidade("sub-bia", "bia@exemplo.com"))


@pytest.fixture
def anonimo(sessao: Session, config_filtro: Path, relogio: _Relogio) -> TestClient:  # noqa: F811
    return _cliente(sessao, config_filtro, relogio, None)


@pytest.fixture
def _alvo(sessao: Session, ana: TestClient) -> None:
    """O edital alvo, aberto e triado como "Vamos participar"."""
    registrar(sessao, [_registro(ALVO, "Conserto de vazamento")])
    assert ana.put(f"/api/triagem/{ID_PUB}", json={"estado": "participar"}).status_code == 200


def _triado(sessao: Session, cliente: TestClient, numero: str, estado: str, **campos: Any) -> str:
    registrar(sessao, [_registro(numero, "Conserto de vazamento", **campos)])
    id_publico = f"pncp~{numero}"
    assert cliente.put(f"/api/triagem/{id_publico}", json={"estado": estado}).status_code == 200
    return id_publico


def _quadro(cliente: TestClient) -> dict[str, list[dict[str, Any]]]:
    resposta = cliente.get("/api/acompanhamento")
    assert resposta.status_code == 200
    etapas = resposta.json()["etapas"]
    assert [e["chave"] for e in etapas] == ETAPAS
    return {e["chave"]: e["editais"] for e in etapas}


def _onde(cliente: TestClient, id_publico: str = ID_PUB) -> list[str]:
    """As colunas do quadro em que o edital aparece (nunca mais de uma)."""
    quadro = _quadro(cliente)
    return [
        chave
        for chave, editais in quadro.items()
        for edital in editais
        if edital["id_publico"] == id_publico
    ]


def _etapa(cliente: TestClient, corpo: dict[str, Any], id_publico: str = ID_PUB) -> Any:
    return cliente.put(f"/api/acompanhamento/{id_publico}", json=corpo)


# ---------- etapa ----------


@pytest.mark.usefixtures("_alvo")
def test_proposta_enviada_muda_o_edital_de_coluna(ana: TestClient, sessao: Session) -> None:
    assert _onde(ana) == ["participar"]

    r = _etapa(ana, {"etapa": "proposta_enviada"})

    assert r.status_code == 200
    assert r.json() == {
        "etapa": "proposta_enviada",
        "resultado": None,
        "motivo": None,
        "observacao": None,
        "alterado_por": "ana",
        "alterado_em": AGORA.isoformat(),
    }
    assert _onde(ana) == ["proposta_enviada"]
    [cartao] = _quadro(ana)["proposta_enviada"]
    assert cartao["acompanhamento"] == r.json()
    assert cartao["objeto"] == "Conserto de vazamento"
    assert cartao["triagem"]["estado"] == "participar"
    assert ana.get(f"/api/editais/{ID_PUB}").json()["acompanhamento"] == r.json()
    gravada = sessao.get(Acompanhamento, ("pncp", ALVO))
    assert gravada is not None and gravada.alterado_por == "ana@exemplo.com"


@pytest.mark.usefixtures("_alvo")
def test_detalhe_sem_etapa_traz_acompanhamento_nulo(ana: TestClient) -> None:
    assert ana.get(f"/api/editais/{ID_PUB}").json()["acompanhamento"] is None
    [cartao] = _quadro(ana)["participar"]
    assert cartao["acompanhamento"] is None


@pytest.mark.usefixtures("_alvo")
@pytest.mark.parametrize(
    ("corpo", "trecho"),
    [
        ({"etapa": "resultado"}, "resultado"),
        ({"etapa": "proposta_enviada", "resultado": "vencemos"}, "resultado"),
        ({"etapa": "resultado", "resultado": "vencemos", "motivo": "preco"}, "motivo"),
        ({"etapa": "proposta_enviada", "motivo": "preco"}, "motivo"),
        ({"etapa": "proposta_enviada", "observacao": "por pouco"}, "observação"),
        (
            {"etapa": "resultado", "resultado": "perdemos", "observacao": "x" * 201},
            "observação acima de 200 caracteres",
        ),
        ({"etapa": "participar"}, ""),
        ({"etapa": "resultado", "resultado": "empatamos"}, ""),
        ({"etapa": "resultado", "resultado": "perdemos", "motivo": "azar"}, ""),
        ({}, ""),
    ],
)
def test_etapa_invalida_422(
    ana: TestClient, sessao: Session, corpo: dict[str, Any], trecho: str
) -> None:
    r = _etapa(ana, corpo)

    assert r.status_code == 422
    assert trecho in r.text
    assert sessao.get(Acompanhamento, ("pncp", ALVO)) is None


@pytest.mark.usefixtures("_alvo")
def test_resultado_com_motivo_e_observacao(ana: TestClient) -> None:
    perdemos = _etapa(
        ana,
        {
            "etapa": "resultado",
            "resultado": "perdemos",
            "motivo": "preco",
            "observacao": "  " + "x" * 200 + "  ",
        },
    )
    assert perdemos.status_code == 200
    assert (perdemos.json()["resultado"], perdemos.json()["motivo"]) == ("perdemos", "preco")
    assert perdemos.json()["observacao"] == "x" * 200
    assert _onde(ana) == ["resultado"]

    vencemos = _etapa(ana, {"etapa": "resultado", "resultado": "vencemos", "observacao": " "})
    assert vencemos.status_code == 200
    assert (vencemos.json()["motivo"], vencemos.json()["observacao"]) == (None, None)


@pytest.mark.usefixtures("_alvo")
def test_duas_gravacoes_seguidas_vale_a_ultima(
    ana: TestClient, bia: TestClient, sessao: Session
) -> None:
    primeira = _etapa(ana, {"etapa": "proposta_enviada"})
    segunda = _etapa(bia, {"etapa": "proposta_enviada"})
    terceira = _etapa(ana, {"etapa": "resultado", "resultado": "vencemos"})
    quarta = _etapa(bia, {"etapa": "proposta_enviada"})

    assert [r.status_code for r in (primeira, segunda, terceira, quarta)] == [200] * 4
    assert segunda.json()["alterado_por"] == "bia"
    assert quarta.json()["resultado"] is None
    assert sessao.scalar(select(func.count()).select_from(Acompanhamento)) == 1
    assert _onde(ana) == ["proposta_enviada"]


@pytest.mark.usefixtures("_alvo")
def test_delete_volta_a_vamos_participar(ana: TestClient, sessao: Session) -> None:
    _etapa(ana, {"etapa": "resultado", "resultado": "perdemos", "motivo": "preco"})

    r = ana.delete(f"/api/acompanhamento/{ID_PUB}")

    assert (r.status_code, r.content) == (204, b"")
    assert sessao.get(Acompanhamento, ("pncp", ALVO)) is None
    assert _onde(ana) == ["participar"]
    assert ana.delete(f"/api/acompanhamento/{ID_PUB}").status_code == 204


@pytest.mark.parametrize("id_publico", ["pncp~nao/existe", "sem-fonte", "sabesp~1"])
def test_etapa_de_edital_inexistente_404(ana: TestClient, id_publico: str) -> None:
    put = _etapa(ana, {"etapa": "proposta_enviada"}, id_publico)
    delete = ana.delete(f"/api/acompanhamento/{id_publico}")

    assert (put.status_code, delete.status_code) == (404, 404)
    assert put.json() == {"detail": "edital não encontrado"}


@pytest.mark.usefixtures("_alvo")
def test_sem_identidade_401(anonimo: TestClient, sessao: Session) -> None:
    chamadas = [
        _etapa(anonimo, {"etapa": "proposta_enviada"}),
        anonimo.delete(f"/api/acompanhamento/{ID_PUB}"),
        anonimo.get("/api/acompanhamento"),
        anonimo.get(f"/api/checklist/{ID_PUB}"),
        anonimo.put(f"/api/checklist/{ID_PUB}", json={"item": "Garantia", "feito": False}),
        anonimo.delete(f"/api/checklist/{ID_PUB}", params={"item": "Garantia"}),
    ]

    assert [r.status_code for r in chamadas] == [401] * 6
    assert sessao.get(Acompanhamento, ("pncp", ALVO)) is None


# ---------- triagem × acompanhamento ----------


@pytest.mark.parametrize("estado", [None, "avaliando", "nao_vamos"])
def test_etapa_so_depois_de_vamos_participar(
    ana: TestClient, sessao: Session, estado: str | None
) -> None:
    registrar(sessao, [_registro(ALVO, "Conserto de vazamento")])
    if estado is not None:
        ana.put(f"/api/triagem/{ID_PUB}", json={"estado": estado})

    r = _etapa(ana, {"etapa": "proposta_enviada"})

    assert r.status_code == 409
    assert "Vamos participar" in r.json()["detail"]
    assert sessao.get(Acompanhamento, ("pncp", ALVO)) is None


@pytest.mark.usefixtures("_alvo")
@pytest.mark.parametrize(
    "corpo",
    [{"etapa": "proposta_enviada"}, {"etapa": "resultado", "resultado": "vencemos"}],
)
def test_triagem_nao_muda_enquanto_houver_etapa(
    ana: TestClient, sessao: Session, corpo: dict[str, Any]
) -> None:
    _etapa(ana, corpo)

    nao_vamos = ana.put(f"/api/triagem/{ID_PUB}", json={"estado": "nao_vamos"})
    avaliando = ana.put(f"/api/triagem/{ID_PUB}", json={"estado": "avaliando"})
    limpar = ana.delete(f"/api/triagem/{ID_PUB}")
    participar = ana.put(f"/api/triagem/{ID_PUB}", json={"estado": "participar"})

    assert [r.status_code for r in (nao_vamos, avaliando, limpar)] == [409] * 3
    assert "acompanhamento" in nao_vamos.json()["detail"]
    assert participar.status_code == 200
    # A etapa (e o resultado já registrado) continua lá, numa coluna só.
    assert sessao.get(Acompanhamento, ("pncp", ALVO)) is not None
    assert _onde(ana) == [corpo["etapa"]]
    assert ana.get(f"/api/editais/{ID_PUB}").json()["triagem"]["estado"] == "participar"

    # Desfeita a etapa, a triagem volta a mudar.
    assert ana.delete(f"/api/acompanhamento/{ID_PUB}").status_code == 204
    assert ana.put(f"/api/triagem/{ID_PUB}", json={"estado": "nao_vamos"}).status_code == 200
    assert _onde(ana) == []


@pytest.mark.usefixtures("_alvo")
def test_linha_de_etapa_vence_a_triagem_no_quadro(ana: TestClient, sessao: Session) -> None:
    """Triagem trocada por fora da regra (corrida entre duas gravações): uma coluna só."""
    _etapa(ana, {"etapa": "proposta_enviada"})
    sessao.execute(text("UPDATE triagem SET estado = 'avaliando'"))

    assert _onde(ana) == ["proposta_enviada"]


# ---------- quadro ----------


def test_quadro_separa_por_etapa_e_ignora_o_resto(ana: TestClient, sessao: Session) -> None:
    _triado(sessao, ana, "av/2026", "avaliando", encerramento="2026-12-05T10:00:00")
    _triado(sessao, ana, "pa2/2026", "participar", encerramento="2026-12-09T10:00:00")
    _triado(sessao, ana, "pa1/2026", "participar", encerramento="2026-12-03T10:00:00")
    _triado(sessao, ana, "nv/2026", "nao_vamos")
    registrar(sessao, [_registro("sem/2026", "Conserto de vazamento")])

    quadro = _quadro(ana)

    assert {chave: [e["id_publico"] for e in editais] for chave, editais in quadro.items()} == {
        "avaliando": ["pncp~av/2026"],
        "participar": ["pncp~pa1/2026", "pncp~pa2/2026"],
        "proposta_enviada": [],
        "resultado": [],
    }


def test_encerrado_continua_no_quadro_nas_etapas_depois_da_proposta(
    ana: TestClient, sessao: Session
) -> None:
    ontem = "2026-11-25T10:00:00"
    proposta = _triado(sessao, ana, "pe/2026", "participar", encerramento=ontem)
    resultado = _triado(sessao, ana, "re/2026", "participar", encerramento="2026-09-01T10:00:00")
    avaliando = _triado(sessao, ana, "av/2026", "avaliando", encerramento=ontem)
    assert _etapa(ana, {"etapa": "proposta_enviada"}, proposta).status_code == 200
    assert (
        _etapa(ana, {"etapa": "resultado", "resultado": "vencemos"}, resultado).status_code == 200
    )

    assert _onde(ana, proposta) == ["proposta_enviada"]
    assert _onde(ana, resultado) == ["resultado"]
    # Avaliando que encerrou sai do quadro (como sai do painel).
    assert _onde(ana, avaliando) == []
    # A lista e o painel continuam só com os abertos.
    assert ana.get("/api/editais").json()["editais"] == []


def test_vamos_participar_encerrado_fica_uma_semana_para_registrar_a_proposta(
    ana: TestClient, sessao: Session
) -> None:
    ontem = _triado(sessao, ana, "on/2026", "participar", encerramento="2026-11-25T10:00:00")
    antigo = _triado(sessao, ana, "an/2026", "participar", encerramento="2026-11-18T10:00:00")

    assert _onde(ana, ontem) == ["participar"]
    assert _onde(ana, antigo) == []
    # Mesmo fora do quadro, a etapa pode ser registrada, e o edital volta a aparecer.
    assert _etapa(ana, {"etapa": "proposta_enviada"}, antigo).status_code == 200
    assert _onde(ana, antigo) == ["proposta_enviada"]


@pytest.mark.usefixtures("_alvo")
def test_resultado_sai_do_quadro_depois_de_90_dias(ana: TestClient, relogio: _Relogio) -> None:
    _etapa(ana, {"etapa": "resultado", "resultado": "perdemos", "motivo": "preco"})

    relogio.agora = AGORA + timedelta(days=89)
    assert _onde(ana) == ["resultado"]
    relogio.agora = AGORA + timedelta(days=100)
    # Fora de Resultado e sem voltar para "Vamos participar".
    assert _onde(ana) == []
    # O registro não se perde: o detalhe continua mostrando.
    assert ana.get(f"/api/editais/{ID_PUB}").json()["acompanhamento"]["resultado"] == "perdemos"


def test_proposta_enviada_antiga_sem_resultado_continua_no_quadro(
    ana: TestClient, sessao: Session, relogio: _Relogio
) -> None:
    id_publico = _triado(sessao, ana, "pe/2026", "participar")
    _etapa(ana, {"etapa": "proposta_enviada"}, id_publico)

    relogio.agora = AGORA + timedelta(days=200)

    assert _onde(ana, id_publico) == ["proposta_enviada"]


def test_resultados_do_mais_recente_para_o_mais_antigo(
    ana: TestClient, sessao: Session, relogio: _Relogio
) -> None:
    primeiro = _triado(sessao, ana, "r1/2026", "participar", encerramento="2026-12-01T10:00:00")
    segundo = _triado(sessao, ana, "r2/2026", "participar", encerramento="2026-12-20T10:00:00")
    _etapa(ana, {"etapa": "resultado", "resultado": "vencemos"}, segundo)
    relogio.agora = AGORA + timedelta(hours=1)
    _etapa(ana, {"etapa": "resultado", "resultado": "vencemos"}, primeiro)

    assert [e["id_publico"] for e in _quadro(ana)["resultado"]] == [primeiro, segundo]


@pytest.mark.parametrize(
    "corpo",
    [{"etapa": "proposta_enviada"}, {"etapa": "resultado", "resultado": "vencemos"}],
    ids=["proposta_enviada", "resultado"],
)
def test_edital_com_etapa_fora_das_ufs_do_filtro_continua_no_quadro(
    ana: TestClient, sessao: Session, corpo: dict[str, Any]
) -> None:
    """A triagem dele fica presa pelo 409 enquanto houver etapa: se sumisse do quadro, não
    haveria onde desfazê-la. O filtro dos testes só tem SP e PR."""
    id_publico = _triado(sessao, ana, "do-rio/2026", "participar", uf="RJ")
    assert _onde(ana, id_publico) == []  # só com a triagem, a UF de fora não entra

    assert _etapa(ana, corpo, id_publico).status_code == 200

    assert _onde(ana, id_publico) == [corpo["etapa"]]


def test_resultado_antigo_fora_das_ufs_tambem_sai_depois_de_90_dias(
    ana: TestClient, sessao: Session, relogio: _Relogio
) -> None:
    id_publico = _triado(sessao, ana, "do-rio/2026", "participar", uf="RJ")
    assert (
        _etapa(ana, {"etapa": "resultado", "resultado": "vencemos"}, id_publico).status_code == 200
    )

    relogio.agora = AGORA + timedelta(days=91)

    assert _onde(ana, id_publico) == []


@pytest.mark.usefixtures("_alvo")
def test_resumo_diz_a_etapa_na_lista_no_painel_e_no_quadro(
    ana: TestClient, sessao: Session
) -> None:
    def na_lista() -> Any:
        [edital] = ana.get("/api/editais").json()["editais"]
        return edital["etapa"]

    def no_painel() -> list[Any]:
        secoes = ana.get("/api/painel").json()["secoes"]
        return [e["etapa"] for s in secoes for e in s["editais"] if e["id_publico"] == ID_PUB]

    assert na_lista() is None
    assert no_painel() == [None]
    assert _quadro(ana)["participar"][0]["etapa"] is None
    assert ana.get(f"/api/editais/{ID_PUB}").json()["etapa"] is None

    assert _etapa(ana, {"etapa": "proposta_enviada"}).status_code == 200

    assert na_lista() == "proposta_enviada"
    assert no_painel() == ["proposta_enviada"]
    assert _quadro(ana)["proposta_enviada"][0]["etapa"] == "proposta_enviada"
    assert ana.get(f"/api/editais/{ID_PUB}").json()["etapa"] == "proposta_enviada"

    assert _etapa(ana, {"etapa": "resultado", "resultado": "perdemos"}).status_code == 200

    assert na_lista() == "resultado"
    assert _quadro(ana)["resultado"][0]["etapa"] == "resultado"

    assert ana.delete(f"/api/acompanhamento/{ID_PUB}").status_code == 204

    assert na_lista() is None


@pytest.mark.usefixtures("_alvo")
def test_cartao_traz_checklist_e_selo_de_alterado(ana: TestClient, sessao: Session) -> None:
    [cartao] = _quadro(ana)["participar"]
    assert (cartao["checklist_feitos"], cartao["checklist_total"], cartao["alterado"]) == (
        0,
        0,
        False,
    )

    for item, feito in (("Garantia", True), ("Atestado", False), ("Certidões", True)):
        ana.put(f"/api/checklist/{ID_PUB}", json={"item": item, "feito": feito})
    sessao.execute(
        text("UPDATE edital SET mudou_em = :quando"), {"quando": AGORA - timedelta(days=6)}
    )

    [cartao] = _quadro(ana)["participar"]
    assert (cartao["checklist_feitos"], cartao["checklist_total"], cartao["alterado"]) == (
        2,
        3,
        True,
    )

    sessao.execute(
        text("UPDATE edital SET mudou_em = :quando"), {"quando": AGORA - timedelta(days=8)}
    )
    assert _quadro(ana)["participar"][0]["alterado"] is False


def test_semana_traz_os_prazos_dos_proximos_sete_dias(ana: TestClient, sessao: Session) -> None:
    perto = _triado(sessao, ana, "perto/2026", "avaliando", encerramento="2026-11-30T10:00:00")
    limite = _triado(sessao, ana, "limite/2026", "participar", encerramento="2026-12-03T23:59:00")
    _triado(sessao, ana, "longe/2026", "participar", encerramento="2026-12-04T00:00:00")
    _triado(sessao, ana, "nv/2026", "nao_vamos", encerramento="2026-11-30T10:00:00")
    registrar(sessao, [_registro("sem/2026", "Vazamento", encerramento="2026-11-30T10:00:00")])
    # Proposta enviada: a sessão e a visita lidas no edital continuam valendo.
    enviada = _triado(sessao, ana, "env/2026", "participar", encerramento="2026-12-20T10:00:00")
    _etapa(ana, {"etapa": "proposta_enviada"}, enviada)
    _gravar_analise(sessao, "env/2026")
    sessao.execute(
        text(
            "UPDATE analise_edital SET exigencias = CAST(:e AS jsonb) "
            "WHERE id_na_fonte = 'env/2026'"
        ),
        {
            "e": '{"prazos_processo": ['
            '{"tipo": "visita_tecnica", "data": "2026-11-27", "data_fim": "2026-11-28"}, '
            '{"tipo": "sessao", "data": "2026-12-01", "hora": "14:00"}, '
            '{"tipo": "impugnacao", "data": "2026-11-20"}, '
            '{"tipo": "esclarecimento", "data": "2026-12-10"}]}'
        },
    )
    # Resultado registrado: o prazo não volta para a semana.
    fechado = _triado(sessao, ana, "fim/2026", "participar", encerramento="2026-11-29T10:00:00")
    _etapa(ana, {"etapa": "resultado", "resultado": "vencemos"}, fechado)

    semana = ana.get("/api/acompanhamento").json()["semana"]

    assert [(p["id_publico"], p["tipo"], p["quando"]) for p in semana] == [
        (enviada, "visita_tecnica", "2026-11-27"),
        (perto, "encerramento", "2026-11-30T10:00:00"),
        (enviada, "sessao", "2026-12-01T14:00:00"),
        (limite, "encerramento", "2026-12-03T23:59:00"),
    ]
    visita, encerramento, sessao_publica, _ = semana
    assert visita == {
        "id_publico": enviada,
        "objeto": "Conserto de vazamento",
        "orgao_nome": visita["orgao_nome"],
        "tipo": "visita_tecnica",
        "quando": "2026-11-27",
        "ate": "2026-11-28",
        "dia_inteiro": True,
        "a_conferir": True,
    }
    assert (encerramento["dia_inteiro"], encerramento["a_conferir"], encerramento["ate"]) == (
        False,
        False,
        None,
    )
    assert (sessao_publica["dia_inteiro"], sessao_publica["a_conferir"]) == (False, True)


def test_quadro_vazio(ana: TestClient) -> None:
    corpo = ana.get("/api/acompanhamento").json()

    assert corpo == {"etapas": [{"chave": chave, "editais": []} for chave in ETAPAS], "semana": []}


# ---------- checklist ----------


@pytest.mark.usefixtures("_alvo")
def test_checklist_vazio_sem_analise(ana: TestClient) -> None:
    r = ana.get(f"/api/checklist/{ID_PUB}")

    assert (r.status_code, r.json()) == (200, {"itens": [], "sugestoes": []})


@pytest.mark.usefixtures("_alvo")
def test_checklist_marca_devolve_e_tira_das_sugestoes(ana: TestClient, sessao: Session) -> None:
    _gravar_analise(sessao, ALVO)
    [sugestao] = ana.get(f"/api/checklist/{ID_PUB}").json()["sugestoes"]
    assert sugestao == {
        "campo": "capital_social_minimo",
        "exigido": "R$ 250.000,00",
        "texto": "Capital social mínimo: R$ 250.000,00",
    }

    r = ana.put(f"/api/checklist/{ID_PUB}", json={"item": f" {sugestao['texto']} ", "feito": True})

    assert r.status_code == 200
    assert r.json() == {
        "item": "Capital social mínimo: R$ 250.000,00",
        "feito": True,
        "por": "ana",
        "em": AGORA.isoformat(),
    }
    assert ana.get(f"/api/checklist/{ID_PUB}").json() == {"itens": [r.json()], "sugestoes": []}
    gravado = sessao.get(ChecklistItem, ("pncp", ALVO, "Capital social mínimo: R$ 250.000,00"))
    assert gravado is not None and gravado.alterado_por == "ana@exemplo.com"


@pytest.mark.usefixtures("_alvo")
def test_checklist_mantem_a_ordem_de_criacao_e_vale_a_ultima_marca(
    ana: TestClient, bia: TestClient, relogio: _Relogio
) -> None:
    ana.put(f"/api/checklist/{ID_PUB}", json={"item": "Garantia", "feito": False})
    relogio.agora = AGORA + timedelta(minutes=1)
    ana.put(f"/api/checklist/{ID_PUB}", json={"item": "Atestado", "feito": False})
    relogio.agora = AGORA + timedelta(minutes=2)
    primeira = bia.put(f"/api/checklist/{ID_PUB}", json={"item": "Garantia", "feito": True})
    segunda = ana.put(f"/api/checklist/{ID_PUB}", json={"item": "Garantia", "feito": True})

    assert (primeira.status_code, segunda.status_code) == (200, 200)
    itens = ana.get(f"/api/checklist/{ID_PUB}").json()["itens"]
    assert [(i["item"], i["feito"], i["por"]) for i in itens] == [
        ("Garantia", True, "ana"),
        ("Atestado", False, "ana"),
    ]


@pytest.mark.usefixtures("_alvo")
@pytest.mark.parametrize(
    ("corpo", "trecho"),
    [
        ({"item": "x" * 121, "feito": False}, "item acima de 120 caracteres"),
        ({"item": "   ", "feito": False}, "item vazio"),
        ({"item": "Garantia"}, ""),
        ({"feito": True}, ""),
    ],
)
def test_checklist_item_invalido_422(
    ana: TestClient, sessao: Session, corpo: dict[str, Any], trecho: str
) -> None:
    r = ana.put(f"/api/checklist/{ID_PUB}", json=corpo)

    assert r.status_code == 422
    assert trecho in r.text
    assert sessao.scalar(select(func.count()).select_from(ChecklistItem)) == 0


@pytest.mark.usefixtures("_alvo")
def test_checklist_aceita_item_de_120_caracteres(ana: TestClient) -> None:
    r = ana.put(f"/api/checklist/{ID_PUB}", json={"item": "x" * 120, "feito": False})

    assert r.status_code == 200


@pytest.mark.usefixtures("_alvo")
def test_checklist_tem_teto_de_itens(ana: TestClient, sessao: Session) -> None:
    sessao.execute(
        text(
            "INSERT INTO checklist_item (fonte, id_na_fonte, item, feito, criado_em, "
            "alterado_por, alterado_em) "
            "SELECT 'pncp', :id, 'item ' || n, false, now(), 'local', now() "
            "FROM generate_series(1, 100) AS n"
        ),
        {"id": ALVO},
    )

    novo = ana.put(f"/api/checklist/{ID_PUB}", json={"item": "mais um", "feito": False})
    existente = ana.put(f"/api/checklist/{ID_PUB}", json={"item": "item 7", "feito": True})

    assert novo.status_code == 409
    assert "100 itens" in novo.json()["detail"]
    assert existente.status_code == 200


@pytest.mark.usefixtures("_alvo")
def test_checklist_delete(ana: TestClient, sessao: Session) -> None:
    ana.put(f"/api/checklist/{ID_PUB}", json={"item": "Garantia", "feito": True})

    inexistente = ana.delete(f"/api/checklist/{ID_PUB}", params={"item": "Nunca existiu"})
    assert (inexistente.status_code, inexistente.content) == (204, b"")
    assert sessao.scalar(select(func.count()).select_from(ChecklistItem)) == 1

    assert ana.delete(f"/api/checklist/{ID_PUB}", params={"item": "Garantia"}).status_code == 204
    assert ana.get(f"/api/checklist/{ID_PUB}").json()["itens"] == []
    assert ana.delete(f"/api/checklist/{ID_PUB}").status_code == 422


def test_checklist_de_edital_inexistente_404(ana: TestClient) -> None:
    id_publico = "pncp~nao/existe"
    chamadas = [
        ana.get(f"/api/checklist/{id_publico}"),
        ana.put(f"/api/checklist/{id_publico}", json={"item": "Garantia", "feito": False}),
        ana.delete(f"/api/checklist/{id_publico}", params={"item": "Garantia"}),
    ]

    assert [r.status_code for r in chamadas] == [404] * 3


@pytest.mark.usefixtures("_alvo")
def test_sugestoes_sem_repetir_sem_vazio_e_no_maximo_vinte(
    ana: TestClient, sessao: Session
) -> None:
    _gravar_analise(sessao, ALVO)
    itens = [
        {"campo": "atestados", "exigido": "Rede de  água, 500 m"},
        {"campo": "atestados", "exigido": "  Rede de água, 500 m "},
        {"campo": "atestados", "exigido": "Ligação predial, 100 un"},
        {"campo": "consorcio", "exigido": ""},
        {"campo": "visita_tecnica"},
        {"campo": "documentos", "exigido": "y" * 130},
        {"campo": "indice_lg", "exigido": "≥ 1,00"},
        {"campo": "indice_xy", "exigido": "≥ 2,00"},
        {"campo": "campo_novo", "exigido": "sim"},
        {"exigido": "sem campo"},
        *({"campo": "atestados", "exigido": f"Exigência {n:02d}"} for n in range(30)),
    ]
    sessao.execute(
        text("UPDATE analise_edital SET comparacao = CAST(:c AS jsonb)"),
        {"c": json.dumps({"veredito": "apto", "itens": itens})},
    )
    ja_na_lista = "Atestado técnico: Exigência 00"
    ana.put(f"/api/checklist/{ID_PUB}", json={"item": ja_na_lista, "feito": False})

    sugestoes = ana.get(f"/api/checklist/{ID_PUB}").json()["sugestoes"]

    assert len(sugestoes) == 20
    assert all(len(s["texto"]) <= 120 for s in sugestoes)
    assert sugestoes[0] == {
        "campo": "atestados",
        "exigido": "Rede de água, 500 m",
        "texto": "Atestado técnico: Rede de água, 500 m",
    }
    longo = "Documentos de habilitação: " + "y" * 130
    assert [s["texto"] for s in sugestoes[1:8]] == [
        "Atestado técnico: Ligação predial, 100 un",
        longo[:119] + "…",
        "Liquidez geral (LG): ≥ 1,00",
        "Índice XY: ≥ 2,00",
        "Campo novo: sim",
        "sem campo",
        "Atestado técnico: Exigência 01",
    ]
    # O exigido vem inteiro (só o texto do item é cortado), e o campo ausente vem vazio.
    assert sugestoes[2]["exigido"] == "y" * 130
    assert sugestoes[6]["campo"] == ""
