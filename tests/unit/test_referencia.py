# ruff: noqa: E501  (respostas de brinquedo, uma por linha)
"""Gabarito de referência (prompt professor, ancoragem, onde grava), seleção de editais
variados e o preparo do texto dos evals."""

import json
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pdf_minimo import pdf_com_texto
from radar import cli
from radar.analise.arquivos_pncp import ArquivoPNCP
from radar.analise.evals import (
    CAMPOS_EVAL,
    Gabarito,
    Proveniencia,
    TextoEval,
    ler_texto,
    validar_gabaritos,
)
from radar.analise.provedor import Pedido, Resposta, carregar_config_ia
from radar.analise.referencia import (
    SISTEMA_REFERENCIA,
    Candidato,
    carregar_config_referencia,
    conjunto_para,
    esquema_referencia,
    extrair_referencia,
    gabarito_de_referencia,
    gravar_referencia,
    selecionar_variados,
)
from radar.analise.textos_eval import preparar_texto

RAIZ = Path(__file__).resolve().parents[2]
BRINQUEDO = RAIZ / "tests" / "dados" / "evals"
CONFIG = carregar_config_ia(RAIZ / "config" / "ia.toml")
REF = carregar_config_referencia(RAIZ / "config" / "ia.toml", CONFIG)

runner = CliRunner()


class Professor:
    """Escreve a análise antes dos achados; um achado tem trecho que não existe no texto."""

    def __init__(self) -> None:
        self.pedidos: list[Pedido] = []

    def gerar(self, pedido: Pedido) -> Resposta:
        self.pedidos.append(pedido)
        achados = []
        if "BRINQUEDO 2" in pedido.texto:
            achados = [
                {
                    "campo": "prazo_execucao",
                    "valor": "",
                    "numero": 6,
                    "unidade": "meses",
                    "trecho": "Prazo de execução: 6 (seis) meses.",
                },
                {
                    "campo": "consorcio",
                    "valor": "vedado",
                    "numero": None,
                    "unidade": "",
                    "trecho": "frase inventada que não está no edital",
                },
            ]
        corpo = {"analise": "- habilitação: só o prazo", "achados": achados}
        return Resposta(
            texto=json.dumps(corpo, ensure_ascii=False),
            tokens_entrada=50_000,
            tokens_saida=8_000,
            latencia_ms=90_000,
        )


def test_config_da_referencia_e_do_sonnet() -> None:
    assert REF.modelo == "us.anthropic.claude-sonnet-4-6"
    assert CONFIG.modelos[REF.modelo].so_avaliacao
    assert REF.caracteres_por_trecho > CONFIG.caracteres_por_trecho
    assert REF.max_tokens > CONFIG.max_tokens


def test_esquema_pede_analise_antes_dos_achados() -> None:
    esquema = esquema_referencia()
    assert list(esquema["properties"]) == ["analise", "achados"]
    assert esquema["required"] == ["analise", "achados"]


def test_extrair_referencia_usa_prompt_professor_e_ancora() -> None:
    texto = ler_texto(BRINQUEDO, "pncp~00000000000002-1-000002/2026")
    professor = Professor()

    extracao = extrair_referencia(texto, professor, CONFIG, REF)

    [pedido] = professor.pedidos
    assert pedido.modelo == REF.modelo
    assert pedido.sistema == SISTEMA_REFERENCIA
    assert "Modo gabarito de referência" in pedido.sistema
    assert pedido.max_tokens == REF.max_tokens
    assert extracao.exigencias.prazo_execucao_dias is not None
    assert extracao.exigencias.consorcio is None  # trecho inventado: descartado
    assert extracao.achados_descartados == 1

    gabarito = gabarito_de_referencia(
        texto, extracao, REF.modelo, date(2026, 11, 30), "teste", Decimal("0.3")
    )
    assert gabarito.origem == f"referencia:{REF.modelo}"
    assert gabarito.conferido is False
    assert gabarito.campos == list(CAMPOS_EVAL)
    assert "não conferido" in gabarito.observacoes.lower()


def _raiz(tmp_path: Path) -> Path:
    destino = tmp_path / "evals"
    shutil.copytree(BRINQUEDO, destino)
    return destino


def test_cli_referencia_grava_em_referencia_e_nunca_no_gabarito(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = _raiz(tmp_path)
    antes = {c.name: c.read_bytes() for c in (raiz / "gabarito").glob("*.json")}
    professor = Professor()
    monkeypatch.setenv("RADAR_IA_PROVEDOR", "bedrock")
    monkeypatch.setattr(cli, "_criar_provedor_ia", lambda config: professor)

    resultado = runner.invoke(
        cli.app,
        ["avaliar", "referencia", "--modo", "gravar", "--teto-usd", "5", "--raiz", str(raiz)],
    )

    assert resultado.exit_code == 0, resultado.output
    assert len(professor.pedidos) == 2
    assert {c.name: c.read_bytes() for c in (raiz / "gabarito").glob("*.json")} == antes
    gravados = sorted((raiz / "referencia").glob("*.json"))
    assert len(gravados) == 2
    g = Gabarito.model_validate_json(gravados[1].read_text(encoding="utf-8"))
    assert g.conjunto == "teste"  # o do gabarito feito à mão do mesmo edital
    assert validar_gabaritos(raiz) == []

    # Replay: refaz do cache, sem chamar o modelo.
    professor.pedidos.clear()
    resultado = runner.invoke(cli.app, ["avaliar", "referencia", "--raiz", str(raiz)])
    assert resultado.exit_code == 0, resultado.output
    assert professor.pedidos == []


def test_cli_referencia_para_no_teto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    raiz = _raiz(tmp_path)
    professor = Professor()
    monkeypatch.setenv("RADAR_IA_PROVEDOR", "bedrock")
    monkeypatch.setattr(cli, "_criar_provedor_ia", lambda config: professor)
    resultado = runner.invoke(
        cli.app,
        ["avaliar", "referencia", "--modo", "gravar", "--teto-usd", "0.01", "--raiz", str(raiz)],
    )
    assert resultado.exit_code == 1
    assert "teto da rodada" in resultado.output
    assert professor.pedidos == []


def test_referencia_conferida_por_humano_nao_e_sobrescrita(tmp_path: Path) -> None:
    raiz = _raiz(tmp_path)
    texto = ler_texto(raiz, "pncp~00000000000002-1-000002/2026")
    extracao = extrair_referencia(texto, Professor(), CONFIG, REF)
    gabarito = gabarito_de_referencia(texto, extracao, REF.modelo, date(2026, 11, 30), "teste")
    assert gravar_referencia(raiz, gabarito) == "gravada"
    caminho = next((raiz / "referencia").glob("*.json"))
    conferido = gabarito.model_copy(update={"itens_conferidos": ["x"]})
    caminho.write_text(conferido.model_dump_json(), encoding="utf-8")

    assert gravar_referencia(raiz, gabarito) == "mantida"
    auditado = gabarito.model_copy(
        update={
            "origem": "referencia:x+auditoria:opus",
            "auditoria": {"a": Proveniencia(fonte="auditoria", veredito="confirma")},
        }
    )
    caminho.write_text(auditado.model_dump_json(), encoding="utf-8")
    assert gravar_referencia(raiz, gabarito) == "mantida"
    assert "itens_conferidos" in caminho.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        gravar_referencia(raiz, gabarito.model_copy(update={"origem": ""}))


def test_conjunto_para_e_estavel_e_tem_os_dois() -> None:
    conjuntos = {conjunto_para(f"pncp~{i:014d}-1-000001/2026") for i in range(30)}
    assert conjuntos == {"ajuste", "teste"}
    assert conjunto_para("sanepar~1") == conjunto_para("sanepar~1")


def _c(id_: str, fonte: str, orgao: str, *metricas: str) -> Candidato:
    return Candidato(id_, fonte, orgao, frozenset(metricas))


def test_selecionar_variados_reserva_fonte_e_cobre_campos_novos() -> None:
    candidatos = [
        _c("pncp~a", "pncp", "Órgão A", "documentos", "riscos.pagamento", "riscos.reajuste"),
        _c("pncp~b", "pncp", "Órgão A", "documentos", "riscos.pagamento"),
        _c("pncp~c", "pncp", "Órgão C", "documentos", "subcontratacao", "indices_contabeis"),
        _c("pncp~d", "pncp", "Órgão D", "documentos"),
        _c("sanepar~1", "sanepar", "Sanepar", "documentos", "riscos.penalidade"),
        _c("sanepar~2", "sanepar", "Sanepar", "documentos"),
    ]
    escolhidos = selecionar_variados(candidatos, 3, {"pncp~c"}, {"sanepar": 1})
    ids = [c.id_publico for c in escolhidos]
    assert ids[0] == "sanepar~1"
    assert "pncp~c" not in ids  # já está nos evals
    assert ids[1] == "pncp~a"  # cobre mais campos novos
    assert ids[2] == "pncp~d"  # órgão novo vale mais que repetir os mesmos campos do A
    assert len(selecionar_variados(candidatos, 10, set(), {"sanepar": 5})) == 6


class Baixador:
    def __init__(self, arquivos: dict[str, bytes]) -> None:
        self.arquivos = arquivos

    def baixar(self, url: str) -> bytes:
        return self.arquivos[url]


def test_preparar_texto_mascara_e_marca_paginas() -> None:
    linha = "Texto do edital com conteúdo suficiente para contar como página com texto. " * 2
    edital = pdf_com_texto(
        [[linha, "Responsável: CPF 123.456.789-09", linha, linha], [linha, linha, linha]]
    )
    minuta = pdf_com_texto([[linha, "Minuta do contrato: pagamento em 30 dias.", linha, linha]])
    arquivos = [
        ArquivoPNCP(1, "Edital", "Edital", "u1"),
        ArquivoPNCP(2, "Minuta", "Minuta do Contrato", "u2"),
        ArquivoPNCP(3, "Planilha", "Outros", "u3"),
    ]
    baixador = Baixador({"u1": edital, "u2": minuta, "u3": b"nao e pdf"})

    texto = preparar_texto("pncp~x", baixador, arquivos, Decimal("10"))

    assert isinstance(texto, TextoEval)
    assert len(texto.paginas) == 3
    assert "123.456.789-09" not in "".join(texto.paginas)
    assert texto.paginas_informativas == [3]
    assert [d.get("pagina_inicial") for d in texto.documentos] == [1, 3, None]
    assert texto.documentos[2]["status"] == "nao_pdf"


def test_cli_selecionar_pede_a_analise_do_modelo_padrao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sem `modelo_analise`, `filtrar_editais` devolve `veredito` nulo e nenhum candidato."""
    from contextlib import nullcontext

    chamadas: list[dict[str, object]] = []

    def filtrar(*args: object, **kwargs: object) -> list[object]:
        chamadas.append(kwargs)
        return []

    monkeypatch.setattr(cli, "_criar_sessao", lambda: nullcontext(None))
    monkeypatch.setattr(cli, "filtrar_editais", filtrar)
    resultado = runner.invoke(cli.app, ["avaliar", "selecionar", "--raiz", str(tmp_path)])
    assert resultado.exit_code == 0, resultado.output
    assert chamadas[0]["modelo_analise"] == CONFIG.modelo_padrao
