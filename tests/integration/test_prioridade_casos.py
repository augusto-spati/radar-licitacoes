"""Casos de prioridade compartilhados com o front (o back-end é a referência)."""

import copy
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import null, select
from sqlalchemy.orm import Session

from radar.analise.modelos import AnaliseEdital
from radar.editais import (
    Criterios,
    criterios_disponiveis,
    filtrar,
    registrar,
    resolver_prioridade,
)
from radar.editais.filtro import _colunas_analise, _ordenacao, _origem, valor_efetivo
from radar.editais.modelos import Edital

RAIZ = Path(__file__).resolve().parent.parent.parent
CASOS: dict[str, Any] = json.loads(
    (RAIZ / "frontend" / "src" / "dados" / "casos-prioridade.json").read_text(encoding="utf-8")
)
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
AGORA = datetime.fromisoformat(CASOS["agora"])
UF_SEDE: str = CASOS["perfil"]["uf_sede"]
VALOR_MAXIMO = Decimal(CASOS["perfil"]["valor_maximo_obra"])
MODELO = "m"
UFS = sorted({e["uf"] for e in CASOS["editais"] if e["uf"] is not None})
CRITERIOS = Criterios(linhas={"perdas": ["vazamento"]}, ufs=UFS, modalidades=[6])


def _registro(edital: dict[str, Any]) -> dict[str, Any]:
    registro = copy.deepcopy(AMOSTRA)
    registro["numeroControlePNCP"] = edital["id"]
    registro["objetoCompra"] = "Conserto de vazamento"
    registro["unidadeOrgao"]["ufSigla"] = edital["uf"]
    registro["dataEncerramentoProposta"] = edital["encerramento"]
    registro["valorTotalEstimado"] = None if edital["valor"] is None else float(edital["valor"])
    registro["situacaoCompraId"] = 1
    return registro


def _analise(id_na_fonte: str, veredito: str) -> AnaliseEdital:
    return AnaliseEdital(
        fonte="pncp",
        id_na_fonte=id_na_fonte,
        modelo=MODELO,
        versao_prompt="v1",
        hash_documentos="h",
        veredito=veredito,
        incompleta=False,
        exigencias={},
        comparacao={"itens": []},
        trechos=0,
        trechos_invalidos=0,
        achados_descartados=0,
        truncado=False,
        tokens_entrada=0,
        tokens_saida=0,
        custo_usd=Decimal("0"),
        criada_em=AGORA,
    )


def _gravar_editais(sessao: Session) -> None:
    registrar(sessao, [_registro(e) for e in CASOS["editais"]])
    for edital in CASOS["editais"]:
        if edital["veredito"] is not None:
            sessao.add(_analise(edital["id"], edital["veredito"]))
    sessao.flush()


@pytest.mark.parametrize("caso", CASOS["ordenacao"], ids=lambda c: c["nome"])
def test_ordenacao_dos_casos_compartilhados(sessao: Session, caso: dict[str, Any]) -> None:
    _gravar_editais(sessao)
    considerar = caso["considerar_veredito"]
    teto = None if caso.get("sem_teto") else VALOR_MAXIMO
    prioridade = resolver_prioridade(caso["ordem"], considerar, UF_SEDE, teto)
    modelo = MODELO if considerar else None

    # A ordem inteira, direto sobre a tabela: `filtrar` corta UF nula pelo filtro de UF.
    _, lateral = _colunas_analise(modelo)
    veredito: Any = null() if lateral is None else lateral.c.veredito
    consulta = (
        select(Edital.id_na_fonte)
        .select_from(_origem(lateral))
        .order_by(*_ordenacao(prioridade, AGORA, veredito, valor_efetivo(lateral)))
    )
    assert list(sessao.scalars(consulta)) == caso["esperado"]

    # Por `filtrar`, a mesma ordem para os que passam no filtro (UF não nula).
    editais = filtrar(
        sessao,
        CRITERIOS,
        AGORA,
        somente_abertos=False,
        limite=None,
        modelo_analise=modelo,
        prioridade=prioridade,
    )
    sem_uf = {e["id"] for e in CASOS["editais"] if e["uf"] is None}
    assert [e.id_na_fonte for e in editais] == [i for i in caso["esperado"] if i not in sem_uf]


@pytest.mark.parametrize("caso", CASOS["validacao"], ids=lambda c: c["nome"])
def test_validacao_dos_casos_compartilhados(caso: dict[str, Any]) -> None:
    disponiveis = caso["disponiveis"]
    argumentos = (
        caso["ordem"],
        "aderencia" in disponiveis,
        UF_SEDE if "local" in disponiveis else None,
        None if caso.get("sem_teto") else VALOR_MAXIMO,
    )
    assert list(criterios_disponiveis(*argumentos[1:])) == disponiveis
    if caso["erro"] is None:
        assert list(resolver_prioridade(*argumentos).ordem) == caso["resolvida"]
        return
    mensagem = {"repetido": "critério repetido", "indisponivel": "critério indisponível"}
    with pytest.raises(ValueError, match=mensagem[caso["erro"]]):
        resolver_prioridade(*argumentos)
