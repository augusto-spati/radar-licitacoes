# ruff: noqa: E501  (respostas de brinquedo, uma por linha)
"""Métricas dos campos novos, campos anotados por gabarito, conferência por campo, gabaritos de
referência e extração dividida."""

import json
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from radar.analise.cache import CacheArquivos, ProvedorComCache
from radar.analise.evals import (
    CAMPOS_EVAL,
    CAMPOS_ORIGINAIS,
    Gabarito,
    avaliar,
    comparar_com_gabarito,
    para_markdown,
    validar_gabaritos,
)
from radar.analise.exigencias import (
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    ItemRisco,
    PrazoProcesso,
    Subcontratacao,
    ValorEvidencia,
)
from radar.analise.extrator import chamadas_divididas, extrair_exigencias
from radar.analise.provedor import Pedido, Resposta, carregar_config_ia

RAIZ = Path(__file__).resolve().parents[2]
BRINQUEDO = RAIZ / "tests" / "dados" / "evals"
CONFIG = carregar_config_ia(RAIZ / "config" / "ia.toml")
MODELO = CONFIG.modelo_padrao


def _risco(campo: str, tipo: str = "", numero: str | None = None, descricao: str = "") -> ItemRisco:
    return ItemRisco(
        campo=campo,  # type: ignore[arg-type]
        tipo=tipo,
        descricao=descricao,
        numero=None if numero is None else Decimal(numero),
        trecho="t",
        pagina=1,
    )


def test_campos_novos_tem_metrica() -> None:
    previsto = Exigencias(
        subcontratacao=Subcontratacao(valor="vedada", trecho="t", pagina=1),
        municipio_execucao=CategoriaEvidencia(valor="São José", trecho="t", pagina=1),
        valor_estimado=ValorEvidencia(numero=Decimal("1000"), trecho="t", pagina=1),
        qualificacao_pessoal=[CategoriaEvidencia(valor="registro_crea", trecho="t", pagina=1)],
        indices_contabeis=[
            IndiceContabil(indice="lg", operador=">=", numero=Decimal("1"), trecho="t", pagina=1)
        ],
        riscos=[
            _risco("penalidade", "multa", "0.5"),
            _risco("reajuste", "", "12", "IPCA"),
            _risco("criterio_julgamento", "menor_preco"),
        ],
        prazos_processo=[
            PrazoProcesso(tipo="sessao", data=date(2026, 12, 1), trecho="t", pagina=1)
        ],
    )
    gabarito = Exigencias(
        subcontratacao=Subcontratacao(valor="vedada", trecho="t", pagina=1),
        municipio_execucao=CategoriaEvidencia(valor="SAO JOSE", trecho="t", pagina=1),
        valor_estimado=ValorEvidencia(numero=Decimal("1005"), trecho="t", pagina=1),
        qualificacao_pessoal=[
            CategoriaEvidencia(valor="registro_crea", trecho="t", pagina=1),
            CategoriaEvidencia(valor="responsavel_tecnico", trecho="t", pagina=1),
        ],
        indices_contabeis=[
            IndiceContabil(indice="lg", operador=">=", numero=Decimal("1.5"), trecho="t", pagina=1)
        ],
        riscos=[_risco("penalidade", "multa", "0.5"), _risco("reajuste", "", "12", "ipca")],
        prazos_processo=[
            PrazoProcesso(tipo="sessao", data=date(2026, 12, 1), trecho="t", pagina=1)
        ],
    )
    c = comparar_com_gabarito(previsto, gabarito)
    assert set(c) == set(CAMPOS_EVAL)
    assert c["subcontratacao"].vp == 1
    assert c["municipio_execucao"].vp == 1  # sem acento e sem caixa
    assert c["valor_estimado"].vp == 1  # 1% de tolerância
    assert (c["qualificacao_pessoal"].vp, c["qualificacao_pessoal"].fn) == (1, 1)
    assert (c["indices_contabeis"].fp, c["indices_contabeis"].fn) == (1, 1)
    assert c["riscos.penalidade"].vp == 1
    assert c["riscos.reajuste"].vp == 1
    assert c["riscos.criterio_julgamento"].alucinacoes == 1
    assert c["prazos_processo"].vp == 1
    assert c["riscos.pagamento"].ausentes == 1


def test_gabarito_sem_campos_so_mede_os_originais() -> None:
    dados = json.loads(next((BRINQUEDO / "gabarito").glob("*000002*.json")).read_text("utf-8"))
    gabarito = Gabarito.model_validate(dados)
    assert gabarito.cobertos() == CAMPOS_ORIGINAIS
    assert gabarito.model_copy(update={"campos": ["subcontratacao"]}).cobertos() == (
        "subcontratacao",
    )


class ModeloNovo:
    """Devolve a subcontratação (campo novo) e o prazo do edital de brinquedo 2."""

    def gerar(self, pedido: Pedido) -> Resposta:
        achados: list[dict[str, object]] = []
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
                    "campo": "subcontratacao",
                    "valor": "vedada",
                    "numero": None,
                    "unidade": "",
                    "trecho": "É vedada a subcontratação do objeto deste contrato.",
                },
            ]
        texto = json.dumps({"achados": achados}, ensure_ascii=False)
        return Resposta(texto=texto, tokens_entrada=1000, tokens_saida=100, latencia_ms=40)


def _com_referencia(tmp_path: Path) -> Path:
    raiz = tmp_path / "evals"
    shutil.copytree(BRINQUEDO, raiz)
    original = next((raiz / "gabarito").glob("*000002*.json"))
    texto_caminho = raiz / "textos" / original.name
    texto = json.loads(texto_caminho.read_text(encoding="utf-8"))
    texto["paginas"][0] += " É vedada a subcontratação do objeto deste contrato."
    texto_caminho.write_text(json.dumps(texto, ensure_ascii=False), encoding="utf-8")
    dados = json.loads(original.read_text(encoding="utf-8"))
    dados.update(
        conferido=False,
        conferido_por=None,
        conferido_em=None,
        origem="referencia:us.anthropic.claude-sonnet-4-6",
        campos=list(CAMPOS_EVAL),
        campos_conferidos=["prazo_execucao_dias"],
    )
    (raiz / "referencia").mkdir()
    (raiz / "referencia" / original.name).write_text(json.dumps(dados), encoding="utf-8")
    return raiz


def test_contra_referencia_separa_campo_conferido_do_nao_conferido(tmp_path: Path) -> None:
    raiz = _com_referencia(tmp_path)
    assert validar_gabaritos(raiz) == []
    provedor = ProvedorComCache(ModeloNovo(), CacheArquivos(raiz / "respostas"), "gravar", CONFIG)

    relatorio = avaliar(raiz, provedor, MODELO, CONFIG, "teste", replay=False, contra="referencia")

    # O prazo foi conferido por campo: conta no conjunto. A subcontratação (não anotada como
    # ausente no gabarito não conferido) conta como alucinação na régua não conferida.
    assert relatorio.por_campo["teste"]["prazo_execucao_dias"].vp == 1
    assert "subcontratacao" not in relatorio.por_campo["teste"]
    assert relatorio.nao_conferidos["subcontratacao"].alucinacoes == 1
    assert relatorio.editais_medidos == 1
    assert relatorio.custo_editais_usd > 0
    texto = para_markdown(relatorio)
    assert "contra referencia" in texto
    assert "Contra referência, não conferido (referencia:us.anthropic.claude-sonnet-4-6)" in texto
    assert "por edital" in texto


def test_contra_gabarito_ignora_campo_novo_nao_anotado(tmp_path: Path) -> None:
    raiz = _com_referencia(tmp_path)
    provedor = ProvedorComCache(ModeloNovo(), CacheArquivos(raiz / "respostas"), "gravar", CONFIG)
    relatorio = avaliar(raiz, provedor, MODELO, CONFIG, "teste", replay=False)
    assert "subcontratacao" not in relatorio.por_campo["teste"]


def test_validar_recusa_origem_errada_na_pasta(tmp_path: Path) -> None:
    raiz = _com_referencia(tmp_path)
    caminho = next((raiz / "referencia").glob("*.json"))
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados.update(origem="", campos_conferidos=["inventado"])
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    erros = validar_gabaritos(raiz)
    assert any("origem precisa começar" in e for e in erros)
    assert any("campo desconhecido inventado" in e for e in erros)


class ModeloPorGrupo:
    """Responde conforme o grupo pedido; o grupo `economico` devolve um campo de fora dele."""

    def __init__(self) -> None:
        self.pedidos: list[Pedido] = []

    def gerar(self, pedido: Pedido) -> Resposta:
        self.pedidos.append(pedido)
        enum = pedido.esquema["properties"]["achados"]["items"]["properties"]["campo"]["enum"]
        achados: list[dict[str, object]] = []
        if "consorcio" in enum:
            achados.append(
                {
                    "campo": "consorcio",
                    "valor": "vedado",
                    "numero": None,
                    "unidade": "",
                    "trecho": "É vedada a participação de empresas em consórcio.",
                }
            )
        if "capital_social_minimo" in enum:
            achados.append(
                {
                    "campo": "capital_social_minimo",
                    "valor": "",
                    "numero": 100000,
                    "unidade": "reais",
                    "trecho": "capital social mínimo de R$ 100.000,00",
                }
            )
            achados.append(
                {
                    "campo": "consorcio",
                    "valor": "permitido",
                    "numero": None,
                    "unidade": "",
                    "trecho": "É vedada a participação de empresas em consórcio.",
                }
            )
        texto = json.dumps({"achados": achados}, ensure_ascii=False)
        return Resposta(texto=texto, tokens_entrada=10, tokens_saida=10, latencia_ms=1)


def test_extracao_dividida_uma_chamada_por_grupo() -> None:
    pagina = (
        "É vedada a participação de empresas em consórcio. Exige-se capital social mínimo de "
        "R$ 100.000,00 para a habilitação econômico-financeira. " * 3
    )
    modelo = ModeloPorGrupo()
    chamadas = chamadas_divididas(CONFIG.grupos_divididos)

    extracao = extrair_exigencias([pagina], modelo, MODELO, CONFIG, None, chamadas=chamadas)

    assert len(modelo.pedidos) == 3
    assert all("Nesta chamada, devolva só achados" in p.sistema for p in modelo.pedidos)
    assert extracao.exigencias.consorcio is not None
    assert extracao.exigencias.consorcio.valor == "vedado"  # o "permitido" de fora do grupo cai
    assert extracao.exigencias.capital_social_minimo is not None
    assert extracao.achados_descartados >= 1
    assert extracao.trechos_invalidos == 0


def test_extracao_unica_continua_com_o_prompt_de_producao() -> None:
    modelo = ModeloPorGrupo.__new__(ModeloPorGrupo)
    modelo.pedidos = []

    class Unico:
        def gerar(self, pedido: Pedido) -> Resposta:
            modelo.pedidos.append(pedido)
            return Resposta(
                texto='{"achados": []}', tokens_entrada=1, tokens_saida=1, latencia_ms=1
            )

    extrair_exigencias(["x" * 300], Unico(), MODELO, CONFIG, None)
    from radar.analise.extrator import SISTEMA

    assert [p.sistema for p in modelo.pedidos] == [SISTEMA]


@pytest.mark.parametrize("campo", ["subcontratacao", "riscos.pagamento", "prazos_processo"])
def test_campos_eval_tem_os_novos(campo: str) -> None:
    assert campo in CAMPOS_EVAL


def test_validar_aceita_trecho_que_atravessa_a_quebra_de_pagina() -> None:
    from radar.analise.evals import _na_pagina

    paginas = ["fim da página um: empresa, isoladamente ou", "em consórcio, responsável. resto"]
    alvo = "isoladamente ou em consórcio, responsável."
    assert _na_pagina(alvo, 1, paginas)
    assert not _na_pagina(alvo, 2, paginas)  # a página é a do começo
    assert not _na_pagina("em consórcio, responsável.", 1, paginas)  # inteiro na seguinte
    assert not _na_pagina(alvo, 3, paginas)
