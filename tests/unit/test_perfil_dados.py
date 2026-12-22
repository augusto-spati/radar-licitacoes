"""`DadosPerfil`: o perfil sem o `exemplo`, o esquema único do TOML, do banco e da API."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from radar.analise import DadosPerfil, Perfil, carregar_perfil, dados_do_perfil, perfil_dos_dados

RAIZ = Path(__file__).resolve().parents[2]
EXEMPLO = carregar_perfil(RAIZ / "config" / "perfil.toml")
MINIMO: dict[str, Any] = {
    "porte": "epp",
    "garantia_maxima_percentual": "5",
    "faz_visita_tecnica": True,
    "depende_de_consorcio": False,
    "documentos": ["certidao_federal"],
}


def test_dados_tem_todos_os_campos_do_perfil_menos_exemplo() -> None:
    assert set(DadosPerfil.model_fields) == set(Perfil.model_fields) - {"exemplo"}
    assert issubclass(Perfil, DadosPerfil)


@pytest.mark.parametrize("campo", sorted(DadosPerfil.model_fields))
def test_ida_e_volta_do_perfil_de_exemplo_campo_a_campo(campo: str) -> None:
    """TOML -> Perfil -> DadosPerfil -> JSON (o que vai ao banco e à API) -> Perfil."""
    em_json = json.loads(json.dumps(dados_do_perfil(EXEMPLO).model_dump(mode="json")))
    de_volta = perfil_dos_dados(DadosPerfil.model_validate(em_json))

    assert getattr(de_volta, campo) == getattr(EXEMPLO, campo)
    assert "exemplo" not in em_json


def test_o_exemplo_do_repositorio_preenche_o_que_a_ida_e_volta_confere() -> None:
    # Sem isto a ida e volta compararia None com None nos blocos aninhados.
    assert EXEMPLO.exemplo is True
    assert len(EXEMPLO.atestados) == 4
    assert EXEMPLO.aderencia is not None and len(EXEMPLO.aderencia.bases) == 2
    assert EXEMPLO.indices_contabeis.lg is not None
    assert EXEMPLO.qualificacoes and EXEMPLO.documentos


def test_perfil_dos_dados_nunca_e_de_exemplo() -> None:
    assert perfil_dos_dados(dados_do_perfil(EXEMPLO)).exemplo is False
    # `exemplo` a mais na entrada é ignorado: o campo não existe em DadosPerfil.
    assert "exemplo" not in DadosPerfil.model_validate({**MINIMO, "exemplo": True}).model_dump()


@pytest.mark.parametrize(
    ("mudanca", "onde"),
    [
        ({"capital_social": "-1"}, ("capital_social",)),
        ({"porte": "grande"}, ("porte",)),
        ({"uf_sede": "sp"}, ("uf_sede",)),
        ({"subcontratacao_percentual": "101"}, ("subcontratacao_percentual",)),
        ({"documentos": ["certidao_federal", "alvara_inventado"]}, ("documentos",)),
        ({"qualificacoes": ["registro_inventado"]}, ("qualificacoes",)),
        (
            {"atestados": [{"termos": ["vazamento"], "quantidade": "1", "unidade": "km"}]},
            ("atestados", 0, "descricao"),
        ),
        (
            {
                "atestados": [
                    {"descricao": "  ", "termos": ["vazamento"], "quantidade": "1", "unidade": "km"}
                ]
            },
            ("atestados", 0, "descricao"),
        ),
    ],
)
def test_campo_invalido_diz_onde(mudanca: dict[str, Any], onde: tuple[str | int, ...]) -> None:
    with pytest.raises(ValidationError) as erro:
        DadosPerfil.model_validate({**MINIMO, **mudanca})

    assert [e["loc"] for e in erro.value.errors()] == [onde]


@pytest.mark.parametrize(
    ("mudanca", "caminho"),
    [
        ({"documentos": ["certidao\u0000federal"]}, "documentos.0"),
        (
            {
                "atestados": [
                    {"descricao": "a\ud800b", "termos": ["x"], "quantidade": "1", "unidade": "km"}
                ]
            },
            "atestados.0.descricao",
        ),
        ({"aderencia": {"linhas": {"re\u0000des": 0.5}}}, "aderencia.linhas"),
        ({"aderencia": {"ajustes": {"geografia": {"nota": "a\u0000"}}}}, "aderencia.ajustes"),
    ],
)
def test_caractere_que_o_banco_nao_guarda_e_recusado(mudanca: dict[str, Any], caminho: str) -> None:
    with pytest.raises(ValidationError) as erro:
        DadosPerfil.model_validate({**MINIMO, **mudanca})

    [unico] = erro.value.errors()
    assert unico["loc"] == ()
    assert unico["msg"].endswith("o texto tem caractere inválido")
    assert caminho in unico["msg"]


def test_numero_nao_finito_e_recusado() -> None:
    with pytest.raises(ValidationError, match="número inválido"):
        DadosPerfil.model_validate({**MINIMO, "aderencia": {"pesos": {"valor": float("nan")}}})


def test_patrimonio_liquido_negativo_vale() -> None:
    # Patrimônio líquido negativo existe (passivo a descoberto): não é erro de digitação.
    dados = DadosPerfil.model_validate({**MINIMO, "patrimonio_liquido": "-10"})
    assert dados.patrimonio_liquido == -10


# ---------- limites de número e de tamanho ----------

_ATESTADO: dict[str, Any] = {
    "descricao": "Rede",
    "termos": ["rede"],
    "quantidade": "1",
    "unidade": "km",
}
_BASE: dict[str, Any] = {"nome": "Sede", "municipio": "Campinas", "uf": "SP"}


def _fundo(niveis: int) -> dict[str, Any]:
    raiz: dict[str, Any] = {}
    atual = raiz
    for _ in range(niveis):
        atual["a"] = {}
        atual = atual["a"]
    return raiz


@pytest.mark.parametrize(
    "mudanca",
    [
        {"capital_social": "1e999999999"},
        {"capital_social": "1e-999999999"},
        {"capital_social": "0." + "1" * 60},
        {"capital_social": "10000000000001"},
        {"patrimonio_liquido": "-10000000000001"},
        {"patrimonio_liquido": "-1e999999999"},
        {"valor_maximo_obra": "-1"},
        {"valor_maximo_obra": "1e14"},
        {"garantia_maxima_percentual": "100.01"},
        {"garantia_maxima_percentual": "-1"},
        {"indices_contabeis": {"lg": "1000001"}},
        {"indices_contabeis": {"eg": "-1e-999999999"}},
        {"atestados": [{**_ATESTADO, "quantidade": "-1"}]},
        {"atestados": [{**_ATESTADO, "quantidade": "1000000000001"}]},
        {"atestados": [{**_ATESTADO, "quantidade": "1e999999999"}]},
        {"atestados": [{**_ATESTADO, "descricao": "x" * 2001}]},
        {"atestados": [{**_ATESTADO, "unidade": "x" * 201}]},
        {"atestados": [{**_ATESTADO, "termos": ["t"] * 51}]},
        {"atestados": [{**_ATESTADO, "termos": ["x" * 201]}]},
        {"atestados": [_ATESTADO] * 501},
        {"documentos": ["certidao_federal"] * 51},
        {"qualificacoes": ["registro_crea"] * 51},
        {"aderencia": {"bases": [_BASE] * 101}},
        {"aderencia": {"bases": [{**_BASE, "nome": "x" * 201}]}},
        {"aderencia": {"bases": [{**_BASE, "municipio": "x" * 201}]}},
        {"aderencia": {"bases": [{**_BASE, "raio_km": 20001}]}},
        {"aderencia": {"bases": [{"nome": "Sede", "lat": 91, "lon": 0}]}},
        {"aderencia": {"raio_km": 20001}},
        {"aderencia": {"valor_max": "1e14"}},
        {"aderencia": {"valor_min": "-1"}},
        {"aderencia": {"tipos_cliente": ["prefeitura"] * 51}},
        {"aderencia": {"linhas": {f"l{i}": 0.5 for i in range(51)}}},
        {"aderencia": {"linhas": {"x" * 201: 0.5}}},
        {"aderencia": {"pesos": {"valor": 1e7}}},
        {"aderencia": {"ajustes": {"geografia": {f"k{i}": 1 for i in range(51)}}}},
        {"aderencia": {"ajustes": {"geografia": {"lista": list(range(600))}}}},
        {"aderencia": {"ajustes": {"geografia": _fundo(10)}}},
        {"aderencia": {"ajustes": {"geografia": _fundo(400)}}},
    ],
)
def test_fora_dos_limites_e_recusado_sem_estourar(mudanca: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        DadosPerfil.model_validate({**MINIMO, **mudanca})


@pytest.mark.parametrize(
    "mudanca",
    [
        {"capital_social": "0"},
        {"capital_social": "10000000000000"},
        {"capital_social": "1E+6"},
        {"capital_social": 1234567.89},
        {"patrimonio_liquido": "-10000000000000"},
        {"garantia_maxima_percentual": "0"},
        {"garantia_maxima_percentual": "100"},
        {"garantia_maxima_percentual": 5.5},
        {"indices_contabeis": {"lg": "1.80", "eg": "-0.42"}},
        {"atestados": [{**_ATESTADO, "quantidade": "0"}]},
        {"atestados": [{**_ATESTADO, "quantidade": "1500.75"}]},
        {"atestados": [{**_ATESTADO, "quantidade": "1000000000000"}]},
        {"atestados": [{**_ATESTADO, "descricao": "x" * 2000, "termos": ["t"] * 50}]},
        {"atestados": [_ATESTADO] * 500},
        {"aderencia": {"bases": [{**_BASE, "raio_km": 20000}] * 100}},
        {"aderencia": {"ajustes": {"geografia": {"longe_grande": 0.5, "faixas": {"a": [1, 2]}}}}},
        {"aderencia": {"pesos": {"valor": 15}, "linhas": {"redes": 0.6}}},
    ],
)
def test_nos_limites_e_aceito(mudanca: dict[str, Any]) -> None:
    DadosPerfil.model_validate({**MINIMO, **mudanca})


def test_perfil_aceito_formata_sem_estourar() -> None:
    dados = DadosPerfil.model_validate(
        {**MINIMO, "capital_social": "1E+13", "patrimonio_liquido": "-1E+13"}
    )
    assert f"{dados.capital_social:,.2f}" == "10,000,000,000,000.00"


# ---------- erro de validação sem o valor ----------


def test_perfil_do_arquivo_invalido_levanta_erro_sem_o_valor() -> None:
    from radar.analise import PerfilInvalido, ler_perfil

    toml = (RAIZ / "config" / "perfil.toml").read_text(encoding="utf-8")
    ruim = toml.replace("capital_social = 1000000", "capital_social = -987654321")
    ruim = ruim.replace('"certidao_federal",', '"alvara_secreto_da_empresa",')

    with pytest.raises(PerfilInvalido) as erro:
        ler_perfil(ruim.encode())

    texto = str(erro.value)
    assert "capital_social (greater_than_equal)" in texto
    assert "documentos (value_error)" in texto
    assert "987654321" not in texto and "alvara_secreto" not in texto
    # Sem a exceção do pydantic encadeada: o traceback dela traria `input_value`.
    assert erro.value.__cause__ is None and erro.value.__suppress_context__ is True
    assert erro.value.problemas == [
        ("capital_social", "greater_than_equal"),
        ("documentos", "value_error"),
    ]
