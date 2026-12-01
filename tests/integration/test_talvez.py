"""Talvez interesse: embeddings com provedor falso (nunca o Bedrock), cálculo, API e CLI."""

import copy
import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from radar import cli
from radar.analise import (
    ConfigEmbeddings,
    EditalEmbedding,
    Embedding,
    ObjetoParaEmbedar,
    RespostaLLM,
    ResultadoEmbeddings,
    carregar_config_embeddings,
    embedar_objetos,
)
from radar.analise.embeddings import gasto_embeddings_do_mes, normalizar
from radar.api.app import criar_app
from radar.comum import fabrica_sessao
from radar.editais import (
    Criterios,
    ObjetoAlvo,
    ParametrosTalvez,
    TalvezInteresse,
    alvos_embedding,
    calcular_talvez,
    filtrar,
    gravar_triagem,
    listar_talvez,
    registrar,
)

RAIZ = Path(__file__).resolve().parents[2]
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
MODELO = "amazon.titan-embed-text-v2:0"
CRITERIOS = Criterios(
    linhas={"perdas": ["hidrometro", "vazamento"], "redes": ["rede de agua"]},
    ufs=["SP", "PR"],
    modalidades=[6],
)
CONFIG_IA = RAIZ / "config" / "ia.toml"
# Um triado já basta: sem sementes, vizinho com 1 positivo, centroides com 1 de cada.
SO_TRIADOS = ParametrosTalvez(k_vizinhos=3, peso_sementes=0.5, minimo_por_classe=1)
# Cada palavra é uma dimensão do vetor falso: o assunto decide a similaridade.
PALAVRAS = ("agua", "esgot", "rede", "almoxarifado", "papel", "sanitari")


def _config(**mudancas: Any) -> ConfigEmbeddings:
    return replace(carregar_config_embeddings(CONFIG_IA), **mudancas)


class EmbeddingFalso:
    def __init__(self, falhar: bool = False) -> None:
        self.textos: list[str] = []
        self.falhar = falhar

    def embedar(self, texto: str) -> Embedding:
        self.textos.append(texto)
        if self.falhar:
            raise RuntimeError("sem rede")
        minusculo = texto.lower().replace("á", "a").replace("ã", "a")
        vetor = [float(minusculo.count(p)) for p in PALAVRAS] + [0.0] * (256 - len(PALAVRAS))
        vetor[-1] = 0.05
        return Embedding(vetor=normalizar(vetor), tokens=len(texto) // 4, latencia_ms=1)


def _registro(
    numero: str,
    objeto: str,
    uf: str = "SP",
    publicacao: str = "2026-11-20T09:00:00",
    encerramento: str = "2026-12-11T10:00:00",
) -> dict[str, Any]:
    registro = copy.deepcopy(AMOSTRA)
    registro["numeroControlePNCP"] = numero
    registro["objetoCompra"] = objeto
    registro["unidadeOrgao"]["ufSigla"] = uf
    registro["dataPublicacaoPncp"] = publicacao
    registro["dataEncerramentoProposta"] = encerramento
    registro["situacaoCompraId"] = 1
    return registro


EDITAIS = [
    # Passa no filtro (semente): "rede de agua".
    _registro("filtro/2026", "Implantação de rede de água no bairro Centro"),
    # Fora do filtro, parecidos com saneamento.
    _registro("esgoto/2026", "Obras de rede coletora de esgoto e esgotamento sanitário"),
    _registro("agua2/2026", "Ampliação de rede e reservatório para abastecimento de água"),
    # Fora do filtro e de outro assunto.
    _registro("papel/2026", "Aquisição de papel para o almoxarifado"),
    # Fora do universo: UF fora e publicado antes da janela.
    _registro("ba/2026", "Obras de esgoto sanitário", uf="BA"),
    _registro("velho/2026", "Obras de esgoto sanitário", publicacao="2026-09-01T09:00:00"),
]


@pytest.fixture
def editais(sessao: Session) -> None:
    registrar(sessao, EDITAIS)
    sessao.commit()


def _alvos(sessao: Session, limite: int) -> list[ObjetoAlvo]:
    return alvos_embedding(sessao, CRITERIOS, AGORA, 30, MODELO, limite, 2000)


def _todos_alvos(sessao: Session) -> list[ObjetoParaEmbedar]:
    alvos = _alvos(sessao, 100)
    return [ObjetoParaEmbedar(a.fonte, a.id_na_fonte, a.objeto) for a in alvos]


def _embedar(
    sessao: Session, provedor: EmbeddingFalso, config: ConfigEmbeddings | None = None
) -> ResultadoEmbeddings:
    return embedar_objetos(
        sessao, _todos_alvos(sessao), provedor, config or _config(), lambda: AGORA
    )


def test_alvos_triados_primeiro_depois_sementes_depois_fora_do_filtro(
    sessao: Session, editais: None
) -> None:
    gravar_triagem(sessao, "pncp", "velho/2026", "participar", None, "a@x", AGORA)

    ids = [a.id_na_fonte for a in _alvos(sessao, 100)]

    assert ids[0] == "velho/2026"  # triado, mesmo fora da janela
    assert ids[1] == "filtro/2026"
    assert set(ids[2:]) == {"esgoto/2026", "agua2/2026", "papel/2026"}
    assert "ba/2026" not in ids
    assert _alvos(sessao, 2) == _alvos(sessao, 100)[:2]


def test_embedar_grava_vetor_e_gasto_e_nao_paga_de_novo(sessao: Session, editais: None) -> None:
    provedor = EmbeddingFalso()

    resultado = _embedar(sessao, provedor)

    assert resultado.novos == 4 and resultado.falhas == 0 and resultado.pendentes == 0
    assert sessao.scalar(select(func.count()).select_from(EditalEmbedding)) == 4
    gasto = sessao.execute(
        select(RespostaLLM.tokens_entrada, RespostaLLM.custo_usd).where(
            RespostaLLM.modelo == MODELO
        )
    ).one()
    assert gasto.tokens_entrada == resultado.tokens > 0
    # 48 tokens a US$ 0,02/1M = US$ 0,00000096, arredondado para cima na escala da coluna.
    assert gasto.custo_usd == resultado.custo_usd == Decimal("0.000001")

    # Os mesmos objetos: nada a chamar (o alvo já tem vetor; direto, o hash bate).
    de_novo = embedar_objetos(
        sessao,
        [ObjetoParaEmbedar("pncp", "esgoto/2026", EDITAIS[1]["objetoCompra"])],
        provedor,
        _config(),
        lambda: AGORA,
    )
    assert (de_novo.ja_atuais, de_novo.novos) == (1, 0)
    assert len(provedor.textos) == 4


def test_texto_igual_de_outro_edital_reaproveita_o_vetor(sessao: Session, editais: None) -> None:
    provedor = EmbeddingFalso()
    itens = [
        ObjetoParaEmbedar("pncp", "esgoto/2026", "Obras de esgoto"),
        ObjetoParaEmbedar("pncp", "agua2/2026", "Obras   de esgoto"),
    ]

    resultado = embedar_objetos(sessao, itens, provedor, _config(), lambda: AGORA)

    assert (resultado.novos, resultado.reaproveitados) == (1, 1)
    assert provedor.textos == ["Obras de esgoto"]
    vetores = sessao.scalars(select(EditalEmbedding.vetor)).all()
    assert len(vetores) == 2 and vetores[0] == vetores[1]


def test_teto_para_antes_de_chamar(sessao: Session, editais: None) -> None:
    provedor = EmbeddingFalso()

    resultado = _embedar(sessao, provedor, _config(teto_mensal_usd=Decimal("0.0000001")))

    assert resultado.teto and resultado.motivo_parada == "teto mensal"
    assert provedor.textos == []
    assert resultado.pendentes == 4


def test_teto_da_ia_inteira_tambem_conta(sessao: Session, editais: None) -> None:
    sessao.add(
        RespostaLLM(
            chave="outra",
            modelo="amazon.nova-lite-v1:0",
            resposta="{}",
            tokens_entrada=1,
            tokens_saida=1,
            custo_usd=Decimal("39.999999"),  # quase o teto mensal da IA (US$ 40)
            latencia_ms=1,
            criada_em=AGORA,
        )
    )
    sessao.commit()

    resultado = _embedar(sessao, EmbeddingFalso())

    assert resultado.teto and resultado.novos == 0


def test_falhas_seguidas_encerram_a_rodada(sessao: Session, editais: None) -> None:
    provedor = EmbeddingFalso(falhar=True)

    resultado = _embedar(sessao, provedor)

    assert resultado.falhas == 3 and resultado.motivo_parada == "falhas seguidas"
    assert resultado.pendentes == 1
    assert sessao.scalar(select(func.count()).select_from(RespostaLLM)) == 0


def test_limite_da_rodada(sessao: Session, editais: None) -> None:
    resultado = embedar_objetos(
        sessao, _todos_alvos(sessao), EmbeddingFalso(), _config(lote=1), lambda: AGORA, limite=2
    )

    assert (resultado.novos, resultado.pendentes) == (2, 2)
    assert resultado.motivo_parada == "limite da rodada"


def test_sem_triagem_usa_sementes_do_filtro(sessao: Session, editais: None) -> None:
    _embedar(sessao, EmbeddingFalso())

    resumo = calcular_talvez(sessao, CRITERIOS, AGORA, 30, MODELO, SO_TRIADOS)
    lista = listar_talvez(sessao, CRITERIOS, AGORA, 30, 50)

    assert (resumo.metodo, resumo.sementes, resumo.candidatos) == ("sementes", 1, 3)
    assert lista.metodo == "sementes"
    ids = [i.edital.id_na_fonte for i in lista.itens]
    assert ids[-1] == "papel/2026"
    assert "filtro/2026" not in ids  # o que o filtro pega fica na lista de sempre
    assert lista.itens[0].parecido.id_publico == "pncp~filtro/2026"
    assert lista.itens[0].parecido.triagem is None
    assert lista.itens[0].edital.linhas == []


def test_triados_viram_rotulos_e_nao_vamos_sai_da_lista(sessao: Session, editais: None) -> None:
    gravar_triagem(sessao, "pncp", "esgoto/2026", "participar", None, "a@x", AGORA)
    _embedar(sessao, EmbeddingFalso())

    resumo = calcular_talvez(sessao, CRITERIOS, AGORA, 30, MODELO, SO_TRIADOS)

    assert (resumo.metodo, resumo.positivos, resumo.sementes) == ("vizinho", 1, 0)
    ids = [i.edital.id_na_fonte for i in listar_talvez(sessao, CRITERIOS, AGORA, 30, 50).itens]
    assert "esgoto/2026" not in ids  # triado é rótulo, não candidato
    assert ids == ["agua2/2026", "papel/2026"]

    # Triado depois do cálculo: "não vamos" some na hora; "avaliando" fica, com a triagem.
    gravar_triagem(sessao, "pncp", "papel/2026", "nao_vamos", None, "a@x", AGORA)
    gravar_triagem(sessao, "pncp", "agua2/2026", "avaliando", None, "a@x", AGORA)
    (item,) = listar_talvez(sessao, CRITERIOS, AGORA, 30, 50).itens
    assert item.edital.id_na_fonte == "agua2/2026"
    assert item.edital.triagem is not None and item.edital.triagem.estado == "avaliando"
    assert item.parecido.id_publico == "pncp~esgoto/2026"
    assert item.parecido.triagem == "participar"


def test_com_muitos_rotulos_usa_centroides(sessao: Session, editais: None) -> None:
    gravar_triagem(sessao, "pncp", "esgoto/2026", "participar", None, "a@x", AGORA)
    gravar_triagem(sessao, "pncp", "papel/2026", "nao_vamos", None, "a@x", AGORA)
    _embedar(sessao, EmbeddingFalso())

    resumo = calcular_talvez(sessao, CRITERIOS, AGORA, 30, MODELO, SO_TRIADOS)

    assert (resumo.metodo, resumo.positivos, resumo.negativos) == ("centroides", 1, 1)
    assert sessao.scalar(select(TalvezInteresse.rotulos).limit(1)) == 2


def test_lista_vazia_antes_do_primeiro_calculo(sessao: Session) -> None:
    lista = listar_talvez(sessao, CRITERIOS, AGORA, 30, 50)

    assert (lista.calculado_em, lista.metodo, lista.itens) == (None, None, [])


def test_primeiro_triado_nao_derruba_as_sementes(sessao: Session, editais: None) -> None:
    gravar_triagem(sessao, "pncp", "esgoto/2026", "participar", None, "a@x", AGORA)
    _embedar(sessao, EmbeddingFalso())

    resumo = calcular_talvez(sessao, CRITERIOS, AGORA, 30, MODELO)

    # 1 positivo < minimo_por_classe (5): o triado entra com peso 1 e a semente com 0,5.
    assert (resumo.metodo, resumo.positivos, resumo.sementes) == ("sementes", 1, 1)
    (item,) = [
        i
        for i in listar_talvez(sessao, CRITERIOS, AGORA, 30, 50).itens
        if i.edital.id_na_fonte == "agua2/2026"
    ]
    # agua2 é quase igual à semente (0,5 x ~1,0) e pouco parecido com o triado (~0,29).
    assert item.parecido.id_publico == "pncp~filtro/2026"
    assert item.nivel == "alta"


def test_centroides_so_com_o_minimo_de_cada_classe(sessao: Session, editais: None) -> None:
    gravar_triagem(sessao, "pncp", "esgoto/2026", "participar", None, "a@x", AGORA)
    gravar_triagem(sessao, "pncp", "filtro/2026", "avaliando", None, "a@x", AGORA)
    gravar_triagem(sessao, "pncp", "papel/2026", "nao_vamos", None, "a@x", AGORA)
    _embedar(sessao, EmbeddingFalso())
    dois = ParametrosTalvez(minimo_por_classe=2)

    # 2 positivos e 1 negativo: sem sementes (há o mínimo de positivos), mas vizinho.
    assert calcular_talvez(sessao, CRITERIOS, AGORA, 30, MODELO, dois).metodo == "vizinho"
    gravar_triagem(sessao, "pncp", "velho/2026", "nao_vamos", None, "a@x", AGORA)
    _embedar(sessao, EmbeddingFalso())
    assert calcular_talvez(sessao, CRITERIOS, AGORA, 30, MODELO, dois).metodo == "centroides"


def test_triado_a_partir_do_talvez_continua_no_painel_e_na_lista(
    sessao: Session, editais: None, config_filtro: Path
) -> None:
    _embedar(sessao, EmbeddingFalso())
    calcular_talvez(sessao, CRITERIOS, AGORA, 30, MODELO)
    assert "agua2/2026" not in [r.id_na_fonte for r in filtrar(sessao, CRITERIOS, AGORA)]

    gravar_triagem(sessao, "pncp", "agua2/2026", "participar", None, "a@x", AGORA)
    calcular_talvez(sessao, CRITERIOS, AGORA, 30, MODELO)

    lido = listar_talvez(sessao, CRITERIOS, AGORA, 30, 50)
    ids_talvez = [i.edital.id_na_fonte for i in lido.itens]
    assert "agua2/2026" not in ids_talvez  # virou rótulo
    lista = filtrar(sessao, CRITERIOS, AGORA)
    (triado,) = [r for r in lista if r.id_na_fonte == "agua2/2026"]
    assert triado.linhas == [] and triado.triagem is not None
    # Quem filtra por uma linha não recebe o triado de outro assunto.
    sem = filtrar(sessao, CRITERIOS, AGORA, incluir_triados=False)
    assert "agua2/2026" not in [r.id_na_fonte for r in sem]
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, config_filtro, relogio=lambda: AGORA))
    painel = cliente.get("/api/painel").json()
    ids_painel = [e["id_publico"] for s in painel["secoes"] for e in s["editais"]]
    assert "pncp~agua2/2026" in ids_painel
    redes = cliente.get("/api/editais", params={"linha": "redes"}).json()["editais"]
    assert "pncp~agua2/2026" not in [e["id_publico"] for e in redes]
    assert "pncp~agua2/2026" in [
        e["id_publico"] for e in cliente.get("/api/editais").json()["editais"]
    ]


def test_objeto_alterado_volta_para_a_fila_e_vazio_nao_entra(
    sessao: Session, editais: None
) -> None:
    registrar(sessao, [_registro("vazio/2026", "   ")])
    provedor = EmbeddingFalso()
    _embedar(sessao, provedor)
    assert "vazio/2026" not in [a.id_na_fonte for a in _alvos(sessao, 100)]
    assert _alvos(sessao, 100) == []  # tudo com vetor e hash em dia

    novo = dict(
        EDITAIS[1],
        objetoCompra="Retificação: obras de esgotamento sanitário",
        dataAtualizacao="2026-11-27T07:00:51",
        dataAtualizacaoGlobal="2026-11-27T07:00:52",
    )
    registrar(sessao, [novo])

    assert [a.id_na_fonte for a in _alvos(sessao, 100)] == ["esgoto/2026"]
    resultado = _embedar(sessao, provedor)
    assert (resultado.novos, resultado.ja_atuais) == (1, 0)
    assert _alvos(sessao, 100) == []


def test_objeto_vazio_nao_ocupa_vaga_da_rodada(sessao: Session, editais: None) -> None:
    registrar(sessao, [_registro(f"vazio{i}/2026", "") for i in range(5)])

    ids = [a.id_na_fonte for a in _alvos(sessao, 2)]

    assert len(ids) == 2 and not any(i.startswith("vazio") for i in ids)


def test_gasto_dos_embeddings_e_so_do_mes(sessao: Session) -> None:
    for chave, quando in (("nov", AGORA), ("dez", datetime(2026, 12, 2, tzinfo=AGORA.tzinfo))):
        sessao.add(
            RespostaLLM(
                chave=chave,
                modelo=MODELO,
                resposta="{}",
                tokens_entrada=1,
                tokens_saida=0,
                custo_usd=Decimal("0.01"),
                latencia_ms=1,
                criada_em=quando,
            )
        )
    sessao.flush()

    assert gasto_embeddings_do_mes(sessao, AGORA, MODELO) == Decimal("0.01")


class _SessaoEmprestada:
    def __init__(self, sessao: Session) -> None:
        self._sessao = sessao

    def __enter__(self) -> Session:
        return self._sessao

    def __exit__(self, *args: object) -> None:
        return None


@pytest.fixture
def config_filtro(tmp_path: Path) -> Path:
    caminho = tmp_path / "filtro.toml"
    caminho.write_text(
        'ufs = ["SP", "PR"]\nmodalidades = [6]\n\n'
        '[linhas]\nperdas = ["hidrometro", "vazamento"]\nredes = ["rede de agua"]\n',
        encoding="utf-8",
    )
    return caminho


def test_api_talvez_interesse(sessao: Session, editais: None, config_filtro: Path) -> None:
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, config_filtro, relogio=lambda: AGORA))
    vazio = cliente.get("/api/talvez-interesse").json()
    assert vazio == {
        "dias": 30,
        "calculado_em": None,
        "metodo": None,
        "rotulos": 0,
        "itens": [],
    }

    gravar_triagem(sessao, "pncp", "esgoto/2026", "participar", None, "a@x", AGORA)
    _embedar(sessao, EmbeddingFalso())
    calcular_talvez(sessao, CRITERIOS, AGORA, 30, MODELO, SO_TRIADOS)
    resposta = cliente.get("/api/talvez-interesse", params={"dias": 30})

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["metodo"] == "vizinho" and corpo["rotulos"] == 1
    assert corpo["dias"] == 30
    primeiro = corpo["itens"][0]
    assert primeiro["nivel"] in {"alta", "media", "baixa"}
    assert primeiro["edital"]["id_publico"] == "pncp~agua2/2026"
    assert primeiro["parecido"] == {
        "id_publico": "pncp~esgoto/2026",
        "objeto": EDITAIS[1]["objetoCompra"],
        "triagem": "participar",
    }
    assert -1 <= primeiro["similaridade"] <= 1
    assert cliente.get("/api/talvez-interesse", params={"dias": 0}).status_code == 422
    # O corte é no SQL: limite 1 devolve só o maior score.
    um = cliente.get("/api/talvez-interesse", params={"limite": 1}).json()["itens"]
    assert [i["edital"]["id_publico"] for i in um] == ["pncp~agua2/2026"]


# --- CLI (sessões de verdade: o comando commita) ---


def _truncar(engine: Engine) -> None:
    with engine.begin() as conexao:
        conexao.execute(
            text(
                "TRUNCATE edital, triagem, edital_embedding, talvez_interesse, resposta_llm CASCADE"
            )
        )


@pytest.fixture
def fabrica_cli(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    fabrica = fabrica_sessao(engine)
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    monkeypatch.setattr(cli, "_agora", lambda: AGORA)
    monkeypatch.delenv("RADAR_CONFIG_IA", raising=False)
    with fabrica() as sessao:
        registrar(sessao, EDITAIS)
        gravar_triagem(sessao, "pncp", "esgoto/2026", "participar", None, "a@x", AGORA)
        sessao.commit()
    yield fabrica
    _truncar(engine)


def test_cli_calcular_embeda_com_provedor_falso_e_grava_a_lista(
    fabrica_cli: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provedor = EmbeddingFalso()
    monkeypatch.setattr(cli, "_criar_provedor_embedding", lambda config: provedor)
    monkeypatch.setenv("RADAR_IA_PROVEDOR", "bedrock")

    saida = CliRunner().invoke(
        cli.app, ["talvez", "calcular", "--dias", "30", "--config", str(config_filtro)]
    )

    assert saida.exit_code == 0, saida.output
    assert "embeddings: 4 novos" in saida.output
    # 1 positivo < 5: as sementes do filtro continuam valendo (com peso menor).
    assert "talvez: 2 candidatos (sementes; 1 positivos, 0 não vamos, 1 sementes)" in saida.output
    with fabrica_cli() as sessao:
        assert sessao.scalar(select(func.count()).select_from(TalvezInteresse)) == 2


def test_cli_desligado_nao_chama_o_provedor(
    fabrica_cli: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def proibido(config: ConfigEmbeddings) -> None:
        raise AssertionError("não devia criar o provedor")

    monkeypatch.setattr(cli, "_criar_provedor_embedding", proibido)
    monkeypatch.setenv("RADAR_IA_PROVEDOR", "desligado")

    saida = CliRunner().invoke(cli.app, ["talvez", "calcular", "--config", str(config_filtro)])

    assert saida.exit_code == 0, saida.output
    assert "embeddings desligados" in saida.output
    assert "lista vazia" in saida.output
