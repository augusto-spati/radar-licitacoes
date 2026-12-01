"""`radar avaliar amostra`: as análises mais novas do banco em markdown, campo a campo."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from radar import cli
from radar.analise import analises_recentes, versao_prompt_configurada
from radar.analise.modelos import AnaliseEdital
from radar.analise.provedor import carregar_config_ia
from radar.comum import Base, fabrica_sessao

# O `avaliar amostra` lê as análises do modelo_padrao do config/ia.toml.
IA_TOML = Path(__file__).resolve().parents[2] / "config" / "ia.toml"
MODELO = carregar_config_ia(IA_TOML).modelo_padrao
runner = CliRunner()


@pytest.fixture
def fabrica(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    fabrica = fabrica_sessao(engine)
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    yield fabrica
    tabelas = ", ".join(tabela.name for tabela in Base.metadata.sorted_tables)
    with engine.begin() as conexao:
        conexao.execute(text(f"TRUNCATE {tabelas} RESTART IDENTITY CASCADE"))


def _analise(id_na_fonte: str, dia: int, versao: str, modelo: str = MODELO) -> AnaliseEdital:
    return AnaliseEdital(
        fonte="pncp",
        id_na_fonte=id_na_fonte,
        modelo=modelo,
        versao_prompt=versao,
        hash_documentos="h",
        veredito="verificar",
        incompleta=False,
        exigencias={
            "consorcio": {"valor": "vedado", "trecho": "É vedado o consórcio.", "pagina": 7}
        },
        comparacao={"veredito": "verificar", "itens": []},
        trechos=1,
        trechos_invalidos=0,
        achados_descartados=0,
        truncado=False,
        tokens_entrada=1,
        tokens_saida=1,
        custo_usd=0,
        criada_em=datetime(2026, 11, dia, 12, tzinfo=UTC),
    )


def test_amostra_le_as_mais_novas_da_versao_atual(
    fabrica: sessionmaker[Session], tmp_path: Path
) -> None:
    # A versão da rodada de produção, com a arbitragem ligada no ia.toml.
    atual = versao_prompt_configurada(IA_TOML, carregar_config_ia(IA_TOML))
    with fabrica() as sessao:
        sessao.add_all(
            [
                _analise("1-1-000001/2026", 20, atual),
                _analise("1-1-000002/2026", 25, atual),
                _analise("1-1-000003/2026", 28, "antiga"),
                _analise("1-1-000004/2026", 29, atual, modelo="outro"),
            ]
        )
        sessao.commit()
        assert [a.id_na_fonte for a in analises_recentes(sessao, MODELO, 1)] == ["1-1-000003/2026"]

    saida = tmp_path / "amostra.md"
    resultado = runner.invoke(cli.app, ["avaliar", "amostra", "--n", "10", "--saida", str(saida)])

    assert resultado.exit_code == 0, resultado.output
    texto = saida.read_text(encoding="utf-8")
    assert texto.index("pncp~1-1-000002/2026") < texto.index("pncp~1-1-000001/2026")
    assert "000003" not in texto  # versão antiga do prompt
    assert "000004" not in texto  # outro modelo
    assert "| Consórcio | vedado | É vedado o consórcio. | 7 |" in texto
