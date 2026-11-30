"""Saúde da IA contra o banco: os números batem com SQL direto e reanálise não conta em dobro."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from radar import cli
from radar.analise import AnaliseEdital, DocumentoEdital, RespostaLLM, saude_da_ia
from radar.analise.saude import TODAS
from radar.comum import fabrica_sessao

AGORA = datetime(2026, 11, 29, 12, tzinfo=UTC)
MODELO = "modelo-teste"
runner = CliRunner()


def _analise(
    fonte: str, id_na_fonte: str, dias_atras: float, versao: str = "v2", **outros: Any
) -> AnaliseEdital:
    modelo = outros.pop("modelo", MODELO)
    valores: dict[str, Any] = {
        "hash_documentos": "h",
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


def _povoar(sessao: Session) -> None:
    sessao.add_all(
        [
            # Edital A: analisado na v1 há 20 dias e de novo na v2 ontem (conta uma vez, v2).
            _analise("pncp", "A", 20, "v1", veredito="verificar", custo_usd=Decimal("0.05")),
            _analise("pncp", "A", 1, "v2", veredito="apto", custo_usd=Decimal("0.02")),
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
            _documento("pncp", "A", 1, "extraido"),
            _documento("pncp", "A", 2, "falha"),
            _documento("sanepar", "B", 1, "sem_texto"),
            RespostaLLM(
                chave="k1",
                modelo=MODELO,
                resposta="{}",
                tokens_entrada=1,
                tokens_saida=1,
                custo_usd=Decimal("0.03"),
                latencia_ms=10,
                criada_em=AGORA - timedelta(days=2),
            ),
            RespostaLLM(
                chave="k2",
                modelo=MODELO,
                resposta="x",
                tokens_entrada=1,
                tokens_saida=1,
                custo_usd=Decimal("0.01"),
                latencia_ms=10,
                invalida=True,
                criada_em=AGORA - timedelta(days=10),
            ),
        ]
    )
    sessao.flush()


def test_numeros_batem_com_sql_direto(sessao: Session) -> None:
    _povoar(sessao)

    saude = saude_da_ia(sessao, AGORA, MODELO, "v2")

    for dias in (7, 30):
        inicio = AGORA - timedelta(days=dias)
        esperado = sessao.execute(
            text(
                """
                SELECT count(*), coalesce(sum(custo_usd), 0)
                FROM (
                    SELECT DISTINCT ON (fonte, id_na_fonte) *
                    FROM analise_edital WHERE modelo = :m
                    ORDER BY fonte, id_na_fonte, criada_em DESC, id DESC
                ) u WHERE criada_em >= :inicio
                """
            ),
            {"m": MODELO, "inicio": inicio},
        ).one()
        m = saude.janelas[dias][TODAS]
        assert (m.editais, m.custo_usd) == (esperado[0], esperado[1])

    sete, trinta = saude.janelas[7], saude.janelas[30]
    # Reanálise não conta em dobro: A aparece uma vez, com o veredito e o custo da v2.
    assert trinta["pncp"].editais == 1
    assert trinta["pncp"].vereditos["apto"] == 1
    assert trinta["pncp"].custo_usd == Decimal("0.02")
    assert trinta["pncp"].reanalises == 1
    assert sete["pncp"].reanalises == 0
    assert sete["sanepar"].incompletas == 1
    assert sete["sanepar"].sem_lastro == 1
    assert sete["sanepar"].por_campo["atestados"].verificar == 1
    assert (sete[TODAS].documentos_lidos, sete[TODAS].documentos_disponiveis) == (1, 3)
    assert sete[TODAS].editais_leitura_parcial == 2
    assert sete[TODAS].documentos_com_falha == 1
    # Versões: A (v2), B (v1), C (v1); D é de outro modelo.
    assert saude.versoes.por_versao == {"v2": 1, "v1": 2}
    assert saude.versoes.antigos_por_fonte == {"sanepar": 1, "pncp": 1}
    assert saude.gasto_llm_usd == {7: Decimal("0.03"), 30: Decimal("0.04")}
    assert saude.respostas_invalidas == {7: 0, 30: 1}


def test_sem_respostas_llm_nao_le_a_tabela(sessao: Session) -> None:
    _povoar(sessao)
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    saude = saude_da_ia(sessao, AGORA, MODELO, "v2", ler_respostas_llm=False)
    assert saude.gasto_llm_usd is None
    assert saude.janelas[30][TODAS].editais == 2


@pytest.fixture
def fabrica(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    fabrica = fabrica_sessao(engine)
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    monkeypatch.setattr(cli, "_agora", lambda: AGORA)
    yield fabrica
    with engine.begin() as conexao:
        conexao.execute(text("TRUNCATE analise_edital, documento_edital RESTART IDENTITY"))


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


def test_cli_evals_relatorio_sem_conferidos(tmp_path: Path) -> None:
    (tmp_path / "gabarito").mkdir()
    resultado = runner.invoke(cli.app, ["evals", "relatorio", "--raiz", str(tmp_path)])
    assert resultado.exit_code == 0, resultado.output
    assert "Nenhum gabarito conferido" in resultado.output
