"""Casos da auditoria do que estava em produção em 30/11/2026 (40 pontos em 29 editais).

Cada teste parte do item como estava gravado em `analise_edital.exigencias` (trecho, número e
unidade reais) ou do texto real do edital, em trechos curtos. São documentos públicos (PNCP e
portal da Sanepar), sem dado pessoal.

Dois caminhos:

- a regra sozinha, sobre o item gravado: vale na leitura, sem reanálise;
- a extração (`ancorar` + `juntar`) sobre o texto do edital: vale depois da reanálise.
"""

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
    regime_do_edital,
)
from radar.analise.contestaveis import avaliar as _avaliar_com_registro
from radar.analise.exigencias import Achado
from radar.analise.medicao import TODOS
from radar.analise.minuta_contestaveis import CORTE, DadosMinuta, gerar_minuta
from radar.analise.normalizacao import ancorar, juntar

# Estes testes medem as regras; a contenção dos campos sem acerto medido tem teste próprio
# (test_contencao_campos_ia.py).
avaliar = partial(_avaliar_com_registro, medidos=TODOS)

RAIZ = Path(__file__).resolve().parents[2]
HOJE = date(2026, 11, 30)
SESSAO = datetime(2026, 12, 20, 9)
SANEPAR = DadosEdital("sanepar", "SANEPAR", None, SESSAO)

A50 = "atestado-acima-50"
CV = "consorcio-vedado"
IC = "indices-contabeis"
CP = "capital-pl-acima-10"
FIRME, HIPOTESE = "firme", "hipotese"


@pytest.fixture(scope="module")
def catalogo() -> Catalogo:
    return carregar_catalogo(RAIZ / "config" / "catalogo_contestaveis.toml")


def pncp(orgao: str, valor: str | None = "1000000") -> DadosEdital:
    estimado = None if valor is None else Decimal(valor)
    return DadosEdital("pncp", orgao, estimado, SESSAO, SESSAO)


PREFEITURA = pncp("MUNICIPIO DE EXEMPLO")


def at(
    trecho: str, quantidade: str | None, unidade: str | None, pagina: int = 13
) -> dict[str, Any]:
    return {
        "descricao": "serviço",
        "quantidade": quantidade,
        "unidade": unidade,
        "trecho": trecho,
        "pagina": pagina,
    }


def cat(valor: str, trecho: str, pagina: int = 5, **extra: Any) -> dict[str, Any]:
    return {"valor": valor, "trecho": trecho, "pagina": pagina, **extra}


def ach(campo: str, valor: str, numero: float | None, unidade: str, trecho: str) -> Achado:
    return Achado.model_validate(
        {"campo": campo, "valor": valor, "numero": numero, "unidade": unidade, "trecho": trecho}
    )


def extrair(
    achados: list[Achado], texto: str, valor: Decimal | None = Decimal(1_000_000)
) -> dict[str, Any]:
    """Como a produção, sem a IA: ancora os achados no texto e junta, no formato gravado."""
    ancorados, _ = ancorar(achados, f"[[pagina 5]]\n{texto}", 5)
    exigencias, _ = juntar(ancorados, valor, [])
    return exigencias.model_dump(mode="json")


def pontos(resultado: Contestaveis) -> dict[str, str]:
    return {p.id: HIPOTESE if p.condicional else FIRME for p in resultado.pontos}


def avaliado(
    catalogo: Catalogo, exigencias: dict[str, Any], edital: DadosEdital = PREFEITURA
) -> dict[str, str]:
    return pontos(avaliar(exigencias, edital, catalogo, HOJE))


def resumo(catalogo: Catalogo, exigencias: dict[str, Any], edital: DadosEdital, id_: str) -> str:
    [ponto] = [p for p in avaliar(exigencias, edital, catalogo, HOJE).pontos if p.id == id_]
    return ponto.resumo


# --------------------------------------------------------------------------------------------
# 1. Teto de capital e patrimônio líquido: tolerância de arredondamento
# --------------------------------------------------------------------------------------------

BITURUNA = pncp("MUNICIPIO DE BITURUNA", "445737.47")


def pl(numero: str, trecho: str) -> dict[str, Any]:
    return {"patrimonio_liquido_minimo": {"numero": numero, "trecho": trecho, "pagina": 1}}


def test_bituruna_pl_de_10_por_cento_arredondado_no_centavo_nao_e_ponto(
    catalogo: Catalogo,
) -> None:
    """R$ 44.573,75 sobre R$ 445.737,47: 10% dá R$ 44.573,747, e o edital arredonda para cima.
    Era o único "Vale impugnar" da produção, com minuta pedindo "a redução ao limite legal"."""
    exigencias = pl("44573.75", "Patrimônio líquido mínimo: R$ 44.573,75;")

    assert CP not in avaliado(catalogo, exigencias, BITURUNA)


@pytest.mark.parametrize(
    ("numero", "dispara"),
    [
        ("44574.74", False),  # menos de R$ 1,00 acima do teto
        ("44574.74", False),  # menos de R$ 1,00 acima do teto
        ("44575.00", True),  # R$ 1,25 acima
        ("44790.00", True),  # 10,05%: R$ 216 acima não é arredondamento
        ("89147.49", True),  # 20%
    ],
)
def test_tolerancia_do_teto_e_de_um_real(catalogo: Catalogo, numero: str, dispara: bool) -> None:
    exigencias = pl(numero, "Patrimônio líquido mínimo de R$ 0,00")

    assert (CP in avaliado(catalogo, exigencias, BITURUNA)) is dispara


def test_percentual_escrito_no_edital_nao_tem_tolerancia(catalogo: Catalogo) -> None:
    # 10,04% escrito no edital é o que ele exige: não há arredondamento a perdoar.
    trecho = "patrimônio líquido mínimo de 10,04% do valor estimado da contratação"
    exigencias = {
        "patrimonio_liquido_minimo": {
            "numero": None,
            "percentual": "10.04",
            "trecho": trecho,
            "pagina": 7,
        }
    }

    assert avaliado(catalogo, exigencias) == {CP: FIRME}


# --------------------------------------------------------------------------------------------
# 2. Consórcio vedado: o trecho precisa vedar o consórcio, e o edital não pode admiti-lo
# --------------------------------------------------------------------------------------------

OE306_12_2_E = "que estejam constituídas sob a forma de consórcio."
OE269_12_1_1 = "A participação nesta Licitação se dará isoladamente ou sob o regime de consórcio."


def test_oe_269_subcontratacao_nao_permitida_nao_e_consorcio_vedado(catalogo: Catalogo) -> None:
    """OE-269/26, p. 63 (minuta do contrato): o trecho gravado em `consorcio` fala de
    subcontratação. O edital admite consórcio (12.1.1), e a tela dizia "Consórcio vedado"."""
    exigencias = {"consorcio": cat("vedado", "A subcontratação não é permitida.", 63)}

    assert avaliado(catalogo, exigencias, SANEPAR) == {}


def test_oe_306_item_da_lista_de_impedidos_continua_sendo_ponto(catalogo: Catalogo) -> None:
    exigencias = {"consorcio": cat("vedado", OE306_12_2_E)}

    assert avaliado(catalogo, exigencias, SANEPAR) == {CV: FIRME}


@pytest.mark.parametrize(
    "outro_item",
    [
        # Regra de habilitação para consorciadas: só existe porque o consórcio é admitido.
        {"documentos": [cat("balanco_patrimonial", "Cada consorciada deverá apresentar balanço.")]},
        {"me_epp": cat("ampla", OE269_12_1_1)},
        {
            "soma_em_consorcio": [
                cat(
                    "patrimonio_liquido_minimo",
                    "No caso de consórcio, o patrimônio líquido será a soma dos das consorciadas.",
                )
            ]
        },
    ],
)
def test_vedacao_nao_dispara_se_outro_item_extraido_admite_consorcio(
    catalogo: Catalogo, outro_item: dict[str, Any]
) -> None:
    exigencias = {"consorcio": cat("vedado", OE306_12_2_E), **outro_item}

    assert CV not in avaliado(catalogo, exigencias, SANEPAR)


def test_outro_item_que_repete_a_vedacao_nao_conta_como_admissao(catalogo: Catalogo) -> None:
    repete = "Não será admitida a participação de empresas consorciadas."
    exigencias = {
        "consorcio": cat("vedado", OE306_12_2_E),
        "documentos": [cat("outro", repete)],
    }

    assert avaliado(catalogo, exigencias, SANEPAR) == {CV: FIRME}


# --------------------------------------------------------------------------------------------
# 3. Justificativa da vedação, no trecho ou logo depois dele
# --------------------------------------------------------------------------------------------

PAINS_5A1 = (
    "5-A.1. Não será admitida a participação de empresas reunidas em consórcio, pelas seguintes"
    " razões: I – o objeto, embora integrado, tem porte (R$ 10.575.882,81) compatível com a"
    " capacidade individual de empresas do setor de saneamento e obras hidráulicas, como"
    " demonstram as parcelas de maior relevância fixadas no item 11.2 do Termo de Referência"
    " (rede de distribuição, barragem de nível e casa de química), cujos quantitativos mínimos"
    " foram limitados a 50% dos previstos; II – no regime de contratação integrada a contratada"
    " responde de forma unitária pela concepção dos projetos básico e executivo."
)
PAINS_TRECHO_GRAVADO = "Não será admitida a participação de empresas reunidas em consórcio"
PAINS_6_1_1 = (
    "vedada a participação de empresas reunidas em consórcio, pelas razões expostas no item 5-A"
    " do Estudo Técnico Preliminar"
)
CESAMA_2_5 = (
    "2.5 Considerando que é ato discricionário da Administração diante da avaliação de"
    " conveniência e oportunidade no caso concreto; e considerando que existem no mercado"
    " diversas empresas com potencial técnico, profissional e operacional, suficiente para"
    " atender satisfatoriamente às exigências previstas neste Termo de Referência, entende-se"
    " que é conveniente a vedação de participação de empresas em “consórcio” neste certame."
)
CESAMA_TRECHO_GRAVADO = (
    "entende-se que é conveniente a vedação de participação de empresas em “consórcio” neste"
    " certame."
)
COHAB_TRECHO_GRAVADO = (
    "Não poderão participar desta licitação Consórcio de empresa, qualquer que seja sua forma"
    " de constituição, já que se contrapõe ao objetivo da licitação."
)


@pytest.mark.parametrize("trecho", [PAINS_6_1_1, CESAMA_TRECHO_GRAVADO, COHAB_TRECHO_GRAVADO])
def test_justificativa_no_proprio_trecho_afasta_o_pedido(catalogo: Catalogo, trecho: str) -> None:
    assert CV not in avaliado(catalogo, {"consorcio": cat("vedado", trecho)})


def test_pains_a_extracao_leva_o_trecho_ate_a_justificativa_que_vem_depois(
    catalogo: Catalogo,
) -> None:
    """O modelo citou só até "consórcio"; o edital continua ", pelas seguintes razões: I – ...".
    Na extração, o trecho gravado passa a ir até o fim da frase, e a regra vê a justificativa."""
    exigencias = extrair([ach("consorcio", "vedado", None, "", PAINS_TRECHO_GRAVADO)], PAINS_5A1)

    trecho = exigencias["consorcio"]["trecho"]
    assert trecho.startswith("Não será admitida a participação de empresas reunidas em consórcio")
    assert "pelas seguintes razões: I – o objeto" in trecho
    assert exigencias["consorcio"]["valor"] == "vedado"
    assert CV not in avaliado(catalogo, exigencias)


def test_cesama_a_extracao_leva_o_trecho_ao_considerando_que_vem_antes(
    catalogo: Catalogo,
) -> None:
    exigencias = extrair([ach("consorcio", "vedado", None, "", CESAMA_TRECHO_GRAVADO)], CESAMA_2_5)

    assert (
        "considerando que existem no mercado diversas empresas"
        in (exigencias["consorcio"]["trecho"])
    )
    assert CV not in avaliado(catalogo, exigencias)


def test_vedacao_sem_justificativa_na_frase_fica_com_o_trecho_citado(catalogo: Catalogo) -> None:
    texto = (
        "12.2. Não poderão participar da presente Licitação empresas: d) com registro no"
        " Cadastro Nacional de Condenações Cíveis por Ato de Improbidade Administrativa; e) que"
        " estejam constituídas sob a forma de consórcio. 12.3. Considerando o disposto no RILC,"
        " a participação implica aceitação do Edital."
    )

    exigencias = extrair([ach("consorcio", "vedado", None, "", OE306_12_2_E)], texto)

    assert exigencias["consorcio"]["trecho"] == OE306_12_2_E
    assert avaliado(catalogo, exigencias, SANEPAR) == {CV: FIRME}


def test_pains_trecho_cortado_ja_gravado_ainda_dispara_ate_a_reanalise(
    catalogo: Catalogo,
) -> None:
    # A regra só tem o trecho: sem o resto da frase, não há como ver a justificativa. O ponto
    # some quando a reanálise regravar o trecho inteiro (teste acima).
    exigencias = {"consorcio": cat("vedado", PAINS_TRECHO_GRAVADO, 39)}

    assert avaliado(catalogo, exigencias) == {CV: FIRME}


# São Simão 000087/2026, item 2.10 ("não será permitida a participação do licitante: ...
# 2.10.4. reunido em consórcio, salvo se autorizado no quadro constante do preâmbulo deste
# edital."), p. 3. O trecho é o gravado em produção. O quadro do preâmbulo sai do PDF como
# "Sim X Não": a vedação depende dele e o título não pode afirmá-la.
SAO_SIMAO_2_10_4 = (
    "reunido em consórcio, salvo se autorizado no quadro constante do preâmbulo deste edital."
)


@pytest.mark.parametrize(
    "trecho",
    [
        SAO_SIMAO_2_10_4,
        "É vedada a participação de empresas reunidas em consórcio, salvo se autorizado no"
        " quadro constante do preâmbulo.",
        "Não será admitida a participação de consórcio, exceto quando expressamente previsto"
        " no Termo de Referência.",
        "Fica vedada a participação de empresas em consórcio, salvo autorização expressa da"
        " autoridade competente.",
        "Não poderão participar empresas reunidas em consórcio, a menos que o anexo I o admita.",
        "É vedada a participação de empresas reunidas em consórcio, salvo disposição em"
        " contrário no preâmbulo.",
        "Salvo se autorizado no quadro do preâmbulo, é vedada a participação de consórcio.",
        "É vedada a participação de empresas em consórcio, salvo no caso de o quadro do"
        " preâmbulo autorizar.",
        "2.10. Não será permitida a participação do licitante: 2.10.3. entidades do terceiro"
        " setor; 2.10.4. reunido em consórcio, salvo se autorizado no quadro constante do"
        " preâmbulo deste edital.",
    ],
)
def test_vedacao_com_ressalva_condicional_vira_hipotese(catalogo: Catalogo, trecho: str) -> None:
    exigencias = {"consorcio": cat("vedado", trecho, 3)}

    for edital in (pncp("MUNICIPIO DE SAO SIMAO"), SANEPAR):
        assert avaliado(catalogo, exigencias, edital) == {CV: HIPOTESE}


def test_sao_simao_titulo_e_texto_nao_afirmam_a_vedacao(catalogo: Catalogo) -> None:
    exigencias = {"consorcio": cat("vedado", SAO_SIMAO_2_10_4, 3)}
    resultado = avaliar(exigencias, pncp("MUNICIPIO DE SAO SIMAO"), catalogo, HOJE)

    [ponto] = resultado.pontos
    assert ponto.condicional
    assert ponto.forca == "fraca"
    assert ponto.fundamentos == []
    assert "vedado" not in ponto.titulo.lower()
    assert "conferir" in ponto.titulo.lower()
    assert "veda a participação" not in ponto.argumento
    assert "ressalva" in ponto.argumento
    assert ponto.evidencias[0].trecho == SAO_SIMAO_2_10_4


@pytest.mark.parametrize(
    "trecho",
    [
        OE306_12_2_E,
        # "Salvo" sem condição ("salvo o disposto") não é ressalva da vedação do consórcio.
        "É vedada a participação de empresas reunidas em consórcio, salvo o disposto no art. 14.",
        "Não será admitida a participação de empresas reunidas em consórcio.",
        # Revisão adversária de 30/11/2026 (I1): a ressalva é de outro item da lista.
        "Não poderão participar: a) empresas reunidas em consórcio; b) empresas estrangeiras,"
        " salvo se autorizadas a funcionar no País.",
        "Não será permitida a participação de empresas reunidas em consórcio. A subcontratação"
        " é vedada, exceto quando autorizada pela fiscalização.",
        "Não será permitida a participação de empresa: em recuperação judicial, salvo se"
        " apresentar plano homologado; reunida em consórcio.",
        "Não será permitida a participação de empresas reunidas em consórcio. Não se admite a"
        " participação de empresa em recuperação judicial, salvo mediante apresentação de plano"
        " de recuperação homologado.",
        "É vedada a participação de empresas reunidas em consórcio, de pessoas físicas e de"
        " empresas suspensas, a menos que reabilitadas.",
    ],
)
def test_vedacao_sem_ressalva_continua_firme(catalogo: Catalogo, trecho: str) -> None:
    assert avaliado(catalogo, {"consorcio": cat("vedado", trecho)}, SANEPAR) == {CV: FIRME}


# --------------------------------------------------------------------------------------------
# 4. Contagem de atestados não é quantidade de serviço
# --------------------------------------------------------------------------------------------

LOUVEIRA = (
    "A licitante deverá apresentar, para fins de qualificação técnica, no mínimo 01 (um)"
    " Atestado de Capacidade Técnica, emitido por pessoa jurídica de direito público ou privado,"
    " que comprove o fornecimento satisfatório de materiais compatíveis em características,"
)
BOA_ESPERANCA = (
    "Comprovação de aptidão para desempenho de atividade pertinente e compatível em"
    " características, com o objeto da licitação, que deverá ser apresentada através de no"
    " mínimo 01 (uma) certidão ou atestado fornecido por pessoa jurídica de direito público ou"
    " privado"
)


@pytest.mark.parametrize("trecho", [LOUVEIRA, BOA_ESPERANCA])
def test_no_minimo_um_atestado_nao_entra_na_hipotese_dos_50(
    catalogo: Catalogo, trecho: str
) -> None:
    assert avaliado(catalogo, {"atestados": [at(trecho, "1.0", "un")]}) == {}


def test_quantidade_em_unidades_de_servico_continua_na_hipotese(catalogo: Catalogo) -> None:
    # Bituruna, quadro da parcela de maior relevância (p. 13).
    trecho = (
        "Execução de poços de visita em rede coletora de esgoto ou saneamento, equivalentes ou"
        " superiores. 34 unidades"
    )

    assert avaliado(catalogo, {"atestados": [at(trecho, "34.0", "un")]}) == {A50: HIPOTESE}


# --------------------------------------------------------------------------------------------
# 5. Especificação de produto não é atestado
# --------------------------------------------------------------------------------------------

TURVO_FITA = "FITA NUMERADA DE 50 A 400 METROS"
# Termo de referência de fornecimento (p. 22-23): a ficha do dosador, 2.148 caracteres antes da
# fita, casava com "capacidade operacional" na guarda de habilitação técnica.
TURVO_FICHAS = (
    "CAPACIDADE OPERACIONAL: DOSADOR COM CARGA MÁXIMA DE 6 KG DE 10,00 UN 8.179,00 81.790,00"
    " TABLETES DE CLORO OU CLORO + FLÚOR; 29 Kit Chave Boia Sem Fio 10km Características"
    " Técnicas Módulo Emissor Tensão de alimentação: 110VCA, 220VCA, 24VCC e 12VCC Peso: 229g"
    " Comprimento: 102mm Largura: 102mm • Suporte metálico resistente e prático com pintura"
    " eletrostática; • Carretel em abs, leve e fácil de limpar; • Sonda em de aço cromado com"
    " 11 milímetros de diâmetro; • Painel eletrônico com chave liga/desliga/teste, sinal sonoro,"
    " 1,00 UN 1.460,00 1.460,00 luminoso, Ajuste de sensibilidade ESPECIFICAÇÕES TÉCNICAS: "
)
# Para a janela da guarda não esbarrar no começo do pedaço (aí ela não decide).
EXECUCAO_ANTES = "A contratada deverá manter o canteiro limpo e sinalizado durante a obra. " * 50


def test_turvo_faixa_de_especificacao_de_produto_nao_entra_na_hipotese(
    catalogo: Catalogo,
) -> None:
    # Como estava gravado: 50 m viraram 0,05 km, e a tela mostrava "0,05 km".
    exigencias = {"atestados": [at(TURVO_FITA, "0.0500", "km", 23)]}

    assert avaliado(catalogo, exigencias, pncp("MUNICIPIO DE TURVO", "1326824.88")) == {}


def test_turvo_ficha_de_produto_nao_vale_como_habilitacao_tecnica_na_extracao() -> None:
    texto = EXECUCAO_ANTES + TURVO_FICHAS + TURVO_FITA + " MARCAÇÃO A CADA 0,5M"

    exigencias = extrair([ach("atestado_tecnico", TURVO_FITA, 50, "m", TURVO_FITA)], texto)

    [atestado] = exigencias["atestados"]
    assert atestado["quantidade"] is None and atestado["quantidade_sem_lastro"] is True


@pytest.mark.parametrize(
    "titulo",
    [
        "Atestado de capacidade técnica-operacional, fornecido por pessoa jurídica: ",
        "Capacidade operacional da licitante, comprovada pela execução de: ",
        "Capacidade operacional: comprovação de que a licitante executou: ",
    ],
)
def test_capacidade_operacional_de_quem_licita_continua_valendo_na_extracao(titulo: str) -> None:
    bullet = "Execução de no mínimo 1.200 m de rede de distribuição de água."

    exigencias = extrair(
        [ach("atestado_tecnico", "rede", 1200, "m", bullet)], EXECUCAO_ANTES + titulo + bullet
    )

    [atestado] = exigencias["atestados"]
    assert Decimal(atestado["quantidade"]) == Decimal("1.2")
    assert atestado["quantidade_sem_lastro"] is False


# --------------------------------------------------------------------------------------------
# 6. O trecho já responde (até 50%); capacidade não é quantidade de parcela
# --------------------------------------------------------------------------------------------

SAO_SIMAO_088 = (
    "experiência mínima correspondente a 50% (cinquenta por cento) do quantitativo estimado para"
    " a contratação, equivalente a 16 (dezesseis) diárias de serviços, admitido o somatório de"
    " atestados compatíveis para atendimento do quantitativo exigido."
)
# NOVACAP, quadro da p. 13: serviço, quantidade do orçamento e quantidade exigida.
NOVACAP = [
    at(
        "Execução de Bueiro Simples Celular de Concreto (BSCC) - Com seção maior ou igual à 2,20"
        " m x 2,20 m (Galeria) 1.848,00 m 924,00 m",
        "0.9240",
        "km",
    ),
    at(
        "Execução de base e sub base para pavimentação de brita graduada simples 5.512,56 m³"
        " 2.756,28 m³",
        "2756.28",
        "m3",
    ),
    at("Execução de Lagoa de Detenção 11.568,16 m³ 5.784,08 m³", "5784.08", "m3"),
    # 26 de 51 m: 50,98%, a metade arredondada para cima.
    at(
        "Execução de Bueiro metálico sem interrupção de tráfego ( Tunnel Liner) com Diâmetro"
        " igual ou superior a 3,0 metros. 51,00 m 26,00 m",
        "0.0260",
        "km",
    ),
    at("Concreto Asfáltico - Pavimentação em CBUQ 2.205,02 T 1.102,51 T", "1102.51", "t"),
]
# FDE, quadro "QTDE ORÇADA / 50%" (p. 39). O modelo leu "M3" como metro: gravou km.
FDE = [
    at(
        "MURO EM GABIAO COM TELA GALVANIZADA M3 414,4 207,2 11% conforme art. 67, §1º, da Lei nº"
        " 14.133/2021",
        "0.2072",
        "km",
        39,
    ),
    at(
        "ACO CA-50 / CA-60 KG 19936 9968,0 9% conforme art. 67, §1º, da Lei nº 14.133/2021",
        "9968.0",
        "kg",
        39,
    ),
    at(
        "TUBULÕES CONCRETO DOSADO PARA BASE E FUSTE M3 278,65 139,3 6% conforme art. 67, §1º, da"
        " Lei nº 14.133/2021",
        "0.1393",
        "km",
        39,
    ),
]


def test_sao_simao_trecho_que_diz_50_por_cento_do_quantitativo_nao_e_hipotese(
    catalogo: Catalogo,
) -> None:
    exigencias = {"atestados": [at(SAO_SIMAO_088, "16.0", "diarias", 19)]}

    assert avaliado(catalogo, exigencias) == {}


def test_trecho_que_diz_60_por_cento_do_quantitativo_continua_hipotese(
    catalogo: Catalogo,
) -> None:
    trecho = SAO_SIMAO_088.replace("50% (cinquenta por cento)", "60% (sessenta por cento)")

    assert avaliado(catalogo, {"atestados": [at(trecho, "16.0", "diarias")]}) == {A50: HIPOTESE}


def test_novacap_total_e_exigido_no_trecho_em_50_por_cento_nao_e_hipotese(
    catalogo: Catalogo,
) -> None:
    edital = pncp("CIA URBANIZADORA DA NOVA CAPITAL DO BRASIL - NOVACAP", "39091559.36")

    assert avaliado(catalogo, {"atestados": NOVACAP}, edital) == {}


def test_fde_quadro_com_a_unidade_em_outra_coluna_nao_e_hipotese(catalogo: Catalogo) -> None:
    edital = pncp("FUNDACAO PARA O DESENVOLVIMENTO DA EDUCACAO", "3524101.81")

    assert avaliado(catalogo, {"atestados": FDE}, edital) == {}


@pytest.mark.parametrize(
    ("trecho", "quantidade", "unidade"),
    [
        # Exigido acima da metade do total escrito ao lado: a dúvida continua.
        ("Execução de Lagoa de Detenção 11.568,16 m³ 9.000,00 m³", "9000.00", "m3"),
        # O número anterior é o diâmetro, não o total da parcela.
        ("Assentamento de tubulação DN 400 200 m", "0.2000", "km"),
        ("Rede com diâmetro 2.000 mm, mínimo de 500 m", "0.5000", "km"),
    ],
)
def test_numero_ao_lado_que_nao_e_o_total_nao_afasta_a_hipotese(
    catalogo: Catalogo, trecho: str, quantidade: str, unidade: str
) -> None:
    assert avaliado(catalogo, {"atestados": [at(trecho, quantidade, unidade)]}) == {A50: HIPOTESE}


OE211 = (
    "• Execução ou ampliação de uma Estação de Tratamento de Água, Estação de Tratamento de"
    " Água Industrial, Estação de Tratamento de Esgoto ou Estação de Tratamento de Efluente"
    " Industrial, em concreto armado, com capacidade de tratamento igual ou superior a 300 L/"
)
OE263_REDE = (
    "Assentamento de no mínimo 3.000 m de tubulação para Sistema de Abastecimento de Água ou"
    " Sistema de Esgotamento Sanitário, com diâmetro igual ou superior a 250 mm"
)
OE263_ELEVATORIA = (
    "Execução de elevatória para Sistema de Abastecimento de Água ou Sistema de Esgotamento"
    " Sanitário, com potência unitária igual ou superior a 20 CV"
)


def test_oe_211_capacidade_de_tratamento_em_litros_por_segundo_nao_e_parcela(
    catalogo: Catalogo,
) -> None:
    assert avaliado(catalogo, {"atestados": [at(OE211, "300.0", "l/s")]}, SANEPAR) == {}


def test_oe_263_so_a_extensao_de_rede_entra_na_hipotese(catalogo: Catalogo) -> None:
    exigencias = {
        "atestados": [at(OE263_REDE, "3.0000", "km", 12), at(OE263_ELEVATORIA, "20.0", "cv", 12)]
    }

    resultado = avaliar(exigencias, SANEPAR, catalogo, HOJE)

    [ponto] = resultado.pontos
    assert (ponto.id, ponto.condicional) == (A50, True)
    assert "(3.000 m)" in ponto.resumo and "cv" not in ponto.resumo
    assert [e.trecho for e in ponto.evidencias] == [OE263_REDE]


def test_capacidade_dita_por_extenso_com_unidade_de_volume_nao_e_parcela(
    catalogo: Catalogo,
) -> None:
    # OE-269/26, Quadro A.
    trecho = (
        "Execução de reservatório em concreto armado ou protendido para Sistema de Abastecimento"
        " de Água, com capacidade igual ou superior a 2.000 m3"
    )

    assert avaliado(catalogo, {"atestados": [at(trecho, "2000", "m3")]}, SANEPAR) == {}


def test_quantidade_de_rede_depois_do_diametro_continua_na_hipotese(catalogo: Catalogo) -> None:
    # São Simão 000087: "DN 200 mm, em quantitativo mínimo de 114,70 m" é extensão de rede.
    trecho = (
        "Para fins de qualificação técnico-operacional, deverá ser comprovada a execução de rede"
        " coletora de esgoto com tubulação de diâmetro nominal igual ou superior a DN 200 mm, em"
        " quantitativo mínimo de 114,70 m (cento e quatorze metros e setenta centímetros)."
    )
    # O mesmo quadro no edital (p. 21) e no termo de referência (p. 47): uma evidência só.
    exigencias = {"atestados": [at(trecho, "0.1147", "km", 21), at(trecho, "0.1147", "km", 47)]}

    resultado = avaliar(exigencias, PREFEITURA, catalogo, HOJE)

    [ponto] = resultado.pontos
    assert "(114,70 m)" in ponto.resumo
    assert [e.pagina for e in ponto.evidencias] == [21]


# --------------------------------------------------------------------------------------------
# 7. Unidade exibida: a do edital, nunca a convertida
# --------------------------------------------------------------------------------------------

OE306_QUADRO_A = (
    "Execução de no mínimo 4.500.000 m de pesquisa e detecção de vazamentos em redes de"
    " distribuição de água."
)
BITURUNA_REDE = (
    "Execução/assentamento de rede coletora de esgoto sanitário DN 150 ou superior. 1.202,50 m"
)


@pytest.mark.parametrize(
    ("trecho", "quantidade", "unidade", "exibido", "convertido"),
    [
        (OE306_QUADRO_A, "4500.0000", "km", "(4.500.000 m)", "4.500 km"),
        (BITURUNA_REDE, "1.2025", "km", "(1.202,50 m)", "1,2025 km"),
        # Pains: altura da barragem não é quilômetro.
        (
            "Construção de barragem de nível: mínimo de 2,90 m de altura;",
            "0.0029",
            "km",
            "(2,90 m)",
            "0,0029 km",
        ),
        # Escrito em km no edital: fica em km.
        ("Atestado de execução de no mínimo 12 km de rede.", "12", "km", "(12 km)", "12.000 m"),
        # Unidade que a extração não converte: como estava.
        (
            "Construção de Casa de Química: mínimo de 92,00 m² de área",
            "92.0",
            "m2",
            "(92 m2)",
            "km",
        ),
    ],
)
def test_resumo_mostra_a_quantidade_na_unidade_do_edital(
    catalogo: Catalogo, trecho: str, quantidade: str, unidade: str, exibido: str, convertido: str
) -> None:
    texto = resumo(catalogo, {"atestados": [at(trecho, quantidade, unidade)]}, PREFEITURA, A50)

    assert exibido in texto and convertido not in texto


def test_m3_gravado_como_km_sai_sem_unidade_inventada(catalogo: Catalogo) -> None:
    # Quadro da FDE com exigência acima da metade (para o ponto existir): "M3" virou km na
    # extração. O número sai como está no trecho, sem "km".
    trecho = "MURO EM GABIAO COM TELA GALVANIZADA M3 414,4 300,0 11%"

    texto = resumo(catalogo, {"atestados": [at(trecho, "0.3000", "km")]}, PREFEITURA, A50)

    assert "(300,0)" in texto and "km" not in texto


def test_notas_da_minuta_trazem_a_unidade_do_edital(catalogo: Catalogo) -> None:
    exigencias = {
        "consorcio": cat("vedado", OE306_12_2_E),
        "atestados": [at(OE306_QUADRO_A, "4500.0000", "km", 12)],
    }
    resultado = avaliar(exigencias, SANEPAR, catalogo, HOJE)

    minuta = gerar_minuta(
        resultado,
        DadosMinuta(orgao_nome="SANEPAR", identificacao="OE-306/26", objeto="obj", link=None),
        catalogo,
        HOJE,
    )

    assert minuta is not None
    notas = minuta.split(CORTE)[1]
    assert "4.500.000 m" in notas and "4.500 km" not in minuta


# --------------------------------------------------------------------------------------------
# 9. Regime: NOVACAP, companhias de habitação e serviços municipais de água e esgoto
# --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("orgao", "esperado"),
    [
        # Empresa pública do Distrito Federal (Lei 5.861/1972).
        ("CIA URBANIZADORA DA NOVA CAPITAL DO BRASIL - NOVACAP", "lei_13303"),
        ("Companhia Urbanizadora da Nova Capital do Brasil", "lei_13303"),
        # "Sociedade de economia mista municipal" (preâmbulo do edital 030/2026).
        ("Companhia de Habitação da Baixada Santista/SP", "lei_13303"),
        ("COHAB SANTISTA", "lei_13303"),
        ("Companhia Metropolitana de Habitação de São Paulo", "lei_13303"),
        # Autarquias municipais.
        ("SERVICO DE AGUA E ESGOTO DE PIRASSUNUNGA", "lei_14133"),
        ("SAEP", "lei_14133"),
        ("SAE - Superintendência de Água e Esgoto de Ituiutaba", "lei_14133"),
        ("SAAE de Sorocaba", "lei_14133"),
        ("SERVICO AUTONOMO DE AGUA E ESGOTO", "lei_14133"),
        ("SERVICO MUNICIPAL AUTONOMO DE AGUA E ESGOTO", "lei_14133"),
        # Companhia de saneamento continua estatal, mesmo com "água e esgoto" no nome.
        ("Companhia de Água e Esgoto do Ceará", "lei_13303"),
        ("COMPANHIA DE SANEAMENTO MUNICIPAL - CESAMA", "lei_13303"),
        # Companhia militar não é estatal.
        ("3ª Companhia de Engenharia de Combate Mecanizada", "lei_14133"),
    ],
)
def test_regime_dos_orgaos_que_estavam_sem_regime(
    catalogo: Catalogo, orgao: str, esperado: str
) -> None:
    assert regime_do_edital("pncp", orgao, catalogo) == (esperado, "nome_orgao")


# --------------------------------------------------------------------------------------------
# 10. Índices e patrimônio líquido da Sanepar no esquema novo (dispara depois da reanálise)
# --------------------------------------------------------------------------------------------

OE306_LC = (
    "-LC - Liquidez Corrente = Ativo Circulante sobre Passivo Circulante, igual ou superior a 1,50."
)
OE306_EG = (
    "-EG – Endividamento Geral = (Passivo Circulante + Passivo não Circulante) sobre Ativo Total"
    " igual ou inferior a 0,50."
)
OE306_LG = (
    "-LG - Índice de Liquidez Geral = (Ativo Circulante + Realizável a Longo Prazo) sobre"
    " (Passivo Circulante + Passivo não Circulante), igual ou superior a 1,50."
)
OE306_PL = (
    "22.3.3. Estarão inabilitadas as Proponentes que possuírem Patrimônio Líquido inferior a 20%"
    " (vinte por cento) do valor da sua proposta."
)
# Item 22.3 do edital OE-306/26 (p. 12-13), com a quebra de página no meio dos índices.
OE306_22_3 = (
    f"22.3.2. Índices Financeiros abaixo descritos: {OE306_LC} {OE306_EG}\n[[pagina 6]]\n"
    f"Edital Licitação Eletrônica 306/2026 – Banco do Brasil 1101972 13 {OE306_LG} 22.3.2.1. A"
    " verificação caberá ao Agente de Contratação de Licitação, por meio da análise dos valores"
    " registrados no respectivo Balanço Patrimonial do Proponente, nos termos do item 22.3.1."
    f" {OE306_PL}"
)
OE306_ACHADOS = [
    ach("indice_contabil", "lc", 1.5, ">=", OE306_LC),
    ach("indice_contabil", "eg", 0.5, "<=", OE306_EG),
    ach("indice_contabil", "lg", 1.5, ">=", OE306_LG),
    ach("patrimonio_liquido_minimo", "percentual", 20, "%", OE306_PL),
]


def test_oe_306_indices_e_pl_gravados_pela_reanalise_viram_pontos(catalogo: Catalogo) -> None:
    """As análises de produção são do esquema antigo, sem `indices_contabeis` nem o
    `percentual` do patrimônio líquido: por isso os pontos não aparecem hoje. Aqui a extração
    grava o item 22.3 no esquema novo (o formato de `analise_edital.exigencias`), e as regras
    leem os campos como estão."""
    exigencias = extrair(OE306_ACHADOS, OE306_22_3, None)

    gravado = {
        i["indice"]: (i["operador"], Decimal(i["numero"])) for i in exigencias["indices_contabeis"]
    }
    assert gravado == {
        "lc": (">=", Decimal("1.5")),
        "eg": ("<=", Decimal("0.5")),
        "lg": (">=", Decimal("1.5")),
    }
    do_pl = exigencias["patrimonio_liquido_minimo"]
    assert Decimal(do_pl["percentual"]) == 20 and do_pl["base_percentual"] == "proposta"
    assert do_pl["numero"] is None  # a Sanepar não publica o valor estimado

    resultado = avaliar(exigencias, SANEPAR, catalogo, HOJE)

    assert pontos(resultado) == {IC: FIRME, CP: HIPOTESE}
    indices = next(p for p in resultado.pontos if p.id == IC)
    assert indices.tipo_pedido == "esclarecimento"
    for esperado in ("LC >= 1,5", "EG <= 0,5", "LG >= 1,5"):
        assert esperado in indices.resumo
    assert sorted(e.pagina for e in indices.evidencias) == [5, 5, 6]
    do_patrimonio = next(p for p in resultado.pontos if p.id == CP)
    assert "20% do valor da proposta" in do_patrimonio.resumo


def test_analise_do_esquema_antigo_nao_tem_o_que_disparar(catalogo: Catalogo) -> None:
    # OE-345/26 como está gravado hoje: índices e PL no mesmo item, em conflito e sem
    # `percentual`. Nada dispara até a reanálise.
    exigencias = {
        "patrimonio_liquido_minimo": {
            "numero": "1094713.536",
            "pagina": 92,
            "trecho": (
                "LC - Liquidez Corrente ≥ 1,00; EG - Endividamento Geral ≤ 1,00; LG - Liquidez"
                " Geral ≥ 1,00. E também atender o Patrimônio Líquido de 20% (vinte por cento)"
                " do valor da proposta."
            ),
            "conflito": True,
            "observacao": "20% do valor estimado tirado do edital",
        }
    }
    edital = DadosEdital("sanepar", "SANEPAR", Decimal("5473567.68"), SESSAO)

    assert avaliado(catalogo, exigencias, edital) == {}
