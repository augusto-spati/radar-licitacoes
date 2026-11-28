import json
import logging
import signal
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from pdf_minimo import pdf_com_texto
from radar.coleta import ClienteEducado, ErroFonte, PaginaColetada
from radar.coleta import dae_jundiai as dae
from radar.coleta.dae_jundiai import (
    BASE,
    URL_LISTA,
    Detalhe,
    FonteDaeJundiai,
    LinhaLista,
    dados_postback,
    estado_formulario,
    inferir_situacao_ne,
    ler_detalhe,
    ler_lista,
    parse_data,
    sigla,
    situacao_pregao,
)
from radar.comum.prazos import SITUACAO_DATA_A_CONFIRMAR

DADOS = Path(__file__).resolve().parent.parent / "dados" / "fontes"


def _html(nome: str) -> str:
    return (DADOS / nome).read_text(encoding="utf-8")


LISTA_P1 = _html("dae-jundiai-lista-2026-p1.html")
LISTA_P3 = _html("dae-jundiai-lista-2026-p3.html")
LISTA_P9 = _html("dae-jundiai-lista-2026-p9.html")
LISTA_2025 = _html("dae-jundiai-lista-2025-p1.html")
LISTA_VAZIA = _html("dae-jundiai-lista-2031-vazia.html")
DETALHE_843 = _html("dae-jundiai-detalhe-843.html")
DETALHE_846 = _html("dae-jundiai-detalhe-846.html")
DETALHE_841 = _html("dae-jundiai-detalhe-841.html")

AGORA = datetime(2026, 11, 27, 15, 0, tzinfo=UTC)
HOJE = date(2026, 11, 27)


# --- parsers sobre as amostras reais ---------------------------------------------------------


def test_parse_data_formatos() -> None:
    assert parse_data("26/11/2026 16:30:00") == datetime(2026, 11, 26, 16, 30)
    assert parse_data("22/07/2026") == datetime(2026, 7, 22)
    assert parse_data("") is None
    assert parse_data("31/02/2026") is None


def test_lista_p1_do_get() -> None:
    lista = ler_lista(LISTA_P1)
    assert lista.exercicio == "2026"
    assert lista.pagina_atual == 1
    assert lista.paginas == frozenset(range(2, 10))
    assert not lista.vazia
    assert len(lista.linhas) == 10
    primeira = lista.linhas[0]
    assert primeira == LinhaLista(
        modalidade="ALIENACAO",
        numero="2026/00001",
        sistema="NE",
        cdcompra="847",
        caminho="CompraNEWeb.aspx?cdcompra=847",
        objeto="SERVICO DE LEILOEIRO PARA ALIENACAO DE INSERVIVEIS",
        inicio=datetime(2026, 10, 22),
        fim=None,
        icone="cp_configuracao",
        titulo_icone="",
    )
    assert lista.linhas[8].objeto.startswith("Execução de drenagem e enrocamento")


def test_lista_p3_traz_pregoes_com_prazo_e_icone() -> None:
    lista = ler_lista(LISTA_P3)
    assert lista.pagina_atual == 3
    assert {1, 2, 4, 9} <= lista.paginas and 3 not in lista.paginas
    primeira = lista.linhas[0]
    assert primeira.modalidade == "PREGÃO ELETRÔNICO"
    assert primeira.sistema == "PREGAO"
    assert primeira.caminho == "mural.aspx?cdcompra=567"
    assert primeira.inicio == datetime(2026, 11, 26, 16, 30)
    assert primeira.fim == datetime(2026, 12, 18, 9, 0)
    assert primeira.icone == "prop_preco_env"


def test_lista_p9_e_a_ultima() -> None:
    lista = ler_lista(LISTA_P9)
    assert lista.pagina_atual == 9
    assert 10 not in lista.paginas
    assert len(lista.linhas) == 3
    assert lista.linhas[1].icone == "cp_suspensa"
    assert lista.linhas[1].titulo_icone == "SUSPENSA - IMPUGNAÇÃO DO EDITAL"


def test_lista_da_busca_de_2025_tem_10_paginas() -> None:
    lista = ler_lista(LISTA_2025)
    assert lista.exercicio == "2025"
    assert 10 in lista.paginas
    assert lista.linhas[0].numero == "2025/00001"


def test_lista_vazia_tem_a_mensagem() -> None:
    lista = ler_lista(LISTA_VAZIA)
    assert lista.vazia and lista.exercicio == "2031" and not lista.linhas


def test_lista_sem_grade_nem_mensagem_e_layout() -> None:
    with pytest.raises(ErroFonte, match="sem a grade"):
        ler_lista(LISTA_VAZIA.replace(dae.SEM_REGISTROS, "outra coisa"))


def test_pagina_sem_formulario_e_layout() -> None:
    with pytest.raises(ErroFonte, match="exercício"):
        ler_lista("<html><body><table id='gdvCompras'></table></body></html>")


def test_estado_do_formulario_da_p1() -> None:
    estado = estado_formulario(LISTA_P1)
    assert estado == {
        "__VIEWSTATE": "viewstate-p1",
        "__VIEWSTATEGENERATOR": "1DFC8244",
        "__EVENTVALIDATION": "eventvalidation-p1",
        "txtObjeto": "",
        "txtNrexer": "2026",
        "txtnrlici": "",
        "ddlModalidade": "0",
        "ddlUnidadeCompradora": "0",
        "ddlSituacao": "0",
    }  # o botão Pesquisar não entra: paginação não clica em botão


def test_dados_postback_somam_o_evento() -> None:
    dados = dados_postback(LISTA_P1, "gdvCompras", "Page$2")
    assert dados["__EVENTTARGET"] == "gdvCompras"
    assert dados["__EVENTARGUMENT"] == "Page$2"
    assert dados["__VIEWSTATE"] == "viewstate-p1"


def test_dados_postback_sem_viewstate_e_layout() -> None:
    with pytest.raises(ErroFonte, match="__VIEWSTATE"):
        dados_postback(LISTA_P1.replace('value="viewstate-p1"', 'value=""'), "gdvCompras", "")


def test_detalhe_843_com_atas() -> None:
    detalhe = ler_detalhe(DETALHE_843, "843")
    assert detalhe.titulo == "MODO DE DISPUTA FECHADO - 2026/14 - PMJ"
    assert detalhe.objeto == "REMANEJ DE REDE NA RUA ELIAS JUVENAL POR METODO HDD"
    assert detalhe.situacao_sistema == "Em Configuracao"
    assert detalhe.publicacao == datetime(2026, 7, 22)
    assert len(detalhe.anexos) == 11
    assert detalhe.anexos[0] == {
        "nome": "EDITAL MDF 014 26.pdf",
        "tipo": "EDITAL DA COMPRA",
        "arquivo": "EDITAL MDF 014 26.pdf",
    }
    assert [a["tipo"] for a in detalhe.anexos].count("ATA") == 4
    assert [a["tipo"] for a in detalhe.anexos].count("PLANILHA") == 2


def test_detalhe_sem_titulo_e_layout() -> None:
    with pytest.raises(ErroFonte, match="sem título"):
        ler_detalhe("<html><body><form id='form1'></form></body></html>", "1")


def test_detalhe_de_outra_compra_e_layout() -> None:
    with pytest.raises(ErroFonte, match="pedi o detalhe de 846, veio o de 843"):
        ler_detalhe(DETALHE_843, "846")


def test_detalhe_sem_cdcompra_no_formulario_e_layout() -> None:
    sem_action = DETALHE_843.replace('action="./CompraNEWeb.aspx?cdcompra=843"', 'action=""')
    with pytest.raises(ErroFonte, match="sem o cdcompra"):
        ler_detalhe(sem_action, "843")


def test_detalhe_sem_a_grade_de_anexos_e_layout() -> None:
    sem_grade = DETALHE_846.replace('id="grdArquivos"', 'id="outraGrade"')
    assert sem_grade != DETALHE_846
    with pytest.raises(ErroFonte, match="sem a grade de anexos"):
        ler_detalhe(sem_grade, "846")


def test_detalhe_sem_nenhum_anexo_e_layout() -> None:
    with pytest.raises(ErroFonte, match="sem nenhum anexo"):
        ler_detalhe(
            _detalhe("846", "MODO DE DISPUTA FECHADO - 2026/17 - PMJ", "01/10/2026", []), "846"
        )


def test_titulo_do_detalhe_tem_de_ser_o_numero_da_linha() -> None:
    detalhe = ler_detalhe(DETALHE_846, "846")  # 2026/17
    dae.conferir_titulo(_linha(numero="2026/00017"), detalhe)
    for numero in ("2026/00014", "2025/00017"):
        with pytest.raises(ErroFonte, match="não é de"):
            dae.conferir_titulo(_linha(numero=numero), detalhe)


# --- situação ---------------------------------------------------------------------------------


def _linha(**campos: object) -> LinhaLista:
    base: dict[str, object] = {
        "modalidade": "MODO DE DISPUTA FECHADO",
        "numero": "2026/00017",
        "sistema": "NE",
        "cdcompra": "846",
        "caminho": "CompraNEWeb.aspx?cdcompra=846",
        "objeto": "OBRA",
        "inicio": datetime(2026, 9, 30),
        "fim": None,
        "icone": "cp_configuracao",
        "titulo_icone": "",
    }
    return LinhaLista(**{**base, **campos})  # type: ignore[arg-type]


def test_ne_sem_ata_recente_e_aberta() -> None:
    detalhe = ler_detalhe(DETALHE_846, "846")  # MDF 17/26, publicado em 01/10/2026, sem ata
    assert inferir_situacao_ne(_linha(), detalhe, HOJE) == (
        "Sem ata (sessão por realizar)",
        "aberta",
    )


def test_ne_sem_ata_antiga_e_encerrada() -> None:
    # Não "outra": a reconciliação nunca fecha "outra" e o edital ficaria aberto para sempre.
    detalhe = ler_detalhe(DETALHE_846, "846")
    _, situacao = inferir_situacao_ne(_linha(), detalhe, date(2027, 6, 1))
    assert situacao == "encerrada"


def test_ne_com_ata_antiga_e_encerrada_e_recente_em_julgamento() -> None:
    detalhe = ler_detalhe(DETALHE_843, "843")  # publicado em 22/07/2026, com 4 atas
    assert inferir_situacao_ne(_linha(), detalhe, HOJE)[1] == "encerrada"
    assert inferir_situacao_ne(_linha(), detalhe, date(2026, 8, 30))[1] == "em_julgamento"


def test_ne_com_aviso_de_revogacao_e_encerrada() -> None:
    detalhe = ler_detalhe(DETALHE_841, "841")  # MDA 2/26: SUSP e Revogacao como AVISO
    assert inferir_situacao_ne(_linha(), detalhe, HOJE) == (
        "Revogada ou anulada (aviso publicado)",
        "encerrada",
    )


@pytest.mark.parametrize(
    ("texto", "fim"),
    [
        ("Revogacao _ MDA 02 26.pdf", True),
        ("AVISO_DE_ANULAÇÃO.pdf", True),
        ("Cancelamento do certame", True),
        ("REVOGADA", True),
        ("Revogação da suspensão.pdf", False),
        ("REVOGACAO_DA_SUSPENSAO MDA 02 26.pdf", False),
        ("Cancelamento de suspensão", False),
        ("SUSP MDA 02 26.pdf", False),
        ("Suspensão do certame", False),
        ("Licitação não revogada", False),
        ("NAO ANULADA - segue o certame", False),
        ("Retificação do edital", False),
    ],
)
def test_aviso_de_fim(texto: str, fim: bool) -> None:
    assert dae.aviso_de_fim(texto) is fim


def test_ne_com_aviso_so_de_suspensao_ou_revogacao_da_suspensao_nao_encerra() -> None:
    detalhe = Detalhe(
        titulo="x",
        objeto="x",
        situacao_sistema="",
        publicacao=datetime(2026, 10, 1),
        anexos=[
            {"nome": "SUSP.pdf", "tipo": "AVISO", "arquivo": "SUSPENSAO.pdf"},
            {"nome": "Revogação da suspensão", "tipo": "AVISO", "arquivo": "R.pdf"},
        ],
    )
    assert inferir_situacao_ne(_linha(), detalhe, HOJE)[1] == "aberta"


def test_ne_icone_cancelada_vale() -> None:
    detalhe = Detalhe(titulo="x", objeto="x", situacao_sistema="", publicacao=None)
    assert inferir_situacao_ne(_linha(icone="cp_cancelada"), detalhe, HOJE)[1] == "encerrada"


@pytest.mark.parametrize(
    ("icone", "esperada"),
    [
        ("prop_preco_env", "aberta"),
        ("cp_negociacao", "em_julgamento"),
        ("intencao_recurso", "em_julgamento"),
        ("adjudicacao", "encerrada"),
        ("cp_homologada", "encerrada"),
        ("cp_cancelada", "encerrada"),
        ("cp_suspensa", "outra"),
    ],
)
def test_situacao_do_pregao_pelo_icone(icone: str, esperada: str) -> None:
    assert situacao_pregao(_linha(sistema="PREGAO", icone=icone))[1] == esperada


def test_pregao_titulo_do_icone_vira_a_situacao_original() -> None:
    linha = _linha(sistema="PREGAO", icone="cp_suspensa", titulo_icone="SUSPENSA - IMPUGNAÇÃO")
    assert situacao_pregao(linha) == ("SUSPENSA - IMPUGNAÇÃO", "outra")


def test_icone_desconhecido_e_outra_com_log(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        assert situacao_pregao(_linha(sistema="PREGAO", icone="novo"))[1] == "outra"
    assert "situacao_desconhecida" in caplog.messages


def test_siglas() -> None:
    assert sigla("MODO DE DISPUTA FECHADO") == "MDF"
    assert sigla("PREGÃO ELETRÔNICO") == "PE"
    assert sigla("CHAMADA PÚBLICA") == "CHP"
    assert sigla("Nova Coisa") == "NOVA-COISA"


# --- coleta com postback (páginas sintéticas) -------------------------------------------------

Linha = tuple[str, str, str, str, str, str, str]  # modalidade, sistema, cd, número, ini, fim, ícone


_ASPX = {"NE": "CompraNEWeb.aspx", "PREGAO": "mural.aspx"}


def _pagina(ano: str, atual: int, paginas: list[int], linhas: list[Linha], extra: str = "") -> str:
    trs = "".join(
        f"<tr><td><span id='g_lblsgcliente'>DAE</span></td>"
        f"<td><span id='g_lbldsmodal'>{m}</span></td>"
        f"<td><a id='g_lnkMural' href='{_ASPX[s]}?cdcompra={cd}'>"
        f"{n}</a></td><td><span id='g_lblObjeto'>OBJ {cd}</span></td>"
        f"<td><span id='g_lblDTInic'>{ini}</span></td><td><span id='g_lblDTFim'>{fim}</span></td>"
        f"<td><img id='g_imgSituacao' src='../Imagens/Icones/{ic}.gif'></td></tr>"
        for m, s, cd, n, ini, fim, ic in linhas
    )
    links = "".join(
        f"<td><span>{p}</span></td>"
        if p == atual
        else f"<td><a href=\"javascript:__doPostBack('gdvCompras','Page${p}')\">{p}</a></td>"
        for p in sorted({*paginas, atual})
    )
    pager = f"<tr class='pagination-ys'><td colspan='7'><table><tr>{links}</tr></table></td></tr>"
    return (
        f"<html><head><title>x</title></head><body>{extra}<form id='form1' method='post'>"
        f"<input type='hidden' name='__VIEWSTATE' value='vs-{ano}-{atual}'>"
        f"<input type='hidden' name='__EVENTVALIDATION' value='ev-{ano}-{atual}'>"
        f"<input name='txtNrexer' type='text' value='{ano}'>"
        f"<input type='submit' name='btnPesquisar' value='Pesquisar'>"
        f"<select name='ddlSituacao'><option selected='selected' value='0'>TODAS</option></select>"
        f"<div id='UpdatePanel2'><table id='gdvCompras'>{trs}{pager if paginas else ''}</table>"
        f"</div></form></body></html>"
    )


def _ne(cd: str, numero: str, inicio: str) -> Linha:
    return ("MODO DE DISPUTA FECHADO", "NE", cd, numero, inicio, "", "cp_configuracao")


def _pe(cd: str, numero: str, inicio: str, fim: str, icone: str = "prop_preco_env") -> Linha:
    return ("PREGÃO ELETRÔNICO", "PREGAO", cd, numero, inicio, fim, icone)


P2026_1 = _pagina("2026", 1, [2], [_ne("846", "2026/00017", "30/09/2026 00:00:00")])
P2026_2 = _pagina(
    "2026",
    2,
    [1],
    [_pe("567", "2026/00063", "26/11/2026 16:30:00", "18/12/2026 09:00:00")],
)
P2025_1 = _pagina(
    "2025",
    1,
    [],
    [
        _ne("826", "2025/00011", "16/12/2025 00:00:00"),
        _ne("805", "2025/00001", "12/02/2025 00:00:00"),  # fora da janela de 12 meses
    ],
)


def _detalhe(cd: str, titulo: str, publicacao: str, anexos: list[tuple[str, str]]) -> str:
    linhas = "".join(
        f"<tr class='rowtable'><td>{nome}</td><td>{tipo}</td><td><a>{nome}</a></td></tr>"
        for nome, tipo in anexos
    )
    return (
        f"<html><body><form id='form1' action='./CompraNEWeb.aspx?cdcompra={cd}'>"
        f"<span id='CompraNEMod1_lblTitulo'>{titulo}</span>"
        f"<span id='CompraNEMod1_lblDsobjeto'>OBJETO DO DETALHE</span>"
        f"<select id='CompraNEMod1_ddlSituacao'><option selected='selected' value='1'>"
        f"Em Configuracao</option></select><span id='CompraNEMod1_lblDtPubl'>{publicacao}</span>"
        f"<table id='grdArquivos'><tr><th>a</th><th>b</th><th>c</th></tr>{linhas}</table>"
        f"</form></body></html>"
    )


DETALHES = {
    "846": _detalhe(
        "846",
        "MODO DE DISPUTA FECHADO - 2026/17 - PMJ",
        "01/10/2026",
        [("E.pdf", "EDITAL DA COMPRA")],
    ),
    "826": _detalhe(
        "826", "MODO DE DISPUTA FECHADO - 2025/11 - PMJ", "17/12/2025", [("A.pdf", "ATA")]
    ),
}

Rota = Callable[[httpx.Request], str]


def _servidor(
    paginas: dict[tuple[str, int], str],
    primeira: str = P2026_1,
    detalhes: dict[str, str] = DETALHES,
) -> Rota:
    """Responde como o Compra Eletrônica: GET da lista, postback de página e de busca, detalhe."""

    def responder(requisicao: httpx.Request) -> str:
        if requisicao.method == "GET":
            if "cdcompra=" in str(requisicao.url):
                return detalhes[requisicao.url.params["cdcompra"]]
            return primeira
        corpo = {
            k: v[0]
            for k, v in parse_qs(requisicao.content.decode(), keep_blank_values=True).items()
        }
        if corpo.get("btnPesquisar"):
            return paginas[(corpo["txtNrexer"], 1)]
        assert corpo["__EVENTTARGET"] == "gdvCompras"
        pagina = int(corpo["__EVENTARGUMENT"].removeprefix("Page$"))
        return paginas[(corpo["txtNrexer"], pagina)]

    return responder


def _cliente(rota: Rota, chamadas: list[httpx.Request], pausas: list[float]) -> ClienteEducado:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        chamadas.append(requisicao)
        return httpx.Response(200, text=rota(requisicao))

    return ClienteEducado(
        httpx.Client(transport=httpx.MockTransport(tratar)),
        dormir=pausas.append,
        marcador_bloqueio=FonteDaeJundiai.marcador_bloqueio,
    )


def _coletar(
    rota: Rota, chamadas: list[httpx.Request] | None = None
) -> tuple[FonteDaeJundiai, list[PaginaColetada]]:
    fonte = FonteDaeJundiai(relogio=lambda: AGORA)
    chamadas = [] if chamadas is None else chamadas
    with _cliente(rota, chamadas, []) as cliente:
        return fonte, list(fonte.coletar(cliente))


PAGINAS_OK = {("2026", 2): P2026_2, ("2025", 1): P2025_1}


def test_coleta_pagina_por_postback_busca_o_ano_anterior_e_os_detalhes() -> None:
    chamadas: list[httpx.Request] = []
    pausas: list[float] = []
    fonte = FonteDaeJundiai(relogio=lambda: AGORA)
    with _cliente(_servidor(PAGINAS_OK), chamadas, pausas) as cliente:
        paginas = list(fonte.coletar(cliente))
    assert [p.url for p in paginas] == [
        f"{URL_LISTA}#exercicio=2026&pagina=1",
        f"{URL_LISTA}#exercicio=2026&pagina=2",
        f"{URL_LISTA}#exercicio=2025&pagina=1",
        f"{BASE}CompraNEWeb.aspx?cdcompra=846",
        f"{BASE}CompraNEWeb.aspx?cdcompra=826",  # o 805 está fora da janela: sem detalhe
    ]
    assert [c.method for c in chamadas] == ["GET", "POST", "POST", "GET", "GET"]
    pagina2 = parse_qs(chamadas[1].content.decode(), keep_blank_values=True)
    assert pagina2["__VIEWSTATE"] == ["vs-2026-1"]  # o estado da página anterior
    assert pagina2["__EVENTVALIDATION"] == ["ev-2026-1"]
    assert pagina2["__EVENTARGUMENT"] == ["Page$2"]
    assert "btnPesquisar" not in pagina2
    busca = parse_qs(chamadas[2].content.decode(), keep_blank_values=True)
    assert busca["txtNrexer"] == ["2025"] and busca["btnPesquisar"] == ["Pesquisar"]
    assert busca["__VIEWSTATE"] == ["vs-2026-2"]
    assert busca["__EVENTTARGET"] == [""]
    assert all(c.headers["User-Agent"].startswith("radar-licitacoes-estudo") for c in chamadas)
    assert pausas == [3.0] * 4  # cortesia entre todas as requisições, POST inclusive


def test_extrair_normaliza_ne_e_pregao_na_janela() -> None:
    fonte, paginas = _coletar(_servidor(PAGINAS_OK))
    editais = {e["id_na_fonte"]: e for e in fonte.extrair(paginas)}
    assert set(editais) == {"MDF-2026/00017", "PE-2026/00063", "MDF-2025/00011"}
    ne = editais["MDF-2026/00017"]
    assert ne["fonte"] == "dae_jundiai"
    assert ne["orgao_cnpj"] == "03582243000173"
    assert (ne["uf"], ne["municipio"]) == ("SP", "Jundiaí")
    assert ne["modalidade_nome"] == "Modo de Disputa Fechado"
    assert ne["objeto"] == "OBJETO DO DETALHE"
    assert ne["situacao_normalizada"] == "aberta"
    assert ne["data_publicacao"] == datetime(2026, 10, 1)
    assert ne["data_encerramento_proposta"] is None  # só no PDF do edital
    assert ne["link_origem"] == f"{BASE}CompraNEWeb.aspx?cdcompra=846"
    assert ne["anexos"] == [{"nome": "EDITAL DA COMPRA: E.pdf", "id": "E.pdf"}]
    assert ne["bruto"]["detalhe"]["anexos"][0]["tipo"] == "EDITAL DA COMPRA"
    pe = editais["PE-2026/00063"]
    assert pe["situacao_original"] == "Recebendo propostas"
    assert pe["situacao_normalizada"] == "aberta"
    assert pe["data_encerramento_proposta"] == datetime(2026, 12, 18, 9, 0)
    assert pe["data_publicacao"] == datetime(2026, 11, 26, 16, 30)
    assert pe["anexos"] == [] and pe["bruto"]["detalhe"] is None
    assert editais["MDF-2025/00011"]["situacao_normalizada"] == "encerrada"  # ata, > 90 dias


def test_extrair_sem_o_detalhe_de_um_ne_falha() -> None:
    fonte, paginas = _coletar(_servidor(PAGINAS_OK))
    with pytest.raises(ErroFonte, match="detalhe ausente"):
        fonte.extrair([p for p in paginas if "cdcompra=846" not in p.url])


def test_sessao_perdida_que_repete_a_pagina_falha() -> None:
    repetida = P2026_1.replace("<td><span>1</span></td>", "<td><span>2</span></td>")
    with pytest.raises(ErroFonte, match="repete a anterior"):
        _coletar(_servidor({**PAGINAS_OK, ("2026", 2): repetida}))


def test_pagina_corrente_diferente_da_pedida_falha() -> None:
    with pytest.raises(ErroFonte, match="pedi a página 2"):
        _coletar(_servidor({**PAGINAS_OK, ("2026", 2): P2026_1}))


def test_paginacao_sem_fim_para_no_limite(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dae, "MAX_PAGINAS", 3)
    paginas = {
        ("2026", n): _pagina(
            "2026", n, [n + 1], [_pe(str(n), f"2026/{n:05}", "26/11/2026 10:00:00", "")]
        )
        for n in range(1, 5)
    }
    with pytest.raises(ErroFonte, match="lista sem fim"):
        _coletar(_servidor(paginas, primeira=paginas[("2026", 1)]))


def test_busca_ignorada_falha() -> None:
    with pytest.raises(ErroFonte, match="exercício '2026'"):
        _coletar(_servidor({**PAGINAS_OK, ("2025", 1): P2026_1}))


def test_exercicio_anterior_vazio_tenta_page_1_e_falha_se_continua_vazio() -> None:
    # A busca feita da página 9 do exercício corrente pode herdar o índice e responder vazia:
    # retrato que aceitasse isso fecharia na reconciliação todo o exercício anterior.
    vazia = LISTA_VAZIA.replace("2031", "2025")
    chamadas: list[httpx.Request] = []
    with pytest.raises(ErroFonte, match="exercício anterior 2025 sem registros"):
        _coletar(_servidor({**PAGINAS_OK, ("2025", 1): vazia}), chamadas)
    eventos = [
        parse_qs(c.content.decode(), keep_blank_values=True).get("__EVENTARGUMENT", [""])[0]
        for c in chamadas
        if c.method == "POST"
    ]
    assert eventos == ["Page$2", "", "Page$1"]  # uma nova tentativa, só uma


def test_exercicio_anterior_vazio_na_busca_e_cheio_no_page_1_segue() -> None:
    vazia = LISTA_VAZIA.replace("2031", "2025")
    servidor = _servidor(PAGINAS_OK)

    def busca_vazia(requisicao: httpx.Request) -> str:
        if b"btnPesquisar" in requisicao.content:
            return vazia
        return servidor(requisicao)

    fonte, paginas = _coletar(busca_vazia)
    assert {e["id_na_fonte"] for e in fonte.extrair(paginas)} >= {"MDF-2025/00011"}


def test_exercicio_corrente_vazio_e_aceito_mas_pagina_2_vazia_nao() -> None:
    # Janeiro: o exercício novo ainda não tem nada; só o corrente pode vir vazio.
    vazia_2026 = LISTA_VAZIA.replace("2031", "2026")
    _, paginas = _coletar(_servidor(PAGINAS_OK, primeira=vazia_2026))
    assert [p.url.rsplit("#", 1)[-1] for p in paginas[:2]] == [
        "exercicio=2026&pagina=1",
        "exercicio=2025&pagina=1",
    ]
    with pytest.raises(ErroFonte, match="página 2 de 2026 sem registros"):
        _coletar(_servidor({**PAGINAS_OK, ("2026", 2): vazia_2026}))


def test_grade_de_outro_exercicio_com_o_campo_certo_falha() -> None:
    # O WebForms devolve o txtNrexer digitado mesmo sem atualizar a grade.
    grade_2027 = _pagina(
        "2026", 2, [1], [_pe("600", "2027/00001", "26/11/2026 16:30:00", "18/12/2026 09:00:00")]
    )
    with pytest.raises(ErroFonte, match="números de outro exercício: 2027/00001"):
        _coletar(_servidor({**PAGINAS_OK, ("2026", 2): grade_2027}))
    with pytest.raises(ErroFonte, match="números de outro exercício"):
        _coletar(_servidor({**PAGINAS_OK, ("2025", 1): P2026_1.replace("'2026'", "'2025'")}))


def test_extrair_confere_o_exercicio_das_paginas_gravadas() -> None:
    fonte = FonteDaeJundiai(relogio=lambda: AGORA)
    gravada = PaginaColetada(f"{URL_LISTA}#exercicio=2025&pagina=2", "html", P2026_2)
    with pytest.raises(ErroFonte, match="exercício '2026'"):
        fonte.extrair([gravada])


def test_detalhe_de_outra_compra_no_retrato_falha() -> None:
    trocados = {**DETALHES, "846": DETALHES["826"]}
    fonte, paginas = _coletar(_servidor(PAGINAS_OK, detalhes=trocados))
    with pytest.raises(ErroFonte, match="pedi o detalhe de 846"):
        fonte.extrair(paginas)


def test_detalhe_com_titulo_de_outra_compra_no_retrato_falha() -> None:
    errado = _detalhe("846", "MODO DE DISPUTA FECHADO - 2026/18 - PMJ", "01/10/2026", [("E", "X")])
    fonte, paginas = _coletar(_servidor(PAGINAS_OK, detalhes={**DETALHES, "846": errado}))
    with pytest.raises(ErroFonte, match="não é de 2026/00017"):
        fonte.extrair(paginas)


def test_detalhe_sem_anexos_no_retrato_falha() -> None:
    vazio = _detalhe("846", "MODO DE DISPUTA FECHADO - 2026/17 - PMJ", "01/10/2026", [])
    fonte, paginas = _coletar(_servidor(PAGINAS_OK, detalhes={**DETALHES, "846": vazio}))
    with pytest.raises(ErroFonte, match="sem nenhum anexo"):
        fonte.extrair(paginas)


def test_pagina_de_bloqueio_para_o_retrato() -> None:
    bloqueio = "<html><head><title>Request Rejected</title></head><body>no</body></html>"
    with pytest.raises(ErroFonte, match="bloqueio"):
        _coletar(_servidor({**PAGINAS_OK, ("2026", 2): bloqueio}))


def test_http_de_erro_no_postback_para_o_retrato() -> None:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        if requisicao.method == "POST":
            return httpx.Response(500, text="Server Error")
        return httpx.Response(200, text=P2026_1)

    fonte = FonteDaeJundiai(relogio=lambda: AGORA)
    with ClienteEducado(
        httpx.Client(transport=httpx.MockTransport(tratar)), dormir=lambda _s: None
    ) as c:
        with pytest.raises(ErroFonte) as erro:
            list(fonte.coletar(c))
    assert erro.value.status == 500


def test_corte_e_de_12_meses_em_brasilia() -> None:
    fonte = FonteDaeJundiai(relogio=lambda: datetime(2027, 1, 1, 2, 0, tzinfo=UTC))
    assert fonte.hoje() == date(2026, 12, 31)  # 23h em Brasília
    assert fonte.corte() == date(2025, 12, 31)


def test_busca_que_herda_a_pagina_da_grade_volta_para_a_1() -> None:
    # Visto em 27/11/2026: a busca de 2025 feita da página 9 de 2026 já vem na página 9.
    p1 = _pagina("2025", 1, [2], [_ne("826", "2025/00011", "16/12/2025 00:00:00")])
    p2 = _pagina("2025", 2, [1], [_pe("487", "2025/00065", "20/12/2025 10:00:00", "")])
    servidor = _servidor({**PAGINAS_OK, ("2025", 1): p1, ("2025", 2): p2})

    def busca_na_pagina_2(requisicao: httpx.Request) -> str:
        if b"btnPesquisar" in requisicao.content:
            return p2
        return servidor(requisicao)

    chamadas: list[httpx.Request] = []
    _, paginas = _coletar(busca_na_pagina_2, chamadas)
    eventos = [
        parse_qs(c.content.decode(), keep_blank_values=True).get("__EVENTARGUMENT", [""])[0]
        for c in chamadas
        if c.method == "POST"
    ]
    assert eventos == ["Page$2", "", "Page$1", "Page$2"]
    assert [p.url.rsplit("#", 1)[-1] for p in paginas[:4]] == [
        "exercicio=2026&pagina=1",
        "exercicio=2026&pagina=2",
        "exercicio=2025&pagina=1",
        "exercicio=2025&pagina=2",
    ]


def test_primeira_pagina_fora_do_lugar_falha() -> None:
    with pytest.raises(ErroFonte, match="pedi a página 1"):
        _coletar(_servidor(PAGINAS_OK, primeira=P2026_2))


# --- PDF do edital: postback de download (aprovado em 28/11/2026, até 5 por rodada) -----------
# No site real o arquivo passa pela identificação do requerente ("Fazer download sem cadastro").

CAPA = [
    "RECEBIMENTO DOS ENVELOPES",
    "DATA: 16 de dezembro de 2026",
    "HORÁRIO: Até as 09:30 horas (horário de Brasília/DF)",
    "SESSÃO PÚBLICA",
    "DATA: 16 de dezembro de 2026",
    "HORÁRIO: Até as 09:30 horas (horário de Brasília/DF)",
]
PDF_OK = pdf_com_texto([CAPA, ["corpo do edital"]])
PDF_AMBIGUO = pdf_com_texto(
    [["SESSÃO PÚBLICA DATA: 16/12/2026 HORÁRIO: 09:30", "SESSÃO PÚBLICA DATA: 17/12/2026"]]
)
SESSAO = datetime(2026, 12, 16, 9, 30)  # Brasília, sem fuso, como as datas da lista
ISO_SESSAO = "2026-12-16T09:30:00-03:00"
CONFERIDO = HOJE.isoformat()  # o relógio dos testes: 27/11/2026


def _detalhe_pdf(
    cd: str, numero: int, anexos: list[tuple[str, str]] | None = None, estado: bool = True
) -> str:
    """Detalhe com o estado do formulário e os links de postback, como o real."""
    anexos = anexos if anexos is not None else [(f"EDITAL {cd}.pdf", "EDITAL DA COMPRA")]
    linhas = "".join(
        f"<tr class='rowtable'><td>{nome}</td><td>{tipo}</td><td>"
        f"<a id='grdArquivos_ctl{i:02}_lnkArquivo' href=\"javascript:__doPostBack("
        f'&#39;grdArquivos$ctl{i:02}$lnkArquivo&#39;,&#39;&#39;)">{nome}   </a></td></tr>'
        for i, (nome, tipo) in enumerate(anexos, start=2)
    )
    campos = (
        f"<input type='hidden' name='__VIEWSTATE' value='vs-det-{cd}'>"
        f"<input type='hidden' name='__EVENTVALIDATION' value='ev-det-{cd}'>"
        if estado
        else ""
    )
    return (
        f"<html><body><form id='form1' method='post' action='./CompraNEWeb.aspx?cdcompra={cd}'>"
        f"{campos}"
        f"<select name='CompraNEMod1$ddlSituacao' id='CompraNEMod1_ddlSituacao' disabled>"
        f"<option selected value='1'>Em Configuracao</option></select>"
        f"<span id='CompraNEMod1_lblTitulo'>MODO DE DISPUTA FECHADO - 2026/{numero} - PMJ</span>"
        f"<span id='CompraNEMod1_lblDsobjeto'>OBRA {cd}</span>"
        f"<span id='CompraNEMod1_lblDtPubl'>01/10/2026</span>"
        f"<table id='grdArquivos'><tr><th>a</th><th>b</th><th>c</th></tr>{linhas}</table>"
        f"</form></body></html>"
    )


# Sete NE abertos (sem ata, publicados há menos de 180 dias), do mais velho ao mais novo.
ABERTOS = [(str(900 + n), 20 + n, f"{n + 1:02}/10/2026 00:00:00") for n in range(7)]
P2026_PDF = _pagina(
    "2026", 1, [], [_ne(cd, f"2026/{numero:05}", inicio) for cd, numero, inicio in ABERTOS]
)
DETALHES_PDF = {**DETALHES, **{cd: _detalhe_pdf(cd, numero) for cd, numero, _ in ABERTOS}}

Resposta = Callable[[httpx.Request], httpx.Response]


def _pdf_ok(cd: str) -> httpx.Response:
    return httpx.Response(
        200,
        content=PDF_OK,
        headers={
            "content-type": "application/pdf",
            "content-disposition": f'attachment; filename="EDITAL {cd}.pdf"',
        },
    )


def _servidor_pdf(
    pdf: Callable[[str], httpx.Response] = _pdf_ok,
    detalhes: dict[str, str] = DETALHES_PDF,
    primeira: str = P2026_PDF,
) -> Resposta:
    """O Compra Eletrônica com o download: o postback `lnkArquivo` devolve o PDF da compra."""
    lista = _servidor({("2025", 1): P2025_1}, primeira=primeira, detalhes=detalhes)

    def responder(requisicao: httpx.Request) -> httpx.Response:
        if _e_download(requisicao):
            return pdf(requisicao.url.params["cdcompra"])
        return httpx.Response(200, text=lista(requisicao))

    return responder


def _coletar_pdf(
    servidor: Resposta,
    datas: dict[tuple[str, str], dict[str, Any]] | None = None,
    chamadas: list[httpx.Request] | None = None,
    pausas: list[float] | None = None,
    baixar: bool = True,
) -> tuple[FonteDaeJundiai, list[PaginaColetada]]:
    feitas = [] if chamadas is None else chamadas
    dormidas = [] if pausas is None else pausas

    def tratar(requisicao: httpx.Request) -> httpx.Response:
        feitas.append(requisicao)
        return servidor(requisicao)

    fonte = FonteDaeJundiai(relogio=lambda: AGORA, datas_edital=datas, baixar_editais=baixar)
    with ClienteEducado(
        httpx.Client(transport=httpx.MockTransport(tratar), follow_redirects=True),
        dormir=dormidas.append,
        marcador_bloqueio=FonteDaeJundiai.marcador_bloqueio,
    ) as cliente:
        return fonte, list(fonte.coletar(cliente))


def _e_download(chamada: httpx.Request) -> bool:
    return chamada.method == "POST" and b"lnkArquivo" in chamada.content


def _downloads(chamadas: list[httpx.Request]) -> list[str]:
    return [c.url.params["cdcompra"] for c in chamadas if _e_download(c)]


def _editais(paginas: list[PaginaColetada]) -> dict[str, dict[str, Any]]:
    """As páginas `#edital=` por cdcompra, já lidas do JSON."""
    lidas = {}
    for pagina in paginas:
        if dae.MARCA_EDITAL in pagina.url:
            assert pagina.formato == "json"
            lidas[pagina.url.split("cdcompra=")[1].split("#")[0]] = json.loads(pagina.texto)
    return lidas


def _entrada(cd: str, data: str | None = ISO_SESSAO, conferido: str | None = CONFERIDO) -> Any:
    return {"arquivo": f"EDITAL {cd}.pdf", "data": data, "conferido_em": conferido}


def _por_cdcompra(editais: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(e["link_origem"]).rsplit("=", 1)[-1]: e for e in editais}


def test_edital_do_detalhe_pega_o_pdf_do_tipo_edital() -> None:
    assert dae.edital_do_detalhe(DETALHE_846) == (
        "MDF 017 26.pdf",
        "grdArquivos$ctl02$lnkArquivo",
    )
    so_planilha = _detalhe_pdf("900", 20, [("P.xls", "PLANILHA"), ("E.doc", "EDITAL DA COMPRA")])
    assert dae.edital_do_detalhe(so_planilha) is None
    retificado = _detalhe_pdf(
        "900",
        20,
        [
            ("E1.pdf", "EDITAL DA COMPRA"),
            ("A.pdf", "ANEXO DA COMPRA"),
            ("E2.pdf", "EDITAL DA COMPRA"),
        ],
    )
    assert dae.edital_do_detalhe(retificado) == ("E2.pdf", "grdArquivos$ctl04$lnkArquivo")


def test_estado_do_formulario_nao_manda_campo_desabilitado() -> None:
    # O navegador não envia o <select disabled> de situação do detalhe (visto no 846 real).
    estado = estado_formulario(DETALHE_846)
    assert "CompraNEMod1$ddlSituacao" not in estado
    assert estado["__VIEWSTATE"] == "viewstate-det-846"


def test_ligado_por_padrao_e_desligado_nao_baixa_nada() -> None:
    assert dae.BAIXAR_EDITAIS_PDF is True  # validado no site real em 28/11/2026
    assert FonteDaeJundiai().baixar_editais is True
    chamadas: list[httpx.Request] = []
    _, paginas = _coletar_pdf(_servidor_pdf(), chamadas=chamadas, baixar=False)
    assert _downloads(chamadas) == [] and _editais(paginas) == {}


def test_download_logo_depois_do_detalhe_com_o_estado_dele_e_teto_de_5_mais_novos() -> None:
    chamadas: list[httpx.Request] = []
    pausas: list[float] = []
    fonte, paginas = _coletar_pdf(_servidor_pdf(), chamadas=chamadas, pausas=pausas)
    novos = [cd for cd, _, _ in reversed(ABERTOS)]  # 906 é o mais novo
    assert _downloads(chamadas) == novos[:5]
    for i, chamada in enumerate(chamadas):
        if not _e_download(chamada):
            continue
        cd = chamada.url.params["cdcompra"]
        anterior = chamadas[i - 1]  # o GET do próprio detalhe, logo antes
        assert anterior.method == "GET" and anterior.url.params["cdcompra"] == cd
        corpo = parse_qs(chamada.content.decode(), keep_blank_values=True)
        assert corpo["__VIEWSTATE"] == [f"vs-det-{cd}"]
        assert corpo["__EVENTVALIDATION"] == [f"ev-det-{cd}"]
        assert corpo["__EVENTTARGET"] == ["grdArquivos$ctl02$lnkArquivo"]
        assert corpo["__EVENTARGUMENT"] == [""]
        assert "CompraNEMod1$ddlSituacao" not in corpo  # disabled
        assert str(chamada.url) == f"{BASE}CompraNEWeb.aspx?cdcompra={cd}"
    assert all(c.headers["User-Agent"].startswith("radar-licitacoes-estudo") for c in chamadas)
    assert pausas == [3.0] * (len(chamadas) - 1)  # cortesia também no download
    assert _editais(paginas) == {cd: _entrada(cd) for cd in novos[:5]}
    editais = _por_cdcompra(fonte.extrair(paginas))
    for cd in novos[:5]:
        assert editais[cd]["data_abertura_proposta"] == SESSAO
        assert editais[cd]["data_encerramento_proposta"] == SESSAO
        assert editais[cd]["bruto"]["detalhe"]["data_sessao_edital"] == _entrada(cd)
    for cd in novos[5:]:  # passaram do teto: ficam para a próxima rodada
        assert editais[cd]["data_encerramento_proposta"] is None
        assert "data_sessao_edital" not in editais[cd]["bruto"]["detalhe"]
    assert "data_sessao_edital" not in editais["826"]["bruto"]["detalhe"]  # com ata: não baixa


def test_cache_nao_baixa_de_novo_e_volta_ao_retrato() -> None:
    datas = {
        ("906", "EDITAL 906.pdf"): _entrada("906", "2026-12-20T10:00:00-03:00", "2026-11-01"),
        ("905", "EDITAL 905.pdf"): _entrada("905", None),  # nulo conferido hoje: não baixa
        ("904", "OUTRO NOME.pdf"): _entrada("904"),  # retificado com outro nome: baixa de novo
        ("903", "EDITAL 903.pdf"): _entrada("903", "2026-12-20T10:00:00", None),  # iso sem fuso
    }
    chamadas: list[httpx.Request] = []
    fonte, paginas = _coletar_pdf(_servidor_pdf(), datas=datas, chamadas=chamadas)
    assert _downloads(chamadas) == ["904", "902", "901", "900"]  # o cache não conta no teto
    assert _editais(paginas)["905"] == _entrada("905", None)
    editais = _por_cdcompra(fonte.extrair(paginas))
    assert editais["906"]["data_encerramento_proposta"] == datetime(2026, 12, 20, 10, 0)
    assert (
        editais["906"]["bruto"]["detalhe"]["data_sessao_edital"] == datas[("906", "EDITAL 906.pdf")]
    )  # a entrada volta igual (conferido_em não muda sem reler)
    assert editais["905"]["data_encerramento_proposta"] is None
    assert editais["905"]["bruto"]["detalhe"]["data_sessao_edital"] == _entrada("905", None)
    assert editais["904"]["data_encerramento_proposta"] == SESSAO
    assert editais["903"]["data_encerramento_proposta"] == datetime(2026, 12, 20, 10, 0)


def test_cache_vencido_rele_o_edital() -> None:
    # Data já passada com o NE ainda aberto, ou nulo, conferidos há DIAS_RECONFERIR ou mais:
    # relê (retificação com o mesmo nome). Conferido há menos: não relê.
    velho = "2026-11-20"  # 7 dias antes de HOJE
    recente = "2026-11-21"
    datas = {
        ("906", "EDITAL 906.pdf"): _entrada("906", "2026-11-25T09:30:00-03:00", velho),
        ("905", "EDITAL 905.pdf"): _entrada("905", None, velho),
        ("904", "EDITAL 904.pdf"): _entrada("904", "2026-11-25T09:30:00-03:00", recente),
        ("903", "EDITAL 903.pdf"): _entrada("903", None, None),  # sem conferido: relê
        ("902", "EDITAL 902.pdf"): {"data": "ontem"},  # ilegível: relê
    }
    chamadas: list[httpx.Request] = []
    fonte, paginas = _coletar_pdf(_servidor_pdf(), datas=datas, chamadas=chamadas)
    assert _downloads(chamadas) == ["906", "905", "903", "902", "901"]
    lidas = _editais(paginas)
    assert lidas["906"] == _entrada("906") and lidas["905"] == _entrada("905")
    assert lidas["904"] == datas[("904", "EDITAL 904.pdf")]
    # O teto adiou o 900: ficou sem página (não estava no cache).
    assert "900" not in lidas
    assert _por_cdcompra(fonte.extrair(paginas))["906"]["data_encerramento_proposta"] == SESSAO


def test_cache_vencido_adiado_pelo_teto_ou_releitura_que_falha_continua_no_retrato() -> None:
    velha = _entrada("900", "2026-11-25T09:30:00-03:00", "2026-11-01")
    datas = {
        ("900", "EDITAL 900.pdf"): velha,
        ("906", "EDITAL 906.pdf"): _entrada("906", "2026-11-25T09:30:00-03:00", "2026-11-01"),
    }

    def falha_906(cd: str) -> httpx.Response:
        return httpx.Response(500, text="erro") if cd == "906" else _pdf_ok(cd)

    chamadas: list[httpx.Request] = []
    _, paginas = _coletar_pdf(_servidor_pdf(falha_906), datas=datas, chamadas=chamadas)
    assert _downloads(chamadas) == ["906", "905", "904", "903", "902"]  # 900 adiado pelo teto
    lidas = _editais(paginas)
    assert lidas["900"] == velha  # adiado: a entrada anterior segue
    assert lidas["906"] == datas[("906", "EDITAL 906.pdf")]  # releitura falhou: idem


def _falhas(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.message == "dae_jundiai_edital_falhou"]


PDF_QUEBRADO = b"%PDF-1.4\nlixo"
NOME_906 = {"content-disposition": 'attachment; filename="EDITAL 906.pdf"'}


@pytest.mark.parametrize(
    ("status", "corpo", "headers", "guarda", "motivo"),
    [
        (500, b"Server Error", {}, False, "HTTP 500"),
        (404, b"Not Found", {}, False, "HTTP 404"),
        (200, b"<html><title>Compra Aberta</title></html>", {}, False, "não é PDF"),
        (200, PDF_QUEBRADO, {}, True, "PDF ilegível"),
        (200, PDF_AMBIGUO, NOME_906, True, "ambígua"),
        (200, pdf_com_texto([["sem data nenhuma"]]), {}, True, "ambígua"),
        (
            200,
            PDF_OK,
            {"content-disposition": "attachment; filename=ANEXO.pdf"},
            False,
            "veio o arquivo 'ANEXO.pdf'",
        ),
    ],
)
def test_falha_do_pdf_nao_derruba_o_retrato(
    status: int,
    corpo: bytes,
    headers: dict[str, str],
    guarda: bool,
    motivo: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def pdf(cd: str) -> httpx.Response:
        if cd == "906":
            return httpx.Response(status, content=corpo, headers=headers)
        return _pdf_ok(cd)

    with caplog.at_level(logging.INFO):
        fonte, paginas = _coletar_pdf(_servidor_pdf(pdf))
    [registro] = _falhas(caplog)
    assert registro.__dict__["fonte"] == "dae_jundiai"
    assert registro.__dict__["cdcompra"] == "906"
    assert motivo in registro.__dict__["motivo"]
    # Nulo que o mesmo arquivo repetiria vai para o cache; rede, HTTP e outro arquivo, não.
    assert _editais(paginas).get("906") == (_entrada("906", None) if guarda else None)
    editais = _por_cdcompra(fonte.extrair(paginas))
    assert len(editais) == 8  # o retrato inteiro
    assert editais["906"]["data_encerramento_proposta"] is None
    assert editais["905"]["data_encerramento_proposta"] == SESSAO


def test_nao_e_pdf_loga_o_titulo_da_resposta(caplog: pytest.LogCaptureFixture) -> None:
    html = b"<html><head><title>  Compra\n Aberta </title></head></html>"
    with caplog.at_level(logging.WARNING):
        _coletar_pdf(_servidor_pdf(lambda _cd: httpx.Response(200, content=html)))
    assert "'Compra Aberta'" in _falhas(caplog)[0].__dict__["motivo"]


def test_nome_do_content_disposition() -> None:
    assert dae.nome_no_content_disposition('attachment; filename="MDF 017 26.pdf"') == (
        "MDF 017 26.pdf"
    )
    assert dae.nome_no_content_disposition("attachment; filename=E.pdf; size=3") == "E.pdf"
    assert (
        dae.nome_no_content_disposition(
            "attachment; filename=x.pdf; filename*=UTF-8''EDITAL%20N%C2%BA%201.pdf"
        )
        == "EDITAL Nº 1.pdf"
    )
    assert dae.nome_no_content_disposition("inline") is None


def test_nome_igual_com_espacos_e_caixa_diferentes_vale() -> None:
    def pdf(cd: str) -> httpx.Response:
        return httpx.Response(
            200,
            content=PDF_OK,
            headers={"content-disposition": f"attachment; filename=edital%20{cd}.PDF"},
        )

    _, paginas = _coletar_pdf(_servidor_pdf(pdf))
    assert _editais(paginas)["906"] == _entrada("906")


def test_erro_de_rede_no_download_nao_derruba_o_retrato(caplog: pytest.LogCaptureFixture) -> None:
    servidor = _servidor_pdf()

    def rede_caiu(requisicao: httpx.Request) -> httpx.Response:
        if _e_download(requisicao):
            raise httpx.ConnectError("caiu", request=requisicao)
        return servidor(requisicao)

    with caplog.at_level(logging.WARNING):
        fonte, paginas = _coletar_pdf(rede_caiu)
    assert len(_falhas(caplog)) == 5 and not _editais(paginas)
    assert len(fonte.extrair(paginas)) == 8


@pytest.mark.parametrize("status", [403, 429])
def test_403_ou_429_no_download_derruba_o_retrato(status: int) -> None:
    with pytest.raises(ErroFonte) as erro:
        _coletar_pdf(_servidor_pdf(lambda _cd: httpx.Response(status, text="no")))
    assert erro.value.status == status


def test_pagina_de_bloqueio_no_download_derruba_o_retrato() -> None:
    bloqueio = "<html><head><title>Access Denied</title></head></html>"
    with pytest.raises(ErroFonte, match="bloqueio"):
        _coletar_pdf(_servidor_pdf(lambda _cd: httpx.Response(200, text=bloqueio)))


def test_redirecionamento_vira_outro_get_com_pausa() -> None:
    # Mesmo com o httpx configurado para seguir, o download não segue na mesma requisição.
    servidor = _servidor_pdf()

    def redireciona(requisicao: httpx.Request) -> httpx.Response:
        if _e_download(requisicao):
            cd = requisicao.url.params["cdcompra"]
            return httpx.Response(302, headers={"location": f"/dae/aberto/Arquivo.aspx?cd={cd}"})
        if requisicao.url.path.endswith("Arquivo.aspx"):
            return _pdf_ok(requisicao.url.params["cd"])
        return servidor(requisicao)

    chamadas: list[httpx.Request] = []
    pausas: list[float] = []
    fonte, paginas = _coletar_pdf(redireciona, chamadas=chamadas, pausas=pausas)
    i = next(i for i, c in enumerate(chamadas) if _e_download(c))
    seguinte = chamadas[i + 1]
    assert seguinte.method == "GET"
    assert str(seguinte.url) == (
        "https://compraeletronica.jundiai.sp.gov.br/dae/aberto/Arquivo.aspx?cd=906"
    )
    assert pausas == [3.0] * (len(chamadas) - 1)  # o GET do redirect também espera
    assert _editais(paginas)["906"] == _entrada("906")


# A página real de 28/11/2026 (cdcompra 846): rádio Profissional/Empresa, CPF/CNPJ vazio e os
# botões "Voltar", "Cadastrar" (`btnPesquisar`) e "Fazer donwload sem cadastro" (`btnPular`,
# com o erro de digitação do site).
IDENTIFICACAO_846 = _html("dae-jundiai-identificacao-846.html")
ARQUIVO = f"{dae.SITE}Janelas/MostrarContent.aspx"


def _identificacao(cd: str) -> str:
    return IDENTIFICACAO_846.replace("cdcompra=846", f"cdcompra={cd}").replace(
        'value="846"', f'value="{cd}"'
    )


def _para_a_identificacao(cd: str) -> httpx.Response:
    destino = f"/dae/aberto/CompraNEIdentificacao.aspx?cdcompra={cd}&sq=1"
    return httpx.Response(302, headers={"location": destino}, text="Object moved")


def _servidor_real(
    sem_cadastro: Callable[[str, dict[str, list[str]]], httpx.Response] | None = None,
    pagina: Callable[[str], str] = _identificacao,
) -> Resposta:
    """Como o site real: 302 para a identificação, o "sem cadastro" dá 302 para o arquivo."""
    lista = _servidor_pdf(_para_a_identificacao)
    ultimo: list[str] = []  # o MostrarContent.aspx serve o arquivo da sessão (último pedido)

    def pular(cd: str, corpo: dict[str, list[str]]) -> httpx.Response:
        assert corpo["btnPular"] == ["Fazer donwload sem cadastro"]
        return httpx.Response(302, headers={"location": "/dae/Janelas/MostrarContent.aspx"})

    def responder(requisicao: httpx.Request) -> httpx.Response:
        caminho = requisicao.url.path
        if caminho.endswith("CompraNEIdentificacao.aspx"):
            cd = requisicao.url.params["cdcompra"]
            if requisicao.method == "GET":
                return httpx.Response(200, text=pagina(cd))
            ultimo.append(cd)
            corpo = parse_qs(requisicao.content.decode(), keep_blank_values=True)
            return (sem_cadastro or pular)(cd, corpo)
        if caminho.endswith("MostrarContent.aspx"):
            assert requisicao.method == "GET"
            resposta = _pdf_ok(ultimo[-1])
            resposta.headers["content-type"] = ".pdf"  # o que o site real manda
            return resposta
        return lista(requisicao)

    return responder


def _pulos(chamadas: list[httpx.Request]) -> list[httpx.Request]:
    return [c for c in chamadas if c.method == "POST" and "Identificacao" in str(c.url)]


def test_dados_sem_cadastro_da_pagina_real() -> None:
    url = f"{BASE}CompraNEIdentificacao.aspx?cdcompra=846&sq=1"
    acao, dados = dae.dados_sem_cadastro(IDENTIFICACAO_846, url)
    assert acao == url  # o action do form2, relativo
    assert dados["btnPular"] == "Fazer donwload sem cadastro"
    assert dados["txtCpf"] == "" and dados["rblTipo"] == "P"  # como vêm, nada preenchido
    assert dados["hdfCdCompraNE"] == "846" and dados["hdfSqAnexo"] == "1"
    assert dados["__VIEWSTATE"] and dados["__EVENTVALIDATION"]
    for outro in ("btnPesquisar", "btnVoltar", "AjaxAlertMod1$btnAjaxAlertOk", "__EVENTTARGET"):
        assert outro not in dados  # nem "Cadastrar", nem "Voltar", nem evento
    assert set(dados) == {
        "__VIEWSTATE",
        "__VIEWSTATEGENERATOR",
        "__EVENTVALIDATION",
        "CheckJavaScript1$hfdVerificaJs",
        "rblTipo",
        "txtCpf",
        "hdfCdCompraNE",
        "hdfSqAnexo",
        "meeCPF_ClientState",
        "meeCNPJ_ClientState",
        "btnPular",
    }  # os 11 campos que a rodada supervisionada de 28/11/2026 mandou


def test_dados_sem_cadastro_de_linkbutton() -> None:
    html = (
        "<form id='f' action='./CompraNEIdentificacao.aspx?cdcompra=9&amp;sq=1'>"
        "<input type='hidden' name='__VIEWSTATE' value='vs'>"
        "<a href=\"javascript:__doPostBack('lnkCadastrar','')\">Cadastrar</a>"
        "<a href=\"javascript:__doPostBack('lnkSem','')\">Fazer download sem cadastro</a></form>"
    )
    _, dados = dae.dados_sem_cadastro(html, f"{BASE}CompraNEIdentificacao.aspx?cdcompra=9&sq=1")
    assert dados == {"__VIEWSTATE": "vs", "__EVENTTARGET": "lnkSem", "__EVENTARGUMENT": ""}


@pytest.mark.parametrize(
    ("pagina", "motivo"),
    [
        (
            lambda cd: (
                _identificacao(cd)
                .replace('name="btnPular"', 'name="btnOutro"')
                .replace("sem cadastro", "agora")
            ),
            "sem o botão",
        ),
        (lambda cd: _identificacao(cd).replace('name="__VIEWSTATE"', 'name="x"'), "__VIEWSTATE"),
        (lambda cd: _identificacao(cd).replace('id="txtCpf"', 'id="txtCpf" value="1"'), "CPF"),
        (lambda _cd: "<html><body>sem formulário</body></html>", "sem formulário"),
    ],
)
def test_identificacao_sem_como_pular_para_os_downloads_da_rodada(
    pagina: Callable[[str], str], motivo: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Sem o botão aprovado (ou com algo preenchido): nada é enviado, não tenta outro edital na
    # rodada e não guarda nada.
    chamadas: list[httpx.Request] = []
    datas = {("900", "EDITAL 900.pdf"): _entrada("900", None, "2026-01-01")}  # vencida
    with caplog.at_level(logging.INFO):
        fonte, paginas = _coletar_pdf(_servidor_real(pagina=pagina), datas=datas, chamadas=chamadas)
    assert _downloads(chamadas) == ["906"] and _pulos(chamadas) == []
    falha = _falhas(caplog)[0].__dict__["motivo"]
    assert "identificação" in falha and motivo in falha
    assert _editais(paginas) == {"900": datas[("900", "EDITAL 900.pdf")]}  # a anterior segue
    resumo = next(r for r in caplog.records if r.message == "dae_jundiai_editais_pdf")
    assert resumo.__dict__["identificacao"] is True
    assert len(fonte.extrair(paginas)) == 8


def test_download_sem_cadastro_como_no_site_real() -> None:
    # A rodada supervisionada de 28/11/2026: postback do arquivo → 302 identificação → GET dela
    # → postback "Fazer download sem cadastro" → 302 MostrarContent.aspx → GET do PDF.
    chamadas: list[httpx.Request] = []
    pausas: list[float] = []
    fonte, paginas = _coletar_pdf(_servidor_real(), chamadas=chamadas, pausas=pausas)
    novos = [cd for cd, _, _ in reversed(ABERTOS)]
    assert _downloads(chamadas) == novos[:5]
    i = next(i for i, c in enumerate(chamadas) if _e_download(c))
    passos = [(c.method, str(c.url)) for c in chamadas[i - 1 : i + 4]]
    identificacao = f"{BASE}CompraNEIdentificacao.aspx?cdcompra=906&sq=1"
    assert passos == [
        ("GET", f"{BASE}CompraNEWeb.aspx?cdcompra=906"),
        ("POST", f"{BASE}CompraNEWeb.aspx?cdcompra=906"),
        ("GET", identificacao),
        ("POST", identificacao),
        ("GET", ARQUIVO),
    ]
    corpo = parse_qs(chamadas[i + 2].content.decode(), keep_blank_values=True)
    assert corpo["btnPular"] == ["Fazer donwload sem cadastro"] and corpo["txtCpf"] == [""]
    assert "btnPesquisar" not in corpo and corpo["hdfCdCompraNE"] == ["906"]
    assert len(_pulos(chamadas)) == 5  # um por edital
    assert pausas == [3.0] * (len(chamadas) - 1)  # cortesia em cada passo
    assert all(c.headers["User-Agent"].startswith("radar-licitacoes-estudo") for c in chamadas)
    assert _editais(paginas) == {cd: _entrada(cd) for cd in novos[:5]}
    assert _por_cdcompra(fonte.extrair(paginas))["906"]["data_encerramento_proposta"] == SESSAO


def test_sem_cadastro_que_responde_o_pdf_direto_vale() -> None:
    def direto(cd: str, _corpo: dict[str, list[str]]) -> httpx.Response:
        return _pdf_ok(cd)

    chamadas: list[httpx.Request] = []
    _, paginas = _coletar_pdf(_servidor_real(direto), chamadas=chamadas)
    assert _editais(paginas)["906"] == _entrada("906")
    assert not any(c.url.path.endswith("MostrarContent.aspx") for c in chamadas)


def test_de_volta_a_identificacao_depois_de_pular_para_a_rodada(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def de_volta(cd: str, _corpo: dict[str, list[str]]) -> httpx.Response:
        return httpx.Response(200, text=_identificacao(cd))

    chamadas: list[httpx.Request] = []
    with caplog.at_level(logging.WARNING):
        fonte, paginas = _coletar_pdf(_servidor_real(de_volta), chamadas=chamadas)
    assert _downloads(chamadas) == ["906"] and len(_pulos(chamadas)) == 1  # não insiste
    assert "de volta à identificação" in _falhas(caplog)[0].__dict__["motivo"]
    assert _editais(paginas) == {} and len(fonte.extrair(paginas)) == 8


@pytest.mark.parametrize(
    ("destino", "motivo"),
    [
        ("https://outro.example/edital.pdf", "fora do site"),
        ("https://compraeletronica.jundiai.sp.gov.br.evil/dae/x.pdf", "fora do site"),
        ("http://compraeletronica.jundiai.sp.gov.br/dae/x.pdf", "fora do site"),  # sem https
        ("/dae/aberto/Volta.aspx", "passos"),  # redireciona para si mesmo sem fim
        ("http://[x", "erro inesperado (ValueError"),  # o urljoin não aceita
    ],
)
def test_redirecionamento_estranho_e_falha_sem_cache(
    destino: str, motivo: str, caplog: pytest.LogCaptureFixture
) -> None:
    def estranho(_cd: str, _corpo: dict[str, list[str]]) -> httpx.Response:
        return httpx.Response(302, headers={"location": destino})

    servidor = _servidor_real(estranho)

    def responder(requisicao: httpx.Request) -> httpx.Response:
        if requisicao.url.path.endswith("Volta.aspx"):
            return httpx.Response(302, headers={"location": destino})
        return servidor(requisicao)

    chamadas: list[httpx.Request] = []
    with caplog.at_level(logging.WARNING):
        _, paginas = _coletar_pdf(responder, chamadas=chamadas)
    assert motivo in _falhas(caplog)[0].__dict__["motivo"]
    assert all(c.url.host == "compraeletronica.jundiai.sp.gov.br" for c in chamadas)
    assert "906" not in _editais(paginas)  # não se guarda: tenta de novo na próxima rodada
    if motivo == "passos":  # 302 identificação, GET, pulo, e mais 2 GET até o teto de 4 passos
        assert sum(c.url.path.endswith("Volta.aspx") for c in chamadas) == 5 * 2


CONTROLE = f"{dae.SITE}aberto/Arq\x01uivo.aspx"  # passa no prefixo; o httpx recusa (InvalidURL)


def _com_action(action: str) -> Callable[[str], str]:
    def pagina(cd: str) -> str:
        original = f'action="./CompraNEIdentificacao.aspx?cdcompra={cd}&amp;sq=1"'
        assert original in _identificacao(cd)
        return _identificacao(cd).replace(original, f'action="{action}"')

    return pagina


@pytest.mark.parametrize(
    ("servidor", "motivo"),
    [
        (lambda: _servidor_real(pagina=_com_action(CONTROLE)), "erro inesperado (InvalidURL"),
        (
            lambda: _servidor_real(
                lambda _cd, _corpo: httpx.Response(302, headers={"location": CONTROLE})
            ),
            "Invalid URL in location header",  # o httpx já recusa: RemoteProtocolError
        ),
        (
            lambda: _servidor_real(pagina=_com_action("https://outro.example/x.aspx")),
            "formulário da identificação fora do site",
        ),
    ],
)
def test_url_malformada_ou_fora_do_site_e_falha_sem_cache(
    servidor: Callable[[], Resposta], motivo: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Uma URL ruim no meio do caminho é falha do PDF: nunca derruba o retrato.
    chamadas: list[httpx.Request] = []
    with caplog.at_level(logging.WARNING):
        fonte, paginas = _coletar_pdf(servidor(), chamadas=chamadas)
    falhas = _falhas(caplog)
    assert len(falhas) == 5 and all(motivo in f.__dict__["motivo"] for f in falhas)
    assert all(c.url.host == "compraeletronica.jundiai.sp.gov.br" for c in chamadas)
    assert _editais(paginas) == {}  # não se guarda: tenta de novo na próxima rodada
    assert len(fonte.extrair(paginas)) == 8


def test_botao_so_com_o_nome_e_outro_rotulo_nao_e_clicado(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # O `btnPular` renomeado para outra coisa não é o botão aprovado: nada é enviado.
    def pagina(cd: str) -> str:
        return _identificacao(cd).replace("Fazer donwload sem cadastro", "Cadastrar e baixar")

    chamadas: list[httpx.Request] = []
    with caplog.at_level(logging.WARNING):
        _coletar_pdf(_servidor_real(pagina=pagina), chamadas=chamadas)
    assert _pulos(chamadas) == [] and _downloads(chamadas) == ["906"]
    assert "sem o botão" in _falhas(caplog)[0].__dict__["motivo"]


@pytest.mark.parametrize("status", [403, 429])
def test_403_ou_429_na_identificacao_derruba_o_retrato(status: int) -> None:
    def recusa(_cd: str, _corpo: dict[str, list[str]]) -> httpx.Response:
        return httpx.Response(status, text="no")

    with pytest.raises(ErroFonte) as erro:
        _coletar_pdf(_servidor_real(recusa))
    assert erro.value.status == status


def test_content_length_acima_do_teto_para_antes_de_ler(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dae, "MAX_BYTES_PDF", 1000)
    lidos: list[int] = []

    def grande(cd: str) -> httpx.Response:
        def corpo() -> Any:
            for _ in range(100):
                lidos.append(1)
                yield b"x" * 1000

        cabecalho = {"content-length": "100000"} if cd == "906" else {}
        return httpx.Response(200, content=corpo(), headers=cabecalho)

    fonte, paginas = _coletar_pdf(_servidor_pdf(grande))
    lidas = _editais(paginas)
    assert lidas["906"] == _entrada("906", None)  # grande demais: nulo guardado
    assert lidas["905"] == _entrada("905", None)  # sem Content-Length: parou no streaming
    assert len(lidos) <= 5 * 2  # nenhum download leu o corpo inteiro (100 partes)
    assert len(fonte.extrair(paginas)) == 8


def test_detalhe_sem_viewstate_isola_a_falha(caplog: pytest.LogCaptureFixture) -> None:
    sem_estado = {**DETALHES_PDF, "906": _detalhe_pdf("906", 26, estado=False)}
    chamadas: list[httpx.Request] = []
    with caplog.at_level(logging.WARNING):
        fonte, paginas = _coletar_pdf(_servidor_pdf(detalhes=sem_estado), chamadas=chamadas)
    assert "906" not in _downloads(chamadas)
    assert "__VIEWSTATE" in _falhas(caplog)[0].__dict__["motivo"]
    assert "906" not in _editais(paginas) and len(fonte.extrair(paginas)) == 8


def test_linha_sem_data_inicial_fica_por_ultimo() -> None:
    linhas = [_ne(cd, f"2026/{numero:05}", inicio) for cd, numero, inicio in ABERTOS]
    linhas[6] = _ne("906", "2026/00026", "")  # o "mais novo" sem data
    chamadas: list[httpx.Request] = []
    _coletar_pdf(_servidor_pdf(primeira=_pagina("2026", 1, [], linhas)), chamadas=chamadas)
    assert _downloads(chamadas) == ["905", "904", "903", "902", "901"]


def test_ne_que_nao_esta_aberto_nao_baixa() -> None:
    com_ata = {
        cd: _detalhe_pdf(cd, numero, [(f"E{cd}.pdf", "EDITAL DA COMPRA"), ("A.pdf", "ATA")])
        for cd, numero, _ in ABERTOS
    }
    chamadas: list[httpx.Request] = []
    _coletar_pdf(_servidor_pdf(detalhes={**DETALHES, **com_ata}), chamadas=chamadas)
    assert _downloads(chamadas) == []


def test_pdf_grande_demais_fica_nulo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dae, "MAX_BYTES_PDF", 100)
    with pytest.raises(dae.FalhaEdital, match="grande demais") as falha:
        dae.texto_do_pdf(PDF_OK)
    assert falha.value.guardar


def test_so_as_3_primeiras_paginas_do_pdf_sao_lidas() -> None:
    texto = dae.texto_do_pdf(pdf_com_texto([["p1"], ["p2"], ["p3"], CAPA]))
    assert "p3" in texto and "SESS" not in texto


@pytest.mark.skipif(not hasattr(signal, "setitimer"), reason="sem SIGALRM (Windows)")
def test_leitura_do_pdf_tem_limite_de_tempo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dae, "LIMITE_PDF_S", 0.05)

    class LentoQueEngoleExcecao:
        # Como o pypdf: `except Exception` por dentro. O limite tem de passar por ele.
        def __init__(self, *_: object) -> None:
            for _ in range(20):
                try:
                    time.sleep(0.1)
                except Exception:
                    pass

    monkeypatch.setattr(dae, "PdfReader", LentoQueEngoleExcecao)
    with pytest.raises(dae.FalhaEdital, match="demorado demais") as falha:
        dae.texto_do_pdf(PDF_OK)
    assert falha.value.guardar


def test_tempo_esgotado_vira_falha_do_pdf_guardada(monkeypatch: pytest.MonkeyPatch) -> None:
    # Em qualquer plataforma: a exceção do limite (não é `Exception`) vira `FalhaEdital`.
    def estoura(*_: object) -> None:
        raise dae.TempoEsgotadoPdf("leitura passou de 30.0 s")

    monkeypatch.setattr(dae, "PdfReader", estoura)
    assert not issubclass(dae.TempoEsgotadoPdf, Exception)
    with pytest.raises(dae.FalhaEdital, match="demorado demais") as falha:
        dae.texto_do_pdf(PDF_OK)
    assert falha.value.guardar


def test_limite_de_tempo_e_inocuo_onde_nao_ha_sinal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(signal, "setitimer", raising=False)
    assert "SESS" in dae.texto_do_pdf(PDF_OK)


def test_pagina_de_edital_gravada_ilegivel_falha_no_extrair() -> None:
    fonte, paginas = _coletar_pdf(_servidor_pdf())
    for texto in ("x", '{"arquivo": "outro.pdf", "data": null}', '{"arquivo": "E.pdf", "data": 1}'):
        url = f"{BASE}CompraNEWeb.aspx?cdcompra=906#edital=E.pdf"
        quebrada = PaginaColetada(url, "json", texto)
        with pytest.raises(ErroFonte, match="página de edital ilegível"):
            fonte.extrair([*paginas, quebrada])


# --- adiamento publicado em aviso -------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "tipo"),
    [
        ("Aviso de Adiamento _ MDF 17 26.pdf", "adiamento"),
        ("AVISO DE ADIAMENTO DA SESSÃO PÚBLICA", "adiamento"),
        ("Prorrogação da data de abertura _ MDA 03 26.pdf", "adiamento"),
        ("PRORROGACAO DO PRAZO DE ENTREGA DAS PROPOSTAS", "adiamento"),
        ("Nova data - MDF 18 26.pdf", "adiamento"),
        ("Remarcação da sessão", "adiamento"),
        ("Sessão redesignada", "adiamento"),
        ("SUSP MDA 02 26.pdf", "adiamento"),
        ("Aviso de suspensão do certame", "adiamento"),
        ("Licitação suspensa por impugnação", "adiamento"),  # suspensão continua suspensão
        ("Adiamento da sessão em razão de impugnação ao edital", "adiamento"),
        # Impugnação ou esclarecimento ao lado de um adiamento explícito da sessão
        ("Resposta à impugnação e adiamento da sessão", "adiamento"),
        ("Resposta à impugnação e remarcação da sessão _ MDF 17 26.pdf", "adiamento"),
        ("Esclarecimento e redesignação da sessão pública", "adiamento"),
        ("Resposta ao recurso - sessão adiada", "adiamento"),
        ("Resposta à impugnação e prorrogação da sessão pública", "adiamento"),
        ("Impugnação acolhida - nova data da sessão", "adiamento"),
        ("Impugnação procedente - prorrogação da data de abertura", "adiamento"),
        ("Sessão adiada devido ao pedido de esclarecimento", "adiamento"),
        # Retomada: desfaz a suspensão ou o adiamento anterior
        ("Revogação da suspensão - retomada do certame", "retomada"),
        ("REVOGACAO_DA_SUSPENSAO MDA 02 26.pdf", "retomada"),
        ("Aviso de retomada da sessão pública", "retomada"),
        ("Republicação do aviso de licitação", "retomada"),
        ("Reabertura do certame", "retomada"),
        ("Levantamento da suspensão", "retomada"),
        # Falsos positivos a evitar
        ("Aviso de licitação _ MDF 17 26.pdf", None),
        ("AVISO DE LICITACAO - PUBLICACAO DO EDITAL", None),
        ("Ata da sessão pública", None),
        ("Resultado do julgamento das propostas", None),
        ("Resultado final e homologação", None),
        ("Esclarecimento _ MDF 17 26.pdf", None),
        ("ERRATA _ MDF 17 26.pdf", None),
        ("Prorrogação do contrato 12/2025", None),
        ("Prorrogação da vigência da ata de registro de preços", None),
        ("Prorrogação do prazo de impugnação", None),
        ("Prorrogação do prazo para pedidos de esclarecimento _ MDF 17 26.pdf", None),
        ("Prazo para esclarecimentos prorrogado para 03/12/2026 às 17h00", None),
        ("Prorrogação do prazo de recurso", None),
        ("Nova data para envio de perguntas", None),
        ("Reabertura do prazo de impugnação", None),
        ("Sessão não suspensa - mantida a data", None),
        ("Edital sem adiamento", None),
        ("Adiantamento de pagamento", None),
        ("Revogacao _ MDA 02 26.pdf", None),
    ],
)
def test_tipo_de_aviso(texto: str, tipo: str | None) -> None:
    assert dae.tipo_de_aviso(texto) == tipo
    assert dae.aviso_de_adiamento(texto) is (tipo == "adiamento")


def _brasilia(*partes: int) -> datetime:
    return datetime(*partes, tzinfo=dae.FUSO)  # type: ignore[misc]


@pytest.mark.parametrize(
    ("texto", "data"),
    [
        (
            "Aviso de adiamento - sessão adiada para o dia 15/12/2026 às 09h30",
            _brasilia(2026, 12, 15, 9, 30),
        ),
        (
            "PRORROGAÇÃO - NOVA DATA: 18 de dezembro de 2026, HORÁRIO: 10:00",
            _brasilia(2026, 12, 18, 10, 0),
        ),
        (
            # A data antiga também aparece: só a da nova marcação conta.
            "A sessão pública marcada para 01/12/2026 às 09h30 fica remarcada para"
            " 10/12/2026 às 14h00",
            _brasilia(2026, 12, 10, 14, 0),
        ),
        ("Retomada da sessão: retomada para o dia 20/12/2026 às 09h00", _brasilia(2026, 12, 20, 9)),
        ("Aviso de adiamento _ MDF 17 26.pdf", None),  # sem data
        ("Adiada para o dia 15/12/2026", None),  # sem hora: nunca chuta
        ("Nova data 15/12/2026 às 9h30; ou nova data 16/12/2026 às 9h30", None),  # ambígua
        ("SUSP MDA 02 26.pdf", None),
        ("Suspensa a sessão marcada para o dia 01/12/2026 às 09h30", None),  # data antiga
        ("Adiada para o dia 31/02/2026 às 09h30", None),  # data inválida
        # A hora é da data antiga (entre parênteses, "antes", "anteriormente"): sem hora, nula.
        ("Adiada para 10/12/2026 (antes 01/12/2026 às 9h30)", None),
        ("Adiada para 10/12 (antes 01/12 às 9h30)", None),
        ("Adiada para 10/12/2026, anteriormente prevista às 9h30", None),
        ("Adiada para 10/12/2026, antes 01/12/2026 às 9h30", None),
        ("Adiada para 10/12/2026 às 14h00 (antes 01/12/2026 às 9h30)", _brasilia(2026, 12, 10, 14)),
    ],
)
def test_data_no_aviso(texto: str, data: datetime | None) -> None:
    assert dae.data_no_aviso(texto) == data


def _detalhe_com(*anexos: tuple[str, str]) -> Detalhe:
    return Detalhe(
        titulo="MODO DE DISPUTA FECHADO - 2026/17 - PMJ",
        objeto="OBRA",
        situacao_sistema="Em Configuracao",
        publicacao=datetime(2026, 10, 1),
        anexos=[{"nome": nome, "tipo": tipo, "arquivo": nome} for nome, tipo in anexos],
    )


ADIADA_05_12 = "Aviso de adiamento - adiada para o dia 05/12/2026 às 09h30"


def test_adiamento_so_depois_do_ultimo_edital_e_o_ultimo_vale() -> None:
    antes = _detalhe_com(
        (ADIADA_05_12, "AVISO"),
        ("EDITAL RETIFICADO MDF 17 26.pdf", "EDITAL DA COMPRA"),  # o edital novo manda
    )
    assert dae.adiamento_no_detalhe(antes) is None
    dois = _detalhe_com(
        ("MDF 017 26.pdf", "EDITAL DA COMPRA"),
        (ADIADA_05_12, "AVISO"),
        ("Aviso de licitação _ MDF 17 26.pdf", "AVISO"),
        ("Prorrogação - nova data: 12/12/2026 às 10h00", "AVISO"),
    )
    assert dae.adiamento_no_detalhe(dois) == dae.Adiamento(
        aviso="Prorrogação - nova data: 12/12/2026 às 10h00", data=_brasilia(2026, 12, 12, 10)
    )
    suspenso = _detalhe_com(
        ("MDF 017 26.pdf", "EDITAL DA COMPRA"),
        (ADIADA_05_12, "AVISO"),
        ("SUSP MDF 17 26.pdf", "AVISO"),  # suspensa depois: a data anterior não vale mais
    )
    assert dae.adiamento_no_detalhe(suspenso) == dae.Adiamento("SUSP MDF 17 26.pdf", None)


def test_tipos_de_outra_etapa_nao_mudam_a_data() -> None:
    detalhe = _detalhe_com(
        ("MDF 017 26.pdf", "EDITAL DA COMPRA"),
        ("Prorrogação - nova data: 12/12/2026 às 10h00", "ESCLARECIMENTOS"),
        ("Adiada para o dia 12/12/2026 às 10h00", "ERRATA"),
        ("SUSPENSÃO - nova data 12/12/2026 às 10h00", "IMPUGNAÇÃO"),
        ("Aviso de adiamento", "RECURSO"),
    )
    assert dae.adiamento_no_detalhe(detalhe) is None


def test_retomada_depois_da_suspensao_desfaz() -> None:
    sem_data = _detalhe_com(
        ("MDF 017 26.pdf", "EDITAL DA COMPRA"),
        ("SUSP MDF 17 26.pdf", "AVISO"),
        ("Revogação da suspensão MDF 17 26.pdf", "AVISO"),
    )
    retomada = dae.adiamento_no_detalhe(sem_data)
    assert retomada == dae.Adiamento("Revogação da suspensão MDF 17 26.pdf", None, retomada=True)
    capa = datetime(2026, 12, 16, 9, 30)
    assert dae.prazo_com_aviso(capa, retomada) == (capa, False)  # volta a capa
    com_data = _detalhe_com(
        ("MDF 017 26.pdf", "EDITAL DA COMPRA"),
        ("SUSP MDF 17 26.pdf", "AVISO"),
        ("Aviso de retomada - retomada para o dia 20/12/2026 às 09h00", "AVISO"),
    )
    assert dae.prazo_com_aviso(capa, dae.adiamento_no_detalhe(com_data)) == (
        datetime(2026, 12, 20, 9, 0),
        False,
    )
    # Suspensa de novo depois da retomada: a suspensão é a última e manda.
    de_novo = _detalhe_com(*[(a["nome"], a["tipo"]) for a in sem_data.anexos], ("SUSP 2", "AVISO"))
    assert dae.prazo_com_aviso(capa, dae.adiamento_no_detalhe(de_novo)) == (None, True)


CAPA_AVISOS = datetime(2026, 12, 1, 9, 30)  # a data da capa, anterior aos adiamentos


@pytest.mark.parametrize(
    ("avisos", "prazo"),
    [
        # Retomada sem data depois de adiamento com data: vale a data do adiamento.
        (
            [(ADIADA_05_12, "AVISO"), ("Republicação do aviso _ MDF 17 26.pdf", "AVISO")],
            datetime(2026, 12, 5, 9, 30),
        ),
        # Adiamento com data, suspensão, retomada sem data: a data do adiamento, não a capa.
        (
            [(ADIADA_05_12, "AVISO"), ("SUSP MDF 17 26.pdf", "AVISO"), ("Retomada", "AVISO")],
            datetime(2026, 12, 5, 9, 30),
        ),
        # Data do aviso anterior antes da capa (capa mais nova): a capa.
        (
            [
                ("Adiada para o dia 20/11/2026 às 09h30", "AVISO"),
                ("Revogação da suspensão", "AVISO"),
            ],
            CAPA_AVISOS,
        ),
        # Duas datas: a mais recente publicada.
        (
            [
                (ADIADA_05_12, "AVISO"),
                ("Nova data: 12/12/2026 às 10h00", "AVISO"),
                ("SUSP", "AVISO"),
                ("Reabertura do certame", "AVISO"),
            ],
            datetime(2026, 12, 12, 10, 0),
        ),
        # Sem aviso com data antes: a capa.
        ([("SUSP", "AVISO"), ("Retomada", "AVISO")], CAPA_AVISOS),
    ],
)
def test_retomada_sem_data_fica_com_a_sessao_conhecida_mais_recente(
    avisos: list[tuple[str, str]], prazo: datetime
) -> None:
    detalhe = _detalhe_com(("MDF 017 26.pdf", "EDITAL DA COMPRA"), *avisos)
    assert dae.prazo_com_aviso(CAPA_AVISOS, dae.adiamento_no_detalhe(detalhe)) == (prazo, False)


def test_retomada_sem_data_sem_capa_usa_a_data_anterior() -> None:
    detalhe = _detalhe_com(
        ("MDF.pdf", "EDITAL DA COMPRA"), (ADIADA_05_12, "AVISO"), ("Retomada", "AVISO")
    )
    assert dae.prazo_com_aviso(None, dae.adiamento_no_detalhe(detalhe)) == (
        datetime(2026, 12, 5, 9, 30),
        False,
    )


def test_sem_aviso_de_adiamento_nas_amostras_reais() -> None:
    # 846: errata e esclarecimento; 843: atas.
    assert dae.adiamento_no_detalhe(ler_detalhe(DETALHE_846, "846")) is None
    assert dae.adiamento_no_detalhe(ler_detalhe(DETALHE_843, "843")) is None
    ata = _detalhe_com(("MDF.pdf", "EDITAL DA COMPRA"), ("ATA de suspensão da sessão", "ATA"))
    assert dae.adiamento_no_detalhe(ata) is None
    # 841: SUSP e Revogacao como AVISO depois do edital (encerrada pela revogação).
    assert dae.adiamento_no_detalhe(ler_detalhe(DETALHE_841, "841")) == dae.Adiamento(
        "SUSP MDA 02 26.pdf", None
    )


TIPO_EDITAL = "EDITAL DA COMPRA"


def _coletar_com_avisos(
    avisos: list[tuple[str, str]],
    datas: dict[tuple[str, str], dict[str, Any]] | None = None,
    chamadas: list[httpx.Request] | None = None,
) -> tuple[FonteDaeJundiai, list[PaginaColetada]]:
    """O NE 906 com o edital (capa: 16/12/2026 09:30) e os anexos `avisos` depois dele."""
    anexos = [("EDITAL 906.pdf", TIPO_EDITAL), *avisos]
    detalhes = {**DETALHES_PDF, "906": _detalhe_pdf("906", 26, anexos)}
    return _coletar_pdf(_servidor_pdf(detalhes=detalhes), datas=datas, chamadas=chamadas)


def _extrair_com_avisos(
    avisos: list[tuple[str, str]], caplog: pytest.LogCaptureFixture
) -> dict[str, Any]:
    fonte, paginas = _coletar_com_avisos(avisos)
    with caplog.at_level(logging.WARNING, logger="radar.coleta.dae_jundiai"):
        return _por_cdcompra(fonte.extrair(paginas))["906"]


def test_aviso_de_adiamento_com_data_manda_sobre_a_capa(caplog: pytest.LogCaptureFixture) -> None:
    chamadas: list[httpx.Request] = []
    fonte, paginas = _coletar_com_avisos(
        [("Aviso de adiamento - adiada para o dia 08/01/2027 às 09h30.pdf", "AVISO")],
        chamadas=chamadas,
    )
    assert "906" not in _downloads(chamadas)  # a capa não mudaria o prazo: não baixa
    with caplog.at_level(logging.WARNING, logger="radar.coleta.dae_jundiai"):
        edital = _por_cdcompra(fonte.extrair(paginas))["906"]
    assert edital["data_abertura_proposta"] == datetime(2027, 1, 8, 9, 30)
    assert edital["data_encerramento_proposta"] == datetime(2027, 1, 8, 9, 30)
    assert edital["situacao_normalizada"] == "aberta"
    assert edital["situacao_original"] == "Sem ata (sessão por realizar)"
    detalhe = edital["bruto"]["detalhe"]
    assert "data_sessao_edital" not in detalhe
    assert detalhe["adiamento"] == {
        "aviso": "Aviso de adiamento - adiada para o dia 08/01/2027 às 09h30.pdf",
        "data": "2027-01-08T09:30:00-03:00",
        "retomada": False,
        "data_anterior": None,
    }
    assert "dae_jundiai_adiamento_sem_data" not in caplog.text


def test_aviso_com_data_nao_rele_o_cache_vencido() -> None:
    vencido = {
        ("906", "EDITAL 906.pdf"): _entrada("906", "2026-11-01T09:30:00-03:00", "2026-11-01")
    }
    chamadas: list[httpx.Request] = []
    _, paginas = _coletar_com_avisos(
        [("Nova data: 08/01/2027 às 09h30", "AVISO")], datas=vencido, chamadas=chamadas
    )
    assert "906" not in _downloads(chamadas)
    assert _editais(paginas)["906"] == vencido[("906", "EDITAL 906.pdf")]  # o cache fica


def test_aviso_de_adiamento_sem_data_fica_a_confirmar(caplog: pytest.LogCaptureFixture) -> None:
    edital = _extrair_com_avisos([("Aviso de Adiamento _ MDF 26 26.pdf", "AVISO")], caplog)
    assert edital["data_encerramento_proposta"] is None
    assert edital["data_abertura_proposta"] is None
    assert edital["situacao_normalizada"] == "aberta"
    assert edital["situacao_original"] == SITUACAO_DATA_A_CONFIRMAR  # o sinal para a lista
    assert edital["bruto"]["detalhe"]["adiamento"] == {
        "aviso": "Aviso de Adiamento _ MDF 26 26.pdf",
        "data": None,
        "retomada": False,
        "data_anterior": None,
    }
    assert edital["bruto"]["detalhe"]["data_sessao_edital"] == _entrada("906")  # cache intacto
    registro = next(r for r in caplog.records if r.message == "dae_jundiai_adiamento_sem_data")
    assert registro.__dict__["cdcompra"] == "906"


def test_suspensao_sem_data_fica_a_confirmar_e_situacao_e_a_da_inferencia(
    caplog: pytest.LogCaptureFixture,
) -> None:
    edital = _extrair_com_avisos([("SUSP MDF 26 26.pdf", "AVISO")], caplog)
    assert edital["data_encerramento_proposta"] is None
    assert edital["situacao_normalizada"] == "aberta"
    assert edital["situacao_original"] == SITUACAO_DATA_A_CONFIRMAR
    assert "dae_jundiai_adiamento_sem_data" in caplog.text


def test_suspensao_e_revogacao_encerra_sem_o_sinal(caplog: pytest.LogCaptureFixture) -> None:
    edital = _extrair_com_avisos([("SUSP.pdf", "AVISO"), ("Revogacao.pdf", "AVISO")], caplog)
    assert edital["situacao_normalizada"] == "encerrada"
    assert edital["situacao_original"] != SITUACAO_DATA_A_CONFIRMAR
    assert "dae_jundiai_adiamento_sem_data" not in caplog.text


def test_retomada_sem_data_volta_a_capa(caplog: pytest.LogCaptureFixture) -> None:
    edital = _extrair_com_avisos(
        [("SUSP MDF 26 26.pdf", "AVISO"), ("Revogação da suspensão MDF 26 26.pdf", "AVISO")],
        caplog,
    )
    assert edital["data_encerramento_proposta"] == SESSAO
    assert edital["situacao_original"] == "Sem ata (sessão por realizar)"
    assert edital["bruto"]["detalhe"]["adiamento"]["retomada"] is True


def test_retomada_sem_data_depois_de_adiamento_com_data_no_retrato(
    caplog: pytest.LogCaptureFixture,
) -> None:
    edital = _extrair_com_avisos(
        [
            ("Aviso de adiamento - adiada para o dia 08/01/2027 às 09h30", "AVISO"),
            ("SUSP MDF 26 26.pdf", "AVISO"),
            ("Retomada do certame MDF 26 26.pdf", "AVISO"),
        ],
        caplog,
    )
    assert edital["data_encerramento_proposta"] == datetime(2027, 1, 8, 9, 30)  # não a capa
    assert edital["bruto"]["detalhe"]["adiamento"] == {
        "aviso": "Retomada do certame MDF 26 26.pdf",
        "data": None,
        "retomada": True,
        "data_anterior": "2027-01-08T09:30:00-03:00",
    }


def test_resposta_a_impugnacao_com_adiamento_da_sessao_conta(
    caplog: pytest.LogCaptureFixture,
) -> None:
    edital = _extrair_com_avisos([("Resposta à impugnação e adiamento da sessão", "AVISO")], caplog)
    assert edital["data_encerramento_proposta"] is None
    assert edital["situacao_original"] == SITUACAO_DATA_A_CONFIRMAR


def test_avisos_que_nao_sao_adiamento_mantem_a_data_da_capa(
    caplog: pytest.LogCaptureFixture,
) -> None:
    edital = _extrair_com_avisos(
        [
            ("Aviso de licitação _ MDF 26 26.pdf", "AVISO"),
            ("Esclarecimento _ MDF 26 26.pdf", "ESCLARECIMENTOS"),
            ("Prorrogação do prazo de impugnação - prorrogado para 03/12/2026 às 17h00", "AVISO"),
            ("Resultado do julgamento.pdf", "AVISO"),
        ],
        caplog,
    )
    assert edital["data_encerramento_proposta"] == SESSAO
    assert "adiamento" not in edital["bruto"]["detalhe"]


def test_falha_inesperada_no_aviso_nao_derruba_o_retrato(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def quebra(_: object) -> None:
        raise RuntimeError("regex nova com bug")

    monkeypatch.setattr(dae, "adiamento_no_detalhe", quebra)
    edital = _extrair_com_avisos([("SUSP MDF 26 26.pdf", "AVISO")], caplog)
    assert edital["data_encerramento_proposta"] == SESSAO
    assert "dae_jundiai_adiamento_falhou" in caplog.text
