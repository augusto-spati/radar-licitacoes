import copy
import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

import radar.analise
from radar import cli
from radar.analise import (
    AnaliseEdital,
    ClienteArquivosPNCP,
    ConfigIA,
    Pedido,
    Resposta,
    ler_perfil_resumo,
)
from radar.analise.custos import gasto_do_mes
from radar.analise.modelos import RespostaLLM
from radar.analise.provedor import carregar_config_ia
from radar.coleta.trava import obter_trava
from radar.comum import Base, fabrica_sessao
from radar.editais import registrar, registrar_normalizados
from telemetria_memoria import EmissorEmMemoria

RAIZ = Path(__file__).resolve().parent.parent.parent
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
PDF_TEXTO = (RAIZ / "tests" / "dados" / "ia" / "edital_texto.pdf").read_bytes()
AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
BASE = "https://pncp.gov.br/pncp-api/v1"
ABERTO = "78200482000110-1-000298/2026"
OUTRO_ABERTO = "78200482000110-1-000299/2026"

runner = CliRunner()


def _truncar(engine: Engine) -> None:
    tabelas = ", ".join(tabela.name for tabela in Base.metadata.sorted_tables)
    with engine.begin() as conexao:
        conexao.execute(text(f"TRUNCATE {tabelas} RESTART IDENTITY CASCADE"))


class ProvedorFalso:
    chamadas = 0

    def gerar(self, pedido: Pedido) -> Resposta:
        ProvedorFalso.chamadas += 1
        return Resposta(
            texto='{"achados": []}', tokens_entrada=1000, tokens_saida=100, latencia_ms=1
        )


class Rede:
    def __init__(self) -> None:
        self.listagens: list[str] = []
        self.sanepar: list[str] = []

    def tratar(self, requisicao: httpx.Request) -> httpx.Response:
        caminho = requisicao.url.path
        if requisicao.url.host == "www.sanepar.com.br":
            self.sanepar.append(caminho)
            return httpx.Response(200, content=PDF_TEXTO)
        if caminho.endswith("/arquivos"):
            self.listagens.append(caminho)
            return httpx.Response(
                200,
                json=[
                    {
                        "sequencialDocumento": 1,
                        "url": f"{BASE}{caminho.removeprefix('/pncp-api/v1')}/1",
                        "titulo": "edital.pdf",
                        "tipoDocumentoNome": "Edital",
                        "statusAtivo": True,
                    }
                ],
            )
        return httpx.Response(200, content=PDF_TEXTO)


@pytest.fixture
def rede(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[tuple[sessionmaker[Session], Rede]]:
    fabrica = fabrica_sessao(engine)
    rede = Rede()
    ProvedorFalso.chamadas = 0
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    monkeypatch.setattr(cli, "_agora", lambda: AGORA)

    def provedor(config: ConfigIA) -> ProvedorFalso:
        return ProvedorFalso()

    def cliente_arquivos() -> ClienteArquivosPNCP:
        http = httpx.Client(base_url=BASE, transport=httpx.MockTransport(rede.tratar))
        return ClienteArquivosPNCP(http, pausa_s=0, espera_base=0)

    monkeypatch.setattr(cli, "_criar_provedor_ia", provedor)

    def cliente_sanepar() -> ClienteArquivosPNCP:
        http = httpx.Client(
            base_url="https://www.sanepar.com.br", transport=httpx.MockTransport(rede.tratar)
        )
        return ClienteArquivosPNCP(
            http, pausa_s=0, espera_base=0, origem=("https", "www.sanepar.com.br")
        )

    monkeypatch.setattr(cli, "_criar_cliente_arquivos", cliente_arquivos)
    monkeypatch.setattr(cli, "_criar_cliente_sanepar", cliente_sanepar)
    monkeypatch.setenv("RADAR_IA_PROVEDOR", "bedrock")
    monkeypatch.setenv("RADAR_DOCUMENTOS", str(tmp_path / "documentos"))
    monkeypatch.delenv("RADAR_CONFIG_IA", raising=False)
    monkeypatch.delenv("RADAR_CONFIG_PERFIL", raising=False)
    yield fabrica, rede
    _truncar(engine)


@pytest.fixture
def config_filtro(tmp_path: Path) -> Path:
    caminho = tmp_path / "filtro.toml"
    caminho.write_text(
        'ufs = ["SP", "PR"]\nmodalidades = [6]\n\n[linhas]\nperdas = ["hidrometro", "vazamento"]\n',
        encoding="utf-8",
    )
    return caminho


def _registro(
    numero: str, objeto: str = "Leitura de hidrômetros", encerramento: str = "2026-12-11T10:00:00"
) -> dict[str, Any]:
    registro = copy.deepcopy(AMOSTRA)
    registro["numeroControlePNCP"] = numero
    registro["objetoCompra"] = objeto
    registro["unidadeOrgao"]["ufSigla"] = "SP"
    registro["dataEncerramentoProposta"] = encerramento
    registro["situacaoCompraId"] = 1
    return registro


def _sanepar() -> dict[str, Any]:
    return {
        "fonte": "sanepar",
        "id_na_fonte": "OE-345/26",
        "objeto": "Pesquisa de vazamentos não visíveis",
        "orgao_nome": "Sanepar",
        "uf": "PR",
        "modalidade_nome": "Licitação Eletrônica",
        "situacao_original": "Abertura",
        "situacao_normalizada": "aberta",
        "data_encerramento_proposta": "2026-12-10T09:00:00",
        "bruto": {"detalhe": {"anexos": [{"nome": "EDITAL LE 345 2026", "id": "221507"}]}},
    }


def _popular(fabrica: sessionmaker[Session], com_sanepar: bool = False) -> None:
    with fabrica() as sessao:
        registrar(
            sessao,
            [
                _registro(ABERTO),
                _registro(OUTRO_ABERTO),
                _registro("78200482000110-1-000300/2026", encerramento="2026-11-01T10:00:00"),
                _registro("78200482000110-1-000301/2026", objeto="Obra de ponte"),
            ],
        )
        if com_sanepar:
            registrar_normalizados(sessao, [_sanepar()])
        sessao.commit()


def _analisar(config_filtro: Path, *args: str) -> Any:
    return runner.invoke(cli.app, ["analisar", "--config", str(config_filtro), *args])


def _analisados(fabrica: sessionmaker[Session]) -> set[str]:
    with fabrica() as sessao:
        return set(sessao.scalars(select(AnaliseEdital.id_na_fonte)))


def test_analisar_pncp_e_sanepar_abertos_que_casam(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    fabrica, rede_ = rede
    _popular(fabrica, com_sanepar=True)
    resultado = _analisar(config_filtro)
    assert resultado.exit_code == 0, resultado.output
    assert _analisados(fabrica) == {ABERTO, OUTRO_ABERTO, "OE-345/26"}
    # O PDF da Sanepar vem do portal dela, pelo anexo que a coleta guardou.
    assert rede_.sanepar == ["/licitacao/arquivo/221507"]


def test_sanepar_tem_vaga_reservada_na_rodada(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    fabrica, _ = rede
    _popular(fabrica, com_sanepar=True)
    # Com uma vaga só, a Sanepar (encerra depois dos dois do PNCP) ainda entra.
    resultado = _analisar(config_filtro, "--limite", "1")
    assert resultado.exit_code == 0, resultado.output
    assert _analisados(fabrica) == {"OE-345/26"}


def test_saida_nao_tem_resultado_dois_pontos(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    resultado = _analisar(config_filtro)
    assert "resultado:" not in resultado.output
    ultima = resultado.output.strip().splitlines()[-1]
    assert ultima.startswith("analise: 2 analisados, 0 pulados, 0 falhas, US$ ")


def test_analisar_pula_ja_analisado(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    fabrica, rede_falsa = rede
    _popular(fabrica)
    _analisar(config_filtro)
    rede_falsa.listagens.clear()
    chamadas = ProvedorFalso.chamadas

    resultado = _analisar(config_filtro)
    assert resultado.exit_code == 0, resultado.output
    assert "analise: 0 analisados, 2 pulados, 0 falhas" in resultado.output
    assert rede_falsa.listagens == []
    assert ProvedorFalso.chamadas == chamadas


def test_analisar_limite_e_refazer(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    assert "analise: 1 analisados" in _analisar(config_filtro, "--limite", "1").output
    resultado = _analisar(config_filtro, "--refazer")
    assert "analise: 2 analisados, 0 pulados" in resultado.output
    with fabrica() as sessao:
        assert sessao.scalar(select(func.count()).select_from(AnaliseEdital)) == 2


def test_analisar_um_edital_encerrado(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    resultado = _analisar(config_filtro, "--edital", "pncp~78200482000110-1-000300/2026")
    assert resultado.exit_code == 0, resultado.output
    assert _analisados(fabrica) == {"78200482000110-1-000300/2026"}


def test_edital_desconhecido_sai_2(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    assert _analisar(config_filtro, "--edital", "pncp~nada").exit_code == 2


def test_provedor_desligado_sai_2(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RADAR_IA_PROVEDOR", "desligado")
    resultado = _analisar(config_filtro)
    assert resultado.exit_code == 2
    assert "RADAR_IA_PROVEDOR=bedrock" in resultado.output


def test_modelo_so_de_avaliacao_sai_2(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    resultado = _analisar(config_filtro, "--modelo", "us.anthropic.claude-sonnet-4-6")
    assert resultado.exit_code == 2
    assert "só de avaliação" in resultado.output
    assert ProvedorFalso.chamadas == 0


@pytest.mark.parametrize("chave", ["", "preencher"])
def test_modelo_da_api_da_anthropic_sem_chave_sai_2_antes_de_baixar(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    monkeypatch: pytest.MonkeyPatch,
    chave: str,
) -> None:
    # "preencher" é o placeholder do parâmetro write-only do SSM antes da chave real.
    monkeypatch.setenv("ANTHROPIC_API_KEY", chave)
    resultado = _analisar(config_filtro, "--modelo", "claude-api:claude-haiku-5-5")
    assert resultado.exit_code == 2
    assert "chave da Anthropic ausente" in resultado.output
    assert ProvedorFalso.chamadas == 0


@pytest.mark.parametrize(
    ("troca", "argumentos", "mensagem"),
    [
        # `ativa` em string falha alto, em vez de virar True.
        (("ativa = false", 'ativa = "false"'), (), "ativa precisa ser true ou false"),
        # Ligada, a família é comparada com o modelo que de fato extrai (`--modelo`).
        (("ativa = false", "ativa = true"), ("--modelo", "qwen.qwen3-32b-v1:0"), "outra família"),
        # Seção da arbitragem quebrada: falha alto, antes de qualquer chamada.
        (
            ("[arbitragem_conflitos]\nativa = true", '[arbitragem_conflitos]\nativa = "true"'),
            (),
            "arbitragem de conflitos inválida",
        ),
    ],
)
def test_config_da_verificacao_invalida_sai_2(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    troca: tuple[str, str],
    argumentos: tuple[str, ...],
    mensagem: str,
) -> None:
    ia = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    arquivo = tmp_path / "ia.toml"
    arquivo.write_text(ia.replace(*troca), "utf-8")
    monkeypatch.setenv("RADAR_CONFIG_IA", str(arquivo))

    resultado = _analisar(config_filtro, *argumentos)
    assert resultado.exit_code == 2
    assert mensagem in resultado.output
    assert ProvedorFalso.chamadas == 0


def test_teto_sai_1(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    ia = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    arquivo = tmp_path / "ia.toml"
    # O teto da arbitragem (US$ 3) passaria do geral e a config sairia com 2: desligada aqui.
    ia = ia.replace("[arbitragem_conflitos]\nativa = true", "[arbitragem_conflitos]\nativa = false")
    arquivo.write_text(ia.replace("teto_mensal_usd = 40.0", "teto_mensal_usd = 0.0001"), "utf-8")
    monkeypatch.setenv("RADAR_CONFIG_IA", str(arquivo))

    resultado = _analisar(config_filtro)
    assert resultado.exit_code == 1
    assert ProvedorFalso.chamadas == 0
    assert _analisados(fabrica) == set()
    assert "resultado:" not in resultado.output
    assert resultado.output.strip().splitlines()[-1].startswith("analise: 0 analisados")


def test_falha_de_um_edital_nao_para_os_outros(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fabrica, rede_falsa = rede
    _popular(fabrica)
    original = rede_falsa.tratar

    def tratar(requisicao: httpx.Request) -> httpx.Response:
        if "/2026/298/" in requisicao.url.path:
            return httpx.Response(404)
        return original(requisicao)

    monkeypatch.setattr(rede_falsa, "tratar", tratar)
    resultado = _analisar(config_filtro)
    assert resultado.exit_code == 1
    assert "analise: 1 analisados, 0 pulados, 1 falhas" in resultado.output
    assert _analisados(fabrica) == {OUTRO_ABERTO}


def _ia_com(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **trocas: str) -> None:
    ia = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    for velho, novo in trocas.items():
        assert velho in ia
        ia = ia.replace(velho, novo)
    arquivo = tmp_path / "ia-teste.toml"
    arquivo.write_text(ia, encoding="utf-8")
    monkeypatch.setenv("RADAR_CONFIG_IA", str(arquivo))


def test_sem_transacao_aberta_durante_a_chamada_ao_provedor(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    espiao = create_engine(engine.url)
    vistas: list[tuple[int, int]] = []

    class ProvedorEspiao(ProvedorFalso):
        def gerar(self, pedido: Pedido) -> Resposta:
            with espiao.connect() as conexao:
                presas = conexao.scalar(
                    text(
                        "SELECT count(*) FROM pg_stat_activity WHERE pid <> pg_backend_pid()"
                        " AND state LIKE 'idle in transaction%'"
                    )
                )
            vistas.append((engine.pool.checkedout(), int(presas or 0)))  # type: ignore[attr-defined]
            return super().gerar(pedido)

    monkeypatch.setattr(cli, "_criar_provedor_ia", lambda config: ProvedorEspiao())
    resultado = _analisar(config_filtro)
    assert resultado.exit_code == 0, resultado.output
    assert vistas
    assert set(vistas) == {(0, 0)}
    espiao.dispose()


def test_falha_no_meio_mantem_as_respostas_pagas_e_o_gasto(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    _ia_com(
        tmp_path, monkeypatch, **{"caracteres_por_trecho = 30000": "caracteres_por_trecho = 300"}
    )
    pagas: list[int] = []

    class ProvedorQueCai(ProvedorFalso):
        def gerar(self, pedido: Pedido) -> Resposta:
            if ProvedorFalso.chamadas == 1:  # a 2ª chamada da rodada cai
                ProvedorFalso.chamadas += 1
                raise RuntimeError("Bedrock caiu")
            pagas.append(1)
            return super().gerar(pedido)

    monkeypatch.setattr(cli, "_criar_provedor_ia", lambda config: ProvedorQueCai())
    resultado = _analisar(config_filtro, "--limite", "1")
    assert resultado.exit_code == 1
    assert "1 falhas" in resultado.output
    with fabrica() as sessao:
        assert sessao.scalar(select(func.count()).select_from(RespostaLLM)) == len(pagas) == 1
        # `criada_em` vem do relógio do banco (server_default now()): o mês é o de agora, não o
        # de AGORA (fixo em novembro de 2026; a partir de dezembro o teste quebrava).
        # 1000 tokens de entrada e 100 de saída (ProvedorFalso) ao preço do modelo_padrao.
        ia = carregar_config_ia(RAIZ / "config" / "ia.toml")
        preco = ia.preco(ia.modelo_padrao)
        esperado = (1000 * preco.entrada_usd_mtok + 100 * preco.saida_usd_mtok) / 1_000_000
        assert gasto_do_mes(sessao, datetime.now(UTC)) == esperado
        assert sessao.scalar(select(func.count()).select_from(AnaliseEdital)) == 0


def test_orcamento_de_tempo_nao_comeca_edital_novo(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    instantes = [0.0, 0.0]  # início da rodada e 1º edital; depois, 31 min passados
    monkeypatch.setattr(cli, "_relogio_rodada", lambda: instantes.pop(0) if instantes else 1860.0)

    resultado = _analisar(config_filtro)
    assert resultado.exit_code == 0, resultado.output
    assert len(_analisados(fabrica)) == 1
    assert "orçamento de tempo" in resultado.output
    assert "analise: 1 analisados, 0 pulados, 0 falhas" in resultado.output


def test_rodada_concorrente_nao_analisa(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    outro = uuid.uuid4()
    with fabrica() as sessao:
        assert obter_trava(sessao, "analise", outro, timedelta(minutes=30))

    resultado = _analisar(config_filtro)
    assert resultado.exit_code == 0, resultado.output
    assert "outra rodada de análise em andamento" in resultado.output
    assert "resultado:" not in resultado.output
    assert _analisados(fabrica) == set()
    assert ProvedorFalso.chamadas == 0


def test_rodada_solta_a_trava_no_fim(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path, engine: Engine
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    assert _analisar(config_filtro).exit_code == 0
    with engine.connect() as conexao:
        assert conexao.scalar(text("SELECT count(*) FROM trava_fonte")) == 0


# ---------- Telemetria: span da rodada, span por edital, ExecucaoOk ----------

# Só contagens, ids e desfechos: nada do texto do edital nem da resposta do modelo.
ATRIBUTOS_RODADA = {
    "radar.analise.modelo",
    "radar.analise.alvos",
    "radar.analise.analisados",
    "radar.analise.pulados",
    "radar.analise.falhas",
    "radar.analise.adiados",
    "radar.analise.sem_documentos",
    "radar.analise.teto",
    "radar.analise.custo_usd",
}
ATRIBUTOS_EDITAL = {"radar.fonte", "radar.edital.id_na_fonte", "radar.desfecho"}


def test_analisar_span_da_rodada_e_um_por_edital(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    spans: InMemorySpanExporter,
    metricas: EmissorEmMemoria,
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    resultado = _analisar(config_filtro)
    assert resultado.exit_code == 0, resultado.output

    terminados = spans.get_finished_spans()
    (rodada,) = [s for s in terminados if s.name == "analise.rodada"]
    editais = [s for s in terminados if s.name == "analise.edital"]
    assert rodada.parent is None
    assert set(rodada.attributes or {}) == ATRIBUTOS_RODADA
    assert (rodada.attributes or {})["radar.analise.analisados"] == 2
    assert sorted((s.attributes or {})["radar.edital.id_na_fonte"] for s in editais) == [
        ABERTO,
        OUTRO_ABERTO,
    ]
    for span in editais:
        assert span.parent is not None and span.parent.span_id == rodada.context.span_id
        assert set(span.attributes or {}) == ATRIBUTOS_EDITAL
        assert (span.attributes or {})["radar.desfecho"] == "analisado"
        assert span.events == ()
    assert metricas.valores("ExecucaoOk") == [1.0]


def test_analisar_falha_marca_o_span_sem_texto_e_execucao_nao_ok(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    monkeypatch: pytest.MonkeyPatch,
    spans: InMemorySpanExporter,
    metricas: EmissorEmMemoria,
) -> None:
    fabrica, _ = rede
    _popular(fabrica)

    def explode(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("SEGREDO-DO-EDITAL texto que nao pode sair")

    # analisar importa de radar.analise dentro da função: trocar lá basta.
    monkeypatch.setattr(radar.analise, "analisar_edital", explode)
    resultado = _analisar(config_filtro)
    assert resultado.exit_code == 1
    assert "resultado:" not in resultado.output

    terminados = spans.get_finished_spans()
    editais = [s for s in terminados if s.name == "analise.edital"]
    assert len(editais) == 2
    for span in editais:
        assert span.status.status_code == StatusCode.ERROR
        assert span.status.description == "RuntimeError"
        assert (span.attributes or {})["radar.desfecho"] == "falha"
        assert span.events == ()
    for span in terminados:
        assert "SEGREDO" not in repr(dict(span.attributes or {}))
        assert "SEGREDO" not in (span.status.description or "")
    assert metricas.valores("ExecucaoOk") == [0.0]


def test_rodada_concorrente_conta_como_execucao_ok(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    spans: InMemorySpanExporter,
    metricas: EmissorEmMemoria,
) -> None:
    fabrica, _ = rede
    with fabrica() as sessao:
        assert obter_trava(sessao, "analise", uuid.uuid4(), timedelta(minutes=30))
    assert _analisar(config_filtro).exit_code == 0
    assert metricas.valores("ExecucaoOk") == [1.0]
    assert [s.name for s in spans.get_finished_spans()] == ["analise.rodada"]


def _compesa() -> dict[str, Any]:
    return {
        "fonte": "compesa",
        "id_na_fonte": "2026LC168CPL",
        "objeto": "Obras de rede e redução de vazamento em Petrolina",
        "orgao_nome": "COMPESA",
        "uf": "SP",  # o filtro do teste só aceita SP e PR
        "modalidade_nome": "Licitação",
        "situacao_original": "Abertura",
        "situacao_normalizada": "aberta",
        "data_encerramento_proposta": "2026-12-12T10:00:00",
        "bruto": {
            "numero": "LC 168/2026 CPL",
            "campos": {"ZIP_ANEXOS": "LC168-2026CPL.ZIP"},
        },
    }


def _docx(texto: str) -> bytes:
    import io
    import zipfile

    corpo = "".join(f"<w:p><w:r><w:t>{texto} {i}</w:t></w:r></w:p>" for i in range(3))
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as pacote:
        pacote.writestr("word/document.xml", f"<w:document><w:body>{corpo}</w:body></w:document>")
    return saida.getvalue()


class DocumentosCompesaFalsos:
    def __init__(self) -> None:
        self.brutos: list[Any] = []
        self.fechado = False

    def listar(self, bruto: Any) -> list[Any]:
        from radar.analise import ArquivoPNCP

        self.brutos.append(bruto)
        return [ArquivoPNCP(1, "EDITAL LC 168.docx", "Edital", "https://nuvem.compesa.com.br/x#E")]

    def baixar(self, url: str) -> bytes:
        return _docx("Capital social mínimo exigido e atestado de execução de rede. " * 5)

    def fechar(self) -> None:
        self.fechado = True


def test_fontes_desconhecidas_saem_com_2(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    resultado = _analisar(config_filtro, "--fontes", "pncp,tce")
    assert resultado.exit_code == 2
    assert "fontes sem análise: tce" in resultado.output


def test_compesa_so_com_fontes_compesa_e_le_o_word(
    rede: tuple[sessionmaker[Session], Rede],
    config_filtro: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fabrica, _ = rede
    with fabrica() as sessao:
        registrar_normalizados(sessao, [_compesa()])
        sessao.commit()
    falsos = DocumentosCompesaFalsos()
    monkeypatch.setattr(cli, "_criar_documentos_compesa", lambda: falsos)

    padrao = _analisar(config_filtro)
    assert padrao.exit_code == 0, padrao.output
    assert _analisados(fabrica) == set()  # a rodada da nuvem não toca a Compesa
    assert falsos.brutos == []

    resultado = _analisar(config_filtro, "--fontes", "compesa")
    assert resultado.exit_code == 0, resultado.output
    assert _analisados(fabrica) == {"2026LC168CPL"}
    assert falsos.brutos[0]["numero"] == "LC 168/2026 CPL"
    assert falsos.fechado
    with fabrica() as sessao:
        [documento] = sessao.scalars(select(radar.analise.DocumentoEdital)).all()
        assert documento.status == "extraido"
        assert documento.titulo == "EDITAL LC 168.docx"


def test_edital_sem_documento_nao_grava_e_volta_depois(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    fabrica, _ = rede
    sem_anexos = {**_sanepar(), "bruto": {"detalhe": {"anexos": []}}}
    with fabrica() as sessao:
        registrar_normalizados(sessao, [sem_anexos])
        sessao.commit()
    for _ in range(2):  # nas duas rodadas ele é tentado de novo
        resultado = _analisar(config_filtro, "--fontes", "sanepar")
        assert resultado.exit_code == 0, resultado.output
        assert "0 analisados, 0 pulados, 0 falhas" in resultado.output
        assert resultado.output.rstrip().endswith(", 1 sem documentos")
    assert _analisados(fabrica) == set()


# ---------- perfil_resumo e fila por prazo ----------


def test_analisar_grava_o_resumo_do_perfil(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    fabrica, _ = rede
    _popular(fabrica)
    assert _analisar(config_filtro).exit_code == 0
    with fabrica() as sessao:
        lido = ler_perfil_resumo(sessao)
    assert lido is not None and lido.exemplo is True  # config/perfil.toml


def test_recomparar_grava_o_resumo_do_perfil(
    rede: tuple[sessionmaker[Session], Rede], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fabrica, _ = rede
    perfil = tmp_path / "perfil.toml"
    texto = (RAIZ / "config" / "perfil.toml").read_text(encoding="utf-8")
    texto = texto.replace(
        "exemplo = true", 'exemplo = false\nuf_sede = "SP"\nvalor_maximo_obra = 3000000'
    )
    perfil.write_text(texto, encoding="utf-8")
    monkeypatch.setenv("RADAR_CONFIG_PERFIL", str(perfil))
    resultado = runner.invoke(cli.app, ["recomparar"])
    assert resultado.exit_code == 0, resultado.output
    with fabrica() as sessao:
        lido = ler_perfil_resumo(sessao)
    assert lido is not None
    assert (lido.exemplo, lido.uf_sede, lido.valor_maximo_obra) == (False, "SP", Decimal("3000000"))


def test_fila_da_analise_vai_pelo_prazo_mais_curto(
    rede: tuple[sessionmaker[Session], Rede], config_filtro: Path
) -> None:
    fabrica, _ = rede
    longe = "78200482000110-1-000310/2026"
    perto = "78200482000110-1-000311/2026"
    with fabrica() as sessao:
        registrar(
            sessao,
            [
                _registro(longe, encerramento="2026-12-20T10:00:00"),
                _registro(perto, encerramento="2026-12-01T10:00:00"),
            ],
        )
        sessao.commit()
    resultado = _analisar(config_filtro, "--limite", "1", "--fontes", "pncp")
    assert resultado.exit_code == 0, resultado.output
    assert _analisados(fabrica) == {perto}
