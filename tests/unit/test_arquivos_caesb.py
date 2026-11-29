import io
import zipfile
from pathlib import Path
from typing import Any

import httpx

from pdf_minimo import pdf_com_texto
from radar.analise.arquivos_caesb import (
    LIMITE_PACOTE_CAESB,
    MAX_ZIPS_POR_RODADA,
    ORIGEM_ARQUIVOS,
    PAUSA_CAESB_S,
    DocumentosCaesb,
    editais_caesb,
)
from radar.analise.arquivos_pncp import ArquivoPNCP, ClienteArquivosPNCP
from radar.coleta.caesb import ler_detalhe

DADOS = Path(__file__).resolve().parent.parent / "dados" / "fontes"
DETALHE = ler_detalhe((DADOS / "caesb-detalhe-524461.html").read_text(encoding="utf-8"), 524461)
URL_ZIP = DETALHE["documentos"][0]["url"]


def _zip(arquivos: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as pacote:
        for nome, dados in arquivos.items():
            pacote.writestr(nome, dados)
    return buffer.getvalue()


def _documentos(respostas: dict[str, bytes], pedidos: list[str]) -> DocumentosCaesb:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        pedidos.append(str(requisicao.url))
        corpo = respostas.get(str(requisicao.url))
        return httpx.Response(404) if corpo is None else httpx.Response(200, content=corpo)

    http = httpx.Client(transport=httpx.MockTransport(tratar))
    return DocumentosCaesb(
        ClienteArquivosPNCP(http, pausa_s=0, espera_base=0, origem=ORIGEM_ARQUIVOS)
    )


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


def test_zip_ja_baixado_nao_e_baixado_de_novo() -> None:
    anteriores = [
        ArquivoPNCP(1, "Edital LC 198-2026.pdf", "Edital", f"{URL_ZIP}#Edital LC 198-2026.pdf"),
        ArquivoPNCP(2, "Termo.pdf", "Termo de referência", f"{URL_ZIP}#Termo.pdf"),
        ArquivoPNCP(1, "outro.pdf", "Edital", "https://arquivos.portaldecompraspublicas.com.br/x"),
    ]
    pedidos: list[str] = []
    documentos = _documentos({URL_ZIP: b"nunca"}, pedidos)

    arquivos = documentos.listar(_bruto(DETALHE["documentos"]), anteriores)

    assert pedidos == []
    assert [a.url for a in arquivos] == [a.url for a in anteriores[:2]]


def test_pacote_com_entradas_demais_nao_derruba_os_outros_editais() -> None:
    url_ruim = "https://arquivos.portaldecompraspublicas.com.br/v1/download/ruim"
    ruim = {"nome": "Edital.zip", "tipo": "Edital", "url": url_ruim, "tipoDownLoad": 0}
    malformada = {"nome": "Edital", "tipo": "Edital", "url": "https://[x", "tipoDownLoad": 0}
    pacote_ruim = _zip({f"f{n}.txt": b"" for n in range(5001)})
    pacote_bom = _zip({"Edital.pdf": pdf_com_texto([["EDITAL"]])})
    documentos = _documentos({url_ruim: pacote_ruim, URL_ZIP: pacote_bom}, [])

    arquivos = documentos.listar(_bruto([malformada, ruim, *DETALHE["documentos"]]))

    assert [a.url for a in arquivos] == [f"{URL_ZIP}#Edital.pdf"]
