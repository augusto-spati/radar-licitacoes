import json
import logging
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from radar.coleta import ClienteEducado, ErroFonte, FonteCaesb, PaginaColetada
from radar.coleta.caesb import (
    BASE,
    e_caesb,
    ler_detalhe,
    ler_lista,
    normalizar_numero,
    parse_data_cartao,
    situacao,
    url_lista,
)
from radar.editais.registro import EditalNormalizado

DADOS = Path(__file__).resolve().parent.parent / "dados" / "fontes"


def _html(nome: str) -> str:
    return (DADOS / nome).read_text(encoding="utf-8")


LISTA = {n: _html(f"caesb-lista-p{n}.html") for n in (1, 2, 3, 4)}
DETALHE_ABERTO = _html("caesb-detalhe-524461.html")  # LC 198/2026, recebendo propostas
DETALHE_FINALIZADO = _html("caesb-detalhe-449395-finalizado.html")  # LC 007/2026
CAMINHO_524461 = (
    "/processos/df/companhia-de-saneamento-ambiental-do-distrito-federal-caesb-5179/"
    "rcrmp-lc198-2026-2026-524461"
)
NOMES_DE_PESSOAS = ("nomeAutoridadeCompetente", "nomeApoio", "nomeOperador", "nomePregoeiro")


# --- parsers sobre as amostras reais ----------------------------------------------------------


def test_lista_le_contador_e_cartoes() -> None:
    lista = ler_lista(LISTA[1])

    assert lista.total == 29
    assert len(lista.cartoes) == 12
    cartao = next(c for c in lista.cartoes if c.codigo == 524461)
    assert cartao.numero == "LC198/2026"
    assert cartao.selo == "Recebendo Propostas"
    assert cartao.objeto == "Aquisição de materiais de PVC (com e sem exigência de CPQ)."
    assert cartao.abertura == datetime(2026, 12, 11, 9, 0)
    assert cartao.modalidade == "RCE-Regime de Contratação Estatal"
    assert cartao.comprador == "Companhia de Saneamento Ambiental do Distrito Federal - CAESB"
    assert cartao.caminho == CAMINHO_524461


def test_pagina_depois_da_ultima_tem_contador_e_nenhum_cartao() -> None:
    lista = ler_lista(LISTA[4])
    assert (lista.total, lista.cartoes) == (29, [])


def test_caesb_pelo_comprador() -> None:
    compradores = {c.comprador for n in (1, 2, 3) for c in ler_lista(LISTA[n]).cartoes}
    da_caesb = {c for c in compradores if e_caesb(c)}

    assert da_caesb == {"Companhia de Saneamento Ambiental do Distrito Federal - CAESB"}
    assert not e_caesb("BRB – BANCO DE BRASÍLIA S.A")
    assert not e_caesb("Serviço Nacional de Aprendizagem do Cooperativismo")
    assert e_caesb("CAESB")


@pytest.mark.parametrize(
    ("numero", "esperado"),
    [
        ("LC198/2026", "LC 198/2026"),
        ("LC 187/2026", "LC 187/2026"),
        ("LC 7/2026", "LC 007/2026"),
        ("ChP 002/2026", "ChP 002/2026"),
        ("059/2026", "059/2026"),
    ],
)
def test_numero_normalizado(numero: str, esperado: str) -> None:
    assert normalizar_numero(numero) == esperado


def test_data_do_cartao() -> None:
    assert parse_data_cartao("11/12/2026 às 09:00") == datetime(2026, 12, 11, 9, 0)
    assert parse_data_cartao("11/12/2026") == datetime(2026, 12, 11)
    assert parse_data_cartao("") is None


def test_detalhe_aberto_reduzido_sem_nomes_de_pessoas() -> None:
    detalhe = ler_detalhe(DETALHE_ABERTO, 524461)

    assert detalhe["numeroProcesso"] == "LC198/2026"
    assert detalhe["resumo"] == "Aquisição de materiais de PVC (com e sem exigência de CPQ)."
    assert detalhe["cidadeEstadoComprador"] == "Brasília"
    assert detalhe["statusProcesso"] == {"codigo": 1, "descricao": "Recebendo Propostas"}
    assert detalhe["dataHoraFinalRecebimentoPropostas"] == "2026-12-11T08:59:00"
    # Sigiloso enquanto aberta: sem valor, com o sinal guardado.
    assert detalhe["exibirValorReferencia"] is False
    assert detalhe["orcamento_sigiloso"] is True
    assert detalhe["valor_referencia_total"] is None
    assert detalhe["itens_total"] == 50  # o detalhe só traz a 1ª página de itens
    [edital] = detalhe["documentos"]
    assert edital["tipo"] == "Edital" and edital["nome"] == "Edital e Anexos.zip"
    assert edital["url"].startswith("https://arquivos.portaldecompraspublicas.com.br/v1/download/")
    assert edital["tipoDownLoad"] == 0
    texto = json.dumps(detalhe, ensure_ascii=False)
    assert not any(nome in texto for nome in NOMES_DE_PESSOAS)


def test_detalhe_finalizado_com_valor_a_mostra() -> None:
    detalhe = ler_detalhe(DETALHE_FINALIZADO, 449395)

    assert detalhe["numeroProcesso"] == "LC 007/2026"
    assert detalhe["orcamento_sigiloso"] is False
    assert detalhe["valor_referencia_total"] == "7379198.93"
    assert detalhe["tipoJulgamento"] == "Maior Desconto"
    # Relatórios gerados (tipoDownLoad 2 e 4) ficam no bruto, mas não viram anexo.
    assert {d["tipoDownLoad"] for d in detalhe["documentos"]} == {0, 2, 4}


def _detalhe_com_itens(itens: object, exibir: bool = True) -> str:
    processo = {
        "codigoLicitacao": 1,
        "numeroProcesso": "LC 001/2026",
        "razaoSocialComprador": "Companhia de Saneamento Ambiental do Distrito Federal - CAESB",
        "statusProcesso": {"codigo": 7, "descricao": "Processo Finalizado"},
        "exibirValorReferencia": exibir,
    }
    linha = json.dumps({"process": processo, "documentosProcesso": [], "itens": itens}) + "\n"
    return f"<script>self.__next_f.push([1,{json.dumps(linha)}])</script>"


@pytest.mark.parametrize(
    ("itens", "exibir", "esperado"),
    [
        (
            [{"quantidade": 1, "valorReferencia": 10.5}, {"quantidade": 1, "valorReferencia": 2}],
            True,
            "12.5",
        ),
        ([{"quantidade": 1, "valorReferencia": 10.5}], False, None),  # sigiloso
        ([{"quantidade": 3, "valorReferencia": 10.5}], True, None),  # unitário ou total?
        ([{"quantidade": 1, "valorReferencia": None}], True, None),
        ({"result": [{"quantidade": 1, "valorReferencia": 5}], "total": 2}, True, None),
        ({"result": [{"quantidade": 1, "valorReferencia": 5}], "total": 1}, True, "5"),
    ],
)
def test_valor_so_quando_a_mostra_completo_e_sem_ambiguidade(
    itens: object, exibir: bool, esperado: str | None
) -> None:
    assert ler_detalhe(_detalhe_com_itens(itens, exibir), 1)["valor_referencia_total"] == esperado


@pytest.mark.parametrize(
    ("descricao", "codigo", "esperada"),
    [
        ("Recebendo Propostas", 1, "aberta"),
        ("Recebendo propostas", None, "aberta"),
        ("Em Republicação", None, "aberta"),
        ("Iminência de deserto", None, "aberta"),
        ("Sessão Pública Iniciada", None, "em_julgamento"),
        ("Em Andamento", None, "em_julgamento"),
        ("Encaminhado para adjudicação/Homologação", None, "em_julgamento"),
        ("Processo Finalizado", 7, "encerrada"),
        ("Processo deserto / Fracassado", None, "encerrada"),
        ("Processo Suspenso", None, "outra"),
        ("", 1, "aberta"),
        ("Algo novo", None, "outra"),
    ],
)
def test_situacao_normalizada(descricao: str, codigo: int | None, esperada: str) -> None:
    assert situacao(descricao, codigo) == esperada


def test_situacao_desconhecida_loga(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="radar.coleta.caesb"):
        assert situacao("Algo novo") == "outra"
    assert "situacao_desconhecida" in caplog.text


# --- falhas de layout: 200 malformado nunca vira lista vazia ---------------------------------


def test_lista_sem_contador_falha() -> None:
    with pytest.raises(ErroFonte, match="sem contador"):
        ler_lista("<html><body><p>Erro ao carregar processos</p></body></html>")


def test_cartao_sem_comprador_falha() -> None:
    quebrado = LISTA[1].replace("Comprador<!-- -->:", "Órgão<!-- -->:")
    with pytest.raises(ErroFonte, match="cartão sem"):
        ler_lista(quebrado)


def test_detalhe_sem_rsc_falha() -> None:
    with pytest.raises(ErroFonte, match="sem payload RSC"):
        ler_detalhe("<html><body><h1>Detalhe</h1></body></html>", 524461)


def test_detalhe_sem_process_falha() -> None:
    sem_process = DETALHE_ABERTO.replace('\\"process\\":{', '\\"processo\\":{')
    with pytest.raises(ErroFonte, match="sem o objeto process"):
        ler_detalhe(sem_process, 524461)


def test_detalhe_sem_documentos_falha() -> None:
    sem_documentos = DETALHE_ABERTO.replace("documentosProcesso", "arquivosProcesso")
    with pytest.raises(ErroFonte, match="sem documentosProcesso"):
        ler_detalhe(sem_documentos, 524461)


def test_detalhe_de_outro_processo_falha() -> None:
    with pytest.raises(ErroFonte, match="outro processo"):
        ler_detalhe(DETALHE_ABERTO, 999)


def test_detalhe_de_outro_comprador_falha() -> None:
    outro = DETALHE_ABERTO.replace(
        "Companhia de Saneamento Ambiental do Distrito Federal - CAESB", "BRB Serviços S.A"
    )
    with pytest.raises(ErroFonte, match="outro comprador"):
        ler_detalhe(outro, 524461)


# --- coleta com um portal falso (sem rede) ---------------------------------------------------

Rota = Callable[[httpx.Request], httpx.Response]


def _detalhe_de(caminho: str) -> str:
    """O detalhe real da LC 198 com o código do processo pedido (o parser confere o código)."""
    codigo = caminho.rsplit("-", 1)[1]
    return DETALHE_ABERTO.replace("524461", codigo)


def _portal(paginas: dict[int, str] | None = None) -> Rota:
    paginas = paginas if paginas is not None else LISTA

    def tratar(requisicao: httpx.Request) -> httpx.Response:
        if requisicao.url.path == "/processos":
            numero = int(requisicao.url.params["pagina"])
            return httpx.Response(200, text=paginas.get(numero, LISTA[4]))
        return httpx.Response(200, text=_detalhe_de(requisicao.url.path))

    return tratar


def _cliente(rota: Rota, chamadas: list[httpx.Request]) -> ClienteEducado:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        chamadas.append(requisicao)
        return rota(requisicao)

    return ClienteEducado(
        httpx.Client(transport=httpx.MockTransport(tratar)), dormir=lambda _s: None
    )


def _coletar(rota: Rota) -> tuple[list[PaginaColetada], list[httpx.Request]]:
    chamadas: list[httpx.Request] = []
    with _cliente(rota, chamadas) as cliente:
        paginas = list(FonteCaesb().coletar(cliente))
    return paginas, chamadas


def test_coleta_pagina_ate_o_contador_e_le_so_detalhes_da_caesb() -> None:
    paginas, chamadas = _coletar(_portal())

    listas = [c for c in chamadas if c.url.path == "/processos"]
    assert [c.url.params["pagina"] for c in listas] == ["1", "2", "3"]  # 29 = 12 + 12 + 5
    for c in listas:
        assert (c.url.params["uf"], c.url.params["status"]) == ("100153", "1")
        assert "orgao" not in {k.casefold() for k in c.url.params}  # robots.txt
    assert {c.method for c in chamadas} == {"GET"}
    detalhes = [c for c in chamadas if c.url.path != "/processos"]
    assert len(detalhes) == 14  # 5 + 7 + 2 cartões da Caesb nas três páginas
    assert all("companhia-de-saneamento-ambiental" in c.url.path for c in detalhes)
    assert [p.formato for p in paginas] == ["html"] * 3 + ["json"] * 14
    # A página guardada do detalhe é o JSON reduzido: nada de nomes de servidores.
    assert not any(nome in p.texto for p in paginas for nome in NOMES_DE_PESSOAS)


def test_extrair_descarta_outros_compradores_do_df() -> None:
    paginas, _ = _coletar(_portal())
    normalizados = FonteCaesb().extrair(paginas)

    assert len(normalizados) == 14
    assert {n["orgao_nome"] for n in normalizados} == {"CAESB"}
    ids = {n["id_na_fonte"] for n in normalizados}
    assert "CAESB-524461" in ids
    assert "CAESB-523056" not in ids  # cartão do BRB na página 1


def test_normalizado_do_aberto() -> None:
    paginas, _ = _coletar(_portal())
    normalizados = {n["id_na_fonte"]: n for n in FonteCaesb().extrair(paginas)}
    lc198 = normalizados["CAESB-524461"]

    assert lc198["fonte"] == "caesb"
    assert lc198["objeto"] == "Aquisição de materiais de PVC (com e sem exigência de CPQ)."
    assert (lc198["uf"], lc198["municipio"], lc198["orgao_cnpj"]) == (
        "DF",
        "Brasília",
        "00082024000137",
    )
    assert lc198["modalidade_nome"] == "RCE-Regime de Contratação Estatal"
    assert (lc198["situacao_original"], lc198["situacao_normalizada"]) == (
        "Recebendo Propostas",
        "aberta",
    )
    assert lc198["valor_estimado"] is None
    assert lc198["bruto"]["detalhe"]["orcamento_sigiloso"] is True
    assert lc198["bruto"]["numero"] == "LC 198/2026"
    assert lc198["data_publicacao"] == datetime(2026, 11, 19, 9, 18)
    assert lc198["data_abertura_proposta"] == datetime(2026, 11, 19, 9, 0)
    assert lc198["data_encerramento_proposta"] == datetime(2026, 12, 11, 8, 59)
    assert lc198["link_origem"] == f"{BASE}{CAMINHO_524461}"
    assert lc198["anexos"] == [
        {
            "nome": "Edital e Anexos.zip",
            "id": "f94bf04a8e31030c75b9f0c0018ae1e09e83afed0acf184dd3d5591c80b8359f",
        }
    ]
    EditalNormalizado.model_validate(lc198)  # o que o upsert vai gravar


def test_normalizado_do_finalizado_tem_valor_e_encerrada() -> None:
    cartao = next(c for c in ler_lista(LISTA[1]).cartoes if c.codigo == 524461)
    caminho = cartao.caminho.replace("524461", "449395")
    lista = LISTA[1].replace("524461", "449395")
    paginas = [
        PaginaColetada(url_lista(1), "html", lista),
        PaginaColetada(
            f"{BASE}{caminho}", "json", json.dumps(ler_detalhe(DETALHE_FINALIZADO, 449395))
        ),
    ]
    normalizado = next(
        n for n in FonteCaesb().extrair(paginas) if n["id_na_fonte"] == "CAESB-449395"
    )

    assert normalizado["valor_estimado"] == Decimal("7379198.93")
    assert normalizado["situacao_normalizada"] == "encerrada"
    assert normalizado["objeto"].startswith("Implantação de redes coletoras de esgoto")


def test_lista_com_desempate_instavel_le_de_novo_e_completa(
    caplog: pytest.LogCaptureFixture,
) -> None:
    pedidos: dict[int, int] = {}

    def tratar(requisicao: httpx.Request) -> httpx.Response:
        if requisicao.url.path != "/processos":
            return httpx.Response(200, text=_detalhe_de(requisicao.url.path))
        numero = int(requisicao.url.params["pagina"])
        pedidos[numero] = pedidos.get(numero, 0) + 1
        if numero == 2 and pedidos[numero] == 1:
            return httpx.Response(200, text=LISTA[1])  # a página 2 repetiu a 1
        return httpx.Response(200, text=LISTA.get(numero, LISTA[4]))

    with caplog.at_level(logging.WARNING, logger="radar.coleta.caesb"):
        paginas, _ = _coletar(tratar)

    assert "caesb_lista_incompleta" in caplog.text
    assert pedidos == {1: 2, 2: 2, 3: 1, 4: 1}  # a 2ª leitura para ao completar
    assert len(FonteCaesb().extrair(paginas)) == 14


def test_lista_incompleta_em_todas_as_leituras_falha() -> None:
    sem_p3 = {1: LISTA[1], 2: LISTA[2], 3: LISTA[4]}
    with pytest.raises(ErroFonte, match="lista incompleta: 24 de 29"):
        _coletar(_portal(sem_p3))


def test_pagina_1_sem_cartoes_falha_em_vez_de_lista_vazia() -> None:
    with pytest.raises(ErroFonte, match="página 1 da lista sem cartões"):
        _coletar(_portal({1: LISTA[4]}))


def test_detalhe_quebrado_derruba_o_retrato() -> None:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        if requisicao.url.path == "/processos":
            return _portal()(requisicao)
        return httpx.Response(200, text="<html><body>Manutenção</body></html>")

    with pytest.raises(ErroFonte, match="sem payload RSC"):
        _coletar(tratar)


def test_detalhe_404_isolado_fica_com_o_cartao(caplog: pytest.LogCaptureFixture) -> None:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        if requisicao.url.path.endswith("-524461"):
            return httpx.Response(404, text="não encontrado")
        return _portal()(requisicao)

    with caplog.at_level(logging.WARNING, logger="radar.coleta.caesb"):
        paginas, _ = _coletar(tratar)
    normalizados = {n["id_na_fonte"]: n for n in FonteCaesb().extrair(paginas)}

    assert "detalhe_falhou" in caplog.text
    lc198 = normalizados["CAESB-524461"]
    assert lc198["bruto"]["detalhe"] is None
    assert lc198["situacao_normalizada"] == "aberta"  # do selo do cartão
    assert lc198["data_encerramento_proposta"] == datetime(2026, 12, 11, 9, 0)
    assert lc198["anexos"] == []
    assert len(normalizados) == 14


def test_detalhe_403_para_tudo() -> None:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        if requisicao.url.path.endswith("-524461"):
            return httpx.Response(403, text="proibido")
        return _portal()(requisicao)

    with pytest.raises(ErroFonte, match="HTTP 403"):
        _coletar(tratar)


def test_muitos_detalhes_com_erro_falha() -> None:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        if requisicao.url.path == "/processos":
            return _portal()(requisicao)
        return httpx.Response(500, text="erro")

    with pytest.raises(ErroFonte, match="detalhes com erro"):
        _coletar(tratar)


def test_pagina_inesperada_no_extrair_falha() -> None:
    with pytest.raises(ErroFonte, match="página inesperada"):
        FonteCaesb().extrair([PaginaColetada(f"{BASE}/outra-coisa", "html", "")])
