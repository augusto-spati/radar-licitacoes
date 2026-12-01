"""Bateria de armadilhas (evals/casos): a expectativa por valor (`esperado`) e a validação dos
casos. Sem IA: as exigências são montadas à mão."""

import json
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from radar.analise.evals import CasoEval, conferir_caso, validar_gabaritos
from radar.analise.exigencias import (
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    ItemRisco,
    PrazoProcesso,
    ValorEvidencia,
)

RAIZ = Path(__file__).resolve().parents[2]
EVALS = RAIZ / "evals"


def _caso(esperado: list[dict[str, object]], **extra: object) -> CasoEval:
    return CasoEval.model_validate(
        {"nome": "x", "origem": "o", "observacoes": "o", "paginas": ["p"], "esperado": esperado}
        | extra
    )


def _cat(valor: str) -> CategoriaEvidencia:
    return CategoriaEvidencia(valor=valor, trecho="t", pagina=1)


def _valor(numero: str | None) -> ValorEvidencia:
    return ValorEvidencia(numero=None if numero is None else Decimal(numero), trecho="t", pagina=1)


def _atestado(quantidade: str | None, unidade: str | None) -> Atestado:
    return Atestado(
        descricao="d",
        quantidade=None if quantidade is None else Decimal(quantidade),
        unidade=unidade,
        trecho="t",
        pagina=1,
    )


# --- categóricos ----------------------------------------------------------------------------


def test_consorcio_vedado_passa_e_ausente_falha() -> None:
    caso = _caso([{"campo": "consorcio", "valor": "vedado"}])
    assert conferir_caso(caso, Exigencias(consorcio=_cat("vedado"))) == []
    assert conferir_caso(caso, Exigencias()) == ["consorcio valor=vedado: 0 < 1 (devolvido: nada)"]
    assert conferir_caso(caso, Exigencias(consorcio=_cat("permitido"))) == [
        "consorcio valor=vedado: 0 < 1 (devolvido: valor=permitido)"
    ]


def test_consorcio_nao_permitido_aceita_vedado_e_ausente() -> None:
    caso = _caso([{"campo": "consorcio", "valor": "permitido", "maximo": 0}])
    assert conferir_caso(caso, Exigencias()) == []
    assert conferir_caso(caso, Exigencias(consorcio=_cat("vedado"))) == []
    assert conferir_caso(caso, Exigencias(consorcio=_cat("permitido"))) == [
        "consorcio valor=permitido: 1 > 0 (devolvido: valor=permitido)"
    ]


def test_valor_em_lista_e_um_dos_valores() -> None:
    caso = _caso([{"campo": "me_epp", "valor": ["exclusiva", "cota"]}])
    assert conferir_caso(caso, Exigencias(me_epp=_cat("cota"))) == []
    assert conferir_caso(caso, Exigencias(me_epp=_cat("ampla")))


def test_texto_compara_sem_acento_e_sem_caixa() -> None:
    caso = _caso([{"campo": "municipio_execucao", "valor": "Altônia"}])
    assert conferir_caso(caso, Exigencias(municipio_execucao=_cat("ALTONIA"))) == []


# --- escalares --------------------------------------------------------------------------------


def test_garantia_com_numero_na_tolerancia() -> None:
    caso = _caso([{"campo": "garantia_contratual_percentual", "numero": 5}])
    assert conferir_caso(caso, Exigencias(garantia_contratual_percentual=_valor("5.00"))) == []
    assert conferir_caso(caso, Exigencias(garantia_contratual_percentual=_valor("0"))) == [
        "garantia_contratual_percentual numero=5: 0 < 1 (devolvido: numero=0)"
    ]
    assert conferir_caso(caso, Exigencias(garantia_contratual_percentual=_valor(None)))
    assert conferir_caso(caso, Exigencias())


def test_numero_min_e_max() -> None:
    # A garantia de proposta em reais lida como percentual (15509 "%"): nenhum valor >= 100.
    caso = _caso([{"campo": "garantia_proposta_percentual", "numero_min": 100, "maximo": 0}])
    assert conferir_caso(caso, Exigencias()) == []
    assert conferir_caso(caso, Exigencias(garantia_proposta_percentual=_valor("1"))) == []
    assert conferir_caso(caso, Exigencias(garantia_proposta_percentual=_valor("15509.2")))
    caso = _caso([{"campo": "garantia_proposta_percentual", "numero_max": 10}])
    assert conferir_caso(caso, Exigencias(garantia_proposta_percentual=_valor("1"))) == []
    # Número nulo não passa em limite numérico.
    assert conferir_caso(caso, Exigencias(garantia_proposta_percentual=_valor(None)))


def test_nulo_esperado() -> None:
    caso = _caso([{"campo": "garantia_contratual_percentual", "numero": None, "maximo": 0}])
    assert conferir_caso(caso, Exigencias(garantia_contratual_percentual=_valor("5"))) == []
    assert conferir_caso(caso, Exigencias(garantia_contratual_percentual=_valor(None)))


# --- listas -----------------------------------------------------------------------------------


def test_atestado_compara_quantidade_na_unidade_canonica() -> None:
    caso = _caso([{"campo": "atestados", "quantidade": 75.74, "unidade": "m"}])
    assert conferir_caso(caso, Exigencias(atestados=[_atestado("0.07574", "km")])) == []
    assert conferir_caso(caso, Exigencias(atestados=[_atestado("75.74", "metros")])) == []
    assert conferir_caso(caso, Exigencias(atestados=[_atestado(None, "m")])) == [
        "atestados quantidade=75.74 unidade=m: 0 < 1 (devolvido: quantidade=None unidade=km)"
    ]


def test_atestado_quantidade_min_e_contagem() -> None:
    caso = _caso([{"campo": "atestados", "quantidade_min": 1, "minimo": 2}])
    dois = Exigencias(
        atestados=[_atestado("8", "un"), _atestado("41", "un"), _atestado(None, None)]
    )
    assert conferir_caso(caso, dois) == []
    um = Exigencias(atestados=[_atestado("8", "un"), _atestado("0", "un")])
    assert conferir_caso(caso, um)


def test_quantidade_um_atestado_nao_e_quantidade_do_servico() -> None:
    caso = _caso([{"campo": "atestados", "quantidade": 1, "maximo": 0}])
    assert conferir_caso(caso, Exigencias(atestados=[_atestado(None, None)])) == []
    assert conferir_caso(caso, Exigencias(atestados=[_atestado("1", "un")]))


def test_indices_contabeis() -> None:
    caso = _caso(
        [
            {"campo": "indices_contabeis", "indice": i, "operador": ">=", "numero": 1}
            for i in ("lc", "lg")
        ]
    )
    lc = IndiceContabil(indice="lc", operador=">=", numero=Decimal(1), trecho="t", pagina=1)
    assert conferir_caso(caso, Exigencias(indices_contabeis=[lc])) == [
        "indices_contabeis indice=lg operador=>= numero=1: 0 < 1 "
        "(devolvido: indice=lc operador=>= numero=1)"
    ]


def test_riscos_por_campo() -> None:
    caso = _caso([{"campo": "riscos.bdi_referencia", "maximo": 0}])
    pagamento = ItemRisco(campo="pagamento", numero=Decimal(30), trecho="t", pagina=1)
    bdi = ItemRisco(campo="bdi_referencia", numero=Decimal(32), trecho="t", pagina=1)
    assert conferir_caso(caso, Exigencias(riscos=[pagamento])) == []
    assert conferir_caso(caso, Exigencias(riscos=[pagamento, bdi])) == [
        "riscos.bdi_referencia: 1 > 0 (devolvido: 1 item)"
    ]


def test_prazo_de_impugnacao_e_hora_da_sessao() -> None:
    caso = _caso(
        [
            {"campo": "prazos_processo", "tipo": "impugnacao", "dias_antes": 3},
            {"campo": "prazos_processo", "tipo": "sessao", "data": "2026-12-17", "hora": "10:00"},
        ]
    )
    impugnacao = PrazoProcesso(
        tipo="impugnacao", dias_antes=3, dias_uteis=True, trecho="t", pagina=1
    )
    sessao = PrazoProcesso(
        tipo="sessao", data=date(2026, 12, 17), hora="10:00", trecho="t", pagina=1
    )
    assert conferir_caso(caso, Exigencias(prazos_processo=[impugnacao, sessao])) == []
    sem_hora = sessao.model_copy(update={"hora": None})
    assert len(conferir_caso(caso, Exigencias(prazos_processo=[sem_hora]))) == 2


def test_extras_auditados() -> None:
    caso = _caso([{"campo": "soma_em_consorcio", "maximo": 0}, {"campo": "orcamento_sigiloso"}])
    assert conferir_caso(caso, Exigencias(orcamento_sigiloso=_cat("sigiloso"))) == []
    soma = Exigencias(soma_em_consorcio=[_cat("patrimonio_liquido_minimo")])
    assert conferir_caso(caso, soma) == [
        "soma_em_consorcio: 1 > 0 (devolvido: 1 item)",
        "orcamento_sigiloso: 0 < 1 (devolvido: nada)",
    ]


def test_maximo_e_minimo_antigos_continuam() -> None:
    caso = CasoEval.model_validate(
        {
            "nome": "x",
            "origem": "o",
            "observacoes": "o",
            "paginas": ["p"],
            "maximo": {"atestados": 0},
        }
    )
    assert caso.esperado == []
    assert conferir_caso(caso, Exigencias(atestados=[_atestado("5", "%")]))[0].startswith(
        "atestados: 1 > 0"
    )


# --- validação --------------------------------------------------------------------------------


def _raiz(tmp_path: Path, caso: dict[str, object]) -> Path:
    raiz = tmp_path / "evals"
    (raiz / "casos").mkdir(parents=True)
    shutil.copytree(EVALS / "gabarito", raiz / "gabarito")
    shutil.copytree(EVALS / "referencia", raiz / "referencia")
    shutil.copytree(EVALS / "textos", raiz / "textos")
    base = {"nome": "x", "origem": "o", "observacoes": "o", "paginas": ["p"]}
    (raiz / "casos" / "x.json").write_text(json.dumps(base | caso), encoding="utf-8")
    return raiz


def _erros_do_caso(raiz: Path) -> list[str]:
    return [e for e in validar_gabaritos(raiz) if e.startswith("casos/")]


@pytest.mark.parametrize(
    ("esperado", "erro"),
    [
        ([{"campo": "consorsio", "valor": "vedado"}], "campo desconhecido consorsio"),
        ([{"campo": "riscos.bdi", "maximo": 0}], "campo desconhecido riscos.bdi"),
        ([{"campo": "consorcio", "numero": 1}], "consorcio não tem numero"),
        ([{"campo": "atestados", "quantidade_minn": 1}], "atestados não tem quantidade_minn"),
        ([{"campo": "consorcio", "minimo": 2, "maximo": 1}], "minimo maior que maximo"),
        ([{"campo": "consorcio", "maximo": -1}], "limite negativo"),
        ([{"campo": "atestados", "quantidade_min": "muito"}], "quantidade_min precisa de número"),
    ],
)
def test_validacao_do_esperado(tmp_path: Path, esperado: list[object], erro: str) -> None:
    erros = _erros_do_caso(_raiz(tmp_path, {"esperado": esperado}))
    assert len(erros) == 1 and erro in erros[0], erros


def test_esperado_sozinho_basta(tmp_path: Path) -> None:
    raiz = _raiz(tmp_path, {"esperado": [{"campo": "consorcio", "valor": "vedado"}]})
    assert _erros_do_caso(raiz) == []
    raiz = _raiz(tmp_path / "b", {})
    assert _erros_do_caso(raiz) == ["casos/x.json: sem maximo, minimo nem esperado"]


def test_texto_do_conjunto_teste_da_referencia_tambem_e_barrado(tmp_path: Path) -> None:
    # sanepar~OE-307/26 é do conjunto teste só na referência (não tem gabarito à mão).
    raiz = _raiz(tmp_path, {"edital": "sanepar~OE-307/26", "esperado": [{"campo": "consorcio"}]})
    assert _erros_do_caso(raiz) == ["casos/x.json: texto do conjunto teste (sanepar~OE-307/26)"]


def test_pagina_do_caso_precisa_ser_do_texto_do_edital(tmp_path: Path) -> None:
    edital = "sanepar~OE-299/26"
    texto = json.loads((EVALS / "textos" / "sanepar_OE-299_26.json").read_text("utf-8"))
    pagina = texto["paginas"][4]
    esperado = [{"campo": "consorcio", "valor": "vedado"}]
    raiz = _raiz(tmp_path, {"edital": edital, "paginas": [pagina], "esperado": esperado})
    assert _erros_do_caso(raiz) == []
    editada = pagina.replace("consórcio", "consorcio")
    raiz = _raiz(tmp_path / "b", {"edital": edital, "paginas": [editada], "esperado": esperado})
    assert _erros_do_caso(raiz) == [
        "casos/x.json: página 1 não é cópia de nenhuma página de textos/sanepar_OE-299_26.json"
    ]
