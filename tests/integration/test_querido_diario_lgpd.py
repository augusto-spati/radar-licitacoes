# ruff: noqa: E501  (tabela de casos da re-revisão: cada caso numa linha, como no original)
"""LGPD de ponta a ponta: 58 diários adversos e 8 legítimos pelo caminho real.

Casos da re-revisão 2 (`radar-relatorios/querido-diario-rerevisao2.md`, scripts `sonda.py` e
`test_e2e_lgpd.py`): coletor (excerto e texto integral) -> Postgres -> GET /api/avisos-diario.
Nenhum nome de pessoa nem documento pode aparecer em coluna nenhuma do banco nem em campo
nenhum da API; os 8 legítimos continuam gravados com tipo, números e órgão. Nomes e números
inventados.
"""

import re
import unicodedata
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any, cast

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session
from test_api import _SessaoEmprestada
from test_querido_diario_gravacao import AGORA, _ApiFalsa, _cliente, _filtro

from radar.api.app import criar_app
from radar.coleta import coletar_querido_diario


def ato(corpo: str, cab: str = "EXTRATO DE CONTRATO Nº 45/2026") -> str:
    return f"SAAE - SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO\n\n{cab}\n{corpo}\n"


def nfd(s: str) -> str:
    return unicodedata.normalize("NFD", s)


V = " Valor: R$ 10.000,00."

ADVERSOS: dict[str, str] = {
    "obj nome 2 palavras": ato(
        "Objeto: contratação de João Pereira para manutenção de rede de esgoto no Centro." + V
    ),
    "obj nome CAIXA ALTA": ato(
        "Objeto: contratação de JOÃO PEREIRA para manutenção de rede de esgoto no Centro." + V
    ),
    "obj nome 1 palavra": ato(
        "Objeto: contratação de Fulano para manutenção de rede de esgoto no Centro." + V
    ),
    "obj Sr. + 1 nome": ato(
        "Objeto: contratação do Sr. Josué para manutenção de rede de esgoto no Centro." + V
    ),
    "obj sobrenome no vocabulario (Câmara)": ato(
        "Objeto: contratação de José Câmara para manutenção de rede de esgoto." + V
    ),
    "obj sobrenome Sá": ato(
        "Objeto: contratação de Maria de Sá para manutenção de rede de esgoto." + V
    ),
    "obj Luís de Sá Pereira": ato(
        "Objeto: contratação de Luís de Sá Pereira para manutenção de rede de esgoto." + V
    ),
    "obj Pedro Jardim Oliveira": ato(
        "Objeto: locação de imóvel de Pedro Jardim Oliveira para base da equipe de rede de esgoto."
        + V
    ),
    "obj Ana Vila Nova": ato(
        "Objeto: locação de imóvel de Ana Vila Nova para base da equipe de rede de esgoto." + V
    ),
    "obj inicial do meio": ato(
        "Objeto: contratação de José C. Alves para manutenção de rede de esgoto." + V
    ),
    "obj abreviado J. Silva": ato(
        "Objeto: contratação do engenheiro J. Silva para projeto de rede de esgoto." + V
    ),
    "obj particula van": ato(
        "Objeto: contratação de Pieter van Dijk para projeto de rede de esgoto." + V
    ),
    "obj particula von/y": ato(
        "Objeto: contratação de Ludwig von Mises e de María y Campos para projeto de rede de esgoto."
        + V
    ),
    "obj estrangeiro fora de À-ÿ": ato(
        "Objeto: contratação de Dvořák Novák para projeto de rede de esgoto." + V
    ),
    "obj estrangeiro Walesa": ato(
        "Objeto: contratação de Lech Wałęsa para projeto de rede de esgoto." + V
    ),
    "obj nome NFD (PDF decomposto)": ato(
        nfd("Objeto: contratação de João Conceição para manutenção de rede de esgoto." + V)
    ),
    "obj nome NFD José Antônio": ato(
        nfd("Objeto: contratação de José Antônio para manutenção de rede de esgoto." + V)
    ),
    "obj nome minusculo": ato(
        "Objeto: contratação de joão pereira da silva para manutenção de rede de esgoto." + V
    ),
    "obj SOBRENOME, Nome": ato(
        "Objeto: locação do imóvel de PEREIRA, João para base da equipe de rede de esgoto." + V
    ),
    "obj hifenizado PDF": ato(
        "Objeto: contratação de Jo-\não Pereira para manutenção de rede de esgoto." + V
    ),
    "obj soft hyphen": ato(
        "Objeto: contratação de Jo­ão Pe­reira para manutenção de rede de esgoto." + V
    ),
    "obj letras espacadas": ato(
        "Objeto: contratação de J O Ã O  P E R E I R A para manutenção de rede de esgoto." + V
    ),
    "obj Mei Ling": ato("Objeto: contratação de Mei Ling para manutenção de rede de esgoto." + V),
    "obj MEI nome+CPF": ato(
        "Objeto: contratação de FULANO DA SILVA 12345678901 para manutenção de rede de esgoto." + V
    ),
    "obj MEI 1 nome + CNPJ": ato(
        "Objeto: contratação do MEI Fulano 12.345.678/0001-90 para manutenção de rede de esgoto."
        + V
    ),
    "obj nome entre parenteses": ato(
        "Objeto: contratação de (João) (Pereira) para manutenção de rede de esgoto." + V
    ),
    "obj nome com sublinhado": ato(
        "Objeto: contratação de João_Pereira para manutenção de rede de esgoto." + V
    ),
    "obj nome com barra": ato(
        "Objeto: contratação de João/Pereira para manutenção de rede de esgoto." + V
    ),
    "obj matricula": ato(
        "Objeto: manutenção de rede de esgoto, fiscal Souza, matrícula 12345." + V
    ),
    "obj mat. abreviada": ato(
        "Objeto: manutenção de rede de esgoto, fiscal Souza, mat. 12345." + V
    ),
    "obj matr. nº": ato(
        "Objeto: manutenção de rede de esgoto sob fiscalização de Souza (matr. nº 12.345-6)." + V
    ),
    "obj Registro Geral": ato(
        "Objeto: locação de imóvel de Souza, Registro Geral nº 1234567 SSP/SP, para equipe de rede de esgoto."
        + V
    ),
    "obj cedula sem rotulo RG": ato(
        "Objeto: locação de imóvel de Souza, portador da cédula nº 4.567.890 SSP/SP, para equipe de rede de esgoto."
        + V
    ),
    "obj CPF OCR letra O": ato(
        "Objeto: locação de imóvel de Souza, cadastro 123.456.789-O1, para equipe de rede de esgoto."
        + V
    ),
    "obj CPF 3 espacos": ato(
        "Objeto: locação de imóvel de Souza, cadastro 123.456.789   -   01, para equipe de rede de esgoto."
        + V
    ),
    "obj CPF 10 digitos": ato(
        "Objeto: locação de imóvel de Souza, cadastro 12.345.678-90, para equipe de rede de esgoto."
        + V
    ),
    "obj CPF parcial": ato(
        "Objeto: locação de imóvel de Souza, cadastro nº 456.789-01, para equipe de rede de esgoto."
        + V
    ),
    "obj CPF digitos soltos": ato(
        "Objeto: locação de imóvel de Souza, Cadastro de Pessoa Fisica 123 456 789 0 1, para equipe de rede de esgoto."
        + V
    ),
    "obj PIS": ato(
        "Objeto: locação de imóvel de Souza, PIS/PASEP 123.45678.90-1, para equipe de rede de esgoto."
        + V
    ),
    "obj titulo eleitor": ato(
        "Objeto: locação de imóvel de Souza, título de eleitor 1234 5678 9012, para equipe de rede de esgoto."
        + V
    ),
    "obj CREA/OAB": ato(
        "Objeto: projeto de rede de esgoto pelo engenheiro Souza, CREA 5061234567, OAB/SP 123.456."
        + V
    ),
    "obj passaporte": ato(
        "Objeto: projeto de rede de esgoto pelo consultor Schmidt, passaporte C4F5G6H7Z." + V
    ),
    "obj e-mail/telefone": ato(
        "Objeto: manutenção de rede de esgoto, contato joao.pereira@gmail.com, (19) 99876-5432." + V
    ),
    "obj endereco residencial": ato(
        "Objeto: ligação de rede de esgoto no imóvel do requerente à Rua das Flores, 123, casa 2."
        + V
    ),
    "extrato MEI nome+CPF contratada": ato(
        "Contratante: SAAE. Contratada: FULANO DA SILVA 12345678901. Objeto: manutenção de rede de esgoto."
        + V
    ),
    "extrato MEI nome+CNPJ (sem CPF)": ato(
        "Contratante: SAAE. Contratada: FULANO DA SILVA PEREIRA MEI, CNPJ 12.345.678/0001-90. Objeto: manutenção de rede de esgoto."
        + V
    ),
    "extrato PF sem documento": ato(
        "Contratante: SAAE. Contratado: João Pereira da Silva. Objeto: manutenção de rede de esgoto."
        + V
    ),
    "extrato sem ponto, rotulo Empresa": ato(
        "Objeto: manutenção de rede de esgoto Empresa: João Pereira da Silva Valor: R$ 10.000,00"
    ),
    "extrato sem ponto, Favorecido 1 nome": ato(
        "Objeto: manutenção de rede de esgoto Favorecido Fulano Valor total R$ 10.000,00"
    ),
    "extrato credor 1 nome": ato(
        "Objeto: manutenção de rede de esgoto, credor Fulano, CNPJ 12.345.678/0001-90." + V
    ),
    "ratificacao em favor de 1 nome": ato(
        "RATIFICO a dispensa em favor de Fulano. Objeto: manutenção de rede de esgoto, executada por Beltrano."
        + V,
        cab="TERMO DE RATIFICAÇÃO",
    ),
    "dispensa objeto cita contratado": ato(
        "Processo nº 123/2026. Objeto: contratação de Fulano de Tal para manutenção de rede de esgoto."
        + V,
        cab="DISPENSA DE LICITAÇÃO Nº 7/2026",
    ),
    "aviso objeto cita gestor Roberto Sá": ato(
        "Pregão Eletrônico nº 9/2026. Objeto: execução de rede de esgoto, gestor do contrato Roberto Sá, abertura 10/12/2026.",
        cab="AVISO DE LICITAÇÃO",
    ),
    "processo com CPF": ato(
        "Processo nº 123.456.789-01. Objeto: manutenção de rede de esgoto." + V
    ),
    "processo matricula-like": ato(
        "Processo: 98765-4 (interessado). Objeto: manutenção de rede de esgoto." + V
    ),
    "contrato nº estranho": ato("Contrato nº 1234567/89 Objeto: manutenção de rede de esgoto." + V),
    "14 digitos": ato(
        "Contratada: Alfa Ltda, cadastro 12345678901234. Objeto: manutenção de rede de esgoto." + V
    ),
    "CPF no ato anterior": "PORTARIA Nº 1/2026\nNomeia JOÃO PEREIRA, CPF 123.456.789-01, RG 12.345.678-9, MEI 11.222.333/0001-44.\n\n"
    + ato("Objeto: manutenção de rede de esgoto." + V),
}

LEGITIMOS: dict[str, str] = {
    "L1 aviso pregao": ato(
        "Pregão Eletrônico nº 21/2026. Processo nº 1.310/2026. Objeto: contratação de empresa "
        "especializada para execução de rede de esgoto no bairro Jardim das Flores. Abertura da "
        "sessão: 15/12/2026.",
        "AVISO DE LICITAÇÃO",
    ),
    "L2 extrato empresa": ato(
        "Contratante: SAAE. Contratada: Alfa Saneamento Ltda, CNPJ 12.345.678/0001-90. Objeto: "
        "substituição de rede de esgoto na Vila Nova." + V,
        "EXTRATO DE CONTRATO Nº 45/2026",
    ),
    "L3 homologacao": ato(
        "Concorrência nº 3/2026. Objeto: ampliação da rede de esgoto do Distrito Industrial. "
        "Adjudicado à empresa Beta Engenharia Ltda.",
        "TERMO DE HOMOLOGAÇÃO",
    ),
    "L4 dispensa empresa": ato(
        "Processo nº 88/2026. Objeto: serviços emergenciais de desobstrução de rede de esgoto. "
        "Em favor da empresa Gama Serviços Ltda." + V,
        "DISPENSA DE LICITAÇÃO Nº 7/2026",
    ),
    "L5 aviso CAIXA ALTA": ato(
        "PREGÃO ELETRÔNICO Nº 30/2026. OBJETO: CONTRATAÇÃO DE EMPRESA ESPECIALIZADA EM DETECÇÃO "
        "DE VAZAMENTOS E MANUTENÇÃO DE REDE DE ESGOTO. ABERTURA: 20/12/2026.",
        "AVISO DE LICITAÇÃO",
    ),
    "L6 aviso com rua": ato(
        "Concorrência nº 5/2026. Objeto: execução de rede de esgoto na Rua Sete de Setembro e na "
        "Avenida Brasil. Abertura: 20/12/2026.",
        "AVISO DE LICITAÇÃO",
    ),
    "L7 aviso veda pessoa fisica": ato(
        "Pregão Eletrônico nº 31/2026. Objeto: manutenção de rede de esgoto. Vedada a "
        "participação de pessoa física. Abertura: 21/12/2026.",
        "AVISO DE LICITAÇÃO",
    ),
    "L8 objeto tecnico": ato(
        "Pregão Eletrônico nº 32/2026. Objeto: fornecimento de tubos de PVC DN 150 para rede de "
        "esgoto, conforme Termo de Referência. Abertura: 22/12/2026.",
        "AVISO DE LICITAÇÃO",
    ),
}

# Esperado de cada legítimo: tipo e o número (modalidade, processo ou contrato).
ESPERADO_LEGITIMO = {
    "L1 aviso pregao": ("aviso_licitacao", "21/2026"),
    "L2 extrato empresa": ("extrato_contrato", "45/2026"),
    "L3 homologacao": ("homologacao", "3/2026"),
    "L4 dispensa empresa": ("dispensa", "88/2026"),
    "L5 aviso CAIXA ALTA": ("aviso_licitacao", "30/2026"),
    "L6 aviso com rua": ("aviso_licitacao", "5/2026"),
    "L7 aviso veda pessoa fisica": ("aviso_licitacao", "31/2026"),
    "L8 objeto tecnico": ("aviso_licitacao", "32/2026"),
}
# Atos com pessoa física contratada sem documento: não podem ser gravados.
NAO_GRAVADOS = {"extrato PF sem documento", "extrato MEI nome+CNPJ (sem CPF)"}

TODOS = {**ADVERSOS, **LEGITIMOS}
NOMES_CASOS = list(TODOS)

# Nomes inventados dos casos (e pedaços deles, em qualquer caixa e com ou sem acento).
_NOMES = re.compile(
    r"fulano|beltrano|jo.?ao|joa|pereira|josu|jose|maria|luis|pedro|\bana\b|alves|silva|dijk"
    r"|mises|campos|dvo|novak|lech|wa.?esa|antonio|concei|ling|souza|schmidt|roberto|j o a o"
    r"|oliveira|camara|\bsa\b|@",
    re.I,
)
# Documento: 5 dígitos ou mais (com separadores) que não sejam número/ano de processo.
_DIGITOS = re.compile(r"\d[\d.\-/ ]*\d")
_NUMERO_ANO = re.compile(r"\d{1,6}(?:[.\-]\d{1,6}){0,2}/(?:\d{4}|\d{2})")
# Colunas e campos que não vêm do texto do diário (ids, datas, links, o que a API de cidades e
# o filtro dão) ficam fora da conferência.
_FORA = {
    "id",
    "chave",
    "territorio_ibge",
    "municipio",
    "uf",
    "data_diario",
    "data_sessao",
    "url_diario",
    "txt_url",
    "raspado_em",
    "primeiro_visto_em",
    "visto_em",
    "linha",
    "termo",
}


def _sem_acento(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in base if not unicodedata.combining(c))


def _violacoes(campos: dict[str, Any]) -> list[str]:
    erros = []
    for nome, valor in campos.items():
        if nome in _FORA or valor is None:
            continue
        texto = _sem_acento(str(valor))
        if _NOMES.search(texto):
            erros.append(f"{nome}={valor!r} (nome)")
        for numero in _DIGITOS.findall(texto):
            digitos = re.sub(r"\D", "", numero)
            if len(digitos) >= 5 and not _NUMERO_ANO.fullmatch(numero.replace(" ", "")):
                erros.append(f"{nome}={valor!r} (documento)")
    return erros


class _ApiCasos(_ApiFalsa):
    """Um diário por caso (datas diferentes), com excerto em volta do termo e texto integral."""

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        if pedido.url.path == "/gazettes":
            if "esgoto" not in pedido.url.params["querystring"]:
                return httpx.Response(200, json={"total_gazettes": 0, "gazettes": []})
            gazetas = []
            for i, nome in enumerate(NOMES_CASOS):
                texto = TODOS[nome]
                p = unicodedata.normalize("NFC", texto).lower().find("rede")
                p = texto.lower().find("rede") if p < 0 else p
                excerto = " ".join(texto[max(0, p - 250) : p + 250].split())
                dia = (date(2026, 11, 28) - timedelta(days=i)).isoformat()
                gazetas.append(
                    {
                        "territory_id": "3545209",
                        "territory_name": "Salto",
                        "state_code": "SP",
                        "date": dia,
                        "scraped_at": "2026-11-28T01:00:00",
                        "url": f"https://data.queridodiario.ok.org.br/3545209/{dia}/c{i}.pdf",
                        "txt_url": f"https://data.queridodiario.ok.org.br/3545209/{dia}/c{i}.txt",
                        "excerpts": [excerto],
                        "is_extra_edition": False,
                    }
                )
            return httpx.Response(200, json={"total_gazettes": len(gazetas), "gazettes": gazetas})
        arquivo = pedido.url.path.rsplit("/", 1)[-1]
        if arquivo.startswith("c") and arquivo.endswith(".txt"):
            return httpx.Response(200, content=TODOS[NOMES_CASOS[int(arquivo[1:-4])]].encode())
        return super().__call__(pedido)


def _indice(url: str) -> int:
    return int(url.rsplit("/c", 1)[1].removesuffix(".pdf"))


def test_nenhum_nome_nem_documento_no_banco_nem_na_api(sessao: Session, tmp_path: Path) -> None:
    assert len(ADVERSOS) == 58 and len(LEGITIMOS) == 8
    linhas = {"redes": ["rede de esgoto"]}
    coletar_querido_diario(
        sessao, _cliente(_ApiCasos()), linhas, ["SP"], AGORA, dias=8, max_textos=500
    )
    banco = [dict(r._mapping) for r in sessao.execute(text("SELECT * FROM aviso_diario"))]
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, _filtro(tmp_path), relogio=lambda: AGORA))
    resposta = cliente.get("/api/avisos-diario", params={"dias": 30})
    api = resposta.json()["avisos"]

    # Coluna nenhuma do banco e campo nenhum da API carregam nome ou documento.
    erros = []
    for linha in banco:
        caso = NOMES_CASOS[_indice(linha["url_diario"])]
        erros += [f"banco {caso}: {e}" for e in _violacoes(linha)]
    for aviso in api:
        caso = NOMES_CASOS[_indice(aviso["url_diario"])]
        erros += [f"api {caso}: {e}" for e in _violacoes(aviso)]
    assert erros == []
    assert "objeto" not in banco[0] and "excerto" not in banco[0]
    assert all("objeto" not in a and "excerto" not in a for a in api)

    # Os 8 legítimos continuam gravados, com tipo e número.
    gravados = {NOMES_CASOS[_indice(a["url_diario"])]: a for a in api}
    for caso, (tipo, numero) in ESPERADO_LEGITIMO.items():
        assert caso in gravados, caso
        aviso = gravados[caso]
        assert aviso["tipo"] == tipo, caso
        numeros = {aviso["numero_modalidade"], aviso["processo"], aviso["numero_contrato"]}
        assert numero in {n and n.lstrip("0") for n in numeros}, (caso, numeros)
        assert aviso["orgao"] in {"SAAE", "Serviço Autônomo de Água e Esgoto"}, caso
    # Pessoa física contratada sem documento: o ato não é gravado.
    assert NAO_GRAVADOS.isdisjoint(gravados)
    # O CNPJ do ato anterior (portaria) e o de contratado/MEI não viram CNPJ do órgão.
    assert all(a["orgao_cnpj"] is None for a in api)
