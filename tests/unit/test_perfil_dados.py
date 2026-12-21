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
