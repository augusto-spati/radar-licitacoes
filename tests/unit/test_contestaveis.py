"""Pontos contestáveis: cada regra do catálogo, prazo em dias úteis, regime e validador."""

import json
import tomllib
from datetime import date, datetime
from decimal import Decimal
from functools import partial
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
    carregar_catalogo,
    citacoes_fora_do_catalogo,
    data_do_certame,
    dia_util,
    dias_uteis_antes,
    dias_uteis_entre,
    ler_catalogo,
    regime_do_edital,
)
from radar.analise.contestaveis import avaliar as _avaliar_com_registro
from radar.analise.exigencias import Atestado, CategoriaEvidencia, Exigencias
from radar.analise.medicao import TODOS
from radar.analise.minuta_contestaveis import (
    CABECALHO,
    CORTE,
    CitacaoForaDoCatalogo,
    DadosMinuta,
    gerar_minuta,
    pontos_da_peca,
)

# Estes testes medem as regras; a contenção dos campos sem acerto medido tem teste próprio
# (test_contencao_campos_ia.py).
avaliar = partial(_avaliar_com_registro, medidos=TODOS)

RAIZ = Path(__file__).resolve().parents[2]
CAMINHO = RAIZ / "config" / "catalogo_contestaveis.toml"
HOJE = date(2026, 11, 30)
ABERTURA = datetime(2026, 12, 9, 11, 0)


@pytest.fixture(scope="module")
def catalogo() -> Catalogo:
    return carregar_catalogo(CAMINHO)


def _edital(
    fonte: str = "pncp", valor: str | None = "1000000", orgao: str = "Prefeitura de Exemplo"
) -> DadosEdital:
    return DadosEdital(
        fonte=fonte,
        orgao_nome=orgao,
        valor_estimado=None if valor is None else Decimal(valor),
        data_abertura=ABERTURA,
        data_encerramento=ABERTURA,
    )


def _avaliar(
    catalogo: Catalogo, exigencias: dict[str, Any], fonte: str = "pncp", **edital: Any
) -> Contestaveis:
    return avaliar(exigencias, _edital(fonte, **edital), catalogo, HOJE)


def _ponto(resultado: Contestaveis, id_entrada: str) -> PontoContestavel:
    [ponto] = [p for p in resultado.pontos if p.id == id_entrada]
    return ponto


def _ids(resultado: Contestaveis) -> set[str]:
    return {p.id for p in resultado.pontos}


TRECHO_PL = "Comprovação de patrimônio líquido mínimo, na forma da lei"
TRECHO_CAPITAL = "Comprovação de capital social mínimo integralizado"


def _valor(numero: str | None, trecho: str = TRECHO_PL, **extra: Any) -> dict[str, Any]:
    return {"numero": numero, "trecho": trecho, "pagina": 3, **extra}


# A regra confere que o trecho veda o consórcio em si (não basta o `valor`).
VEDACAO = "É vedada a participação de empresas reunidas em consórcio."


def _cat(valor: str, trecho: str = "trecho", **extra: Any) -> dict[str, Any]:
    return {"valor": valor, "trecho": trecho, "pagina": 4, **extra}


def _atestado(trecho: str = "atestado de rede", **extra: Any) -> dict[str, Any]:
    base = {"descricao": "rede de água", "quantidade": None, "unidade": None, "pagina": 9}
    return {**base, "trecho": trecho, **extra}


def _indice(indice: str, operador: str | None, numero: Any, **extra: Any) -> dict[str, Any]:
    base = {"indice": indice, "operador": operador, "numero": numero, "pagina": 14}
    return {**base, "trecho": f"{indice} {operador} {numero}", **extra}


def _vinculo(trecho: str, valor: str = "vinculo_profissional") -> dict[str, Any]:
    return {"qualificacao_pessoal": [{"valor": valor, "trecho": trecho, "pagina": 8}]}


# ------------------------------------------------------------------------------------------
# Catálogo
# ------------------------------------------------------------------------------------------


def test_catalogo_do_repositorio_carrega_e_cobre_todas_as_regras(catalogo: Catalogo) -> None:
    assert {e.regra for e in catalogo.entradas} == set(REGRAS)
    # Toda citação é usada por alguma entrada ou por um prazo: nada solto no arquivo.
    usadas = {chave for e in catalogo.entradas for chave in (*e.fundamentos, *e.contrarios)}
    usadas |= {p.fundamento for p in catalogo.prazo.regimes.values()}
    assert usadas == set(catalogo.citacoes)


def test_catalogo_so_tem_sumulas_verificadas_e_acordaos_como_secundario(
    catalogo: Catalogo,
) -> None:
    sumulas = {c.numero: c.status for c in catalogo.citacoes.values() if c.tipo == "sumula"}
    assert sumulas == {"263": "verificado", "289": "verificado"}
    acordaos = [c for c in catalogo.citacoes.values() if c.tipo == "acordao"]
    assert acordaos and all(c.status == "secundario" for c in acordaos)


def test_catalogo_nao_tem_os_acordaos_de_teor_trocado_ou_ambiguo(catalogo: Catalogo) -> None:
    numeros = {(c.numero, c.ano) for c in catalogo.citacoes.values() if c.tipo == "acordao"}

    assert not numeros & {("1916", "2013"), ("234", "2015"), ("484", "2007"), ("138", "2024")}
    # Os do número mínimo de atestados e do somatório, conferidos no guia do TCU.
    # O 849/2014 com esse teor é da 2ª Câmara, não do Plenário: saiu. O mesmo enunciado está
    # na jurisprudência selecionada sob o 1095/2018-Plenário.
    assert ("849", "2014") not in numeros
    assert {("1095", "2018"), ("825", "2019"), ("2291", "2021")} <= numeros
    assert catalogo.citacoes["ac-1095-2018-plenario"].colegiado == "Plenário"
    minimo = catalogo.entrada("atestado-numero-minimo")
    assert {"ac-1095-2018-plenario", "ac-825-2019-plenario", "ac-2291-2021-plenario"} <= set(
        minimo.fundamentos
    )


def _catalogo_com(mudar: Any) -> bytes:
    """O catálogo do repositório com uma mudança, de volta em TOML."""
    dados = tomllib.loads(CAMINHO.read_text(encoding="utf-8"))
    mudar(dados)
    linhas = [f"versao = {json.dumps(dados['versao'])}"]

    def valor_toml(valor: Any) -> str:
        if isinstance(valor, dict):
            interno = ", ".join(f"{json.dumps(k)} = {valor_toml(v)}" for k, v in valor.items())
            return f"{{ {interno} }}"
        return json.dumps(valor, ensure_ascii=False)

    def tabela(nome: str, conteudo: dict[str, Any]) -> None:
        linhas.append(f"[{nome}]")
        linhas.extend(f"{json.dumps(k)} = {valor_toml(v)}" for k, v in conteudo.items())

    tabela("regimes", dados["regimes"])
    tabela("prazo", dados["prazo"])
    for chave, citacao in dados["citacoes"].items():
        tabela(f"citacoes.{chave}", citacao)
    for entrada in dados["entradas"]:
        tabela("[entradas]", entrada)
    return "\n".join(linhas).encode("utf-8")


def test_reescrita_do_catalogo_nos_testes_e_fiel(catalogo: Catalogo) -> None:
    assert ler_catalogo(_catalogo_com(lambda d: None)) == catalogo


def _entrada(dados: dict[str, Any], id_entrada: str) -> dict[str, Any]:
    return next(e for e in dados["entradas"] if e["id"] == id_entrada)  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    "acrescimo",
    [
        " Ver o Acórdão 9999/2020-Plenário.",
        " Conforme a jurisprudência pacífica.",
        " Nos termos do § 9º.",
        " Ver a IN 5/2017.",
    ],
)
def test_catalogo_recusa_texto_com_citacao_escrita_a_mao(acrescimo: str) -> None:
    def mudar(dados: dict[str, Any]) -> None:
        dados["entradas"][0]["texto_modelo"] += acrescimo

    with pytest.raises(CatalogoInvalido, match="escrita à mão"):
        ler_catalogo(_catalogo_com(mudar))


def test_catalogo_recusa_resumo_com_outra_citacao_dentro() -> None:
    def mudar(dados: dict[str, Any]) -> None:
        dados["citacoes"]["l14133-art15"]["resumo"] += " Ver também o art. 16."

    with pytest.raises(CatalogoInvalido, match="resumo"):
        ler_catalogo(_catalogo_com(mudar))


def test_catalogo_recusa_argumento_apoiado_em_citacao_secundaria() -> None:
    def mudar(dados: dict[str, Any]) -> None:
        _entrada(dados, "consorcio-vedado")["texto_modelo"] += (
            " Conforme o {cit[ac-2633-2019-plenario]}."
        )

    with pytest.raises(CatalogoInvalido, match="não é verificada"):
        ler_catalogo(_catalogo_com(mudar))


def test_catalogo_recusa_estatal_citando_a_14133_sem_dizer_analogia() -> None:
    def mudar(dados: dict[str, Any]) -> None:
        # Sem o texto próprio da estatal, valeria o da Lei 14.133, que afirma o limite legal.
        del _entrada(dados, "capital-pl-acima-10")["texto_modelo_13303"]

    with pytest.raises(CatalogoInvalido, match="só como analogia"):
        ler_catalogo(_catalogo_com(mudar))


def test_catalogo_recusa_fundamento_regra_e_prazo_incoerentes() -> None:
    def fundamento(dados: dict[str, Any]) -> None:
        dados["entradas"][0]["fundamentos"].append("sumula-tcu-999")

    def regra(dados: dict[str, Any]) -> None:
        dados["entradas"][0]["regra"] = "inventada"

    def prazo(dados: dict[str, Any]) -> None:
        dados["prazo"]["regimes"]["lei_13303"]["fundamento"] = "ac-825-2019-plenario"

    with pytest.raises(CatalogoInvalido, match="fora do catálogo"):
        ler_catalogo(_catalogo_com(fundamento))
    with pytest.raises(CatalogoInvalido, match="regra desconhecida"):
        ler_catalogo(_catalogo_com(regra))
    with pytest.raises(CatalogoInvalido, match="prazo"):
        ler_catalogo(_catalogo_com(prazo))


def test_catalogo_recusa_hipotese_com_titulo_afirmativo_e_pergunta_que_afirma() -> None:
    def sem_titulo_condicional(dados: dict[str, Any]) -> None:
        del _entrada(dados, "atestado-acima-50")["titulo_condicional"]

    def pergunta_que_afirma(dados: dict[str, Any]) -> None:
        _entrada(dados, "consorcio-vedado")["titulo"] = "Consórcio vedado sem justificativa"

    def origem_incompleta(dados: dict[str, Any]) -> None:
        del _entrada(dados, "consorcio-vedado")["origem"]["lei_13303"]

    with pytest.raises(CatalogoInvalido, match="titulo_condicional"):
        ler_catalogo(_catalogo_com(sem_titulo_condicional))
    with pytest.raises(CatalogoInvalido, match="sem justificativa"):
        ler_catalogo(_catalogo_com(pergunta_que_afirma))
    with pytest.raises(CatalogoInvalido, match="`origem` e `aplicabilidade`"):
        ler_catalogo(_catalogo_com(origem_incompleta))


def test_catalogo_confere_a_ressalva() -> None:
    def cita_de_fora(dados: dict[str, Any]) -> None:
        _entrada(dados, "consorcio-vedado")["ressalva"] += " Ver o {cit[sumula-tcu-263]}."

    def a_mao(dados: dict[str, Any]) -> None:
        _entrada(dados, "consorcio-vedado")["ressalva"] += " Ver o Acórdão 1/2001-Plenário."

    def contrario_inexistente(dados: dict[str, Any]) -> None:
        _entrada(dados, "atestado-numero-minimo")["contrarios"].append("ac-1-2001-plenario")

    def contrario_sem_ressalva(dados: dict[str, Any]) -> None:
        del _entrada(dados, "atestado-numero-minimo")["ressalva"]

    with pytest.raises(CatalogoInvalido, match="a ressalva cita"):
        ler_catalogo(_catalogo_com(cita_de_fora))
    with pytest.raises(CatalogoInvalido, match="à mão na ressalva"):
        ler_catalogo(_catalogo_com(a_mao))
    with pytest.raises(CatalogoInvalido, match="fora do catálogo"):
        ler_catalogo(_catalogo_com(contrario_inexistente))
    with pytest.raises(CatalogoInvalido, match="sem `ressalva`"):
        ler_catalogo(_catalogo_com(contrario_sem_ressalva))


def test_ressalva_so_cita_o_catalogo_e_o_contrario_nao_vira_fundamento(
    catalogo: Catalogo,
) -> None:
    for entrada in catalogo.entradas:
        assert not set(entrada.contrarios) & set(entrada.fundamentos), entrada.id
    exigencias = {"atestados": [_atestado("É vedado o somatório de atestados.")]}

    ponto = _ponto(_avaliar(catalogo, exigencias), "atestado-numero-minimo")

    assert ponto.ressalva is not None and "terceirização de mão de obra" in ponto.ressalva
    assert citacoes_fora_do_catalogo(ponto.ressalva, catalogo) == []
    assert "ac-2387-2014-plenario" not in {f.chave for f in ponto.fundamentos}
    assert "2387" not in ponto.argumento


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

    # Total vindo de planilha pode ser de outro lote ou parcela: tese média, não forte.
    assert (ponto.forca, ponto.condicional, ponto.origem) == ("media", False, "lei")
    assert "60%" in ponto.resumo and "6.000 m" in ponto.argumento
    assert "art. 67, § 2º, da Lei nº 14.133/2021" in ponto.argumento
    assert "Súmula TCU nº 263" in ponto.argumento
    assert ponto.evidencias[0].pagina == 9


def test_atestado_ate_50_nao_dispara(catalogo: Catalogo) -> None:
    exigencias = {
        "atestados": [_atestado(quantidade="5000", unidade="m", quantidade_total="10000")]
    }

    assert "atestado-acima-50" not in _ids(_avaliar(catalogo, exigencias))


def test_percentual_perto_do_limite_nao_e_arredondado_para_o_limite(catalogo: Catalogo) -> None:
    atestado = _atestado(quantidade="500.4", unidade="m", quantidade_total="1000")
    capital = {"capital_social_minimo": _valor("100400", TRECHO_CAPITAL)}

    do_atestado = _ponto(_avaliar(catalogo, {"atestados": [atestado]}), "atestado-acima-50")
    do_capital = _ponto(_avaliar(catalogo, capital), "capital-pl-acima-10")

    assert "50,04%" in do_atestado.argumento and "corresponde a 50% " not in do_atestado.argumento
    assert "10,04%" in do_capital.argumento and "corresponde a 10% " not in do_capital.argumento


def test_atestado_sem_quantidade_total_vira_ponto_condicional_fraco(catalogo: Catalogo) -> None:
    exigencias = {"atestados": [_atestado(quantidade="4500000", unidade="m")]}

    ponto = _ponto(_avaliar(catalogo, exigencias), "atestado-acima-50")

    assert (ponto.forca, ponto.condicional) == ("fraca", True)
    # Hipótese: título próprio, que não afirma, e nenhum fundamento no cartão.
    assert ponto.titulo == "Atestado com quantidade mínima: conferir se passa de 50% da parcela"
    assert ponto.fundamentos == []
    assert ponto.resumo.startswith("Verificar quantidade total")
    assert "4.500.000 m" in ponto.argumento


def test_ponto_condicional_de_estatal_diz_que_a_14133_e_analogia(catalogo: Catalogo) -> None:
    exigencias = {"atestados": [_atestado(quantidade="4500000", unidade="m")]}

    ponto = _ponto(_avaliar(catalogo, exigencias, fonte="sanepar"), "atestado-acima-50")

    assert ponto.condicional and "como argumento por analogia" in ponto.argumento
    assert "não rege diretamente esta contratação" in ponto.argumento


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


@pytest.mark.parametrize(
    ("unidade", "esperado"),
    [
        ("m", "600 m"),
        ("m3", "600 m3"),
        ("unid.", "600 unid."),
        ("metros lineares", "600 metros lineares"),
        ("ligações de água", "600 ligações de água"),
        # Não é unidade: sai só o número.
        ("LC 123", "600,"),
        ("CF 88", "600,"),
        ("Ac 1", "600,"),
        ("km (Súmula 999)", "600,"),
    ],
)
def test_unidade_do_atestado_no_argumento(catalogo: Catalogo, unidade: str, esperado: str) -> None:
    atestado = _atestado(quantidade="600", unidade=unidade)

    ponto = _ponto(_avaliar(catalogo, {"atestados": [atestado]}), "atestado-acima-50")

    assert f"quantidade mínima de {esperado}" in ponto.argumento
    assert citacoes_fora_do_catalogo(ponto.argumento, catalogo) == []


def test_texto_da_ia_nao_entra_no_argumento(catalogo: Catalogo) -> None:
    # `descricao` e `unidade` vêm do modelo: a descrição nunca entra; a unidade, só se for
    # curta e sem cara de citação.
    atestado = _atestado(
        descricao="rede nos termos do art. 30 da Lei 8.666",
        quantidade="10",
        unidade="LC 123",
    )

    ponto = _ponto(_avaliar(catalogo, {"atestados": [atestado]}), "atestado-acima-50")

    for texto in (ponto.argumento, ponto.resumo):
        assert "8.666" not in texto and "LC 123" not in texto
        assert "rede nos termos" not in texto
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

    assert ponto.forca == "media" and f"limite de {limite}" in ponto.argumento


@pytest.mark.parametrize(
    "trecho",
    [
        "atestado de execução de rede de água em PEAD",
        # Local de execução do objeto não é exigência de sede (frase da revisão).
        "atestado de obra executada, emitido por pessoa jurídica de direito público ou"
        " privado; a obra será realizada no município de Curitiba",
        "atestado de obra executada, emitido por pessoa jurídica, sendo que a obra será"
        " realizada no município de Curitiba",
        "os serviços a serem executados no município de Curitiba exigem atestado de rede",
        "não será exigido que o atestado seja dos últimos 5 anos",
        "atestado de obra já realizada no Estado ou fora dele",
        "o contrato terá vigência nos últimos 12 meses do exercício",
    ],
)
def test_atestado_sem_limite_nao_dispara(catalogo: Catalogo, trecho: str) -> None:
    assert _ids(_avaliar(catalogo, {"atestados": [_atestado(trecho)]})) == set()


def test_limite_so_na_observacao_ou_na_descricao_da_ia_nao_dispara(catalogo: Catalogo) -> None:
    atestado = _atestado(
        "atestado de rede de água",
        descricao="atestado executado nos últimos 5 anos no Estado do Paraná",
        observacao="no mínimo 3 atestados, vedado o somatório",
    )

    assert _ids(_avaliar(catalogo, {"atestados": [atestado]})) == set()


@pytest.mark.parametrize(
    ("trecho", "restricao"),
    [
        ("apresentar no mínimo 3 (três) atestados de capacidade técnica", "número mínimo de 3"),
        ("no mínimo dois atestados", "número mínimo de 2"),
        ("não será admitido o somatório de atestados", "vedação ao somatório"),
        ("é vedado o somatório de atestados para a parcela", "vedação ao somatório"),
        ("a quantidade deverá ser comprovada em um único atestado", "um único atestado"),
        # "poderá" e "se" na frase não calam a exigência (terceira revisão).
        (
            "A licitante deverá apresentar no mínimo 2 atestados, que poderão ser de obras"
            " distintas",
            "número mínimo de 2",
        ),
        (
            "Se a licitante for consórcio, deverá apresentar no mínimo 3 atestados",
            "número mínimo de 3",
        ),
        # A negação de uma oração não desfaz a vedação da outra.
        (
            "Não é vedada a subcontratação, mas é vedado o somatório de atestados",
            "vedação ao somatório",
        ),
    ],
)
def test_numero_minimo_de_atestados_dispara(
    catalogo: Catalogo, trecho: str, restricao: str
) -> None:
    ponto = _ponto(_avaliar(catalogo, {"atestados": [_atestado(trecho)]}), "atestado-numero-minimo")

    # A restrição é admitida quando justificada: o caminho é perguntar, não impugnar.
    assert (ponto.forca, ponto.tipo_pedido) == ("fraca", "esclarecimento")
    assert restricao in ponto.argumento and "Solicita-se" in ponto.argumento


@pytest.mark.parametrize(
    "trecho",
    [
        "no mínimo 1 (um) atestado de capacidade técnica",
        "será admitido o somatório de atestados",
        # Frases da revisão: alternativa e permissão não são imposição.
        "A comprovação poderá ser feita em um único atestado ou pelo somatório de atestados",
        "Não será aceito atestado sem registro no CREA, sendo admitido o somatório de atestados",
        "não será exigido no mínimo 3 atestados",
        "comprovado em um único atestado",
        # Frases da re-revisão: dupla negação e vedação só de uma parte.
        "Não é vedado o somatório de atestados",
        "Não fica vedado o somatório de atestados",
        "A quantidade poderá ser comprovada por mais de um atestado, não sendo vedado o somatório",
        "Será permitido o somatório de atestados, sendo vedado apenas o somatório de atestados"
        " de serviços não concomitantes",
        "É permitido o somatório de atestados, sendo vedado apenas o de períodos distintos",
        "Caso apresente no mínimo 2 atestados, a licitante poderá somá-los",
    ],
)
def test_numero_minimo_de_atestados_nao_dispara(catalogo: Catalogo, trecho: str) -> None:
    exigencias = {"atestados": [_atestado(trecho)]}

    assert "atestado-numero-minimo" not in _ids(_avaliar(catalogo, exigencias))


def test_visita_obrigatoria_pede_para_verificar_a_declaracao(catalogo: Catalogo) -> None:
    exigencias = {"visita_tecnica": _cat("obrigatoria", "a visita técnica é obrigatória")}

    ponto = _ponto(_avaliar(catalogo, exigencias), "visita-tecnica-obrigatoria")

    assert (ponto.forca, ponto.tipo_pedido) == ("media", "esclarecimento")
    assert "Verificar se o edital admite declaração" in ponto.resumo
    assert "Solicita-se esclarecer se o edital admite essa declaração" in ponto.argumento
    # A peça não afirma que o edital não prevê a declaração: o Radar não leu o edital inteiro.
    assert "não prevê" not in ponto.argumento and "Requer-se" not in ponto.argumento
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
    ponto = _ponto(_avaliar(catalogo, {"consorcio": _cat("vedado", VEDACAO)}), "consorcio-vedado")

    assert (ponto.forca, ponto.tipo_pedido) == ("fraca", "esclarecimento")
    assert ponto.titulo == "Consórcio vedado: pedir a justificativa"
    assert "art. 15 da Lei nº 14.133/2021" in ponto.argumento
    assert "art. 18, inciso IX, da Lei nº 14.133/2021" in ponto.argumento
    # O precedente próprio de estatal (4506/2022) não aparece fora do regime estatal.
    assert [f.status for f in ponto.fundamentos] == ["verificado"] * 2 + ["secundario"] * 2


@pytest.mark.parametrize("consorcio", [_cat("permitido"), _cat("vedado", VEDACAO, conflito=True)])
def test_consorcio_nao_dispara(catalogo: Catalogo, consorcio: dict[str, Any]) -> None:
    assert _ids(_avaliar(catalogo, {"consorcio": consorcio})) == set()


@pytest.mark.parametrize(
    ("indice", "esperado"),
    [
        (_indice("eg", "<=", "0.5"), "EG <= 0,5"),
        (_indice("eg", "<=", "0.8"), "EG <= 0,8"),
        (_indice("lc", ">=", "1.5"), "LC >= 1,5"),
        (_indice("lc", ">=", "1.2"), "LC >= 1,2"),
        (_indice("sg", ">=", 1.2), "SG >= 1,2"),
    ],
)
def test_indice_acima_do_piso_usual_vira_pedido_de_justificativa(
    catalogo: Catalogo, indice: dict[str, Any], esperado: str
) -> None:
    resultado = _avaliar(catalogo, {"indices_contabeis": [indice]})

    assert _ids(resultado) == {"indices-contabeis"}
    ponto = _ponto(resultado, "indices-contabeis")
    assert (ponto.forca, ponto.tipo_pedido) == ("fraca", "esclarecimento")
    assert esperado in ponto.argumento and "Súmula TCU nº 289" in ponto.argumento
    assert "Requer-se" not in ponto.argumento and "peça a justificativa" in ponto.resumo
    # A jurisprudência que limita a tese vai na ressalva, não no argumento.
    assert ponto.ressalva is not None and "Acórdão TCU nº 2724/2025-Plenário" in ponto.ressalva
    assert "2724" not in ponto.argumento
    assert {f.chave for f in ponto.fundamentos}.isdisjoint(
        {"ac-2724-2025-plenario", "ac-628-2014-plenario"}
    )


@pytest.mark.parametrize(
    ("indice", "esperado"),
    [
        (_indice("lc", ">=", "2.5"), "LC >= 2,5"),
        (_indice("lg", ">", 2), "LG > 2"),
        (_indice("eg", "<=", "0.35"), "EG <= 0,35"),
    ],
)
def test_indice_muito_acima_do_usual_e_impugnacao(
    catalogo: Catalogo, indice: dict[str, Any], esperado: str
) -> None:
    resultado = _avaliar(catalogo, {"indices_contabeis": [indice]})

    assert _ids(resultado) == {"indices-contabeis-extremos"}
    ponto = _ponto(resultado, "indices-contabeis-extremos")
    assert (ponto.forca, ponto.tipo_pedido) == ("media", "impugnacao")
    assert esperado in ponto.argumento and "art. 69, § 5º, da Lei nº 14.133/2021" in ponto.argumento


def test_indice_moderado_com_pl_avisa_que_a_cumulacao_e_admitida(catalogo: Catalogo) -> None:
    exigencias = {
        "indices_contabeis": [_indice("lc", ">=", "1.2")],
        "patrimonio_liquido_minimo": _valor(None, percentual="10"),
    }

    resultado = _avaliar(catalogo, exigencias)

    # PL de 10% está no limite: não é ponto. O índice continua pergunta, com o aviso.
    assert _ids(resultado) == {"indices-contabeis"}
    assert "a cumulação é admitida quando motivada" in resultado.pontos[0].resumo


def test_indices_nao_citam_os_acordaos_retirados(catalogo: Catalogo) -> None:
    # 7982/2017-2ª Câmara (item de ciência, liquidez acima de 2) e 2923/2024-2ª Câmara
    # (capital circulante) não sustentavam a entrada: saíram do catálogo.
    assert not {"ac-7982-2017-2c", "ac-2923-2024-2c"} & set(catalogo.citacoes)
    numeros = {(c.numero, c.ano) for c in catalogo.citacoes.values() if c.tipo == "acordao"}
    assert not numeros & {("7982", "2017"), ("2923", "2024")}


@pytest.mark.parametrize(
    "indices",
    [
        [_indice("lg", ">=", "1.0")],
        [_indice("eg", "<=", "1.0")],
        [_indice("lc", ">=", "1.5", conflito=True)],
        [_indice("lc", ">=", "1.5", numero_sem_lastro=True)],
        # O segundo modelo discordou, ou um comunicado diz outra coisa: o valor não é firme.
        [_indice("lc", ">=", "1.5", verificacao="divergente")],
        [_indice("lc", ">=", "1.5", divergencia="comunicado (p. 3) diz 1; edital diz 1,5")],
        # Operador nulo: a extração achou o sentido contrário ao usual do índice.
        [_indice("lc", None, "1.5")],
        [_indice("lc", "<=", "1.5")],
        [_indice("eg", ">=", "0.5")],
        [_indice("xyz", ">=", 9)],
        [_indice("lc", ">=", None)],
        "formato inesperado",
        {"lc": {"operador": ">=", "numero": 3}},
        None,
    ],
)
def test_indice_contabil_nao_dispara(catalogo: Catalogo, indices: Any) -> None:
    assert _ids(_avaliar(catalogo, {"indices_contabeis": indices})) == set()


@pytest.mark.parametrize(
    ("trecho", "entrada"),
    [
        ("comprovação de faturamento mínimo anual de R$ 1.000.000,00", "faturamento-minimo"),
        (
            "a licitante deverá demonstrar faturamento bruto não inferior a R$ 5 milhões",
            "faturamento-minimo",
        ),
        ("será exigido índice de rentabilidade superior a 5%", "indice-de-rentabilidade"),
    ],
)
def test_faturamento_ou_rentabilidade_dispara(
    catalogo: Catalogo, trecho: str, entrada: str
) -> None:
    exigencias = {"documentos": [_cat("balanco_patrimonial", trecho)]}

    resultado = _avaliar(catalogo, exigencias)

    assert _ids(resultado) == {entrada}
    ponto = _ponto(resultado, entrada)
    assert ponto.forca == "media"
    assert "art. 69, § 2º, da Lei nº 14.133/2021" in ponto.argumento


@pytest.mark.parametrize("fonte", ["pncp", "sanepar"])
def test_faturamento_minimo_nao_cita_sumula_de_rentabilidade(
    catalogo: Catalogo, fonte: str
) -> None:
    # A súmula 289 veda índice de rentabilidade; não trata de faturamento mínimo.
    trecho = "A licitante deverá comprovar faturamento bruto anual mínimo de R$ 2.000.000,00."
    exigencias = {"documentos": [_cat("outro", trecho)]}

    ponto = _ponto(_avaliar(catalogo, exigencias, fonte=fonte), "faturamento-minimo")

    assert "289" not in ponto.argumento and "rentabilidade" not in ponto.argumento
    assert all(f.chave != "sumula-tcu-289" for f in ponto.fundamentos)


@pytest.mark.parametrize(
    "trecho",
    [
        "balanço patrimonial do último exercício",
        # Frases da revisão: cobrança do contrato e enquadramento de porte.
        "O faturamento mensal será emitido após a medição aprovada pela fiscalização",
        "Empresas com faturamento bruto anual até o limite legal terão tratamento diferenciado",
        "não será exigido faturamento mínimo das licitantes",
        "é vedada a exigência de comprovação de faturamento mínimo",
        "o faturamento mínimo mensal do contrato é de R$ 10.000,00",
        "apresentar declaração de que o faturamento não ultrapassa o mínimo previsto para EPP",
    ],
)
def test_faturamento_nao_dispara(catalogo: Catalogo, trecho: str) -> None:
    exigencias = {"documentos": [_cat("balanco_patrimonial", trecho)]}

    assert _ids(_avaliar(catalogo, exigencias)) == set()


def test_faturamento_fora_dos_documentos_de_habilitacao_nao_dispara(catalogo: Catalogo) -> None:
    trecho = "comprovação de faturamento mínimo anual de R$ 1.000.000,00"
    exigencias = {
        "atestados": [_atestado(trecho)],
        "riscos": [{"campo": "pagamento", "trecho": trecho, "pagina": 2}],
        "valor_estimado": _valor("100", trecho),
        "documentos": [_cat("outro", "certidão", observacao=trecho, descricao=trecho)],
    }

    assert not {"faturamento-minimo", "indice-de-rentabilidade"} & _ids(
        _avaliar(catalogo, exigencias)
    )


@pytest.mark.parametrize(
    ("campo", "trecho"),
    [
        ("capital_social_minimo", "Capital social mínimo de R$ 200.000,00, integralizado."),
        (
            "patrimonio_liquido_minimo",
            "A licitante deverá comprovar patrimônio líquido mínimo de R$ 200.000,00.",
        ),
    ],
)
def test_capital_ou_pl_acima_de_10_por_cento_dispara(
    catalogo: Catalogo, campo: str, trecho: str
) -> None:
    ponto = _ponto(_avaliar(catalogo, {campo: _valor("200000", trecho)}), "capital-pl-acima-10")

    # Pelo valor do cadastro (que pode somar lotes ou anos) a tese é média, não forte.
    assert ponto.forca == "media" and "20%" in ponto.argumento
    assert "art. 69, § 4º, da Lei nº 14.133/2021" in ponto.argumento
    assert "Confira a base" in ponto.resumo


def test_capital_em_percentual_escrito_no_edital_e_tese_forte(catalogo: Catalogo) -> None:
    trecho = "Patrimônio líquido não inferior a 15% (quinze por cento) do valor estimado."
    exigencias = {"patrimonio_liquido_minimo": _valor(None, trecho, percentual="15")}

    ponto = _ponto(_avaliar(catalogo, exigencias), "capital-pl-acima-10")

    assert (ponto.forca, ponto.origem, ponto.condicional) == ("forte", "lei", False)


def test_capital_sobre_o_lote_diz_que_a_base_e_o_lote(catalogo: Catalogo) -> None:
    trecho = "Capital social mínimo de 15% do valor estimado do lote."
    exigencias = {
        "capital_social_minimo": _valor(None, trecho, percentual="15", base_percentual="lote")
    }

    ponto = _ponto(_avaliar(catalogo, exigencias), "capital-pl-acima-10")

    assert "15% do valor estimado do lote ou item" in ponto.argumento
    assert "do valor do lote ou item" in ponto.resumo


@pytest.mark.parametrize(
    ("percentual", "dispara"),
    [("13", False), ("12", False), ("14", True)],
)
def test_capital_de_consorcio_com_acrescimo_legal_nao_dispara(
    catalogo: Catalogo, percentual: str, dispara: bool
) -> None:
    # A lei manda acrescer de 10% a 30% ao exigido do consórcio: até 13% é o próprio teto.
    trecho = f"Para consórcios, patrimônio líquido mínimo de {percentual}% do valor estimado."
    exigencias = {"patrimonio_liquido_minimo": _valor(None, trecho, percentual=percentual)}

    assert ("capital-pl-acima-10" in _ids(_avaliar(catalogo, exigencias))) is dispara


@pytest.mark.parametrize(
    ("exigido", "valor"),
    [
        (_valor("100000"), "1000000"),  # exatamente 10%
        (_valor("200000"), None),  # sem valor estimado não há razão
        (_valor("200000", conflito=True), "1000000"),
        (_valor("200000", numero_sem_lastro=True), "1000000"),
        (_valor("200000", verificacao="divergente"), "1000000"),
        (_valor("200000", divergencia="comunicado (p. 2) diz 100.000"), "1000000"),
        # Placeholder ou trecho que não fala de capital nem de patrimônio: não é ponto.
        (_valor("200000", "trecho"), "1000000"),
        (_valor(None), "1000000"),
        (_valor(None, percentual="10"), None),  # 10% fixado no edital: no limite
        # Percentual sobre o valor da PROPOSTA (e como teto) não é o "mínimo" da lei: não é
        # ponto firme (caso do edital da Sanepar citado na re-revisão).
        (
            _valor(
                "1320815.25",
                "patrimônio líquido de até 20% (vinte por cento) do valor da proposta",
                percentual="20",
            ),
            "6604076.24",
        ),
        (_valor("200000", "patrimônio líquido de 20% do valor da proposta"), "1000000"),
    ],
)
def test_capital_ou_pl_nao_dispara(
    catalogo: Catalogo, exigido: dict[str, Any], valor: str | None
) -> None:
    resultado = _avaliar(catalogo, {"patrimonio_liquido_minimo": exigido}, valor=valor)

    assert _ids(resultado) == set()


def test_percentual_fixado_no_edital_vale_mesmo_sem_valor_estimado(catalogo: Catalogo) -> None:
    # Formato da extração: `percentual` ao lado do `numero` (nulo sem valor estimado).
    exigencias = {
        "patrimonio_liquido_minimo": _valor(
            None, "PL de 20% do valor estimado", percentual="20", observacao="texto da IA"
        )
    }

    ponto = _ponto(_avaliar(catalogo, exigencias, valor=None), "capital-pl-acima-10")

    assert "corresponde a 20% do valor estimado da contratação" in ponto.argumento
    assert "texto da IA" not in ponto.argumento


def test_vinculo_empregaticio_dispara(catalogo: Catalogo) -> None:
    exigencias = _vinculo("o vínculo do responsável técnico deverá ser comprovado por CTPS")

    ponto = _ponto(_avaliar(catalogo, exigencias), "vinculo-empregaticio")

    assert ponto.forca == "media" and ponto.evidencias[0].campo == "qualificacao_pessoal"


@pytest.mark.parametrize(
    "exigencias",
    [
        # Frases da revisão: negação.
        _vinculo("Não será exigido vínculo empregatício do profissional, bastando declaração"),
        _vinculo("É vedada a exigência de vínculo empregatício"),
        _vinculo(
            "vínculo comprovado por carteira de trabalho, contrato de prestação de serviços ou"
            " contrato social"
        ),
        _vinculo("comprovar vínculo por CTPS ou declaração de contratação futura"),
        # Outra qualificação com o mesmo texto: o campo estruturado decide.
        _vinculo("o vínculo deverá ser comprovado por CTPS", valor="responsavel_tecnico"),
        # Fora do campo estruturado, texto solto não dispara.
        {"atestados": [_atestado("o vínculo deverá ser comprovado por CTPS")]},
        {"documentos": [_cat("outro", "o vínculo deverá ser comprovado por CTPS")]},
    ],
)
def test_vinculo_nao_dispara(catalogo: Catalogo, exigencias: dict[str, Any]) -> None:
    assert _ids(_avaliar(catalogo, exigencias)) == set()


def test_campos_sem_entrada_no_catalogo_sao_ignorados(catalogo: Catalogo) -> None:
    exigencias = {
        "subcontratacao": _cat("vedada", "é vedada a subcontratação"),
        "riscos": [{"campo": "criterio_julgamento", "trecho": "menor preço", "pagina": 1}],
        "me_epp": _cat("exclusiva"),
        # Garantia de proposta junto com patrimônio líquido não é mais ponto (a entrada saiu).
        "garantia_proposta_percentual": _valor("1"),
        "garantia_contratual_percentual": _valor("5"),
        "capital_social_minimo": _valor("50000"),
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
        ("sanepar", "SANEPAR", ("lei_13303", "fonte")),
        ("compesa", "COMPESA", ("lei_13303", "fonte")),
        ("caesb", "CAESB", ("lei_13303", "fonte")),
        ("dae_jundiai", "DAE S/A - ÁGUA E ESGOTO (JUNDIAÍ)", ("lei_13303", "fonte")),
        ("pncp", "DAE S/A - ÁGUA E ESGOTO (JUNDIAÍ)", ("lei_13303", "nome_orgao")),
        ("pncp", "Copasa MG", ("lei_13303", "nome_orgao")),
        ("pncp", "SABESP - Unidade de Negócio Norte", ("lei_13303", "nome_orgao")),
        ("pncp", "Empresa Brasileira de Correios e Telégrafos", ("lei_13303", "nome_orgao")),
        ("pncp", "Empresa Brasileira de Correios", ("lei_13303", "nome_orgao")),
        ("pncp", "EBCT - Superintendência Estadual", ("lei_13303", "nome_orgao")),
        ("pncp", "Companhia de Saneamento de Exemplo", ("lei_13303", "nome_orgao")),
        ("pncp", "Companhia Pernambucana de Saneamento", ("lei_13303", "nome_orgao")),
        ("pncp", "Companhia de Água e Esgoto do Ceará", ("lei_13303", "nome_orgao")),
        ("pncp", "Companhia Catarinense de Águas e Saneamento", ("lei_13303", "nome_orgao")),
        # Órgãos militares e siglas parecidas são administração direta (frases da revisão).
        ("pncp", "1ª Companhia de Engenharia de Combate", ("lei_14133", "nome_orgao")),
        ("pncp", "Cia de Comando da 5ª Região Militar", ("lei_14133", "nome_orgao")),
        ("pncp", "Secretaria de Estado da Saúde - S.A.S", ("lei_14133", "nome_orgao")),
        ("pncp", "Município de Exemplo", ("lei_14133", "nome_orgao")),
        ("pncp", "Agência Reguladora de Águas de Exemplo", ("lei_14133", "nome_orgao")),
        ("pncp", "Serviço Autônomo de Água e Esgoto", ("lei_14133", "nome_orgao")),
        # Autarquias e serviços municipais de saneamento (terceira revisão).
        ("pncp", "SAMAE de Blumenau", ("lei_14133", "nome_orgao")),
        ("pncp", "Serviço Municipal Autônomo de Água e Esgoto", ("lei_14133", "nome_orgao")),
        ("pncp", "Serviço Municipal de Água e Esgoto", ("lei_14133", "nome_orgao")),
        ("pncp", "DMAE", ("lei_14133", "nome_orgao")),
        ("pncp", "SANEP", ("lei_14133", "nome_orgao")),
        ("pncp", "SEMASA Itajaí", ("lei_14133", "nome_orgao")),
        (
            "pncp",
            "Superintendência de Água e Esgotos de Ituiutaba",
            ("lei_14133", "nome_orgao"),
        ),
        ("pncp", "Departamento Municipal de Água e Esgoto", ("lei_14133", "nome_orgao")),
        ("pncp", "Conselho Regional de Engenharia", ("lei_14133", "nome_orgao")),
        ("pncp", "Assembleia Legislativa", ("lei_14133", "nome_orgao")),
        ("pncp", "Hospital de Clínicas", ("lei_14133", "nome_orgao")),
        # O nome do PNCP vem sem o ponto final da sigla.
        ("pncp", "DAE S.A - Água e Esgoto", ("lei_13303", "nome_orgao")),
        ("pncp", "DAE SA Jundiaí", ("lei_13303", "nome_orgao")),
        # Siglas da lista compartilhada (radar/editais/estatais.toml).
        ("pncp", "EMBASA", ("lei_13303", "nome_orgao")),
        ("pncp", "Saneago - Saneamento de Goiás S.A.", ("lei_13303", "nome_orgao")),
        ("pncp", "SANESUL", ("lei_13303", "nome_orgao")),
        ("pncp", "Empresa Baiana de Águas e Saneamento S.A.", ("lei_13303", "nome_orgao")),
        # Estatal fora da lista não cai na Lei 14.133 em silêncio (frases da re-revisão).
        ("pncp", "Petrobras", ("nao_identificado", "padrao")),
        ("pncp", "Banco do Brasil S.A.", ("nao_identificado", "padrao")),
        ("pncp", "Companhia Docas do Pará", ("nao_identificado", "padrao")),
        (
            "pncp",
            "Companhia de Desenvolvimento dos Vales do São Francisco",
            ("nao_identificado", "padrao"),
        ),
        ("pncp", None, ("nao_identificado", "padrao")),
        ("fonte_nova", "", ("nao_identificado", "padrao")),
    ],
)
def test_regime_pela_fonte_ou_pelo_nome_do_orgao(
    catalogo: Catalogo, fonte: str, orgao: str | None, esperado: tuple[str, str]
) -> None:
    assert regime_do_edital(fonte, orgao, catalogo) == esperado


def test_estatal_cita_a_14133_como_analogia_moderada_e_com_forca_menor(
    catalogo: Catalogo,
) -> None:
    trecho = "Patrimônio líquido mínimo de 20% (vinte por cento) do valor estimado."
    exigencias = {
        "patrimonio_liquido_minimo": _valor(None, trecho, percentual="20"),
        "consorcio": _cat("vedado", "É vedada a participação de empresas em consórcio."),
    }

    direta = _avaliar(catalogo, exigencias, fonte="pncp")
    estatal = _avaliar(catalogo, exigencias, fonte="sanepar")

    assert (direta.regime, estatal.regime) == ("lei_14133", "lei_13303")
    pl_direta = _ponto(direta, "capital-pl-acima-10")
    pl_estatal = _ponto(estatal, "capital-pl-acima-10")
    assert (pl_direta.forca, pl_estatal.forca) == ("forte", "fraca")
    assert "analogia" not in pl_direta.argumento
    assert "pode ser invocado como argumento por analogia" in pl_estatal.argumento
    assert "não rege diretamente esta contratação" in pl_estatal.argumento
    assert not any(f.por_analogia for f in pl_direta.fundamentos)
    # A Lei 14.133 entra como analogia; a Lei 13.303, que rege a estatal, não.
    analogias = {f.chave: f.por_analogia for f in pl_estatal.fundamentos if f.tipo == "lei"}
    assert analogias == {"l14133-art69-p4": True, "l13303-art58-III": False}
    assert (pl_direta.origem, pl_estatal.origem) == ("lei", "analogia")
    assert _ponto(estatal, "consorcio-vedado").forca == "fraca"
    # O precedente próprio de estatal aparece só no regime estatal, como "a conferir".
    chaves = {f.chave: f.status for f in _ponto(estatal, "consorcio-vedado").fundamentos}
    assert chaves["ac-4506-2022-1c"] == "secundario"


def test_nenhum_texto_de_estatal_diz_que_a_14133_e_aplicavel(catalogo: Catalogo) -> None:
    for entrada in catalogo.entradas:
        for texto in (entrada.texto_modelo_13303, entrada.texto_condicional_13303):
            assert texto is None or "aplicáve" not in texto, entrada.id


def test_citacao_da_13303_so_aparece_no_regime_estatal(catalogo: Catalogo) -> None:
    exigencias = {"indices_contabeis": [_indice("eg", "<=", "0.5")]}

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


def test_carnaval_e_corpus_christi_nao_sao_dias_uteis() -> None:
    # Páscoa de 2027: 28/03. Carnaval: seg 08/02 e ter 09/02. Corpus Christi: qui 27/05.
    assert not dia_util(date(2027, 2, 8)) and not dia_util(date(2027, 2, 9))
    assert dia_util(date(2027, 2, 5)) and dia_util(date(2027, 2, 10))
    assert not dia_util(date(2027, 5, 27)) and dia_util(date(2027, 5, 28))
    # Páscoa de 2026: 05/04. Carnaval: 16 e 17/02. Corpus Christi: 04/06.
    assert not dia_util(date(2026, 2, 16)) and not dia_util(date(2026, 2, 17))
    assert not dia_util(date(2026, 6, 4))


def test_sessao_logo_depois_do_carnaval_nao_poe_o_limite_na_segunda_de_carnaval(
    catalogo: Catalogo,
) -> None:
    # Cenário da revisão: sessão na quinta 11/02/2027. Contando para trás: qua 10, sex 05,
    # qui 04 (segunda 08 e terça 09 são Carnaval).
    sessao = datetime(2027, 2, 11, 10, 0)
    hoje = date(2027, 1, 20)

    direta = avaliar(
        {},
        DadosEdital(fonte="pncp", orgao_nome="Prefeitura", data_encerramento=sessao),
        catalogo,
        hoje,
    ).prazo
    estatal = avaliar({}, DadosEdital(fonte="sanepar", data_abertura=sessao), catalogo, hoje).prazo

    assert (direta.data_limite, direta.data_segura) == (date(2027, 2, 4), date(2027, 2, 3))
    # Estatal, 5 dias úteis: qua 10, sex 05, qui 04, qua 03, ter 02.
    assert (estatal.data_limite, estatal.data_segura) == (date(2027, 2, 2), date(2027, 2, 1))


def test_dias_uteis_restantes_contam_hoje_e_o_limite() -> None:
    # Seg 30/11 a sex 04/12: cinco dias úteis.
    assert dias_uteis_entre(date(2026, 11, 30), date(2026, 12, 4)) == 5
    assert dias_uteis_entre(date(2026, 12, 4), date(2026, 12, 4)) == 1
    assert dias_uteis_entre(date(2026, 12, 5), date(2026, 12, 4)) == 0


def test_prazo_tem_limite_estimado_data_segura_e_sessao_considerada(catalogo: Catalogo) -> None:
    aberto = avaliar({}, _edital(), catalogo, HOJE).prazo
    vencido = avaliar({}, _edital(), catalogo, date(2026, 12, 7)).prazo

    assert (aberto.data_limite, aberto.data_segura) == (date(2026, 12, 4), date(2026, 12, 3))
    assert (aberto.dias_uteis_restantes, aberto.vencido) == (5, False)
    assert (aberto.data_sessao, aberto.origem_sessao) == (ABERTURA, "encerramento")
    assert (vencido.dias_uteis_restantes, vencido.vencido) == (0, True)
    assert aberto.origem == "lei" and aberto.fundamento is not None
    assert aberto.fundamento.texto == "art. 164 da Lei nº 14.133/2021"
    for trecho in ("Estimativa", "prevalece", "data segura", "leitura mais restritiva"):
        assert trecho in aberto.aviso


def test_prazo_sem_data_de_sessao(catalogo: Catalogo) -> None:
    prazo = avaliar({}, DadosEdital(fonte="pncp"), catalogo, HOJE).prazo

    assert (prazo.data_sessao, prazo.data_limite, prazo.data_segura) == (None, None, None)
    assert (prazo.dias_uteis_restantes, prazo.vencido) == (None, None)


def test_prazo_de_estatal_e_de_5_dias_uteis_pela_lei_13303(catalogo: Catalogo) -> None:
    prazo = avaliar({}, _edital("sanepar"), catalogo, HOJE).prazo

    # Sessão na quarta 09/12/2026: 08, 07, 04, 03 e 02/12.
    assert (prazo.dias_uteis_antes, prazo.data_limite) == (5, date(2026, 12, 2))
    assert prazo.data_segura == date(2026, 12, 1)
    assert prazo.fundamento is not None
    assert prazo.fundamento.texto == "art. 87, § 1º, da Lei nº 13.303/2016"
    assert prazo.fundamento.status == "verificado" and not prazo.fundamento.por_analogia
    assert "art. 87, § 1º, da Lei nº 13.303/2016" in prazo.aviso
    assert "antes da data fixada para a ocorrência do certame" in prazo.aviso
    assert "regulamento interno da empresa e do edital, que prevalecem" in prazo.aviso
    assert "pedido de esclarecimento" in prazo.aviso
    assert citacoes_fora_do_catalogo(prazo.aviso, catalogo) == []


def test_estatal_reconhecida_pelo_nome_tambem_tem_5_dias(catalogo: Catalogo) -> None:
    prazo = avaliar({}, _edital("pncp", orgao="Copasa MG"), catalogo, HOJE).prazo

    assert (prazo.dias_uteis_antes, prazo.data_limite) == (5, date(2026, 12, 2))


def _prazo_do_processo(**campos: Any) -> dict[str, Any]:
    base = {"tipo": "impugnacao", "data": None, "dias_antes": None, "dias_uteis": False}
    return {**base, "trecho": "impugnações até...", "pagina": 2, **campos}


def test_prazo_relativo_lido_no_edital_prevalece_quando_e_mais_restritivo(
    catalogo: Catalogo,
) -> None:
    prazos = [_prazo_do_processo(dias_antes=7, dias_uteis=True)]

    prazo = avaliar({"prazos_processo": prazos}, _edital("sanepar"), catalogo, HOJE).prazo

    # Sessão na quarta 09/12: 7 dias úteis antes é 30/11.
    assert (prazo.origem, prazo.dias_uteis_antes) == ("edital", 7)
    assert (prazo.data_limite, prazo.data_segura) == (date(2026, 11, 30), date(2026, 11, 27))
    assert prazo.evidencia is not None and prazo.evidencia.trecho == "impugnações até..."
    assert not prazo.edital_mais_curto
    # Com o prazo do próprio edital, o aviso não repete o prazo da lei.
    assert "5 dias úteis" not in prazo.aviso


@pytest.mark.parametrize(
    ("fonte", "prazos", "dias", "limite"),
    [
        # Estatal: "2 dias úteis" no edital não derruba os 5 da lei.
        ("sanepar", [_prazo_do_processo(dias_antes=2, dias_uteis=True)], 5, date(2026, 12, 2)),
        ("sanepar", [_prazo_do_processo(data="2026-12-07")], 5, date(2026, 12, 2)),
        # Lei 14.133: "1 dia útil" no edital não derruba os 3 da lei.
        ("pncp", [_prazo_do_processo(dias_antes=1, dias_uteis=True)], 3, date(2026, 12, 4)),
        ("pncp", [_prazo_do_processo(dias_antes=1, dias_uteis=False)], 3, date(2026, 12, 4)),
    ],
)
def test_prazo_do_edital_mais_curto_que_o_legal_nao_prevalece(
    catalogo: Catalogo, fonte: str, prazos: Any, dias: int, limite: date
) -> None:
    prazo = avaliar({"prazos_processo": prazos}, _edital(fonte), catalogo, HOJE).prazo

    assert (prazo.origem, prazo.dias_uteis_antes, prazo.data_limite) == ("lei", dias, limite)
    assert prazo.edital_mais_curto and prazo.evidencia is not None
    assert "o Radar manteve o legal, mais restritivo" in prazo.aviso
    assert citacoes_fora_do_catalogo(prazo.aviso, catalogo) == []


def test_regime_nao_identificado_mostra_os_dois_prazos_e_usa_o_mais_restritivo(
    catalogo: Catalogo,
) -> None:
    resultado = avaliar(
        {"consorcio": _cat("vedado", VEDACAO)}, _edital("pncp", orgao="Petrobras"), catalogo, HOJE
    )
    prazo = resultado.prazo

    assert (resultado.regime, resultado.regime_origem) == ("nao_identificado", "padrao")
    assert {(o.regime, o.dias_uteis_antes, o.data_limite) for o in prazo.opcoes} == {
        ("lei_14133", 3, date(2026, 12, 4)),
        ("lei_13303", 5, date(2026, 12, 2)),
    }
    # O limite e a data segura são os do prazo mais restritivo (5 dias úteis).
    assert (prazo.dias_uteis_antes, prazo.data_limite) == (5, date(2026, 12, 2))
    assert prazo.data_segura == date(2026, 12, 1)
    assert prazo.fundamento is not None
    assert prazo.fundamento.texto == "art. 87, § 1º, da Lei nº 13.303/2016"
    for trecho in (
        "não identificou se o órgão é estatal",
        "5 dias úteis antes da data fixada para a ocorrência do certame",
        "art. 164 da Lei nº 14.133/2021",
        "usam o mais restritivo",
    ):
        assert trecho in prazo.aviso
    assert citacoes_fora_do_catalogo(prazo.aviso, catalogo) == []
    # Os pontos saem com o texto que afirma menos (o da estatal), e não há minuta.
    ponto = _ponto(resultado, "consorcio-vedado")
    assert ponto.forca == "fraca" and "argumento por analogia" in ponto.argumento
    assert gerar_minuta(resultado, DADOS_MINUTA, catalogo, HOJE) is None


def test_regime_conhecido_tem_uma_opcao_de_prazo_so(catalogo: Catalogo) -> None:
    direta = avaliar({}, _edital(), catalogo, HOJE).prazo
    estatal = avaliar({}, _edital("sanepar"), catalogo, HOJE).prazo

    assert [(o.regime, o.dias_uteis_antes) for o in direta.opcoes] == [("lei_14133", 3)]
    assert [(o.regime, o.dias_uteis_antes) for o in estatal.opcoes] == [("lei_13303", 5)]


def test_prazo_em_data_por_extenso_lida_no_edital_prevalece(catalogo: Catalogo) -> None:
    prazos = [_prazo_do_processo(data="2026-12-01", hora="17:00")]

    prazo = avaliar({"prazos_processo": prazos}, _edital(), catalogo, HOJE).prazo

    assert (prazo.origem, prazo.dias_uteis_antes) == ("edital", None)
    assert (prazo.data_limite, prazo.data_segura) == (date(2026, 12, 1), date(2026, 11, 30))


def test_prazo_em_dias_corridos_recua_para_dia_util(catalogo: Catalogo) -> None:
    # 3 dias corridos antes da quarta 09/12 é domingo 06/12: vale a sexta 04/12.
    prazos = [_prazo_do_processo(dias_antes=3, dias_uteis=False)]

    prazo = avaliar({"prazos_processo": prazos}, _edital(), catalogo, HOJE).prazo

    assert (prazo.origem, prazo.data_limite) == ("edital", date(2026, 12, 4))


@pytest.mark.parametrize(
    "prazos",
    [
        # Só `tipo = "impugnacao"` é prazo de protocolo: esclarecimento, sessão e visita não.
        [_prazo_do_processo(tipo="esclarecimento", dias_antes=1, dias_uteis=True)],
        [_prazo_do_processo(tipo="sessao", data="2026-12-01")],
        [_prazo_do_processo(dias_antes=99, dias_uteis=True)],
        [_prazo_do_processo()],
        # Data "limite" depois da sessão, ou anos antes dela, é leitura errada.
        [_prazo_do_processo(data="2026-12-20")],
        [_prazo_do_processo(data="2020-12-01")],
        {"impugnacao": {"numero": 1}},
        "texto solto",
    ],
)
def test_prazo_do_edital_inaproveitavel_cai_no_do_catalogo(catalogo: Catalogo, prazos: Any) -> None:
    prazo = avaliar({"prazos_processo": prazos}, _edital(), catalogo, HOJE).prazo

    assert (prazo.origem, prazo.dias_uteis_antes) == ("lei", 3)
    assert prazo.data_limite == date(2026, 12, 4)
    assert prazo.evidencia is None and not prazo.edital_mais_curto


def test_data_da_sessao_por_fonte_e_a_mais_cedo_para_fonte_desconhecida(
    catalogo: Catalogo,
) -> None:
    cedo, tarde = datetime(2026, 11, 20, 8), datetime(2026, 12, 9, 11)

    assert data_do_certame("pncp", cedo, tarde, catalogo) == (tarde, "encerramento")
    assert data_do_certame("caesb", cedo, tarde, catalogo) == (tarde, "encerramento")
    assert data_do_certame("sanepar", tarde, cedo, catalogo) == (tarde, "abertura")
    # Fonte nova: o lado seguro é a data mais cedo (o limite sai antes, nunca depois).
    assert data_do_certame("fonte_nova", cedo, tarde, catalogo) == (cedo, "mais_cedo")
    assert data_do_certame("fonte_nova", tarde, cedo, catalogo) == (cedo, "mais_cedo")
    # A data da sessão da fonte falta: a que houver.
    assert data_do_certame("pncp", cedo, None, catalogo) == (cedo, "mais_cedo")
    assert data_do_certame("pncp", None, None, catalogo) == (None, None)


# ------------------------------------------------------------------------------------------
# Validador de citações e minuta
# ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "Conforme o Acórdão 1234/2020-Plenário, a exigência é irregular.",
        "Ac. 2291/2021 veda o somatório.",
        "Acórdão TCU nº 825/2018-Plenário",  # número do catálogo, ano errado
        "Acórdão TCU nº 825/2019-2ª Câmara",  # colegiado errado
        "Acórdão nº 2622 de 2013",
        "A Súmula TCU nº 222 trata do tema.",
        "Súmula 30 do TCE-SP",
        "Súmula STJ 263",  # número do catálogo, tribunal errado
        "nos termos do art. 30 da Lei nº 14.133/2021",
        "art. 58 da Lei 14.133",  # o art. 58 do catálogo é da Lei 13.303
        "art. 58, inciso II, da Lei nº 14.133/2021",
        "art. 67, § 9º, da Lei nº 14.133/2021",  # parágrafo fora do catálogo
        "arts. 67 e 70 da Lei nº 14.133/2021",
        "art. 67 da Lei 8.666/1993",
        "Lei 8.666",
        "o Decreto nº 10.024/2019 dispõe",
        "Instrução Normativa SEGES nº 3/2018",
        "IN 5/2017",
        "IN SEGES nº 5",
        "Tema 1.038 do STJ",
        "REsp 1.234.567",
        "jurisprudência pacífica do TCU",
        "conforme o parágrafo único",
        # Sufixo colado a uma citação do catálogo (re-revisão).
        "Súmula TCU nº 2630",
        "Súmula TCU nº 263/2011",
        "Lei nº 14.133/2022",
        "art. 15 da Lei nº 14.133/20210",
        "Acórdão TCU nº 825/2019-Plenários",
        "LC 123/2006",
        "Ac 1234/2020",
        "L. 8666",
        "Orientação Normativa AGU 5",
        "nos termos do Código Civil",
        "Parecer 5/2020",
        "conforme a CF",
        "nos termos do inciso II",
    ],
)
def test_validador_reprova_citacao_fora_do_catalogo(catalogo: Catalogo, texto: str) -> None:
    assert citacoes_fora_do_catalogo(texto, catalogo) != []


@pytest.mark.parametrize(
    "texto",
    [
        "art. 67, § 2º, da Lei nº 14.133/2021 e Súmula TCU nº 263",
        "art. 67, inciso I, da Lei nº 14.133/2021; art. 87, § 1º, da Lei nº 13.303/2016",
        "Acórdão TCU nº 825/2019-Plenário e Acórdão TCU nº 2353/2024-2ª Câmara",
        "Lei 13.303/2016, por analogia a Lei 14.133",
        "texto sem citação nenhuma, com 3 dias úteis e R$ 1.234,56 em 04/12/2026",
        "> o edital cita o art. 30 da Lei 8.666/1993, o Acórdão 1/2001 e a IN 5/2017",
    ],
)
def test_validador_aprova_o_que_esta_no_catalogo_e_o_trecho_citado(
    catalogo: Catalogo, texto: str
) -> None:
    assert citacoes_fora_do_catalogo(texto, catalogo) == []


def test_validador_aprova_toda_citacao_do_catalogo_por_extenso(catalogo: Catalogo) -> None:
    for citacao in catalogo.citacoes.values():
        assert citacoes_fora_do_catalogo(citacao.texto(), catalogo) == [], citacao.chave
        assert citacoes_fora_do_catalogo(citacao.resumo, catalogo) == [], citacao.chave


def _tudo() -> dict[str, Any]:
    """Exigências que disparam todas as entradas do catálogo."""
    return {
        "atestados": [
            _atestado(
                "apresentar no mínimo 3 atestados de obra executada nos últimos 5 anos,"
                " conforme art. 30 da Lei 8.666/1993",
                quantidade="6000",
                unidade="m",
                quantidade_total="10000",
            ),
            _atestado("atestado de 100 km", quantidade="100", unidade="km"),
            _atestado(
                "atestado de capacidade técnica com no mínimo 70% do quantitativo previsto",
                quantidade="70",
                unidade="%",
            ),
        ],
        "visita_tecnica": _cat("obrigatoria", "visita obrigatória"),
        "consorcio": _cat("vedado", "vedada a participação de consórcios"),
        "indices_contabeis": [_indice("eg", "<=", "0.5"), _indice("lg", ">=", "2.5")],
        "documentos": [
            _cat("outro", "comprovar faturamento mínimo anual de R$ 5 milhões"),
            _cat("outro", "será exigido índice de rentabilidade superior a 5%"),
        ],
        "patrimonio_liquido_minimo": _valor("200000", "PL mínimo"),
        **_vinculo("o profissional deverá comprovar vínculo por CTPS assinada"),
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
    assert ("argumento por analogia" in minuta) == (fonte == "sanepar")
    # Entram os pontos que a tela mostra; a hipótese, só nas notas internas.
    for ponto in resultado.pontos:
        if _escondido_na_tela(ponto):
            continue
        assert ponto.titulo in minuta and ponto.argumento in minuta
        for evidencia in ponto.evidencias:
            assert f"> {evidencia.trecho}" in minuta


def _escondido_na_tela(ponto: PontoContestavel) -> bool:
    """A regra da tela (`agrupar` em `PontosContestaveis.tsx`), escrita de novo aqui: some o
    ponto firme de impugnação com tese fraca. Pergunta aparece sempre; hipótese fica recolhida."""
    return not ponto.condicional and ponto.tipo_pedido == "impugnacao" and ponto.forca == "fraca"


@pytest.mark.parametrize("fonte", ["pncp", "sanepar"])
def test_minuta_nunca_contem_ponto_que_a_tela_esconde(catalogo: Catalogo, fonte: str) -> None:
    resultado = _avaliar(catalogo, _tudo(), fonte=fonte)
    escondidos = [p for p in resultado.pontos if _escondido_na_tela(p)]
    hipoteses = [p for p in resultado.pontos if p.condicional]
    # Na estatal as teses por analogia são fracas: é lá que há o que esconder.
    assert bool(escondidos) == (fonte == "sanepar") and hipoteses
    assert pontos_da_peca(resultado.pontos) == [
        p for p in resultado.pontos if not p.condicional and not _escondido_na_tela(p)
    ]

    minuta = gerar_minuta(resultado, DADOS_MINUTA, catalogo, HOJE)
    assert minuta is not None
    peca, notas = minuta.split(f"## {CORTE}")

    visiveis = {p.titulo for p in resultado.pontos if not _escondido_na_tela(p)}
    for ponto in escondidos:
        # Nem na peça nem nas notas internas: título, argumento e trecho só dele.
        assert ponto.titulo not in visiveis
        assert ponto.titulo not in minuta and ponto.argumento not in minuta, ponto.id
    # Hipótese não entra na peça; fica nas notas, fora do pedido.
    for ponto in hipoteses:
        assert ponto.titulo not in peca and ponto.argumento not in peca, ponto.id
        assert ponto.titulo in notas
    # Esclarecimento e impugnação em seções separadas, cada ponto na sua.
    assert peca.index("## Pedido de esclarecimento") < peca.index("## Impugnação")
    esclarecimento = peca[peca.index("## Pedido de esclarecimento") : peca.index("## Impugnação")]
    impugnacao = peca[peca.index("## Impugnação") :]
    for ponto in pontos_da_peca(resultado.pontos):
        propria, outra = (
            (esclarecimento, impugnacao)
            if ponto.tipo_pedido == "esclarecimento"
            else (impugnacao, esclarecimento)
        )
        assert ponto.argumento in propria and ponto.argumento not in outra, ponto.id
        assert ponto.tipo_pedido == "esclarecimento" or ponto.forca != "fraca"


def test_so_tese_fraca_de_impugnacao_nao_gera_minuta(catalogo: Catalogo) -> None:
    # Vínculo de emprego em estatal é tese por analogia, fraca: a tela esconde, não há peça.
    exigencias = _vinculo("o vínculo do responsável técnico deverá ser comprovado por CTPS")
    resultado = _avaliar(catalogo, exigencias, fonte="sanepar")
    assert [(p.forca, p.condicional) for p in resultado.pontos] == [("fraca", False)]

    assert pontos_da_peca(resultado.pontos) == []
    assert gerar_minuta(resultado, DADOS_MINUTA, catalogo, HOJE) is None


@pytest.mark.parametrize("fonte", ["pncp", "sanepar"])
def test_minuta_separa_o_que_se_protocola_das_notas_internas(
    catalogo: Catalogo, fonte: str
) -> None:
    resultado = _avaliar(catalogo, _tudo(), fonte=fonte)
    minuta = gerar_minuta(resultado, DADOS_MINUTA, catalogo, HOJE)
    assert minuta is not None

    peca, notas = minuta.split(f"## {CORTE}")

    # Na peça: nada de força, de "a conferir", de acórdão, de prazo ou de ponto condicional.
    for interno in ("Força estimada", "A conferir", "Acórdão", "Limite estimado", "Radar não"):
        assert interno not in peca, interno
    assert "## Pedido" in peca and "[Nome e assinatura do representante legal]" in peca
    # Nas notas: as duas datas, a sessão considerada e os fundamentos com o status.
    limite, segura = (
        ("02/12/2026", "01/12/2026")
        if fonte == "sanepar"
        else (
            "04/12/2026",
            "03/12/2026",
        )
    )
    assert f"Limite estimado: {limite}" in notas
    assert f"Data segura para protocolar: {segura}" in notas
    assert "Sessão considerada: 09/12/2026 11:00" in notas
    assert "A conferir no inteiro teor antes de citar" in notas
    assert "Conferido na fonte oficial" in notas and "Força estimada da tese" in notas
    assert "Hipóteses a conferir antes de protocolar (fora do pedido)" in notas
    # A origem do argumento e a ressalva (o que limita a tese) ficam só nas notas.
    assert "De onde vem o argumento" in notas and "De onde vem o argumento" not in peca
    assert "Ressalva (o que limita a tese" in notas and "Ressalva" not in peca
    assert "Acórdão TCU nº 2387/2014-Plenário" in notas


def test_minuta_so_com_ponto_condicional_ou_sem_ponto_e_nula(catalogo: Catalogo) -> None:
    so_condicional = _avaliar(catalogo, {"atestados": [_atestado(quantidade="100", unidade="km")]})
    assert [p.condicional for p in so_condicional.pontos] == [True]

    assert gerar_minuta(so_condicional, DADOS_MINUTA, catalogo, HOJE) is None
    assert gerar_minuta(_avaliar(catalogo, {}), DADOS_MINUTA, catalogo, HOJE) is None


def test_minuta_so_de_esclarecimento_nao_pede_retificacao(catalogo: Catalogo) -> None:
    resultado = _avaliar(catalogo, {"visita_tecnica": _cat("obrigatoria", "visita obrigatória")})

    minuta = gerar_minuta(resultado, DADOS_MINUTA, catalogo, HOJE)

    assert minuta is not None and "## Impugnação" not in minuta
    assert "retificação do edital" not in minuta
    assert "Solicita-se esclarecer se o edital admite essa declaração" in minuta


def test_minuta_avisa_prazo_vencido(catalogo: Catalogo) -> None:
    resultado = avaliar(
        {"consorcio": _cat("vedado", VEDACAO)}, _edital(), catalogo, date(2026, 12, 8)
    )

    minuta = gerar_minuta(resultado, DADOS_MINUTA, catalogo, date(2026, 12, 8))

    assert minuta is not None and "PRAZO ESTIMADO JÁ VENCIDO" in minuta


@pytest.mark.parametrize(
    ("acrescimo", "achado"),
    [
        (" Ver o Acórdão 1234/2020-Plenário.", "Acórdão"),
        (" Ver o art. 67, § 9º, da Lei nº 14.133/2021.", "art. 6"),
        (" Conforme o Tema 1.038.", "Tema 1"),
    ],
)
def test_minuta_nao_sai_com_citacao_fora_do_catalogo(
    catalogo: Catalogo, acrescimo: str, achado: str
) -> None:
    resultado = _avaliar(catalogo, {"consorcio": _cat("vedado", VEDACAO)})
    ponto = resultado.pontos[0]
    adulterado = resultado.model_copy(
        update={"pontos": [ponto.model_copy(update={"argumento": ponto.argumento + acrescimo})]}
    )

    with pytest.raises(CitacaoForaDoCatalogo) as erro:
        gerar_minuta(adulterado, DADOS_MINUTA, catalogo, HOJE)

    assert achado in erro.value.citacoes
