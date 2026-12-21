"""Ações no edital pela API: ver depois, anotações, "a análise está errada" e a agenda de um
edital."""

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, make_transient
from test_acompanhamento import _cliente, _Relogio
from test_api import (
    AGORA,
    _fixar_primeiro_visto,
    _gravar_analise,
    _registro,
    config_filtro,  # noqa: F401 (fixture)
)

from radar.api.identidade import Identidade
from radar.editais import AnaliseContestacao, EditalAdiado, EditalAnotacao, registrar

# AGORA é 26/11/2026, 12:00 de Brasília. O alvo encerra em 15 dias: está em Decidir.
ALVO = "alvo/2026"
ID_PUB = f"pncp~{ALVO}"
HOJE = AGORA.date()
SEM_TRIAGEM = {"encerra_em_dias": 20, "triagem": "sem"}


def _dia(dias: int) -> str:
    return (HOJE + timedelta(days=dias)).isoformat()


def _encerra_em(dias: int, hora: str = "10:00:00") -> str:
    return f"{_dia(dias)}T{hora}"


@pytest.fixture
def relogio() -> _Relogio:
    return _Relogio()


@pytest.fixture
def ana(sessao: Session, config_filtro: Path, relogio: _Relogio) -> TestClient:  # noqa: F811
    return _cliente(sessao, config_filtro, relogio, Identidade("sub-ana", "ana@exemplo.com"))


@pytest.fixture
def bia(sessao: Session, config_filtro: Path, relogio: _Relogio) -> TestClient:  # noqa: F811
    return _cliente(sessao, config_filtro, relogio, Identidade("sub-bia", "bia@exemplo.com"))


@pytest.fixture
def outra_ana(sessao: Session, config_filtro: Path, relogio: _Relogio) -> TestClient:  # noqa: F811
    """Outra pessoa com o mesmo nome de exibição ("ana"), de outro domínio e outro `sub`."""
    return _cliente(sessao, config_filtro, relogio, Identidade("sub-x", "ana@outra.com"))


@pytest.fixture
def anonimo(sessao: Session, config_filtro: Path, relogio: _Relogio) -> TestClient:  # noqa: F811
    return _cliente(sessao, config_filtro, relogio, None)


@pytest.fixture
def _alvo(sessao: Session) -> None:
    """O alvo e um vizinho, abertos, sem triagem e em Decidir."""
    registrar(
        sessao,
        [
            _registro(ALVO, "Conserto de vazamento"),
            _registro("vizinho/2026", "Troca de hidrometro"),
        ],
    )


def _painel(cliente: TestClient) -> tuple[dict[str, list[str]], dict[str, int]]:
    corpo = cliente.get("/api/painel").json()
    secoes = {s["chave"]: [e["id_publico"] for e in s["editais"]] for s in corpo["secoes"]}
    return secoes, corpo["contadores"]


def _ids(cliente: TestClient, **params: Any) -> list[str]:
    resposta = cliente.get("/api/editais", params=params)
    assert resposta.status_code == 200
    return [e["id_publico"] for e in resposta.json()["editais"]]


def _adiar(cliente: TestClient, ate: str, id_publico: str = ID_PUB) -> Any:
    return cliente.put(f"/api/adiar/{id_publico}", json={"ate": ate})


# ---------- ver depois ----------


@pytest.mark.usefixtures("_alvo")
def test_adiar_tira_de_decidir_do_contador_e_da_lista_sem_triagem(
    ana: TestClient, sessao: Session
) -> None:
    secoes, contadores = _painel(ana)
    assert ID_PUB in secoes["decidir"] and contadores["decidir"] == 2

    r = _adiar(ana, _dia(10))

    assert r.status_code == 200
    assert r.json() == {"ate": _dia(10), "por": "ana", "em": AGORA.isoformat()}
    secoes, contadores = _painel(ana)
    assert secoes["decidir"] == ["pncp~vizinho/2026"]
    assert ID_PUB not in secoes["mais_adiante"]
    assert contadores["decidir"] == 1
    assert _ids(ana, **SEM_TRIAGEM) == ["pncp~vizinho/2026"]
    assert _ids(ana, triagem="sem") == ["pncp~vizinho/2026"]
    # Continua aberto: a Lista sem recorte o mostra, com a data de volta, e conta em abertos.
    assert contadores["abertos"] == 2
    lista = {e["id_publico"]: e for e in ana.get("/api/editais").json()["editais"]}
    assert lista[ID_PUB]["adiado_ate"] == _dia(10)
    assert lista["pncp~vizinho/2026"]["adiado_ate"] is None
    assert _ids(ana, adiados="true") == [ID_PUB]
    assert ana.get(f"/api/editais/{ID_PUB}").json()["adiado_ate"] == _dia(10)
    gravado = sessao.get(EditalAdiado, ("pncp", ALVO))
    assert gravado is not None and (gravado.ate, gravado.por) == (
        HOJE + timedelta(days=10),
        "ana@exemplo.com",
    )


def test_adiar_tira_de_mais_adiante(ana: TestClient, sessao: Session) -> None:
    registrar(sessao, [_registro(ALVO, "Conserto de vazamento", encerramento=_encerra_em(40))])
    assert _painel(ana)[0]["mais_adiante"] == [ID_PUB]

    assert _adiar(ana, _dia(30)).status_code == 200

    secoes, contadores = _painel(ana)
    assert secoes["mais_adiante"] == [] and secoes["decidir"] == []
    assert contadores["abertos"] == 1


@pytest.mark.parametrize(
    ("encerramento", "na_fila"),
    [
        (_encerra_em(5), True),
        # O 7º dia entra inteiro (a mesma janela da reta final); o 8º já não.
        (_encerra_em(7, "23:59:00"), True),
        (_encerra_em(8, "00:00:00"), False),
        (_encerra_em(15), False),
    ],
)
def test_adiado_que_encerra_em_ate_7_dias_continua_na_fila(
    ana: TestClient, sessao: Session, encerramento: str, na_fila: bool
) -> None:
    registrar(sessao, [_registro(ALVO, "Conserto de vazamento", encerramento=encerramento)])

    assert _adiar(ana, _dia(3)).status_code == 200

    secoes, contadores = _painel(ana)
    esperado = [ID_PUB] if na_fila else []
    assert secoes["decidir"] == esperado
    assert contadores["decidir"] == len(esperado)
    assert _ids(ana, **SEM_TRIAGEM) == esperado
    # Na fila ou não, o adiamento vale: a data aparece e ele está na lista dos adiados.
    assert _ids(ana, adiados="true") == [ID_PUB]
    assert ana.get(f"/api/editais/{ID_PUB}").json()["adiado_ate"] == _dia(3)


def test_adiado_volta_sozinho_quando_o_prazo_entra_na_reta_final(
    ana: TestClient, sessao: Session, relogio: _Relogio
) -> None:
    """A data de volta ainda está no futuro, mas faltam 7 dias: adiar não faz perder o prazo."""
    registrar(sessao, [_registro(ALVO, "Conserto de vazamento", encerramento=_encerra_em(15))])
    assert _adiar(ana, _dia(14)).status_code == 200
    assert _painel(ana)[0]["decidir"] == []

    relogio.agora = AGORA + timedelta(days=7)
    assert _painel(ana)[0]["decidir"] == []

    relogio.agora = AGORA + timedelta(days=8)
    secoes, contadores = _painel(ana)
    assert secoes["decidir"] == [ID_PUB]
    assert contadores["decidir"] == len(_ids(ana, **SEM_TRIAGEM)) == 1


def test_passada_a_data_o_edital_volta_sem_job(
    ana: TestClient, sessao: Session, relogio: _Relogio
) -> None:
    registrar(sessao, [_registro(ALVO, "Conserto de vazamento", encerramento=_encerra_em(19))])
    assert _adiar(ana, _dia(4)).status_code == 200

    # Véspera da volta, 23:59: ainda fora (faltam 16 dias para encerrar).
    relogio.agora = AGORA.replace(hour=23, minute=59) + timedelta(days=3)
    secoes, contadores = _painel(ana)
    assert (secoes["decidir"], contadores["decidir"]) == ([], 0)
    assert _ids(ana, **SEM_TRIAGEM) == []
    assert _ids(ana, adiados="true") == [ID_PUB]

    # No dia de volta, 00:00 de Brasília: está de volta, sem a data e fora dos adiados.
    relogio.agora = AGORA.replace(hour=0, minute=0) + timedelta(days=4)
    secoes, contadores = _painel(ana)
    assert (secoes["decidir"], contadores["decidir"]) == ([ID_PUB], 1)
    assert _ids(ana, **SEM_TRIAGEM) == [ID_PUB]
    assert _ids(ana, adiados="true") == []
    assert ana.get(f"/api/editais/{ID_PUB}").json()["adiado_ate"] is None
    # A linha vencida continua na tabela, sem efeito: ninguém precisou apagá-la.
    assert sessao.get(EditalAdiado, ("pncp", ALVO)) is not None


def test_adiado_sem_prazo_conhecido_fica_fora_ate_a_data(ana: TestClient, sessao: Session) -> None:
    """Prazo nulo de edital aberto ("data a confirmar") não é reta final."""
    registrar(sessao, [_registro(ALVO, "Conserto de vazamento", encerramento=_encerra_em(40))])
    sessao.execute(
        text(
            "UPDATE edital SET data_encerramento_proposta = NULL, situacao_original = :s "
            "WHERE id_na_fonte = :id"
        ),
        {"s": _situacao_data_a_confirmar(), "id": ALVO},
    )
    assert _painel(ana)[0]["mais_adiante"] == [ID_PUB]

    assert _adiar(ana, _dia(5)).status_code == 200

    assert _painel(ana)[0]["mais_adiante"] == []
    assert _ids(ana, triagem="sem") == []
    assert _ids(ana, adiados="true") == [ID_PUB]


def _situacao_data_a_confirmar() -> str:
    from radar.comum.prazos import SITUACAO_DATA_A_CONFIRMAR

    return SITUACAO_DATA_A_CONFIRMAR


@pytest.mark.usefixtures("_alvo")
def test_contador_de_novos_bate_com_a_lista_com_adiado(ana: TestClient, sessao: Session) -> None:
    for numero in (ALVO, "vizinho/2026"):
        _fixar_primeiro_visto(sessao, numero, AGORA - timedelta(hours=2))
    assert _painel(ana)[1]["novos"] == 2

    assert _adiar(ana, _dia(5)).status_code == 200

    novos = _painel(ana)[1]["novos"]
    assert novos == len(_ids(ana, novos="true", triagem="sem")) == 1


@pytest.mark.usefixtures("_alvo")
@pytest.mark.parametrize(
    ("ate", "trecho"),
    [
        (_dia(0), "depois de hoje"),
        (_dia(-1), "depois de hoje"),
        (_dia(61), "passa de 60 dias"),
        ("amanhã", ""),
        (None, ""),
    ],
)
def test_adiar_com_data_invalida_422(
    ana: TestClient, sessao: Session, ate: str | None, trecho: str
) -> None:
    r = ana.put(f"/api/adiar/{ID_PUB}", json={} if ate is None else {"ate": ate})

    assert r.status_code == 422
    assert trecho in r.text
    assert sessao.get(EditalAdiado, ("pncp", ALVO)) is None


@pytest.mark.usefixtures("_alvo")
@pytest.mark.parametrize("dias", [1, 60])
def test_adiar_aceita_de_amanha_a_60_dias(ana: TestClient, dias: int) -> None:
    assert _adiar(ana, _dia(dias)).json()["ate"] == _dia(dias)


@pytest.mark.usefixtures("_alvo")
def test_adiar_usa_o_dia_de_brasilia(ana: TestClient, relogio: _Relogio) -> None:
    """Às 23:30 de Brasília já é o dia seguinte em UTC: "amanhã" é o de Brasília."""
    relogio.agora = AGORA.replace(hour=23, minute=30)

    assert _adiar(ana, _dia(0)).status_code == 422
    assert _adiar(ana, _dia(1)).status_code == 200


@pytest.mark.usefixtures("_alvo")
def test_adiar_de_novo_vale_a_ultima_gravacao(ana: TestClient, bia: TestClient) -> None:
    primeira = _adiar(ana, _dia(3))
    segunda = _adiar(bia, _dia(9))

    assert (primeira.status_code, segunda.status_code) == (200, 200)
    assert segunda.json() == {"ate": _dia(9), "por": "bia", "em": AGORA.isoformat()}
    assert ana.get(f"/api/editais/{ID_PUB}").json()["adiado_ate"] == _dia(9)


@pytest.mark.usefixtures("_alvo")
def test_desfazer_o_adiamento_devolve_o_edital_a_fila(ana: TestClient, sessao: Session) -> None:
    _adiar(ana, _dia(10))

    r = ana.delete(f"/api/adiar/{ID_PUB}")

    assert (r.status_code, r.content) == (204, b"")
    assert sessao.get(EditalAdiado, ("pncp", ALVO)) is None
    assert ID_PUB in _painel(ana)[0]["decidir"]
    # Idempotente: desfazer o que não está adiado também é 204.
    assert ana.delete(f"/api/adiar/{ID_PUB}").status_code == 204


@pytest.mark.usefixtures("_alvo")
def test_triar_apaga_o_adiamento(ana: TestClient, sessao: Session) -> None:
    _adiar(ana, _dia(10))

    assert ana.put(f"/api/triagem/{ID_PUB}", json={"estado": "avaliando"}).status_code == 200

    assert sessao.get(EditalAdiado, ("pncp", ALVO)) is None
    assert ID_PUB in _painel(ana)[0]["acompanhando"]
    # Desfeita a triagem, o edital volta para a fila: não há data esquecida escondendo-o.
    assert ana.delete(f"/api/triagem/{ID_PUB}").status_code == 204
    secoes, _ = _painel(ana)
    assert ID_PUB in secoes["decidir"]
    assert ana.get(f"/api/editais/{ID_PUB}").json()["adiado_ate"] is None


@pytest.mark.usefixtures("_alvo")
@pytest.mark.parametrize("estado", ["avaliando", "participar", "nao_vamos"])
def test_edital_triado_nao_e_adiado_409(ana: TestClient, sessao: Session, estado: str) -> None:
    assert ana.put(f"/api/triagem/{ID_PUB}", json={"estado": estado}).status_code == 200

    r = _adiar(ana, _dia(10))

    assert r.status_code == 409
    assert "triado" in r.json()["detail"]
    assert sessao.get(EditalAdiado, ("pncp", ALVO)) is None


@pytest.mark.parametrize("id_publico", ["pncp~nao/existe", "sem-fonte", "sabesp~1"])
def test_adiar_edital_inexistente_404(ana: TestClient, id_publico: str) -> None:
    assert _adiar(ana, _dia(10), id_publico).status_code == 404
    assert ana.delete(f"/api/adiar/{id_publico}").status_code == 404


# ---------- anotações ----------


def _anotar(cliente: TestClient, texto: str, id_publico: str = ID_PUB) -> Any:
    return cliente.post(f"/api/anotacoes/{id_publico}", json={"texto": texto})


@pytest.mark.usefixtures("_alvo")
def test_anotacao_grava_e_lista_sem_o_email(
    ana: TestClient, bia: TestClient, sessao: Session, relogio: _Relogio
) -> None:
    assert ana.get(f"/api/anotacoes/{ID_PUB}").json() == []

    primeira = _anotar(ana, "  Ligar para o órgão na segunda  ")
    relogio.agora = AGORA + timedelta(minutes=5)
    segunda = _anotar(bia, "Já liguei: a visita é obrigatória")

    assert (primeira.status_code, segunda.status_code) == (201, 201)
    assert primeira.json() == {
        "id": primeira.json()["id"],
        "texto": "Ligar para o órgão na segunda",
        "por": "ana",
        "em": AGORA.isoformat(),
        "minha": True,
    }
    lidas = bia.get(f"/api/anotacoes/{ID_PUB}")
    assert [(a["texto"], a["por"], a["minha"]) for a in lidas.json()] == [
        ("Ligar para o órgão na segunda", "ana", False),
        ("Já liguei: a visita é obrigatória", "bia", True),
    ]
    assert "@" not in lidas.text and "sub-ana" not in lidas.text
    gravada = sessao.get(EditalAnotacao, primeira.json()["id"])
    assert gravada is not None
    assert (gravada.por, gravada.por_sub) == ("ana@exemplo.com", "sub-ana")


@pytest.mark.usefixtures("_alvo")
@pytest.mark.parametrize(
    ("corpo", "trecho"),
    [
        ({"texto": "x" * 1001}, "anotação acima de 1000 caracteres"),
        ({"texto": "   "}, "anotação vazia"),
        ({}, ""),
        ({"texto": 7}, ""),
    ],
)
def test_anotacao_invalida_422(
    ana: TestClient, sessao: Session, corpo: dict[str, Any], trecho: str
) -> None:
    r = ana.post(f"/api/anotacoes/{ID_PUB}", json=corpo)

    assert r.status_code == 422
    assert trecho in r.text
    assert sessao.scalar(select(func.count()).select_from(EditalAnotacao)) == 0


@pytest.mark.usefixtures("_alvo")
def test_anotacao_aceita_1000_caracteres(ana: TestClient) -> None:
    r = _anotar(ana, "x" * 1000)

    assert (r.status_code, len(r.json()["texto"])) == (201, 1000)


@pytest.mark.usefixtures("_alvo")
def test_so_quem_escreveu_apaga_a_anotacao(
    ana: TestClient, bia: TestClient, sessao: Session
) -> None:
    id_anotacao = _anotar(ana, "Rascunho da proposta na pasta").json()["id"]

    de_outro = bia.delete(f"/api/anotacoes/{ID_PUB}/{id_anotacao}")

    assert de_outro.status_code == 403
    assert "só quem escreveu" in de_outro.json()["detail"]
    assert sessao.get(EditalAnotacao, id_anotacao) is not None

    do_autor = ana.delete(f"/api/anotacoes/{ID_PUB}/{id_anotacao}")

    assert (do_autor.status_code, do_autor.content) == (204, b"")
    assert ana.get(f"/api/anotacoes/{ID_PUB}").json() == []
    # A que já não existe também é 204 (toque repetido), para qualquer um.
    assert ana.delete(f"/api/anotacoes/{ID_PUB}/{id_anotacao}").status_code == 204
    assert bia.delete(f"/api/anotacoes/{ID_PUB}/{id_anotacao}").status_code == 204
    assert ana.delete(f"/api/anotacoes/{ID_PUB}/abc").status_code == 422


@pytest.mark.usefixtures("_alvo")
def test_mesmo_nome_com_outro_sub_nao_apaga(ana: TestClient, outra_ana: TestClient) -> None:
    """Quem decide é o `sub`, não o nome de exibição."""
    id_anotacao = _anotar(ana, "Minha").json()["id"]

    assert outra_ana.delete(f"/api/anotacoes/{ID_PUB}/{id_anotacao}").status_code == 403
    [lida] = outra_ana.get(f"/api/anotacoes/{ID_PUB}").json()
    assert (lida["por"], lida["minha"]) == ("ana", False)


@pytest.mark.usefixtures("_alvo")
def test_anotacao_de_outro_edital_nao_e_apagada_pelo_id(ana: TestClient, sessao: Session) -> None:
    id_anotacao = _anotar(ana, "Do vizinho", "pncp~vizinho/2026").json()["id"]

    r = ana.delete(f"/api/anotacoes/{ID_PUB}/{id_anotacao}")

    assert r.status_code == 204
    assert sessao.get(EditalAnotacao, id_anotacao) is not None


def _encher_anotacoes(sessao: Session, por_sub: str, quantas: int = 50) -> None:
    sessao.execute(
        text(
            "INSERT INTO edital_anotacao (fonte, id_na_fonte, texto, por, por_sub, em) "
            "SELECT 'pncp', :id, 'anotação ' || n, 'local', :sub, now() "
            "FROM generate_series(1, :quantas) AS n"
        ),
        {"id": ALVO, "sub": por_sub, "quantas": quantas},
    )


@pytest.mark.usefixtures("_alvo")
def test_teto_de_anotacoes_e_por_autor(ana: TestClient, bia: TestClient, sessao: Session) -> None:
    """50 de outra pessoa não travam quem chega: ela não teria o que apagar."""
    _encher_anotacoes(sessao, "sub-bia")

    de_quem_chega = _anotar(ana, "cheguei agora")
    de_quem_encheu = _anotar(bia, "mais uma")
    no_vizinho = _anotar(bia, "mais uma", "pncp~vizinho/2026")

    assert de_quem_chega.status_code == 201
    assert de_quem_encheu.status_code == 409
    assert "você já tem 50 anotações neste edital" in de_quem_encheu.json()["detail"]
    assert no_vizinho.status_code == 201


@pytest.mark.usefixtures("_alvo")
def test_teto_total_de_anotacoes_nao_manda_apagar(ana: TestClient, sessao: Session) -> None:
    for n in range(6):
        _encher_anotacoes(sessao, f"sub-{n}")

    cheia = _anotar(ana, "mais uma")

    assert cheia.status_code == 409
    assert "300 anotações" in cheia.json()["detail"]
    # Quem recebe não escreveu nenhuma: a frase não pode mandar apagar.
    assert "apague" not in cheia.json()["detail"]


@pytest.mark.usefixtures("_alvo")
@pytest.mark.parametrize("id_anotacao", ["9223372036854775808", "9" * 30, "0", "-1"])
def test_apagar_anotacao_com_numero_que_nao_cabe_e_204(ana: TestClient, id_anotacao: str) -> None:
    """`bigint out of range` era 500: número que nem poderia existir é "não existe"."""
    r = ana.delete(f"/api/anotacoes/{ID_PUB}/{id_anotacao}")

    assert (r.status_code, r.content) == (204, b"")


def test_anotacao_de_edital_inexistente_404(ana: TestClient) -> None:
    id_publico = "pncp~nao/existe"
    chamadas = [
        ana.get(f"/api/anotacoes/{id_publico}"),
        _anotar(ana, "x", id_publico),
        ana.delete(f"/api/anotacoes/{id_publico}/1"),
    ]

    assert [r.status_code for r in chamadas] == [404] * 3


# ---------- a análise está errada ----------

PONTO = {
    "campo": "capital_social_minimo",
    "trecho": "capital social mínimo de R$ 250.000,00",
    "tipo": "errado",
    "texto": "O edital pede 10% do valor estimado, não R$ 250 mil",
}


def _contestar(cliente: TestClient, corpo: dict[str, Any], id_publico: str = ID_PUB) -> Any:
    return cliente.post(f"/api/contestacoes/{id_publico}", json=corpo)


def _refazer_analise(sessao: Session) -> None:
    """Outra rodada da análise do mesmo edital e modelo (prompt novo): linha nova, mais recente."""
    from radar.analise import AnaliseEdital

    antiga = sessao.scalars(select(AnaliseEdital)).one()
    id_antigo, criada_em = antiga.id, antiga.criada_em
    sessao.expunge(antiga)
    make_transient(antiga)
    antiga.id = None  # type: ignore[assignment]
    antiga.criada_em = criada_em + timedelta(days=1)
    antiga.versao_prompt = "fed654cba321"
    antiga.veredito = "verificar"
    sessao.add(antiga)
    sessao.flush()
    assert antiga.id != id_antigo


@pytest.mark.usefixtures("_alvo")
def test_contestacao_aparece_na_analise_e_sobrevive_a_analise_refeita(
    ana: TestClient, bia: TestClient, sessao: Session
) -> None:
    _gravar_analise(sessao, ALVO)
    antes = ana.get(f"/api/analises/{ID_PUB}").json()
    assert antes["contestacoes"] == []

    r = _contestar(ana, PONTO)

    assert r.status_code == 201
    esperada = {**PONTO, "por": "ana", "em": AGORA.isoformat()}
    assert r.json() == esperada
    depois = bia.get(f"/api/analises/{ID_PUB}").json()
    assert depois["contestacoes"] == [esperada]
    # Não muda o veredito nem os itens.
    assert (depois["veredito"], depois["itens"]) == (antes["veredito"], antes["itens"])

    _refazer_analise(sessao)

    refeita = ana.get(f"/api/analises/{ID_PUB}")
    assert refeita.json()["veredito"] == "verificar"
    assert refeita.json()["contestacoes"] == [esperada]
    assert "@" not in str(refeita.json()["contestacoes"])
    gravada = sessao.scalars(select(AnaliseContestacao)).one()
    assert (gravada.por, gravada.por_sub) == ("ana@exemplo.com", "sub-ana")


@pytest.mark.usefixtures("_alvo")
def test_contestacao_de_faltou_e_sem_analise_gravada(ana: TestClient, sessao: Session) -> None:
    """Não depende de existir análise: é do edital."""
    r = _contestar(
        ana, {"campo": "atestados", "tipo": "faltou", "texto": " Pede atestado de rede de 500 m "}
    )

    assert r.status_code == 201
    assert r.json()["trecho"] == "" and r.json()["texto"] == "Pede atestado de rede de 500 m"
    _gravar_analise(sessao, ALVO)
    [lida] = ana.get(f"/api/analises/{ID_PUB}").json()["contestacoes"]
    assert (lida["campo"], lida["tipo"]) == ("atestados", "faltou")


@pytest.mark.usefixtures("_alvo")
def test_mesma_pessoa_no_mesmo_ponto_so_troca_o_texto(
    ana: TestClient, bia: TestClient, sessao: Session, relogio: _Relogio
) -> None:
    _gravar_analise(sessao, ALVO)
    _contestar(ana, PONTO)
    relogio.agora = AGORA + timedelta(minutes=1)

    de_novo = _contestar(ana, {**PONTO, "texto": "É 10% do valor estimado"})
    de_outra = _contestar(bia, PONTO)
    outro_tipo = _contestar(ana, {**PONTO, "tipo": "faltou"})

    assert [r.status_code for r in (de_novo, de_outra, outro_tipo)] == [201] * 3
    lidas = ana.get(f"/api/analises/{ID_PUB}").json()["contestacoes"]
    assert sorted((c["por"], c["tipo"], c["texto"]) for c in lidas) == [
        ("ana", "errado", "É 10% do valor estimado"),
        ("ana", "faltou", PONTO["texto"]),
        ("bia", "errado", PONTO["texto"]),
    ]


@pytest.mark.usefixtures("_alvo")
@pytest.mark.parametrize(
    ("corpo", "trecho"),
    [
        ({**PONTO, "trecho": "x" * 501}, "trecho acima de 500 caracteres"),
        ({**PONTO, "texto": "x" * 501}, "texto acima de 500 caracteres"),
        ({**PONTO, "campo": "  "}, "campo vazio"),
        ({**PONTO, "campo": "x" * 81}, "campo acima de 80 caracteres"),
        ({"campo": "atestados", "tipo": "faltou"}, "diga o que faltou"),
        ({**PONTO, "tipo": "duvida"}, ""),
        ({"campo": "atestados"}, ""),
        ({}, ""),
    ],
)
def test_contestacao_invalida_422(
    ana: TestClient, sessao: Session, corpo: dict[str, Any], trecho: str
) -> None:
    r = _contestar(ana, corpo)

    assert r.status_code == 422
    assert trecho in r.text
    assert sessao.scalar(select(func.count()).select_from(AnaliseContestacao)) == 0


@pytest.mark.usefixtures("_alvo")
def test_contestacao_aceita_trecho_e_texto_de_500_caracteres(ana: TestClient) -> None:
    r = _contestar(ana, {**PONTO, "trecho": "x" * 500, "texto": "y" * 500})

    assert r.status_code == 201


@pytest.mark.usefixtures("_alvo")
def test_contestacoes_tem_teto_por_edital(ana: TestClient, sessao: Session) -> None:
    sessao.execute(
        text(
            "INSERT INTO analise_contestacao (fonte, id_na_fonte, campo, trecho, tipo, por, "
            "por_sub, em) SELECT 'pncp', :id, 'campo ' || n, '', 'errado', 'local', 'sub-ana', "
            "now() FROM generate_series(1, 100) AS n"
        ),
        {"id": ALVO},
    )

    nova = _contestar(ana, PONTO)
    repetida = _contestar(ana, {"campo": "campo 7", "tipo": "errado", "texto": "de novo"})

    assert nova.status_code == 409
    assert "100 contestações" in nova.json()["detail"]
    assert repetida.status_code == 201


def test_contestacao_de_edital_inexistente_404(ana: TestClient) -> None:
    assert _contestar(ana, PONTO, "pncp~nao/existe").status_code == 404


# ---------- agenda de um edital ----------


@pytest.mark.usefixtures("_alvo")
def test_agenda_de_um_edital_traz_o_encerramento(ana: TestClient) -> None:
    r = ana.get(f"/api/agenda/{ID_PUB}.ics")

    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    assert "attachment" in r.headers["content-disposition"]
    assert r.text.startswith("BEGIN:VCALENDAR\r\n") and r.text.endswith("END:VCALENDAR\r\n")
    assert r.text.count("BEGIN:VEVENT") == 1
    # 11/12/2026 10:00 de Brasília = 13:00 UTC; só este edital (sem triagem nenhuma).
    assert "DTSTART:20261211T130000Z" in r.text
    assert "STATUS:CANCELLED" not in r.text


@pytest.mark.usefixtures("_alvo")
def test_agenda_de_um_edital_tem_o_mesmo_evento_da_agenda_geral(ana: TestClient) -> None:
    """Mesmo UID: importar os dois arquivos não duplica o prazo no calendário."""
    assert ana.put(f"/api/triagem/{ID_PUB}", json={"estado": "participar"}).status_code == 200

    def uids(texto: str) -> list[str]:
        return [linha for linha in texto.split("\r\n") if linha.startswith("UID:")]

    do_edital = uids(ana.get(f"/api/agenda/{ID_PUB}.ics").text)

    assert len(do_edital) == 1
    assert do_edital == uids(ana.get("/api/agenda.ics").text)


def test_agenda_de_edital_sem_prazo_e_calendario_valido_sem_eventos(
    ana: TestClient, sessao: Session
) -> None:
    registrar(sessao, [_registro(ALVO, "Conserto de vazamento", encerramento=None)])

    r = ana.get(f"/api/agenda/{ID_PUB}.ics")

    assert r.status_code == 200
    linhas = r.text.split("\r\n")
    assert (linhas[0], linhas[1], linhas[-2], linhas[-1]) == (
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "END:VCALENDAR",
        "",
    )
    assert "BEGIN:VEVENT" not in r.text


def test_agenda_de_edital_encerrado_sai_cancelada(ana: TestClient, sessao: Session) -> None:
    registrar(sessao, [_registro(ALVO, "Conserto de vazamento")])
    sessao.execute(text("UPDATE edital SET situacao_normalizada = 'encerrada'"))

    r = ana.get(f"/api/agenda/{ID_PUB}.ics")

    assert r.text.count("BEGIN:VEVENT") == 1 and "STATUS:CANCELLED" in r.text


@pytest.mark.parametrize("id_publico", ["pncp~nao/existe", "sem-fonte", "sabesp~1"])
def test_agenda_de_edital_inexistente_404(ana: TestClient, id_publico: str) -> None:
    assert ana.get(f"/api/agenda/{id_publico}.ics").status_code == 404


# ---------- identidade e log ----------


@pytest.mark.usefixtures("_alvo")
def test_sem_identidade_401(anonimo: TestClient, sessao: Session) -> None:
    chamadas = [
        anonimo.put(f"/api/adiar/{ID_PUB}", json={"ate": _dia(5)}),
        anonimo.delete(f"/api/adiar/{ID_PUB}"),
        anonimo.get(f"/api/anotacoes/{ID_PUB}"),
        anonimo.post(f"/api/anotacoes/{ID_PUB}", json={"texto": "x"}),
        anonimo.delete(f"/api/anotacoes/{ID_PUB}/1"),
        anonimo.post(f"/api/contestacoes/{ID_PUB}", json=PONTO),
    ]

    assert [r.status_code for r in chamadas] == [401] * 6
    for tabela in (EditalAdiado, EditalAnotacao, AnaliseContestacao):
        assert sessao.scalar(select(func.count()).select_from(tabela)) == 0


@pytest.mark.usefixtures("_alvo")
def test_log_leva_so_o_sub_nunca_o_texto_nem_o_email(
    ana: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger="radar.api.app"):
        _adiar(ana, _dia(5))
        ana.delete(f"/api/adiar/{ID_PUB}")
        id_anotacao = _anotar(ana, "segredo da empresa").json()["id"]
        ana.delete(f"/api/anotacoes/{ID_PUB}/{id_anotacao}")
        _contestar(ana, PONTO)

    registros = [r for r in caplog.records if r.name == "radar.api.app"]
    assert [r.getMessage() for r in registros] == [
        "edital_adiado",
        "adiamento_desfeito",
        "anotacao_escrita",
        "anotacao_apagada",
        "analise_contestada",
    ]
    for registro in registros:
        assert (registro.sub, registro.id_publico) == ("sub-ana", ID_PUB)  # type: ignore[attr-defined]
        tudo = str(registro.__dict__)
        assert "exemplo.com" not in tudo and "segredo" not in tudo
        assert PONTO["texto"] not in tudo and _dia(5) not in tudo


def test_datas_do_arquivo_sao_dias() -> None:
    """Guarda do próprio teste: AGORA é o relógio de test_api (as contas de dias dependem)."""
    assert (HOJE, AGORA.tzinfo is not None) == (date(2026, 11, 26), True)
    assert datetime.fromisoformat(_encerra_em(15)) == datetime(2026, 12, 11, 10)
