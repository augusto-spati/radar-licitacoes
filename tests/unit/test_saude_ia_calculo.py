from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from radar.analise.saude import TODAS, AnaliseGravada, Gasto, calcular, para_texto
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


def test_janela_fonte_veredito_e_custo_registrado() -> None:
    ultimas = [
        _analise("pncp", "a", 1, "apto", custo="0.02"),
        _analise("pncp", "b", 10, "verificar", custo="0.04"),
        _analise("sanepar", "c", 3, "inapto", custo="0.01"),
    ]
    saude = calcular(ultimas, [], {}, AGORA, "v2", "m")

    sete, trinta = saude.janelas[7], saude.janelas[30]
    assert sete[TODAS].editais == 2
    assert sete["pncp"].editais == 1
    assert sete["sanepar"].vereditos == {"apto": 0, "inapto": 1, "verificar": 0}
    assert trinta[TODAS].editais == 3
    assert trinta["pncp"].custo_registrado_usd == Decimal("0.06")
    assert trinta["pncp"].custo_registrado_por_edital_usd == Decimal("0.030000")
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
        {"situacao": "verificar"},  # sem campo: não vira a chave "None"
    ]
    saude = calcular(
        [_analise("pncp", "a", 1, exigencias=exigencias, itens=itens, trechos_invalidos=1)],
        [],
        {},
        AGORA,
        "v2",
        "m",
    )
    m = saude.janelas[7][TODAS]
    assert (m.evidencias_numericas, m.sem_lastro) == (4, 2)
    assert m.taxa_sem_lastro == 0.5
    assert set(m.por_campo) == {"atestados", "capital_social_minimo"}
    assert m.por_campo["atestados"].taxa == 0.5
    assert m.por_campo["capital_social_minimo"].taxa == 1.0
    assert m.taxa_trechos_invalidos == 0.25


def test_leitura_gravada_reanalises_e_versoes() -> None:
    ultimas = [
        _analise("pncp", "a", 1, documentos_lidos=1, documentos_disponiveis=2, execucoes=3),
        _analise("pncp", "b", 2, versao="v1", documentos_lidos=1, documentos_disponiveis=1),
        _analise("pncp", "antiga", 2),  # anterior à 0022: sem registro de leitura
    ]
    linhas = {7: Counter({("pncp", "a"): 2})}
    versoes = [("v2", "pncp", 2), ("v1", "pncp", 1), ("v1", "caesb", 4)]
    saude = calcular(ultimas, versoes, linhas, AGORA, "v2", "m")

    m = saude.janelas[7][TODAS]
    assert (m.documentos_lidos, m.documentos_disponiveis) == (2, 3)
    assert m.documentos_nao_lidos == 1
    assert m.editais_leitura_parcial == 1
    assert m.editais_sem_registro_leitura == 1
    assert m.reanalises_versao_nova == 1
    assert m.reexecucoes_mesma_versao == 2
    assert m.versao_antiga == 1
    assert saude.versoes.por_versao == {"v2": 2, "v1": 5}
    assert saude.versoes.antigos_por_fonte == {"pncp": 1, "caesb": 4}
    assert saude.versoes.antigos == 5


def test_texto_e_saida_da_api() -> None:
    saude = calcular(
        [
            _analise(
                "pncp",
                "a",
                1,
                itens=[{"campo": "me_epp", "situacao": "atende"}],
                documentos_lidos=1,
                documentos_disponiveis=1,
            )
        ],
        [("v2", "pncp", 1)],
        {},
        AGORA,
        "v2",
        "m",
    )
    saude.gasto_llm = {7: Gasto(Decimal("0.5"), 10, 1), 30: Gasto()}
    texto = para_texto(saude)
    assert "Últimos 7 dias" in texto and "Últimos 30 dias" in texto
    assert "custo registrado da análise atual" in texto
    assert "documentos lidos" in texto and "1/1" in texto
    assert "verificar: me_epp" in texto
    assert "US$ 0.5000 em 10 chamadas; cobradas e inutilizáveis: 1" in texto
    assert "editais ainda em versão antiga: 0" in texto

    saida = saude_ia_out(saude)
    assert [j.dias for j in saida.janelas] == [7, 30]
    assert saida.janelas[0].gasto is not None and saida.janelas[0].gasto.custo_usd == "0.5"
    assert [f.fonte for f in saida.janelas[0].fontes] == [TODAS, "pncp"]
    assert saida.janelas[0].fontes[0].cobertura_leitura == 1.0
    assert saida.versoes[0].atual is True


def test_sem_analise_nada_quebra() -> None:
    saude = calcular([], [], {}, AGORA, "v2", "m")
    m = saude.janelas[30][TODAS]
    assert m.editais == 0 and m.custo_registrado_por_edital_usd is None
    assert m.cobertura_leitura is None
    assert "editais analisados" in para_texto(saude)


def test_verificacao_cruzada_por_campo_no_texto_e_na_api() -> None:
    """Integração saude-ia × verificacao-cruzada: a marca gravada na evidência vira linha."""
    evidencia = {"trecho": "capital social mínimo de R$ 250.000,00", "pagina": 2}
    divergiu = {
        "capital_social_minimo": {**evidencia, "numero": "250000", "verificacao": "divergente"}
    }
    confirmou = {
        "capital_social_minimo": {**evidencia, "numero": "250000", "verificacao": "confirmada"}
    }
    saude = calcular(
        [
            _analise("pncp", "a", 1, exigencias=divergiu),
            _analise("pncp", "b", 2, exigencias=confirmou),
            _analise("pncp", "c", 3, exigencias={"capital_social_minimo": "não valida"}),
        ],
        [],
        {},
        AGORA,
        "v2",
        "m",
    )
    cruzada = saude.janelas[7][TODAS].verificacao_por_campo["capital_social_minimo"]
    assert (cruzada.verificados, cruzada.divergentes) == (2, 1)
    assert "verificação cruzada diverge: capital_social_minimo" in para_texto(saude)
    [campo] = saude_ia_out(saude).janelas[0].fontes[0].verificacao_por_campo
    assert (campo.campo, campo.verificados, campo.divergentes) == ("capital_social_minimo", 2, 1)
