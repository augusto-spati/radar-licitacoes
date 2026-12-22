import hashlib
import io
import json
import zipfile
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from pdf_minimo import pdf_com_texto
from radar.analise import (
    AlvoAnalise,
    AnaliseEdital,
    ArmazemLocal,
    CacheBanco,
    ClienteArquivosPNCP,
    ConfigArbitragem,
    ConfigVerificacao,
    Dependencias,
    DocumentoEdital,
    DocumentosCaesb,
    Pedido,
    ProvedorComCache,
    Resposta,
    SemDocumentos,
    TetoAtingido,
    analisar_edital,
    carregar_config_ia,
    carregar_perfil,
    gasto_do_mes,
    ja_analisado,
    obter_analise,
    pagina_no_documento,
    versao_prompt_atual,
)
from radar.analise.arquivos_caesb import cliente_caesb

RAIZ = Path(__file__).resolve().parents[2]
DADOS = RAIZ / "tests" / "dados" / "ia"
PDF_TEXTO = (DADOS / "edital_texto.pdf").read_bytes()
PDF_ESCANEADO = (DADOS / "edital_escaneado.pdf").read_bytes()
BASE = "https://pncp.gov.br/pncp-api/v1"
ID = "78200482000110-1-000298/2026"
LISTAGEM = "/pncp-api/v1/orgaos/78200482000110/compras/2026/298/arquivos"
AGORA = datetime(2026, 11, 27, 12, tzinfo=UTC)
CONFIG = carregar_config_ia(RAIZ / "config" / "ia.toml")
PERFIL = carregar_perfil(RAIZ / "config" / "perfil.toml")
MODELO = CONFIG.modelo_padrao


def _doc(seq: int, tipo: str = "Edital") -> dict[str, object]:
    return {
        "sequencialDocumento": seq,
        "url": f"{BASE}/orgaos/78200482000110/compras/2026/298/arquivos/{seq}",
        "titulo": f"doc{seq}.pdf",
        "tipoDocumentoNome": tipo,
        "statusAtivo": True,
    }


class Rede:
    def __init__(self, documentos: dict[int, bytes]) -> None:
        self.documentos = documentos
        self.caminhos: list[str] = []

    def tratar(self, requisicao: httpx.Request) -> httpx.Response:
        self.caminhos.append(requisicao.url.path)
        if requisicao.url.path == LISTAGEM:
            return httpx.Response(200, json=[_doc(seq) for seq in self.documentos])
        seq = int(requisicao.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, content=self.documentos[seq])

    def cliente(self) -> ClienteArquivosPNCP:
        http = httpx.Client(base_url=BASE, transport=httpx.MockTransport(self.tratar))
        return ClienteArquivosPNCP(http, pausa_s=0, espera_base=0)


def _resposta_padrao(pedido: Pedido) -> str:
    return json.dumps(
        {
            "achados": [
                {
                    "campo": "capital_social_minimo",
                    "valor": "",
                    "numero": 250000,
                    "unidade": "reais",
                    "trecho": "capital social mínimo de R$ 250.000,00",
                },
                {
                    "campo": "consorcio",
                    "valor": "vedado",
                    "numero": None,
                    "unidade": "",
                    "trecho": "É vedada a participação de empresas reunidas em consórcio.",
                },
            ]
        },
        ensure_ascii=False,
    )


class ProvedorFalso:
    def __init__(self, responder: Callable[[Pedido], str] = _resposta_padrao) -> None:
        self.responder = responder
        self.chamadas = 0

    def gerar(self, pedido: Pedido) -> Resposta:
        self.chamadas += 1
        return Resposta(
            texto=self.responder(pedido), tokens_entrada=1000, tokens_saida=100, latencia_ms=1
        )


class ProvedorProibido:
    def gerar(self, pedido: Pedido) -> Resposta:
        raise AssertionError("o provedor não devia ser chamado")


def _dep(rede: Rede, tmp_path: Path, provedor: object) -> Dependencias:
    return Dependencias(
        cliente_arquivos=rede.cliente(),
        armazem=ArmazemLocal(tmp_path),
        provedor=provedor,  # type: ignore[arg-type]
        config=CONFIG,
        perfil=PERFIL,
        modelo=MODELO,
    )


ALVO = AlvoAnalise(fonte="pncp", id_na_fonte=ID, valor_estimado=Decimal("1000000"))


def _contar(sessao: Session, modelo: type) -> int:
    return int(sessao.scalar(select(func.count()).select_from(modelo)) or 0)


def test_analisa_e_grava_documento_e_analise(sessao: Session, tmp_path: Path) -> None:
    provedor = ProvedorFalso()
    analise = analisar_edital(sessao, ALVO, _dep(Rede({1: PDF_TEXTO}), tmp_path, provedor), AGORA)

    assert provedor.chamadas == 1
    assert analise.veredito == "apto"
    assert not analise.incompleta
    assert analise.exigencias["capital_social_minimo"]["pagina"] == 1
    assert analise.exigencias["consorcio"]["pagina"] == 2
    preco = CONFIG.preco(MODELO)  # 1000 tokens de entrada e 100 de saída ao preço do padrão
    assert analise.custo_usd == (1000 * preco.entrada_usd_mtok + 100 * preco.saida_usd_mtok) / 10**6
    assert (analise.documentos_lidos, analise.documentos_disponiveis) == (1, 1)
    assert analise.execucoes == 1
    [documento] = sessao.scalars(select(DocumentoEdital)).all()
    assert documento.status == "extraido"
    assert documento.paginas == 2
    assert (tmp_path / "documentos" / f"{documento.sha256}.pdf").is_file()
    assert (tmp_path / "textos" / f"{documento.sha256}.json").is_file()

    lida = obter_analise(sessao, "pncp", ID, MODELO)
    assert lida is not None
    assert lida.analise.id == analise.id
    assert [d.sequencial for d in lida.documentos] == [1]
    assert obter_analise(sessao, "pncp", ID, "outro") is None


def test_zip_e_escaneado_nao_chamam_provedor(sessao: Session, tmp_path: Path) -> None:
    rede = Rede({1: b"PK\x03\x04zip", 2: PDF_ESCANEADO})
    analise = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorProibido()), AGORA)

    assert analise.veredito == "verificar"
    assert analise.incompleta
    status = sorted(d.status for d in sessao.scalars(select(DocumentoEdital)))
    # Assinatura de ZIP que não abre é arquivo corrompido (M8), não "ZIP sem edital".
    assert status == ["falha", "sem_texto"]


def test_documento_que_falha_marca_incompleta(sessao: Session, tmp_path: Path) -> None:
    rede = Rede({1: PDF_TEXTO, 2: b"%PDF-1.4 corrompido"})
    analise = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert analise.incompleta
    assert analise.veredito == "verificar"
    status = {d.sequencial: d.status for d in sessao.scalars(select(DocumentoEdital))}
    assert status == {1: "extraido", 2: "falha"}
    assert (analise.documentos_lidos, analise.documentos_disponiveis) == (1, 2)


def test_teto_no_meio_nao_grava_analise_mas_guarda_documentos(
    sessao: Session, tmp_path: Path
) -> None:
    class ProvedorComTeto:
        def __init__(self) -> None:
            self.chamadas = 0

        def gerar(self, pedido: Pedido) -> Resposta:
            self.chamadas += 1
            if self.chamadas == 2:
                raise TetoAtingido("teto")
            return Resposta(
                texto='{"achados": []}', tokens_entrada=1, tokens_saida=1, latencia_ms=1
            )

    grande = Rede({1: PDF_TEXTO})
    provedor = ProvedorComTeto()
    config = replace(CONFIG, caracteres_por_trecho=300)
    dep = replace(_dep(grande, tmp_path, provedor), config=config)
    with pytest.raises(TetoAtingido):
        analisar_edital(sessao, ALVO, dep, AGORA)
    assert provedor.chamadas == 2
    assert _contar(sessao, AnaliseEdital) == 0
    # O documento foi gravado na sua própria transação curta, antes de chamar o modelo.
    assert _contar(sessao, DocumentoEdital) == 1


def test_pdf_ja_no_armazem_nao_baixa_de_novo(sessao: Session, tmp_path: Path) -> None:
    rede = Rede({1: PDF_TEXTO})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    rede.caminhos.clear()

    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert rede.caminhos == [LISTAGEM]


def test_refazer_regrava_upsert(sessao: Session, tmp_path: Path) -> None:
    rede = Rede({1: PDF_TEXTO})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)

    def sem_consorcio(pedido: Pedido) -> str:
        return '{"achados": []}'

    segunda = analisar_edital(
        sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso(sem_consorcio)), AGORA
    )
    assert _contar(sessao, AnaliseEdital) == 1
    assert segunda.exigencias["consorcio"] is None
    # Mesma versão do prompt: a linha é sobrescrita, o contador guarda a reexecução.
    assert segunda.execucoes == 2
    assert _contar(sessao, DocumentoEdital) == 1


def test_fonte_que_nao_e_pncp(sessao: Session, tmp_path: Path) -> None:
    alvo = AlvoAnalise(fonte="sanepar", id_na_fonte="OE-1/26", valor_estimado=None)
    with pytest.raises(ValueError):
        analisar_edital(sessao, alvo, _dep(Rede({}), tmp_path, ProvedorProibido()), AGORA)


def test_pagina_inicial_de_cada_documento(sessao: Session, tmp_path: Path) -> None:
    # Dois PDFs de 2 páginas: o texto juntado tem 4 páginas; o 2º começa na 3.
    rede = Rede({1: PDF_TEXTO, 2: PDF_TEXTO})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    inicio = {d.sequencial: d.pagina_inicial for d in sessao.scalars(select(DocumentoEdital))}
    assert inicio == {1: 1, 2: 3}

    # Na releitura (texto já no armazém) a página inicial continua certa.
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    sessao.expire_all()
    inicio = {d.sequencial: d.pagina_inicial for d in sessao.scalars(select(DocumentoEdital))}
    assert inicio == {1: 1, 2: 3}


def test_documento_sem_texto_nao_tem_pagina_inicial(sessao: Session, tmp_path: Path) -> None:
    rede = Rede({1: PDF_ESCANEADO, 2: PDF_TEXTO})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    inicio = {d.sequencial: d.pagina_inicial for d in sessao.scalars(select(DocumentoEdital))}
    assert inicio == {1: None, 2: 1}


def test_recomparar_refaz_veredito_com_perfil_novo_sem_ia(sessao: Session, tmp_path: Path) -> None:
    from radar.analise import recomparar

    # Capital mínimo de R$ 250 mil no edital; o perfil de exemplo tem 1 milhão: apto.
    analisar_edital(sessao, ALVO, _dep(Rede({1: PDF_TEXTO}), tmp_path, ProvedorFalso()), AGORA)
    menor = PERFIL.model_copy(update={"capital_social": Decimal("100000")})

    assert recomparar(sessao, menor) == (1, 1, 0)
    sessao.expire_all()
    [analise] = sessao.scalars(select(AnaliseEdital)).all()
    assert analise.veredito == "inapto"
    [capital] = [i for i in analise.comparacao["itens"] if i["campo"] == "capital_social_minimo"]
    assert capital["situacao"] == "nao_atende"
    assert recomparar(sessao, menor) == (1, 0, 0)  # idempotente
    assert recomparar(sessao, PERFIL) == (1, 1, 0)


def test_recomparar_pula_a_analise_que_nao_valida_e_segue(
    sessao: Session, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    from radar.analise import recomparar

    analisar_edital(sessao, ALVO, _dep(Rede({1: PDF_TEXTO}), tmp_path, ProvedorFalso()), AGORA)
    [boa] = sessao.scalars(select(AnaliseEdital)).all()
    quebrada = AnaliseEdital(
        fonte="pncp",
        id_na_fonte="quebrada/2026",
        modelo=MODELO,
        versao_prompt="v",
        hash_documentos="h",
        veredito="apto",
        incompleta=False,
        # Formato antigo que o esquema de hoje recusa, com um texto que não pode ir ao log.
        exigencias={"capital_social_minimo": "segredo do edital antigo"},
        comparacao={"veredito": "apto", "itens": []},
        trechos=0,
        trechos_invalidos=0,
        achados_descartados=0,
        truncado=False,
        tokens_entrada=1,
        tokens_saida=1,
        custo_usd=0,
    )
    sessao.add(quebrada)
    sessao.flush()
    id_quebrada = quebrada.id
    menor = PERFIL.model_copy(update={"capital_social": Decimal("100000")})

    with caplog.at_level(logging.WARNING, logger="radar"):
        resultado = recomparar(sessao, menor)

    assert resultado == (2, 1, 1)
    assert (resultado.analises, resultado.mudaram, resultado.puladas) == (2, 1, 1)
    sessao.expire_all()
    assert sessao.get(AnaliseEdital, boa.id).veredito == "inapto"  # type: ignore[union-attr]
    intacta = sessao.get(AnaliseEdital, id_quebrada)
    assert intacta is not None and intacta.comparacao == {"veredito": "apto", "itens": []}
    [aviso] = [r for r in caplog.records if r.getMessage() == "recomparacao_pulada"]
    assert aviso.__dict__["analise_id"] == id_quebrada
    assert aviso.__dict__["erro"] == "ValidationError"
    for registro in caplog.records:
        assert "segredo" not in " ".join(str(v) for v in registro.__dict__.values())


def _zip(arquivos: dict[str, bytes]) -> bytes:
    import io
    import zipfile

    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as pacote:
        for nome, dados in arquivos.items():
            pacote.writestr(nome, dados)
    return saida.getvalue()


def test_documento_em_zip_le_o_edital_de_dentro(sessao: Session, tmp_path: Path) -> None:
    # Como a Prefeitura de Patrocínio Paulista publica no PNCP: o edital num ZIP.
    rede = Rede({1: _zip({"EDITAL - CONCORRENCIA ELETRONICA 03 2026.pdf": PDF_TEXTO})})
    analise = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert analise.veredito == "apto"
    [documento] = sessao.scalars(select(DocumentoEdital)).all()
    assert documento.status == "extraido"
    assert documento.titulo == "doc1.pdf › EDITAL - CONCORRENCIA ELETRONICA 03 2026.pdf"


def test_zip_sem_edital_fica_nao_pdf_com_motivo(sessao: Session, tmp_path: Path) -> None:
    rede = Rede({1: _zip({"ANEXO XVIII - BDI.pdf": PDF_TEXTO}), 2: PDF_TEXTO})
    analise = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    # O ZIP só tinha anexo que a análise não lê: não falta nada, a análise não é incompleta.
    assert not analise.incompleta
    assert (analise.documentos_lidos, analise.documentos_disponiveis) == (1, 1)
    status = {d.sequencial: (d.status, d.erro) for d in sessao.scalars(select(DocumentoEdital))}
    assert status[1] == (
        "nao_pdf",
        "ZIP sem edital, termo de referência ou habilitação em PDF ou Word",
    )
    assert status[2] == ("extraido", None)


def _zip_com_crc_errado() -> bytes:
    """ZIP sem compressão com um byte do PDF trocado: abre, mas a leitura da entrada falha."""
    pacote = bytearray(_zip({"EDITAL.pdf": PDF_TEXTO}))
    meio = bytes(pacote).index(PDF_TEXTO) + len(PDF_TEXTO) // 2
    pacote[meio] ^= 0xFF
    return bytes(pacote)


@pytest.mark.parametrize(
    "conteudo",
    [b"PK cortado no meio do download", _zip_com_crc_errado()],
    ids=["nao_abre", "crc_errado"],
)
def test_zip_corrompido_e_falha_de_arquivo_baixado(
    sessao: Session, tmp_path: Path, conteudo: bytes
) -> None:
    """M8 da revisão da extração: o ZIP foi baixado, mas não abre. Fica `falha` com o hash do
    arquivo baixado (a API diz `baixado`, e a tela não mostra "falhou ao baixar"); a análise
    fica incompleta e o edital não para por causa da exceção do zipfile."""
    import hashlib

    from radar.analise.pipeline import ZIP_CORROMPIDO

    rede = Rede({1: conteudo, 2: PDF_TEXTO})
    analise = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)

    assert analise.incompleta and analise.veredito == "verificar"
    documento = sessao.scalars(select(DocumentoEdital).where(DocumentoEdital.sequencial == 1)).one()
    assert documento.status == "falha"
    assert documento.erro is not None and documento.erro.startswith(ZIP_CORROMPIDO)
    assert documento.sha256 == hashlib.sha256(conteudo).hexdigest()
    assert documento.tamanho == len(conteudo)


@pytest.mark.parametrize(
    "erro",
    [
        ValueError("negative seek value"),
        NotImplementedError("zip file version 9.9"),
        UnicodeDecodeError("cp437", b"\xff", 0, 1, "nome da entrada"),
    ],
    ids=["seek", "versao", "nome"],
)
def test_erro_do_zipfile_ao_abrir_e_falha_do_documento(
    sessao: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, erro: Exception
) -> None:
    """Revisão adversária (M-a): o construtor do zipfile também levanta fora do `BadZipFile`.
    Fica `falha` daquele documento; o edital segue com os outros."""
    import radar.analise.pipeline as pipeline

    def quebra(dados: bytes) -> None:
        raise erro

    monkeypatch.setattr(pipeline, "ler_pacote", quebra)
    rede = Rede({1: _zip({"EDITAL.pdf": PDF_TEXTO}), 2: PDF_TEXTO})
    analise = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)

    assert analise.incompleta
    documento = sessao.scalars(select(DocumentoEdital).where(DocumentoEdital.sequencial == 1)).one()
    assert documento.status == "falha"
    assert documento.erro is not None
    assert documento.erro.startswith(f"{pipeline.ZIP_CORROMPIDO}: {type(erro).__name__}")
    assert documento.sha256 == hashlib.sha256(rede.documentos[1]).hexdigest()


def test_zip_com_entradas_demais_e_falha_de_arquivo_baixado(
    sessao: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import radar.analise.pacotes as pacotes

    monkeypatch.setattr(pacotes, "MAX_ENTRADAS", 1)
    rede = Rede({1: _zip({"EDITAL.pdf": PDF_TEXTO, "TR.pdf": PDF_TEXTO}), 2: PDF_TEXTO})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)

    documento = sessao.scalars(select(DocumentoEdital).where(DocumentoEdital.sequencial == 1)).one()
    assert (documento.status, documento.erro) == ("falha", "pacote com mais de 1 arquivos")
    assert documento.sha256 == hashlib.sha256(rede.documentos[1]).hexdigest()


def test_falha_no_download_continua_sem_hash(sessao: Session, tmp_path: Path) -> None:
    class RedeQueFalha(Rede):
        def tratar(self, requisicao: httpx.Request) -> httpx.Response:
            if requisicao.url.path.endswith("/arquivos/1"):
                return httpx.Response(404)
            return super().tratar(requisicao)

    rede = RedeQueFalha({1: PDF_TEXTO, 2: PDF_TEXTO})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)

    documento = sessao.scalars(select(DocumentoEdital).where(DocumentoEdital.sequencial == 1)).one()
    assert (documento.status, documento.sha256) == ("falha", None)


def test_so_zips_de_anexos_e_sem_documento(sessao: Session, tmp_path: Path) -> None:
    from radar.analise import SemDocumentos

    rede = Rede({1: _zip({"ANEXO XV - PLANILHA ORCAMENTARIA.pdf": PDF_TEXTO})})
    with pytest.raises(SemDocumentos):
        analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorProibido()), AGORA)
    assert _contar(sessao, AnaliseEdital) == 0


_CAPITAL_PCT = "capital social mínimo de 10% do valor estimado da contratação"
_VALOR = "O valor estimado da contratação é de R$ 3.000.000,00"
_LOCAL = "As obras serão executadas no município de Ponta Grossa"
PDF_SEM_VALOR_NA_FONTE = pdf_com_texto(
    [
        [
            "EDITAL DE LICITAÇÃO - OBRA DE REDE DE ESGOTO",
            f"8.3. Qualificação econômico-financeira: {_CAPITAL_PCT}.",
            f"2.1. {_VALOR} (três milhões de reais).",
            f"1.2. {_LOCAL}, Estado do Paraná.",
            "Texto do edital para passar do mínimo de caracteres por página. " * 3,
        ]
    ]
)


_ACHADOS_DO_EDITAL = [
    ("capital_social_minimo", "percentual", 10, "%", _CAPITAL_PCT),
    ("valor_estimado", "", 3000000, "reais", _VALOR),
    ("municipio_execucao", "Ponta Grossa", None, "", _LOCAL),
]


def _resposta_com_dados_do_edital(pedido: Pedido) -> str:
    return _resposta_com(_ACHADOS_DO_EDITAL)


_VALOR_2 = "O valor global da contratação é de R$ 2.000.000,00"
_LOCAL_2 = "As obras serão executadas no município de Castro"
PDF_EM_CONFLITO = pdf_com_texto(
    [
        [
            f"2.1. {_VALOR} (três milhões de reais).",
            f"2.2. {_VALOR_2} (dois milhões de reais).",
            f"1.2. {_LOCAL}, Estado do Paraná.",
            f"1.3. {_LOCAL_2}, Estado do Paraná.",
            "Texto do edital para passar do mínimo de caracteres por página. " * 3,
        ]
    ]
)


def test_valor_e_municipio_em_conflito_nao_vao_para_as_colunas(
    sessao: Session, tmp_path: Path
) -> None:
    achados = [
        ("valor_estimado", "", 3000000, "reais", _VALOR),
        ("valor_estimado", "", 2000000, "reais", _VALOR_2),
        ("municipio_execucao", "Ponta Grossa", None, "", _LOCAL),
        ("municipio_execucao", "Castro", None, "", _LOCAL_2),
    ]
    alvo = replace(ALVO, valor_estimado=None)
    provedor = ProvedorFalso(lambda pedido: _resposta_com(achados))
    analise = analisar_edital(
        sessao, alvo, _dep(Rede({1: PDF_EM_CONFLITO}), tmp_path, provedor), AGORA
    )

    assert analise.valor_estimado_edital is None
    assert analise.municipio_edital is None
    assert not analise.orcamento_sigiloso
    # A evidência fica, com o conflito marcado.
    assert analise.exigencias["valor_estimado"]["conflito"] is True
    assert analise.exigencias["municipio_execucao"]["conflito"] is True


def _resposta_com(achados: list[tuple[str, str, float | None, str, str]]) -> str:
    return json.dumps(
        {
            "achados": [
                {"campo": c, "valor": v, "numero": n, "unidade": u, "trecho": t}
                for c, v, n, u, t in achados
            ]
        },
        ensure_ascii=False,
    )


def test_sem_valor_da_fonte_grava_os_dados_do_edital_e_resolve_o_capital(
    sessao: Session, tmp_path: Path
) -> None:
    alvo = replace(ALVO, valor_estimado=None)
    rede = Rede({1: PDF_SEM_VALOR_NA_FONTE})
    analise = analisar_edital(
        sessao, alvo, _dep(rede, tmp_path, ProvedorFalso(_resposta_com_dados_do_edital)), AGORA
    )

    assert analise.valor_estimado_edital == Decimal("3000000")
    assert analise.municipio_edital == "Ponta Grossa"
    assert not analise.orcamento_sigiloso
    capital = analise.exigencias["capital_social_minimo"]
    assert Decimal(capital["numero"]) == Decimal("300000")
    assert capital["observacao"] == "10% do valor estimado tirado do edital"
    [item] = [i for i in analise.comparacao["itens"] if i["campo"] == "capital_social_minimo"]
    assert item["situacao"] != "verificar"


def test_com_valor_da_fonte_o_capital_usa_o_da_fonte(sessao: Session, tmp_path: Path) -> None:
    rede = Rede({1: PDF_SEM_VALOR_NA_FONTE})
    analise = analisar_edital(
        sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso(_resposta_com_dados_do_edital)), AGORA
    )
    # O do edital fica gravado (é o que o texto diz), mas a fonte vence na conta e na leitura.
    assert analise.valor_estimado_edital == Decimal("3000000")
    assert Decimal(analise.exigencias["capital_social_minimo"]["numero"]) == Decimal("100000")


URL_CAESB = "https://arquivos.portaldecompraspublicas.com.br/v1/download/" + "ab" * 32
BRUTO_CAESB = {
    "detalhe": {
        "documentos": [
            {"nome": "Edital e Anexos.zip", "tipo": "Edital", "url": URL_CAESB, "tipoDownLoad": 0}
        ]
    }
}
ALVO_CAESB = AlvoAnalise(
    fonte="caesb", id_na_fonte="CAESB-524461", valor_estimado=None, bruto=BRUTO_CAESB
)


def _zip(arquivos: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as pacote:
        for nome, dados in arquivos.items():
            pacote.writestr(nome, dados)
    return buffer.getvalue()


def _rodadas_caesb(
    sessao: Session, tmp_path: Path, resposta: httpx.Response, rodadas: int
) -> tuple[list[str], list[str]]:
    """`rodadas` análises do mesmo edital, cada uma com um cliente novo (como cada dia)."""
    pedidos: list[str] = []

    def tratar(requisicao: httpx.Request) -> httpx.Response:
        pedidos.append(str(requisicao.url))
        return resposta

    desfechos: list[str] = []
    base = _dep(Rede({}), tmp_path, ProvedorFalso())
    for _ in range(rodadas):
        http = httpx.Client(transport=httpx.MockTransport(tratar))
        dep = replace(base, documentos_caesb=DocumentosCaesb(cliente_caesb(http, pausa_s=0)))
        try:
            desfechos.append(analisar_edital(sessao, ALVO_CAESB, dep, AGORA).veredito)
        except SemDocumentos:
            desfechos.append("sem_documentos")
    return pedidos, desfechos


def test_caesb_nao_baixa_o_zip_de_novo_numa_segunda_analise(
    sessao: Session, tmp_path: Path
) -> None:
    resposta = httpx.Response(200, content=_zip({"Edital LC 198-2026.pdf": PDF_TEXTO}))
    pedidos, desfechos = _rodadas_caesb(sessao, tmp_path, resposta, 2)

    assert pedidos == [URL_CAESB]  # um download só, nas duas rodadas
    assert desfechos == ["apto", "apto"]
    [documento] = sessao.scalars(
        select(DocumentoEdital).where(DocumentoEdital.fonte == "caesb")
    ).all()
    assert documento.url == f"{URL_CAESB}#Edital LC 198-2026.pdf"


@pytest.mark.parametrize(
    ("resposta", "status"),
    [
        (httpx.Response(200, content=_zip({"Planilha.xlsx": b"x"})), "nao_pdf"),
        (httpx.Response(500), "falha"),
        (httpx.Response(429), "falha"),
    ],
)
def test_caesb_zip_sem_documento_e_tentado_uma_vez_em_tres_rodadas(
    sessao: Session, tmp_path: Path, resposta: httpx.Response, status: str
) -> None:
    pedidos, desfechos = _rodadas_caesb(sessao, tmp_path, resposta, 3)

    assert pedidos == [URL_CAESB]
    assert desfechos == ["sem_documentos"] * 3
    [tentativa] = sessao.scalars(
        select(DocumentoEdital).where(DocumentoEdital.fonte == "caesb")
    ).all()
    assert (tentativa.url, tentativa.status) == (URL_CAESB, status)
    assert tentativa.erro and tentativa.baixado_em == AGORA


# --- Revisão da ia-campos: a minuta do contrato é informativa (I3, I5) --------------------------
class RedeComTipos(Rede):
    """Como `Rede`, com o tipo de cada documento na listagem do PNCP."""

    def __init__(self, documentos: dict[int, bytes], tipos: dict[int, str]) -> None:
        super().__init__(documentos)
        self.tipos = tipos

    def tratar(self, requisicao: httpx.Request) -> httpx.Response:
        if requisicao.url.path == LISTAGEM:
            self.caminhos.append(requisicao.url.path)
            return httpx.Response(
                200, json=[_doc(seq, self.tipos.get(seq, "Edital")) for seq in self.documentos]
            )
        return super().tratar(requisicao)


@pytest.mark.parametrize("minuta", [PDF_ESCANEADO, b"%PDF-1.4 corrompido"])
def test_minuta_que_falha_nao_tira_o_apto(sessao: Session, tmp_path: Path, minuta: bytes) -> None:
    rede = RedeComTipos({1: PDF_TEXTO, 2: minuta}, {2: "Minuta do Contrato"})
    analise = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert not analise.incompleta
    assert analise.veredito == "apto"
    status = {d.sequencial: d.status for d in sessao.scalars(select(DocumentoEdital))}
    assert status[1] == "extraido" and status[2] != "extraido"


def test_edital_que_falha_ao_lado_da_minuta_continua_incompleta(
    sessao: Session, tmp_path: Path
) -> None:
    rede = RedeComTipos(
        {1: PDF_TEXTO, 2: b"%PDF-1.4 corrompido", 3: PDF_TEXTO}, {3: "Minuta do Contrato"}
    )
    analise = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert analise.incompleta and analise.veredito == "verificar"


def test_zip_do_tipo_edital_so_com_a_minuta_nao_vira_apto(sessao: Session, tmp_path: Path) -> None:
    # Antes, a minuta de dentro do ZIP era lida como o edital e, sem exigência nenhuma, dava
    # "apto". Agora o ZIP não tem documento útil e o edital é esperado.
    rede = Rede({1: _zip({"Anexo VII - Minuta do Contrato.pdf": PDF_TEXTO})})
    with pytest.raises(SemDocumentos):
        analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorProibido()), AGORA)
    assert _contar(sessao, AnaliseEdital) == 0


def test_documento_do_tipo_minuta_em_zip_e_lido(sessao: Session, tmp_path: Path) -> None:
    rede = RedeComTipos(
        {1: PDF_TEXTO, 2: _zip({"Minuta do Contrato.pdf": PDF_TEXTO})}, {2: "Minuta do Contrato"}
    )
    analise = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert not analise.incompleta
    status = {d.sequencial: d.status for d in sessao.scalars(select(DocumentoEdital))}
    assert status == {1: "extraido", 2: "extraido"}


# --- Verificação cruzada (segundo modelo, outra família, às cegas) ---

VERIFICACAO = ConfigVerificacao(
    ativa=True,
    modelo="qwen.qwen3-235b-a22b-2507-v1:0",
    teto_mensal_usd=Decimal("2"),
    teto_edital_usd=Decimal("0.03"),
    max_tokens=512,
    max_itens_por_edital=15,
)
CONSORCIO = "É vedada a participação de empresas reunidas em consórcio."


def _responder_com_verificacao(consorcio: str) -> Callable[[Pedido], str]:
    """A 2ª leitura acha o mesmo capital e lê o consórcio como `consorcio`."""

    def responder(pedido: Pedido) -> str:
        if pedido.modelo != VERIFICACAO.modelo:
            return _resposta_padrao(pedido)
        if "capital social" in pedido.texto.split("<edital>", 1)[0]:
            leitura = {
                "encontrado": True,
                "numero": 250000,
                "trecho": "capital social mínimo de R$ 250.000,00",
            }
        else:
            leitura = {"encontrado": True, "valor": consorcio, "trecho": CONSORCIO}
        return json.dumps(leitura, ensure_ascii=False)

    return responder


def test_verificacao_cruzada_marca_e_contabiliza_no_gasto(sessao: Session, tmp_path: Path) -> None:
    falso = ProvedorFalso(_responder_com_verificacao(consorcio="permitido"))
    provedor = ProvedorComCache(falso, CacheBanco(sessao), "gravar", CONFIG)
    dep = replace(_dep(Rede({1: PDF_TEXTO}), tmp_path, provedor), verificacao=VERIFICACAO)

    analise = analisar_edital(sessao, ALVO, dep, AGORA)

    # Sem a verificação daria apto (ver test_analisa_e_grava_documento_e_analise): o consórcio
    # divergiu e virou verificar; o capital foi confirmado, com o número intacto.
    assert analise.veredito == "verificar"
    capital = analise.exigencias["capital_social_minimo"]
    assert (capital["numero"], capital["verificacao"]) == ("250000.0", "confirmada")
    assert analise.exigencias["consorcio"]["valor"] == "vedado"
    assert analise.exigencias["consorcio"]["verificacao"] == "divergente"
    itens = {i["campo"]: i for i in analise.comparacao["itens"]}
    assert itens["consorcio"]["situacao"] == "verificar"
    assert itens["capital_social_minimo"]["verificacao"] == "confirmada"
    assert analise.versao_prompt == versao_prompt_atual(VERIFICACAO) != versao_prompt_atual()
    # Uma extração + duas verificações; o gasto da verificação entra em resposta_llm.
    assert falso.chamadas == 3
    with sessao.get_bind().engine.connect() as conexao:
        # `criada_em` vem do relógio do banco: o mês é o de agora, não o de AGORA (novembro).
        gasto = gasto_do_mes(conexao, datetime.now(UTC), VERIFICACAO.modelo)
        total = gasto_do_mes(conexao, datetime.now(UTC))
    assert gasto == 2 * (1000 * Decimal("0.22") + 100 * Decimal("0.88")) / 1_000_000
    assert total > gasto
    assert analise.custo_usd == total


def test_verificacao_desligada_nao_chama_o_segundo_modelo(sessao: Session, tmp_path: Path) -> None:
    falso = ProvedorFalso(_responder_com_verificacao(consorcio="permitido"))
    desligada = replace(VERIFICACAO, ativa=False)
    dep = replace(_dep(Rede({1: PDF_TEXTO}), tmp_path, falso), verificacao=desligada)

    analise = analisar_edital(sessao, ALVO, dep, AGORA)

    assert falso.chamadas == 1
    assert analise.veredito == "apto"
    assert analise.versao_prompt == versao_prompt_atual()


def test_verificacao_da_mesma_familia_do_extrator_nao_roda(sessao: Session, tmp_path: Path) -> None:
    falso = ProvedorFalso(_responder_com_verificacao(consorcio="permitido"))
    # O padrão é Claude pela API da Anthropic; um Claude no Bedrock é a mesma família.
    assert MODELO.startswith("claude-api:")
    mesma = replace(VERIFICACAO, modelo="us.anthropic.claude-sonnet-4-6")
    dep = replace(_dep(Rede({1: PDF_TEXTO}), tmp_path, falso), verificacao=mesma)

    assert analisar_edital(sessao, ALVO, dep, AGORA).veredito == "apto"
    assert falso.chamadas == 1


def test_verificacao_cruzada_com_modelo_fora_do_ar_nao_bloqueia(
    sessao: Session, tmp_path: Path
) -> None:
    def responder(pedido: Pedido) -> str:
        if pedido.modelo == VERIFICACAO.modelo:
            raise ConnectionError("Bedrock fora do ar")
        return _resposta_padrao(pedido)

    dep = replace(
        _dep(Rede({1: PDF_TEXTO}), tmp_path, ProvedorFalso(responder)), verificacao=VERIFICACAO
    )
    analise = analisar_edital(sessao, ALVO, dep, AGORA)

    assert analise.veredito == "apto"
    assert analise.exigencias["capital_social_minimo"]["verificacao"] == ""


# --- Arbitragem de conflitos (2º modelo escolhe entre os valores do edital) ---

ARBITRAGEM = ConfigArbitragem(
    ativa=True,
    modelo="claude-api:claude-sonnet-5-5",
    teto_mensal_usd=Decimal("3"),
    teto_edital_usd=Decimal("0.10"),
    max_tokens=1024,
    max_itens_por_edital=10,
)
_GARANTIA_5 = "A garantia de execução do contrato será de 5% do valor do contrato"
_GARANTIA_85 = "proposta inferior a 85% do valor orçado, será exigida garantia adicional"
_GARANTIA_10 = "Para o lote 2, a garantia de execução será de 10% do valor do contrato"
PDF_GARANTIA_EM_CONFLITO = pdf_com_texto(
    [
        [
            f"12.1. {_GARANTIA_5}.",
            f"12.2. Na {_GARANTIA_85}.",
            f"12.3. {_GARANTIA_10}.",
            "Texto do edital para passar do mínimo de caracteres por página. " * 3,
        ]
    ]
)


def _responder_com_arbitragem(arbitragem: dict[str, object]) -> Callable[[Pedido], str]:
    def responder(pedido: Pedido) -> str:
        if pedido.modelo == ARBITRAGEM.modelo:
            return json.dumps(arbitragem, ensure_ascii=False)
        return _resposta_com(
            [
                ("garantia_contratual", "", 5, "%", _GARANTIA_5),
                ("garantia_contratual", "", 85, "%", _GARANTIA_85),
                ("garantia_contratual", "", 10, "%", _GARANTIA_10),
            ]
        )

    return responder


def test_arbitragem_resolve_conflito_e_entra_no_custo(sessao: Session, tmp_path: Path) -> None:
    falso = ProvedorFalso(
        _responder_com_arbitragem(
            {
                "ambiguo": False,
                "valor_escolhido_indice": 1,
                "motivo": "o 10% vale só para o lote 2; a regra geral é 5%",
                "trecho_decisivo": _GARANTIA_10,
            }
        )
    )
    provedor = ProvedorComCache(falso, CacheBanco(sessao), "gravar", CONFIG)
    dep = replace(
        _dep(Rede({1: PDF_GARANTIA_EM_CONFLITO}), tmp_path, provedor), arbitragem=ARBITRAGEM
    )

    analise = analisar_edital(sessao, ALVO, dep, AGORA)

    garantia = analise.exigencias["garantia_contratual_percentual"]
    # O 85% (limiar da garantia adicional) nem chega a candidato: passa do teto legal.
    assert [c["numero"] for c in garantia["candidatos"]] == ["10.0", "5.0"]
    assert (garantia["numero"], garantia["conflito"]) == ("5.0", False)
    assert garantia["arbitragem"].startswith("o 10% vale só para o lote 2")
    itens = {i["campo"]: i for i in analise.comparacao["itens"]}
    item = itens["garantia_contratual_percentual"]
    assert item["situacao"] == "atende"
    assert "conflito resolvido por 2º modelo: o 10% vale só" in item["motivo"]
    assert analise.versao_prompt == versao_prompt_atual(arbitragem=ARBITRAGEM)
    assert analise.versao_prompt != versao_prompt_atual()
    assert falso.chamadas == 2
    with sessao.get_bind().engine.connect() as conexao:
        gasto = gasto_do_mes(conexao, datetime.now(UTC), ARBITRAGEM.modelo)
        total = gasto_do_mes(conexao, datetime.now(UTC))
    assert gasto > 0
    assert analise.custo_usd == total


def test_arbitragem_ambigua_ou_desligada_deixa_o_mais_restritivo(
    sessao: Session, tmp_path: Path
) -> None:
    falso = ProvedorFalso(_responder_com_arbitragem({"ambiguo": True}))
    dep = replace(_dep(Rede({1: PDF_GARANTIA_EM_CONFLITO}), tmp_path, falso), arbitragem=ARBITRAGEM)
    analise = analisar_edital(sessao, ALVO, dep, AGORA)
    garantia = analise.exigencias["garantia_contratual_percentual"]
    assert (garantia["numero"], garantia["conflito"], garantia["arbitragem"]) == (
        "10.0",
        True,
        "",
    )
    itens = {i["campo"]: i for i in analise.comparacao["itens"]}
    assert itens["garantia_contratual_percentual"]["situacao"] == "verificar"
    assert falso.chamadas == 2

    desligada = ProvedorFalso(_responder_com_arbitragem({"ambiguo": True}))
    dep = replace(dep, provedor=desligada, arbitragem=replace(ARBITRAGEM, ativa=False))
    analisar_edital(sessao, ALVO, dep, AGORA)
    assert desligada.chamadas == 1


def test_arbitragem_com_modelo_fora_do_ar_nao_bloqueia(sessao: Session, tmp_path: Path) -> None:
    def responder(pedido: Pedido) -> str:
        if pedido.modelo == ARBITRAGEM.modelo:
            raise ConnectionError("API da Anthropic fora do ar")
        return _responder_com_arbitragem({})(pedido)

    dep = replace(
        _dep(Rede({1: PDF_GARANTIA_EM_CONFLITO}), tmp_path, ProvedorFalso(responder)),
        arbitragem=ARBITRAGEM,
    )
    analise = analisar_edital(sessao, ALVO, dep, AGORA)
    assert analise.exigencias["garantia_contratual_percentual"]["conflito"] is True
    # Gravada sem a arbitragem na versão: a próxima rodada não a pula e tenta de novo.
    com_arbitragem = versao_prompt_atual(arbitragem=ARBITRAGEM)
    assert analise.versao_prompt == versao_prompt_atual() != com_arbitragem
    assert not ja_analisado(sessao, ALVO, MODELO, com_arbitragem)

    de_volta = ProvedorFalso(_responder_com_arbitragem(_ESCOLHE_5))
    analise = analisar_edital(sessao, ALVO, replace(dep, provedor=de_volta), AGORA)
    assert analise.versao_prompt == com_arbitragem
    assert analise.exigencias["garantia_contratual_percentual"]["numero"] == "5.0"
    assert ja_analisado(sessao, ALVO, MODELO, com_arbitragem)


_ESCOLHE_5 = {
    "ambiguo": False,
    "valor_escolhido_indice": 1,
    "motivo": "o 10% vale só para o lote 2; a regra geral é 5%",
    "trecho_decisivo": _GARANTIA_10,
}


def test_teto_mensal_da_arbitragem_nao_carimba_a_versao(sessao: Session, tmp_path: Path) -> None:
    falso = ProvedorFalso(_responder_com_arbitragem(_ESCOLHE_5))
    sem_folga = replace(ARBITRAGEM, teto_mensal_usd=Decimal("0.000001"))
    dep = replace(_dep(Rede({1: PDF_GARANTIA_EM_CONFLITO}), tmp_path, falso), arbitragem=sem_folga)
    analise = analisar_edital(sessao, ALVO, dep, AGORA)
    assert falso.chamadas == 1  # só a extração
    assert analise.exigencias["garantia_contratual_percentual"]["conflito"] is True
    assert analise.versao_prompt == versao_prompt_atual()
    assert not ja_analisado(sessao, ALVO, MODELO, versao_prompt_atual(arbitragem=sem_folga))


def test_edital_sem_conflito_carimba_a_versao_com_arbitragem(
    sessao: Session, tmp_path: Path
) -> None:
    falso = ProvedorFalso()
    dep = replace(_dep(Rede({1: PDF_TEXTO}), tmp_path, falso), arbitragem=ARBITRAGEM)
    analise = analisar_edital(sessao, ALVO, dep, AGORA)
    assert falso.chamadas == 1
    assert analise.versao_prompt == versao_prompt_atual(arbitragem=ARBITRAGEM)


def test_extracao_com_o_modelo_da_arbitragem_nao_arbitra(sessao: Session, tmp_path: Path) -> None:
    falso = ProvedorFalso(_responder_com_arbitragem(_ESCOLHE_5))
    dep = replace(
        _dep(Rede({1: PDF_GARANTIA_EM_CONFLITO}), tmp_path, falso),
        modelo=ARBITRAGEM.modelo,
        arbitragem=ARBITRAGEM,
    )
    # O falso responde como árbitro a todo pedido do Sonnet: a extração vem de outro jeito.
    falso.responder = lambda pedido: _responder_com_arbitragem({})(replace(pedido, modelo=MODELO))
    analise = analisar_edital(sessao, ALVO, dep, AGORA)
    assert falso.chamadas == 1
    assert analise.exigencias["garantia_contratual_percentual"]["conflito"] is True


# --- Leitura parcial de PDF grande (extração com prazo) -----------------------------------


def _parcial(monkeypatch: pytest.MonkeyPatch, tetos: list[float] | None = None) -> None:
    """O PDF do seq. 1 lido só até o prazo: 2 de 835 páginas."""
    import radar.analise.pipeline as pipeline
    from radar.analise.extracao import TextoExtraido, extrair_paginas

    def falso(dados: bytes, teto_s: float = 600.0) -> TextoExtraido:
        if tetos is not None:
            tetos.append(teto_s)
        texto = extrair_paginas(dados)
        if dados != PDF_TEXTO:
            return texto
        return TextoExtraido(texto.paginas, texto.paginas_sem_texto, paginas_total=835)

    monkeypatch.setattr(pipeline, "extrair_paginas", falso)


def test_pdf_lido_em_parte_entra_no_texto_mas_deixa_a_analise_incompleta(
    sessao: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _parcial(monkeypatch)
    provedor = ProvedorFalso()
    analise = analisar_edital(sessao, ALVO, _dep(Rede({1: PDF_TEXTO}), tmp_path, provedor), AGORA)

    assert provedor.chamadas == 1  # o texto lido foi para o modelo
    assert analise.exigencias["capital_social_minimo"]["pagina"] == 1
    # Tudo o que foi lido atende, mas faltou ler o resto: nunca "apto" por omissão.
    assert analise.incompleta
    assert analise.veredito == "verificar"
    [documento] = sessao.scalars(select(DocumentoEdital)).all()
    assert (documento.status, documento.paginas, documento.paginas_total) == ("parcial", 2, 835)
    assert documento.pagina_inicial == 1


def test_documento_parcial_e_extraido_de_novo_na_reanalise(
    sessao: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _parcial(monkeypatch)
    rede = Rede({1: PDF_TEXTO})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    rede.caminhos.clear()
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert len(rede.caminhos) == 2  # lista e baixa: parcial não vale como texto guardado


def test_reanalise_que_falha_nao_desloca_as_paginas_da_analise_antiga(
    sessao: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M4 da revisão da extração: o parcial (seq. 1) é lido com 2 páginas e depois com 1. Se a
    reanálise falha depois de gravar os documentos, a análise antiga continua achando a página
    certa do seq. 2 (página 3 do texto juntado = página 1 do seq. 2)."""
    import radar.analise.pipeline as pipeline
    from radar.analise.extracao import TextoExtraido, extrair_paginas

    lidas = [2]

    def falso(dados: bytes, teto_s: float = 600.0) -> TextoExtraido:
        texto = extrair_paginas(dados)
        if dados != PDF_TEXTO:
            return texto
        paginas = texto.paginas[: lidas[0]]
        return TextoExtraido(paginas, texto.paginas_sem_texto, paginas_total=835)

    monkeypatch.setattr(pipeline, "extrair_paginas", falso)
    rede = Rede({1: PDF_TEXTO, 2: PDF_SEM_VALOR_NA_FONTE})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)

    def mapa() -> dict[int, tuple[int | None, int | None]]:
        sessao.expire_all()
        documentos = sessao.scalars(select(DocumentoEdital)).all()
        return {d.sequencial: (d.pagina_inicial, d.paginas) for d in documentos}

    assert mapa() == {1: (1, 2), 2: (3, 1)}

    class ProvedorQueFalha:
        def gerar(self, pedido: Pedido) -> Resposta:
            raise TetoAtingido("teto")

    lidas[0] = 1
    with pytest.raises(TetoAtingido):
        analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorQueFalha()), AGORA)

    # Os documentos foram relidos e gravados, mas a numeração continua a da análise gravada.
    assert mapa() == {1: (1, 2), 2: (3, 1)}
    lida = obter_analise(sessao, "pncp", ID, MODELO)
    assert lida is not None
    local = pagina_no_documento(lida.documentos, 3)
    assert local is not None and (local[0].sequencial, local[1]) == (2, 1)

    # A reanálise que dá certo grava a numeração nova junto com a análise.
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert mapa() == {1: (1, 1), 2: (2, 1)}


def _numeracao(sessao: Session) -> dict[int, tuple[int | None, int | None]]:
    sessao.expire_all()
    documentos = sessao.scalars(select(DocumentoEdital)).all()
    return {d.sequencial: (d.pagina_inicial, d.paginas) for d in documentos}


def test_documento_fora_da_rodada_perde_a_numeracao_antiga(sessao: Session, tmp_path: Path) -> None:
    """Revisão adversária (I2): o seq. 1 sai da listagem; a análise nova numera o seq. 2 desde
    a página 1, e a numeração antiga do seq. 1 (páginas 1 e 2) não pode capturar a página 1."""
    analisar_edital(
        sessao,
        ALVO,
        _dep(Rede({1: PDF_TEXTO, 2: PDF_SEM_VALOR_NA_FONTE}), tmp_path, ProvedorFalso()),
        AGORA,
    )
    assert _numeracao(sessao) == {1: (1, 2), 2: (3, 1)}

    rede = Rede({2: PDF_SEM_VALOR_NA_FONTE})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)

    assert _numeracao(sessao) == {1: (None, 2), 2: (1, 1)}
    lida = obter_analise(sessao, "pncp", ID, MODELO)
    assert lida is not None
    local = pagina_no_documento(lida.documentos, 1)
    assert local is not None and (local[0].sequencial, local[1]) == (2, 1)


def test_texto_guardado_ganha_numeracao_na_analise_que_da_certo(
    sessao: Session, tmp_path: Path
) -> None:
    """Revisão adversária (M-h): a 1ª análise falha depois de gravar o documento; na 2ª o texto
    vem do armazém (sem download) e a numeração é gravada com a análise."""

    class ProvedorQueFalha:
        def gerar(self, pedido: Pedido) -> Resposta:
            raise TetoAtingido("teto")

    rede = Rede({1: PDF_TEXTO})
    with pytest.raises(TetoAtingido):
        analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorQueFalha()), AGORA)
    assert _numeracao(sessao) == {1: (None, 2)}

    rede.caminhos.clear()
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert not any(c.endswith("/arquivos/1") for c in rede.caminhos)  # do armazém
    assert _numeracao(sessao) == {1: (1, 2)}


def test_prazo_de_cada_pdf_respeita_o_teto_e_o_orcamento_do_edital(
    sessao: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import radar.analise.pipeline as pipeline

    tetos: list[float] = []
    _parcial(monkeypatch, tetos)
    # Cada leitura do relógio anda 400 s: o orçamento de 1.000 s acaba no 3º documento.
    agora = [0.0]

    def relogio() -> float:
        agora[0] += 400
        return agora[0]

    monkeypatch.setattr(pipeline, "_relogio_documentos", relogio)
    rede = Rede({1: PDF_TEXTO, 2: PDF_TEXTO, 3: PDF_TEXTO})
    dep = replace(
        _dep(rede, tmp_path, ProvedorFalso()),
        prazo_extracao_max_s=500,
        orcamento_documentos_s=1000,
    )
    analise = analisar_edital(sessao, ALVO, dep, AGORA)
    # restante: 1000-400=600 → teto 500; 1000-800=200; 1000-1200 → esgotado: o 3º nem é baixado.
    assert tetos == [500, 200]
    assert not any(c.endswith("/arquivos/3") for c in rede.caminhos)
    terceiro = sessao.scalars(select(DocumentoEdital).where(DocumentoEdital.sequencial == 3)).one()
    assert (terceiro.status, terceiro.erro, terceiro.sha256) == (
        "falha",
        pipeline.SEM_ORCAMENTO,
        None,
    )
    assert analise.incompleta and analise.veredito == "verificar"


def test_pequeno_minimo_de_prazo_quando_sobra_pouco_orcamento(
    sessao: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import radar.analise.pipeline as pipeline

    tetos: list[float] = []
    _parcial(monkeypatch, tetos)
    agora = [0.0]

    def relogio() -> float:
        agora[0] += 495
        return agora[0]

    monkeypatch.setattr(pipeline, "_relogio_documentos", relogio)
    dep = replace(_dep(Rede({1: PDF_TEXTO}), tmp_path, ProvedorFalso()), orcamento_documentos_s=500)
    analisar_edital(sessao, ALVO, dep, AGORA)
    assert tetos == [pipeline.PRAZO_MINIMO_S]  # sobravam 5 s: lê ao menos 30 s


def _documento_falho_por_prazo(sessao: Session, baixado_em: datetime) -> None:
    sessao.execute(
        update(DocumentoEdital)
        .where(DocumentoEdital.sequencial == 2)
        .values(status="falha", erro="extração passou do prazo de 120 s", baixado_em=baixado_em)
    )
    sessao.commit()


def test_falha_por_prazo_da_extracao_antiga_e_analisada_de_novo_uma_vez(
    sessao: Session, tmp_path: Path
) -> None:
    from radar.analise import ja_analisado

    versao = versao_prompt_atual()
    rede = Rede({1: PDF_TEXTO, 2: PDF_TEXTO})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert ja_analisado(sessao, ALVO, MODELO, versao)

    # Como em produção: a parte 2 falhou por prazo na mesma rodada da análise.
    _documento_falho_por_prazo(sessao, AGORA)
    assert not ja_analisado(sessao, ALVO, MODELO, versao)

    depois = datetime(2026, 11, 28, 12, tzinfo=UTC)
    analise = analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), depois)
    assert not analise.incompleta
    status = {d.sequencial: d.status for d in sessao.scalars(select(DocumentoEdital))}
    assert status == {1: "extraido", 2: "extraido"}
    assert ja_analisado(sessao, ALVO, MODELO, versao)


def test_falha_por_prazo_mais_antiga_que_a_analise_nao_reanalisa(
    sessao: Session, tmp_path: Path
) -> None:
    # Documento que saiu da lista do PNCP e ficou com a falha antiga: não reanalisa todo dia.
    from radar.analise import ja_analisado

    rede = Rede({1: PDF_TEXTO, 2: PDF_TEXTO})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    _documento_falho_por_prazo(sessao, datetime(2026, 11, 26, 12, tzinfo=UTC))
    assert ja_analisado(sessao, ALVO, MODELO, versao_prompt_atual())


def test_falha_de_extracao_que_nao_e_o_prazo_antigo_nao_reanalisa(
    sessao: Session, tmp_path: Path
) -> None:
    from radar.analise import ja_analisado

    rede = Rede({1: PDF_TEXTO, 2: b"%PDF-1.4 corrompido"})
    analisar_edital(sessao, ALVO, _dep(rede, tmp_path, ProvedorFalso()), AGORA)
    assert ja_analisado(sessao, ALVO, MODELO, versao_prompt_atual())


# --- Caesb: documento sem texto completo não some na reanálise (revisão, I1) ----------------


def test_caesb_parcial_continua_na_reanalise_e_a_analise_incompleta(
    sessao: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _parcial(monkeypatch)
    resposta = httpx.Response(200, content=_zip({"Edital LC 198-2026.pdf": PDF_TEXTO}))
    pedidos, desfechos = _rodadas_caesb(sessao, tmp_path, resposta, 2)

    assert pedidos == [URL_CAESB]  # a Caesb nunca baixa de novo
    assert desfechos == ["verificar", "verificar"]  # nunca "apto" com leitura parcial
    [documento] = sessao.scalars(
        select(DocumentoEdital).where(DocumentoEdital.fonte == "caesb")
    ).all()
    assert (documento.status, documento.paginas_total) == ("parcial", 835)
    analise = sessao.scalars(select(AnaliseEdital).where(AnaliseEdital.fonte == "caesb")).one()
    assert analise.incompleta
    # O texto lido em parte foi usado na reanálise (o capital vem da página 1 dele).
    assert analise.exigencias["capital_social_minimo"]["pagina"] == 1


def test_caesb_documento_sem_texto_deixa_a_reanalise_incompleta(
    sessao: Session, tmp_path: Path
) -> None:
    resposta = httpx.Response(
        200,
        content=_zip(
            {"Edital LC 198-2026.pdf": PDF_TEXTO, "Termo de Referencia.pdf": PDF_ESCANEADO}
        ),
    )
    pedidos, desfechos = _rodadas_caesb(sessao, tmp_path, resposta, 2)

    assert pedidos == [URL_CAESB]
    status = sorted(
        d.status
        for d in sessao.scalars(select(DocumentoEdital).where(DocumentoEdital.fonte == "caesb"))
    )
    assert status == ["extraido", "sem_texto"]
    # Antes, a 2ª rodada listava só o edital extraído e saía completa ("apto").
    assert desfechos == ["verificar", "verificar"]
