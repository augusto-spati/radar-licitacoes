"""Pontos contestáveis: cada regra do catálogo, prazo em dias úteis, regime e validador."""

import tomllib
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from radar.analise.contestaveis import (
    REGRAS,
    Catalogo,
    CatalogoInvalido,
    Contestaveis,
    DadosEdital,
    PontoContestavel,
    avaliar,
    carregar_catalogo,
    citacoes_fora_do_catalogo,
    data_do_certame,
    dia_util,
    dias_uteis_antes,
    dias_uteis_entre,
    ler_catalogo,
    regime_do_edital,
)
from radar.analise.exigencias import Atestado, CategoriaEvidencia, Exigencias
from radar.analise.minuta_contestaveis import (
    CABECALHO,
    CitacaoForaDoCatalogo,
    DadosMinuta,
    gerar_minuta,
)

RAIZ = Path(__file__).resolve().parents[2]
CAMINHO = RAIZ / "config" / "catalogo_contestaveis.toml"
HOJE = date(2026, 11, 30)
ABERTURA = datetime(2026, 12, 9, 11, 0)


@pytest.fixture(scope="module")
def catalogo() -> Catalogo:
    return carregar_catalogo(CAMINHO)


def _edital(fonte: str = "dae_jundiai", valor: str | None = "1000000") -> DadosEdital:
    return DadosEdital(
        fonte=fonte,
        orgao_nome="Prefeitura de Exemplo",
        valor_estimado=None if valor is None else Decimal(valor),
        data_abertura=ABERTURA,
    )


def _avaliar(
    catalogo: Catalogo, exigencias: dict[str, Any], fonte: str = "dae_jundiai", **edital: Any
) -> Contestaveis:
    return avaliar(exigencias, _edital(fonte, **edital), catalogo, HOJE)


def _ponto(resultado: Contestaveis, id_entrada: str) -> PontoContestavel:
    [ponto] = [p for p in resultado.pontos if p.id == id_entrada]
    return ponto


def _ids(resultado: Contestaveis) -> set[str]:
    return {p.id for p in resultado.pontos}


def _valor(numero: str | None, trecho: str = "trecho", **extra: Any) -> dict[str, Any]:
    return {"numero": numero, "trecho": trecho, "pagina": 3, **extra}


def _cat(valor: str, trecho: str = "trecho", **extra: Any) -> dict[str, Any]:
    return {"valor": valor, "trecho": trecho, "pagina": 4, **extra}


def _atestado(trecho: str = "atestado de rede", **extra: Any) -> dict[str, Any]:
    base = {"descricao": "rede de água", "quantidade": None, "unidade": None, "pagina": 9}
    return {**base, "trecho": trecho, **extra}


# ------------------------------------------------------------------------------------------
# Catálogo
# ------------------------------------------------------------------------------------------


def test_catalogo_do_repositorio_carrega_e_cobre_todas_as_regras(catalogo: Catalogo) -> None:
    assert {e.regra for e in catalogo.entradas} == set(REGRAS)
    # Toda citação é usada por alguma entrada ou pelo prazo: nada solto no arquivo.
    usadas = {chave for e in catalogo.entradas for chave in e.fundamentos}
    assert usadas | {catalogo.prazo.fundamento} == set(catalogo.citacoes)


def test_catalogo_so_tem_as_sumulas_verificadas_e_acordaos_como_secundario(
    catalogo: Catalogo,
) -> None:
    sumulas = {c.numero: c.status for c in catalogo.citacoes.values() if c.tipo == "sumula"}
    assert sumulas == {"263": "verificado", "275": "verificado", "289": "verificado"}
    acordaos = [c for c in catalogo.citacoes.values() if c.tipo == "acordao"]
    assert acordaos and all(c.status == "secundario" for c in acordaos)


def _catalogo_com(mudar: Any) -> bytes:
    dados = tomllib.loads(CAMINHO.read_text(encoding="utf-8"))
    mudar(dados)
    import json

    # TOML de volta a partir do dicionário: JSON é TOML válido para valores, não para a raiz.
    linhas = [f"versao = {json.dumps(dados['versao'])}"]

    def tabela(nome: str, conteudo: dict[str, Any]) -> None:
        linhas.append(f"[{nome}]")
        for chave, valor in conteudo.items():
            if isinstance(valor, dict):
                interno = ", ".join(f"{json.dumps(k)} = {json.dumps(v)}" for k, v in valor.items())
                linhas.append(f"{json.dumps(chave)} = {{ {interno} }}")
            else:
                linhas.append(f"{json.dumps(chave)} = {json.dumps(valor, ensure_ascii=False)}")

    tabela("regimes", dados["regimes"])
    tabela("prazo", dados["prazo"])
    for chave, citacao in dados["citacoes"].items():
        tabela(f"citacoes.{chave}", citacao)
    for entrada in dados["entradas"]:
        parametros = entrada.pop("parametros", None)
        tabela("[entradas]", entrada)
        if parametros is not None:
            tabela("entradas.parametros", parametros)
    return "\n".join(linhas).encode("utf-8")


def test_reescrita_do_catalogo_nos_testes_e_fiel(catalogo: Catalogo) -> None:
    assert ler_catalogo(_catalogo_com(lambda d: None)) == catalogo


def test_catalogo_recusa_texto_com_citacao_escrita_a_mao() -> None:
    def mudar(dados: dict[str, Any]) -> None:
        dados["entradas"][0]["texto_modelo"] += " Ver o Acórdão 9999/2020-Plenário."

    with pytest.raises(CatalogoInvalido, match="escrita à mão"):
        ler_catalogo(_catalogo_com(mudar))


def test_catalogo_recusa_argumento_apoiado_em_citacao_secundaria() -> None:
    def mudar(dados: dict[str, Any]) -> None:
        entrada = next(e for e in dados["entradas"] if e["id"] == "consorcio-vedado")
        entrada["texto_modelo"] += " Conforme o {cit[ac-2633-2019-plenario]}."

    with pytest.raises(CatalogoInvalido, match="não é verificada"):
        ler_catalogo(_catalogo_com(mudar))


def test_catalogo_recusa_fundamento_e_regra_desconhecidos() -> None:
    def fundamento(dados: dict[str, Any]) -> None:
        dados["entradas"][0]["fundamentos"].append("sumula-tcu-999")

    def regra(dados: dict[str, Any]) -> None:
        dados["entradas"][0]["regra"] = "inventada"

    with pytest.raises(CatalogoInvalido, match="fora do catálogo"):
        ler_catalogo(_catalogo_com(fundamento))
    with pytest.raises(CatalogoInvalido, match="regra desconhecida"):
        ler_catalogo(_catalogo_com(regra))


# ------------------------------------------------------------------------------------------
# Regras: dispara / não dispara
# ------------------------------------------------------------------------------------------


def test_sem_exigencias_nao_ha_ponto_mas_ha_prazo(catalogo: Catalogo) -> None:
    for vazio in ({}, None, Exigencias()):
        resultado = avaliar(vazio, _edital(), catalogo, HOJE)
        assert resultado.pontos == []
        assert resultado.prazo.data_limite == date(2026, 12, 4)


def test_atestado_acima_de_50_dispara_com_a_quantidade_total(catalogo: Catalogo) -> None:
    exigencias = {
        "atestados": [_atestado(quantidade="6000", unidade="m", quantidade_total="10000")]
    }

    ponto = _ponto(_avaliar(catalogo, exigencias), "atestado-acima-50")

    assert (ponto.forca, ponto.condicional) == ("forte", False)
    assert "60%" in ponto.resumo and "6.000 m" in ponto.argumento
    assert "art. 67, § 2º, da Lei nº 14.133/2021" in ponto.argumento
    assert "Súmula TCU nº 263" in ponto.argumento
    assert ponto.evidencias[0].pagina == 9


def test_atestado_ate_50_nao_dispara(catalogo: Catalogo) -> None:
    exigencias = {
        "atestados": [_atestado(quantidade="5000", unidade="m", quantidade_total="10000")]
    }

    assert "atestado-acima-50" not in _ids(_avaliar(catalogo, exigencias))


def test_atestado_sem_quantidade_total_vira_ponto_condicional_fraco(catalogo: Catalogo) -> None:
    exigencias = {"atestados": [_atestado(quantidade="4500000", unidade="m")]}

    ponto = _ponto(_avaliar(catalogo, exigencias), "atestado-acima-50")

    assert (ponto.forca, ponto.condicional) == ("fraca", True)
    assert ponto.resumo.startswith("Verificar quantidade total")
    assert "4.500.000 m" in ponto.argumento


def test_atestado_total_em_outra_unidade_tambem_e_condicional(catalogo: Catalogo) -> None:
    atestado = _atestado(quantidade="6000", unidade="m", quantidade_total="10", unidade_total="km")

    ponto = _ponto(_avaliar(catalogo, {"atestados": [atestado]}), "atestado-acima-50")

    assert ponto.condicional


def test_atestado_sem_quantidade_ou_sem_lastro_nao_dispara(catalogo: Catalogo) -> None:
    exigencias = {
        "atestados": [
            _atestado(),
            _atestado(quantidade="6000", unidade="m", quantidade_sem_lastro=True),
        ]
    }

    assert "atestado-acima-50" not in _ids(_avaliar(catalogo, exigencias))


def test_descricao_do_atestado_com_citacao_nao_entra_no_argumento(catalogo: Catalogo) -> None:
    atestado = _atestado(
        descricao="rede nos termos do art. 30 da Lei 8.666", quantidade="10", unidade="km"
    )

    ponto = _ponto(_avaliar(catalogo, {"atestados": [atestado]}), "atestado-acima-50")

    assert "8.666" not in ponto.argumento and "8.666" not in ponto.resumo
    assert citacoes_fora_do_catalogo(ponto.argumento, catalogo) == []


@pytest.mark.parametrize(
    ("trecho", "limite"),
    [
        ("atestado de serviço executado nos últimos 5 (cinco) anos", "tempo"),
        ("atestado de obra executada no Estado do Paraná", "local"),
    ],
)
def test_atestado_com_limite_de_tempo_ou_local_dispara(
    catalogo: Catalogo, trecho: str, limite: str
) -> None:
    ponto = _ponto(
        _avaliar(catalogo, {"atestados": [_atestado(trecho)]}), "atestado-limite-tempo-local"
    )

    assert ponto.forca == "forte" and f"limite de {limite}" in ponto.argumento


def test_atestado_sem_limite_nao_dispara(catalogo: Catalogo) -> None:
    exigencias = {"atestados": [_atestado("atestado de execução de rede de água em PEAD")]}

    assert _ids(_avaliar(catalogo, exigencias)) == set()


@pytest.mark.parametrize(
    ("trecho", "restricao"),
    [
        ("apresentar no mínimo 3 (três) atestados de capacidade técnica", "número mínimo de 3"),
        ("no mínimo dois atestados", "número mínimo de 2"),
        ("não será admitido o somatório de atestados", "vedação ao somatório"),
        ("comprovado em um único atestado", "um único atestado"),
    ],
)
def test_numero_minimo_de_atestados_dispara(
    catalogo: Catalogo, trecho: str, restricao: str
) -> None:
    ponto = _ponto(_avaliar(catalogo, {"atestados": [_atestado(trecho)]}), "atestado-numero-minimo")

    assert ponto.forca == "media" and restricao in ponto.argumento


@pytest.mark.parametrize(
    "trecho",
    ["no mínimo 1 (um) atestado de capacidade técnica", "será admitido o somatório de atestados"],
)
def test_numero_minimo_de_atestados_nao_dispara(catalogo: Catalogo, trecho: str) -> None:
    exigencias = {"atestados": [_atestado(trecho)]}

    assert "atestado-numero-minimo" not in _ids(_avaliar(catalogo, exigencias))


def test_visita_obrigatoria_sem_declaracao_dispara(catalogo: Catalogo) -> None:
    exigencias = {"visita_tecnica": _cat("obrigatoria", "a visita técnica é obrigatória")}

    ponto = _ponto(_avaliar(catalogo, exigencias), "visita-tecnica-obrigatoria")

    assert ponto.forca == "media" and ponto.tipo_pedido == "impugnacao"
    assert "art. 63, § 3º, da Lei nº 14.133/2021" in ponto.argumento


@pytest.mark.parametrize(
    "visita",
    [
        _cat("facultativa"),
        _cat("nao_exigida"),
        _cat("obrigatoria", "visita obrigatória ou declaração do responsável técnico"),
        _cat("obrigatoria", conflito=True),
    ],
)
def test_visita_nao_dispara(catalogo: Catalogo, visita: dict[str, Any]) -> None:
    assert _ids(_avaliar(catalogo, {"visita_tecnica": visita})) == set()


def test_consorcio_vedado_dispara_como_esclarecimento(catalogo: Catalogo) -> None:
    ponto = _ponto(_avaliar(catalogo, {"consorcio": _cat("vedado")}), "consorcio-vedado")

    assert (ponto.forca, ponto.tipo_pedido) == ("media", "esclarecimento")
    assert "art. 15 da Lei nº 14.133/2021" in ponto.argumento
    assert [f.status for f in ponto.fundamentos] == ["verificado"] + ["secundario"] * 3


@pytest.mark.parametrize("consorcio", [_cat("permitido"), _cat("vedado", conflito=True)])
def test_consorcio_nao_dispara(catalogo: Catalogo, consorcio: dict[str, Any]) -> None:
    assert _ids(_avaliar(catalogo, {"consorcio": consorcio})) == set()


@pytest.mark.parametrize(
    ("indices", "esperado"),
    [
        ([{"indice": "EG", "operador": "<=", "valor": 0.5, "trecho": "EG ≤ 0,50"}], "EG ≤ 0,5"),
        ([{"indice": "LC", "operador": ">=", "valor": "1.5", "trecho": "LC ≥ 1,5"}], "LC ≥ 1,5"),
        ([{"sigla": "Liquidez Geral", "numero": 2, "trecho": "LG maior que 2"}], "LG ≥ 2"),
        ({"SG": {"operador": "≥", "valor": 1.2, "trecho": "SG ≥ 1,2"}}, "SG ≥ 1,2"),
    ],
)
def test_indice_contabil_fora_do_usual_dispara(
    catalogo: Catalogo, indices: Any, esperado: str
) -> None:
    ponto = _ponto(_avaliar(catalogo, {"indices_contabeis": indices}), "indices-contabeis")

    assert ponto.forca == "media" and esperado in ponto.argumento
    assert "Súmula TCU nº 289" in ponto.argumento


@pytest.mark.parametrize(
    "indices",
    [
        [{"indice": "LG", "operador": ">=", "valor": 1.0, "trecho": "LG ≥ 1"}],
        [{"indice": "EG", "operador": "<=", "valor": 1.0, "trecho": "EG ≤ 1"}],
        [{"indice": "LC", "operador": ">=", "valor": 1.5, "trecho": "LC", "conflito": True}],
        [{"indice": "XYZ", "valor": 9, "trecho": "índice desconhecido"}],
        [{"indice": "LC", "valor": None, "trecho": "LC sem número"}],
        "formato inesperado",
        None,
    ],
)
def test_indice_contabil_nao_dispara(catalogo: Catalogo, indices: Any) -> None:
    assert _ids(_avaliar(catalogo, {"indices_contabeis": indices})) == set()


@pytest.mark.parametrize(
    "exigencias",
    [
        {"documentos": [_cat("outro", "comprovação de faturamento mínimo anual de R$ 1 milhão")]},
        {"documentos": [_cat("balanco_patrimonial", "índice de rentabilidade superior a 5%")]},
        {"indices_contabeis": [{"indice": "rentabilidade", "valor": 0.1, "trecho": "ROE"}]},
    ],
)
def test_faturamento_ou_rentabilidade_dispara(
    catalogo: Catalogo, exigencias: dict[str, Any]
) -> None:
    ponto = _ponto(_avaliar(catalogo, exigencias), "faturamento-ou-rentabilidade")

    assert ponto.forca == "forte"
    assert "art. 69, § 2º, da Lei nº 14.133/2021" in ponto.argumento


def test_faturamento_nao_dispara_sem_exigencia(catalogo: Catalogo) -> None:
    exigencias = {
        "documentos": [_cat("balanco_patrimonial", "balanço patrimonial do último exercício")],
        # Dado do edital, não exigência: fora da busca por texto.
        "valor_estimado": _valor("100", "faturamento mínimo anual"),
    }

    assert _ids(_avaliar(catalogo, exigencias)) == set()


@pytest.mark.parametrize("campo", ["capital_social_minimo", "patrimonio_liquido_minimo"])
def test_capital_ou_pl_acima_de_10_por_cento_dispara(catalogo: Catalogo, campo: str) -> None:
    ponto = _ponto(_avaliar(catalogo, {campo: _valor("200000")}), "capital-pl-acima-10")

    assert ponto.forca == "forte" and "20%" in ponto.argumento
    assert "art. 69, § 4º, da Lei nº 14.133/2021" in ponto.argumento


@pytest.mark.parametrize(
    ("exigido", "valor"),
    [
        (_valor("100000"), "1000000"),  # exatamente 10%
        (_valor("200000"), None),  # sem valor estimado não há razão
        (_valor("200000", conflito=True), "1000000"),
        (_valor("200000", numero_sem_lastro=True), "1000000"),
        (_valor(None), "1000000"),
    ],
)
def test_capital_ou_pl_nao_dispara(
    catalogo: Catalogo, exigido: dict[str, Any], valor: str | None
) -> None:
    resultado = _avaliar(catalogo, {"patrimonio_liquido_minimo": exigido}, valor=valor)

    assert _ids(resultado) == set()


def test_pl_percentual_acima_do_teto_dispara_uma_vez_so(catalogo: Catalogo) -> None:
    exigencias = {
        "pl_percentual": _valor("20", "PL de 20% do valor da proposta", base="valor_proposta"),
        "patrimonio_liquido_minimo": _valor("200000"),
    }

    ponto = _ponto(_avaliar(catalogo, exigencias), "capital-pl-acima-10")

    assert "20% do valor da proposta" in ponto.argumento
    assert [e.campo for e in ponto.evidencias] == ["pl_percentual"]


def test_pl_percentual_ate_o_teto_nao_dispara(catalogo: Catalogo) -> None:
    assert _ids(_avaliar(catalogo, {"pl_percentual": _valor("10")}, valor=None)) == set()


def test_capital_e_garantia_de_proposta_cumulados_dispara_fraco(catalogo: Catalogo) -> None:
    exigencias = {
        "capital_social_minimo": _valor("50000"),
        "garantia_proposta_percentual": _valor("1"),
    }

    ponto = _ponto(_avaliar(catalogo, exigencias), "capital-garantia-cumulados")

    assert ponto.forca == "fraca" and "Súmula TCU nº 275" in ponto.argumento
    assert len(ponto.evidencias) == 2


def test_garantia_de_execucao_nao_conta_como_cumulacao(catalogo: Catalogo) -> None:
    exigencias = {
        "capital_social_minimo": _valor("50000"),
        "garantia_contratual_percentual": _valor("5"),
    }

    assert _ids(_avaliar(catalogo, exigencias)) == set()


def test_vinculo_empregaticio_dispara(catalogo: Catalogo) -> None:
    exigencias = {
        "qualificacao_pessoal": [
            {"valor": "engenheiro civil", "trecho": "vínculo comprovado por CTPS", "pagina": 8}
        ]
    }

    ponto = _ponto(_avaliar(catalogo, exigencias), "vinculo-empregaticio")

    assert ponto.forca == "media" and ponto.evidencias[0].campo == "qualificacao_pessoal"


def test_vinculo_com_alternativa_nao_dispara(catalogo: Catalogo) -> None:
    trecho = (
        "vínculo por carteira de trabalho, contrato de prestação de serviços ou contrato social"
    )

    assert _ids(_avaliar(catalogo, {"atestados": [_atestado(trecho)]})) == set()


def test_campos_futuros_sem_regra_no_catalogo_sao_ignorados(catalogo: Catalogo) -> None:
    exigencias = {
        "subcontratacao": _cat("vedada", "é vedada a subcontratação"),
        "criterio_julgamento": _cat("menor_preco"),
        "me_epp": _cat("exclusiva"),
    }

    assert _ids(_avaliar(catalogo, exigencias)) == set()


def test_aceita_o_modelo_exigencias_de_hoje(catalogo: Catalogo) -> None:
    exigencias = Exigencias(
        consorcio=CategoriaEvidencia(valor="vedado", trecho="vedado consórcio", pagina=5),
        atestados=[
            Atestado(
                descricao="pesquisa de vazamentos",
                quantidade=Decimal("4500000"),
                unidade="m",
                trecho="4.500.000 m",
                pagina=12,
            )
        ],
    )

    resultado = avaliar(exigencias, _edital(), catalogo, HOJE)

    assert _ids(resultado) == {"consorcio-vedado", "atestado-acima-50"}
    # Os condicionais vêm por último.
    assert [p.condicional for p in resultado.pontos] == [False, True]


# ------------------------------------------------------------------------------------------
# Regime
# ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fonte", "orgao", "esperado"),
    [
        ("sanepar", "SANEPAR", ("13303-analogia", "fonte")),
        ("compesa", "COMPESA", ("13303-analogia", "fonte")),
        ("caesb", "CAESB", ("13303-analogia", "fonte")),
        ("dae_jundiai", "DAE S/A - ÁGUA E ESGOTO (JUNDIAÍ)", ("13303-analogia", "nome_orgao")),
        ("pncp", "Companhia de Saneamento de Exemplo", ("13303-analogia", "nome_orgao")),
        ("pncp", "CIA. DE ÁGUAS DE EXEMPLO", ("13303-analogia", "nome_orgao")),
        ("pncp", "Exemplo Saneamento S.A.", ("13303-analogia", "nome_orgao")),
        ("pncp", "Município de Exemplo", ("14133", "padrao")),
        ("pncp", "Agência Reguladora de Exemplo", ("14133", "padrao")),
        ("pncp", "Polícia Militar de Exemplo", ("14133", "padrao")),
        ("pncp", "Serviço Autônomo de Água e Esgoto", ("14133", "padrao")),
        ("pncp", None, ("14133", "padrao")),
    ],
)
def test_regime_pela_fonte_ou_pelo_nome_do_orgao(
    catalogo: Catalogo, fonte: str, orgao: str | None, esperado: tuple[str, str]
) -> None:
    assert regime_do_edital(fonte, orgao, catalogo) == esperado


def test_estatal_cita_a_14133_por_analogia_e_com_forca_menor(catalogo: Catalogo) -> None:
    exigencias = {"patrimonio_liquido_minimo": _valor("200000"), "consorcio": _cat("vedado")}

    direta = _avaliar(catalogo, exigencias, fonte="pncp")
    estatal = _avaliar(catalogo, exigencias, fonte="sanepar")

    assert (direta.regime, estatal.regime) == ("14133", "13303-analogia")
    pl_direta = _ponto(direta, "capital-pl-acima-10")
    pl_estatal = _ponto(estatal, "capital-pl-acima-10")
    assert (pl_direta.forca, pl_estatal.forca) == ("forte", "fraca")
    assert "analogia" not in pl_direta.argumento and "por analogia" in pl_estatal.argumento
    assert not any(f.por_analogia for f in pl_direta.fundamentos)
    assert all(f.por_analogia for f in pl_estatal.fundamentos if f.tipo == "lei")
    assert _ponto(estatal, "consorcio-vedado").forca == "fraca"


def test_citacao_da_13303_so_aparece_no_regime_estatal(catalogo: Catalogo) -> None:
    exigencias = {"indices_contabeis": [{"indice": "EG", "valor": 0.5, "trecho": "EG ≤ 0,50"}]}

    def chaves(fonte: str) -> set[str]:
        ponto = _ponto(_avaliar(catalogo, exigencias, fonte=fonte), "indices-contabeis")
        return {f.chave for f in ponto.fundamentos}

    assert "l13303-art58-III" in chaves("sanepar")
    assert "l13303-art58-III" not in chaves("pncp")


# ------------------------------------------------------------------------------------------
# Prazo
# ------------------------------------------------------------------------------------------


def test_tres_dias_uteis_antes_da_abertura_pulando_o_fim_de_semana() -> None:
    # Abertura na quarta 09/12/2026: 08/12 (ter), 07/12 (seg), 04/12 (sex).
    assert dias_uteis_antes(date(2026, 12, 9), 3) == date(2026, 12, 4)


def test_dias_uteis_pulam_feriado_nacional_fixo_e_sexta_feira_santa() -> None:
    # 20/11/2026 (sex) é Consciência Negra: abertura na terça 24/11 -> 23, 19, 18.
    assert dias_uteis_antes(date(2026, 11, 24), 3) == date(2026, 11, 18)
    # Sexta-feira Santa de 2026 é 03/04; 21/04 é Tiradentes.
    assert not dia_util(date(2026, 4, 3))
    assert dias_uteis_antes(date(2026, 4, 7), 3) == date(2026, 4, 1)
    assert not dia_util(date(2026, 4, 21)) and not dia_util(date(2026, 12, 25))
    assert dia_util(date(2026, 12, 24))


def test_dias_uteis_restantes_contam_hoje_e_o_limite() -> None:
    # Seg 30/11 a sex 04/12: cinco dias úteis.
    assert dias_uteis_entre(date(2026, 11, 30), date(2026, 12, 4)) == 5
    assert dias_uteis_entre(date(2026, 12, 4), date(2026, 12, 4)) == 1
    assert dias_uteis_entre(date(2026, 12, 5), date(2026, 12, 4)) == 0


def test_prazo_do_edital_aberto_e_vencido(catalogo: Catalogo) -> None:
    aberto = avaliar({}, _edital(), catalogo, HOJE).prazo
    vencido = avaliar({}, _edital(), catalogo, date(2026, 12, 7)).prazo

    assert (aberto.data_limite, aberto.dias_uteis_restantes, aberto.vencido) == (
        date(2026, 12, 4),
        5,
        False,
    )
    assert (vencido.dias_uteis_restantes, vencido.vencido) == (0, True)
    assert aberto.origem == "lei" and aberto.fundamento is not None
    assert aberto.fundamento.texto == "art. 164 da Lei nº 14.133/2021"
    assert "prevalece" in aberto.aviso and "Estimativa" in aberto.aviso


def test_prazo_sem_data_de_abertura(catalogo: Catalogo) -> None:
    prazo = avaliar({}, DadosEdital(fonte="pncp"), catalogo, HOJE).prazo

    assert (prazo.data_limite, prazo.dias_uteis_restantes, prazo.vencido) == (None, None, None)


def test_prazo_de_estatal_avisa_que_o_regulamento_nao_foi_verificado(catalogo: Catalogo) -> None:
    prazo = avaliar({}, _edital("sanepar"), catalogo, HOJE).prazo

    assert "regulamento interno não foi verificado" in prazo.aviso
    assert prazo.fundamento is not None and prazo.fundamento.por_analogia


@pytest.mark.parametrize(
    "prazos",
    [
        {"impugnacao": {"numero": 5, "unidade": "dias úteis", "trecho": "até 5 dias úteis"}},
        [{"tipo": "impugnacao", "dias_uteis": 5, "trecho": "até 5 dias úteis", "pagina": 2}],
    ],
)
def test_prazo_lido_no_edital_prevalece(catalogo: Catalogo, prazos: Any) -> None:
    prazo = avaliar({"prazos_processo": prazos}, _edital("sanepar"), catalogo, HOJE).prazo

    assert (prazo.origem, prazo.dias_uteis_antes) == ("edital", 5)
    assert prazo.data_limite == date(2026, 12, 2)
    assert prazo.evidencia is not None and prazo.evidencia.trecho == "até 5 dias úteis"


@pytest.mark.parametrize(
    "prazos",
    [
        {"impugnacao": {"numero": 2, "unidade": "dias corridos", "trecho": "2 dias"}},
        {"impugnacao": {"numero": 99, "trecho": "99"}},
        {"recurso": {"numero": 5, "trecho": "5 dias úteis"}},
        "texto solto",
    ],
)
def test_prazo_do_edital_em_formato_inesperado_cai_no_do_catalogo(
    catalogo: Catalogo, prazos: Any
) -> None:
    prazo = avaliar({"prazos_processo": prazos}, _edital(), catalogo, HOJE).prazo

    assert (prazo.origem, prazo.dias_uteis_antes) == ("lei", 3)


def test_data_do_certame_e_a_mais_tardia() -> None:
    cedo, tarde = datetime(2026, 11, 20, 8), datetime(2026, 12, 9, 11)

    assert data_do_certame(cedo, tarde) == tarde
    assert data_do_certame(tarde, cedo) == tarde
    assert data_do_certame(None, cedo) == cedo
    assert data_do_certame(None, None) is None


# ------------------------------------------------------------------------------------------
# Validador de citações e minuta
# ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "Conforme o Acórdão 1234/2020-Plenário, a exigência é irregular.",
        "Ac. 2291/2021 veda o somatório.",
        "Acórdão TCU nº 924/2021-Plenário",  # número do catálogo, ano errado
        "A Súmula TCU nº 222 trata do tema.",
        "Súmula 30 do TCE-SP",
        "nos termos do art. 30 da Lei nº 14.133/2021",
        "art. 67 da Lei 8.666/1993",
        "o Decreto nº 10.024/2019 dispõe",
        "Instrução Normativa SEGES nº 3/2018",
    ],
)
def test_validador_reprova_citacao_fora_do_catalogo(catalogo: Catalogo, texto: str) -> None:
    assert citacoes_fora_do_catalogo(texto, catalogo) != []


@pytest.mark.parametrize(
    "texto",
    [
        "art. 67, § 2º, da Lei nº 14.133/2021 e Súmula TCU nº 263",
        "Acórdão TCU nº 924/2022-Plenário e Acórdão TCU nº 7982/2017-2ª Câmara",
        "Lei 13.303/2016, por analogia a Lei 14.133",
        "texto sem citação nenhuma, com 3 dias úteis e R$ 1.234,56 em 04/12/2026",
        "> o edital cita o art. 30 da Lei 8.666/1993 e o Acórdão 1/2001",
    ],
)
def test_validador_aprova_o_que_esta_no_catalogo_e_o_trecho_citado(
    catalogo: Catalogo, texto: str
) -> None:
    assert citacoes_fora_do_catalogo(texto, catalogo) == []


def _tudo() -> dict[str, Any]:
    """Exigências que disparam todas as entradas do catálogo."""
    return {
        "atestados": [
            _atestado(
                "no mínimo 3 atestados, executados nos últimos 5 anos, conforme art. 30 da"
                " Lei 8.666/1993",
                quantidade="6000",
                unidade="m",
                quantidade_total="10000",
            ),
            _atestado("atestado de 100 km", quantidade="100", unidade="km"),
        ],
        "visita_tecnica": _cat("obrigatoria", "visita obrigatória"),
        "consorcio": _cat("vedado", "vedada a participação de consórcios"),
        "indices_contabeis": [{"indice": "EG", "valor": 0.5, "trecho": "EG ≤ 0,50", "pagina": 14}],
        "documentos": [_cat("outro", "faturamento mínimo anual de R$ 5 milhões")],
        "patrimonio_liquido_minimo": _valor("200000", "PL mínimo"),
        "garantia_proposta_percentual": _valor("1", "garantia de proposta de 1%"),
        "qualificacao_pessoal": [{"valor": "engenheiro", "trecho": "CTPS assinada", "pagina": 8}],
    }


DADOS_MINUTA = DadosMinuta(
    orgao_nome="Órgão de Exemplo",
    identificacao="Concorrência 1/2026 (Lei 8.666/1993, art. 22)",
    objeto="Obra de rede de água conforme Decreto 1.234/2020",
    link="https://exemplo.gov.br/edital/1",
)


@pytest.mark.parametrize("fonte", ["pncp", "sanepar"])
def test_minuta_usa_todas_as_entradas_e_so_cita_o_catalogo(catalogo: Catalogo, fonte: str) -> None:
    resultado = _avaliar(catalogo, _tudo(), fonte=fonte)
    assert _ids(resultado) == {e.id for e in catalogo.entradas}

    minuta = gerar_minuta(resultado, DADOS_MINUTA, catalogo, HOJE)

    assert minuta is not None
    assert minuta.splitlines()[0] == f"# {CABECALHO}"
    assert CABECALHO == "Rascunho — revisão jurídica obrigatória antes de protocolar"
    assert citacoes_fora_do_catalogo(minuta, catalogo) == []
    # O que o edital cita aparece, mas só em linha de citação.
    for linha in minuta.splitlines():
        if "8.666" in linha or "Decreto" in linha:
            assert linha.startswith("> ")
    assert "## Pedido de esclarecimento" in minuta and "## Impugnação" in minuta
    assert "## Pontos a verificar antes de protocolar" in minuta
    assert "Prazo-limite estimado para protocolar: 04/12/2026" in minuta
    assert "A conferir no inteiro teor antes de citar" in minuta
    assert ("por analogia" in minuta) == (fonte == "sanepar")
    for ponto in resultado.pontos:
        assert ponto.titulo in minuta and ponto.argumento in minuta
        for evidencia in ponto.evidencias:
            assert f"> {evidencia.trecho}" in minuta


def test_minuta_sem_pontos_e_nula(catalogo: Catalogo) -> None:
    assert gerar_minuta(_avaliar(catalogo, {}), DADOS_MINUTA, catalogo, HOJE) is None


def test_minuta_avisa_prazo_vencido(catalogo: Catalogo) -> None:
    resultado = avaliar({"consorcio": _cat("vedado")}, _edital(), catalogo, date(2026, 12, 8))

    minuta = gerar_minuta(resultado, DADOS_MINUTA, catalogo, date(2026, 12, 8))

    assert minuta is not None and "PRAZO ESTIMADO JÁ VENCIDO" in minuta


def test_minuta_nao_sai_com_citacao_fora_do_catalogo(catalogo: Catalogo) -> None:
    resultado = _avaliar(catalogo, {"consorcio": _cat("vedado")})
    ponto = resultado.pontos[0]
    adulterado = resultado.model_copy(
        update={
            "pontos": [
                ponto.model_copy(
                    update={"argumento": f"{ponto.argumento} Ver o Acórdão 1234/2020-Plenário."}
                )
            ]
        }
    )

    with pytest.raises(CitacaoForaDoCatalogo) as erro:
        gerar_minuta(adulterado, DADOS_MINUTA, catalogo, HOJE)

    assert erro.value.citacoes == ["Acórdão 1234/2020"]
