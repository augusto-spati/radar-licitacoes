"""Verificação cruzada com provedor falso: concordância, divergência, modelo fora do ar, tetos."""

import json
import logging
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from radar.analise.cache import CacheArquivos, ProvedorComCache
from radar.analise.comparacao import Comparacao, comparar
from radar.analise.custos import TetoAtingido
from radar.analise.exigencias import (
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    ValorEvidencia,
)
from radar.analise.perfil import Perfil
from radar.analise.provedor import ErroProvedor, Pedido, Resposta, carregar_config_ia
from radar.analise.verificacao import (
    NOME_FERRAMENTA_VERIFICACAO,
    ConfigVerificacao,
    a_conferir,
    carregar_config_verificacao,
    contexto,
    divergencia_por_campo,
    montar_pedido,
    verificar_exigencias,
)

RAIZ = Path(__file__).resolve().parents[2]
CONFIG_IA = carregar_config_ia(RAIZ / "config" / "ia.toml")
MODELO = "qwen.qwen3-235b-a22b-2507-v1:0"
CONFIG = ConfigVerificacao(
    ativa=True,
    modelo=MODELO,
    teto_mensal_usd=Decimal("2"),
    teto_edital_usd=Decimal("0.03"),
    max_tokens=512,
    max_itens_por_edital=15,
)
PAGINAS = [
    "Página um do edital.",
    "Do capital: capital social mínimo de R$ 250.000,00.",
    "Não será admitida a participação de empresas reunidas em consórcio.",
    "Página quatro.",
]


def _perfil(**mudancas: Any) -> Perfil:
    base: dict[str, Any] = {
        "porte": "demais",
        "capital_social": Decimal("1000000"),
        "patrimonio_liquido": Decimal("1500000"),
        "garantia_maxima_percentual": Decimal("5"),
        "faz_visita_tecnica": True,
        "depende_de_consorcio": True,
        "documentos": [],
        "atestados": [],
    }
    base.update(mudancas)
    return Perfil(**base)


def _exigencias() -> Exigencias:
    return Exigencias(
        capital_social_minimo=ValorEvidencia(
            numero=Decimal("250000"),
            trecho="capital social mínimo de R$ 250.000,00",
            pagina=2,
        ),
        me_epp=CategoriaEvidencia(valor="ampla", trecho="ampla participação", pagina=1),
    )


class Falso:
    """Responde `sustenta` por campo (pelo texto do pedido); conta as chamadas."""

    def __init__(self, sustenta: dict[str, bool] | None = None, erro: Exception | None = None):
        self.sustenta = sustenta or {}
        self.erro = erro
        self.pedidos: list[Pedido] = []

    def gerar(self, pedido: Pedido) -> Resposta:
        self.pedidos.append(pedido)
        if self.erro is not None:
            raise self.erro
        resposta = True
        for chave, valor in self.sustenta.items():
            if chave in pedido.texto:
                resposta = valor
        texto = json.dumps({"sustenta": resposta, "valor_no_trecho": "x", "trecho": "y"})
        return Resposta(texto=texto, tokens_entrada=3000, tokens_saida=50, latencia_ms=1)


def _rodar(
    exigencias: Exigencias,
    provedor: Any,
    perfil: Perfil | None = None,
    config: ConfigVerificacao = CONFIG,
    gasto: Decimal = Decimal(0),
) -> tuple[Comparacao, Any]:
    perfil = perfil or _perfil()
    antes = comparar(exigencias, perfil, False)
    resultado = verificar_exigencias(
        exigencias, antes, PAGINAS, provedor, CONFIG_IA, config, lambda: gasto
    )
    return comparar(exigencias, perfil, False), resultado


def _item(comparacao: Comparacao, campo: str) -> Any:
    [item] = [i for i in comparacao.itens if i.campo == campo]
    return item


def test_concordancia_marca_confirmada_e_mantem_atende() -> None:
    exigencias = _exigencias()
    provedor = Falso()
    depois, resultado = _rodar(exigencias, provedor)

    assert depois.veredito == "apto"
    assert exigencias.capital_social_minimo is not None
    assert exigencias.capital_social_minimo.verificacao == "confirmada"
    item = _item(depois, "capital_social_minimo")
    assert (item.situacao, item.verificacao) == ("atende", "confirmada")
    assert resultado.contagem() == {"confirmada": 2}
    pedido = provedor.pedidos[0]
    assert pedido.modelo == MODELO
    assert pedido.ferramenta == NOME_FERRAMENTA_VERIFICACAO
    assert "Valor extraído: R$ 250000" in pedido.texto
    assert "[[pagina 1]]" in pedido.texto and "[[pagina 3]]" in pedido.texto


def test_divergencia_vira_verificar_sem_trocar_o_numero() -> None:
    exigencias = _exigencias()
    depois, resultado = _rodar(exigencias, Falso({"Campo: capital": False}))

    assert depois.veredito == "verificar"
    item = _item(depois, "capital_social_minimo")
    assert item.situacao == "verificar"
    assert item.verificacao == "divergente"
    assert "divergência entre modelos" in item.motivo
    assert exigencias.capital_social_minimo is not None
    assert exigencias.capital_social_minimo.numero == Decimal("250000")
    assert _item(depois, "me_epp").verificacao == "confirmada"
    assert resultado.contagem() == {"divergente": 1, "confirmada": 1}


def test_divergencia_no_que_elimina_vira_verificar_nunca_atende() -> None:
    exigencias = Exigencias(
        consorcio=CategoriaEvidencia(
            valor="vedado",
            trecho="Não será admitida a participação de empresas reunidas em consórcio.",
            pagina=3,
        ),
        capital_social_minimo=ValorEvidencia(
            numero=Decimal("250000"), trecho="capital social mínimo", pagina=2
        ),
    )
    provedor = Falso({"consórcio": False})
    depois, _ = _rodar(exigencias, provedor)

    # Inapto: só o item que elimina vai ao segundo modelo.
    assert len(provedor.pedidos) == 1
    assert "consórcio" in provedor.pedidos[0].texto
    assert _item(depois, "consorcio").situacao == "verificar"
    assert depois.veredito == "verificar"
    assert exigencias.capital_social_minimo is not None
    assert exigencias.capital_social_minimo.verificacao == ""


def test_veredito_verificar_nao_chama_o_modelo() -> None:
    exigencias = _exigencias()
    exigencias.capital_social_minimo = ValorEvidencia(
        numero=None, trecho="capital social mínimo", pagina=2
    )
    provedor = Falso()
    depois, resultado = _rodar(exigencias, provedor)

    assert provedor.pedidos == []
    assert resultado.desfechos == []
    assert depois.veredito == "verificar"


def test_desligada_nao_chama() -> None:
    provedor = Falso()
    _rodar(_exigencias(), provedor, config=replace(CONFIG, ativa=False))
    assert provedor.pedidos == []


@pytest.mark.parametrize(
    "erro",
    [
        ConnectionError("modelo fora do ar"),
        ErroProvedor("resposta sem texto nem ferramenta"),
    ],
)
def test_modelo_fora_do_ar_nao_bloqueia(erro: Exception, caplog: pytest.LogCaptureFixture) -> None:
    exigencias = _exigencias()
    with caplog.at_level(logging.WARNING, logger="radar.analise.verificacao"):
        depois, resultado = _rodar(exigencias, Falso(erro=erro))

    assert depois.veredito == "apto"
    assert exigencias.capital_social_minimo is not None
    assert exigencias.capital_social_minimo.verificacao == ""
    assert _item(depois, "capital_social_minimo").verificacao == ""
    assert resultado.contagem() == {"falhou": 2}
    assert any(r.message == "verificacao_falhou" for r in caplog.records)


def test_resposta_invalida_fica_como_estava() -> None:
    class Lixo(Falso):
        def gerar(self, pedido: Pedido) -> Resposta:
            return Resposta(texto="**não é JSON", tokens_entrada=1, tokens_saida=1, latencia_ms=1)

    exigencias = _exigencias()
    _, resultado = _rodar(exigencias, Lixo())
    assert resultado.contagem() == {"falhou": 2}
    assert exigencias.capital_social_minimo is not None
    assert exigencias.capital_social_minimo.verificacao == ""


def test_teto_mensal_proprio_nao_chama() -> None:
    provedor = Falso()
    exigencias = _exigencias()
    depois, resultado = _rodar(exigencias, provedor, gasto=Decimal("1.9999"))

    assert provedor.pedidos == []
    assert resultado.contagem() == {"teto": 2}
    assert depois.veredito == "apto"


def test_teto_por_edital_corta_os_itens_do_fim() -> None:
    provedor = Falso()
    config = replace(CONFIG, teto_edital_usd=Decimal("0.0008"))
    _, resultado = _rodar(_exigencias(), provedor, config=config)

    assert len(provedor.pedidos) == 1
    assert resultado.contagem() == {"confirmada": 1, "teto": 1}


def test_teto_geral_da_ia_para_a_verificacao_sem_levantar() -> None:
    provedor = Falso(erro=TetoAtingido("teto mensal da IA"))
    exigencias = _exigencias()
    depois, resultado = _rodar(exigencias, provedor)

    assert len(provedor.pedidos) == 1  # parou no primeiro
    assert resultado.contagem() == {"teto": 1}
    assert depois.veredito == "apto"


def test_cache_por_hash_e_contabilizado(tmp_path: Path) -> None:
    falso = Falso()
    provedor = ProvedorComCache(falso, CacheArquivos(tmp_path), "gravar", CONFIG_IA)
    _rodar(_exigencias(), provedor)
    _rodar(_exigencias(), provedor)

    assert len(falso.pedidos) == 2  # a segunda rodada veio toda do cache
    assert provedor.chamadas_reais == 2
    # 3000 tokens a US$ 0,22/M + 50 a US$ 0,88/M, por chamada.
    assert provedor.custo_usd == 2 * (Decimal(3000) * Decimal("0.22") + 50 * Decimal("0.88")) / (
        1_000_000
    )
    assert len(list(tmp_path.glob("qwen_qwen3-235b-a22b-2507-v1_0/*.json"))) == 2


def test_pedido_muda_com_o_valor() -> None:
    exigencias = _exigencias()
    comparacao = comparar(exigencias, _perfil(), False)
    [primeiro, _] = a_conferir(exigencias, comparacao)
    outro = _exigencias()
    assert outro.capital_social_minimo is not None
    outro.capital_social_minimo.numero = Decimal("300000")
    [segundo, _] = a_conferir(outro, comparar(outro, _perfil(), False))
    assert montar_pedido(primeiro, PAGINAS, CONFIG) != montar_pedido(segundo, PAGINAS, CONFIG)


def test_atestado_e_indice_entram_so_com_numero() -> None:
    exigencias = Exigencias(
        atestados=[
            Atestado(descricao="rede de água", quantidade=None, unidade=None, trecho="a", pagina=1),
            Atestado(
                descricao="rede de água",
                quantidade=Decimal("0.5"),
                unidade="km",
                trecho="b",
                pagina=1,
            ),
        ],
        indices_contabeis=[
            IndiceContabil(
                indice="lg", operador=">=", numero=Decimal("1"), trecho="LG >= 1", pagina=1
            )
        ],
    )
    perfil = _perfil(
        indices_contabeis={"lg": Decimal("2")},
        atestados=[
            {"descricao": "Rede", "termos": ["rede de agua"], "quantidade": 900, "unidade": "m"}
        ],
    )
    comparacao = comparar(exigencias, perfil, False)
    assert comparacao.veredito == "apto"
    campos = [
        (i.campo, getattr(i.evidencia, "trecho", "")) for i in a_conferir(exigencias, comparacao)
    ]
    assert campos == [("indice_lg", "LG >= 1"), ("atestados", "b")]


def test_contexto_e_a_pagina_citada_com_as_vizinhas() -> None:
    texto = contexto(PAGINAS, 1, "")
    assert texto.startswith("[[pagina 1]]") and "[[pagina 2]]" in texto
    assert "[[pagina 3]]" not in texto
    ultima = contexto(PAGINAS, 4, "")
    assert "[[pagina 3]]" in ultima and "[[pagina 5]]" not in ultima
    longa = ["x" * 20000 + " capital social mínimo de R$ 9 " + "y" * 20000]
    janela = contexto(longa, 1, "capital social mínimo de R$ 9")
    assert "capital social mínimo de R$ 9" in janela
    assert len(janela) < 8100


def test_json_antigo_sem_verificacao_continua_valendo() -> None:
    antigo = {
        "capital_social_minimo": {"numero": "1", "trecho": "t", "pagina": 1},
        "consorcio": {"valor": "vedado", "trecho": "t", "pagina": 1},
        "atestados": [
            {"descricao": "d", "quantidade": "1", "unidade": "m", "trecho": "t", "pagina": 1}
        ],
    }
    lida = Exigencias.model_validate(antigo)
    assert lida.capital_social_minimo is not None
    assert lida.capital_social_minimo.verificacao == ""
    assert lida.consorcio is not None and lida.consorcio.verificacao == ""
    assert lida.atestados[0].verificacao == ""


def test_divergencia_por_campo() -> None:
    um = _exigencias()
    assert um.capital_social_minimo is not None and um.me_epp is not None
    um.capital_social_minimo.verificacao = "divergente"
    um.me_epp.verificacao = "confirmada"
    dois = _exigencias()
    assert dois.capital_social_minimo is not None
    dois.capital_social_minimo.verificacao = "confirmada"
    dados = [um.model_dump(mode="json"), dois.model_dump(mode="json"), Exigencias().model_dump()]
    assert divergencia_por_campo(dados) == {"capital_social_minimo": (2, 1), "me_epp": (1, 0)}


def test_config_do_repositorio_vem_desligada_e_valida(tmp_path: Path) -> None:
    config = carregar_config_verificacao(RAIZ / "config" / "ia.toml", CONFIG_IA)
    assert config.ativa is False
    assert config.modelo == MODELO
    assert config.teto_mensal_usd <= CONFIG_IA.teto_mensal_usd
    # Ligada, a do repositório também passa nas validações.
    original = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    ligada = tmp_path / "ia.toml"
    ligada.write_text(original.replace("ativa = false", "ativa = true"), encoding="utf-8")
    assert carregar_config_verificacao(ligada, CONFIG_IA) == replace(config, ativa=True)


def _toml(tmp_path: Path, secao: str) -> Path:
    original = (RAIZ / "config" / "ia.toml").read_text(encoding="utf-8")
    inicio = original.index("[verificacao]")
    fim = original.index("\n\n", inicio)
    caminho = tmp_path / "ia.toml"
    caminho.write_text(original[:inicio] + secao + original[fim:], encoding="utf-8")
    return caminho


@pytest.mark.parametrize(
    ("modelo", "mensagem"),
    [
        ("amazon.nova-lite-v1:0", "outra família"),
        ("us.anthropic.claude-haiku-5-5", "cross-region"),
        ("qwen.qwen3-999b", "não está em config/ia.toml"),
    ],
)
def test_config_recusa_modelo(tmp_path: Path, modelo: str, mensagem: str) -> None:
    secao = (
        f'[verificacao]\nativa = true\nmodelo = "{modelo}"\nteto_mensal_usd = 1.0\n'
        "teto_edital_usd = 0.03\nmax_tokens = 512\nmax_itens_por_edital = 15"
    )
    with pytest.raises(ValueError, match=mensagem):
        carregar_config_verificacao(_toml(tmp_path, secao), CONFIG_IA)


def test_config_recusa_teto_acima_do_da_ia(tmp_path: Path) -> None:
    secao = (
        f'[verificacao]\nativa = true\nmodelo = "{MODELO}"\nteto_mensal_usd = 50.0\n'
        "teto_edital_usd = 0.03\nmax_tokens = 512\nmax_itens_por_edital = 15"
    )
    with pytest.raises(ValueError, match="teto mensal"):
        carregar_config_verificacao(_toml(tmp_path, secao), CONFIG_IA)
