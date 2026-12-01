"""Saúde da IA contra o banco: os números batem com SQL direto e reanálise não conta em dobro."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from radar import cli
from radar.analise import (
    AnaliseEdital,
    DocumentoEdital,
    RespostaLLM,
    carregar_config_ia,
    saude_da_ia,
)
from radar.analise.saude import TODAS
from radar.comum import fabrica_sessao

AGORA = datetime(2026, 11, 29, 12, tzinfo=UTC)
IA_TOML = Path(__file__).resolve().parents[2] / "config" / "ia.toml"
MODELO = "modelo-teste"
runner = CliRunner()


def _analise(
    fonte: str, id_na_fonte: str, dias_atras: float, versao: str = "v2", **outros: Any
) -> AnaliseEdital:
    modelo = outros.pop("modelo", MODELO)
    valores: dict[str, Any] = {
        "hash_documentos": outros.pop("hash_documentos", "h"),
        "veredito": "apto",
        "incompleta": False,
        "exigencias": {},
        "comparacao": {"itens": []},
        "trechos": 2,
        "trechos_invalidos": 0,
        "achados_descartados": 0,
        "truncado": False,
        "tokens_entrada": 1,
        "tokens_saida": 1,
        "custo_usd": Decimal("0.01"),
        **outros,
    }
    return AnaliseEdital(
        fonte=fonte,
        id_na_fonte=id_na_fonte,
        modelo=modelo,
        versao_prompt=versao,
        criada_em=AGORA - timedelta(days=dias_atras),
        **valores,
    )


def _documento(fonte: str, id_na_fonte: str, seq: int, status: str) -> DocumentoEdital:
    return DocumentoEdital(
        fonte=fonte,
        id_na_fonte=id_na_fonte,
        sequencial=seq,
        titulo=f"doc {seq}",
        tipo_nome="Edital",
        url=f"https://exemplo.gov.br/{id_na_fonte}/{seq}",
        status=status,
        baixado_em=AGORA,
    )


def _resposta(chave: str, custo: str, dias_atras: float, invalida: bool = False) -> RespostaLLM:
    return RespostaLLM(
        chave=chave,
        modelo=MODELO,
        resposta="{}",
        tokens_entrada=1,
        tokens_saida=1,
        custo_usd=Decimal(custo),
        latencia_ms=10,
        invalida=invalida,
        criada_em=AGORA - timedelta(days=dias_atras),
    )


def _povoar(sessao: Session) -> None:
    sessao.add_all(
        [
            # Edital A: analisado na v1 há 20 dias e de novo na v2 ontem (conta uma vez, v2),
            # e reexecutado uma vez na v2 (execucoes = 2).
            _analise("pncp", "A", 20, "v1", veredito="verificar", custo_usd=Decimal("0.05")),
            _analise(
                "pncp",
                "A",
                1,
                "v2",
                veredito="apto",
                custo_usd=Decimal("0.02"),
                documentos_lidos=1,
                documentos_disponiveis=2,
                execucoes=2,
            ),
            _analise(
                "sanepar",
                "B",
                3,
                "v1",
                veredito="inapto",
                incompleta=True,
                comparacao={"itens": [{"campo": "atestados", "situacao": "verificar"}]},
                exigencias={"atestados": [{"quantidade_sem_lastro": True}]},
            ),
            # Fora das duas janelas.
            _analise("pncp", "C", 45, "v1"),
            # Outro modelo: nunca conta.
            _analise("pncp", "D", 1, modelo="outro"),
            # O estado atual dos documentos não entra: a leitura vem da análise.
            _documento("pncp", "A", 1, "falha"),
            _resposta("k1", "0.03", 2),
            _resposta("k2", "0.01", 10, invalida=True),
        ]
    )
    sessao.flush()


def test_numeros_da_saude(sessao: Session) -> None:
    _povoar(sessao)

    saude = saude_da_ia(sessao, AGORA, MODELO, "v2")

    sete, trinta = saude.janelas[7], saude.janelas[30]
    assert (sete[TODAS].editais, trinta[TODAS].editais) == (2, 2)
    # Reanálise não conta em dobro: A aparece uma vez, com o veredito e o custo da v2.
    assert trinta["pncp"].editais == 1
    assert trinta["pncp"].vereditos["apto"] == 1
    assert trinta["pncp"].custo_registrado_usd == Decimal("0.02")
    assert trinta[TODAS].custo_registrado_usd == Decimal("0.03")
    assert trinta["pncp"].reanalises_versao_nova == 1
    assert sete["pncp"].reanalises_versao_nova == 0
    assert sete["pncp"].reexecucoes_mesma_versao == 1
    assert sete["sanepar"].incompletas == 1
    assert sete["sanepar"].sem_lastro == 1
    assert sete["sanepar"].por_campo["atestados"].verificar == 1
    assert (sete[TODAS].documentos_lidos, sete[TODAS].documentos_disponiveis) == (1, 2)
    assert sete[TODAS].editais_leitura_parcial == 1
    assert sete[TODAS].editais_sem_registro_leitura == 1
    assert sete[TODAS].versao_antiga == 1
    # Versões: A (v2), B (v1), C (v1); D é de outro modelo.
    assert saude.versoes.por_versao == {"v2": 1, "v1": 2}
    assert saude.versoes.antigos_por_fonte == {"sanepar": 1, "pncp": 1}
    assert saude.gasto_llm[7].custo_usd == Decimal("0.03")
    assert saude.gasto_llm[30].custo_usd == Decimal("0.04")
    assert (saude.gasto_llm[30].chamadas, saude.gasto_llm[30].invalidas) == (2, 1)


def test_radar_api_le_a_view_e_nao_a_tabela(sessao: Session) -> None:
    _povoar(sessao)
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    saude = saude_da_ia(sessao, AGORA, MODELO, "v2")
    assert saude.gasto_llm[30].custo_usd == Decimal("0.04")
    assert saude.janelas[30][TODAS].editais == 2
    with pytest.raises(ProgrammingError):
        sessao.execute(text("SELECT count(*) FROM resposta_llm"))


@pytest.fixture
def fabrica(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    fabrica = fabrica_sessao(engine)
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    monkeypatch.setattr(cli, "_agora", lambda: AGORA)
    yield fabrica
    with engine.begin() as conexao:
        conexao.execute(
            text("TRUNCATE analise_edital, documento_edital, resposta_llm RESTART IDENTITY CASCADE")
        )


def test_cli_ia_saude(fabrica: sessionmaker[Session]) -> None:
    with fabrica() as sessao:
        _povoar(sessao)
        sessao.commit()

    resultado = runner.invoke(cli.app, ["ia", "saude", "--modelo", MODELO])

    assert resultado.exit_code == 0, resultado.output
    assert "Últimos 7 dias" in resultado.output
    assert "sanepar" in resultado.output
    assert "gasto no provedor" in resultado.output

    em_json = runner.invoke(cli.app, ["ia", "saude", "--modelo", MODELO, "--json"])
    assert em_json.exit_code == 0, em_json.output
    # O CLI usa a versão real do prompt: as três análises do modelo são de versão antiga.
    assert '"editais_versao_antiga": 3' in em_json.output


def _sem_banco() -> Session:
    raise AssertionError("abriu o banco")


def test_cli_evals_relatorio_sem_conferidos_nao_abre_o_banco(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_criar_sessao", _sem_banco)
    (tmp_path / "gabarito").mkdir()
    resultado = runner.invoke(cli.app, ["evals", "relatorio", "--raiz", str(tmp_path)])
    assert resultado.exit_code == 0, resultado.output
    assert "Nenhum gabarito conferido no conjunto ajuste" in resultado.output


def test_cli_evals_relatorio_com_um_conferido(
    fabrica: sessionmaker[Session], tmp_path: Path
) -> None:
    from radar.analise import Exigencias, Gabarito, TextoEval, versao_prompt_configurada
    from radar.analise.evals import hash_dos_documentos
    from radar.analise.exigencias import ValorEvidencia

    edital = "pncp~1-1-000001/2026"
    capital = ValorEvidencia(
        numero=Decimal("2000000"), trecho="capital social mínimo de R$ 2.000.000,00", pagina=1
    )
    exigencias = Exigencias(capital_social_minimo=capital)
    documentos: list[dict[str, object]] = [{"sequencial": 1, "sha256": "s"}]
    texto = TextoEval(
        edital=edital,
        documentos=documentos,
        paginas=["O capital social mínimo de R$ 2.000.000,00 é exigido."],
    )
    gabarito = Gabarito(
        edital=edital,
        documentos=[],
        conjunto="ajuste",
        conferido=True,
        conferido_por="teste",
        conferido_em=date(2026, 11, 29),
        observacoes="",
        exigencias=exigencias,
    )
    for pasta, corpo in (
        ("gabarito", gabarito.model_dump_json()),
        ("textos", texto.model_dump_json()),
    ):
        (tmp_path / pasta).mkdir()
        (tmp_path / pasta / "pncp_1-1-000001_2026.json").write_text(corpo, "utf-8")
    with fabrica() as sessao:
        sessao.add(
            _analise(
                "pncp",
                "1-1-000001/2026",
                1,
                # A versão da rodada de produção: com a arbitragem (ligada no ia.toml). Com a
                # versão sem ela, a análise saía "incomparável".
                versao_prompt_configurada(IA_TOML, carregar_config_ia(IA_TOML)),
                veredito="inapto",
                hash_documentos=hash_dos_documentos(texto),
                exigencias=exigencias.model_dump(mode="json"),
            )
        )
        sessao.commit()

    resultado = runner.invoke(
        cli.app, ["evals", "relatorio", "--raiz", str(tmp_path), "--modelo", MODELO]
    )

    assert resultado.exit_code == 0, resultado.output
    assert "comparados: 1" in resultado.output
    assert "precisão do lastro: 1.00 (1 de 1" in resultado.output
    assert "falso apto causado pela extração: 0 de 0" in resultado.output


@pytest.mark.parametrize("comando", [["ia", "saude"], ["avaliar", "amostra"]])
def test_secao_da_arbitragem_quebrada_da_erro_claro(
    comando: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_criar_sessao", _sem_banco)
    quebrado = IA_TOML.read_text(encoding="utf-8").replace(
        "[arbitragem_conflitos]\nativa = true", '[arbitragem_conflitos]\nativa = "sim"'
    )
    arquivo = tmp_path / "ia.toml"
    arquivo.write_text(quebrado, encoding="utf-8")
    monkeypatch.setenv("RADAR_CONFIG_IA", str(arquivo))
    resultado = runner.invoke(cli.app, comando)
    assert resultado.exit_code == 2
    assert "ia.toml inválido" in resultado.output
    assert "ativa precisa ser true ou false" in resultado.output
