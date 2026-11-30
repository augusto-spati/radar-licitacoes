"""Trava do atestado na ancoragem (`fora_do_campo`, antes `atestado_sem_habilitacao`), rodada 3
do P3: a janela atravessa o começo do pedaço pelo texto anterior (re-revisão B1) e o
vocabulário cobre as lacunas e fecha os vazamentos apontados (N1, N3). Sem IA: provedor falso."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from radar.analise.exigencias import Achado
from radar.analise.extrator import delimitar, extrair_exigencias
from radar.analise.normalizacao import _dobrar, _Texto, ancorar
from radar.analise.provedor import Pedido, Resposta, carregar_config_ia
from radar.analise.trechos import dividir

RAIZ = Path(__file__).resolve().parents[2]
CONFIG = replace(
    carregar_config_ia(RAIZ / "config" / "ia.toml"), caracteres_por_trecho=30000, max_trechos=50
)
MODELO = CONFIG.modelo_padrao


def _quadro_por_lotes(lotes: int) -> tuple[str, list[str]]:
    """O mesmo quadro de `test_contestaveis_revisao._quadro_por_lotes`: título no alto, lotes
    com 4 itens cada, sem "atestado" nas linhas."""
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


TITULO, LINHAS = _quadro_por_lotes(12)
ITEM_12_4 = next(x for x in LINHAS if x.startswith("Item 12.4"))  # 2.000 m


def _paginas() -> list[str]:
    """O quadro por lotes da re-revisão (`trava_lotes.py`): páginas de 3.500 caracteres, 5
    páginas de texto antes, para o título cair num pedaço de 30 mil e o lote 12 no seguinte."""
    texto = (
        ("Cláusula administrativa genérica sobre prazos e entregas. " * 60)
        + "\n"
        + TITULO
        + "\n".join(LINHAS)
        + "\n"
        + ("Cláusula de pagamento e medição mensal dos serviços. " * 80)
    )
    quadro = [texto[i : i + 3500] for i in range(0, len(texto), 3500)]
    return ["Texto administrativo sem relação. " * 100] * 5 + quadro


def _achado(trecho: str, numero: float | None = 2000, unidade: str = "m") -> Achado:
    return Achado(
        campo="atestado_tecnico", valor="serviço", numero=numero, unidade=unidade, trecho=trecho
    )


class ProvedorDoItem:
    """Devolve o item 12.4 em todo pedaço que o contém; guarda os pedidos."""

    def __init__(self) -> None:
        self.pedidos: list[Pedido] = []

    def gerar(self, pedido: Pedido) -> Resposta:
        self.pedidos.append(pedido)
        achados = []
        if "Item 12.4" in pedido.texto:
            achados.append(_achado(ITEM_12_4).model_dump())
        texto = json.dumps({"achados": achados}, ensure_ascii=False)
        return Resposta(texto=texto, tokens_entrada=1, tokens_saida=1, latencia_ms=1)


def test_o_cenario_tem_o_item_so_num_pedaco_sem_o_titulo() -> None:
    trechos = dividir(_paginas(), CONFIG.caracteres_por_trecho)
    com_item = [t for t in trechos if "Item 12.4" in t.texto]
    [pedaco] = com_item
    assert "quantitativos mínimos" not in pedaco.texto
    # Não é a página de sobreposição: o item não está em nenhum outro pedaço.
    assert "Item 12.4" not in pedaco.texto.split("[[pagina", 2)[1]
    # Sem o texto anterior, a quantidade se perderia (re-revisão B1): com o cabeçalho de lote
    # perto, o item ainda fica, mas só marcado (rodada 5, R2).
    [sem], descartados = ancorar([_achado(ITEM_12_4)], pedaco.texto, pedaco.pagina_inicial)
    assert descartados == 0 and sem.fora_da_habilitacao and sem.achado.numero is None


def test_lote_12_sobrevive_com_a_quantidade_pela_janela_do_pedaco_anterior() -> None:
    provedor = ProvedorDoItem()
    extracao = extrair_exigencias(_paginas(), provedor, MODELO, CONFIG, None)

    assert extracao.achados_descartados == 0
    [atestado] = extracao.exigencias.atestados
    assert atestado.quantidade is not None and not atestado.quantidade_sem_lastro
    assert atestado.trecho == ITEM_12_4


def test_o_texto_anterior_nao_vai_ao_modelo() -> None:
    """O contexto é só da ancoragem: o pedido (e a chave do cache) é o de sempre."""
    paginas = _paginas()
    provedor = ProvedorDoItem()
    extrair_exigencias(paginas, provedor, MODELO, CONFIG, None)
    trechos = dividir(paginas, CONFIG.caracteres_por_trecho)
    assert [p.texto for p in provedor.pedidos] == [delimitar(t.texto) for t in trechos]


@pytest.mark.parametrize("lote", range(1, 13))
def test_nenhum_lote_perde_a_quantidade_em_pedacos_pequenos(lote: int) -> None:
    paginas = _paginas()
    alvo = next(x for x in LINHAS if x.startswith(f"Item {lote}.4"))
    for pedaco in dividir(paginas, 6000):
        if _Texto.de(pedaco.texto).dobrado.find(_dobrar(alvo)[0]) < 0:
            continue
        anterior = pedaco.antes
        ancorados, descartados = ancorar(
            [_achado(alvo, 800 + lote * 100)], pedaco.texto, pedaco.pagina_inicial, anterior
        )
        assert descartados == 0
        assert ancorados[0].achado.numero == 800 + lote * 100


def test_negativo_curto_no_comeco_do_documento_continua_caindo() -> None:
    texto = (
        "30.13 Os serviços com mais de 50 (cinquenta) funcionários devem ter um Técnico de"
        " Segurança do Trabalho em tempo integral no canteiro."
    )
    _, descartados = ancorar([_achado(texto, 50, "un")], f"[[pagina 1]]\n{texto}", 1, "")
    assert descartados == 1


SECAO = "13. DA HABILITAÇÃO\n13.1 Os documentos de habilitação serão apresentados no envelope 2.\n"
REDE = "rede de distribuição de água em PEAD, extensão mínima de 2.000 m"


@pytest.mark.parametrize(
    "texto",
    [
        f"13.4 Documento que demonstre(m) a execução de {REDE}.",
        f"13.4 Declaração de órgão público de que a licitante já prestou serviços de {REDE}.",
        f"13.4 Declaração de contratante de que a licitante executou {REDE}.",
        f"13.4 Prova de execução anterior de {REDE}.",
        f"13.4 Certificado de execução emitido pelo contratante, de {REDE}.",
        f"13.4 Relação dos contratos executados pela licitante, com {REDE}.",
        f"ITENS DE MAIOR RELEVÂNCIA\nDescrição | Unidade | Quantidade\n{REDE}",
        f"Descrição | Unidade | Quantidade mínima\n{REDE}",
    ],
)
def test_lacunas_de_vocabulario_da_re_revisao_seguram_o_atestado(texto: str) -> None:
    ancorados, descartados = ancorar([_achado(REDE)], SECAO + texto, 1)
    assert descartados == 0 and ancorados[0].achado.numero == 2000


@pytest.mark.parametrize(
    ("antes", "trecho", "numero", "unidade"),
    [
        (
            "30. SEGURANÇA\n30.12 O encarregado deverá ter experiência em obras.\n",
            "30.13 Os serviços com mais de 50 (cinquenta) funcionários devem ter um Técnico de"
            " Segurança do Trabalho em tempo integral no canteiro.",
            50,
            "un",
        ),
        (
            "30. MEDIÇÃO\n30.1 A contratada deverá comprovar a realização dos ensaios.\n",
            "A recomposição do pavimento será feita com camada de CBUQ de espessura mínima"
            " de 3 cm.",
            3,
            "cm",
        ),
        (
            "31. MOBILIZAÇÃO\n31.1 A contratada manterá a quantidade mínima de veículos.\n",
            "A Contratada não poderá manter mais de 100 m de vala aberta sem o assentamento.",
            100,
            "m",
        ),
    ],
)
def test_vazamentos_da_re_revisao_nao_seguram_clausula_de_execucao(
    antes: str, trecho: str, numero: float, unidade: str
) -> None:
    _, descartados = ancorar([_achado(trecho, numero, unidade)], antes + trecho, 1)
    assert descartados == 1


# --- Rodada 4: gradação (janela curta, janela longa, nada) ---------------------------------

QUADRO_LONGO = "13.4 QUALIFICAÇÃO TÉCNICA - quadro de parcelas\n" + "".join(
    f"Item {k:02d} - Execução de serviço de saneamento tipo {k} com materiais e equipamentos,"
    f" conforme memorial descritivo | m | {k * 100}\n"
    for k in range(1, 30)
)
FINAL = "Rede coletora de esgoto final, extensão mínima de 3.000 m"


def test_quadro_longo_sem_lote_fica_marcado_e_nao_descartado() -> None:
    """Re-revisão N2: título só no alto, item do fim além da janela curta. A linguagem está na
    janela longa: o atestado fica, sem quantidade e marcado (vai a `verificar`)."""
    texto = f"[[pagina 1]]\n{QUADRO_LONGO}{FINAL}."
    assert len(QUADRO_LONGO) > 3000
    ancorados, descartados = ancorar([_achado(FINAL, 3000)], texto, 1)
    assert descartados == 0
    [ancorado] = ancorados
    assert ancorado.fora_da_habilitacao and ancorado.numero_sem_lastro
    assert ancorado.achado.numero is None


def test_clausula_de_sst_muito_longe_da_habilitacao_e_descartada() -> None:
    sst = (
        "30.13 Os serviços com mais de 50 (cinquenta) funcionários devem ter um Técnico de"
        " Segurança do Trabalho em tempo integral no canteiro."
    )
    execucao = "Cláusula de pagamento e medição mensal dos serviços da contratada. " * 400
    texto = f"[[pagina 1]]\n{SECAO}13.4 Atestados de capacidade técnica.\n{execucao}{sst}"
    assert len(execucao) > 20000
    _, descartados = ancorar([_achado(sst, 50, "un")], texto, 1)
    assert descartados == 1


def test_janela_longa_atravessa_o_pedaco_anterior() -> None:
    """O título no pedaço anterior, a mais de 12 mil caracteres: o contexto da rodada 3 cobre
    a janela longa; o item fica marcado em vez de descartado."""
    execucao = "Disposições gerais sobre o fornecimento e a entrega dos materiais. " * 220
    anterior = f"{QUADRO_LONGO[:60]}\n{execucao}"
    assert 12000 < len(execucao) < 18000
    texto = f"[[pagina 9]]\n{FINAL}."
    ancorados, descartados = ancorar([_achado(FINAL, 3000)], texto, 9, anterior)
    assert descartados == 0 and ancorados[0].fora_da_habilitacao
    _, sem_contexto = ancorar([_achado(FINAL, 3000)], texto, 9)
    assert sem_contexto == 1


# --- Rodada 5: atestado com palavra trocada no fim do trecho --------------------------------

CITADO_PELO_MODELO = (
    "Apresentação de um ou mais atestado (s) fornecido (s) por pessoas jurídicas de direito"
    " público ou privado, que comprove que a empresa licitante forneceu ou está fornecendo, de"
    " maneira satisfatória e a contento, produtos da natureza e similares com o objeto da"
    " presente licitação. A quantidade fornecida deverá ser de pelo menos 1% da quantidade ora"
    " citada no total do(s) item(ns) oferecido(s)."
)


def test_atestado_com_palavra_trocada_fica_pela_frase_inicial() -> None:
    """Resposta real do Nova Lite (rodada 4, caso `percentual-da-quantidade`): "oferecido(s)"
    no lugar de "ofertado(s)" descartava o atestado inteiro (`trecho_sem_lastro`). Fica a
    frase inicial, que ancora exata, sem a quantidade e marcado sem lastro (`verificar`)."""
    from radar.analise.evals import ler_casos

    [caso] = [c for c in ler_casos(RAIZ / "evals") if c.nome == "percentual-da-quantidade"]
    texto = "\n".join(f"[[pagina {i}]]\n{p}" for i, p in enumerate(caso.paginas, start=1))
    achado = _achado(CITADO_PELO_MODELO, 1, "%")

    ancorados, descartados = ancorar([achado], texto, 1)

    assert descartados == 0
    [ancorado] = ancorados
    assert ancorado.achado.trecho.endswith("com o objeto da presente licitação")
    assert ancorado.achado.numero is None and ancorado.numero_sem_lastro


def test_prefixo_so_vale_para_o_atestado_e_frase_longa() -> None:
    texto = "[[pagina 1]]\nA visita técnica é facultativa. Será feita com agendamento prévio."
    visita = Achado(
        campo="visita_tecnica",
        valor="facultativa",
        numero=None,
        unidade="",
        trecho="A visita técnica é facultativa. Será feita sem agendamento.",
    )
    assert ancorar([visita], texto, 1) == ([], 1)
    curto = _achado("Atestado de rede. Com extensão mínima de 9.999 m de PEAD novo.", 9999)
    assert ancorar([curto], "[[pagina 1]]\nAtestado de rede. Outro texto qualquer.", 1)[1] == 1


# --- Rodada 5: consertos da re-revisão 2 ----------------------------------------------------


def test_pagina_gigante_ve_a_parte_anterior_da_mesma_pagina() -> None:
    """R1: página maior que o pedaço vira partes sem sobreposição; o contexto vem das partes
    que `dividir` gera, não das páginas anteriores (a parte 1 da mesma página entra)."""
    titulo = "QUALIFICAÇÃO TÉCNICA. A licitante apresentará atestado de capacidade técnica de: "
    item = "Rede coletora de esgoto, extensão mínima de 3.000 m."
    parte = 6000 - len("[[pagina 1]]\n")  # o tamanho de cada parte da página gigante
    filler = "Disposições gerais do edital sem relação. " * 200
    primeira = (filler[: parte - len(titulo)] + titulo)[:parte]
    pagina = primeira + item + " " + filler[:3000]
    [p1, p2, *_] = dividir([pagina], 6000)
    assert titulo in p1.texto and item in p2.texto and titulo not in p2.texto
    assert p2.antes.endswith(p1.texto[-100:])
    ancorados, descartados = ancorar(
        [_achado(item.rstrip("."), 3000)], p2.texto, p2.pagina_inicial, p2.antes
    )
    assert descartados == 0 and ancorados[0].achado.numero == 3000


def test_contexto_do_trecho_nao_entra_na_igualdade() -> None:
    [a] = dividir(["texto curto"], 6000)
    assert a.antes == "" and "antes" not in repr(a)


@pytest.mark.parametrize("lotes", [40, 50])
def test_quadro_por_lotes_maior_que_a_janela_longa_marca_e_nao_descarta(lotes: int) -> None:
    """R2: quadro de 24 a 30 mil caracteres, título só no alto: o último lote está além da
    janela longa, mas o cabeçalho de lote está perto: marcado, nunca descartado."""
    titulo, linhas = _quadro_por_lotes(lotes)
    texto = "[[pagina 1]]\n" + titulo + "\n".join(linhas)
    assert len(texto) > 20000
    ultimo = next(x for x in linhas if x.startswith(f"Item {lotes}.4"))
    ancorados, descartados = ancorar([_achado(ultimo, 800 + lotes * 100)], texto, 1)
    assert descartados == 0
    assert ancorados[0].fora_da_habilitacao and ancorados[0].achado.numero is None


def test_quadro_de_itens_sem_lote_maior_que_a_janela_longa_marca() -> None:
    itens = "".join(
        f"Item {k:03d} - Execução de serviço de saneamento tipo {k} com materiais e"
        f" equipamentos, conforme memorial descritivo | m | {k * 100}\n"
        for k in range(1, 200)
    )
    texto = f"[[pagina 1]]\n13.4 QUALIFICAÇÃO TÉCNICA - quadro de parcelas\n{itens}{FINAL}."
    assert len(itens) > 20000
    ancorados, descartados = ancorar([_achado(FINAL, 3000)], texto, 1)
    assert descartados == 0 and ancorados[0].fora_da_habilitacao


def test_cao_so_vale_como_sigla() -> None:
    """R5: "execu ção" cortado na quebra vira " cao " no dobrado; não é a CAO."""
    vala = "A Contratada não poderá manter mais de 100 m de vala aberta sem o assentamento."
    quebrado = "30. EXECU ÇÃO DAS OBRAS\n30.1 Os serviços seguirão o cronograma.\n"
    _, descartados = ancorar([_achado(vala.rstrip("."), 100)], f"{quebrado}{vala}", 1)
    assert descartados == 1
    com_sigla = "13.4 Certidão emitida pelo CREA (CAO) de: "
    ancorados, descartados = ancorar([_achado(REDE)], f"{com_sigla}{REDE}.", 1)
    assert descartados == 0
