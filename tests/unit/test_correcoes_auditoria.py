"""Correções da auditoria de 29/11/2026 (editais OE-269/26 e OE-306/26 da Sanepar, públicos).

O erro mais caro é o falso "inapto": descartar um edital que a empresa poderia disputar. Os
trechos abaixo são cópias curtas do texto extraído dos PDFs dos dois editais."""

import json
from decimal import Decimal
from functools import partial
from typing import Any

import pytest

from radar.analise.comparacao import Comparacao, ItemComparacao
from radar.analise.comparacao import comparar as _comparar
from radar.analise.exigencias import (
    Achado,
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    ValorEvidencia,
)
from radar.analise.medicao import TODOS
from radar.analise.normalizacao import AchadoAncorado, ancorar, juntar
from radar.analise.perfil import AtestadoPerfil, Perfil
from radar.analise.provedor import ConfigIA, Pedido, PrecoModelo, Resposta
from radar.analise.trechos import dividir

# Estes testes medem a regra de cada campo; a contenção dos campos sem acerto medido tem
# teste próprio (test_contencao_campos_ia.py).
comparar = partial(_comparar, medidos=TODOS)

MODELO = "amazon.nova-lite-v1:0"
CONFIG = ConfigIA(
    regiao="us-east-2",
    modelo_padrao=MODELO,
    teto_mensal_usd=Decimal("2"),
    max_editais_por_rodada=10,
    caracteres_por_trecho=30000,
    max_trechos=34,
    max_tokens=4096,
    modelos={
        MODELO: PrecoModelo(
            modo_saida="ferramenta",
            entrada_usd_mtok=Decimal("0.06"),
            saida_usd_mtok=Decimal("0.24"),
        )
    },
)


def _achado(
    campo: str, valor: str = "", numero: float | None = None, unidade: str = "", trecho: str = ""
) -> Achado:
    return Achado(campo=campo, valor=valor, numero=numero, unidade=unidade, trecho=trecho)


def _perfil(**mudancas: Any) -> Perfil:
    base: dict[str, Any] = {
        "porte": "demais",
        "capital_social": Decimal("1000000"),
        "patrimonio_liquido": Decimal("1500000"),
        "garantia_maxima_percentual": Decimal("5"),
        "faz_visita_tecnica": True,
        "depende_de_consorcio": False,
        "documentos": [],
    }
    base.update(mudancas)
    return Perfil(**base)


def _item(comparacao: Comparacao, campo: str) -> ItemComparacao:
    [item] = [i for i in comparacao.itens if i.campo == campo]
    return item


class _Provedor:
    """Devolve os achados cujo trecho (sem espaços) cabe no texto pedido."""

    def __init__(self, achados: list[Achado]) -> None:
        self.achados = achados
        self.pedidos: list[Pedido] = []

    def gerar(self, pedido: Pedido) -> Resposta:
        self.pedidos.append(pedido)
        plano = "".join(pedido.texto.split())
        cabem = [
            a.model_dump()
            for a in self.achados
            if "".join(a.trecho.split()) in plano.replace("[[pagina", "\x00")
            or all("".join(parte.split()) in plano for parte in a.trecho.split(" • "))
        ]
        return Resposta(
            texto=json.dumps({"achados": cabem}), tokens_entrada=10, tokens_saida=1, latencia_ms=1
        )


# --- 1) Patrimônio líquido em % da PROPOSTA ------------------------------------------------
# OE-269/26, 22.3.3 (p. 14) e 22.6.3.3 (p. 16); preço máximo de R$ 59.487.404,09 (item 5).
PL_PROPOSTA = (
    "22.3.3. Estarão inabilitadas as Proponentes que possuírem Patrimônio Líquido inferior a"
    " 20% (vinte por \ncento) do valor da sua proposta.  "
)
PL_SOMA = (
    "22.6.3.3. O Patrimônio Líquido exigido no subitem 22.3.3 poderá ser comprovado pelo"
    " somatório do \nPatrimônio Líquido das empresas consorciadas, respeitando-se a proporção"
    " da respectiva participação. "
)
CONSORCIO_PERMITIDO = (
    "12.1.1. A participação nesta Licitação se dará isoladamente ou sob o regime de consórcio. "
)
CONSORCIADA = (
    "12.1.2. Não será permitida a participação em consórcio de empresa que esteja participando"
    " como \nProponente isolada. Não será permitida, ainda, a participação de uma mesma empresa"
    " como \nconsorciada em mais de 1 (um) consórcio.  "
)
VALOR_OE269 = Decimal("59487404.09")
TETO_OE269 = Decimal("11897480.818")


def _pl_da_proposta(texto: str, valor: Decimal | None = VALOR_OE269) -> Exigencias:
    from radar.analise.normalizacao import sinais_do_texto

    pagina = f"[[pagina 14]]\n{texto}"
    achado = _achado(
        "patrimonio_liquido_minimo",
        "percentual",
        20,
        "%",
        "Estarão inabilitadas as Proponentes que possuírem Patrimônio Líquido inferior a 20%"
        " (vinte por cento) do valor da sua proposta.",
    )
    ancorados, descartados = ancorar([achado], pagina, 14)
    assert descartados == 0
    exigencias, _ = juntar(ancorados, valor, sinais_do_texto(pagina, 14))
    return exigencias


def test_pl_em_percentual_da_proposta_guarda_a_base_e_o_teto() -> None:
    exigencias = _pl_da_proposta(PL_PROPOSTA)
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None
    assert pl.base_percentual == "proposta"
    assert pl.percentual == Decimal("20")
    assert pl.numero == TETO_OE269  # 20% do valor estimado: é o teto, não o exigido
    assert "proposta" in pl.observacao and "estimado" not in pl.observacao.split(";")[0]


def test_pl_da_proposta_abaixo_do_teto_e_verificar_nunca_inapto() -> None:
    exigencias = _pl_da_proposta(PL_PROPOSTA)
    comparacao = comparar(exigencias, _perfil(patrimonio_liquido=Decimal("10000000")), False)
    item = _item(comparacao, "patrimonio_liquido_minimo")
    assert item.situacao == "verificar"
    assert comparacao.veredito == "verificar"
    # A faixa: o teto (proposta igual ao estimado) e a referência no corte provável (75%).
    assert "R$ 11.897.480,82" in item.exigido
    assert "R$ 8.923.110,61" in item.exigido
    # O perfil cobre proposta de até PL / 20% = R$ 50 milhões.
    assert "R$ 50.000.000,00" in item.motivo


def test_pl_da_proposta_muito_abaixo_continua_verificar() -> None:
    exigencias = _pl_da_proposta(PL_PROPOSTA)
    comparacao = comparar(exigencias, _perfil(patrimonio_liquido=Decimal("1500000")), False)
    item = _item(comparacao, "patrimonio_liquido_minimo")
    assert item.situacao == "verificar"
    assert "corte provável" in item.motivo
    assert comparacao.veredito != "inapto"


def test_pl_da_proposta_acima_do_teto_atende() -> None:
    exigencias = _pl_da_proposta(PL_PROPOSTA)
    comparacao = comparar(exigencias, _perfil(patrimonio_liquido=Decimal("12000000")), False)
    assert _item(comparacao, "patrimonio_liquido_minimo").situacao == "atende"


def test_pl_da_proposta_sem_valor_estimado_e_verificar() -> None:
    exigencias = _pl_da_proposta(PL_PROPOSTA, valor=None)
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None and pl.numero is None and pl.base_percentual == "proposta"
    comparacao = comparar(exigencias, _perfil(), False)
    assert _item(comparacao, "patrimonio_liquido_minimo").situacao == "verificar"


def test_pl_somavel_com_consorcio_permitido_e_possivel_via_consorcio() -> None:
    exigencias = _pl_da_proposta(f"{CONSORCIO_PERMITIDO}\n{PL_PROPOSTA}\n{PL_SOMA}")
    assert exigencias.consorcio is not None and exigencias.consorcio.valor == "permitido"
    assert [s.valor for s in exigencias.soma_em_consorcio] == ["patrimonio_liquido_minimo"]
    assert exigencias.soma_em_consorcio[0].trecho.startswith("O Patrimônio Líquido exigido")
    comparacao = comparar(exigencias, _perfil(patrimonio_liquido=Decimal("1500000")), False)
    item = _item(comparacao, "patrimonio_liquido_minimo")
    assert item.situacao == "verificar"
    assert "possível via consórcio" in item.motivo


def test_pl_em_reais_abaixo_com_soma_em_consorcio_nao_e_inapto() -> None:
    evidencia = CategoriaEvidencia(valor="patrimonio_liquido_minimo", trecho="soma", pagina=16)
    exigencias = Exigencias(
        patrimonio_liquido_minimo=ValorEvidencia(numero=Decimal("2000000"), trecho="t", pagina=3),
        consorcio=CategoriaEvidencia(valor="permitido", trecho="c", pagina=5),
        soma_em_consorcio=[evidencia],
    )
    comparacao = comparar(exigencias, _perfil(), False)
    item = _item(comparacao, "patrimonio_liquido_minimo")
    assert item.situacao == "verificar"
    assert "possível via consórcio" in item.motivo
    assert comparacao.veredito == "verificar"


def test_pl_em_reais_abaixo_com_consorcio_vedado_continua_inapto() -> None:
    # A cláusula de soma é texto padrão: com o consórcio vedado sem dúvida, ela não vale.
    evidencia = CategoriaEvidencia(valor="patrimonio_liquido_minimo", trecho="soma", pagina=16)
    exigencias = Exigencias(
        patrimonio_liquido_minimo=ValorEvidencia(numero=Decimal("2000000"), trecho="t", pagina=3),
        consorcio=CategoriaEvidencia(valor="vedado", trecho="c", pagina=5),
        soma_em_consorcio=[evidencia],
    )
    comparacao = comparar(exigencias, _perfil(), False)
    assert _item(comparacao, "patrimonio_liquido_minimo").situacao == "nao_atende"


def test_pl_em_percentual_do_estimado_continua_como_era() -> None:
    texto = "[[pagina 9]]\nPatrimônio líquido mínimo de 10% (dez por cento) do valor estimado."
    achado = _achado(
        "patrimonio_liquido_minimo",
        "percentual",
        10,
        "%",
        "Patrimônio líquido mínimo de 10% (dez por cento) do valor estimado.",
    )
    ancorados, _ = ancorar([achado], texto, 9)
    exigencias, _ = juntar(ancorados, Decimal("30000000"))
    pl = exigencias.patrimonio_liquido_minimo
    assert pl is not None and pl.base_percentual == "" and pl.numero == Decimal("3000000")
    comparacao = comparar(exigencias, _perfil(), False)
    assert _item(comparacao, "patrimonio_liquido_minimo").situacao == "nao_atende"


# --- 2) Regra de consorciada não é vedação de consórcio -----------------------------------
def test_regra_para_consorciada_nao_vira_consorcio_vedado() -> None:
    texto = f"[[pagina 6]]\n{CONSORCIADA}"
    citado = (
        "Não será permitida a participação em consórcio de empresa que esteja participando"
        " como Proponente isolada."
    )
    assert ancorar([_achado("consorcio", "vedado", trecho=citado)], texto, 6) == ([], 1)


def test_segunda_frase_da_regra_de_consorciada_tambem_nao() -> None:
    texto = f"[[pagina 6]]\n{CONSORCIADA}"
    citado = (
        "Não será permitida, ainda, a participação de uma mesma empresa como consorciada em"
        " mais de 1 (um) consórcio."
    )
    assert ancorar([_achado("consorcio", "vedado", trecho=citado)], texto, 6) == ([], 1)


def test_oe269_so_com_a_regra_de_consorciada_nao_da_inapto() -> None:
    # O modelo erra o 12.1.2 e não devolve o 12.1.1: a permissão sai do texto, por código.
    from radar.analise.extrator import extrair_exigencias

    paginas = [f"12. CONDIÇÕES DE PARTICIPAÇÃO\n{CONSORCIO_PERMITIDO}", CONSORCIADA]
    citado = (
        "Não será permitida a participação em consórcio de empresa que esteja participando"
        " como Proponente isolada."
    )
    provedor = _Provedor([_achado("consorcio", "vedado", trecho=citado)])
    extracao = extrair_exigencias(paginas, provedor, MODELO, CONFIG, None)
    consorcio = extracao.exigencias.consorcio
    assert consorcio is not None
    assert (consorcio.valor, consorcio.pagina, consorcio.conflito) == ("permitido", 1, False)
    assert consorcio.trecho == CONSORCIO_PERMITIDO.strip().removeprefix("12.1.1. ")
    comparacao = comparar(extracao.exigencias, _perfil(depende_de_consorcio=True), False)
    assert _item(comparacao, "consorcio").situacao == "atende"


@pytest.mark.parametrize(
    "vedacao",
    [
        "É vedada a participação de empresas reunidas em consórcio nesta licitação.",
        "Não será admitida a participação de consórcios nesta licitação.",
        "Não será admitida a participação de consórcio.",
        "e) que estejam constituídas sob a forma de consórcio.",
    ],
)
def test_vedacao_do_consorcio_em_si_continua_inapto_para_quem_depende(vedacao: str) -> None:
    ancorados, descartados = ancorar(
        [_achado("consorcio", "vedado", trecho=vedacao)], f"[[pagina 5]]\n{vedacao}", 5
    )
    assert descartados == 0
    exigencias, _ = juntar(ancorados, None)
    assert exigencias.consorcio is not None and exigencias.consorcio.duvida is False
    comparacao = comparar(exigencias, _perfil(depende_de_consorcio=True), False)
    assert _item(comparacao, "consorcio").situacao == "nao_atende"


def test_vedado_sem_padrao_de_vedacao_do_consorcio_fica_para_verificar() -> None:
    trecho = "O consórcio deverá observar as restrições de participação deste Edital."
    ancorados, _ = ancorar(
        [_achado("consorcio", "vedado", trecho=trecho)], f"[[pagina 5]]\n{trecho}", 5
    )
    exigencias, _ = juntar(ancorados, None)
    assert exigencias.consorcio is not None and exigencias.consorcio.duvida
    comparacao = comparar(exigencias, _perfil(depende_de_consorcio=True), False)
    item = _item(comparacao, "consorcio")
    assert item.situacao == "verificar"
    assert "confira" in item.motivo


def test_vedacao_com_trecho_de_permissao_no_edital_e_conflito_e_verificar() -> None:
    from radar.analise.normalizacao import sinais_do_texto

    vedacao = "É vedada a participação de empresas reunidas em consórcio nesta licitação."
    texto = f"[[pagina 5]]\n{CONSORCIO_PERMITIDO}\n[[pagina 6]]\n{vedacao}"
    ancorados, _ = ancorar([_achado("consorcio", "vedado", trecho=vedacao)], texto, 5)
    exigencias, _ = juntar(ancorados, None, sinais_do_texto(texto, 5))
    assert exigencias.consorcio is not None and exigencias.consorcio.conflito
    comparacao = comparar(exigencias, _perfil(depende_de_consorcio=True), False)
    assert _item(comparacao, "consorcio").situacao == "verificar"


@pytest.mark.parametrize(
    "texto",
    [
        "Não será permitida a participação de empresas reunidas em consórcio.",
        "Quando permitida a participação de consórcio, cada consorciada apresentará os atestados.",
        "A subcontratação será permitida. O consórcio observará o item 12.",
    ],
)
def test_permissao_de_consorcio_nao_sai_de_vedacao_nem_de_texto_padrao(texto: str) -> None:
    from radar.analise.normalizacao import sinais_do_texto

    assert sinais_do_texto(f"[[pagina 1]]\n{texto}", 1) == []


# --- 3) Comunicados e erratas da Sanepar --------------------------------------------------
# Anexos da página de detalhe da LE 269/2026 (29/11/2026).
ANEXOS_269 = [
    {"nome": "AVISO LE 269 2026", "id": "215654"},
    {"nome": "EDITAL LE 269 2026", "id": "215655"},
    {"nome": "AVISO ALTERACAO E PRORROGACAO", "id": "220897"},
    {"nome": "COMUNICADO 1", "id": "220937"},
    {"nome": "EDITAL_ELEMENTOS.ZIP", "id": "LC2692026Edital_Elementos.zip"},
]
COMUNICADO_1 = (
    "COMUNICADO Nº 1 \nLICITAÇÃO ELETRÔNICA 269/2026 \n"
    "comunica a alteração do subitem 22.3.2 e 22.6.3 ECONOMICO FINANCEIRA em razão da"
    " publicação da \nnova resolução conjunta de número 689/2026. Portando, onde se lê: \n"
    "22.3.2. Índices Financeiros abaixo descritos e 22.6.3 ECONOMICO FINANCEIRA: \n"
    "- LC – Liquidez Corrente = Ativo Circulante sobre Passivo Circulante, igual ou superior"
    " a 1,50.  \n"
    "- EG – Endividamento Geral = (Passivo Circulante + Passivo não Circulante) sobre Ativo"
    " Total igual ou \ninferior a 0,50.  \n"
    "Leia-se: \n"
    "22.3.2. Índices Financeiros abaixo descritos e 22.6.3. ECONOMICO FINANCEIRA: \n"
    "- LC – Liquidez Corrente = Ativo Circulante sobre Passivo Circulante, igual ou superior"
    " a 1,00.  \n"
    "- EG – Endividamento Geral = (Passivo Circulante + Passivo não Circulante) sobre Ativo"
    " Total igual ou \ninferior a 1,00.  \n \nAs demais condições permanecem iguais. "
)
EDITAL_INDICES = (
    "22.3.2. Índices Financeiros abaixo descritos: \n"
    "- LC - Liquidez Corrente = Ativo Circulante sobre Passivo Circulante, igual ou superior"
    " a 1,50. \n \n"
    "- EG – Endividamento Geral = (Passivo Circulante + Passivo não Circulante) sobre Ativo"
    " Total igual \nou inferior a 0,50. "
)


def _lc(numero: float, travessao: str = "–") -> Achado:
    virgula = f"{numero:.2f}".replace(".", ",")
    return _achado(
        "indice_contabil",
        "lc",
        numero,
        ">=",
        f"LC {travessao} Liquidez Corrente = Ativo Circulante sobre Passivo Circulante, igual ou"
        f" superior a {virgula}.",
    )


def test_comunicado_e_aviso_de_alteracao_entram_antes_do_edital() -> None:
    from radar.analise.arquivos_sanepar import TIPO_COMUNICADO, arquivos_sanepar

    arquivos = arquivos_sanepar({"detalhe": {"anexos": ANEXOS_269}})
    assert [(a.sequencial, a.tipo_nome) for a in arquivos] == [
        (220897, TIPO_COMUNICADO),  # o que diz alterar o edital vem primeiro
        (220937, TIPO_COMUNICADO),
        (215655, "Edital"),
    ]
    # O aviso de publicação ("AVISO LE 269 2026") não altera nada e fica de fora.
    assert 215654 not in [a.sequencial for a in arquivos]


def test_comunicados_tem_vaga_propria_e_limite() -> None:
    from radar.analise.arquivos_sanepar import MAX_COMUNICADOS, arquivos_sanepar

    anexos = [{"nome": f"RESPOSTA ESCLARECIMENTO {n}", "id": str(100 + n)} for n in range(1, 8)]
    anexos += [
        {"nome": "ERRATA 1", "id": "200"},
        {"nome": "RESPOSTA A IMPUGNACAO", "id": "201"},
        {"nome": "EDITAL LE 1 2026", "id": "8"},
        {"nome": "Termo de Referência", "id": "9"},
        {"nome": "EDITAL retificado", "id": "11"},
        {"nome": "ATA DE ABERTURA", "id": "300"},
    ]
    arquivos = arquivos_sanepar({"detalhe": {"anexos": anexos}})
    # A errata primeiro, depois as respostas mais novas, até o limite; os 3 documentos do
    # edital continuam.
    assert MAX_COMUNICADOS == 3
    assert [a.sequencial for a in arquivos] == [200, 201, 107, 8, 9, 11]


def test_zip_continua_numerado_sem_contar_os_comunicados() -> None:
    import io
    import zipfile

    import httpx

    from radar.analise.arquivos_pncp import ClienteArquivosPNCP
    from radar.analise.arquivos_sanepar import ORIGEM_SANEPAR, DocumentosSanepar

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as pacote:
        pacote.writestr("LC/ANEXO A/Termo_Ref.pdf", b"%PDF tr")
    http = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=buffer.getvalue()))
    )
    cliente = ClienteArquivosPNCP(http, pausa_s=0, espera_base=0, origem=ORIGEM_SANEPAR)
    arquivos = DocumentosSanepar(cliente).listar({"detalhe": {"anexos": ANEXOS_269}})
    # O TR do ZIP fica com o sequencial 2, como antes dos comunicados (a linha gravada é a mesma).
    assert [a.sequencial for a in arquivos] == [220897, 220937, 215655, 2]


def test_texto_substituido_do_comunicado_nao_ancora() -> None:
    # "Onde se lê: ... 1,50 ... Leia-se: ... 1,00": só o que vem depois do "leia-se" vale.
    texto = f"[[pagina 1]]\n{COMUNICADO_1}"
    ancorados, descartados = ancorar([_lc(1.5), _lc(1.0)], texto, 1)
    assert descartados == 1
    assert [a.achado.numero for a in ancorados] == [1.0]


def test_comunicado_que_diverge_do_edital_da_verificar_com_os_dois_valores() -> None:
    from radar.analise.extrator import extrair_exigencias

    eg = "EG – Endividamento Geral = (Passivo Circulante + Passivo não Circulante) sobre Ativo"
    achados = [
        _lc(1.5),
        _lc(1.0),
        _lc(1.5, "-"),
        _achado("indice_contabil", "eg", 0.5, "<=", f"{eg} Total igual ou inferior a 0,50."),
        _achado("indice_contabil", "eg", 1.0, "<=", f"{eg} Total igual ou inferior a 1,00."),
    ]
    paginas = [COMUNICADO_1, "Edital, página 1", EDITAL_INDICES]
    extracao = extrair_exigencias(
        paginas, _Provedor(achados), MODELO, CONFIG, None, paginas_de_retificacao=frozenset({1})
    )
    indices = {i.indice: i for i in extracao.exigencias.indices_contabeis}
    # O comunicado nunca substitui o edital sozinho (2ª re-revisão): fica o mais restritivo, do
    # edital, e o item vai para `verificar` com os dois valores. O 1,50 e o 0,50 do "onde se
    # lê" do comunicado foram descartados.
    assert indices["lc"].numero == Decimal("1.5") and indices["eg"].numero == Decimal("0.5")
    assert indices["lc"].divergencia == "comunicado diz >= 1 (p. 1); edital diz >= 1,5"
    assert indices["eg"].divergencia == "comunicado diz <= 1 (p. 1); edital diz <= 0,5"
    perfil = _perfil(indices_contabeis={"lc": Decimal("1.2"), "eg": Decimal("0.7")})
    comparacao = comparar(extracao.exigencias, perfil, False)
    for campo in ("indice_lc", "indice_eg"):
        item = _item(comparacao, campo)
        assert item.situacao == "verificar"
        assert "comunicado diz" in item.motivo and "conferir qual vale" in item.motivo
    assert comparacao.veredito == "verificar"


def test_sem_comunicado_o_edital_vale_como_antes() -> None:
    from radar.analise.extrator import extrair_exigencias

    extracao = extrair_exigencias(
        ["capa", EDITAL_INDICES], _Provedor([_lc(1.5, "-")]), MODELO, CONFIG, None
    )
    [lc] = extracao.exigencias.indices_contabeis
    assert (lc.numero, lc.pagina) == (Decimal("1.5"), 2)


def test_pipeline_marca_as_paginas_do_comunicado() -> None:
    from radar.analise.arquivos_pncp import ArquivoPNCP
    from radar.analise.arquivos_sanepar import TIPO_COMUNICADO
    from radar.analise.pipeline import paginas_de_retificacao

    arquivos = [
        (ArquivoPNCP(220937, "COMUNICADO 1", TIPO_COMUNICADO, "u1"), 13),
        (ArquivoPNCP(215655, "EDITAL LE 269 2026", "Edital", "u2"), 67),
    ]
    assert paginas_de_retificacao(arquivos) == frozenset(range(1, 14))


# --- 4) Rodapé de assinatura e quebra de página no meio da exigência -----------------------
# OE-269/26, Quadro A partido entre as páginas 12 e 13 do PDF.
RODAPE = (
    "{folha}\n16\n"
    "Assinatura Qualificada realizada por: Marcus Venicio Cavassin em 15/09/2026 17:48."
    " Inserido ao protocolo 26.323.279-8 por: Giorgia Luisa Roloff em: 11/09/2026 17:20.\n"
    "Demais assinaturas na folha 108a. A autenticidade deste documento pode ser validada no"
    " endereço: https://www.eprotocolo.pr.gov.br/spiweb/validarDocumento com o\n"
    "código: 6121ad50604cfd3dc8b727a8dbfd71d5\n"
)
CABECALHO = " \n \n \nEdital Licitação Eletrônica 269/2026 – Banco do Brasil 1100654 \n \n{n} \n"
FIM_P12 = (
    "22.2.2.1 Atestados de capacidade técnica que comprovem a execução de: \n"
    "QUADRO A \n \n"
    "• Elaboração de projeto de redes de distribuição de água com estudo de setorização ou"
    " ressetorização \nou simulação hidráulica ou modelagem matemática; E \n"
    "• Execução de contrato de eficiência ou performance com remuneração baseada na redução"
    " de \nperdas reais em Sistemas de Abastecimento de Água; E \n"
)
INICIO_P13 = (
    "• Execução de assentamento de no mínimo 1.000 metros de tubulação para Sistema de \n"
    "Abastecimento de Água ou Sistema de Esgotamento Sanitário, com diâmetro mínimo de 150 mm;"
    " E \n"
)
ATRAVESSA = (
    "perdas reais em Sistemas de Abastecimento de Água; E • Execução de assentamento de no"
    " mínimo 1.000 metros de tubulação para Sistema de Abastecimento de Água ou Sistema de"
    " Esgotamento Sanitário, com diâmetro mínimo de 150 mm"
)


def _paginas_oe269() -> list[str]:
    miolo = {12: FIM_P12, 13: INICIO_P13}
    return [
        CABECALHO.format(n=n - 1)
        + miolo.get(n, f"{n}.1. Cláusula própria da página {n}, sem repetição. \n")
        + RODAPE.format(folha=42 + n)
        for n in range(1, 16)
    ]


def test_cabecalho_e_rodape_repetidos_saem_do_texto() -> None:
    from radar.analise.trechos import sem_cabecalho_e_rodape

    paginas = _paginas_oe269()
    limpas = sem_cabecalho_e_rodape(paginas)
    assert len(limpas) == len(paginas)
    juntas = "\n".join(limpas)
    assert "Assinatura Qualificada" not in juntas
    assert "eprotocolo" not in juntas and "6121ad50604cfd3dc8b727a8dbfd71d5" not in juntas
    assert "Banco do Brasil 1100654" not in juntas
    assert limpas[11].rstrip().endswith("Abastecimento de Água; E")
    assert limpas[12].lstrip().startswith("• Execução de assentamento")
    assert "Cláusula própria da página 7, sem repetição." in limpas[6]


def test_documento_curto_e_linha_que_nao_se_repete_ficam() -> None:
    from radar.analise.trechos import sem_cabecalho_e_rodape

    duas = ["Comunicado nº 1\nconteúdo", "Comunicado nº 1\noutro conteúdo"]
    assert sem_cabecalho_e_rodape(duas) == duas
    paginas = [f"Capítulo {n}\nlinha própria {'x' * n}\nfim {'y' * n}" for n in range(1, 9)]
    paginas[3] = "22.3.3. Patrimônio Líquido inferior a 20%\ntexto\nmais texto"
    assert sem_cabecalho_e_rodape(paginas)[3] == paginas[3]


def test_exigencia_que_atravessa_a_quebra_de_pagina_ancora_na_pagina_inicial() -> None:
    from radar.analise.trechos import sem_cabecalho_e_rodape

    [trecho] = dividir(sem_cabecalho_e_rodape(_paginas_oe269()), 30000)
    achado = _achado("atestado_tecnico", "assentamento de tubulação", 1000, "metros", ATRAVESSA)
    [ancorado], descartados = ancorar([achado], trecho.texto, trecho.pagina_inicial)
    assert descartados == 0
    assert ancorado.pagina == 12  # a página onde a exigência começa
    assert ancorado.achado.trecho == ATRAVESSA
    assert "[[pagina" not in ancorado.achado.trecho
    assert ancorado.achado.numero == 1000


def test_com_o_rodape_no_meio_a_exigencia_nao_ancorava() -> None:
    # O texto cru, como estava: o rodapé de assinatura fica entre as duas metades da frase.
    [trecho] = dividir(_paginas_oe269(), 30000)
    achado = _achado("atestado_tecnico", "assentamento de tubulação", 1000, "metros", ATRAVESSA)
    assert ancorar([achado], trecho.texto, trecho.pagina_inicial) == ([], 1)


def test_quase_literal_tambem_atravessa_a_quebra_de_pagina() -> None:
    texto = (
        "[[pagina 3]]\nOs atestados deverão comprovar:\n"
        "Execução de no mínimo 4.500.000 m de pesquisa\n[[pagina 4]]\n"
        "e detecção de vazamentos em redes de distribuição de água."
    )
    citado = (
        "Execução de no mínimo 4.500.000 m de pesquisa e detção de vazamentos em redes de"
        " distribuição de água."
    )
    achado = _achado("atestado_tecnico", "vazamentos", 4500000, "m", citado)
    [ancorado], _ = ancorar([achado], texto, 3)
    assert ancorado.pagina == 3
    assert ancorado.achado.trecho == citado.replace("detção", "detecção")


def test_pipeline_limpa_cada_documento_antes_de_juntar() -> None:
    from radar.analise.extrator import extrair_exigencias
    from radar.analise.trechos import sem_cabecalho_e_rodape

    achado = _achado("atestado_tecnico", "assentamento de tubulação", 1000, "metros", ATRAVESSA)
    provedor = _Provedor([achado])
    extracao = extrair_exigencias(
        sem_cabecalho_e_rodape(_paginas_oe269()), provedor, MODELO, CONFIG, None
    )
    [atestado] = extracao.exigencias.atestados
    assert (atestado.pagina, atestado.quantidade, atestado.unidade) == (12, Decimal("1"), "km")
    assert "Assinatura Qualificada" not in provedor.pedidos[0].texto


# --- 5) Garantia do contrato não é garantia de proposta ------------------------------------
# OE-306/26: item 28.1 (p. 22) e cláusula 13ª da minuta (p. 52). O edital não pede garantia
# de proposta.
GARANTIA_28_1 = (
    "28.1. A Contratada prestará a título de garantia de execução contratual o correspondente"
    " a 5% (cinco \npor cento) do valor total do contrato e será atualizada, nas mesmas"
    " condições, na hipótese de \nmodificação do contrato originalmente pactuado.  "
)
GARANTIA_MINUTA = (
    "CLÁUSULA DÉCIMA TERCEIRA: GARANTIA DE EXECUÇÃO DO CONTRATO - A CONTRATADA \n"
    "deverá apresentar à SANEPAR a garantia de execução do contrato, correspondente a 5%"
    " (cinco por cento) \ndo valor total do contrato, impostergável em até 10 (dez) dias úteis"
    " após a assinatura do contrato, na \nUnidade Gestora do contrato"
)


@pytest.mark.parametrize(
    ("texto", "citado"),
    [
        (
            GARANTIA_28_1,
            "A Contratada prestará a título de garantia de execução contratual o correspondente"
            " a 5% (cinco por cento) do valor total do contrato",
        ),
        (
            GARANTIA_MINUTA,
            "deverá apresentar à SANEPAR a garantia de execução do contrato, correspondente a"
            " 5% (cinco por cento) do valor total do contrato",
        ),
        (
            GARANTIA_MINUTA,
            "correspondente a 5% (cinco por cento) do valor total do contrato, impostergável em"
            " até 10 (dez) dias úteis após a assinatura do contrato",
        ),
    ],
)
def test_garantia_do_contrato_nao_e_gravada_como_garantia_de_proposta(
    texto: str, citado: str
) -> None:
    achado = _achado("garantia_proposta", "seguro-garantia", 5, "%", citado)
    ancorados, descartados = ancorar([achado], f"[[pagina 52]]\n{texto}", 52)
    exigencias, _ = juntar(ancorados, None)
    assert descartados == 0
    assert exigencias.garantia_proposta_percentual is None
    contratual = exigencias.garantia_contratual_percentual
    assert contratual is not None
    assert (contratual.numero, contratual.pagina) == (Decimal("5"), 52)


@pytest.mark.parametrize(
    "texto",
    [
        "Será exigida garantia de proposta de 1% (um por cento) do valor estimado da contratação.",
        "A garantia de proposta de 1% (um por cento) será devolvida após a assinatura do contrato.",
        "Garantia de manutenção da proposta: 1% (um por cento) do valor estimado.",
    ],
)
def test_garantia_de_proposta_de_verdade_continua(texto: str) -> None:
    achado = _achado("garantia_proposta", "", 1, "%", texto)
    ancorados, _ = ancorar([achado], f"[[pagina 9]]\n{texto}", 9)
    exigencias, _ = juntar(ancorados, None)
    assert exigencias.garantia_contratual_percentual is None
    assert exigencias.garantia_proposta_percentual is not None
    assert exigencias.garantia_proposta_percentual.numero == Decimal("1")


# --- 6) Atestado: casa pelo termo, quantidade insuficiente ---------------------------------
def _exigido(descricao: str, quantidade: str | None, unidade: str | None) -> Exigencias:
    atestado = Atestado(
        descricao=descricao,
        quantidade=None if quantidade is None else Decimal(quantidade),
        unidade=unidade,
        trecho="trecho",
        pagina=12,
    )
    return Exigencias(atestados=[atestado])


def _vazamentos(*quantidades: str, unidade: str = "km") -> list[AtestadoPerfil]:
    return [
        AtestadoPerfil(
            descricao=f"Pesquisa de vazamentos {n}",
            termos=["vazamento", "vazamentos"],
            quantidade=Decimal(q),
            unidade=unidade,
        )
        for n, q in enumerate(quantidades, start=1)
    ]


# OE-306/26, Quadro A: "Execução de no mínimo 4.500.000 m de pesquisa e detecção de vazamentos
# em redes de distribuição de água" = 4.500 km.
OE306 = ("pesquisa e detecção de vazamentos em redes de distribuição de água", "4500", "km")


def test_atestado_que_casa_com_quantidade_insuficiente_mostra_o_saldo() -> None:
    comparacao = comparar(_exigido(*OE306), _perfil(atestados=_vazamentos("1500")), False)
    item = _item(comparacao, "atestados")
    assert item.situacao == "verificar"
    assert "nenhum atestado" not in item.perfil
    assert "Pesquisa de vazamentos 1 (1500 km)" in item.perfil
    assert "tem 1500 km de 4500 km; faltam 3000 km" in item.motivo


def test_atestados_do_mesmo_servico_sao_somados() -> None:
    perfil = _perfil(atestados=_vazamentos("1500", "2000"))
    item = _item(comparar(_exigido(*OE306), perfil, False), "atestados")
    assert item.situacao == "verificar"
    assert "tem 3500 km de 4500 km; faltam 1000 km" in item.motivo
    assert "2 atestados" in item.motivo


def test_soma_que_cobre_fica_para_conferir_se_o_edital_aceita_somatorio() -> None:
    # 2.500 km num atestado e 2.000.000 m (2.000 km) em outro: só a soma chega a 4.500 km.
    perfil = _perfil(atestados=_vazamentos("2500") + _vazamentos("2000000", unidade="m"))
    item = _item(comparar(_exigido(*OE306), perfil, False), "atestados")
    assert item.situacao == "verificar"
    assert "somatório de 2 atestados (4500 km)" in item.motivo
    assert "(2500 km)" in item.perfil and "(2000 km)" in item.perfil


def test_um_atestado_sozinho_que_cobre_atende() -> None:
    perfil = _perfil(atestados=_vazamentos("1500", "5000"))
    item = _item(comparar(_exigido(*OE306), perfil, False), "atestados")
    assert item.situacao == "atende"
    assert "Pesquisa de vazamentos 2 (5000 km)" in item.perfil


def test_casa_pelo_termo_com_unidade_diferente() -> None:
    perfil = _perfil(atestados=_vazamentos("300", unidade="un"))
    item = _item(comparar(_exigido(*OE306), perfil, False), "atestados")
    assert item.situacao == "verificar"
    assert "unidade diferente (exigido km, perfil un)" in item.motivo


def test_nenhum_atestado_casa_so_quando_nenhum_termo_casa() -> None:
    item = _item(
        comparar(
            _exigido("execução de elevatória", "30", "cv"),
            _perfil(atestados=_vazamentos("1500")),
            False,
        ),
        "atestados",
    )
    assert item.situacao == "verificar"
    assert item.perfil == "nenhum atestado do perfil casa"


@pytest.mark.parametrize("quantidades", [("1500",), ("1500", "2000"), ("5000",), ("100", "200")])
def test_acrescentar_atestado_nunca_piora(quantidades: tuple[str, ...]) -> None:
    ordem = {"atende": 0, "verificar": 1, "nao_atende": 2}
    antes = _item(
        comparar(_exigido(*OE306), _perfil(atestados=_vazamentos(*quantidades)), False),
        "atestados",
    )
    depois = _item(
        comparar(
            _exigido(*OE306),
            _perfil(atestados=_vazamentos(*quantidades, "700") + _vazamentos("9", unidade="un")),
            False,
        ),
        "atestados",
    )
    assert ordem[depois.situacao] <= ordem[antes.situacao]


def test_quantidade_sem_lastro_continua_verificar() -> None:
    exigencias = _exigido(*OE306)
    exigencias.atestados[0].quantidade = None
    exigencias.atestados[0].quantidade_sem_lastro = True
    item = _item(comparar(exigencias, _perfil(atestados=_vazamentos("9000")), False), "atestados")
    assert item.situacao == "verificar"
    assert "não confere" in item.motivo


def test_achado_ancorado_novos_campos_tem_padrao() -> None:
    ancorado = AchadoAncorado(_achado("consorcio", "vedado", trecho="x" * 30), 1)
    assert (ancorado.duvida, ancorado.comunicado) == (False, False)
