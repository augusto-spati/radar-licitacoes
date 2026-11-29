import io
import zipfile
from pathlib import Path
from typing import Any

import httpx

from pdf_minimo import pdf_com_texto
from radar.analise.arquivos_caesb import (
    LIMITE_PACOTE_CAESB,
    ORIGEM_ARQUIVOS,
    DocumentosCaesb,
    editais_caesb,
)
from radar.analise.arquivos_pncp import ClienteArquivosPNCP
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


def test_teto_do_pacote_e_o_da_sanepar() -> None:
    assert LIMITE_PACOTE_CAESB == 60_000_000
