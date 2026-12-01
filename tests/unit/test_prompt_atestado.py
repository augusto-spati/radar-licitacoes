"""P3 da auditoria de 2026-11-30: o prompt diz o que é atestado, e os evals fixam o caso do cabo
de aço (cláusula de segurança lida como atestado). Provedor falso: nenhuma chamada à IA."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from radar import cli
from radar.analise.cache import CacheArquivos, ProvedorComCache, chave_cache
from radar.analise.comparacao import comparar
from radar.analise.evals import (
    CasoEval,
    avaliar,
    conferir_caso,
    ler_casos,
    para_markdown,
    slug,
    validar_gabaritos,
)
from radar.analise.exigencias import DOCUMENTOS, Achado, esquema_resposta
from radar.analise.extrator import SISTEMA, extrair_exigencias
from radar.analise.normalizacao import ancorar, juntar
from radar.analise.perfil import carregar_perfil
from radar.analise.provedor import Pedido, Resposta, carregar_config_ia

RAIZ = Path(__file__).resolve().parents[2]
EVALS = RAIZ / "evals"
CONFIG = carregar_config_ia(RAIZ / "config" / "ia.toml")
MODELO = CONFIG.modelo_padrao
TRECHO_DO_CABO = (
    "deverão ser substituídos quando apresentarem mais de 5% de fios partidos, em um trecho de 50"
)

runner = CliRunner()


class ProvedorFalso:
    """Guarda os pedidos; `cabo=True` imita o erro de produção (o atestado de 5%)."""

    def __init__(self, cabo: bool = False) -> None:
        self.cabo = cabo
        self.pedidos: list[Pedido] = []

    def gerar(self, pedido: Pedido) -> Resposta:
        self.pedidos.append(pedido)
        achados = []
        if self.cabo and "fios partidos" in pedido.texto:
            achados.append(
                {
                    "campo": "atestado_tecnico",
                    "valor": "substituição de cabos de aço",
                    "numero": 5,
                    "unidade": "%",
                    "trecho": TRECHO_DO_CABO,
                }
            )
        texto = json.dumps({"achados": achados}, ensure_ascii=False)
        return Resposta(texto=texto, tokens_entrada=1000, tokens_saida=50, latencia_ms=10)


def _caso() -> CasoEval:
    [caso] = [c for c in ler_casos(EVALS) if c.nome == "cabo-de-aco"]
    return caso


def test_prompt_enviado_tem_a_regra_do_atestado() -> None:
    provedor = ProvedorFalso()
    extrair_exigencias(_caso().paginas, provedor, MODELO, CONFIG, None)
    assert provedor.pedidos
    for pedido in provedor.pedidos:
        sistema = " ".join(pedido.sistema.split())
        # Rodada 5: a regra 12 volta ao texto da main; só fica o atestado sem quantidade
        # (CAT, só o serviço), que o Nova Lite deixava de extrair.
        assert "Atestado com quantidade mínima" in sistema
        assert "Atestado exigido sem quantidade escrita" in sistema
        assert "com `numero` null" in sistema
        assert "comprovar que já executou serviço parecido" not in sistema
        # Rodada 2 (revisão I2 e I3): nada de lista de assuntos proibidos nem de "nunca prazo,
        # pessoas"; o trecho não é mais esticado até o título do quadro.
        assert "nunca é atestado" not in sistema
        assert "equipe mínima. O `numero`" not in sistema
        assert "Quadro A" not in sistema
        assert "nunca junte pedaços separados" not in sistema


def test_o_exemplo_do_eval_nao_esta_no_prompt() -> None:
    # O caso do eval fica fora do prompt: senão ele mede a cópia, não a regra.
    assert "fios partidos" not in SISTEMA
    assert "cabos de aço" not in SISTEMA


def test_prompt_novo_invalida_o_cache() -> None:
    """A chave do cache tem o texto do prompt: mudar a regra força a reextração."""
    pedido = Pedido(
        modelo=MODELO, sistema=SISTEMA, texto="t", esquema=esquema_resposta(), max_tokens=4096
    )
    antigo = Pedido(
        modelo=MODELO,
        sistema=SISTEMA.replace("Atestado exigido sem quantidade escrita", "Atestado"),
        texto="t",
        esquema=esquema_resposta(),
        max_tokens=4096,
    )
    assert chave_cache(pedido, "ferramenta") != chave_cache(antigo, "ferramenta")


def test_respostas_do_prompt_antigo_ficam_isoladas_pela_chave() -> None:
    """As respostas gravadas com o prompt de 5cee729 continuam no repositório, mas a chave do
    prompt de agora é outra: o replay não as lê (dá resposta ausente, nunca resposta velha)."""
    gravadas = {
        json.loads(c.read_text(encoding="utf-8"))["chave_original"] for c in REAIS.glob("*.json")
    }
    assert len(gravadas) == 2
    assert all(list((EVALS / "respostas").rglob(f"{chave}.json")) for chave in gravadas)
    provedor = ProvedorFalso()
    for caso in ler_casos(EVALS):
        extrair_exigencias(caso.paginas, provedor, MODELO, CONFIG, None)
    modo = CONFIG.preco(MODELO).modo_saida
    assert not {chave_cache(p, modo) for p in provedor.pedidos} & gravadas


def test_casos_do_repositorio_sao_validos() -> None:
    erros = [e for e in validar_gabaritos(EVALS) if e.startswith("casos/")]
    assert erros == []
    casos = {c.nome: c for c in ler_casos(EVALS)}
    # Os casos de atestado; a bateria de armadilhas (`esperado`) tem o teste dela.
    assert {n for n, c in casos.items() if not c.esperado} == NEGATIVOS | POSITIVOS
    assert all(casos[n].maximo == {"atestados": 0} for n in NEGATIVOS)
    assert all(casos[n].minimo.get("atestados", 0) >= 1 for n in POSITIVOS)
    caso = _caso()
    assert caso.maximo == {"atestados": 0}
    assert any("fios partidos" in p for p in caso.paginas)


def _raiz_so_com_casos(tmp_path: Path) -> Path:
    """Só os 6 casos de atestado (sem a bateria de armadilhas, que tem o teste dela)."""
    raiz = tmp_path / "evals"
    (raiz / "casos").mkdir(parents=True)
    for nome in NEGATIVOS | POSITIVOS:
        shutil.copy(EVALS / "casos" / f"{nome}.json", raiz / "casos")
    return raiz


def test_trava_segura_o_erro_de_producao_no_eval(tmp_path: Path) -> None:
    """O modelo repete o erro (o atestado de 5% do cabo): a trava da ancoragem o descarta e o
    caso passa, também no replay pelo cache em arquivos."""
    raiz = _raiz_so_com_casos(tmp_path)
    cache = CacheArquivos(raiz / "respostas")
    gravador = ProvedorComCache(ProvedorFalso(cabo=True), cache, "gravar", CONFIG)
    avaliar(raiz, gravador, MODELO, CONFIG, "todos", replay=False)

    replay = ProvedorComCache(None, cache, "replay", CONFIG)
    relatorio = avaliar(raiz, replay, MODELO, CONFIG, "ajuste")
    assert relatorio.ausentes == []
    assert relatorio.casos["cabo-de-aco"] == []


REAIS = RAIZ / "tests" / "dados" / "casos_respostas_reais"


class RespostaGravada:
    """Devolve a resposta real do Nova Lite (rodada de 2026-11-30 com o prompt de 5cee729),
    qualquer que seja o prompt de agora: a trava é medida com o que o modelo de fato disse."""

    def __init__(self, texto: str) -> None:
        self.texto = texto

    def gerar(self, pedido: Pedido) -> Resposta:
        return Resposta(texto=self.texto, tokens_entrada=1, tokens_saida=1, latencia_ms=1)


@pytest.mark.parametrize("nome", ["cabo-de-aco", "clausulas-de-execucao"])
def test_respostas_reais_dos_casos_negativos_nao_deixam_atestado(nome: str) -> None:
    gravada = json.loads((REAIS / f"{nome}.json").read_text(encoding="utf-8"))
    devolvidos = [
        a for a in json.loads(gravada["resposta"])["achados"] if a["campo"] == "atestado_tecnico"
    ]
    assert devolvidos  # o modelo errou: devolveu atestado
    [caso] = [c for c in ler_casos(EVALS) if c.nome == nome]
    extracao = extrair_exigencias(
        caso.paginas, RespostaGravada(gravada["resposta"]), MODELO, CONFIG, None
    )
    assert extracao.exigencias.atestados == []
    assert conferir_caso(caso, extracao.exigencias) == []


NEGATIVOS = {"cabo-de-aco", "clausulas-de-execucao"}
POSITIVOS = {
    "quadro-tecnico-operacional",
    "percentual-da-quantidade",
    "cat-profissional",
    "percentual-da-execucao",
}


def test_modelo_que_nao_devolve_nada_passa_nos_negativos_e_falha_nos_positivos(
    tmp_path: Path,
) -> None:
    """O `minimo` pega o modelo que, para não errar, deixou de extrair o atestado verdadeiro
    (revisão I1): o caso falha no relatório e a CLI sai com erro."""
    raiz = _raiz_so_com_casos(tmp_path)
    cache = CacheArquivos(raiz / "respostas")
    gravador = ProvedorComCache(ProvedorFalso(), cache, "gravar", CONFIG)
    avaliar(raiz, gravador, MODELO, CONFIG, "todos", replay=False)

    relatorio = avaliar(
        raiz, ProvedorComCache(None, cache, "replay", CONFIG), MODELO, CONFIG, "ajuste"
    )
    assert {n for n, f in relatorio.casos.items() if not f} == NEGATIVOS
    # `cat-profissional` falha, mas como limite conhecido do modelo: fora dos que dão erro.
    assert set(relatorio.casos_falhos) == POSITIVOS - {"cat-profissional"}
    assert relatorio.falhas_conhecidas == ["cat-profissional"]
    assert relatorio.casos["quadro-tecnico-operacional"] == ["atestados: 0 < 3"]
    texto = para_markdown(relatorio)
    assert "## Casos (3 de 6 falharam; 1 falha(s) conhecida(s))" in texto
    assert "- cat-profissional: falha conhecida (limite do Nova Lite" in texto

    resultado = runner.invoke(
        cli.app, ["avaliar", "rodar", "--modo", "replay", "--raiz", str(raiz)]
    )
    assert resultado.exit_code == 1
    assert "casos que falharam:" in resultado.output
    assert "percentual-da-execucao" in resultado.output


def test_falha_conhecida_sozinha_nao_faz_o_rodar_sair_com_erro(tmp_path: Path) -> None:
    raiz = _raiz_so_com_casos(tmp_path)
    for caminho in (raiz / "casos").glob("*.json"):
        if caminho.stem != "cat-profissional":
            caminho.unlink()
    cache = CacheArquivos(raiz / "respostas")
    gravador = ProvedorComCache(ProvedorFalso(), cache, "gravar", CONFIG)
    avaliar(raiz, gravador, MODELO, CONFIG, "todos", replay=False)
    resultado = runner.invoke(
        cli.app, ["avaliar", "rodar", "--modo", "replay", "--raiz", str(raiz)]
    )
    assert resultado.exit_code == 0, resultado.output
    assert "falha conhecida" in resultado.output

    # Sem o limite, a mesma falha dá erro.
    caminho = raiz / "casos" / "cat-profissional.json"
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados["limite_conhecido"] = ""
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    resultado = runner.invoke(
        cli.app, ["avaliar", "rodar", "--modo", "replay", "--raiz", str(raiz)]
    )
    assert resultado.exit_code == 1


def test_so_o_caso_da_cat_e_limite_conhecido() -> None:
    # Entre os casos de atestado; os limites da bateria de armadilhas têm o teste deles.
    conhecidos = {c.nome for c in ler_casos(EVALS) if c.limite_conhecido and not c.esperado}
    assert conhecidos == {"cat-profissional"}


class ProvedorDoGabarito:
    """Devolve os atestados do gabarito do edital do caso (trecho, número e unidade como o
    gabarito anotou): o modelo ideal. A trava não pode derrubar nenhum."""

    def __init__(self, atestados: list[dict[str, object]]) -> None:
        self.atestados = atestados

    def gerar(self, pedido: Pedido) -> Resposta:
        texto = json.dumps({"achados": self.atestados}, ensure_ascii=False)
        return Resposta(texto=texto, tokens_entrada=1, tokens_saida=1, latencia_ms=1)


@pytest.mark.parametrize("nome", sorted(POSITIVOS))
def test_trava_nao_derruba_os_atestados_do_gabarito_nos_positivos(nome: str) -> None:
    [caso] = [c for c in ler_casos(EVALS) if c.nome == nome]
    assert caso.edital is not None
    gabarito = json.loads(
        (EVALS / "gabarito" / f"{slug(caso.edital)}.json").read_text(encoding="utf-8")
    )
    atestados = [
        {
            "campo": "atestado_tecnico",
            "valor": a["descricao"],
            "numero": None if a["quantidade"] is None else float(a["quantidade"]),
            "unidade": a["unidade"] or "",
            "trecho": a["trecho"],
        }
        for a in gabarito["exigencias"]["atestados"]
    ]
    extracao = extrair_exigencias(caso.paginas, ProvedorDoGabarito(atestados), MODELO, CONFIG, None)
    assert extracao.achados_descartados == 0
    assert conferir_caso(caso, extracao.exigencias) == []


def test_casos_ficam_fora_do_conjunto_teste(tmp_path: Path) -> None:
    raiz = _raiz_so_com_casos(tmp_path)
    provedor = ProvedorFalso(cabo=True)
    relatorio = avaliar(raiz, provedor, MODELO, CONFIG, "teste", replay=False)
    assert relatorio.casos == {}
    assert provedor.pedidos == []


def test_caso_invalido_aparece_na_validacao(tmp_path: Path) -> None:
    raiz = _raiz_so_com_casos(tmp_path)
    caminho = raiz / "casos" / "cabo-de-aco.json"
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados["maximo"] = {"capital_social_minimo": 0}
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    assert validar_gabaritos(raiz) == [
        "casos/cabo-de-aco.json: campo que não é lista: capital_social_minimo"
    ]


@pytest.mark.parametrize(
    ("mudanca", "erro"),
    [
        ({"maximo": {}, "minimo": {}}, "sem maximo, minimo nem esperado"),
        ({"maximo": {"atestados": -1}}, "limite negativo em atestados"),
        ({"maximo": {"atestados": 0}, "minimo": {"atestados": 1}}, "minimo maior que maximo"),
        ({"edital": "pncp~04691691000178-1-000335/2026"}, "texto do conjunto teste"),
    ],
)
def test_validacao_dos_limites_do_caso(
    tmp_path: Path, mudanca: dict[str, object], erro: str
) -> None:
    raiz = _raiz_so_com_casos(tmp_path)
    shutil.copytree(EVALS / "gabarito", raiz / "gabarito")
    shutil.copytree(EVALS / "referencia", raiz / "referencia")
    shutil.copytree(EVALS / "textos", raiz / "textos")
    caminho = raiz / "casos" / "cabo-de-aco.json"
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    dados.update(mudanca)
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    erros = validar_gabaritos(raiz)
    assert len(erros) == 1 and erro in erros[0]


# --- faturamento e rentabilidade --------------------------------------------------------

FATURAMENTO = "Comprovação de faturamento bruto anual mínimo de R$ 2.000.000,00 no último exercício"
RENTABILIDADE = "Índice de Rentabilidade do Patrimônio Líquido igual ou superior a 0,10"


def test_prompt_tem_o_valor_de_faturamento() -> None:
    assert "faturamento_ou_rentabilidade" in DOCUMENTOS
    assert "`faturamento_ou_rentabilidade`" in SISTEMA


def _documento(trecho: str) -> Achado:
    return Achado(
        campo="documento_habilitacao",
        valor="faturamento_ou_rentabilidade",
        numero=None,
        unidade="",
        trecho=trecho,
    )


def test_faturamento_e_rentabilidade_ficam_os_dois() -> None:
    texto = f"[[pagina 1]]\n{FATURAMENTO}. {RENTABILIDADE}. Certidão negativa de falência."
    falencia = Achado(
        campo="documento_habilitacao",
        valor="certidao_falencia",
        numero=None,
        unidade="",
        trecho="Certidão negativa de falência",
    )
    ancorados, descartados = ancorar(
        [_documento(FATURAMENTO), _documento(RENTABILIDADE), _documento(FATURAMENTO), falencia],
        texto,
        1,
    )
    assert descartados == 0
    exigencias, _ = juntar(ancorados, None)
    valores = [d.valor for d in exigencias.documentos]
    assert valores.count("faturamento_ou_rentabilidade") == 2
    assert valores.count("certidao_falencia") == 1

    perfil = carregar_perfil(RAIZ / "config" / "perfil.toml")
    [item] = [i for i in comparar(exigencias, perfil, False).itens if i.campo == "documentos"]
    assert item.situacao == "verificar"
    assert item.exigido.count("faturamento_ou_rentabilidade") == 1
    assert "confira o valor no trecho" in item.motivo
    assert "dá para tirar" not in item.motivo  # o perfil de exemplo tem a falência


def test_faturamento_no_perfil_nao_vira_atende() -> None:
    """Revisão M1: pôr o valor no perfil não diz que a empresa tem o faturamento exigido."""
    texto = f"[[pagina 1]]\n{FATURAMENTO}."
    ancorados, _ = ancorar([_documento(FATURAMENTO)], texto, 1)
    exigencias, _ = juntar(ancorados, None)
    perfil = carregar_perfil(RAIZ / "config" / "perfil.toml")
    perfil = perfil.model_copy(
        update={"documentos": [*perfil.documentos, "faturamento_ou_rentabilidade"]}
    )
    [item] = [i for i in comparar(exigencias, perfil, False).itens if i.campo == "documentos"]
    assert item.situacao == "verificar"


def test_o_mesmo_faturamento_em_dois_pedacos_fica_uma_vez() -> None:
    """Revisão M3: a página de sobreposição ancora o mesmo faturamento com trechos de tamanhos
    diferentes; fica uma evidência só."""
    curto = FATURAMENTO[: len(FATURAMENTO) - 25]
    texto = f"[[pagina 1]]\n{FATURAMENTO}."
    do_primeiro, _ = ancorar([_documento(FATURAMENTO)], texto, 1)
    do_segundo, _ = ancorar([_documento(curto)], texto, 1)
    for ordem in ([*do_primeiro, *do_segundo], [*do_segundo, *do_primeiro]):
        exigencias, _ = juntar(ordem, None)
        assert [d.valor for d in exigencias.documentos] == ["faturamento_ou_rentabilidade"]
