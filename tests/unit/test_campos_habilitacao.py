"""Campos de habilitação novos (subcontratação, qualificação do profissional, índices
contábeis e patrimônio em percentual): ancoragem, junção e comparação com o perfil. Sem o dado
no perfil, ou com o número que não confere, o resultado é `verificar`, nunca `atende`."""

from decimal import Decimal
from functools import partial

import pytest

from radar.analise.comparacao import Comparacao
from radar.analise.comparacao import comparar as _comparar
from radar.analise.exigencias import Achado, Exigencias
from radar.analise.medicao import TODOS
from radar.analise.normalizacao import ancorar, juntar, operador_do_indice
from radar.analise.perfil import IndicesPerfil, Perfil, ler_perfil

# Estes testes medem a regra de cada campo; a contenção dos campos sem acerto medido tem
# teste próprio (test_contencao_campos_ia.py).
comparar = partial(_comparar, medidos=TODOS)


def _achado(campo: str, valor: str, numero: float | None, unidade: str, trecho: str) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


def _perfil(**extras: object) -> Perfil:
    base: dict[str, object] = dict(
        porte="demais",
        capital_social=Decimal("1000000"),
        patrimonio_liquido=Decimal("1500000"),
        garantia_maxima_percentual=Decimal("5"),
        faz_visita_tecnica=True,
        depende_de_consorcio=False,
        documentos=[],
    )
    return Perfil.model_validate({**base, **extras})


def _extrair(
    texto: str, achados: list[Achado], valor_estimado: Decimal | None = None
) -> tuple[Exigencias, int]:
    ancorados, descartados = ancorar(achados, f"[[pagina 7]]\n{texto}", 7)
    exigencias, fora = juntar(ancorados, valor_estimado)
    return exigencias, descartados + fora


def _item(comparacao: Comparacao, campo: str) -> tuple[str, str]:
    item = next(i for i in comparacao.itens if i.campo == campo)
    return item.situacao, item.motivo


# --- subcontratação ---------------------------------------------------------------------------

VEDADA = "18.1. Não será permitida a subcontratação total ou parcial do objeto deste contrato."
PARCIAL = (
    "18.1. Será admitida a subcontratação parcial do objeto, até o limite de 30% (trinta por"
    " cento) do valor do contrato, mediante autorização prévia."
)


def test_subcontratacao_parcial_com_teto_e_pagina() -> None:
    exigencias, descartados = _extrair(
        PARCIAL, [_achado("subcontratacao", "parcial", 30, "%", PARCIAL)]
    )
    sub = exigencias.subcontratacao
    assert sub is not None and descartados == 0
    assert (sub.valor, sub.percentual_maximo, sub.pagina) == ("parcial", Decimal("30"), 7)
    assert sub.trecho == PARCIAL


def test_subcontratacao_sem_lastro_e_descartada() -> None:
    """Trecho que não existe no edital, e trecho que não fala de subcontratação."""
    consorcio = "Não será permitida a participação de empresas reunidas em consórcio."
    exigencias, descartados = _extrair(
        f"{VEDADA}\n{consorcio}",
        [
            _achado("subcontratacao", "vedada", None, "", "É vedada a subcontratação do objeto."),
            _achado("subcontratacao", "vedada", None, "", consorcio),
        ],
    )
    assert exigencias.subcontratacao is None and descartados == 2


def test_subcontratacao_citada_sem_o_nao_nao_vira_permitida() -> None:
    """ "Não será permitida a subcontratação" citado como "Será permitida..." (regra do #65)."""
    citado = "permitida a subcontratação total ou parcial do objeto deste contrato."
    exigencias, descartados = _extrair(
        VEDADA, [_achado("subcontratacao", "permitida", None, "", citado)]
    )
    assert exigencias.subcontratacao is None and descartados == 1
    exigencias, _ = _extrair(VEDADA, [_achado("subcontratacao", "vedada", None, "", citado)])
    assert exigencias.subcontratacao is not None
    assert exigencias.subcontratacao.trecho.startswith("Não será permitida")


def test_subcontratacao_percentual_divergente_fica_a_verificar() -> None:
    """O modelo diz 50% e o edital 30%: o teto some e a comparação dá `verificar`."""
    exigencias, _ = _extrair(PARCIAL, [_achado("subcontratacao", "parcial", 50, "%", PARCIAL)])
    sub = exigencias.subcontratacao
    assert sub is not None and sub.percentual_maximo is None and sub.numero_sem_lastro
    comparacao = comparar(exigencias, _perfil(subcontratacao_percentual=Decimal("10")), False)
    assert _item(comparacao, "subcontratacao")[0] == "verificar"
    assert comparacao.veredito == "verificar"


def test_subcontratacao_vedada_em_um_trecho_e_permitida_em_outro_e_conflito() -> None:
    texto = f"{VEDADA}\n{PARCIAL}"
    exigencias, _ = _extrair(
        texto,
        [
            _achado("subcontratacao", "parcial", 30, "%", PARCIAL),
            _achado("subcontratacao", "vedada", None, "", VEDADA),
        ],
    )
    sub = exigencias.subcontratacao
    assert sub is not None and sub.valor == "vedada" and sub.conflito
    comparacao = comparar(exigencias, _perfil(subcontratacao_percentual=Decimal("0")), False)
    assert _item(comparacao, "subcontratacao")[0] == "verificar"


@pytest.mark.parametrize(
    ("valor", "teto", "do_perfil", "situacao"),
    [
        ("vedada", None, None, "verificar"),
        ("vedada", None, "0", "atende"),
        ("vedada", None, "20", "nao_atende"),
        ("parcial", "30", None, "verificar"),
        ("parcial", "30", "20", "atende"),
        ("parcial", "30", "40", "nao_atende"),
        ("parcial", None, "20", "verificar"),
        ("parcial", None, "0", "atende"),
        ("permitida", None, None, "verificar"),
        ("permitida", None, "40", "atende"),
    ],
)
def test_subcontratacao_contra_o_perfil(
    valor: str, teto: str | None, do_perfil: str | None, situacao: str
) -> None:
    exigencias = Exigencias.model_validate(
        {
            "subcontratacao": {
                "valor": valor,
                "trecho": "t",
                "pagina": 1,
                "percentual_maximo": teto,
            }
        }
    )
    perfil = _perfil(subcontratacao_percentual=do_perfil)
    assert _item(comparar(exigencias, perfil, False), "subcontratacao")[0] == situacao


# --- qualificação do profissional -------------------------------------------------------------

RT = (
    "12.4. Indicação de responsável técnico, engenheiro civil com registro no CREA, pertencente"
    " ao quadro permanente da licitante na data da proposta."
)
ABENDI = "12.5. O operador deverá possuir certificação ABENDI nível 1 em estanqueidade."


def test_qualificacao_pessoal_vira_lista_sem_repeticao() -> None:
    exigencias, descartados = _extrair(
        f"{RT}\n{ABENDI}",
        [
            _achado("qualificacao_pessoal", "responsavel_tecnico", None, "", RT),
            _achado("qualificacao_pessoal", "registro_crea", None, "", RT),
            _achado("qualificacao_pessoal", "registro_crea", None, "", RT),
            _achado("qualificacao_pessoal", "vinculo_profissional", None, "", RT),
            _achado("qualificacao_pessoal", "certificacao_abendi", None, "", ABENDI),
        ],
    )
    assert descartados == 0
    assert [q.valor for q in exigencias.qualificacao_pessoal] == [
        "responsavel_tecnico",
        "registro_crea",
        "vinculo_profissional",
        "certificacao_abendi",
    ]
    assert {q.pagina for q in exigencias.qualificacao_pessoal} == {7}


def test_qualificacao_sem_lastro_no_trecho_ou_fora_do_vocabulario() -> None:
    """ABENDI onde o trecho só fala de CREA; trecho com erro de digitação (categórico só
    aceita o exato); valor que não existe."""
    exigencias, descartados = _extrair(
        RT,
        [
            _achado("qualificacao_pessoal", "certificacao_abendi", None, "", RT),
            _achado("qualificacao_pessoal", "registro_crea", None, "", RT.replace("técn", "tecm")),
            _achado("qualificacao_pessoal", "mestrado", None, "", RT),
        ],
    )
    assert exigencias.qualificacao_pessoal == [] and descartados == 3


def test_qualificacao_contra_o_perfil() -> None:
    exigencias, _ = _extrair(
        f"{RT}\n{ABENDI}",
        [
            _achado("qualificacao_pessoal", "registro_crea", None, "", RT),
            _achado("qualificacao_pessoal", "certificacao_abendi", None, "", ABENDI),
        ],
    )
    campo = "qualificacao_pessoal"
    assert _item(comparar(exigencias, _perfil(), False), campo) == (
        "verificar",
        "o perfil não informa",
    )
    falta = comparar(exigencias, _perfil(qualificacoes=["registro_crea"]), False)
    assert _item(falta, campo) == ("verificar", "o perfil não lista: certificacao_abendi")
    tem = comparar(
        exigencias, _perfil(qualificacoes=["registro_crea", "certificacao_abendi"]), False
    )
    assert _item(tem, campo)[0] == "atende" and tem.veredito == "apto"


# --- índices contábeis ------------------------------------------------------------------------

INDICES = (
    "22.3.2. Índices: Liquidez Geral (LG) ≥ 1,00; Liquidez Corrente (LC) ≥ 1,00; Endividamento"
    " Geral (EG) ≤ 0,50, calculados com base no balanço do último exercício."
)
INDICES_JUNTOS = "Os índices LG, LC e SG deverão ser superiores a 1,00 (um)."

PERFIL_INDICES = _perfil(
    indices_contabeis=IndicesPerfil(
        lg=Decimal("1.8"), lc=Decimal("2.1"), sg=Decimal("2.5"), eg=Decimal("0.42")
    )
)


def _tres_indices(eg: float = 0.5) -> list[Achado]:
    return [
        _achado("indice_contabil", "lg", 1, ">=", INDICES),
        _achado("indice_contabil", "lc", 1.0, ">=", INDICES),
        _achado("indice_contabil", "eg", eg, "<=", INDICES),
    ]


def test_indices_com_lastro_e_operador() -> None:
    exigencias, descartados = _extrair(INDICES, _tres_indices())
    assert descartados == 0
    assert [(i.indice, i.operador, i.numero) for i in exigencias.indices_contabeis] == [
        ("lg", ">=", Decimal("1")),
        ("lc", ">=", Decimal("1")),
        ("eg", "<=", Decimal("0.5")),
    ]
    comparacao = comparar(exigencias, PERFIL_INDICES, False)
    assert [(i.campo, i.situacao, i.exigido) for i in comparacao.itens] == [
        ("indice_lg", "atende", "LG ≥ 1"),
        ("indice_lc", "atende", "LC ≥ 1"),
        ("indice_eg", "atende", "EG ≤ 0.5"),
    ]
    assert comparacao.itens[0].trecho == INDICES and comparacao.itens[0].pagina == 7
    assert comparacao.veredito == "apto"


def test_indice_do_perfil_fora_do_limite_e_inapto() -> None:
    """O caso do OE-306/26: EG ≤ 0,50 afasta quem tem 0,80; com EG ≤ 1,00 a mesma empresa
    atende."""
    perfil = _perfil(indices_contabeis=IndicesPerfil(eg=Decimal("0.80")))
    exigencias, _ = _extrair(INDICES, [_achado("indice_contabil", "eg", 0.5, "<=", INDICES)])
    comparacao = comparar(exigencias, perfil, False)
    assert _item(comparacao, "indice_eg") == ("nao_atende", "fora do limite")
    assert comparacao.veredito == "inapto"
    retificado = INDICES.replace("0,50", "1,00")
    exigencias, _ = _extrair(retificado, [_achado("indice_contabil", "eg", 1, "<=", retificado)])
    assert comparar(exigencias, perfil, False).veredito == "apto"


def test_indice_sem_o_dado_no_perfil_e_verificar() -> None:
    exigencias, _ = _extrair(INDICES, _tres_indices())
    comparacao = comparar(exigencias, _perfil(), False)
    assert {i.situacao for i in comparacao.itens} == {"verificar"}
    assert {i.motivo for i in comparacao.itens} == {"o perfil não informa"}
    assert comparacao.veredito == "verificar"


def test_indice_com_numero_de_outro_indice_fica_a_verificar() -> None:
    """O modelo dá ao EG o 1,00 do LG: o número está no trecho, mas não é o do EG."""
    exigencias, _ = _extrair(INDICES, _tres_indices(eg=1.0))
    eg = exigencias.indices_contabeis[-1]
    assert (eg.indice, eg.numero, eg.numero_sem_lastro) == ("eg", None, True)
    comparacao = comparar(exigencias, PERFIL_INDICES, False)
    assert _item(comparacao, "indice_eg")[0] == "verificar"
    assert comparacao.veredito == "verificar"


def test_indice_com_numero_que_nao_esta_no_trecho_fica_a_verificar() -> None:
    exigencias, _ = _extrair(INDICES, [_achado("indice_contabil", "lg", 1.5, ">=", INDICES)])
    (lg,) = exigencias.indices_contabeis
    assert lg.numero is None and lg.numero_sem_lastro
    assert _item(comparar(exigencias, PERFIL_INDICES, False), "indice_lg")[0] == "verificar"


def test_indice_cujo_trecho_nao_cita_o_indice_e_descartado() -> None:
    exigencias, descartados = _extrair(
        INDICES_JUNTOS, [_achado("indice_contabil", "eg", 1, "<=", INDICES_JUNTOS)]
    )
    assert exigencias.indices_contabeis == [] and descartados == 1


def test_indices_em_lista_com_um_numero_so() -> None:
    exigencias, _ = _extrair(
        INDICES_JUNTOS,
        [_achado("indice_contabil", nome, 1, ">", INDICES_JUNTOS) for nome in ("lg", "lc", "sg")],
    )
    assert [(i.indice, i.operador, i.numero) for i in exigencias.indices_contabeis] == [
        ("lg", ">", Decimal("1")),
        ("lc", ">", Decimal("1")),
        ("sg", ">", Decimal("1")),
    ]
    # Perfil igual ao limite com operador estrito: a diferença é do modelo, então conferir.
    igual = _perfil(
        indices_contabeis=IndicesPerfil(lg=Decimal("1"), lc=Decimal("2"), sg=Decimal("0.9"))
    )
    comparacao = comparar(exigencias, igual, False)
    assert [i.situacao for i in comparacao.itens] == ["verificar", "atende", "nao_atende"]


def test_operador_contra_o_sentido_do_indice_fica_a_verificar() -> None:
    """ "Será inabilitada a empresa com LG inferior a 1": `<` não é exigência de LG < 1."""
    texto = "Será inabilitada a licitante que apresentar LG inferior a 1,00."
    exigencias, _ = _extrair(texto, [_achado("indice_contabil", "lg", 1, "<", texto)])
    (lg,) = exigencias.indices_contabeis
    assert lg.operador is None and lg.numero == Decimal("1")
    perfil = _perfil(indices_contabeis=IndicesPerfil(lg=Decimal("0.5")))
    situacao, motivo = _item(comparar(exigencias, perfil, False), "indice_lg")
    assert situacao == "verificar" and "operador" in motivo


@pytest.mark.parametrize(
    ("indice", "unidade", "esperado"),
    [
        ("lg", ">=", ">="),
        ("lg", "≥", ">="),
        ("lc", "maior ou igual", ">="),
        ("sg", "superior a", ">"),
        ("eg", "<=", "<="),
        ("eg", "≤", "<="),
        ("eg", "menor ou igual a", "<="),
        ("eg", ">=", None),
        ("lg", "<=", None),
        ("lg", "", None),
        ("lg", "pontos", None),
    ],
)
def test_operador_do_indice(indice: str, unidade: str, esperado: str | None) -> None:
    assert operador_do_indice(indice, unidade) == esperado


def test_juncao_de_indices_fica_com_o_mais_restritivo_e_marca_conflito() -> None:
    """EG ≤ 0,50 num documento e ≤ 1,00 em outro: fica 0,50, em conflito (`verificar`)."""
    outro = "EG menor ou igual a 1,00, conforme resposta à impugnação."
    texto = f"{INDICES}\n{outro}"
    exigencias, _ = _extrair(
        texto,
        [
            _achado("indice_contabil", "eg", 1, "<=", outro),
            _achado("indice_contabil", "eg", 0.5, "<=", INDICES),
        ],
    )
    (eg,) = exigencias.indices_contabeis
    assert (eg.numero, eg.conflito) == (Decimal("0.5"), True)
    assert _item(comparar(exigencias, PERFIL_INDICES, False), "indice_eg")[0] == "verificar"


def test_juncao_nao_promove_indice_sem_lastro_a_atende() -> None:
    """Um trecho com o número certo e outro com número que não conferiu: `verificar`."""
    outro = "Liquidez Geral (LG) igual ou superior a 1,50 para o lote 2."
    exigencias, _ = _extrair(
        f"{INDICES}\n{outro}",
        [
            _achado("indice_contabil", "lg", 1, ">=", INDICES),
            _achado("indice_contabil", "lg", 2.5, ">=", outro),
        ],
    )
    (lg,) = exigencias.indices_contabeis
    assert lg.conflito
    assert _item(comparar(exigencias, PERFIL_INDICES, False), "indice_lg")[0] == "verificar"


# --- patrimônio líquido e capital em percentual do valor estimado --------------------------------

PL = "22.3.3. Patrimônio líquido mínimo de 10% (dez por cento) do valor estimado da contratação."
CAPITAL_PCT = "22.3.4. Capital social mínimo de 5% (cinco por cento) do valor estimado."


def test_pl_percentual_convertido_em_reais_guarda_o_percentual() -> None:
    exigencias, _ = _extrair(
        f"{PL}\n{CAPITAL_PCT}",
        [
            _achado("patrimonio_liquido_minimo", "percentual", 10, "%", PL),
            _achado("capital_social_minimo", "percentual", 5, "%", CAPITAL_PCT),
        ],
        Decimal("8000000"),
    )
    pl, capital = exigencias.patrimonio_liquido_minimo, exigencias.capital_social_minimo
    assert pl is not None and capital is not None
    assert (pl.numero, pl.percentual, pl.pagina) == (Decimal("800000"), Decimal("10"), 7)
    assert (capital.numero, capital.percentual) == (Decimal("400000"), Decimal("5"))
    comparacao = comparar(exigencias, _perfil(), False)
    assert _item(comparacao, "patrimonio_liquido_minimo")[0] == "atende"
    pequeno = _perfil(patrimonio_liquido=Decimal("500000"))
    assert _item(comparar(exigencias, pequeno, False), "patrimonio_liquido_minimo")[0] == (
        "nao_atende"
    )
    sem = _perfil(patrimonio_liquido=None)
    assert _item(comparar(exigencias, sem, False), "patrimonio_liquido_minimo")[0] == "verificar"


def test_pl_percentual_sem_valor_estimado_fica_a_verificar() -> None:
    exigencias, _ = _extrair(PL, [_achado("patrimonio_liquido_minimo", "percentual", 10, "%", PL)])
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None and pl.numero is None and pl.percentual == Decimal("10")
    assert _item(comparar(exigencias, _perfil(), False), "patrimonio_liquido_minimo")[0] == (
        "verificar"
    )


def test_pl_percentual_divergente_fica_a_verificar() -> None:
    """O modelo diz 1% e o edital 10%: sem o número, nunca um patrimônio menor que o exigido."""
    exigencias, _ = _extrair(
        PL, [_achado("patrimonio_liquido_minimo", "percentual", 1, "%", PL)], Decimal("8000000")
    )
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None and pl.numero is None and pl.numero_sem_lastro
    assert _item(comparar(exigencias, _perfil(), False), "patrimonio_liquido_minimo")[0] == (
        "verificar"
    )


def test_percentual_maior_que_cem_nao_vira_reais() -> None:
    texto = "Patrimônio líquido mínimo de R$ 250.000,00 (duzentos e cinquenta mil reais)."
    exigencias, _ = _extrair(
        texto,
        [_achado("patrimonio_liquido_minimo", "percentual", 250000, "%", texto)],
        Decimal("8000000"),
    )
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None and pl.numero is None and pl.numero_sem_lastro


# --- perfil -----------------------------------------------------------------------------------

PERFIL_TOML = """
[empresa]
porte = "demais"
garantia_maxima_percentual = 5
faz_visita_tecnica = true
depende_de_consorcio = false
documentos = []
subcontratacao_percentual = 12.5
qualificacoes = ["registro_crea", "responsavel_tecnico"]

[empresa.indices_contabeis]
lg = 1.8
eg = 0.42
"""


def test_perfil_le_os_campos_opcionais_sem_lixo_binario() -> None:
    perfil = ler_perfil(PERFIL_TOML.encode())
    assert perfil.subcontratacao_percentual == Decimal("12.5")
    assert perfil.qualificacoes == ["registro_crea", "responsavel_tecnico"]
    assert perfil.indices_contabeis == IndicesPerfil(lg=Decimal("1.8"), eg=Decimal("0.42"))


def test_perfil_sem_os_campos_novos_continua_valendo() -> None:
    antigo = PERFIL_TOML.split("subcontratacao_percentual")[0]
    perfil = ler_perfil(antigo.encode())
    assert perfil.subcontratacao_percentual is None and perfil.qualificacoes is None
    assert perfil.indices_contabeis == IndicesPerfil()


def test_perfil_recusa_qualificacao_desconhecida() -> None:
    ruim = PERFIL_TOML.replace('"responsavel_tecnico"', '"mestrado"')
    with pytest.raises(ValueError, match=r"qualificacoes \(value_error\)"):
        ler_perfil(ruim.encode())
