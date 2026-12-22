"""Perfil da empresa pela API: leitura, gravação com histórico, editores e pendências."""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from test_acompanhamento import _cliente, _Relogio
from test_api import (
    AGORA,
    RAIZ,
    _registro,
    _SessaoEmprestada,
    config_filtro,  # noqa: F401 (fixture)
)

from radar.analise import (
    MARCA_PERFIL_NAO_LISTA,
    MOTIVO_SEM_DADO_NO_PERFIL,
    PERFIL_SEM_ATESTADO_QUE_CASE,
    AnaliseEdital,
    DadosPerfil,
    PerfilEmpresa,
    PerfilEmpresaHistorico,
    carregar_config_ia,
    ler_perfil_gravado,
    marcar_recomparado,
    perfil_vigente,
)
from radar.api.app import criar_app
from radar.api.identidade import Identidade
from radar.editais import registrar

MODELO = carregar_config_ia(RAIZ / "config" / "ia.toml").modelo_padrao
ANA = Identidade("sub-ana", "ana@exemplo.com")
BIA = Identidade("sub-bia", "bia@exemplo.com")
DADOS: dict[str, Any] = {
    "porte": "epp",
    "capital_social": "800000",
    "garantia_maxima_percentual": "5",
    "faz_visita_tecnica": True,
    "depende_de_consorcio": False,
    "documentos": ["certidao_federal", "certidao_fgts"],
    "atestados": [
        {
            "descricao": "Pesquisa de vazamentos sigilosa",
            "termos": ["vazamento"],
            "quantidade": "1500",
            "unidade": "km",
        }
    ],
}


class _RelogioQueAnda(_Relogio):
    """Um segundo a cada leitura: duas gravações não caem no mesmo instante."""

    def __call__(self) -> datetime:
        agora = self.agora
        self.agora += timedelta(seconds=1)
        return agora


@pytest.fixture
def relogio() -> _Relogio:
    return _RelogioQueAnda()


@pytest.fixture
def _sem_editores(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RADAR_EDITORES_PERFIL", raising=False)


@pytest.fixture
def ana(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
    relogio: _Relogio,
    _sem_editores: None,
) -> TestClient:
    return _cliente(sessao, config_filtro, relogio, ANA)


@pytest.fixture
def bia(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
    relogio: _Relogio,
    _sem_editores: None,
) -> TestClient:
    return _cliente(sessao, config_filtro, relogio, BIA)


@pytest.fixture
def anonimo(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
    relogio: _Relogio,
    _sem_editores: None,
) -> TestClient:
    return _cliente(sessao, config_filtro, relogio, None)


def _gravar(cliente: TestClient, **mudancas: Any) -> Any:
    # `json.dumps` escapa o substituto solto (`\\ud800`), como um cliente qualquer mandaria; o
    # `json=` do cliente de teste tentaria codificá-lo em UTF-8 e falharia antes de pedir.
    return cliente.put(
        "/api/perfil",
        content=json.dumps({"dados": {**DADOS, **mudancas}}),
        headers={"content-type": "application/json"},
    )


def _ler(cliente: TestClient) -> dict[str, Any]:
    resposta = cliente.get("/api/perfil")
    assert resposta.status_code == 200, resposta.text
    corpo: dict[str, Any] = resposta.json()
    return corpo


# ---------- leitura e gravação ----------


def test_perfil_vazio_devolve_dados_nulo(ana: TestClient) -> None:
    assert _ler(ana) == {
        "dados": None,
        "alterado_por": None,
        "alterado_em": None,
        "recalculo_pendente": False,
        "pode_editar": True,
    }
    assert ana.get("/api/perfil/historico").json() == []


def test_put_valido_grava_e_pede_recalculo(ana: TestClient, sessao: Session) -> None:
    resposta = _gravar(ana)

    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert corpo["alterado_por"] == "ana"
    assert corpo["alterado_em"] == AGORA.isoformat()
    assert corpo["recalculo_pendente"] is True
    assert corpo["pode_editar"] is True
    dados = corpo["dados"]
    assert dados["capital_social"] == "800000"
    assert dados["atestados"][0]["descricao"] == "Pesquisa de vazamentos sigilosa"
    # Os campos que não vieram saem com o padrão: o front recebe o perfil inteiro.
    assert dados["patrimonio_liquido"] is None
    assert dados["indices_contabeis"] == {"lg": None, "lc": None, "sg": None, "eg": None}
    assert "exemplo" not in dados
    assert _ler(ana) == corpo
    # Primeira gravação: nada no histórico.
    assert sessao.scalar(select(func.count()).select_from(PerfilEmpresaHistorico)) == 0
    linha = sessao.scalars(select(PerfilEmpresa)).one()
    assert (linha.alterado_por, linha.alterado_por_sub) == ("ana@exemplo.com", "sub-ana")
    assert linha.recomparado_em is None


def test_segunda_gravacao_poe_a_anterior_no_historico(
    ana: TestClient, bia: TestClient, sessao: Session
) -> None:
    assert _gravar(ana).status_code == 200
    assert _gravar(bia, capital_social="900000").status_code == 200

    [anterior] = sessao.scalars(select(PerfilEmpresaHistorico)).all()
    assert anterior.dados["capital_social"] == "800000"
    assert (anterior.alterado_por, anterior.alterado_por_sub) == ("ana@exemplo.com", "sub-ana")
    assert anterior.alterado_em == AGORA
    atual = _ler(ana)
    assert (atual["alterado_por"], atual["dados"]["capital_social"]) == ("bia", "900000")
    assert sessao.scalar(select(func.count()).select_from(PerfilEmpresa)) == 1


def test_historico_diz_so_quem_e_quando_do_mais_novo_para_o_mais_velho(
    ana: TestClient, bia: TestClient
) -> None:
    assert _gravar(ana).status_code == 200
    assert _gravar(bia, capital_social="900000").status_code == 200
    assert _gravar(ana, capital_social="950000").status_code == 200

    historico = ana.get("/api/perfil/historico").json()

    assert historico == [
        {"por": "ana", "em": (AGORA + timedelta(seconds=2)).isoformat()},
        {"por": "bia", "em": (AGORA + timedelta(seconds=1)).isoformat()},
        {"por": "ana", "em": AGORA.isoformat()},
    ]


def test_historico_devolve_so_as_20_mais_recentes(ana: TestClient) -> None:
    for i in range(23):
        assert _gravar(ana, capital_social=str(1000 + i)).status_code == 200

    historico = ana.get("/api/perfil/historico").json()

    assert len(historico) == 20
    assert historico[0]["em"] == (AGORA + timedelta(seconds=22)).isoformat()
    assert historico[-1]["em"] == (AGORA + timedelta(seconds=3)).isoformat()


def test_gravar_o_mesmo_perfil_nao_muda_nada(
    ana: TestClient, bia: TestClient, sessao: Session
) -> None:
    primeira = _gravar(ana).json()
    marcar_recomparado(sessao, AGORA, AGORA + timedelta(minutes=5))

    repetida = _gravar(bia)

    assert repetida.status_code == 200
    assert repetida.json() == {**primeira, "recalculo_pendente": False}
    assert sessao.scalar(select(func.count()).select_from(PerfilEmpresaHistorico)) == 0


def test_exemplo_no_corpo_e_ignorado(ana: TestClient, sessao: Session) -> None:
    resposta = _gravar(ana, exemplo=True)

    assert resposta.status_code == 200
    assert "exemplo" not in resposta.json()["dados"]
    assert sessao.scalars(select(PerfilEmpresa)).one().dados["exemplo"] is False
    assert perfil_vigente(sessao, "/nao/existe/perfil.toml").exemplo is False


def test_o_perfil_gravado_e_o_que_as_tarefas_usam(ana: TestClient, sessao: Session) -> None:
    assert _gravar(ana, uf_sede="PR").status_code == 200

    # A origem configurada nem é lida: o banco tem precedência.
    perfil = perfil_vigente(sessao, "/nao/existe/perfil.toml")

    assert (perfil.uf_sede, perfil.capital_social, perfil.exemplo) == ("PR", 800000, False)
    assert perfil.atestados[0].termos == ["vazamento"]


def test_recalculo_deixa_de_estar_pendente_depois_da_recomparacao(
    ana: TestClient, sessao: Session
) -> None:
    assert _gravar(ana).json()["recalculo_pendente"] is True
    gravado = ler_perfil_gravado(sessao)
    assert gravado is not None

    assert marcar_recomparado(sessao, gravado.alterado_em, AGORA + timedelta(minutes=5))

    assert _ler(ana)["recalculo_pendente"] is False
    assert _gravar(ana, capital_social="1").json()["recalculo_pendente"] is True


def test_recomparacao_de_versao_antiga_nao_apaga_a_pendencia(
    ana: TestClient, sessao: Session
) -> None:
    assert _gravar(ana).status_code == 200
    vista = ler_perfil_gravado(sessao)
    assert vista is not None
    # Alguém salva de novo enquanto a tarefa recompara com a versão anterior.
    assert _gravar(ana, capital_social="1").status_code == 200

    assert not marcar_recomparado(sessao, vista.alterado_em, AGORA + timedelta(minutes=5))

    assert _ler(ana)["recalculo_pendente"] is True


# ---------- validação: 422 em português com o campo ----------


@pytest.mark.parametrize(
    ("mudanca", "detalhe"),
    [
        ({"capital_social": "-1"}, "capital_social: tem de ser maior ou igual a 0"),
        ({"capital_social": "muito"}, "capital_social: número inválido"),
        (
            {"atestados": [{"termos": ["vazamento"], "quantidade": "1", "unidade": "km"}]},
            "atestados.0.descricao: campo obrigatório",
        ),
        (
            {
                "atestados": [
                    {"descricao": " ", "termos": ["vazamento"], "quantidade": "1", "unidade": "km"}
                ]
            },
            "atestados.0.descricao: diga qual é o serviço do atestado",
        ),
        ({"porte": "grande"}, "porte: valor fora da lista (me, epp, demais)"),
        ({"uf_sede": "sp"}, "uf_sede: formato inválido"),
        ({"faz_visita_tecnica": "talvez"}, "faz_visita_tecnica: use verdadeiro ou falso"),
        (
            {"subcontratacao_percentual": "101"},
            "subcontratacao_percentual: tem de ser menor ou igual a 100",
        ),
        (
            {"documentos": ["alvara_inventado"]},
            "documentos: documentos desconhecidos no perfil: alvara_inventado",
        ),
        ({"documentos": "certidao_federal"}, "documentos: lista inválida"),
        (
            {"aderencia": {"bases": [{"nome": "Sede"}]}},
            "aderencia.bases.0: base Sede: informe municipio e uf, ou lat e lon",
        ),
        (
            {"documentos": ["certidao\u0000federal"]},
            "documentos.0: o texto tem caractere inválido",
        ),
        (
            {
                "atestados": [
                    {"descricao": "a\ud800b", "termos": ["x"], "quantidade": "1", "unidade": "km"}
                ]
            },
            "atestados.0.descricao: o texto tem caractere inválido",
        ),
    ],
)
def test_campo_invalido_da_422_dizendo_o_campo(
    ana: TestClient, sessao: Session, mudanca: dict[str, Any], detalhe: str
) -> None:
    resposta = _gravar(ana, **mudanca)

    assert resposta.status_code == 422, resposta.text
    assert resposta.json() == {"detail": detalhe}
    assert sessao.scalar(select(func.count()).select_from(PerfilEmpresa)) == 0


@pytest.mark.parametrize(
    ("corpo", "detalhe"),
    [
        ({}, "dados: campo obrigatório"),
        ({"dados": None}, "dados: formato inválido"),
        ({"dados": []}, "dados: formato inválido"),
        ({"dados": {}}, "porte: campo obrigatório"),
    ],
)
def test_corpo_malformado_da_422(ana: TestClient, corpo: dict[str, Any], detalhe: str) -> None:
    resposta = ana.put("/api/perfil", json=corpo)

    assert resposta.status_code == 422, resposta.text
    assert resposta.json() == {"detail": detalhe}


def test_json_quebrado_da_422(ana: TestClient) -> None:
    resposta = ana.put(
        "/api/perfil", content=b'{"dados": {', headers={"content-type": "application/json"}
    )

    assert resposta.status_code == 422
    assert resposta.json() == {"detail": "o corpo não é um JSON válido"}


def test_422_das_outras_rotas_continua_como_era(ana: TestClient) -> None:
    resposta = ana.put("/api/preferencias", json={"prioridade": ["peso"]})

    assert resposta.status_code == 422
    assert isinstance(resposta.json()["detail"], list)


# ---------- quem edita ----------


def _com_editores(
    sessao: Session, config: Path, monkeypatch: pytest.MonkeyPatch, identidade: Identidade
) -> TestClient:
    monkeypatch.setenv("RADAR_EDITORES_PERFIL", " Ana@Exemplo.com , outra@exemplo.com")
    return _cliente(sessao, config, _RelogioQueAnda(), identidade)


def test_com_editores_definidos_outro_email_le_mas_nao_grava(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ana = _com_editores(sessao, config_filtro, monkeypatch, ANA)
    bia = _com_editores(sessao, config_filtro, monkeypatch, BIA)
    assert _gravar(ana).status_code == 200

    recusada = _gravar(bia, capital_social="1")

    assert recusada.status_code == 403
    assert recusada.json() == {"detail": "você não tem permissão para editar o perfil da empresa"}
    lido = _ler(bia)
    assert lido["pode_editar"] is False
    assert lido["dados"]["capital_social"] == "800000"
    assert _ler(ana)["pode_editar"] is True
    # Quem não edita continua lendo o histórico e as pendências.
    assert bia.get("/api/perfil/historico").status_code == 200
    assert bia.get("/api/perfil/pendencias").status_code == 200


def test_sem_permissao_o_403_vem_antes_da_validacao(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bia = _com_editores(sessao, config_filtro, monkeypatch, BIA)

    assert _gravar(bia, capital_social="-1").status_code == 403


def test_editor_com_email_em_outra_caixa_grava(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ana = _com_editores(sessao, config_filtro, monkeypatch, Identidade("s", "ANA@exemplo.com"))

    assert _gravar(ana).status_code == 200


def test_sem_identidade_401_em_todas_as_rotas_do_perfil(anonimo: TestClient) -> None:
    assert anonimo.get("/api/perfil").status_code == 401
    assert anonimo.put("/api/perfil", json={"dados": DADOS}).status_code == 401
    assert anonimo.get("/api/perfil/historico").status_code == 401
    assert anonimo.get("/api/perfil/pendencias").status_code == 401


# ---------- log ----------


def test_log_leva_o_sub_e_os_nomes_dos_campos_nunca_os_valores(
    ana: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="radar"):
        assert _gravar(ana).status_code == 200
        assert _gravar(ana, capital_social="912345", uf_sede="PR").status_code == 200
        assert _gravar(ana, capital_social="-77").status_code == 422

    eventos = [r for r in caplog.records if r.getMessage() == "perfil_alterado"]
    assert [r.__dict__["sub"] for r in eventos] == ["sub-ana", "sub-ana"]
    # Na primeira gravação, tudo o que veio preenchido; depois, só o que mudou.
    assert set(DADOS) <= set(eventos[0].__dict__["campos"]) <= set(DadosPerfil.model_fields)
    assert eventos[1].__dict__["campos"] == ["capital_social", "uf_sede"]
    assert caplog.records
    for registro in caplog.records:
        campos = " ".join(str(v) for v in registro.__dict__.values())
        for valor in ("800000", "912345", "-77", "sigilosa", "ana@exemplo.com", "certidao_fgts"):
            assert valor not in campos, (registro.getMessage(), valor)


# ---------- pendências ----------


SEM_DADO = "o perfil não informa"


def _analise(
    sessao: Session,
    id_na_fonte: str,
    itens: list[tuple[str, str]],
    motivo: str = SEM_DADO,
    perfil: str = "não informado",
    criada_em: datetime = datetime(2026, 11, 27, 12, tzinfo=UTC),
    versao: str = "abc123def456",
    modelo: str = MODELO,
) -> None:
    sessao.add(
        AnaliseEdital(
            fonte="pncp",
            id_na_fonte=id_na_fonte,
            modelo=modelo,
            versao_prompt=versao,
            hash_documentos="h",
            veredito="verificar",
            incompleta=False,
            exigencias={},
            comparacao={
                "veredito": "verificar",
                "itens": [
                    {"campo": c, "situacao": s, "motivo": motivo, "perfil": perfil}
                    for c, s in itens
                ],
            },
            trechos=0,
            trechos_invalidos=0,
            achados_descartados=0,
            truncado=False,
            tokens_entrada=1,
            tokens_saida=1,
            custo_usd=0,
            criada_em=criada_em,
        )
    )
    sessao.flush()


def test_pendencias_contam_os_abertos_por_campo_e_ignoram_os_encerrados(
    ana: TestClient, sessao: Session
) -> None:
    registrar(
        sessao,
        [
            _registro("a/2026", "Conserto de vazamento"),
            _registro("b/2026", "Conserto de vazamento"),
            _registro("c/2026", "Conserto de vazamento"),
            _registro("velho/2026", "Conserto de vazamento", encerramento="2026-10-01T10:00:00"),
        ],
    )
    # Dois atestados em verificar no mesmo edital contam um edital.
    _analise(sessao, "a/2026", [("atestados", "verificar"), ("atestados", "verificar")])
    _analise(sessao, "b/2026", [("atestados", "verificar"), ("indice_lg", "verificar")])
    _analise(sessao, "c/2026", [("atestados", "atende"), ("indice_xy", "verificar")])
    _analise(sessao, "velho/2026", [("visita_tecnica", "verificar"), ("atestados", "verificar")])

    resposta = ana.get("/api/perfil/pendencias")

    assert resposta.status_code == 200, resposta.text
    # Sem perfil no banco as pendências já funcionam: vêm das análises.
    assert resposta.json() == [
        {"campo": "atestados", "rotulo": "Atestado técnico", "editais": 2},
        {"campo": "indice_lg", "rotulo": "Liquidez geral (LG)", "editais": 1},
        {"campo": "indice_xy", "rotulo": "Índice XY", "editais": 1},
    ]


def test_pendencias_olham_so_a_analise_mais_nova_do_modelo_padrao(
    ana: TestClient, sessao: Session
) -> None:
    registrar(sessao, [_registro("a/2026", "Conserto de vazamento")])
    velha = datetime(2026, 11, 20, 12, tzinfo=UTC)
    _analise(sessao, "a/2026", [("consorcio", "verificar")], criada_em=velha, versao="velha0000000")
    _analise(sessao, "a/2026", [("garantia_proposta_percentual", "verificar")])
    _analise(
        sessao,
        "a/2026",
        [("me_epp", "verificar")],
        criada_em=datetime(2026, 11, 28, 12, tzinfo=UTC),
        modelo="outro-modelo",
    )

    assert ana.get("/api/perfil/pendencias").json() == [
        {"campo": "garantia_proposta_percentual", "rotulo": "Garantia da proposta", "editais": 1}
    ]


def test_pendencias_ignoram_o_nao_vamos_e_item_malformado(ana: TestClient, sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("a/2026", "Conserto de vazamento"),
            _registro("fora/2026", "Conserto de vazamento"),
        ],
    )
    _analise(sessao, "a/2026", [("consorcio", "verificar"), ("", "verificar")])
    malformados = [
        {"campo": "consorcio", "situacao": "verificar", "motivo": SEM_DADO},
        7,
        {"campo": "me_epp", "situacao": "verificar", "motivo": 5},
        {"campo": "visita_tecnica", "situacao": "verificar"},
        {"campo": 3, "situacao": "verificar", "motivo": SEM_DADO},
        {"situacao": "verificar", "motivo": SEM_DADO},
    ]
    sessao.execute(
        text(
            "UPDATE analise_edital SET comparacao = jsonb_build_object('itens', CAST(:i AS jsonb))"
        ),
        {"i": json.dumps(malformados)},
    )
    _analise(sessao, "fora/2026", [("me_epp", "verificar")])
    assert ana.put("/api/triagem/pncp~fora/2026", json={"estado": "nao_vamos"}).status_code == 200

    assert ana.get("/api/perfil/pendencias").json() == [
        {"campo": "consorcio", "rotulo": "Consórcio", "editais": 1}
    ]


def test_pendencias_contam_so_o_que_o_perfil_nao_informa(ana: TestClient, sessao: Session) -> None:
    registrar(
        sessao,
        [
            _registro("a/2026", "Conserto de vazamento"),
            _registro("b/2026", "Conserto de vazamento"),
            _registro("c/2026", "Conserto de vazamento"),
            _registro("d/2026", "Conserto de vazamento"),
        ],
    )
    _analise(sessao, "a/2026", [("capital_social_minimo", "verificar")])
    # O edital é que é ambíguo, não o perfil que está incompleto: não é pendência.
    _analise(
        sessao,
        "b/2026",
        [("capital_social_minimo", "verificar")],
        motivo="o trecho não fala do assunto com clareza: confira",
    )
    _analise(
        sessao,
        "c/2026",
        [("capital_social_minimo", "verificar")],
        motivo="valor exigido sem número",
    )
    # Com sufixo (campo ainda não medido, consórcio, divergência): continua sendo falta de dado.
    _analise(
        sessao,
        "d/2026",
        [("capital_social_minimo", "verificar"), ("indice_lg", "verificar")],
        motivo=f"{MOTIVO_SEM_DADO_NO_PERFIL} (campo ainda não medido: confira no edital)",
    )

    assert MOTIVO_SEM_DADO_NO_PERFIL == SEM_DADO
    assert ana.get("/api/perfil/pendencias").json() == [
        {"campo": "capital_social_minimo", "rotulo": "Capital social mínimo", "editais": 2},
        {"campo": "indice_lg", "rotulo": "Liquidez geral (LG)", "editais": 1},
    ]


def test_a_comparacao_grava_o_motivo_que_as_pendencias_procuram() -> None:
    from decimal import Decimal

    from radar.analise import Exigencias, carregar_perfil
    from radar.analise.comparacao import comparar
    from radar.analise.exigencias import ValorEvidencia

    perfil = carregar_perfil(RAIZ / "config" / "perfil.toml").model_copy(
        update={"capital_social": None}
    )
    exigencias = Exigencias(
        capital_social_minimo=ValorEvidencia(
            numero=Decimal("250000"), trecho="capital social mínimo de R$ 250.000,00", pagina=1
        )
    )

    [capital] = [
        i for i in comparar(exigencias, perfil, False).itens if i.campo == "capital_social_minimo"
    ]

    assert capital.situacao == "verificar"
    assert capital.motivo.startswith(MOTIVO_SEM_DADO_NO_PERFIL)


def _abertos(sessao: Session, *numeros: str) -> None:
    registrar(sessao, [_registro(n, "Conserto de vazamento") for n in numeros])


def test_qualificacao_que_o_perfil_nao_lista_e_pendencia(ana: TestClient, sessao: Session) -> None:
    _abertos(sessao, "a/2026", "b/2026")
    _analise(
        sessao,
        "a/2026",
        [("qualificacao_pessoal", "verificar")],
        motivo="o perfil não lista: certificacao_abendi",
        perfil="registro_crea",
    )
    # Qualificação genérica a conferir: o perfil tem o dado, não é pendência.
    _analise(
        sessao,
        "b/2026",
        [("qualificacao_pessoal", "verificar")],
        motivo="certificação sem nome no edital: confira",
        perfil="registro_crea",
    )

    assert ana.get("/api/perfil/pendencias").json() == [
        {"campo": "qualificacao_pessoal", "rotulo": "Qualificação do profissional", "editais": 1}
    ]


def test_documento_que_o_perfil_nao_lista_e_pendencia(ana: TestClient, sessao: Session) -> None:
    _abertos(sessao, "a/2026", "b/2026", "c/2026", "d/2026")
    _analise(
        sessao,
        "a/2026",
        [("documentos", "verificar")],
        motivo="o perfil não lista: atestado_visita (dá para tirar)",
    )
    # A marca no meio do motivo (vem depois de outro motivo, ou do conflito entre trechos).
    _analise(
        sessao,
        "b/2026",
        [("documentos", "verificar")],
        motivo=(
            "faturamento ou rentabilidade mínimos: confira o valor no trecho; "
            "o perfil não lista: atestado_visita (dá para tirar)"
        ),
    )
    _analise(
        sessao,
        "c/2026",
        [("documentos", "verificar")],
        motivo="faturamento ou rentabilidade mínimos: confira o valor no trecho",
    )
    # Só documento de rotina faltando, sem disputa: a comparação grava `informativo`.
    _analise(
        sessao,
        "d/2026",
        [("documentos", "informativo")],
        motivo="o perfil não lista documentos de rotina, que qualquer empresa regular tira: x",
    )

    assert ana.get("/api/perfil/pendencias").json() == [
        {"campo": "documentos", "rotulo": "Documentos de habilitação", "editais": 2}
    ]


def test_atestado_sem_nenhum_do_perfil_que_case_e_pendencia(
    ana: TestClient, sessao: Session
) -> None:
    _abertos(sessao, "a/2026", "b/2026", "c/2026")
    aproximado = "casamento por termo é aproximado: confira"
    _analise(
        sessao,
        "a/2026",
        [("atestados", "verificar")],
        motivo=aproximado,
        perfil="nenhum atestado do perfil casa",
    )
    # Casa com um atestado do perfil, só que por termo (aproximado): não falta nada no perfil.
    _analise(
        sessao,
        "b/2026",
        [("atestados", "verificar")],
        motivo=aproximado,
        perfil="Pesquisa de vazamentos (1500 km)",
    )
    # A marca dos atestados só vale no campo `atestados`.
    _analise(
        sessao,
        "c/2026",
        [("consorcio", "verificar")],
        motivo="o trecho não fala do assunto com clareza: confira",
        perfil="nenhum atestado do perfil casa",
    )

    assert ana.get("/api/perfil/pendencias").json() == [
        {"campo": "atestados", "rotulo": "Atestado técnico", "editais": 1}
    ]


def test_a_comparacao_grava_as_marcas_que_as_pendencias_procuram() -> None:
    from radar.analise import Exigencias, carregar_perfil
    from radar.analise.comparacao import DOCUMENTOS_DE_ROTINA, comparar
    from radar.analise.exigencias import (
        DOCUMENTOS,
        DOCUMENTOS_POR_TRECHO,
        Atestado,
        CategoriaEvidencia,
    )

    documento = next(
        d for d in DOCUMENTOS if d not in DOCUMENTOS_DE_ROTINA and d not in DOCUMENTOS_POR_TRECHO
    )
    perfil = carregar_perfil(RAIZ / "config" / "perfil.toml").model_copy(
        update={"documentos": [], "qualificacoes": ["registro_crea"]}
    )
    exigencias = Exigencias(
        documentos=[CategoriaEvidencia(valor=documento, trecho="documento exigido", pagina=1)],
        qualificacao_pessoal=[
            CategoriaEvidencia(valor="certificacao_abendi", trecho="certificação ABENDI", pagina=1)
        ],
        atestados=[
            Atestado(
                descricao="Serviço de mergulho em reservatório",
                quantidade=None,
                unidade=None,
                trecho="atestado de serviço de mergulho em reservatório",
                pagina=1,
            ),
            Atestado(
                descricao="Pesquisa de vazamentos não visíveis",
                quantidade=None,
                unidade=None,
                trecho="atestado de pesquisa de vazamentos não visíveis",
                pagina=1,
            ),
        ],
    )

    itens = comparar(exigencias, perfil, False).itens

    [documentos] = [i for i in itens if i.campo == "documentos"]
    [qualificacao] = [i for i in itens if i.campo == "qualificacao_pessoal"]
    sem_par, com_par = [i for i in itens if i.campo == "atestados"]
    assert MARCA_PERFIL_NAO_LISTA == "o perfil não lista"
    assert PERFIL_SEM_ATESTADO_QUE_CASE == "nenhum atestado do perfil casa"
    assert documentos.situacao == "verificar" and MARCA_PERFIL_NAO_LISTA in documentos.motivo
    assert qualificacao.situacao == "verificar" and MARCA_PERFIL_NAO_LISTA in qualificacao.motivo
    assert (sem_par.situacao, sem_par.perfil) == ("verificar", PERFIL_SEM_ATESTADO_QUE_CASE)
    assert com_par.perfil != PERFIL_SEM_ATESTADO_QUE_CASE


def test_pendencias_sem_analise_nenhuma(ana: TestClient, sessao: Session) -> None:
    registrar(sessao, [_registro("a/2026", "Conserto de vazamento")])

    assert ana.get("/api/perfil/pendencias").json() == []


def test_pendencias_sem_config_ia(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RADAR_CONFIG_IA", str(tmp_path / "nao-existe.toml"))
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, config_filtro, identidade_fixa=ANA))

    assert cliente.get("/api/perfil/pendencias").json() == []


# ---------- limites: 422 em português, nunca 500 ----------


@pytest.mark.parametrize(
    ("mudanca", "detalhe"),
    [
        (
            {"capital_social": "1e999999999"},
            "capital_social: tem de ser menor ou igual a 10000000000000",
        ),
        ({"capital_social": "1e-999999999"}, "capital_social: número inválido"),
        (
            {"garantia_maxima_percentual": "101"},
            "garantia_maxima_percentual: tem de ser menor ou igual a 100",
        ),
        (
            {
                "atestados": [
                    {"descricao": "x" * 2001, "termos": [], "quantidade": 1, "unidade": "km"}
                ]
            },
            "atestados.0.descricao: no máximo 2000 caracteres",
        ),
        (
            {
                "atestados": [
                    {"descricao": "x", "termos": ["t"] * 51, "quantidade": 1, "unidade": "km"}
                ]
            },
            "atestados.0.termos: no máximo 50 itens",
        ),
        (
            {"aderencia": {"ajustes": {"geografia": {f"k{i}": 1 for i in range(51)}}}},
            "aderencia.ajustes: ajuste grande demais em geografia",
        ),
    ],
)
def test_fora_dos_limites_da_422(
    ana: TestClient, sessao: Session, mudanca: dict[str, Any], detalhe: str
) -> None:
    resposta = _gravar(ana, **mudanca)

    assert resposta.status_code == 422, resposta.text
    assert resposta.json() == {"detail": detalhe}
    assert sessao.scalar(select(func.count()).select_from(PerfilEmpresa)) == 0


@pytest.mark.parametrize("niveis", [30, 400, 5000, 200000])
def test_ajuste_com_milhares_de_niveis_da_422_e_nao_500(ana: TestClient, niveis: int) -> None:
    fundo = '{"a":' * niveis + "1" + "}" * niveis
    corpo = json.dumps({"dados": DADOS})[:-2] + ',"aderencia":{"ajustes":{"geografia":' + fundo
    corpo += "}}}}"

    resposta = ana.put("/api/perfil", content=corpo, headers={"content-type": "application/json"})

    assert resposta.status_code == 422, resposta.text
    assert isinstance(resposta.json()["detail"], str)


# ---------- edição concorrente ----------


def test_put_com_alterado_em_igual_ao_gravado_grava(ana: TestClient) -> None:
    primeira = _gravar(ana).json()

    resposta = ana.put(
        "/api/perfil",
        json={"dados": {**DADOS, "capital_social": "1"}, "alterado_em": primeira["alterado_em"]},
    )

    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["dados"]["capital_social"] == "1"


def test_put_com_alterado_em_velho_da_409_e_nao_grava(
    ana: TestClient, bia: TestClient, sessao: Session
) -> None:
    visto_pela_ana = _gravar(ana).json()["alterado_em"]
    assert _gravar(bia, capital_social="900000").status_code == 200

    resposta = ana.put(
        "/api/perfil",
        json={"dados": {**DADOS, "capital_social": "1"}, "alterado_em": visto_pela_ana},
    )

    assert resposta.status_code == 409
    assert resposta.json() == {
        "detail": "o perfil foi alterado por outra pessoa; recarregue a página antes de salvar"
    }
    assert _ler(ana)["dados"]["capital_social"] == "900000"
    assert sessao.scalar(select(func.count()).select_from(PerfilEmpresaHistorico)) == 1


def test_put_com_alterado_em_e_tabela_vazia_da_409(ana: TestClient) -> None:
    resposta = ana.put("/api/perfil", json={"dados": DADOS, "alterado_em": AGORA.isoformat()})

    assert resposta.status_code == 409


def test_put_sem_alterado_em_continua_valendo_o_ultimo(ana: TestClient, bia: TestClient) -> None:
    assert _gravar(ana).status_code == 200
    assert _gravar(bia, capital_social="900000").status_code == 200
    assert _gravar(ana, capital_social="1").status_code == 200


@pytest.mark.parametrize("valor", ["ontem", "2026-11-26T12:00:00", [], True])
def test_put_com_alterado_em_malformado_da_422(ana: TestClient, valor: Any) -> None:
    resposta = ana.put("/api/perfil", json={"dados": DADOS, "alterado_em": valor})

    assert resposta.status_code == 422
    assert resposta.json() == {"detail": "alterado_em: data e hora inválidas"}


def test_perfil_gravado_que_deixou_de_validar_nao_poe_valor_no_erro(
    ana: TestClient, sessao: Session
) -> None:
    from radar.analise import PerfilInvalido

    assert _gravar(ana).status_code == 200
    sessao.execute(
        text('UPDATE perfil_empresa SET dados = dados || \'{"capital_social": "-987654321"}\'')
    )

    with pytest.raises(PerfilInvalido) as erro:
        ler_perfil_gravado(sessao)

    assert "capital_social (greater_than_equal)" in str(erro.value)
    assert "987654321" not in str(erro.value)
