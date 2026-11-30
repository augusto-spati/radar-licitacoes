"""Pontuação de encaixe: cada critério, as portas, a distância, os pesos e os estimados."""

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from radar.analise.perfil import CRITERIOS_ADERENCIA as CRITERIOS_DO_PERFIL
from radar.analise.perfil import carregar_perfil, ler_perfil
from radar.analise.perfil_resumo import parametros_aderencia
from radar.editais.aderencia import (
    CRITERIOS_ADERENCIA,
    Aderencia,
    DadosEdital,
    carregar_parametros,
    coordenadas,
    distancia_km,
    ler_config_aderencia,
    ordenar_por_aderencia,
    pontuar,
    portas,
    tipo_de_cliente,
    uf_mais_proxima,
)
from radar.editais.filtro import EditalResumo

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
COM_TUDO = {
    "itens": [{"campo": "prazo_execucao_dias", "exigido": "365 dias"}],
    "desconto_mediano": Decimal("0.05"),
    "casos_desconto": 5,
}


def _dados(**campos: Any) -> DadosEdital:
    padrao: dict[str, Any] = {
        "objeto": "Serviços de corte e religação de ligações de água",
        "orgao_nome": "Serviço Autônomo de Água e Esgoto de Limeira",
        "uf": "SP",
        "municipio": "Limeira",
        "valor": Decimal("800000"),
        "veredito": "apto",
        "linhas": ["comercial"],
    }
    return DadosEdital(**(padrao | campos))


def _criterio(dados: DadosEdital, nome: str, parametros: Any = P) -> Any:
    return next(c for c in pontuar(dados, parametros).criterios if c.criterio == nome)


def test_listas_de_criterios_iguais_na_analise_e_em_editais() -> None:
    assert CRITERIOS_DO_PERFIL == CRITERIOS_ADERENCIA


def test_caso_ideal_tira_cem_sem_estimados() -> None:
    aderencia = pontuar(_dados(**COM_TUDO), P)

    assert [c.criterio for c in aderencia.criterios] == list(CRITERIOS_ADERENCIA)
    assert (aderencia.pontos, aderencia.estimados, aderencia.baixa_confianca) == (100, 0, False)
    assert aderencia.portas == []
    assert all(c.motivo for c in aderencia.criterios)


# --- linha de serviço: a mesma do filtro


@pytest.mark.parametrize(
    ("linhas", "pontos", "trecho"),
    [
        (["comercial"], 30, "linha comercial"),
        (["perdas"], 30, "linha perdas"),
        (["redes"], 22, "linha redes"),
        (["consultoria"], 8, "linha consultoria"),
        (["redes", "comercial"], 30, "também redes"),
        ([], 0, "nenhuma linha"),
    ],
)
def test_linha_de_servico_vem_das_linhas_do_filtro(
    linhas: list[str], pontos: int, trecho: str
) -> None:
    criterio = _criterio(_dados(linhas=linhas, **COM_TUDO), "linha_servico")

    assert criterio.pontos == pontos
    assert criterio.maximo == 30
    assert trecho in criterio.motivo


def test_linha_ignora_o_texto_do_objeto() -> None:
    """A supressão vegetal de uma obra de rede é redes (o filtro decide), não comercial."""
    dados = _dados(objeto="Rede de esgoto com supressão vegetal", linhas=["redes"], **COM_TUDO)

    assert _criterio(dados, "linha_servico").pontos == 22


# --- habilitação


@pytest.mark.parametrize(
    ("veredito", "pontos", "estimado"),
    [("apto", 25, False), ("verificar", 12, False), (None, 12, True), ("inapto", 0, False)],
)
def test_habilitacao_pelo_veredito(veredito: str | None, pontos: int, estimado: bool) -> None:
    criterio = _criterio(_dados(veredito=veredito), "habilitacao")

    assert abs(criterio.pontos - pontos) <= 1  # 12,5 vira 12 ou 13 pelo maior resto
    assert criterio.estimado is estimado


def test_habilitacao_com_perfil_de_exemplo_e_estimada() -> None:
    aderencia = pontuar(_dados(veredito="inapto"), P, considerar_veredito=False)
    criterio = next(c for c in aderencia.criterios if c.criterio == "habilitacao")

    assert criterio.estimado
    assert "exemplo" in criterio.motivo


# --- valor


@pytest.mark.parametrize(
    ("valor", "pontos", "trecho"),
    [
        (Decimal("800000"), 15, "na faixa"),
        (Decimal("100000"), 4, "abaixo"),
        (Decimal("10000000"), 8, "consórcio"),
        (Decimal("90000000"), 4, "acima da faixa"),
        (None, 8, "sem valor"),
    ],
)
def test_valor(valor: Decimal | None, pontos: int, trecho: str) -> None:
    dados = _dados(valor=valor, **COM_TUDO)
    criterio = _criterio(dados, "valor")

    assert abs(criterio.pontos - pontos) <= 1  # o maior resto pode mover 1 ponto
    assert trecho in criterio.motivo
    assert criterio.estimado is (valor is None)


def test_valor_sem_faixa_usa_valor_maximo_obra_ou_fica_estimado() -> None:
    sem_faixa = carregar_parametros(CONFIG, {})
    com_teto = carregar_parametros(CONFIG, {"valor_maximo_obra": "500000"})

    assert _criterio(_dados(), "valor", sem_faixa).estimado
    assert "acima" in _criterio(_dados(), "valor", com_teto).motivo


# --- tipo de cliente


@pytest.mark.parametrize(
    ("orgao", "tipo"),
    [
        ("COMPANHIA DE SANEAMENTO BASICO DO ESTADO DE SAO PAULO - SABESP", "estatal_saneamento"),
        ("SAAE - Serviço Autônomo de Água e Esgoto", "autarquia_saneamento"),
        ("DAE S/A Água e Esgoto", "autarquia_saneamento"),
        ("Consórcio Intermunicipal de Saneamento", "consorcio_publico"),
        ("PREFEITURA MUNICIPAL DE EXEMPLÓPOLIS", "prefeitura"),
        ("Tribunal de Justiça", "outro"),
        ("Saecular Comércio", "outro"),  # "sae" só como palavra inteira
    ],
)
def test_tipo_de_cliente(orgao: str, tipo: str) -> None:
    assert tipo_de_cliente(orgao, P) == tipo


def test_cliente_com_tipos_preferidos_do_perfil() -> None:
    preferindo = carregar_parametros(CONFIG, PERFIL | {"tipos_cliente": ["prefeitura"]})
    prefeitura = _dados(orgao_nome="Prefeitura de Limeira", **COM_TUDO)

    assert _criterio(prefeitura, "cliente", preferindo).pontos == 10
    assert _criterio(_dados(**COM_TUDO), "cliente", preferindo).pontos == 5
    assert _criterio(_dados(**COM_TUDO), "cliente").pontos == 10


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
    ("municipio", "uf", "pontos", "trecho", "estimado"),
    [
        ("Limeira", "SP", 10, "base Sede", False),
        ("Uberlândia", "MG", 5, "dobro", False),
        ("Recife", "PE", 2, "longe", False),
        ("Lugar Nenhum", "SP", 5, "mesma UF", True),
        (None, "PE", 2, "não localizado", True),
    ],
)
def test_geografia(
    municipio: str | None, uf: str, pontos: int, trecho: str, estimado: bool
) -> None:
    criterio = _criterio(_dados(municipio=municipio, uf=uf), "geografia")

    assert abs(criterio.pontos - pontos) <= 1
    assert trecho in criterio.motivo
    assert criterio.estimado is estimado


def test_geografia_prefere_o_municipio_do_edital_ao_do_orgao() -> None:
    orgao = _criterio(_dados(municipio="Recife", uf="SP"), "geografia")
    do_edital = _criterio(
        _dados(municipio="São Paulo", municipio_edital="Itapetininga", **COM_TUDO), "geografia"
    )
    so_orgao = _criterio(_dados(municipio="São Paulo", **COM_TUDO), "geografia")

    assert orgao.estimado  # "Recife/SP" não existe
    assert "Itapetininga" in do_edital.motivo and "local do edital" in do_edital.motivo
    assert "distância até o órgão" in so_orgao.motivo


def test_base_em_lat_lon_tem_uf_para_o_caso_sem_municipio() -> None:
    assert uf_mais_proxima((-25.43, -49.27)) == "PR"
    curitiba = carregar_parametros(
        CONFIG, {"bases": [{"nome": "Escritório", "lat": -25.43, "lon": -49.27}]}
    )
    criterio = _criterio(_dados(municipio=None, uf="PR"), "geografia", curitiba)

    assert "mesma UF" in criterio.motivo


def test_base_sem_municipio_na_tabela_aparece_no_motivo() -> None:
    errada = carregar_parametros(
        CONFIG, {"bases": [{"nome": "Sede", "municipio": "X", "uf": "SP"}]}
    )

    assert "Sede" in _criterio(_dados(), "geografia", errada).motivo


def test_geografia_longe_grande_so_com_ajuste_do_perfil() -> None:
    dados = _dados(
        municipio="Recife",
        uf="PE",
        valor=Decimal("9000000"),
        objeto="Global service de perdas por 36 meses",
        **{k: v for k, v in COM_TUDO.items() if k != "itens"},
    )
    ajustado = carregar_parametros(
        CONFIG,
        PERFIL
        | {
            "ajustes": {
                "geografia": {"longe_grande": 0.4, "valor_grande": 7000000, "meses_grande": 18}
            }
        },
    )

    assert "longe" in _criterio(dados, "geografia").motivo
    assert _criterio(dados, "geografia", ajustado).pontos == 4


def test_geografia_sem_bases_e_estimada() -> None:
    assert _criterio(_dados(), "geografia", carregar_parametros(CONFIG, {})).estimado


# --- duração e concorrência


@pytest.mark.parametrize(
    ("objeto", "itens", "fracao"),
    [
        ("Corte e religação", [{"campo": "prazo_execucao_dias", "exigido": "365 dias"}], 1.0),
        ("Corte e religação", [{"campo": "prazo_execucao_dias", "exigido": "90 dias"}], 0.5),
        ("Corte e religação pelo prazo de 12 (doze) meses", [], 1.0),
        ("Registro de preços para corte e religação", [], 1.0),
        ("Corte e religação", [], 0.5),
    ],
)
def test_duracao(objeto: str, itens: list[dict[str, str]], fracao: float) -> None:
    assert _criterio(_dados(objeto=objeto, itens=itens), "duracao").fracao == fracao


@pytest.mark.parametrize(
    ("desconto", "casos", "fracao", "estimado"),
    [
        (Decimal("0.05"), 5, 1.0, False),
        (Decimal("0.15"), 5, 0.5, False),
        (Decimal("0.35"), 5, 0.25, False),
        (Decimal("0.35"), 2, 0.5, True),  # poucos casos: sem histórico
        (None, 0, 0.5, True),
    ],
)
def test_concorrencia(desconto: Decimal | None, casos: int, fracao: float, estimado: bool) -> None:
    criterio = _criterio(_dados(desconto_mediano=desconto, casos_desconto=casos), "concorrencia")

    assert (criterio.fracao, criterio.estimado) == (fracao, estimado)


# --- estimados


def test_edital_sem_dados_tem_baixa_confianca() -> None:
    aderencia = pontuar(_dados(veredito=None, valor=None), P)

    assert aderencia.estimados == 4  # habilitação, valor, duração, concorrência
    assert aderencia.baixa_confianca


# --- portas


def test_porta_me_epp_exclusivo_limita_a_nota_e_vai_no_motivo() -> None:
    dados = _dados(veredito="inapto", itens=[{"campo": "me_epp", "situacao": "nao_atende"}])
    aderencia = pontuar(dados, P)
    habilitacao = next(c for c in aderencia.criterios if c.criterio == "habilitacao")

    assert [(p.chave, p.fora) for p in aderencia.portas] == [("me_epp", True)]
    assert aderencia.pontos <= 30
    assert sum(c.pontos for c in aderencia.criterios) == aderencia.pontos
    assert habilitacao.pontos == 0
    assert "limitada a 30" in habilitacao.motivo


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
    habilitacao = next(c for c in aderencia.criterios if c.criterio == "habilitacao")

    assert [(p.chave, p.fora) for p in aderencia.portas] == [("so_consorcio", False)]
    assert habilitacao.fracao == 0.75


def test_porta_so_em_consorcio_pelo_perfil() -> None:
    dependente = carregar_parametros(CONFIG, PERFIL | {"depende_de_consorcio": True})

    assert [p.chave for p in portas(_dados(), dependente)] == ["so_consorcio"]


def _resumo(id_na_fonte: str) -> EditalResumo:
    return EditalResumo(
        fonte="pncp",
        id_na_fonte=id_na_fonte,
        objeto="x",
        orgao_nome="o",
        uf="SP",
        municipio=None,
        modalidade_id=6,
        modalidade_nome="Pregão",
        valor_estimado=None,
        data_encerramento_proposta=None,
        link_origem=None,
        linhas=[],
        veredito=None,
        motivo_verificar=None,
        primeiro_visto_em=None,
        triagem=None,
        prazo_a_confirmar=False,
    )


def test_ordenar_manda_porta_fora_para_depois_dos_elegiveis() -> None:
    fora = pontuar(_dados(itens=[{"campo": "me_epp", "situacao": "nao_atende"}]), P)
    fora_alto = Aderencia(71, fora.criterios, fora.portas)  # mesmo sem o teto, vai para o fim
    elegivel = Aderencia(66, [], [])
    notas = {("pncp", "fora"): fora_alto, ("pncp", "eleg"): elegivel}
    editais = [_resumo("fora"), _resumo("eleg"), _resumo("sem")]

    assert [e.id_na_fonte for e in ordenar_por_aderencia(editais, notas)] == [
        "eleg",
        "sem",
        "fora",
    ]
    assert [e.id_na_fonte for e in ordenar_por_aderencia(editais, notas, 1)] == ["eleg"]


# --- pesos sobrescritos: a quebra soma a nota


@pytest.mark.parametrize(
    "pesos",
    [
        {},
        {"geografia": 15},
        {"linha_servico": 7, "habilitacao": 3, "valor": 3, "cliente": 1},
    ],
)
def test_quebra_soma_a_nota_e_maximos_somam_cem(pesos: dict[str, float]) -> None:
    parametros = carregar_parametros(CONFIG, PERFIL | {"pesos": pesos})
    for dados in (_dados(), _dados(veredito=None, valor=Decimal("90000000"), uf="PE")):
        aderencia = pontuar(dados, parametros)

        assert sum(c.maximo for c in aderencia.criterios) == 100
        assert sum(c.pontos for c in aderencia.criterios) == aderencia.pontos
        assert all(c.pontos <= c.maximo for c in aderencia.criterios)


def test_pesos_do_perfil_sobrescrevem_e_a_nota_normaliza() -> None:
    so_geografia = carregar_parametros(
        CONFIG, PERFIL | {"pesos": {c: 0 for c in CRITERIOS_ADERENCIA} | {"geografia": 40}}
    )
    perto = pontuar(_dados(), so_geografia)
    longe = pontuar(_dados(municipio="Recife", uf="PE"), so_geografia)

    assert [c.criterio for c in perto.criterios] == ["geografia"]
    assert perto.criterios[0].maximo == 100
    assert (perto.pontos, longe.pontos) == (100, 25)


def test_linhas_e_ajustes_do_perfil_sobrescrevem() -> None:
    perfil = PERFIL | {
        "linhas": {"redes": 1.0},
        "ajustes": {"habilitacao": {"apto_em_consorcio": 0.3}},
    }
    parametros = carregar_parametros(CONFIG, perfil)

    assert _criterio(_dados(linhas=["redes"]), "linha_servico", parametros).fracao == 1.0
    caro = _dados(valor=Decimal("10000000"))
    assert _criterio(caro, "habilitacao", parametros).fracao == 0.3


@pytest.mark.parametrize(
    "perfil",
    [{"pesos": {"inventado": 10}}, {"pesos": {"valor": -1}}, {"linhas": {"redes": 2}}],
)
def test_parametros_invalidos(perfil: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        carregar_parametros(CONFIG, perfil)


# --- perfil (análise) -> parâmetros


def test_perfil_de_exemplo_vira_parametros_com_bases() -> None:
    bloco = parametros_aderencia(carregar_perfil(RAIZ / "config" / "perfil.toml"))
    parametros = carregar_parametros(CONFIG, bloco)

    assert [b.nome for b in parametros.bases] == ["Sede (exemplo)", "Escritório (exemplo)"]
    assert [b.uf for b in parametros.bases] == ["SP", "PR"]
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


def test_perfil_com_ajustes_validos() -> None:
    bloco = "[aderencia.ajustes.geografia]\nlonge_grande = 0.4\nvalor_grande = 7000000\n"
    dados = parametros_aderencia(ler_perfil((PERFIL_MINIMO + bloco).encode()))

    assert dados["ajustes"] == {"geografia": {"longe_grande": 0.4, "valor_grande": 7000000}}


@pytest.mark.parametrize(
    "bloco",
    [
        "[aderencia.pesos]\ninventado = 3\n",
        '[[aderencia.bases]]\nnome = "sem lugar"\n',
        '[aderencia]\ntipos_cliente = ["igreja"]\n',
        "[aderencia.linhas]\nredes = 1.5\n",
        "[aderencia.ajustes.inventada]\nx = 1\n",
    ],
)
def test_perfil_com_bloco_aderencia_invalido_falha_ao_carregar(bloco: str) -> None:
    """Falha cedo: a análise para em vez de a API ficar neutra sem dizer por quê."""
    with pytest.raises(ValueError):
        ler_perfil((PERFIL_MINIMO + bloco).encode())


# --- Valor e município lidos pela IA sem acerto medido (contenção) -----------------------------


def test_valor_lido_pela_ia_sem_acerto_medido_nao_fecha_porta_nem_pontua_como_fato() -> None:
    itens = [
        {"campo": "consorcio", "situacao": "atende", "exigido": "vedado"},
        {"campo": "atestados", "situacao": "atende"},
    ]
    acima = Decimal("10000000")
    medido = pontuar(_dados(valor=acima, itens=itens), P)
    assert medido.fora and [p.chave for p in medido.portas] == ["consorcio_vedado"]

    contido = pontuar(_dados(valor=acima, itens=itens, valor_a_conferir=True), P)
    assert not contido.fora and contido.portas == []
    valor = next(c for c in contido.criterios if c.criterio == "valor")
    assert valor.estimado and "lido pela IA no edital, a conferir" in valor.motivo


def test_municipio_lido_pela_ia_sem_acerto_medido_vale_como_nao_localizado() -> None:
    perto = _criterio(_dados(municipio="Limeira", municipio_e_do_edital=True), "geografia")
    assert not perto.estimado
    contido = _criterio(
        _dados(municipio="Limeira", municipio_e_do_edital=True, municipio_a_conferir=True),
        "geografia",
    )
    assert contido.estimado and "Limeira, lido pela IA no edital, a conferir" in contido.motivo
