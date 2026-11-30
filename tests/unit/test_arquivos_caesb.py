import io
import zipfile
from pathlib import Path
from typing import Any

import httpx

from pdf_minimo import pdf_com_texto
from radar.analise.arquivos_caesb import (
    LIMITE_PACOTE_CAESB,
    MAX_ZIPS_POR_RODADA,
    PAUSA_CAESB_S,
    Anterior,
    DocumentosCaesb,
    cliente_caesb,
    editais_caesb,
)
from radar.analise.arquivos_pncp import ArquivoPNCP
from radar.coleta.caesb import ler_detalhe

DADOS = Path(__file__).resolve().parent.parent / "dados" / "fontes"
DETALHE = ler_detalhe((DADOS / "caesb-detalhe-524461.html").read_text(encoding="utf-8"), 524461)
URL_ZIP = DETALHE["documentos"][0]["url"]
ORIGEM = "https://arquivos.portaldecompraspublicas.com.br"


def _zip(arquivos: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as pacote:
        for nome, dados in arquivos.items():
            pacote.writestr(nome, dados)
    return buffer.getvalue()


def _documentos(respostas: dict[str, bytes | int], pedidos: list[str]) -> DocumentosCaesb:
    """Portal falso: bytes viram 200, um int vira esse status; URL sem resposta, 404."""

    def tratar(requisicao: httpx.Request) -> httpx.Response:
        pedidos.append(str(requisicao.url))
        corpo = respostas.get(str(requisicao.url), 404)
        if isinstance(corpo, int):
            return httpx.Response(corpo)
        return httpx.Response(200, content=corpo)

    http = httpx.Client(transport=httpx.MockTransport(tratar))
    return DocumentosCaesb(cliente_caesb(http, pausa_s=0))


def _bruto(documentos: list[dict[str, Any]]) -> dict[str, Any]:
    return {"detalhe": {"documentos": documentos}}


def test_so_o_edital_estatico_do_portal() -> None:
    esclarecimento = {
        "nome": "Esclarecimentos.zip",
        "tipo": "Documento Anexo",
        "url": "https://arquivos.portaldecompraspublicas.com.br/v1/download/abc",
        "tipoDownLoad": 0,
    }
    relatorio = {"nome": "Vencedores", "tipo": "Edital", "url": None, "tipoDownLoad": 2}
    fora = {
        "nome": "Edital.pdf",
        "tipo": "Edital",
        "url": "https://outro.example/edital.pdf",
        "tipoDownLoad": 0,
    }
    bruto = _bruto([*DETALHE["documentos"], esclarecimento, relatorio, fora])

    assert editais_caesb(bruto) == [URL_ZIP]
    assert editais_caesb(None) == [] and editais_caesb({"detalhe": None}) == []


def test_zip_do_edital_vira_edital_e_termo_de_referencia() -> None:
    edital, termo = (
        pdf_com_texto([["EDITAL LC 198/2026"]]),
        pdf_com_texto([["TERMO DE REFERENCIA"]]),
    )
    pacote = _zip(
        {
            "Edital LC 198-2026.pdf": edital,
            "Anexo I - Termo de Referencia.pdf": termo,
            "Planilha orcamentaria.xlsx": b"xlsx",
        }
    )
    pedidos: list[str] = []
    documentos = _documentos({URL_ZIP: pacote}, pedidos)

    arquivos = documentos.listar(_bruto(DETALHE["documentos"]))

    assert [(a.sequencial, a.tipo_nome) for a in arquivos] == [
        (1, "Edital"),
        (2, "Termo de referência"),
    ]
    assert documentos.baixar(arquivos[0].url) == edital
    assert documentos.baixar(arquivos[1].url) == termo
    assert pedidos == [URL_ZIP]  # um download só, o resto sai da memória


def test_edital_em_pdf_direto() -> None:
    pdf = pdf_com_texto([["EDITAL"]])
    documentos = _documentos({URL_ZIP: pdf}, [])

    [arquivo] = documentos.listar(_bruto(DETALHE["documentos"]))

    assert (arquivo.tipo_nome, arquivo.url) == ("Edital", URL_ZIP)
    assert documentos.baixar(URL_ZIP) == pdf


def test_falha_no_download_nao_derruba_e_fica_sem_documento() -> None:
    documentos = _documentos({}, [])
    assert documentos.listar(_bruto(DETALHE["documentos"])) == []


def test_teto_do_pacote_e_o_da_sanepar_e_a_pausa_de_3_s() -> None:
    assert LIMITE_PACOTE_CAESB == 60_000_000
    assert PAUSA_CAESB_S >= 3.0


def _bruto_com_zip(numero: int) -> dict[str, Any]:
    url = f"https://arquivos.portaldecompraspublicas.com.br/v1/download/{numero:064x}"
    return _bruto(
        [{"nome": "Edital e Anexos.zip", "tipo": "Edital", "url": url, "tipoDownLoad": 0}]
    )


def test_no_maximo_5_zips_por_rodada() -> None:
    # Exceção ao robots.txt do host de arquivos (Disallow: /) aprovada pelo Augusto em
    # 29/11/2026: até 5 ZIPs por rodada, 3 s entre eles.
    pacote = _zip({"Edital.pdf": pdf_com_texto([["EDITAL"]])})
    brutos = [_bruto_com_zip(n) for n in range(1, 8)]
    respostas = {b["detalhe"]["documentos"][0]["url"]: pacote for b in brutos}
    pedidos: list[str] = []
    documentos = _documentos(respostas, pedidos)

    listados = [documentos.listar(bruto) for bruto in brutos]

    assert MAX_ZIPS_POR_RODADA == 5
    assert len(pedidos) == 5
    assert [bool(arquivos) for arquivos in listados] == [True] * 5 + [False] * 2


def test_falha_de_download_conta_no_teto() -> None:
    brutos = [_bruto_com_zip(n) for n in range(1, 8)]
    pedidos: list[str] = []
    documentos = _documentos({}, pedidos)  # todo download dá 404
    for bruto in brutos:
        documentos.listar(bruto)
    assert len(pedidos) == 5


def test_o_teto_conta_requisicoes_sem_retentativa() -> None:
    brutos = [_bruto_com_zip(n) for n in range(1, 8)]
    respostas: dict[str, bytes | int] = {b["detalhe"]["documentos"][0]["url"]: 503 for b in brutos}
    pedidos: list[str] = []
    documentos = _documentos(respostas, pedidos)
    for bruto in brutos:
        documentos.listar(bruto)
    # Uma tentativa por arquivo: 5 GETs, nenhuma repetição do mesmo URL.
    assert len(pedidos) == 5 == len(set(pedidos))


def test_429_para_todos_os_downloads_da_rodada() -> None:
    brutos = [_bruto_com_zip(n) for n in range(1, 4)]
    urls = [b["detalhe"]["documentos"][0]["url"] for b in brutos]
    pacote = _zip({"Edital.pdf": pdf_com_texto([["EDITAL"]])})
    pedidos: list[str] = []
    documentos = _documentos({urls[0]: 429, urls[1]: pacote, urls[2]: pacote}, pedidos)

    listados = [documentos.listar(bruto) for bruto in brutos]

    assert pedidos == [urls[0]]  # sem repetir o 429 e sem pedir os outros
    assert listados == [[], [], []]
    assert documentos.parado


def test_403_tambem_para_a_rodada() -> None:
    brutos = [_bruto_com_zip(n) for n in range(1, 3)]
    urls = [b["detalhe"]["documentos"][0]["url"] for b in brutos]
    pedidos: list[str] = []
    documentos = _documentos({urls[0]: 403, urls[1]: b"%PDF-1.4"}, pedidos)
    for bruto in brutos:
        documentos.listar(bruto)
    assert pedidos == [urls[0]]


def test_tentativa_sem_documento_fica_registrada_com_o_motivo() -> None:
    sem_pdf = _zip({"Planilha.xlsx": b"x"})
    pedidos: list[str] = []
    documentos = _documentos({URL_ZIP: sem_pdf}, pedidos)

    assert documentos.listar(_bruto(DETALHE["documentos"])) == []
    [tentativa] = documentos.tentativas
    assert (tentativa.url, tentativa.status) == (URL_ZIP, "nao_pdf")
    assert "ZIP sem" in tentativa.erro


def test_tentativa_que_falha_fica_registrada() -> None:
    documentos = _documentos({URL_ZIP: 500}, [])
    documentos.listar(_bruto(DETALHE["documentos"]))
    [tentativa] = documentos.tentativas
    assert (tentativa.url, tentativa.status) == (URL_ZIP, "falha")
    assert "500" in tentativa.erro


def test_zip_ja_baixado_nao_e_baixado_de_novo() -> None:
    anteriores = [
        Anterior(
            ArquivoPNCP(1, "Edital.pdf", "Edital", f"{URL_ZIP}#Edital LC 198-2026.pdf"), "extraido"
        ),
        Anterior(
            ArquivoPNCP(2, "Termo.pdf", "Termo de referência", f"{URL_ZIP}#T.pdf"), "extraido"
        ),
        # Documento do mesmo ZIP sem texto: não volta (o pipeline tentaria baixá-lo) nem é
        # baixado de novo.
        Anterior(ArquivoPNCP(3, "Planta.pdf", "Habilitação", f"{URL_ZIP}#P.pdf"), "sem_texto"),
        Anterior(ArquivoPNCP(1, "outro.pdf", "Edital", f"{ORIGEM}/x"), "extraido"),
    ]
    pedidos: list[str] = []
    documentos = _documentos({URL_ZIP: b"nunca"}, pedidos)

    arquivos = documentos.listar(_bruto(DETALHE["documentos"]), anteriores)

    assert pedidos == []
    assert [a.url for a in arquivos] == [a.arquivo.url for a in anteriores[:2]]
    assert documentos.tentativas == []


def test_zip_ja_tentado_sem_documento_nao_e_baixado_de_novo() -> None:
    tentado = [Anterior(ArquivoPNCP(901, "Edital e Anexos.zip", "Edital", URL_ZIP), "nao_pdf")]
    pedidos: list[str] = []
    documentos = _documentos({URL_ZIP: b"nunca"}, pedidos)

    assert documentos.listar(_bruto(DETALHE["documentos"]), tentado) == []
    assert pedidos == []


def test_so_o_edital_novo_e_baixado_quando_o_outro_ja_foi() -> None:
    novo = f"{ORIGEM}/v1/download/{'cd' * 32}"
    bruto = _bruto(
        [
            *DETALHE["documentos"],
            {"nome": "Edital retificado.zip", "tipo": "Edital", "url": novo, "tipoDownLoad": 0},
        ]
    )
    anteriores = [Anterior(ArquivoPNCP(1, "Edital.pdf", "Edital", f"{URL_ZIP}#E.pdf"), "extraido")]
    pacote = _zip({"Termo de Referencia.pdf": pdf_com_texto([["TR"]])})
    pedidos: list[str] = []
    documentos = _documentos({novo: pacote}, pedidos)

    arquivos = documentos.listar(bruto, anteriores)

    assert pedidos == [novo]
    assert [a.sequencial for a in arquivos] == [1, 2]
    assert arquivos[1].url == f"{novo}#Termo de Referencia.pdf"


def test_pacote_com_entradas_demais_nao_derruba_os_outros_editais() -> None:
    url_ruim = "https://arquivos.portaldecompraspublicas.com.br/v1/download/ruim"
    ruim = {"nome": "Edital.zip", "tipo": "Edital", "url": url_ruim, "tipoDownLoad": 0}
    malformada = {"nome": "Edital", "tipo": "Edital", "url": "https://[x", "tipoDownLoad": 0}
    pacote_ruim = _zip({f"f{n}.txt": b"" for n in range(5001)})
    pacote_bom = _zip({"Edital.pdf": pdf_com_texto([["EDITAL"]])})
    documentos = _documentos({url_ruim: pacote_ruim, URL_ZIP: pacote_bom}, [])

    arquivos = documentos.listar(_bruto([malformada, ruim, *DETALHE["documentos"]]))

    assert [a.url for a in arquivos] == [f"{URL_ZIP}#Edital.pdf"]


def test_minuta_de_um_zip_nao_toma_a_vaga_do_edital_retificado_de_outro() -> None:
    # Revisão da ia-campos (I4): ZIP 1 com edital, TR e minuta; ZIP 2 com o edital retificado.
    # O corte em 3 ficava com a minuta e perdia a retificação.
    url_2 = f"{ORIGEM}/v1/download/retificacao"
    pdf = pdf_com_texto([["DOCUMENTO"]])
    zip_1 = _zip(
        {
            "Edital LC 198-2026.pdf": pdf,
            "Anexo I - Termo de Referencia.pdf": pdf,
            "Anexo VII - Minuta do Contrato.pdf": pdf,
        }
    )
    zip_2 = _zip({"Edital LC 198-2026 - Retificado.pdf": pdf})
    documentos = _documentos({URL_ZIP: zip_1, url_2: zip_2}, [])
    segundo = {"nome": "Edital retificado.zip", "tipo": "Edital", "url": url_2, "tipoDownLoad": 0}

    arquivos = documentos.listar(_bruto([*DETALHE["documentos"], segundo]))

    assert [a.tipo_nome for a in arquivos] == [
        "Edital",
        "Termo de referência",
        "Edital",
        "Minuta do contrato",
    ]
    assert arquivos[2].titulo == "Edital LC 198-2026 - Retificado.pdf"
