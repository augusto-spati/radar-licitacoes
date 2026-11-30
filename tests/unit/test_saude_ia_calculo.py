from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from radar.analise.pipeline import ZIP_SEM_DOCUMENTO_UTIL
from radar.analise.saude import (
    TODAS,
    AnaliseGravada,
    calcular,
    cobertura_de_leitura,
    para_texto,
)
from radar.api.modelos import saude_ia_out

AGORA = datetime(2026, 11, 29, 12, tzinfo=UTC)


def _analise(
    fonte: str,
    id_na_fonte: str,
    dias_atras: float,
    veredito: str = "apto",
    versao: str = "v2",
    custo: str = "0.01",
    exigencias: dict[str, Any] | None = None,
    itens: list[dict[str, Any]] | None = None,
    **outros: Any,
) -> AnaliseGravada:
    valores: dict[str, Any] = {
        "incompleta": False,
        "truncado": False,
        "trechos": 4,
        "trechos_invalidos": 0,
        "achados_descartados": 0,
        **outros,
    }
    return AnaliseGravada(
        fonte=fonte,
        id_na_fonte=id_na_fonte,
        versao_prompt=versao,
        veredito=veredito,
        custo_usd=Decimal(custo),
        exigencias=exigencias or {},
        comparacao={"itens": itens or []},
        criada_em=AGORA - timedelta(days=dias_atras),
        **valores,
    )


def test_cobertura_ignora_zip_sem_documento_util() -> None:
    docs = [("extraido", None), ("sem_texto", None), ("nao_pdf", ZIP_SEM_DOCUMENTO_UTIL)]
    assert cobertura_de_leitura(docs) == (1, 2)
    assert cobertura_de_leitura([("nao_pdf", "planilha")]) == (0, 1)
    assert cobertura_de_leitura([]) == (0, 0)


def test_janela_fonte_veredito_e_custo() -> None:
    ultimas = [
        _analise("pncp", "a", 1, "apto", custo="0.02"),
        _analise("pncp", "b", 10, "verificar", custo="0.04"),
        _analise("sanepar", "c", 3, "inapto", custo="0.01"),
        _analise("pncp", "velho", 40, "apto"),
    ]
    saude = calcular(ultimas, {}, {}, AGORA, "v2", "m")

    sete, trinta = saude.janelas[7], saude.janelas[30]
    assert sete[TODAS].editais == 2
    assert sete["pncp"].editais == 1
    assert sete["sanepar"].vereditos == {"apto": 0, "inapto": 1, "verificar": 0}
    assert trinta[TODAS].editais == 3
    assert trinta["pncp"].custo_usd == Decimal("0.06")
    assert trinta["pncp"].custo_por_edital_usd == Decimal("0.030000")
    assert trinta[TODAS].vereditos == {"apto": 1, "inapto": 1, "verificar": 1}


def test_verificar_por_campo_e_sem_lastro() -> None:
    exigencias = {
        "capital_social_minimo": {"numero": None, "numero_sem_lastro": True},
        "prazo_execucao_dias": {"numero": "30"},
        "atestados": [
            {"quantidade": None, "quantidade_sem_lastro": True},
            {"quantidade": "10"},
        ],
        "me_epp": {"valor": "ampla"},  # categórico: não entra no denominador numérico
    }
    itens = [
        {"campo": "atestados", "situacao": "verificar"},
        {"campo": "atestados", "situacao": "atende"},
        {"campo": "capital_social_minimo", "situacao": "verificar"},
    ]
    saude = calcular(
        [_analise("pncp", "a", 1, exigencias=exigencias, itens=itens, trechos_invalidos=1)],
        {},
        {},
        AGORA,
        "v2",
        "m",
    )
    m = saude.janelas[7][TODAS]
    assert (m.evidencias_numericas, m.sem_lastro) == (4, 2)
    assert m.taxa_sem_lastro == 0.5
    assert m.por_campo["atestados"].taxa == 0.5
    assert m.por_campo["capital_social_minimo"].taxa == 1.0
    assert m.taxa_trechos_invalidos == 0.25


def test_documentos_reanalise_e_versoes() -> None:
    ultimas = [
        _analise("pncp", "a", 1, versao="v2"),
        _analise("pncp", "b", 2, versao="v1"),
        _analise("caesb", "c", 50, versao="v1"),
    ]
    documentos: dict[tuple[str, str], list[tuple[str, str | None]]] = {
        ("pncp", "a"): [("extraido", None), ("falha", "timeout")],
        ("pncp", "b"): [("extraido", None)],
    }
    linhas = {7: Counter({("pncp", "a"): 2, ("pncp", "b"): 1})}
    saude = calcular(ultimas, documentos, linhas, AGORA, "v2", "m")

    m = saude.janelas[7][TODAS]
    assert (m.documentos_lidos, m.documentos_disponiveis) == (2, 3)
    assert m.editais_leitura_parcial == 1
    assert m.documentos_com_falha == 1
    assert m.reanalises == 1
    assert saude.versoes.por_versao == {"v2": 1, "v1": 2}
    assert saude.versoes.antigos_por_fonte == {"pncp": 1, "caesb": 1}
    assert saude.versoes.antigos == 2


def test_texto_e_saida_da_api() -> None:
    saude = calcular(
        [_analise("pncp", "a", 1, itens=[{"campo": "me_epp", "situacao": "atende"}])],
        {("pncp", "a"): [("extraido", None)]},
        {},
        AGORA,
        "v2",
        "m",
    )
    texto = para_texto(saude)
    assert "Últimos 7 dias" in texto and "Últimos 30 dias" in texto
    assert "documentos lidos" in texto and "1/1" in texto
    assert "verificar: me_epp" in texto
    assert "editais ainda em versão antiga: 0" in texto

    saida = saude_ia_out(saude)
    assert [j.dias for j in saida.janelas] == [7, 30]
    assert [f.fonte for f in saida.janelas[0].fontes] == [TODAS, "pncp"]
    assert saida.janelas[0].fontes[0].cobertura_leitura == 1.0
    assert saida.versoes[0].atual is True


def test_sem_analise_nada_quebra() -> None:
    saude = calcular([], {}, {}, AGORA, "v2", "m")
    m = saude.janelas[30][TODAS]
    assert m.editais == 0 and m.custo_por_edital_usd is None and m.cobertura_leitura is None
    assert "editais analisados" in para_texto(saude)
