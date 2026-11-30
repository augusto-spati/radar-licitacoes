"""Casos da revisão adversária da branch `contestaveis-correcoes` (30/11/2026).

Os 49 casos novos do revisor, com o resultado correto esperado (regra sozinha, no formato
gravado, administração direta), e os casos da guarda de extração: títulos de seção com outro
vocabulário, quadro de quantitativos por lotes além da janela e a página de sobreposição entre
pedaços.

O que a correção barata não resolveu fica marcado como `xfail` estrito, com o motivo: se um
dia passar a dar certo, o teste avisa.
"""

from datetime import date, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from radar.analise.comparacao import comparar
from radar.analise.contestaveis import (
    AVISO_RESSALVA_A_CONFERIR,
    Catalogo,
    DadosEdital,
    carregar_catalogo,
    citacoes_fora_do_catalogo,
)
from radar.analise.contestaveis import avaliar as _avaliar_com_registro
from radar.analise.exigencias import Achado
from radar.analise.medicao import TODOS
from radar.analise.minuta_contestaveis import CORTE, DadosMinuta, gerar_minuta
from radar.analise.normalizacao import (
    JANELA_COM_LOTES,
    JANELA_DE_HABILITACAO,
    ancorar,
    juntar,
)
from radar.analise.perfil import AtestadoPerfil, Perfil

# Estes testes medem as regras; a contenção dos campos sem acerto medido tem teste próprio
# (test_contencao_campos_ia.py).
avaliar = partial(_avaliar_com_registro, medidos=TODOS)

RAIZ = Path(__file__).resolve().parents[2]
HOJE = date(2026, 11, 30)
SESSAO = datetime(2026, 12, 20, 9)
DIRETA = DadosEdital("pncp", "Prefeitura Municipal de Exemplo", Decimal(1_000_000), SESSAO, SESSAO)
SANEPAR = DadosEdital("sanepar", "Companhia de Saneamento do Paraná - SANEPAR", None, SESSAO)

A50 = "atestado-acima-50"
APCT = "atestado-percentual-acima-50"
TL = "atestado-limite-tempo-local"
NM = "atestado-numero-minimo"
VT = "visita-tecnica-obrigatoria"
CV = "consorcio-vedado"
IC = "indices-contabeis"
ICX = "indices-contabeis-extremos"
FM = "faturamento-minimo"
CP = "capital-pl-acima-10"
VE = "vinculo-empregaticio"
FIRME, HIPOTESE = "firme", "hipotese"


@pytest.fixture(scope="module")
def catalogo() -> Catalogo:
    return carregar_catalogo(RAIZ / "config" / "catalogo_contestaveis.toml")


def at(trecho: str, qtd: Any = None, un: str | None = None, **extra: Any) -> dict[str, Any]:
    base = {"descricao": "serviço", "quantidade": qtd, "unidade": un, "pagina": 10}
    return {**base, "trecho": trecho, **extra}


def ct(valor: str, trecho: str, **extra: Any) -> dict[str, Any]:
    return {"valor": valor, "trecho": trecho, "pagina": 5, **extra}


def vl(trecho: str, percentual: str | None = None, **extra: Any) -> dict[str, Any]:
    return {"numero": None, "percentual": percentual, "trecho": trecho, "pagina": 7, **extra}


def doc(trecho: str) -> dict[str, Any]:
    return {"valor": "outro", "trecho": trecho, "pagina": 9}


def idx(indice: str, operador: str, numero: str, trecho: str) -> dict[str, Any]:
    return {"indice": indice, "operador": operador, "numero": numero, "trecho": trecho, "pagina": 3}


def avaliado(
    catalogo: Catalogo, exigencias: dict[str, Any], edital: DadosEdital = DIRETA
) -> dict[str, str]:
    resultado = avaliar(exigencias, edital, catalogo, HOJE)
    return {p.id: HIPOTESE if p.condicional else FIRME for p in resultado.pontos}


def falha_conhecida(motivo: str) -> pytest.MarkDecorator:
    return pytest.mark.xfail(strict=True, reason=motivo)


# ------------------------------------------------------------------------------------------
# Os 49 casos do revisor
# ------------------------------------------------------------------------------------------

# (id, exigências, resultado correto, marca de falha conhecida ou None)
CASOS: list[tuple[str, dict[str, Any], dict[str, str], pytest.MarkDecorator | None]] = [
    # --- cláusula de execução com unidade física
    (
        "R01 recobrimento mínimo de 0,80 m",
        {
            "atestados": [
                at(
                    "As tubulações deverão ser assentadas com recobrimento mínimo de 0,80 m"
                    " sobre a geratriz superior.",
                    "0.8",
                    "m",
                )
            ]
        },
        {},
        falha_conhecida(
            "especificação de execução com unidade física e sem vocabulário de execução: a"
            " regra sozinha ainda emite a hipótese (recolhida na tela); a guarda de extração"
            " a marca quando há texto em volta, e o conserto de verdade é o prompt"
        ),
    ),
    (
        "R02 trabalho em altura superior a 2 m",
        {
            "atestados": [
                at(
                    "Para trabalhos em altura superior a 2 m é obrigatório o uso de cinto de"
                    " segurança tipo paraquedista.",
                    "2",
                    "m",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R03 medidos por metro, 500 m por mês",
        {
            "atestados": [
                at(
                    "Os serviços serão medidos por metro linear de rede assentada, limitados a"
                    " 500 m por mês.",
                    "500",
                    "m",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R04 execução de 500 m por mês, sob pena de multa",
        {
            "atestados": [
                at(
                    "A Contratada deverá concluir a execução de 500 m de rede por mês, sob pena"
                    " de multa.",
                    "500",
                    "m",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R05 pagamento condicionado ao atestado da fiscalização",
        {
            "atestados": [
                at(
                    "O pagamento fica condicionado ao atestado da fiscalização, emitido a cada"
                    " 1.000 m de rede executada.",
                    "1000",
                    "m",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R06 advertência a cada 100 ligações em desacordo",
        {
            "atestados": [
                at(
                    "A cada 100 ligações executadas em desacordo com o projeto será emitida"
                    " advertência por escrito.",
                    "100",
                    "ligacoes",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R07 garantia de 5 anos dos serviços",
        {
            "atestados": [
                at("Os serviços executados terão garantia mínima de 5 (cinco) anos.", "5", "anos")
            ]
        },
        {},
        None,
    ),
    (
        "R08 BDI diferenciado de 14,02%",
        {
            "atestados": [
                at(
                    "Para o fornecimento de materiais será adotado BDI diferenciado de 14,02%.",
                    "14.02",
                    "%",
                )
            ]
        },
        {},
        None,
    ),
    # --- percentual do atestado
    (
        "R09 somados, alcancem 100% do quantitativo mínimo",
        {
            "atestados": [
                at(
                    "Serão aceitos atestados que, somados, alcancem 100% do quantitativo mínimo"
                    " exigido no Quadro A.",
                    "100",
                    "%",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R10 atestado de 50% do quantitativo (no limite)",
        {
            "atestados": [
                at(
                    "Atestado de capacidade técnica que comprove a execução de 50% (cinquenta"
                    " por cento) do quantitativo do objeto.",
                    "50",
                    "%",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R11 não se exigirá atestado superior a 60% do quantitativo",
        {
            "atestados": [
                at(
                    "Não se exigirá atestado com quantidade superior a 60% do quantitativo"
                    " previsto.",
                    "60",
                    "%",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R12 atestado de no mínimo 80% das parcelas de maior relevância",
        {
            "atestados": [
                at(
                    "A licitante apresentará atestado de capacidade técnica de no mínimo 80%"
                    " (oitenta por cento) das parcelas de maior relevância.",
                    "80",
                    "porcentagem",
                )
            ]
        },
        {APCT: FIRME},
        None,
    ),
    (
        "R12b contrato executado em 60% do prazo previsto",
        {
            "atestados": [
                at(
                    "O atestado de capacidade técnica será aceito ainda que o contrato tenha"
                    " sido executado em 60% do prazo previsto.",
                    "60",
                    "%",
                )
            ]
        },
        {},
        None,
    ),
    # --- limite de tempo ou de local
    (
        "R13 no município de Londrina ou em qualquer outro",
        {
            "atestados": [
                at(
                    "Serão aceitos atestados de serviços executados no município de Londrina ou"
                    " em qualquer outro."
                )
            ]
        },
        {},
        None,
    ),
    (
        "R14 não serão recusados atestados emitidos há mais de 5 anos",
        {"atestados": [at("Não serão recusados atestados emitidos há mais de 5 anos.")]},
        {},
        None,
    ),
    (
        "R15 execução nos últimos 12 meses",
        {
            "atestados": [
                at(
                    "Atestado que comprove a execução, nos últimos 12 meses, de serviços de"
                    " leitura de hidrômetros."
                )
            ]
        },
        {TL: FIRME},
        None,
    ),
    (
        "R16 data de emissão não superior a 180 dias",
        {
            "atestados": [
                at("Somente serão aceitos atestados com data de emissão não superior a 180 dias.")
            ]
        },
        {TL: FIRME},
        falha_conhecida(
            "falso negativo: a regra não reconhece validade ou data de emissão do atestado"
        ),
    ),
    (
        "R17 experiência mínima de 3 anos em serviço contínuo",
        {
            "atestados": [
                at(
                    "Os atestados deverão comprovar experiência mínima de 3 (três) anos na"
                    " prestação de serviços contínuos.",
                    "3",
                    "anos",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R17b de qualquer época, não se limitando aos últimos 5 anos",
        {
            "atestados": [
                at(
                    "Serão aceitos atestados de qualquer época, não se limitando aos emitidos"
                    " nos últimos 5 anos."
                )
            ]
        },
        {},
        None,
    ),
    (
        "R17c o atestado indica se foi no estado da sede ou em outro",
        {
            "atestados": [
                at(
                    "O atestado deverá indicar o local, o período e se os serviços foram"
                    " executados no estado em que a empresa tem sede ou em outro."
                )
            ]
        },
        {},
        None,
    ),
    # --- número mínimo e somatório
    (
        "R18 não se admitirá a recusa do somatório",
        {"atestados": [at("Não se admitirá a recusa do somatório de atestados pela comissão.")]},
        {},
        None,
    ),
    (
        "R19 vedado o somatório, salvo para a parcela de rede",
        {
            "atestados": [
                at(
                    "É vedado o somatório de atestados, salvo para a parcela de rede de"
                    " distribuição."
                )
            ]
        },
        {NM: FIRME},
        None,
    ),
    (
        "R20 no máximo 3 atestados",
        {"atestados": [at("A comprovação deverá ser feita em no máximo 3 (três) atestados.")]},
        {NM: FIRME},
        falha_conhecida("falso negativo: a regra não reconhece número máximo de atestados"),
    ),
    (
        "R20b não admitido o somatório, salvo se concomitantes",
        {
            "atestados": [
                at(
                    "Não será admitido o somatório de atestados, salvo se os serviços tiverem"
                    " sido executados concomitantemente."
                )
            ]
        },
        {},
        None,
    ),
    (
        "R20c vedação para potência numa frase, mínimo de 2 atestados na outra",
        {
            "atestados": [
                at(
                    "Não será admitido o somatório para a potência das elevatórias. A licitante"
                    " deverá apresentar no mínimo 2 (dois) atestados de redes."
                )
            ]
        },
        {NM: FIRME},
        None,
    ),
    # --- visita técnica
    (
        "R21 valor 'obrigatoria', trecho 'não é obrigatória'",
        {
            "visita_tecnica": ct(
                "obrigatoria",
                "A visita técnica não é obrigatória, mas é recomendada a todas as licitantes.",
            )
        },
        {},
        None,
    ),
    (
        "R22 obrigatória, não sendo aceita declaração de conhecimento",
        {
            "visita_tecnica": ct(
                "obrigatoria",
                "A visita técnica é obrigatória, sob pena de inabilitação, não sendo aceita"
                " declaração de conhecimento do local.",
            )
        },
        {VT: FIRME},
        None,
    ),
    (
        "R22b obrigatória, não sendo dispensada em nenhuma hipótese",
        {
            "visita_tecnica": ct(
                "obrigatoria",
                "É obrigatória a visita técnica ao local das obras, não sendo dispensada em"
                " nenhuma hipótese.",
            )
        },
        {VT: FIRME},
        None,
    ),
    # --- capital e patrimônio líquido
    (
        "R23 capital circulante de 16,66% gravado como PL",
        {
            "patrimonio_liquido_minimo": vl(
                "Capital Circulante Líquido de, no mínimo, 16,66% do valor estimado da"
                " contratação e Patrimônio Líquido de 10% do valor estimado.",
                "16.66",
            )
        },
        {},
        None,
    ),
    (
        "R24 multa de 15%, limitada ao capital social",
        {
            "capital_social_minimo": vl(
                "Multa de 15% (quinze por cento), limitada ao capital social da contratada.", "15"
            )
        },
        {},
        None,
    ),
    (
        "R25 PL de 13% exigido de consórcio",
        {
            "patrimonio_liquido_minimo": vl(
                "Para consórcios, o patrimônio líquido mínimo será de 13% do valor estimado da"
                " contratação.",
                "13",
            )
        },
        {},
        None,
    ),
    (
        "R25b PL de 12%, vedada a participação de consórcios",
        {
            "patrimonio_liquido_minimo": vl(
                "Patrimônio líquido mínimo de 12% do valor estimado, vedada a participação de"
                " consórcios.",
                "12",
            )
        },
        {CP: FIRME},
        None,
    ),
    (
        "R26 capital social mínimo de 20%, salvo garantia adicional",
        {
            "capital_social_minimo": vl(
                "Capital social mínimo de 20% do valor estimado, salvo se prestada garantia"
                " adicional.",
                "20",
            )
        },
        {CP: FIRME},
        None,
    ),
    (
        "R26b PL não inferior a 10% (no limite)",
        {
            "patrimonio_liquido_minimo": vl(
                "Patrimônio líquido não inferior a 10% (dez por cento) do valor estimado da"
                " contratação.",
                "10",
            )
        },
        {},
        None,
    ),
    (
        "R26c seguro-garantia de 30%, dispensado para quem tem PL",
        {
            "patrimonio_liquido_minimo": vl(
                "Seguro-garantia de 30% do valor do contrato, dispensado para licitante com"
                " patrimônio líquido superior ao valor da proposta.",
                "30",
            )
        },
        {},
        None,
    ),
    # --- faturamento
    (
        "R27 diferença entre a declaração e a receita bruta da DRE",
        {
            "documentos": [
                doc(
                    "Caso a diferença entre a declaração e a receita bruta discriminada na"
                    " Demonstração do Resultado do Exercício (DRE) seja superior a 10% (dez por"
                    " cento), o licitante deverá apresentar justificativas."
                )
            ]
        },
        {},
        None,
    ),
    (
        "R28 receita bruta não inferior a R$ 2 milhões",
        {
            "documentos": [
                doc(
                    "A licitante deverá comprovar receita bruta no último exercício não inferior"
                    " a R$ 2.000.000,00."
                )
            ]
        },
        {FM: FIRME},
        None,
    ),
    (
        "R29 não se exigirá comprovação de faturamento mínimo",
        {"documentos": [doc("Não se exigirá comprovação de faturamento mínimo.")]},
        {},
        None,
    ),
    (
        "R29b faturamento médio mensal mínimo exigido da licitante",
        {
            "documentos": [
                doc(
                    "A licitante deverá comprovar faturamento médio mensal mínimo de R$"
                    " 500.000,00 nos últimos 12 meses."
                )
            ]
        },
        {FM: FIRME},
        None,
    ),
    # --- vínculo empregatício
    (
        "R30 CTPS como prova de experiência",
        {
            "qualificacao_pessoal": [
                ct(
                    "vinculo_profissional",
                    "O responsável técnico deverá apresentar CTPS que demonstre experiência"
                    " mínima de 2 anos em saneamento.",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R31 vínculo empregatício, societário ou contratual",
        {
            "qualificacao_pessoal": [
                ct(
                    "vinculo_profissional",
                    "O profissional deverá comprovar vínculo empregatício, societário ou"
                    " contratual com a licitante.",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R32 quadro permanente, por carteira de trabalho",
        {
            "qualificacao_pessoal": [
                ct(
                    "vinculo_profissional",
                    "O responsável técnico deverá pertencer ao quadro permanente da licitante,"
                    " comprovado por carteira de trabalho.",
                )
            ]
        },
        {VE: FIRME},
        None,
    ),
    (
        "R32b CTPS na data da assinatura do contrato",
        {
            "qualificacao_pessoal": [
                ct(
                    "vinculo_profissional",
                    "O responsável técnico deverá comprovar vínculo empregatício por CTPS na"
                    " data da assinatura do contrato.",
                )
            ]
        },
        {},
        None,
    ),
    (
        "R32c engenheiro civil ou sanitarista, por CTPS",
        {
            "qualificacao_pessoal": [
                ct(
                    "vinculo_profissional",
                    "O responsável técnico, engenheiro civil ou sanitarista, deverá comprovar"
                    " vínculo empregatício por meio de CTPS.",
                )
            ]
        },
        {VE: FIRME},
        falha_conhecida(
            "falso negativo mantido de propósito: o 'ou' solto afasta o ponto (conservador),"
            " ainda que aqui seja da profissão e não da forma de vínculo"
        ),
    ),
    # --- consórcio
    (
        "R33 consórcio vedado, comunicado diverge",
        {
            "consorcio": ct(
                "vedado",
                "É vedada a participação de empresas em consórcio.",
                divergencia="comunicado (p. 2) diz permitido; edital diz vedado",
            )
        },
        {},
        None,
    ),
    (
        "R34 consórcio vedado, qualquer que seja o motivo",
        {
            "consorcio": ct(
                "vedado",
                "Não será admitida a participação de consórcios, qualquer que seja o motivo ou"
                " a forma de constituição.",
            )
        },
        {CV: FIRME},
        None,
    ),
    # --- índices contábeis
    (
        "R35 LC 1,50 e EG 0,50: pergunta",
        {
            "indices_contabeis": [
                idx("lc", ">=", "1.5", "LC maior ou igual a 1,50"),
                idx("eg", "<=", "0.5", "EG menor ou igual a 0,50"),
            ]
        },
        {IC: FIRME},
        None,
    ),
    (
        "R36 LG 1,0 (piso usual)",
        {"indices_contabeis": [idx("lg", ">=", "1.0", "LG maior ou igual a 1,0")]},
        {},
        None,
    ),
    (
        "R37 LC 2,0, inclusive para cada consorciada",
        {
            "indices_contabeis": [
                idx(
                    "lc",
                    ">=",
                    "2.0",
                    "Liquidez Corrente (LC) igual ou superior a 2,0, inclusive para cada"
                    " consorciada.",
                )
            ]
        },
        {ICX: FIRME},
        None,
    ),
]


@pytest.mark.parametrize(
    ("exigencias", "esperado"),
    [pytest.param(c[1], c[2], id=c[0], marks=[c[3]] if c[3] else []) for c in CASOS],
)
def test_casos_do_revisor(
    catalogo: Catalogo, exigencias: dict[str, Any], esperado: dict[str, str]
) -> None:
    assert avaliado(catalogo, exigencias) == esperado


def test_sao_os_49_casos_e_as_falhas_conhecidas_estao_contadas() -> None:
    conhecidas = [c[0][:4].strip() for c in CASOS if c[3] is not None]

    assert len(CASOS) == 49
    # 1 hipótese indevida (recolhida na tela) e 3 falsos negativos; nenhum falso positivo firme.
    assert conhecidas == ["R01", "R16", "R20", "R32c"]


def test_nenhum_caso_do_revisor_gera_ponto_firme_indevido(catalogo: Catalogo) -> None:
    for nome, exigencias, esperado, _ in CASOS:
        firmes = {i for i, tipo in avaliado(catalogo, exigencias).items() if tipo == FIRME}
        assert firmes <= set(esperado), nome


# ------------------------------------------------------------------------------------------
# Percentual do atestado: firme só com piso imposto; na dúvida, hipótese
# ------------------------------------------------------------------------------------------


def test_percentual_do_quantitativo_sem_linguagem_de_exigencia_e_hipotese(
    catalogo: Catalogo,
) -> None:
    trecho = "Atestado de capacidade técnica referente a 70% do quantitativo previsto."
    exigencias = {"atestados": [at(trecho, "70", "%")]}

    for edital in (DIRETA, SANEPAR):
        resultado = avaliar(exigencias, edital, catalogo, HOJE)

        [ponto] = resultado.pontos
        assert (ponto.id, ponto.condicional, ponto.forca) == (APCT, True, "fraca")
        assert ponto.titulo.endswith("conferir se é exigência mínima")
        assert ponto.fundamentos == [] and "70%" in ponto.resumo
        assert "não conseguiu confirmar" in ponto.argumento
        dados = DadosMinuta(orgao_nome="Órgão", identificacao="Edital 1", objeto="Obra")
        assert gerar_minuta(resultado, dados, catalogo, HOJE) is None


def test_percentual_gravado_que_nao_esta_na_frase_do_quantitativo_nao_dispara(
    catalogo: Catalogo,
) -> None:
    # O 80 gravado é da multa; o percentual do quantitativo na frase é 40 (abaixo do limite).
    trecho = (
        "Atestado de capacidade técnica de no mínimo 40% do quantitativo. A falta do atestado"
        " sujeita a licitante a multa de 80% da garantia."
    )

    assert avaliado(catalogo, {"atestados": [at(trecho, "80", "%")]}) == {}


# ------------------------------------------------------------------------------------------
# Ressalva: decisão "a conferir" leva o aviso, na tela e na minuta
# ------------------------------------------------------------------------------------------


def test_ressalva_com_decisao_a_conferir_leva_o_aviso(catalogo: Catalogo) -> None:
    exigencias = {
        "atestados": [at("É vedado o somatório de atestados.")],
        "indices_contabeis": [idx("lc", ">=", "1.2", "LC igual ou superior a 1,20")],
        "consorcio": ct("vedado", "É vedada a participação de empresas em consórcio."),
    }

    resultado = avaliar(exigencias, DIRETA, catalogo, HOJE)
    por_id = {p.id: p for p in resultado.pontos}

    # 2387/2014 e 505/2018 (somatório); 2724/2025 e 628/2014 (índices): só o enunciado foi lido.
    for id_entrada, decisao in ((NM, "2387/2014"), (NM, "505/2018"), (IC, "2724/2025")):
        ressalva = por_id[id_entrada].ressalva
        assert ressalva is not None and decisao in ressalva
        assert ressalva.endswith(AVISO_RESSALVA_A_CONFERIR)
    assert "628/2014" in (por_id[IC].ressalva or "")
    # Ressalva sem decisão citada não leva o aviso.
    assert AVISO_RESSALVA_A_CONFERIR not in (por_id[CV].ressalva or "")
    assert "a conferir no inteiro teor" in AVISO_RESSALVA_A_CONFERIR
    assert citacoes_fora_do_catalogo(AVISO_RESSALVA_A_CONFERIR, catalogo) == []
    # Na minuta o aviso vai junto, nas notas internas.
    dados = DadosMinuta(orgao_nome="Órgão", identificacao="Edital 1", objeto="Obra")
    minuta = gerar_minuta(resultado, dados, catalogo, HOJE)
    assert minuta is not None
    peca, notas = minuta.split(f"## {CORTE}")
    assert notas.count(AVISO_RESSALVA_A_CONFERIR) == 2 and AVISO_RESSALVA_A_CONFERIR not in peca


def test_toda_ressalva_que_cita_decisao_secundaria_leva_o_aviso(catalogo: Catalogo) -> None:
    tudo = {
        "atestados": [
            at("no mínimo 3 atestados de obra executada nos últimos 5 anos", "6", "km"),
            at("atestado de capacidade técnica com no mínimo 70% do quantitativo", "70", "%"),
        ],
        "indices_contabeis": [idx("lc", ">=", "1.2", "LC 1,20"), idx("lg", ">=", "2.5", "LG 2,5")],
    }
    for edital in (DIRETA, SANEPAR):
        for ponto in avaliar(tudo, edital, catalogo, HOJE).pontos:
            if ponto.ressalva and "Acórdão" in ponto.ressalva:
                assert ponto.ressalva.endswith(AVISO_RESSALVA_A_CONFERIR), ponto.id


# ------------------------------------------------------------------------------------------
# Guarda de extração: marca em vez de descartar
# ------------------------------------------------------------------------------------------

EXECUCAO = (
    "30. CONDIÇÕES DE EXECUÇÃO. A Contratada deverá manter o canteiro limpo e sinalizado. "
) * (JANELA_DE_HABILITACAO // 80 + 5)
BULLET = "Execução de rede coletora de esgoto em PVC DN 150 ou superior: 1.200 m"
VALA = (
    "Não será permitida a abertura de mais de 100 m de vala sem o respectivo assentamento da"
    " tubulação."
)


def atestado_tecnico(trecho: str, numero: float | None, unidade: str) -> Achado:
    return Achado.model_validate(
        {
            "campo": "atestado_tecnico",
            "valor": "rede de esgoto",
            "numero": numero,
            "unidade": unidade,
            "trecho": trecho,
        }
    )


def extrair(achados: list[Achado], texto: str) -> tuple[list[dict[str, Any]], int]:
    ancorados, descartados = ancorar(achados, f"[[pagina 7]]\n{texto}", 7)
    exigencias, _ = juntar(ancorados, Decimal(1_000_000), [])
    return exigencias.model_dump(mode="json")["atestados"], descartados


def _perfil() -> Perfil:
    return Perfil(
        porte="demais",
        capital_social=Decimal("1000000"),
        patrimonio_liquido=Decimal("1500000"),
        garantia_maxima_percentual=Decimal("5"),
        faz_visita_tecnica=True,
        depende_de_consorcio=False,
        documentos=[],
        atestados=[
            AtestadoPerfil(
                descricao="Rede de esgoto",
                termos=["rede de esgoto"],
                quantidade=Decimal("50"),
                unidade="km",
            )
        ],
    )


def test_atestado_fora_da_habilitacao_continua_na_comparacao_como_verificar(
    catalogo: Catalogo,
) -> None:
    """O risco que a revisão apontou: descartado, o atestado sumia da comparação e o veredito
    podia virar "apto" por omissão. Com linguagem de comprovação na janela (a trava deixa
    passar) mas sem título de habilitação técnica, ele fica, sem quantidade e marcado."""
    achado = atestado_tecnico(VALA, 100, "m")
    perto = "Os serviços similares já executados serão considerados na medição. "
    ancorados, descartados = ancorar([achado], f"[[pagina 7]]\n{EXECUCAO}{perto}{VALA}", 7)
    exigencias, _ = juntar(ancorados, Decimal(1_000_000), [])

    assert descartados == 0 and ancorados[0].fora_da_habilitacao
    [atestado] = exigencias.atestados
    assert atestado.quantidade is None and atestado.quantidade_sem_lastro
    comparacao = comparar(exigencias, _perfil(), False)
    [item] = [i for i in comparacao.itens if i.campo == "atestados"]
    # O perfil tem atestado que casa pelo termo: sem a marca, daria "atende" e "apto".
    assert item.situacao == "verificar" and comparacao.veredito == "verificar"
    assert avaliado(catalogo, exigencias.model_dump(mode="json")) == {}


@pytest.mark.parametrize(
    "titulo",
    [
        "8.4 HABILITAÇÃO TÉCNICA. Comprovação de aptidão para desempenho de atividade"
        " pertinente e compatível com o objeto: ",
        "8.4 Comprovação de aptidão técnico-operacional da licitante, mediante Certidão de"
        " Acervo Operacional (CAO): ",
        "8.4 Capacidade operacional: comprovação de que a licitante executou: ",
        "8.4 Qualificação Técnico-Operacional: ",
        "8.4 Comprovação de experiência prévia da licitante em: ",
        "8.4 CAT do profissional com os seguintes serviços: ",
        "8.4 Quadro de quantitativos mínimos por lote: ",
    ],
)
def test_titulos_de_habilitacao_com_outro_vocabulario_seguram_a_quantidade(titulo: str) -> None:
    atestados, descartados = extrair(
        [atestado_tecnico(BULLET, 1200, "m")], EXECUCAO + titulo + BULLET
    )

    assert descartados == 0
    [atestado] = atestados
    assert Decimal(atestado["quantidade"]) == Decimal("1.2") and atestado["unidade"] == "km"
    assert atestado["quantidade_sem_lastro"] is False


def _quadro_por_lotes(lotes: int) -> tuple[str, list[str]]:
    titulo = (
        "8.4 QUALIFICAÇÃO TÉCNICA. A licitante deverá apresentar atestado(s) de capacidade"
        " técnica com os quantitativos mínimos abaixo, por lote:\n"
    )
    linhas: list[str] = []
    for lote in range(1, lotes + 1):
        linhas.extend(
            [
                f"LOTE {lote:02d} - Municípios da Regional {lote} - Sistema de Abastecimento de"
                " Água e Sistema de Esgotamento Sanitário",
                f"Item {lote}.1 Assentamento de rede de distribuição de água em PVC DEFoFo ou"
                f" PEAD, diâmetro igual ou superior a 150 mm, inclusive conexões:"
                f" {1000 + lote * 100} m",
                f"Item {lote}.2 Execução de ligações prediais de água com fornecimento de"
                f" materiais, inclusive kit cavalete e hidrômetro: {300 + lote * 10} un",
                f"Item {lote}.3 Recomposição de pavimento asfáltico em CBUQ, inclusive base e"
                f" imprimação, em vias urbanas com tráfego: {2000 + lote * 50} m2",
                f"Item {lote}.4 Execução de rede coletora de esgoto em PVC, diâmetro igual ou"
                f" superior a 150 mm, com escoramento: {800 + lote * 100} m",
            ]
        )
    return titulo, linhas


@pytest.mark.parametrize("lote", [1, 3, 5, 6, 12])
def test_quadro_por_lotes_alem_da_janela_mantem_a_quantidade(lote: int) -> None:
    titulo, linhas = _quadro_por_lotes(12)
    alvo = linhas[(lote - 1) * 5 + 4]
    texto = EXECUCAO + titulo + "\n".join(linhas)
    distancia = texto.index(alvo) - (len(EXECUCAO) + len(titulo))
    if lote >= 6:
        # O título do quadro ficou para trás da janela comum; o cabeçalho do lote estende a busca.
        assert JANELA_DE_HABILITACAO < distancia < JANELA_COM_LOTES

    atestados, descartados = extrair([atestado_tecnico(alvo, 800 + lote * 100, "m")], texto)

    assert descartados == 0
    [atestado] = atestados
    assert Decimal(atestado["quantidade"]) * 1000 == 800 + lote * 100
    assert atestado["quantidade_sem_lastro"] is False


def test_cabecalho_de_lote_sem_titulo_de_habilitacao_nao_segura_a_clausula() -> None:
    # Edital por lotes: "Lote 02" numa seção de execução não faz da cláusula um atestado.
    # Texto de execução maior que a janela estendida: a busca não esbarra no começo do pedaço.
    antes = EXECUCAO * (JANELA_COM_LOTES // len(EXECUCAO) + 2)
    texto = antes + "LOTE 02 - Regional Norte. As frentes de serviço serão abertas por lote. "

    atestados, descartados = extrair([atestado_tecnico(VALA, 100, "m")], texto + VALA)

    # Nem a linguagem larga de comprovação, mas o cabeçalho de lote está perto (pode ser o fim
    # de um quadro longo): fica marcado, sem quantidade, como na P2 (rodada 5, re-revisão R2).
    assert descartados == 0
    [atestado] = atestados
    assert atestado["quantidade"] is None and atestado["quantidade_sem_lastro"] is True


@pytest.mark.parametrize(
    "secao",
    [
        "36. ATESTADO DE EXECUÇÃO DE OBRAS. 36.1. O Atestado de Execução de Obras será emitido"
        " após o recebimento definitivo. ",
        "A medição depende do atestado da fiscalização quanto aos serviços do período. ",
    ],
)
def test_atestado_do_fim_do_contrato_ou_da_fiscalizacao_nao_segura_a_clausula(secao: str) -> None:
    atestados, _ = extrair([atestado_tecnico(VALA, 100, "m")], EXECUCAO + secao + VALA)

    [atestado] = atestados
    assert atestado["quantidade"] is None and atestado["quantidade_sem_lastro"] is True


def test_pagamento_condicionado_ao_atestado_da_fiscalizacao_e_marcado(
    catalogo: Catalogo,
) -> None:
    trecho = (
        "O pagamento fica condicionado ao atestado da fiscalização, emitido a cada 1.000 m de"
        " rede executada."
    )
    ancorados, _ = ancorar([atestado_tecnico(trecho, 1000, "m")], f"{EXECUCAO}{trecho}", 7)
    exigencias, _ = juntar(ancorados, Decimal(1_000_000), [])

    assert ancorados[0].fora_da_habilitacao
    assert avaliado(catalogo, exigencias.model_dump(mode="json")) == {}


def test_trecho_na_pagina_de_sobreposicao_vale_a_marca_do_pedaco_com_janela_inteira(
    catalogo: Catalogo,
) -> None:
    """A última página de um pedaço é a primeira do seguinte. No primeiro a cláusula tem a
    janela inteira e é marcada; no segundo está no começo e a guarda não tem o que olhar. Na
    junção vale a marca: a quantidade não volta pelo segundo pedaço. (A linguagem larga de
    comprovação está no trecho, para a trava deixar os dois passarem.)"""
    vala = f"Serviços similares: {VALA}"
    achado = atestado_tecnico(vala, 100, "m")
    do_primeiro, _ = ancorar([achado], f"[[pagina 7]]\n{EXECUCAO}\n[[pagina 8]]\n{vala}", 7)
    do_segundo, _ = ancorar([achado], f"[[pagina 8]]\n{vala}\n[[pagina 9]]\n{EXECUCAO}", 8)
    assert do_primeiro[0].fora_da_habilitacao and not do_segundo[0].fora_da_habilitacao
    assert do_segundo[0].achado.numero == 100

    for ordem in ([*do_primeiro, *do_segundo], [*do_segundo, *do_primeiro]):
        exigencias, _ = juntar(ordem, Decimal(1_000_000), [])

        assert exigencias.atestados
        assert all(a.quantidade is None and a.quantidade_sem_lastro for a in exigencias.atestados)
        assert avaliado(catalogo, exigencias.model_dump(mode="json")) == {}
