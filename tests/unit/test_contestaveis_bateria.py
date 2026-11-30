"""Bateria adversa dos pontos contestáveis (auditorias jurídica e técnica de 2026-11-30).

Três blocos:

- a bateria de 62 casos, um por brecha achada nas regras (armadilha = não pode disparar;
  verdadeiro = tem de disparar);
- o holdout de 16 casos, escritos depois das correções, sem ajuste;
- os casos reais: o falso positivo de produção ("cabos de aço ... mais de 5% de fios
  partidos" virou "atestado acima de 50%"), o item 22.3.3 das Sanepar (patrimônio líquido
  inferior a 20% do valor da proposta) e o conjunto da OE-269.

Os casos com achados passam por `ancorar` e `juntar` de verdade, e só depois por `avaliar`:
é o caminho da produção, sem a IA. Os trechos são de editais públicos ou escritos para o
teste.
"""

import logging
from datetime import date, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from radar.analise.contestaveis import (
    Catalogo,
    Contestaveis,
    DadosEdital,
    carregar_catalogo,
)
from radar.analise.contestaveis import avaliar as _avaliar_com_registro
from radar.analise.exigencias import Achado
from radar.analise.medicao import TODOS
from radar.analise.minuta_contestaveis import DadosMinuta, gerar_minuta
from radar.analise.normalizacao import JANELA_DE_HABILITACAO, ancorar, juntar

# Estes testes medem as regras; a contenção dos campos sem acerto medido tem teste próprio
# (test_contencao_campos_ia.py).
avaliar = partial(_avaliar_com_registro, medidos=TODOS)

RAIZ = Path(__file__).resolve().parents[2]
HOJE = date(2026, 11, 30)
SESSAO = datetime(2026, 12, 20, 9)
DIRETA = DadosEdital(
    fonte="pncp",
    orgao_nome="Prefeitura Municipal de Exemplo",
    valor_estimado=Decimal(1_000_000),
    data_abertura=SESSAO,
    data_encerramento=SESSAO,
)
SANEPAR = DadosEdital(
    fonte="sanepar",
    orgao_nome="Companhia de Saneamento do Paraná - SANEPAR",
    valor_estimado=None,
    data_abertura=SESSAO,
)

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


def cat(valor: str, trecho: str, **extra: Any) -> dict[str, Any]:
    return {"valor": valor, "trecho": trecho, "pagina": 5, **extra}


def ind(indice: str, operador: str, numero: str, trecho: str, **extra: Any) -> dict[str, Any]:
    base = {"indice": indice, "operador": operador, "numero": numero, "pagina": 14}
    return {**base, "trecho": trecho, **extra}


def ach(campo: str, valor: str, numero: float | None, unidade: str, trecho: str) -> Achado:
    return Achado.model_validate(
        {"campo": campo, "valor": valor, "numero": numero, "unidade": unidade, "trecho": trecho}
    )


def extrair(
    achados: list[Achado], texto: str, valor: Decimal | None = Decimal(1_000_000)
) -> tuple[dict[str, Any], int]:
    """Como a produção, sem a IA: ancora os achados no texto e junta. Devolve as exigências no
    formato gravado e quantos achados a ancoragem descartou."""
    ancorados, descartados = ancorar(achados, f"[[pagina 64]]\n{texto}", 64)
    exigencias, _ = juntar(ancorados, valor, [])
    return exigencias.model_dump(mode="json"), descartados


def so_marcado_fora_da_habilitacao(exigencias: dict[str, Any]) -> bool:
    """A guarda não descarta: o atestado fica, sem quantidade e com `quantidade_sem_lastro`
    (a comparação dá `verificar`; os pontos contestáveis o ignoram)."""
    atestados = exigencias["atestados"]
    return len(atestados) == 1 and all(
        a["quantidade"] is None and a["quantidade_sem_lastro"] for a in atestados
    )


def descartado_pela_trava(exigencias: dict[str, Any], descartados: int) -> bool:
    """Sem nenhuma linguagem de habilitação no trecho nem na janela, a ancoragem descarta o
    atestado (`fora_do_campo`, antes `atestado_sem_habilitacao`, rodada 2 do P3)."""
    return descartados == 1 and exigencias["atestados"] == []


def nao_segura_a_quantidade(exigencias: dict[str, Any], descartados: int) -> bool:
    """Descartado pela trava, ou (com linguagem larga mas sem título de habilitação técnica)
    marcado pela guarda de seção: em nenhum caso a quantidade fica."""
    return descartado_pela_trava(exigencias, descartados) or (
        descartados == 0 and so_marcado_fora_da_habilitacao(exigencias)
    )


def pontos(resultado: Contestaveis) -> dict[str, str]:
    """id da entrada -> "firme" ou "hipotese" (a hipótese é o ponto condicional)."""
    return {p.id: HIPOTESE if p.condicional else FIRME for p in resultado.pontos}


def avaliado(
    catalogo: Catalogo, exigencias: dict[str, Any], edital: DadosEdital = DIRETA
) -> dict[str, str]:
    return pontos(avaliar(exigencias, edital, catalogo, HOJE))


# ------------------------------------------------------------------------------------------
# Atestado acima de 50%: 17 casos, todos ponta a ponta (ancorar + juntar + avaliar)
# ------------------------------------------------------------------------------------------

FIOS = (
    "Os cabos de aço dos guindastes, escavadeiras e demais equipamentos de içamento deverão ser"
    " substituídos quando apresentarem mais de 5% de fios partidos, em um trecho de 50 cm."
)
SST = (
    "Os serviços com mais de 50 (cinquenta) funcionários devem ter um Técnico de Segurança do"
    " Trabalho da empresa contratada, para atender ao Quadro II, anexo da NR 4."
)
META = (
    "Remuneração variável se atingir mais de 50% da meta de redução de volume, com medição de"
    " cada mês"
)
CAT_PROFISSIONAL = (
    "CAT emitida pelo CREA em nome do profissional, comprovando a execução de no mínimo 500 m de"
    " rede coletora de esgoto."
)

# (id, achado, o que deve sair)
ATESTADOS: list[tuple[str, Achado, dict[str, str]]] = [
    (
        "A01 fios partidos 5% (produção)",
        ach("atestado_tecnico", "cabos de aço", 5, "porcentagem", FIOS),
        {},
    ),
    (
        "A02 SST mais de 50 funcionários",
        ach("atestado_tecnico", "técnico de segurança", 50, "funcionarios", SST),
        {},
    ),
    (
        "A03 compactação 95% do Proctor",
        ach(
            "atestado_tecnico",
            "compactação de valas",
            95,
            "%",
            "Somente serão medidos os aterros de valas que atingirem grau de compactação mínimo"
            " de 95% do Proctor Normal, comprovado por ensaio.",
        ),
        {},
    ),
    (
        "A04 multa de 0,5% por dia",
        ach(
            "atestado_tecnico",
            "multa por atraso",
            0.5,
            "%",
            "Pelo atraso injustificado será aplicada multa de 0,5% (meio por cento) por dia de"
            " atraso sobre o valor da parcela.",
        ),
        {},
    ),
    (
        "A05 tolerância de 10 mm",
        ach(
            "atestado_tecnico",
            "assentamento de tubulação",
            10,
            "mm",
            "Será admitida tolerância máxima de 10 mm no alinhamento e no nivelamento da"
            " tubulação assentada.",
        ),
        {},
    ),
    (
        "A06 reajuste após 12 meses",
        ach(
            "atestado_tecnico",
            "reajuste",
            12,
            "meses",
            "Os preços serão reajustados após 12 (doze) meses contados da data-base do"
            " orçamento, pelo IPCA.",
        ),
        {},
    ),
    (
        "A07 cronograma 20% ao mês",
        ach(
            "atestado_tecnico",
            "execução mensal mínima",
            20,
            "%",
            "A Contratada deverá executar no mínimo 20% (vinte por cento) dos serviços previstos"
            " no cronograma físico-financeiro em cada mês de vigência.",
        ),
        {},
    ),
    (
        "A08 meta de 50% (remuneração)",
        ach("atestado_tecnico", "redução de volume", 50, "%", META),
        {},
    ),
    (
        "A09 aditivo de 25%",
        ach(
            "atestado_tecnico",
            "acréscimos",
            25,
            "%",
            "acréscimos ou supressões do objeto até o limite máximo de 25% (vinte e cinco por"
            " cento) do valor inicial atualizado do contrato",
        ),
        {},
    ),
    (
        "A10 mão de obra local 30%",
        ach(
            "atestado_tecnico",
            "mão de obra local",
            30,
            "%",
            "A Contratada deverá manter no mínimo 30% (trinta por cento) de mão de obra local"
            " contratada no município.",
        ),
        {},
    ),
    (
        "A11 garantia de execução 5%",
        ach(
            "atestado_tecnico",
            "garantia",
            5,
            "%",
            "A garantia de execução do contrato será de 5% (cinco por cento) do valor total do"
            " contrato.",
        ),
        {},
    ),
    (
        "A12 '2 atestados' gravado como quantidade",
        ach(
            "atestado_tecnico",
            "execução de rede de água",
            2,
            "atestados",
            "A Proponente deverá apresentar no mínimo 2 (dois) atestados de execução de rede de"
            " água.",
        ),
        {NM: FIRME},
    ),
    (
        "A13 '50% das quantidades' (no limite)",
        ach(
            "atestado_tecnico",
            "parcela de maior relevância",
            50,
            "%",
            "atestados que comprovem a execução de 50% (cinquenta por cento) das quantidades da"
            " parcela de maior relevância",
        ),
        {},
    ),
    (
        "A14 '60% das quantidades' (acima do limite)",
        ach(
            "atestado_tecnico",
            "parcela de maior relevância",
            60,
            "%",
            "atestados que comprovem a execução de 60% (sessenta por cento) das quantidades da"
            " parcela de maior relevância",
        ),
        {APCT: FIRME},
    ),
    (
        "A15 CAT do profissional com 500 m",
        ach("atestado_tecnico", "rede coletora de esgoto", 500, "m", CAT_PROFISSIONAL),
        {A50: HIPOTESE},
    ),
    (
        "A16 BDI de 24,23%",
        ach(
            "atestado_tecnico",
            "BDI",
            24.23,
            "%",
            "O BDI adotado no orçamento de referência é de 24,23% para serviços e de 15,28% para"
            " materiais.",
        ),
        {},
    ),
    (
        "A17 prazo de 48 horas",
        ach(
            "atestado_tecnico",
            "recomposição de pavimento",
            48,
            "horas",
            "Os serviços de recomposição de pavimento deverão ser executados em no máximo 48"
            " (quarenta e oito) horas após o reparo.",
        ),
        {},
    ),
]


@pytest.mark.parametrize(
    ("achado", "esperado"), [c[1:] for c in ATESTADOS], ids=[c[0] for c in ATESTADOS]
)
def test_bateria_do_atestado_acima_de_50(
    catalogo: Catalogo, achado: Achado, esperado: dict[str, str]
) -> None:
    exigencias, _ = extrair([achado], achado.trecho)

    assert avaliado(catalogo, exigencias) == esperado


# ------------------------------------------------------------------------------------------
# Demais regras: 45 casos, no formato gravado
# ------------------------------------------------------------------------------------------

VINCULO_27_7_1 = (
    "- Carteira de Trabalho (contendo as seguintes folhas: número de registro, qualificação"
    " civil, contrato de trabalho, última alteração de salário), ou - Contrato de prestação de"
    " serviço"
)

# (id, exigências, o que deve sair)
REGRAS: list[tuple[str, dict[str, Any], dict[str, str]]] = [
    # --- limite de tempo ou de local
    (
        "L01 medição no município",
        {
            "atestados": [
                at(
                    "Os serviços executados no município de Cambé serão comprovados mediante"
                    " boletim de medição assinado pela fiscalização."
                )
            ]
        },
        {},
    ),
    (
        "L02 treinamento de NR-35 nos últimos 2 anos",
        {
            "atestados": [
                at(
                    "Os trabalhadores deverão comprovar treinamento de NR-35 realizado nos"
                    " últimos 2 (dois) anos."
                )
            ]
        },
        {},
    ),
    (
        "L03 reincidência de sanção em 2 anos",
        {
            "atestados": [
                at(
                    "A reincidência da sanção de advertência no período de até 2 (dois) anos"
                    " contados da primeira aplicação será considerada falta grave."
                )
            ]
        },
        {},
    ),
    (
        "L04 atestados dos últimos 10 anos",
        {
            "atestados": [
                at(
                    "A Proponente deverá comprovar experiência por meio de atestados de obras"
                    " executadas nos últimos 10 (dez) anos."
                )
            ]
        },
        {TL: FIRME},
    ),
    (
        "L05 obras executadas no Estado",
        {
            "atestados": [
                at("Os atestados deverão referir-se a obras executadas no Estado do Paraná.")
            ]
        },
        {TL: FIRME},
    ),
    (
        "L06 não serão aceitos emitidos há mais de",
        {
            "atestados": [
                at(
                    "Não serão aceitos atestados emitidos há mais de 5 (cinco) anos da data de"
                    " abertura."
                )
            ]
        },
        {TL: FIRME},
    ),
    (
        "L07 atestados sem limite nenhum",
        {
            "atestados": [
                at(
                    "A Proponente deverá comprovar experiência por meio de atestados de execução"
                    " emitidos em seu nome, fornecidos por pessoa jurídica de direito público ou"
                    " privado de serviços de mesma natureza"
                )
            ]
        },
        {},
    ),
    (
        "L08 contratos executados sob o regime de consórcio",
        {
            "atestados": [
                at(
                    "No caso de a Proponente utilizar para comprovação das exigências mínimas"
                    " atestados de serviços referentes a contratos executados sob o regime de"
                    " consórcio, as quantidades consideradas serão apenas aquelas relativas à"
                    " parcela de participação da Proponente"
                )
            ]
        },
        {},
    ),
    (
        "L09 destinação de resíduos no município",
        {
            "atestados": [
                at(
                    "A destinação dos resíduos deverá ser comprovada por manifesto de"
                    " transporte, com os serviços realizados no município licenciados pelo órgão"
                    " ambiental."
                )
            ]
        },
        {},
    ),
    # --- número mínimo de atestados e somatório
    (
        "N01 vedado o somatório",
        {
            "atestados": [
                at("É vedado o somatório de atestados para comprovação do quantitativo mínimo.")
            ]
        },
        {NM: FIRME},
    ),
    (
        "N02 'somatória' (feminino)",
        {
            "atestados": [
                at(
                    "Não será admitida a somatória de atestados para atendimento ao quantitativo"
                    " exigido."
                )
            ]
        },
        {NM: FIRME},
    ),
    (
        "N03 'soma de atestados'",
        {
            "atestados": [
                at("Não será aceita a soma de atestados para atingir o quantitativo mínimo.")
            ]
        },
        {NM: FIRME},
    ),
    (
        "N04 '2 atestados, no mínimo'",
        {
            "atestados": [
                at(
                    "A Proponente deverá apresentar 2 (dois) atestados, no mínimo, de obras"
                    " distintas."
                )
            ]
        },
        {NM: FIRME},
    ),
    (
        "N05 somatório vedado só para unidades localizadas",
        {
            "atestados": [
                at(
                    "Quando o atestado tratar de Unidades Localizadas (estação de tratamento,"
                    " elevatórias, reservatórios, similares e obras de construção em geral), não"
                    " será admitido o somatório de quantidades constantes do atestado para"
                    " comprovação de atendimento dos itens de vazão, de potência, de capacidade"
                    " de reservação, de tratamento, de áreas civis construídas, etc."
                )
            ]
        },
        {},
    ),
    (
        "N06 admite-se o somatório",
        {
            "atestados": [
                at(
                    "Obs: Admite-se o somatório das quantidades descritas em um ou mais"
                    " atestados para atendimento ao solicitado neste quadro."
                )
            ]
        },
        {},
    ),
    (
        "N07 somatório de valores entre lotes",
        {
            "atestados": [
                at(
                    "Caso o somatório dos valores mínimos estabelecidos não seja atingido, será"
                    " observada para aplicação do critério de habilitação, a ordem crescente de"
                    " lotes"
                )
            ]
        },
        {},
    ),
    (
        "N08 no mínimo 3 atestados",
        {
            "atestados": [
                at(
                    "Deverão ser apresentados no mínimo 3 (três) atestados de execução de rede"
                    " coletora."
                )
            ]
        },
        {NM: FIRME},
    ),
    (
        "N09 obrigatoriamente em um único atestado",
        {
            "atestados": [
                at("A comprovação deverá ser feita obrigatoriamente em um único atestado.")
            ]
        },
        {NM: FIRME},
    ),
    # --- visita técnica
    (
        "V01 obrigatória, comprovada por 'Declaração de Visita'",
        {
            "visita_tecnica": cat(
                "obrigatoria",
                "A visita técnica é obrigatória e será comprovada pela Declaração de Visita"
                " Técnica emitida pela Sanepar.",
            )
        },
        {VT: FIRME},
    ),
    (
        "V02 obrigatória simples",
        {
            "visita_tecnica": cat(
                "obrigatoria", "A visita técnica ao local das obras é obrigatória."
            )
        },
        {VT: FIRME},
    ),
    (
        "V03 valor 'obrigatoria' com trecho que diz facultativa",
        {
            "visita_tecnica": cat(
                "obrigatoria",
                "A visita técnica é facultativa e poderá ser agendada pelo telefone.",
            )
        },
        {},
    ),
    (
        "V04 vistorias da fiscalização na execução",
        {
            "visita_tecnica": cat(
                "obrigatoria",
                "A Contratada deverá acompanhar obrigatoriamente as vistorias realizadas pela"
                " fiscalização durante a execução.",
            )
        },
        {},
    ),
    (
        "V05 substituída por declaração de pleno conhecimento",
        {
            "visita_tecnica": cat(
                "obrigatoria",
                "A visita é obrigatória, podendo ser substituída por declaração de pleno"
                " conhecimento das condições locais.",
            )
        },
        {},
    ),
    # --- consórcio
    (
        "C01 vedação em alínea",
        {"consorcio": cat("vedado", "e) que estejam constituídas sob a forma de consórcio.")},
        {CV: FIRME},
    ),
    (
        "C02 trecho em dúvida",
        {
            "consorcio": cat(
                "vedado",
                "A participação de consórcio observará o disposto no item 12.",
                duvida=True,
            )
        },
        {},
    ),
    (
        "C03 comunicado diverge do edital",
        {
            "consorcio": cat(
                "vedado",
                "e) que estejam constituídas sob a forma de consórcio.",
                divergencia="comunicado diz permitido (p. 2); edital diz vedado",
            )
        },
        {},
    ),
    # --- índices contábeis
    (
        "I01 LC 1,50, EG 0,50 e LG 1,50",
        {
            "indices_contabeis": [
                ind(
                    "lc",
                    ">=",
                    "1.5",
                    "-LC - Liquidez Corrente = Ativo Circulante sobre Passivo Circulante, igual"
                    " ou superior a 1,50.",
                ),
                ind("eg", "<=", "0.5", "-EG - Endividamento Geral igual ou inferior a 0,50."),
                ind("lg", ">=", "1.5", "-LG - Índice de Liquidez Geral igual ou superior a 1,50."),
            ]
        },
        {IC: FIRME},
    ),
    (
        "I02 índice exigido só de consorciada",
        {
            "indices_contabeis": [
                ind(
                    "lc",
                    ">=",
                    "1.3",
                    "Cada empresa consorciada deverá apresentar LC igual ou superior a 1,30,"
                    " acréscimo de 30% sobre o exigido para licitante individual.",
                )
            ]
        },
        {},
    ),
    (
        "I03 verificação cruzada divergente",
        {
            "indices_contabeis": [
                ind("lc", ">=", "1.5", "LC igual ou superior a 1,50", verificacao="divergente")
            ]
        },
        {},
    ),
    # --- faturamento
    (
        "F01 faturamento bruto anual mínimo",
        {
            "documentos": [
                cat(
                    "outro",
                    "A licitante deverá comprovar faturamento bruto anual mínimo de R$"
                    " 2.000.000,00.",
                )
            ]
        },
        {FM: FIRME},
    ),
    (
        "F02 receita bruta anual mínima",
        {
            "documentos": [
                cat(
                    "outro",
                    "A licitante deverá comprovar receita bruta anual mínima de R$ 2.000.000,00.",
                )
            ]
        },
        {FM: FIRME},
    ),
    (
        "F03 pedido mínimo de faturamento",
        {
            "documentos": [
                cat(
                    "outro",
                    "O pedido mínimo de faturamento deverá ser de R$ 5.000,00 por ordem de"
                    " fornecimento.",
                )
            ]
        },
        {},
    ),
    (
        "F04 alíquota sobre o faturamento",
        {
            "documentos": [
                cat("outro", "A alíquota deverá ser demonstrada e incidirá sobre o faturamento.")
            ]
        },
        {},
    ),
    # --- vínculo empregatício
    (
        "E01 comprovação na reunião de início de contrato",
        {
            "qualificacao_pessoal": [
                cat(
                    "vinculo_profissional",
                    "Quando da Reunião de Início de Contrato, a Contratada deverá comprovar o"
                    " vínculo do profissional responsável técnico por meio da Carteira de"
                    " Trabalho (contendo as seguintes folhas: número de registro, qualificação"
                    " civil, contrato de trabalho)",
                )
            ]
        },
        {},
    ),
    (
        "E02 CTPS dos empregados alocados",
        {
            "qualificacao_pessoal": [
                cat(
                    "vinculo_profissional",
                    "Os empregados alocados nos serviços deverão ter vínculo empregatício"
                    " comprovado por CTPS.",
                )
            ]
        },
        {},
    ),
    (
        "E03 responsável técnico exclusivamente por CTPS",
        {
            "qualificacao_pessoal": [
                cat(
                    "vinculo_profissional",
                    "O responsável técnico deverá pertencer ao quadro permanente da empresa,"
                    " comprovado exclusivamente mediante CTPS.",
                )
            ]
        },
        {VE: FIRME},
    ),
    (
        "E04 CTPS, vedado contrato de prestação ou sócio",
        {
            "qualificacao_pessoal": [
                cat(
                    "vinculo_profissional",
                    "O responsável técnico deverá comprovar vínculo empregatício por CTPS, sendo"
                    " vedado o contrato de prestação de serviço ou a condição de sócio.",
                )
            ]
        },
        {VE: FIRME},
    ),
    (
        "E05 carteira de trabalho ou contrato de prestação",
        {"qualificacao_pessoal": [cat("vinculo_profissional", VINCULO_27_7_1)]},
        {},
    ),
]


@pytest.mark.parametrize(
    ("exigencias", "esperado"), [c[1:] for c in REGRAS], ids=[c[0] for c in REGRAS]
)
def test_bateria_das_demais_regras(
    catalogo: Catalogo, exigencias: dict[str, Any], esperado: dict[str, str]
) -> None:
    assert avaliado(catalogo, exigencias) == esperado


# --- capital e patrimônio líquido: 7 casos, ponta a ponta

PL_22_3_3 = (
    "22.3.3. Estarão inabilitadas as Proponentes que possuírem Patrimônio Líquido inferior a 20%"
    " (vinte por cento) do valor da sua proposta."
)
CAPITAL: list[tuple[str, Achado, dict[str, str]]] = [
    (
        "P01 PL inferior a 20% do valor da proposta",
        ach("patrimonio_liquido_minimo", "percentual", 20, "%", PL_22_3_3),
        {CP: HIPOTESE},
    ),
    (
        "P02 seguro-garantia de 30% gravado como capital",
        ach(
            "capital_social_minimo",
            "percentual",
            30,
            "%",
            "Nas obras de grande vulto será exigido seguro-garantia com cláusula de retomada, em"
            " percentual equivalente a 30% (trinta por cento) do valor inicial do contrato.",
        ),
        {},
    ),
    (
        "P03 BDI de 25% gravado como patrimônio líquido",
        ach(
            "patrimonio_liquido_minimo",
            "percentual",
            25,
            "%",
            "O BDI máximo admitido é de 25% (vinte e cinco por cento) do valor estimado da"
            " contratação.",
        ),
        {},
    ),
    (
        "P04 PL em reais, 'proposta' como momento",
        ach(
            "patrimonio_liquido_minimo",
            "",
            300000,
            "reais",
            "A licitante deverá comprovar patrimônio líquido mínimo de R$ 300.000,00, apurado no"
            " balanço na data de apresentação da proposta.",
        ),
        {CP: FIRME},
    ),
    (
        "P05 capital social de 15% do valor do cadastro",
        ach(
            "capital_social_minimo",
            "",
            150000,
            "reais",
            "Capital social mínimo de R$ 150.000,00 (cento e cinquenta mil reais), integralizado.",
        ),
        {CP: FIRME},
    ),
    (
        "P06 PL de 10%, no limite",
        ach(
            "patrimonio_liquido_minimo",
            "percentual",
            10,
            "%",
            "Patrimônio líquido mínimo de 10% (dez por cento) do valor estimado da contratação.",
        ),
        {},
    ),
    (
        "P07 multa de 20% gravada como capital",
        ach(
            "capital_social_minimo",
            "percentual",
            20,
            "%",
            "Multa compensatória de 20% (vinte por cento) sobre o valor do contrato em caso de"
            " rescisão.",
        ),
        {},
    ),
]


@pytest.mark.parametrize(
    ("achado", "esperado"), [c[1:] for c in CAPITAL], ids=[c[0] for c in CAPITAL]
)
def test_bateria_do_capital_e_do_patrimonio_liquido(
    catalogo: Catalogo, achado: Achado, esperado: dict[str, str]
) -> None:
    exigencias, _ = extrair([achado], achado.trecho)

    assert avaliado(catalogo, exigencias) == esperado


def test_a_bateria_tem_os_62_casos_da_auditoria() -> None:
    assert (len(ATESTADOS), len(REGRAS), len(CAPITAL)) == (17, 38, 7)


# ------------------------------------------------------------------------------------------
# Holdout: 16 casos escritos depois das correções
# ------------------------------------------------------------------------------------------

# Seção de execução do contrato, sem nenhuma menção de habilitação técnica: mais comprida que
# a janela que a ancoragem olha para trás.
CLAUSULAS_DE_EXECUCAO = (
    "30. CONDIÇÕES DE EXECUÇÃO DOS SERVIÇOS. A Contratada deverá sinalizar as frentes de"
    " serviço e manter o canteiro limpo e organizado durante toda a obra. As valas abertas em"
    " vias públicas deverão ser protegidas por tapumes e passadiços. O material escavado será"
    " depositado a uma distância segura da borda da vala. Os equipamentos de proteção"
    " individual serão fornecidos pela Contratada a todos os trabalhadores. A fiscalização"
    " poderá paralisar a frente de serviço que estiver em desacordo com as normas de"
    " segurança. Os resíduos serão transportados para bota-fora licenciado. "
)
SECAO_DE_EXECUCAO = CLAUSULAS_DE_EXECUCAO * (
    JANELA_DE_HABILITACAO // len(CLAUSULAS_DE_EXECUCAO) + 2
)
TITULO_DO_QUADRO = (
    "22.2.2.1 Qualificação técnica: a Proponente deverá comprovar experiência por meio de"
    " atestados de execução emitidos em seu nome, que comprovem: "
)
CBUQ = "A recomposição do pavimento será feita com camada de CBUQ de espessura mínima de 3 cm."
VALA = (
    "Não será permitida a abertura de mais de 100 m de vala sem o respectivo assentamento da"
    " tubulação."
)

HOLDOUT_DE_ATESTADO: list[tuple[str, Achado, dict[str, str]]] = [
    (
        "H01 800 ligações prediais",
        ach(
            "atestado_tecnico",
            "ligações prediais de esgoto",
            800,
            "ligacoes",
            "Comprovação de aptidão para execução de no mínimo 800 (oitocentas) ligações"
            " prediais de esgoto.",
        ),
        {A50: HIPOTESE},
    ),
    (
        "H02 5.000 hidrômetros",
        ach(
            "atestado_tecnico",
            "instalação de hidrômetros",
            5000,
            "hidrometros",
            "Fornecimento e instalação de, no mínimo, 5.000 hidrômetros, comprovado por atestado.",
        ),
        {A50: HIPOTESE},
    ),
    (
        "H03 rede em PEAD com 12 km",
        ach(
            "atestado_tecnico",
            "rede de distribuição em PEAD",
            12,
            "km",
            "Rede de distribuição de água em PEAD DN 150 mm ou superior, com extensão mínima de"
            " 12 km.",
        ),
        {A50: HIPOTESE},
    ),
    (
        "H04 40% do quantitativo (abaixo do limite)",
        ach(
            "atestado_tecnico",
            "serviço similar",
            40,
            "%",
            "Atestado de execução de serviço similar correspondente a 40% (quarenta por cento)"
            " do quantitativo previsto.",
        ),
        {},
    ),
    (
        "H05 70% do quantitativo (acima do limite)",
        ach(
            "atestado_tecnico",
            "capacidade técnica",
            70,
            "%",
            "A licitante deverá apresentar atestado de capacidade técnica com no mínimo 70% do"
            " quantitativo previsto para o item.",
        ),
        {APCT: FIRME},
    ),
    (
        "H06 escoramento acima de 1,25 m",
        ach(
            "atestado_tecnico",
            "escoramento de valas",
            1.25,
            "m",
            "Valas com profundidade superior a 1,25 m deverão ser escoradas conforme NR-18.",
        ),
        {},
    ),
    (
        "H07 retenção de 5% da medição",
        ach(
            "atestado_tecnico",
            "retenção",
            5,
            "%",
            "Será retido 5% (cinco por cento) do valor de cada medição a título de caução.",
        ),
        {},
    ),
    (
        "H08 3 encarregados de turma",
        ach(
            "atestado_tecnico",
            "equipe mínima",
            3,
            "encarregados",
            "A Contratada manterá no canteiro no mínimo 3 (três) encarregados de turma durante"
            " toda a obra.",
        ),
        {},
    ),
    (
        "H14 PL não inferior a 15% do valor estimado",
        ach(
            "patrimonio_liquido_minimo",
            "percentual",
            15,
            "%",
            "Patrimônio líquido não inferior a 15% (quinze por cento) do valor estimado da"
            " contratação.",
        ),
        {CP: FIRME},
    ),
    (
        "H15 capital circulante líquido de 20% gravado como capital social",
        ach(
            "capital_social_minimo",
            "percentual",
            20,
            "%",
            "A licitante deverá demonstrar capital circulante líquido de no mínimo 20% do valor"
            " estimado.",
        ),
        {},
    ),
]
HOLDOUT_DAS_REGRAS: list[tuple[str, dict[str, Any], dict[str, str]]] = [
    (
        "H11 visita comprovada por 'Atestado de Visita' da fiscalização",
        {
            "visita_tecnica": cat(
                "obrigatoria",
                "É obrigatória a visita técnica, cuja comprovação se dará pelo Atestado de"
                " Visita emitido pela fiscalização.",
            )
        },
        {VT: FIRME},
    ),
    (
        "H12 somatório vedado para ligações",
        {
            "atestados": [
                at("Para o item ligações prediais não será admitido o somatório de atestados.")
            ]
        },
        {NM: FIRME},
    ),
    (
        "H13 responsável técnico por CTPS ou contrato",
        {
            "qualificacao_pessoal": [
                cat(
                    "vinculo_profissional",
                    "O responsável técnico deverá ser comprovado por CTPS ou contrato de"
                    " prestação de serviços.",
                )
            ]
        },
        {},
    ),
    (
        "H16 CAT de obras concluídas nos últimos 5 anos",
        {
            "atestados": [
                at("CAT com registro de atestado de obras concluídas nos últimos 5 (cinco) anos.")
            ]
        },
        {TL: FIRME},
    ),
]


@pytest.mark.parametrize(
    ("achado", "esperado"),
    [c[1:] for c in HOLDOUT_DE_ATESTADO],
    ids=[c[0] for c in HOLDOUT_DE_ATESTADO],
)
def test_holdout_ponta_a_ponta(
    catalogo: Catalogo, achado: Achado, esperado: dict[str, str]
) -> None:
    # Com o título de habilitação antes: o holdout mede as regras, não a trava da ancoragem
    # (bullet sem nenhum contexto de habilitação é descartado, `fora_do_campo`).
    exigencias, _ = extrair([achado], TITULO_DO_QUADRO + achado.trecho)

    assert avaliado(catalogo, exigencias) == esperado


@pytest.mark.parametrize(
    ("exigencias", "esperado"),
    [c[1:] for c in HOLDOUT_DAS_REGRAS],
    ids=[c[0] for c in HOLDOUT_DAS_REGRAS],
)
def test_holdout_das_regras(
    catalogo: Catalogo, exigencias: dict[str, Any], esperado: dict[str, str]
) -> None:
    assert avaliado(catalogo, exigencias) == esperado


@pytest.mark.parametrize(
    ("trecho", "numero", "unidade"),
    [(CBUQ, 3, "cm"), (VALA, 100, "m")],
    ids=["H09 CBUQ com 3 cm", "H10 100 m de vala aberta"],
)
def test_holdout_unidade_fisica_em_clausula_de_execucao_e_descartada_na_ancoragem(
    catalogo: Catalogo,
    trecho: str,
    numero: float,
    unidade: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # "3 cm de CBUQ" e "100 m de vala" são unidades físicas: pelo trecho, a regra não as
    # separa de um atestado. Quem separa é a seção: nenhuma menção de habilitação técnica na
    # janela antes do trecho (nem a linguagem larga de comprovação): a trava descarta, e loga.
    achado = ach("atestado_tecnico", "serviço", numero, unidade, trecho)

    with caplog.at_level(logging.INFO, logger="radar.analise.normalizacao"):
        exigencias, descartados = extrair([achado], SECAO_DE_EXECUCAO + trecho)

    assert descartado_pela_trava(exigencias, descartados)
    assert any(
        (getattr(r, "motivo", None), getattr(r, "campo", None))
        == ("fora_do_campo", "atestado_tecnico")
        for r in caplog.records
    )
    assert avaliado(catalogo, exigencias) == {}


def test_o_holdout_tem_os_16_casos_da_auditoria() -> None:
    assert len(HOLDOUT_DE_ATESTADO) + len(HOLDOUT_DAS_REGRAS) + 2 == 16


def test_limite_conhecido_sem_o_texto_em_volta_a_regra_nao_separa_execucao_de_atestado(
    catalogo: Catalogo,
) -> None:
    # H09 e H10 da auditoria no começo do pedaço enviado à IA: a janela cortada conta com o
    # que houver (o pedaço anterior, que se sobrepõe em uma página, tem a janela inteira). Sem
    # linguagem de habilitação nem no trecho, a trava descarta e nenhum ponto sai.
    achado = ach("atestado_tecnico", "serviço", 100, "m", VALA)

    exigencias, descartados = extrair([achado], VALA)

    assert descartado_pela_trava(exigencias, descartados)
    assert avaliado(catalogo, exigencias) == {}


# ------------------------------------------------------------------------------------------
# Guarda de habilitação técnica na ancoragem
# ------------------------------------------------------------------------------------------


def test_bullet_do_quadro_de_atestados_fica_com_a_quantidade() -> None:
    bullet = (
        "Execução de no mínimo 4.500.000 m de pesquisa e detecção de vazamentos em redes de"
        " distribuição de água."
    )
    achado = ach("atestado_tecnico", "pesquisa de vazamentos", 4500000, "m", bullet)

    exigencias, descartados = extrair([achado], SECAO_DE_EXECUCAO + TITULO_DO_QUADRO + bullet)

    assert descartados == 0
    [atestado] = exigencias["atestados"]
    assert (Decimal(atestado["quantidade"]), atestado["unidade"]) == (Decimal(4500), "km")


@pytest.mark.parametrize(
    "mencao",
    [
        "Os atestados de capacidade técnica deverão comprovar: ",
        "Qualificação técnica da licitante: ",
        "Certidão de Acervo Técnico que comprove: ",
        "Parcelas de maior relevância do objeto: ",
        "Comprovação de experiência anterior em: ",
    ],
)
def test_qualquer_mencao_de_habilitacao_tecnica_na_janela_mantem_o_atestado(mencao: str) -> None:
    bullet = "assentamento de no mínimo 1.000 metros de tubulação com diâmetro mínimo de 150 mm"
    achado = ach("atestado_tecnico", "assentamento de tubulação", 1000, "metros", bullet)

    exigencias, descartados = extrair([achado], SECAO_DE_EXECUCAO + mencao + bullet)

    assert descartados == 0 and len(exigencias["atestados"]) == 1


@pytest.mark.parametrize(
    "falsa_mencao",
    [
        # O "Atestado de Execução dos Serviços" que a contratante emite no fim do contrato, o
        # atestado de visita e o atestado médico não são habilitação técnica.
        "35. ATESTADO DE EXECUÇÃO DOS SERVIÇOS. A Sanepar emitirá o documento ao final. ",
        "O Atestado de Visita será emitido pela fiscalização. ",
        "O empregado afastado apresentará atestado médico. ",
    ],
)
def test_atestado_que_nao_e_de_capacidade_tecnica_nao_segura_o_achado(falsa_mencao: str) -> None:
    achado = ach("atestado_tecnico", "serviço", 100, "m", VALA)

    exigencias, descartados = extrair([achado], SECAO_DE_EXECUCAO + falsa_mencao + VALA)

    assert nao_segura_a_quantidade(exigencias, descartados)


def test_mencao_de_habilitacao_fora_da_janela_nao_segura_o_achado() -> None:
    achado = ach("atestado_tecnico", "serviço", 100, "m", VALA)

    exigencias, descartados = extrair([achado], TITULO_DO_QUADRO + SECAO_DE_EXECUCAO + VALA)

    # Rodada 4: o título está além da janela curta, mas dentro da longa: fica marcado, sem
    # quantidade (como a P2), nunca descartado nem com a quantidade.
    assert descartados == 0 and so_marcado_fora_da_habilitacao(exigencias)


def test_a_guarda_so_vale_para_o_atestado() -> None:
    # Os outros campos não dependem da seção: continuam ancorando em cláusula qualquer.
    trecho = "A garantia de execução do contrato será de 5% (cinco por cento) do valor total."
    achado = ach("garantia_contratual", "percentual", 5, "%", trecho)

    _, descartados = extrair([achado], SECAO_DE_EXECUCAO + trecho)

    assert descartados == 0


# ------------------------------------------------------------------------------------------
# Casos reais
# ------------------------------------------------------------------------------------------


def test_cabo_de_aco_com_fios_partidos_nao_vira_atestado_acima_de_50(
    catalogo: Catalogo,
) -> None:
    """O falso positivo de produção: a cláusula de segurança dos equipamentos de içamento saiu
    da IA como `atestado_tecnico`, quantidade 5, unidade %; a tela mostrou "Atestado com
    quantidade mínima acima de 50% da parcela", com a lei e a súmula como fundamento."""
    achado = ach("atestado_tecnico", "substituição de cabos de aço", 5, "porcentagem", FIOS)

    # 1ª barreira, na extração: a cláusula está na seção de segurança, sem linguagem de
    # habilitação no trecho nem na janela: a trava descarta o achado.
    exigencias, descartados = extrair([achado], SECAO_DE_EXECUCAO + FIOS)
    assert descartado_pela_trava(exigencias, descartados)
    assert avaliado(catalogo, exigencias) == {}

    # 2ª barreira, na regra: a análise já gravada (antes da guarda) também não gera ponto,
    # nem com "porcentagem" nem com "%".
    for unidade in ("porcentagem", "%"):
        gravado = {"atestados": [at(FIOS, "5", unidade)]}
        for edital in (DIRETA, SANEPAR):
            assert avaliado(catalogo, gravado, edital) == {}


@pytest.mark.parametrize(
    ("trecho", "quantidade", "unidade"),
    [
        ("Será fornecido EPI a 100% dos empregados alocados nos serviços.", "100", "%"),
        ("O pagamento será efetuado em até 30 dias após a aprovação da medição.", "30", "dias"),
        ("Experiência mínima de 3 (três) anos na execução de serviços similares.", "3", "anos"),
        (SST, "50", "funcionarios"),
        (META, "50", "%"),
    ],
)
def test_clausula_de_seguranca_execucao_ou_tempo_em_atestados_nao_gera_ponto(
    catalogo: Catalogo, trecho: str, quantidade: str, unidade: str
) -> None:
    assert avaliado(catalogo, {"atestados": [at(trecho, quantidade, unidade)]}) == {}


def test_item_22_3_3_patrimonio_liquido_sobre_a_proposta_e_hipotese_a_conferir(
    catalogo: Catalogo,
) -> None:
    """Sanepar, OE-306/26 e OE-269/26, item 22.3.3: antes, qualquer "proposta" na frase calava
    a regra. A proposta não passa do valor estimado, então 20% dela passa de 10% do valor
    estimado sempre que a proposta for maior que metade dele: é hipótese, não ponto firme."""
    achado = ach("patrimonio_liquido_minimo", "percentual", 20, "%", PL_22_3_3)
    exigencias, _ = extrair([achado], PL_22_3_3, valor=None)
    assert exigencias["patrimonio_liquido_minimo"]["base_percentual"] == "proposta"

    resultado = avaliar(exigencias, SANEPAR, catalogo, HOJE)

    [ponto] = resultado.pontos
    assert (ponto.id, ponto.condicional, ponto.forca) == (CP, True, "fraca")
    assert ponto.titulo.startswith("Capital ou patrimônio líquido em percentual da proposta")
    assert "acima de 10%" not in ponto.titulo
    assert ponto.fundamentos == []
    assert "maior que 50% do valor estimado" in ponto.resumo
    assert "20% do valor da proposta" in ponto.argumento
    assert "como argumento por analogia" in ponto.argumento
    # Hipótese sozinha não faz peça.
    dados = DadosMinuta(orgao_nome="Sanepar", identificacao="OE 306/26", objeto="Vazamentos")
    assert gerar_minuta(resultado, dados, catalogo, HOJE) is None


def test_patrimonio_liquido_de_ate_20_por_cento_da_proposta_e_teto_e_nao_dispara(
    catalogo: Catalogo,
) -> None:
    trecho = "patrimônio líquido de até 20% (vinte por cento) do valor da proposta"
    exigencias = {
        "patrimonio_liquido_minimo": {
            "numero": None,
            "trecho": trecho,
            "pagina": 3,
            "percentual": "20",
            "base_percentual": "proposta",
        }
    }

    assert avaliado(catalogo, exigencias, SANEPAR) == {}


OE269_SOMATORIO = (
    "Quando o atestado tratar de Unidades Localizadas (estação de tratamento, elevatórias,"
    " reservatórios, similares e obras de construção em geral), não será admitido o somatório de"
    " quantidades constantes do atestado para comprovação de atendimento dos itens de vazão, de"
    " potência, de capacidade de reservação, de tratamento, de áreas civis construídas, etc."
)
OE269_ATESTADOS = [
    ach(
        "atestado_tecnico",
        "assentamento de tubulação",
        1000,
        "metros",
        "Execução de assentamento de no mínimo 1.000 metros de tubulação para Sistema de"
        " Abastecimento de Água ou Sistema de Esgotamento Sanitário, com diâmetro mínimo de 150"
        " mm",
    ),
    ach(
        "atestado_tecnico",
        "reservatório",
        2000,
        "m3",
        "Execução de reservatório em concreto armado ou protendido para Sistema de Abastecimento"
        " de Água, com capacidade igual ou superior a 2.000 m3",
    ),
    ach(
        "atestado_tecnico",
        "elevatória",
        30,
        "CV",
        "Execução de elevatória para Sistema de Abastecimento de Água ou Sistema de Esgotamento"
        " Sanitário, com potência unitária igual ou superior a 30 CV.",
    ),
    ach("atestado_tecnico", "unidades localizadas", None, "", OE269_SOMATORIO),
]
OE269_DEMAIS = [
    ach(
        "indice_contabil",
        "lc",
        1.5,
        ">=",
        "LC - Liquidez Corrente = Ativo Circulante sobre Passivo Circulante, igual ou superior a"
        " 1,50.",
    ),
    ach(
        "indice_contabil",
        "eg",
        0.5,
        "<=",
        "EG - Endividamento Geral = (Passivo Circulante + Passivo não Circulante) sobre Ativo"
        " Total igual ou inferior a 0,50.",
    ),
    ach("patrimonio_liquido_minimo", "percentual", 20, "%", PL_22_3_3),
]
OE269_META = ach("atestado_tecnico", "redução de volume", 50, "%", META)


def test_oe_269_atestados_fisicos_indices_e_pl_sem_a_meta_nem_o_somatorio(
    catalogo: Catalogo,
) -> None:
    """OE-269/26 (redução de perdas). Antes: a meta de 50% da remuneração entrava no ponto do
    atestado como "50 %", e a vedação ao somatório restrita a unidades localizadas saía como
    vedação geral, firme. Agora: só as quantidades físicas (hipótese), os índices como pedido
    de justificativa e o patrimônio líquido sobre a proposta (hipótese)."""
    habilitacao = TITULO_DO_QUADRO + " ".join(a.trecho for a in OE269_ATESTADOS)
    economica = " ".join(a.trecho for a in OE269_DEMAIS)
    texto = f"{habilitacao} {economica} {SECAO_DE_EXECUCAO} 32.1 {META}"

    exigencias, descartados = extrair([*OE269_ATESTADOS, *OE269_DEMAIS, OE269_META], texto, None)
    resultado = avaliar(exigencias, SANEPAR, catalogo, HOJE)

    # A meta de remuneração, na seção de execução: a habilitação está além da janela curta,
    # mas dentro da longa (rodada 4): fica marcada, sem quantidade, e fora dos pontos.
    assert descartados == 0
    [meta] = [a for a in exigencias["atestados"] if a["trecho"] == META]
    assert meta["quantidade"] is None and meta["quantidade_sem_lastro"] is True
    assert sum(a["quantidade_sem_lastro"] for a in exigencias["atestados"]) == 1
    assert pontos(resultado) == {IC: FIRME, A50: HIPOTESE, CP: HIPOTESE}
    do_atestado = next(p for p in resultado.pontos if p.id == A50)
    # Capacidade de reservação (2.000 m3) e potência (30 CV) não são quantidade de parcela:
    # só a extensão de rede entra na hipótese dos 50%, na unidade que o edital escreve.
    assert "50 %" not in do_atestado.resumo and "30 cv" not in do_atestado.resumo
    assert "(1.000 metros)" in do_atestado.resumo
    assert len(do_atestado.evidencias) == 1
    dos_indices = next(p for p in resultado.pontos if p.id == IC)
    assert dos_indices.tipo_pedido == "esclarecimento"
    assert "LC >= 1,5" in dos_indices.argumento and "EG <= 0,5" in dos_indices.argumento
    # Os firmes vêm antes das hipóteses.
    assert [p.condicional for p in resultado.pontos] == [False, True, True]


def test_oe_269_meta_gravada_antes_da_guarda_nao_entra_no_ponto(catalogo: Catalogo) -> None:
    # Análise já gravada, feita antes da guarda da ancoragem: a regra tira a meta sozinha.
    gravado = {
        "atestados": [
            at(OE269_ATESTADOS[0].trecho, "1", "km"),
            at(META, "50", "%"),
            at(OE269_SOMATORIO),
        ]
    }

    resultado = avaliar(gravado, SANEPAR, catalogo, HOJE)

    [ponto] = resultado.pontos
    assert (ponto.id, ponto.condicional) == (A50, True)
    assert [e.trecho for e in ponto.evidencias] == [OE269_ATESTADOS[0].trecho]


# ------------------------------------------------------------------------------------------
# Correções da auditoria jurídica que mexem em regra
# ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "trecho",
    [
        "Comprovar a regularidade fiscal nos últimos 5 (cinco) anos.",
        "A licitante deverá comprovar que não sofreu sanção nos últimos 2 (dois) anos.",
    ],
)
def test_comprovar_sozinho_nao_faz_da_frase_um_limite_de_atestado(
    catalogo: Catalogo, trecho: str
) -> None:
    assert avaliado(catalogo, {"atestados": [at(trecho)]}) == {}


@pytest.mark.parametrize(
    "trecho",
    [
        "Não será admitido o somatório de atestados, salvo se concomitantes.",
        "É vedado o somatório de atestados de serviços não concomitantes.",
    ],
)
def test_restricao_ao_somatorio_de_servicos_nao_concomitantes_nao_dispara(
    catalogo: Catalogo, trecho: str
) -> None:
    assert avaliado(catalogo, {"atestados": [at(trecho)]}) == {}


@pytest.mark.parametrize(
    "trecho",
    [
        "Fica vedada a participação de consórcios, tendo em vista a baixa complexidade do objeto,"
        " conforme justificativa do estudo técnico preliminar.",
        "Não será admitido consórcio, em razão do pequeno vulto da contratação.",
    ],
)
def test_consorcio_vedado_com_justificativa_no_trecho_nao_dispara(
    catalogo: Catalogo, trecho: str
) -> None:
    assert avaliado(catalogo, {"consorcio": cat("vedado", trecho)}) == {}


@pytest.mark.parametrize(
    "trecho",
    [
        "A contratada deverá apresentar o faturamento mensal com no mínimo 5 dias de antecedência.",
        "Comprovar faturamento do último exercício igual ou superior a 1/12 dos contratos"
        " firmados.",
        "Demonstrar receita igual ou superior a 1/12 do valor dos compromissos assumidos,"
        " conforme o faturamento do exercício.",
    ],
)
def test_faturamento_da_execucao_ou_teste_de_compromissos_nao_dispara(
    catalogo: Catalogo, trecho: str
) -> None:
    assert avaliado(catalogo, {"documentos": [cat("outro", trecho)]}) == {}


def test_receita_operacional_bruta_minima_dispara(catalogo: Catalogo) -> None:
    trecho = "Comprovar receita operacional bruta igual ou superior a R$ 3.000.000,00."

    assert avaliado(catalogo, {"documentos": [cat("outro", trecho)]}) == {FM: FIRME}


def test_quadro_permanente_do_responsavel_tecnico_dispara(catalogo: Catalogo) -> None:
    trecho = "Comprovação de que o responsável técnico pertence ao quadro permanente da licitante."
    exigencias = {"qualificacao_pessoal": [cat("vinculo_profissional", trecho)]}

    assert avaliado(catalogo, exigencias) == {VE: FIRME}


@pytest.mark.parametrize(
    "trecho",
    [
        "A contratada deverá manter os empregados com registro em carteira durante a execução.",
        "Na assinatura do contrato, apresentar a CTPS dos empregados alocados.",
        # Alternativa de verdade, seguida de uma vedação: o "ou" continua afastando.
        "O responsável técnico comprovará o vínculo por CTPS ou contrato social, vedada a"
        " declaração de contratação futura.",
    ],
)
def test_vinculo_na_execucao_ou_com_alternativa_nao_dispara(
    catalogo: Catalogo, trecho: str
) -> None:
    exigencias = {"qualificacao_pessoal": [cat("vinculo_profissional", trecho)]}

    assert avaliado(catalogo, exigencias) == {}


def test_declaracao_de_visita_emitida_pelo_orgao_nao_e_alternativa(catalogo: Catalogo) -> None:
    trecho = "A visita técnica é obrigatória. A declaração de visita será emitida pelo órgão."

    assert avaliado(catalogo, {"visita_tecnica": cat("obrigatoria", trecho)}) == {VT: FIRME}


@pytest.mark.parametrize(
    "campos",
    [
        {"verificacao": "divergente"},
        {"divergencia": "comunicado diz outra coisa"},
        {"duvida": True},
    ],
)
def test_evidencia_contestada_nao_sustenta_ponto(
    catalogo: Catalogo, campos: dict[str, Any]
) -> None:
    exigencias = {
        "atestados": [at("atestado de 100 km de rede de água", "100", "km", **campos)],
        "visita_tecnica": cat("obrigatoria", "A visita técnica é obrigatória.", **campos),
        "consorcio": cat("vedado", "É vedada a participação de consórcios.", **campos),
        "patrimonio_liquido_minimo": {
            "numero": "300000",
            "trecho": "patrimônio líquido mínimo de R$ 300.000,00",
            "pagina": 7,
            **campos,
        },
        "qualificacao_pessoal": [
            cat(
                "vinculo_profissional",
                "O responsável técnico deverá comprovar vínculo por CTPS.",
                **campos,
            )
        ],
    }

    assert avaliado(catalogo, exigencias) == {}


# ------------------------------------------------------------------------------------------
# Catálogo: textos e citações conforme a auditoria jurídica
# ------------------------------------------------------------------------------------------


def test_texto_de_estatal_cita_a_lei_13303_antes_da_analogia(catalogo: Catalogo) -> None:
    com_fundamento_proprio = 0
    for entrada in catalogo.entradas:
        proprios = [
            chave
            for chave in entrada.fundamentos
            if catalogo.citacoes[chave].tipo == "lei"
            and catalogo.citacoes[chave].lei == "13.303/2016"
        ]
        if not proprios:
            continue
        com_fundamento_proprio += 1
        texto = entrada.texto_modelo_13303
        assert texto is not None, entrada.id
        marcadores = [f"{{cit[{chave}]}}" for chave in proprios]
        citados = [texto.index(m) for m in marcadores if m in texto]
        assert citados, entrada.id
        # Quando o texto também invoca a Lei 14.133, a lei da estatal vem antes.
        if "analogia" in texto:
            assert min(citados) < texto.index("analogia"), entrada.id
    assert com_fundamento_proprio >= 7


def test_sumula_263_nao_e_apresentada_como_fonte_do_limite_de_50(catalogo: Catalogo) -> None:
    sumula = catalogo.citacoes["sumula-tcu-263"]
    assert "Não fixa percentual" in sumula.resumo and "técnico-operacional" in sumula.resumo
    for id_entrada in (A50, APCT):
        entrada = catalogo.entrada(id_entrada)
        for texto in (entrada.texto_modelo, entrada.texto_modelo_13303):
            assert texto is not None
            if "{cit[sumula-tcu-263]}" in texto:
                assert "{cit[sumula-tcu-263]}, que não fixa percentual" in texto, id_entrada
        # O 50% vem da lei e, sob a lei anterior, do 2924/2019; em estatal, do 1621/2021.
        assert {"ac-2924-2019-plenario", "ac-1621-2021-plenario"} <= set(entrada.fundamentos)


def test_precedentes_de_estatal_so_valem_no_regime_estatal_e_sao_a_conferir(
    catalogo: Catalogo,
) -> None:
    de_estatal = {
        "ac-1621-2021-plenario",
        "ac-2032-2020-plenario",
        "ac-1378-2023-plenario",
        "ac-4506-2022-1c",
    }
    for chave in de_estatal:
        citacao = catalogo.citacoes[chave]
        assert citacao.regimes == ["lei_13303"] and citacao.status == "secundario", chave
    tempo = {"atestados": [at("Os atestados deverão ser de obras executadas no Estado do Paraná.")]}
    direta = avaliar(tempo, DIRETA, catalogo, HOJE).pontos[0]
    estatal = avaliar(tempo, SANEPAR, catalogo, HOJE).pontos[0]
    assert not de_estatal & {f.chave for f in direta.fundamentos}
    assert {"ac-2032-2020-plenario", "ac-1378-2023-plenario"} <= {
        f.chave for f in estatal.fundamentos
    }
    # Os precedentes de estatal são só de limite temporal e estão a conferir; o texto se
    # apoia na analogia, e é isso que a tela diz.
    assert (direta.origem, estatal.origem) == ("lei", "analogia")


def test_resumo_da_vistoria_traz_a_condicao_que_esta_na_lei(catalogo: Catalogo) -> None:
    # O art. 63, § 2º, começa por "Quando a avaliação prévia do local de execução for
    # imprescindível": a condição é da lei, não só tese do TCU, e o resumo e o texto a levam.
    resumo = catalogo.citacoes["l14133-art63-p2"].resumo
    assert resumo.startswith("Quando a avaliação prévia do local for imprescindível")
    assert "ateste conhecer o local" in resumo and "vistoria prévia" in resumo
    assert "for imprescindível" in catalogo.entrada(VT).texto_modelo


def test_toda_entrada_diz_a_origem_do_argumento_e_hipotese_tem_titulo_proprio(
    catalogo: Catalogo,
) -> None:
    for entrada in catalogo.entradas:
        assert set(entrada.origem) == set(entrada.aplicabilidade), entrada.id
        # Em estatal a Lei 14.133 nunca é "a lei" da contratação.
        if entrada.origem["lei_13303"] == "lei":
            raise AssertionError(entrada.id)
        if entrada.texto_condicional:
            assert entrada.titulo_condicional and "conferir" in entrada.titulo_condicional
        if entrada.tipo_pedido == "esclarecimento":
            assert "sem justificativa" not in entrada.titulo.lower(), entrada.id
