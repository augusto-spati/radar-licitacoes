"""Pontuação de aderência: cada critério, as portas, a distância e os pesos do perfil."""

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from radar.analise.perfil import CRITERIOS_ADERENCIA as CRITERIOS_DO_PERFIL
from radar.analise.perfil import carregar_perfil, ler_perfil
from radar.analise.perfil_resumo import parametros_aderencia
from radar.editais.aderencia import (
    CRITERIOS_ADERENCIA,
    DadosEdital,
    carregar_parametros,
    coordenadas,
    distancia_km,
    ler_config_aderencia,
    pontuar,
    portas,
    tipo_de_cliente,
)

RAIZ = Path(__file__).resolve().parents[2]
CONFIG = ler_config_aderencia(RAIZ / "config" / "aderencia.toml")
PERFIL: dict[str, Any] = {
    "bases": [{"nome": "Sede", "municipio": "Campinas", "uf": "SP"}],
    "raio_km": 300,
    "valor_min": "200000",
    "valor_max": "2000000",
    "valor_consorcio_max": "50000000",
    "depende_de_consorcio": False,
}
P = carregar_parametros(CONFIG, PERFIL)


def _dados(**campos: Any) -> DadosEdital:
    padrao: dict[str, Any] = {
        "objeto": "Serviços de corte e religação de ligações de água",
        "orgao_nome": "Serviço Autônomo de Água e Esgoto de Limeira",
        "uf": "SP",
        "municipio": "Limeira",
        "valor": Decimal("800000"),
        "veredito": "apto",
    }
    return DadosEdital(**(padrao | campos))


def _criterio(dados: DadosEdital, nome: str, parametros: Any = P) -> Any:
    return next(c for c in pontuar(dados, parametros).criterios if c.criterio == nome)


def test_listas_de_criterios_iguais_na_analise_e_em_editais() -> None:
    assert CRITERIOS_DO_PERFIL == CRITERIOS_ADERENCIA


def test_pesos_padrao_somam_cem_e_o_caso_ideal_tira_quase_tudo() -> None:
    assert sum(P.pesos.values()) == 100
    dados = _dados(objeto="Corte e religação, registro de preços por 24 meses")
    aderencia = pontuar(dados, P)

    assert [c.criterio for c in aderencia.criterios] == list(CRITERIOS_ADERENCIA)
    assert aderencia.portas == []
    assert aderencia.pontos >= 90
    assert all(c.motivo for c in aderencia.criterios)


# --- linha de serviço


@pytest.mark.parametrize(
    ("objeto", "pontos", "trecho"),
    [
        ("Substituição de hidrômetros", 30, "hidrometria"),
        ("Programa de redução de perdas com metas de desempenho", 30, "perdas"),
        ("Recomposição de calçadas danificadas", 21, "pavimento"),
        ("Implantação de rede de água", 20, "redes"),
        ("Pesquisa de vazamentos não visíveis", 18, "vazamentos"),
        ("Elaboração do plano municipal de saneamento", 6, "consultoria"),
        ("Compra de material de escritório", 3, "nenhuma linha"),
    ],
)
def test_linha_de_servico(objeto: str, pontos: int, trecho: str) -> None:
    criterio = _criterio(_dados(objeto=objeto), "linha_servico")

    assert criterio.pontos == pontos
    assert criterio.maximo == 30
    assert trecho in criterio.motivo


def test_linha_vale_a_categoria_de_maior_fracao() -> None:
    criterio = _criterio(_dados(objeto="Rede de água e corte e religação"), "linha_servico")

    assert criterio.pontos == 30


# --- habilitação


@pytest.mark.parametrize(
    ("veredito", "pontos"), [("apto", 25), ("verificar", 10), (None, 10), ("inapto", 0)]
)
def test_habilitacao_pelo_veredito(veredito: str | None, pontos: int) -> None:
    assert _criterio(_dados(veredito=veredito), "habilitacao").pontos == pontos


def test_habilitacao_com_perfil_de_exemplo_nao_conta_o_veredito() -> None:
    aderencia = pontuar(_dados(veredito="inapto"), P, considerar_veredito=False)
    criterio = next(c for c in aderencia.criterios if c.criterio == "habilitacao")

    assert criterio.pontos == 10
    assert "exemplo" in criterio.motivo


# --- valor


@pytest.mark.parametrize(
    ("valor", "pontos", "trecho"),
    [
        (Decimal("800000"), 15, "na faixa"),
        (Decimal("100000"), 4, "abaixo"),
        (Decimal("10000000"), 9, "consórcio"),
        (Decimal("90000000"), 2, "acima da faixa"),
        (None, 8, "sem valor"),
    ],
)
def test_valor(valor: Decimal | None, pontos: int, trecho: str) -> None:
    criterio = _criterio(_dados(valor=valor), "valor")

    assert criterio.pontos == pontos
    assert trecho in criterio.motivo


def test_valor_sem_faixa_usa_valor_maximo_obra_ou_fica_neutro() -> None:
    sem_faixa = carregar_parametros(CONFIG, {})
    com_teto = carregar_parametros(CONFIG, {"valor_maximo_obra": "500000"})

    assert _criterio(_dados(), "valor", sem_faixa).pontos == 8
    assert "acima" in _criterio(_dados(), "valor", com_teto).motivo


# --- tipo de cliente


@pytest.mark.parametrize(
    ("orgao", "tipo"),
    [
        ("COMPANHIA DE SANEAMENTO BASICO DO ESTADO DE SAO PAULO - SABESP", "estatal_saneamento"),
        ("SAAE - Serviço Autônomo de Água e Esgoto", "autarquia_saneamento"),
        ("DAE S/A Água e Esgoto", "autarquia_saneamento"),
        ("Consórcio Intermunicipal de Saneamento", "consorcio_publico"),
        ("PREFEITURA MUNICIPAL DE OLINDA", "prefeitura"),
        ("Tribunal de Justiça", "outro"),
        ("Saecular Comércio", "outro"),  # "sae" só como palavra inteira
    ],
)
def test_tipo_de_cliente(orgao: str, tipo: str) -> None:
    assert tipo_de_cliente(orgao, P) == tipo


def test_cliente_com_tipos_preferidos_do_perfil() -> None:
    preferindo = carregar_parametros(CONFIG, PERFIL | {"tipos_cliente": ["prefeitura"]})

    assert _criterio(_dados(orgao_nome="Prefeitura de Limeira"), "cliente", preferindo).pontos == 10
    assert _criterio(_dados(), "cliente", preferindo).pontos == 4
    assert _criterio(_dados(), "cliente").pontos == 9


# --- geografia e distância


def test_distancia_entre_capitais_bate_com_a_conhecida() -> None:
    sao_paulo = coordenadas("São Paulo", "SP")
    rio = coordenadas("Rio de Janeiro", "RJ")
    assert sao_paulo is not None and rio is not None

    assert 350 < distancia_km(sao_paulo, rio) < 370  # ~357 km em linha reta


def test_coordenadas_aceitam_variacoes_do_nome() -> None:
    assert coordenadas("EMBU-GUAÇU", "SP") == coordenadas("Embu Guacu", "SP")
    assert coordenadas("Campinas/SP", "SP") == coordenadas("Campinas", "SP")
    assert coordenadas("Campinas", "MG") is None
    assert coordenadas(None, "SP") is None


@pytest.mark.parametrize(
    ("municipio", "uf", "pontos", "trecho"),
    [
        ("Limeira", "SP", 10, "base Sede"),
        ("Uberlândia", "MG", 5, "dobro"),
        ("Recife", "PE", 2, "longe"),
        ("Lugar Nenhum", "SP", 5, "UF de uma base"),
        (None, "PE", 3, "não localizado"),
    ],
)
def test_geografia(municipio: str | None, uf: str, pontos: int, trecho: str) -> None:
    criterio = _criterio(_dados(municipio=municipio, uf=uf), "geografia")

    assert criterio.pontos == pontos
    assert trecho in criterio.motivo


def test_geografia_longe_mas_contrato_grande_e_longo() -> None:
    dados = _dados(
        municipio="Recife",
        uf="PE",
        valor=Decimal("30000000"),
        objeto="Global service de perdas por 60 meses",
    )

    assert _criterio(dados, "geografia").pontos == 6


def test_geografia_vale_a_base_mais_proxima_e_o_raio_dela() -> None:
    duas = carregar_parametros(
        CONFIG,
        PERFIL
        | {
            "bases": [
                {"nome": "Sede", "municipio": "Campinas", "uf": "SP"},
                {"nome": "Filial", "lat": -8.05, "lon": -34.9, "raio_km": 100},
            ]
        },
    )
    criterio = _criterio(_dados(municipio="Olinda", uf="PE"), "geografia", duas)

    assert criterio.pontos == 10
    assert "Filial" in criterio.motivo


def test_geografia_sem_bases_e_neutra() -> None:
    criterio = _criterio(_dados(), "geografia", carregar_parametros(CONFIG, {}))

    assert criterio.pontos == 5


# --- duração e concorrência


@pytest.mark.parametrize(
    ("objeto", "itens", "pontos"),
    [
        ("Corte e religação", [{"campo": "prazo_execucao_dias", "exigido": "365 dias"}], 5),
        ("Corte e religação", [{"campo": "prazo_execucao_dias", "exigido": "90 dias"}], 2),
        ("Corte e religação pelo prazo de 12 (doze) meses", [], 5),
        ("Registro de preços para corte e religação", [], 5),
        ("Corte e religação", [], 3),
    ],
)
def test_duracao(objeto: str, itens: list[dict[str, str]], pontos: int) -> None:
    assert _criterio(_dados(objeto=objeto, itens=itens), "duracao").pontos == pontos


@pytest.mark.parametrize(
    ("desconto", "casos", "pontos"),
    [
        (Decimal("0.05"), 5, 5),
        (Decimal("0.15"), 5, 3),
        (Decimal("0.35"), 5, 1),
        (Decimal("0.35"), 2, 3),  # poucos casos: sem histórico
        (None, 0, 3),
    ],
)
def test_concorrencia(desconto: Decimal | None, casos: int, pontos: int) -> None:
    dados = _dados(desconto_mediano=desconto, casos_desconto=casos)

    assert _criterio(dados, "concorrencia").pontos == pontos


# --- portas


def test_porta_me_epp_exclusivo() -> None:
    dados = _dados(veredito="inapto", itens=[{"campo": "me_epp", "situacao": "nao_atende"}])
    aderencia = pontuar(dados, P)

    assert [(p.chave, p.fora) for p in aderencia.portas] == [("me_epp", True)]
    assert next(c for c in aderencia.criterios if c.criterio == "habilitacao").pontos == 0


def test_porta_consorcio_vedado_sem_atestado_proprio() -> None:
    itens = [
        {"campo": "consorcio", "situacao": "atende", "exigido": "vedado"},
        {"campo": "atestados", "situacao": "verificar", "exigido": "rede"},
    ]
    achadas = portas(_dados(itens=itens), P)

    assert [p.chave for p in achadas] == ["consorcio_vedado"]
    assert "atestado" in achadas[0].motivo


def test_consorcio_vedado_com_atestado_e_valor_na_faixa_nao_fecha() -> None:
    itens = [
        {"campo": "consorcio", "situacao": "atende", "exigido": "vedado"},
        {"campo": "atestados", "situacao": "atende", "exigido": "rede"},
    ]

    assert portas(_dados(itens=itens), P) == []


def test_porta_so_em_consorcio_pelo_valor_rebaixa_a_habilitacao() -> None:
    aderencia = pontuar(_dados(valor=Decimal("10000000")), P)

    assert [(p.chave, p.fora) for p in aderencia.portas] == [("so_consorcio", False)]
    assert next(c for c in aderencia.criterios if c.criterio == "habilitacao").pontos == 18


def test_porta_so_em_consorcio_pelo_perfil() -> None:
    dependente = carregar_parametros(CONFIG, PERFIL | {"depende_de_consorcio": True})

    assert [p.chave for p in portas(_dados(), dependente)] == ["so_consorcio"]


# --- pesos sobrescritos


def test_pesos_do_perfil_sobrescrevem_e_a_nota_normaliza() -> None:
    so_geografia = carregar_parametros(
        CONFIG, PERFIL | {"pesos": {c: 0 for c in CRITERIOS_ADERENCIA} | {"geografia": 40}}
    )
    perto = pontuar(_dados(), so_geografia)
    longe = pontuar(_dados(municipio="Recife", uf="PE"), so_geografia)

    assert [c.criterio for c in perto.criterios] == ["geografia"]
    assert perto.criterios[0].maximo == 40
    assert (perto.pontos, longe.pontos) == (100, 20)


def test_linha_do_perfil_sobrescreve_fracao_e_cria_categoria() -> None:
    perfil = PERFIL | {
        "linhas": {
            "vazamento": {"fracao": 1.0},
            "limpeza": {"rotulo": "limpeza de reservatório", "fracao": 0.5, "termos": ["limpeza"]},
        }
    }
    parametros = carregar_parametros(CONFIG, perfil)

    assert (
        _criterio(_dados(objeto="Pesquisa de vazamentos"), "linha_servico", parametros).pontos == 30
    )
    criterio = _criterio(_dados(objeto="Limpeza de reservatórios"), "linha_servico", parametros)
    assert criterio.pontos == 15
    assert "reservatório" in criterio.motivo


@pytest.mark.parametrize(
    "perfil",
    [
        {"pesos": {"inventado": 10}},
        {"pesos": {"valor": -1}},
        {"linhas": {"redes": {"fracao": 2}}},
    ],
)
def test_parametros_invalidos(perfil: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        carregar_parametros(CONFIG, perfil)


# --- perfil (análise) -> parâmetros


def test_perfil_de_exemplo_vira_parametros_com_bases() -> None:
    bloco = parametros_aderencia(carregar_perfil(RAIZ / "config" / "perfil.toml"))
    parametros = carregar_parametros(CONFIG, bloco)

    assert [b.nome for b in parametros.bases] == ["Sede (exemplo)", "Escritório (exemplo)"]
    assert all(b.coordenadas is not None for b in parametros.bases)
    assert parametros.valor_max == Decimal("2000000")


PERFIL_MINIMO = """
[empresa]
porte = "demais"
garantia_maxima_percentual = 5
faz_visita_tecnica = true
depende_de_consorcio = true
documentos = []
"""


def test_perfil_sem_bloco_aderencia_grava_so_o_consorcio() -> None:
    assert parametros_aderencia(ler_perfil(PERFIL_MINIMO.encode())) == {
        "depende_de_consorcio": True
    }


@pytest.mark.parametrize(
    "bloco",
    [
        "[aderencia.pesos]\ninventado = 3\n",
        '[[aderencia.bases]]\nnome = "sem lugar"\n',
        '[aderencia]\ntipos_cliente = ["igreja"]\n',
    ],
)
def test_perfil_com_bloco_aderencia_invalido(bloco: str) -> None:
    with pytest.raises(ValueError):
        ler_perfil((PERFIL_MINIMO + bloco).encode())
