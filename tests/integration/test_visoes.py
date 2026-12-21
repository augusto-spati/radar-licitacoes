"""Visões salvas da lista pela API: do usuário (`sub`), com a consulta validada como a de
`GET /api/editais`."""

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_acompanhamento import _cliente, _Relogio
from test_api import (
    AGORA,
    config_filtro,  # noqa: F401 (fixture)
)

from radar.api.identidade import Identidade
from radar.editais import VisaoSalva

# O filtro dos testes tem as linhas `perdas` e `redes` e as UFs SP e PR.
CONSULTA = "uf=SP&triagem=sem"


class _RelogioQueAnda(_Relogio):
    """Um segundo a cada leitura: as visões de um teste não nascem no mesmo instante (a ordem
    da lista é a de criação; no empate, a do nome)."""

    def __call__(self) -> datetime:
        agora = self.agora
        self.agora += timedelta(seconds=1)
        return agora


@pytest.fixture
def relogio() -> _Relogio:
    return _RelogioQueAnda()


@pytest.fixture
def ana(sessao: Session, config_filtro: Path, relogio: _Relogio) -> TestClient:  # noqa: F811
    return _cliente(sessao, config_filtro, relogio, Identidade("sub-ana", "ana@exemplo.com"))


@pytest.fixture
def bia(sessao: Session, config_filtro: Path, relogio: _Relogio) -> TestClient:  # noqa: F811
    return _cliente(sessao, config_filtro, relogio, Identidade("sub-bia", "bia@exemplo.com"))


@pytest.fixture
def anonimo(sessao: Session, config_filtro: Path, relogio: _Relogio) -> TestClient:  # noqa: F811
    return _cliente(sessao, config_filtro, relogio, None)


def _salvar(cliente: TestClient, nome: str, consulta: str = CONSULTA) -> Any:
    # `safe=""`: a barra do nome vai como %2F (o teste da barra crua está à parte).
    return cliente.put(f"/api/visoes/{quote(nome, safe='')}", json={"consulta": consulta})


def _apagar(cliente: TestClient, nome: str) -> Any:
    return cliente.delete(f"/api/visoes/{quote(nome, safe='')}")


def _visoes(cliente: TestClient) -> list[dict[str, str]]:
    resposta = cliente.get("/api/visoes")
    assert resposta.status_code == 200
    visoes: list[dict[str, str]] = resposta.json()
    return visoes


def _nomes(cliente: TestClient) -> list[str]:
    return [v["nome"] for v in _visoes(cliente)]


def _total(sessao: Session) -> int:
    return sessao.scalar(select(func.count()).select_from(VisaoSalva)) or 0


# ---------- salvar, listar, sobrescrever, apagar ----------


def test_sem_visoes_devolve_lista_vazia(ana: TestClient) -> None:
    assert _visoes(ana) == []


def test_salvar_e_listar_na_ordem_em_que_foram_criadas(ana: TestClient, sessao: Session) -> None:
    r = _salvar(ana, "Zona sul")
    assert _salvar(ana, "Abertos de SP", "uf=SP").status_code == 200

    assert r.status_code == 200
    assert r.json() == {"nome": "Zona sul", "consulta": CONSULTA}
    assert _visoes(ana) == [
        {"nome": "Zona sul", "consulta": CONSULTA},
        {"nome": "Abertos de SP", "consulta": "uf=SP"},
    ]
    gravada = sessao.get(VisaoSalva, ("sub-ana", "zona sul"))
    assert gravada is not None
    assert (gravada.nome, gravada.consulta, gravada.criada_em) == ("Zona sul", CONSULTA, AGORA)


def test_cada_usuario_so_ve_e_so_altera_as_suas(ana: TestClient, bia: TestClient) -> None:
    assert _salvar(ana, "Minha", "uf=SP").status_code == 200
    assert _salvar(bia, "Minha", "uf=PR").status_code == 200
    assert _salvar(bia, "Só da Bia", "novos=true").status_code == 200

    assert _visoes(ana) == [{"nome": "Minha", "consulta": "uf=SP"}]
    assert _nomes(bia) == ["Minha", "Só da Bia"]

    # Apagar pelo nome só alcança a do próprio usuário.
    assert _apagar(ana, "Só da Bia").status_code == 204
    assert _apagar(ana, "Minha").status_code == 204
    assert _visoes(ana) == []
    assert _visoes(bia) == [
        {"nome": "Minha", "consulta": "uf=PR"},
        {"nome": "Só da Bia", "consulta": "novos=true"},
    ]


def test_salvar_de_novo_sobrescreve_e_mantem_o_lugar(ana: TestClient, sessao: Session) -> None:
    _salvar(ana, "Primeira", "uf=SP")
    _salvar(ana, "Segunda", "uf=PR")

    r = _salvar(ana, "Primeira", "novos=true")

    assert r.status_code == 200
    assert _visoes(ana) == [
        {"nome": "Primeira", "consulta": "novos=true"},
        {"nome": "Segunda", "consulta": "uf=PR"},
    ]
    assert _total(sessao) == 2


def test_apagar_tira_a_visao_e_repetir_nao_e_erro(ana: TestClient) -> None:
    _salvar(ana, "Primeira")
    _salvar(ana, "Segunda")

    assert _apagar(ana, "Primeira").status_code == 204
    assert _nomes(ana) == ["Segunda"]
    assert _apagar(ana, "Primeira").status_code == 204
    assert _apagar(ana, "nunca existiu").status_code == 204
    # Nome que nem poderia ter sido gravado: também não existe.
    assert _apagar(ana, "x" * 41).status_code == 204
    assert _nomes(ana) == ["Segunda"]


@pytest.mark.parametrize("metodo", ["GET", "PUT", "DELETE"])
def test_sem_identidade_401(anonimo: TestClient, sessao: Session, metodo: str) -> None:
    url = "/api/visoes" if metodo == "GET" else "/api/visoes/Minha"
    r = anonimo.request(metodo, url, json={"consulta": CONSULTA})

    assert r.status_code == 401
    assert _total(sessao) == 0


# ---------- o nome ----------


def test_nome_de_40_caracteres_vale_e_de_41_e_422(ana: TestClient, sessao: Session) -> None:
    # O limite é em caracteres (acento não conta dobrado).
    assert _salvar(ana, "ã" * 40).status_code == 200

    r = _salvar(ana, "ã" * 41)

    assert r.status_code == 422
    assert r.json()["detail"] == "o nome da visão tem de ter de 1 a 40 caracteres"
    assert _total(sessao) == 1


@pytest.mark.parametrize("nome", ["", " ", "   ", "\t"])
def test_nome_vazio_422(ana: TestClient, sessao: Session, nome: str) -> None:
    r = _salvar(ana, nome)

    assert r.status_code == 422
    assert r.json()["detail"] == "o nome da visão tem de ter de 1 a 40 caracteres"
    assert _total(sessao) == 0


def test_nome_e_aparado_e_os_espacos_de_dentro_viram_um(ana: TestClient) -> None:
    # 40 caracteres depois de aparar: os espaços das pontas não contam.
    nome = "x" * 40
    assert _salvar(ana, f"  {nome}  ").json()["nome"] == nome
    assert _salvar(ana, "  Obras   de \t SP ").json()["nome"] == "Obras de SP"

    assert _nomes(ana) == [nome, "Obras de SP"]
    # O mesmo nome com outro espaçamento é a mesma visão.
    assert _salvar(ana, "Obras de  SP", "uf=PR").status_code == 200
    assert _visoes(ana)[1] == {"nome": "Obras de SP", "consulta": "uf=PR"}
    assert _apagar(ana, " Obras de SP ").status_code == 204
    assert _nomes(ana) == [nome]


def test_nome_com_acento_espaco_e_barra_vai_e_volta(ana: TestClient) -> None:
    nome = "Água & esgoto SP/PR 50% (reta final)?"

    assert _salvar(ana, nome).json()["nome"] == nome
    assert _nomes(ana) == [nome]
    assert _apagar(ana, nome).status_code == 204
    assert _visoes(ana) == []


def test_barra_no_nome_vale_crua_ou_codificada(ana: TestClient) -> None:
    """Como o id público dos editais: `/` e `%2F` chegam à mesma rota."""
    assert ana.put("/api/visoes/SP/PR", json={"consulta": "uf=SP"}).status_code == 200
    assert ana.put("/api/visoes/SP%2FPR", json={"consulta": "uf=PR"}).status_code == 200

    assert _visoes(ana) == [{"nome": "SP/PR", "consulta": "uf=PR"}]
    assert ana.delete("/api/visoes/SP/PR").status_code == 204
    assert _visoes(ana) == []


def test_maiusculas_e_acentos_decompostos_nao_fazem_outra_visao(
    ana: TestClient, sessao: Session
) -> None:
    """Maiúsculas e minúsculas não distinguem nomes; a grafia que fica é a da última gravação."""
    assert _salvar(ana, "Obras em SÃO PAULO", "uf=SP").status_code == 200

    # "ã" decomposto (a + til combinante) e outra caixa: é a mesma visão.
    r = _salvar(ana, "obras em sa\u0303o paulo", "uf=PR")

    assert r.status_code == 200
    assert r.json() == {"nome": "obras em são paulo", "consulta": "uf=PR"}
    assert _visoes(ana) == [{"nome": "obras em são paulo", "consulta": "uf=PR"}]
    assert _total(sessao) == 1
    assert _apagar(ana, "OBRAS EM SÃO PAULO").status_code == 204
    assert _visoes(ana) == []


def test_acento_distingue_nomes(ana: TestClient) -> None:
    _salvar(ana, "Agua")
    _salvar(ana, "Água")

    assert _nomes(ana) == ["Agua", "Água"]


@pytest.mark.parametrize("nome", ["com\x00nulo", "sino\x07", "esc\x1b[0m", "apaga\x7f"])
def test_nome_com_caractere_de_controle_422(ana: TestClient, sessao: Session, nome: str) -> None:
    r = _salvar(ana, nome)

    assert r.status_code == 422
    assert r.json()["detail"] == "o nome da visão tem caractere inválido"
    assert _total(sessao) == 0


@pytest.mark.parametrize("nome", [".", "..", " . ", " .. "])
def test_nome_ponto_e_ponto_ponto_422(ana: TestClient, sessao: Session, nome: str) -> None:
    """O navegador normaliza `/visoes/.` e `/visoes/..` antes de pedir: a visão com esse nome
    nunca mais seria aberta nem apagada pela tela."""
    # `%2E`: o cliente de teste também normalizaria o ponto cru.
    r = ana.put(
        f"/api/visoes/{quote(nome, safe='').replace('.', '%2E')}", json={"consulta": CONSULTA}
    )

    assert r.status_code == 422
    assert r.json()["detail"] == "o nome da visão não pode ser só ponto (“.” ou “..”)"
    assert _total(sessao) == 0


@pytest.mark.parametrize("nome", ["...", ".a", "a.", "v. 2", ". ."])
def test_nome_com_ponto_no_meio_de_outra_coisa_vale(ana: TestClient, nome: str) -> None:
    assert _salvar(ana, nome).json()["nome"] == nome


# ---------- a consulta ----------


@pytest.mark.parametrize(
    ("consulta", "normalizada"),
    [
        # Chaves na ordem fixa, seja qual for a de chegada.
        (
            "adiados=true&nao_vamos=true&triagem=sem&veredito=apto&novos=true"
            "&encerra_em_dias=20&uf=SP&linha=perdas",
            "linha=perdas&uf=SP&encerra_em_dias=20&novos=true&veredito=apto&triagem=sem"
            "&nao_vamos=true&adiados=true",
        ),
        # Valores repetidos na ordem do enum e sem duplicata.
        ("uf=PR&uf=SP&uf=PR", "uf=SP&uf=PR"),
        (
            "veredito=sem_analise&veredito=apto&triagem=sem&triagem=avaliando&triagem=sem",
            "veredito=apto&veredito=sem_analise&triagem=avaliando&triagem=sem",
        ),
        # Falso é o padrão: sai da consulta. Verdadeiro em qualquer grafia vira `true`.
        ("novos=false&nao_vamos=0&adiados=1", "adiados=true"),
        ("novos=True", "novos=true"),
        ("encerra_em_dias=0", "encerra_em_dias=0"),
        ("encerra_em_dias=007", "encerra_em_dias=7"),
        ("encerra_em_dias=365", "encerra_em_dias=365"),
        # O `?` da URL e os espaços das pontas não fazem parte.
        (" ?uf=SP ", "uf=SP"),
        ("uf=SP&", "uf=SP"),
        # Vazia: a lista sem filtro. Vale.
        ("", ""),
        ("?", ""),
    ],
)
def test_consulta_e_guardada_e_devolvida_normalizada(
    ana: TestClient, sessao: Session, consulta: str, normalizada: str
) -> None:
    r = _salvar(ana, "Minha", consulta)

    assert r.status_code == 200
    assert r.json() == {"nome": "Minha", "consulta": normalizada}
    assert _visoes(ana) == [{"nome": "Minha", "consulta": normalizada}]
    assert sessao.scalars(select(VisaoSalva.consulta)).all() == [normalizada]
    # O que foi guardado é uma consulta que a lista aceita.
    assert ana.get(f"/api/editais?{normalizada}").status_code == 200


@pytest.mark.parametrize(
    ("consulta", "detalhe"),
    [
        ("ordenar=valor", "a consulta da visão não aceita a chave 'ordenar'"),
        # Parâmetros da lista que não são filtro também ficam fora.
        ("ordenar=aderencia", "a consulta da visão não aceita a chave 'ordenar'"),
        ("uf=SP&todos=true", "a consulta da visão não aceita a chave 'todos'"),
        ("limite=10", "a consulta da visão não aceita a chave 'limite'"),
        ("ordem=prazo", "a consulta da visão não aceita a chave 'ordem'"),
        ("pagina=2", "a consulta da visão não aceita a chave 'pagina'"),
        ("UF=SP", "a consulta da visão não aceita a chave 'UF'"),
        ("=SP", "a consulta da visão não aceita a chave ''"),
        ("linha=asfalto", "valor inválido em 'linha' na consulta da visão"),
        ("linha=", "valor inválido em 'linha' na consulta da visão"),
        ("uf=SP&uf=RJ", "valor inválido em 'uf' na consulta da visão"),
        ("uf=sp", "valor inválido em 'uf' na consulta da visão"),
        ("uf=SP,PR", "valor inválido em 'uf' na consulta da visão"),
        ("veredito=talvez", "valor inválido em 'veredito' na consulta da visão"),
        ("triagem=todas", "valor inválido em 'triagem' na consulta da visão"),
        ("encerra_em_dias=366", "valor inválido em 'encerra_em_dias' na consulta da visão"),
        ("encerra_em_dias=-1", "valor inválido em 'encerra_em_dias' na consulta da visão"),
        ("encerra_em_dias=sete", "valor inválido em 'encerra_em_dias' na consulta da visão"),
        ("encerra_em_dias=", "valor inválido em 'encerra_em_dias' na consulta da visão"),
        ("novos=sim", "valor inválido em 'novos' na consulta da visão"),
        ("novos", "valor inválido em 'novos' na consulta da visão"),
        ("adiados=2", "valor inválido em 'adiados' na consulta da visão"),
        # Chave de um valor só repetida: a visão não adivinha qual vale.
        ("linha=perdas&linha=redes", "a chave 'linha' aparece mais de uma vez na consulta"),
        ("novos=true&novos=false", "a chave 'novos' aparece mais de uma vez na consulta"),
        ("uf=SP&" * 400, "a consulta da visão é longa demais"),
    ],
)
def test_consulta_invalida_422_em_portugues(
    ana: TestClient, sessao: Session, consulta: str, detalhe: str
) -> None:
    r = _salvar(ana, "Minha", consulta)

    assert r.status_code == 422
    assert r.json()["detail"] == detalhe
    assert _total(sessao) == 0


@pytest.mark.parametrize(
    "consulta",
    [
        "linha=perdas",
        "linha=asfalto",
        "linha=",
        "uf=SP&uf=PR",
        "uf=RJ",
        "uf=sp",
        "encerra_em_dias=0",
        "encerra_em_dias=365",
        "encerra_em_dias=366",
        "encerra_em_dias=-1",
        "encerra_em_dias=7.0",
        "encerra_em_dias=7.5",
        "encerra_em_dias=%207",
        "encerra_em_dias=",
        "novos=true",
        "novos=1",
        "novos=on",
        "novos=yes",
        "novos=sim",
        "novos=",
        "novos",
        "veredito=apto&veredito=sem_analise",
        "veredito=talvez",
        "triagem=sem&triagem=nao_vamos",
        "triagem=todas",
        "nao_vamos=false",
        "nao_vamos=nao",
        "adiados=true",
        "adiados=2",
    ],
)
def test_consulta_vale_na_visao_se_e_so_se_vale_na_lista(ana: TestClient, consulta: str) -> None:
    """As regras são as de `GET /api/editais`, não uma cópia: a visão só guarda o que a lista
    aceita, e aceita tudo o que a lista aceita nessas chaves."""
    na_lista = ana.get(f"/api/editais?{consulta}").status_code
    na_visao = _salvar(ana, "Minha", consulta).status_code

    assert na_lista in (200, 422)
    assert na_visao == na_lista


@pytest.mark.parametrize("corpo", [{}, {"consulta": None}, {"consulta": 7}, {"consulta": ["a"]}])
def test_corpo_sem_consulta_em_texto_422(
    ana: TestClient, sessao: Session, corpo: dict[str, Any]
) -> None:
    assert ana.put("/api/visoes/Minha", json=corpo).status_code == 422
    assert _total(sessao) == 0


# ---------- o teto ----------


def test_a_11a_visao_e_409_e_sobrescrever_com_10_gravadas_vale(
    ana: TestClient, bia: TestClient, sessao: Session
) -> None:
    for n in range(10):
        assert _salvar(ana, f"Visão {n}").status_code == 200

    r = _salvar(ana, "Visão 10")

    assert r.status_code == 409
    assert r.json()["detail"] == (
        "você já tem 10 visões salvas: exclua alguma antes de salvar outra"
    )
    assert len(_visoes(ana)) == 10
    # Sobrescrever uma das dez (também com outra caixa) não é a 11ª.
    assert _salvar(ana, "Visão 3", "uf=PR").status_code == 200
    assert _salvar(ana, "VISÃO 4", "uf=PR").status_code == 200
    assert len(_visoes(ana)) == 10
    # O teto é de cada usuário.
    assert _salvar(bia, "Visão 10").status_code == 200
    # Apagou uma, cabe outra.
    assert _apagar(ana, "Visão 0").status_code == 204
    assert _salvar(ana, "Visão 10").status_code == 200
    assert _nomes(ana)[-1] == "Visão 10"
    assert _nomes(ana)[:2] == ["Visão 1", "Visão 2"]
    assert _total(sessao) == 11


def test_nome_ou_consulta_invalidos_com_o_teto_cheio_continuam_422(ana: TestClient) -> None:
    for n in range(10):
        _salvar(ana, f"Visão {n}")

    assert _salvar(ana, "x" * 41).status_code == 422
    assert _salvar(ana, "Outra", "ordenar=valor").status_code == 422


# ---------- o log ----------


def test_log_leva_so_o_sub(ana: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="radar.api.app"):
        assert _salvar(ana, "Segredo da empresa", "uf=SP").status_code == 200
        assert _apagar(ana, "Segredo da empresa").status_code == 204

    eventos = [r for r in caplog.records if r.name == "radar.api.app"]
    assert [r.getMessage() for r in eventos] == ["visao_salva", "visao_apagada"]
    for registro in eventos:
        assert registro.__dict__["sub"] == "sub-ana"
        campos = " ".join(str(v) for v in registro.__dict__.values())
        assert "Segredo" not in campos
        assert "ana@exemplo.com" not in campos
        assert "uf=SP" not in campos


def test_criadas_no_mesmo_instante_saem_pela_ordem_do_nome(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
) -> None:
    parado = _cliente(sessao, config_filtro, _Relogio(), Identidade("sub-ana", "ana@exemplo.com"))
    for nome in ("beta", "Alfa", "gama"):
        assert _salvar(parado, nome).status_code == 200

    assert _nomes(parado) == ["Alfa", "beta", "gama"]
