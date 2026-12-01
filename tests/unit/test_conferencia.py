"""Página de conferência, aplicação das respostas, comparativo de modelos e amostra para PR."""

import json
import re
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from radar import cli
from radar.analise.conferencia import (
    VAZIO,
    AnaliseAmostra,
    Respostas,
    amostra_para_markdown,
    amostrar,
    aplicar_respostas,
    cartoes,
    cartoes_do_lote,
    pagina_html,
)
from radar.analise.evals import (
    CAMPOS_EVAL,
    Contagem,
    Gabarito,
    Relatorio,
    comparativo_para_markdown,
    id_item,
    ler_texto,
    validar_gabaritos,
)
from radar.analise.exigencias import (
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    ItemRisco,
    ValorEvidencia,
)
from radar.analise.referencia import escrever_gabarito

RAIZ = Path(__file__).resolve().parents[2]
BRINQUEDO = RAIZ / "tests" / "dados" / "evals"
EDITAL = "pncp~00000000000001-1-000001/2026"
TRECHO_CAPITAL = "capital social mínimo de R$ 100.000,00"
runner = CliRunner()


def _referencia(tmp_path: Path) -> Path:
    """Corpus de brinquedo com a referência do edital 1 (capital, visita, atestado, FGTS)."""
    raiz = tmp_path / "evals"
    shutil.copytree(BRINQUEDO, raiz)
    original = next((raiz / "gabarito").glob("*000001*.json"))
    dados = json.loads(original.read_text(encoding="utf-8"))
    dados.update(
        conferido=False,
        conferido_por=None,
        conferido_em=None,
        origem="referencia:us.anthropic.claude-sonnet-4-6",
        campos=[
            "capital_social_minimo",
            "visita_tecnica",
            "atestados",
            "documentos",
            "consorcio",
            "me_epp",
        ],
    )
    (raiz / "referencia").mkdir()
    (raiz / "referencia" / original.name).write_text(json.dumps(dados), encoding="utf-8")
    assert validar_gabaritos(raiz) == []
    return raiz


def _gabarito(raiz: Path) -> Gabarito:
    caminho = next((raiz / "referencia").glob("*.json"))
    return Gabarito.model_validate_json(caminho.read_text(encoding="utf-8"))


def test_cartoes_um_por_item_e_um_por_campo_vazio(tmp_path: Path) -> None:
    raiz = _referencia(tmp_path)
    gabarito = _gabarito(raiz)
    lista = cartoes(gabarito, ler_texto(raiz, EDITAL))
    metricas = [c.metrica for c in lista]
    assert "capital_social_minimo" in metricas
    vazios = [c for c in lista if c.vazio]
    assert [c.id for c in vazios] == [f"me_epp{VAZIO}"]
    capital = next(c for c in lista if c.metrica == "capital_social_minimo")
    assert capital.id == id_item("capital_social_minimo", capital.trecho, capital.pagina or 0)
    assert capital.pdf == "https://exemplo/1"


def test_amostra_estratificada_e_reprodutivel(tmp_path: Path) -> None:
    raiz = _referencia(tmp_path)
    todos = cartoes_do_lote(raiz, None, None, 1)
    a = amostrar(todos, 3, semente=7)
    assert a == amostrar(todos, 3, semente=7)
    assert len({c.metrica for c in a}) == 3  # rodízio: uma de cada métrica antes de repetir


def test_pagina_html_nao_deixa_o_trecho_fechar_o_script(tmp_path: Path) -> None:
    raiz = _referencia(tmp_path)
    lista = cartoes_do_lote(raiz, None, None, 1)
    perigoso = lista[0].__class__(**{**lista[0].__dict__, "trecho": "</script><img src=x>"})
    texto = pagina_html("lote-1", [perigoso, *lista[1:]], date(2026, 11, 30))
    assert "</script><img" not in texto
    dados = re.search(r'<script id="dados" type="application/json">(.*?)</script>', texto, re.S)
    assert dados is not None
    assert json.loads(dados.group(1))["cartoes"][0]["trecho"] == "</script><img src=x>"
    assert 'name="viewport"' in texto


def _resposta(raiz: Path, metrica: str, veredito: str, valor: str = "") -> dict[str, str]:
    cartao = next(c for c in cartoes(_gabarito(raiz), None) if c.metrica == metrica)
    return {
        "edital": EDITAL,
        "metrica": metrica,
        "id": cartao.id,
        "veredito": veredito,
        "valor": valor,
    }


def test_aplicar_corrige_remove_e_marca_por_campo(tmp_path: Path) -> None:
    raiz = _referencia(tmp_path)
    respostas = Respostas(
        conferido_por="Augusto",
        respostas=[
            _resposta(raiz, "capital_social_minimo", "corrigir", "R$ 150.000,00"),  # type: ignore[list-item]
            _resposta(raiz, "visita_tecnica", "errado"),  # type: ignore[list-item]
            _resposta(raiz, "consorcio", "certo"),  # type: ignore[list-item]
        ],
    )
    resultado = aplicar_respostas(raiz, respostas, date(2026, 12, 1), escrever_gabarito)

    assert resultado.erros == []
    assert resultado.aplicadas == 3
    g = _gabarito(raiz)
    assert g.exigencias.capital_social_minimo is not None
    assert g.exigencias.capital_social_minimo.numero == Decimal("150000.00")
    assert g.exigencias.visita_tecnica is None
    assert set(g.campos_conferidos) == {"capital_social_minimo", "consorcio"}
    assert not g.conferido
    assert "CORRIGIDO capital_social_minimo" in g.observacoes
    assert "REMOVIDO visita_tecnica" in g.observacoes
    assert validar_gabaritos(raiz) == []
    # O id do item corrigido não muda: a página nova não o mostra de novo.
    ids = {c.id for c in cartoes_do_lote(raiz, None, None, 1)}
    assert _resposta(raiz, "capital_social_minimo", "certo")["id"] not in ids


def test_aplicar_tudo_conferido_marca_o_gabarito(tmp_path: Path) -> None:
    raiz = _referencia(tmp_path)
    todos = cartoes(_gabarito(raiz), None)
    respostas = Respostas(
        conferido_por="Augusto",
        respostas=[
            {"edital": EDITAL, "metrica": c.metrica, "id": c.id, "veredito": "certo"}  # type: ignore[misc]
            for c in todos
        ],
    )
    resultado = aplicar_respostas(raiz, respostas, date(2026, 12, 1), escrever_gabarito)
    assert resultado.completos == [EDITAL]
    g = _gabarito(raiz)
    assert (g.conferido, g.conferido_por, g.conferido_em) == (True, "Augusto", date(2026, 12, 1))
    assert validar_gabaritos(raiz) == []


def test_aplicar_erros_nao_quebram_o_resto(tmp_path: Path) -> None:
    raiz = _referencia(tmp_path)
    respostas = Respostas(
        conferido_por="Augusto",
        respostas=[
            _resposta(raiz, "capital_social_minimo", "corrigir", "sem número"),  # type: ignore[list-item]
            {
                "edital": EDITAL,
                "metrica": "me_epp",
                "id": "me_epp#vazio",
                "veredito": "faltou",
                "valor": "cota na p. 3",
            },  # type: ignore[list-item]  # noqa: E501
            {"edital": "pncp~outro", "metrica": "me_epp", "id": "x", "veredito": "certo"},  # type: ignore[list-item]
            {"edital": EDITAL, "metrica": "atestados", "id": "nao-existe", "veredito": "certo"},  # type: ignore[list-item]
        ],
    )
    resultado = aplicar_respostas(raiz, respostas, date(2026, 12, 1), escrever_gabarito)
    assert len(resultado.erros) == 3
    assert resultado.aplicadas == 1
    assert "FALTA me_epp: cota na p. 3" in _gabarito(raiz).observacoes
    sem_nome = Respostas(respostas=[])
    assert aplicar_respostas(raiz, sem_nome, date(2026, 12, 1), escrever_gabarito).erros


def test_aplicar_nunca_mexe_no_gabarito_a_mao(tmp_path: Path) -> None:
    raiz = _referencia(tmp_path)
    shutil.rmtree(raiz / "referencia")
    antes = {c.name: c.read_bytes() for c in (raiz / "gabarito").glob("*.json")}
    respostas = Respostas(
        conferido_por="Augusto",
        respostas=[{"edital": EDITAL, "metrica": "me_epp", "id": "x", "veredito": "certo"}],  # type: ignore[list-item]
    )
    resultado = aplicar_respostas(raiz, respostas, date(2026, 12, 1), escrever_gabarito)
    assert resultado.erros == [f"{EDITAL}: sem gabarito de referência"]
    assert {c.name: c.read_bytes() for c in (raiz / "gabarito").glob("*.json")} == antes


def test_cli_conferencia_e_aplicar(tmp_path: Path) -> None:
    raiz = _referencia(tmp_path)
    saida = tmp_path / "fora" / "lote.html"
    resultado = runner.invoke(
        cli.app,
        ["avaliar", "conferencia", "--lote", "l1", "--saida", str(saida), "--raiz", str(raiz)],
    )
    assert resultado.exit_code == 0, resultado.output
    assert saida.is_file()
    padrao = runner.invoke(cli.app, ["avaliar", "conferencia", "--lote", "l2", "--raiz", str(raiz)])
    assert padrao.exit_code == 0
    assert (raiz / "conferencia" / "l2.html").is_file()

    arquivo = tmp_path / "respostas.json"
    arquivo.write_text(
        json.dumps(
            {
                "lote": "l1",
                "conferido_por": "",
                "respostas": [_resposta(raiz, "consorcio", "certo")],
            }
        ),
        encoding="utf-8",
    )
    sem_nome = runner.invoke(cli.app, ["avaliar", "aplicar", str(arquivo), "--raiz", str(raiz)])
    assert sem_nome.exit_code == 1
    ok = runner.invoke(
        cli.app, ["avaliar", "aplicar", str(arquivo), "--por", "Augusto", "--raiz", str(raiz)]
    )
    assert ok.exit_code == 0, ok.output
    assert _gabarito(raiz).campos_conferidos == ["consorcio"]


def test_gitignore_ignora_as_paginas() -> None:
    # Em evals/.gitignore: o .gitignore da raiz é guarda do contrato do front.
    regras = (RAIZ / "evals" / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "conferencia/" in regras


def test_comparativo_por_campo() -> None:
    a = Relatorio(modelo="m1", contra="referencia", origens={"referencia:sonnet"})
    a.nao_conferidos = {"consorcio": Contagem(vp=1), "atestados": Contagem(vp=1, fp=1)}
    a.custo_usd = a.custo_editais_usd = Decimal("0.02")
    a.editais_medidos = 2
    a.latencias_ms = [100, 200]
    b = Relatorio(modelo="m2", contra="referencia", estrategia="dividida")
    b.nao_conferidos = {"consorcio": Contagem(fn=1)}
    b.ausentes = ["k"]

    texto = comparativo_para_markdown([a, b])

    assert "Contra referência, não conferido (referencia:sonnet)" in texto
    assert "| m1 | 2 | 0.0100 |" in texto
    assert "m2 (dividida)" in texto
    assert "| consorcio | 1.00 | 0.00 |" in texto
    assert "| atestados | 0.67 | - |" in texto
    assert comparativo_para_markdown([]).startswith("Nenhuma")


def test_cli_comparar_em_replay(tmp_path: Path) -> None:
    raiz = _referencia(tmp_path)
    resultado = runner.invoke(
        cli.app,
        [
            "avaliar",
            "comparar",
            "--modelos",
            "amazon.nova-lite-v1:0,us.anthropic.claude-haiku-4-5-20251001-v1:0@dividida",
            "--raiz",
            str(raiz),
            "--saida",
            str(tmp_path / "comparativo.md"),
        ],
    )
    assert resultado.exit_code == 0, resultado.output
    texto = (tmp_path / "comparativo.md").read_text(encoding="utf-8")
    assert "us.anthropic.claude-haiku-4-5-20251001-v1:0 (dividida)" in texto
    errado = runner.invoke(
        cli.app, ["avaliar", "comparar", "--modelos", "nao-existe", "--raiz", str(raiz)]
    )
    assert errado.exit_code == 2


def test_amostra_para_markdown() -> None:
    exigencias = Exigencias(
        capital_social_minimo=ValorEvidencia(
            numero=Decimal("100000"), trecho=TRECHO_CAPITAL, pagina=3
        ),
        atestados=[
            Atestado(
                descricao="rede | de água",
                quantidade=Decimal("500"),
                unidade="m",
                trecho="t",
                pagina=4,
            )
        ],
        documentos=[CategoriaEvidencia(valor="certidao_fgts", trecho="FGTS", pagina=5)],
        riscos=[
            ItemRisco(
                campo="pagamento",
                descricao="medição mensal",
                numero=Decimal("30"),
                unidade="dias",
                trecho="pagamento em 30 dias",
                pagina=9,
            )
        ],
    )
    texto = amostra_para_markdown(
        [
            AnaliseAmostra(
                "pncp~x",
                "amazon.nova-lite-v1:0",
                "verificar",
                True,
                "2026-11-30",
                Decimal("0.01"),
                exigencias,
            )
        ],
        "Amostra",
    )
    assert "## pncp~x" in texto
    assert "INCOMPLETA" in texto
    assert f"| Capital social mínimo (R$ ou %) | 100000 | {TRECHO_CAPITAL} | 3 |" in texto
    assert "rede \\| de água: 500 m" in texto
    assert "| Pagamento | medição mensal · 30 dias |" in texto
    assert "Sem valor:" in texto and "Consórcio" in texto


@pytest.mark.parametrize("metrica", CAMPOS_EVAL)
def test_toda_metrica_tem_rotulo(metrica: str) -> None:
    from radar.analise.conferencia import ROTULOS

    assert metrica in ROTULOS
