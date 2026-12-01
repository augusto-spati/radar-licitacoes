"""Bateria de armadilhas (evals/casos): a expectativa por valor (`esperado`) e a validação dos
casos. Sem IA: as exigências são montadas à mão."""

import json
import re
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from radar.analise.evals import CasoEval, avaliar, conferir_caso, ler_casos, validar_gabaritos
from radar.analise.exigencias import (
    Atestado,
    CategoriaEvidencia,
    Exigencias,
    IndiceContabil,
    ItemRisco,
    PrazoProcesso,
    ValorEvidencia,
)
from radar.analise.extrator import extrair_exigencias
from radar.analise.provedor import Pedido, Resposta, carregar_config_ia

RAIZ = Path(__file__).resolve().parents[2]
EVALS = RAIZ / "evals"
CONFIG = carregar_config_ia(RAIZ / "config" / "ia.toml")
MODELO = CONFIG.modelo_padrao


def _caso(esperado: list[dict[str, object]], **extra: object) -> CasoEval:
    return CasoEval.model_validate(
        {"nome": "x", "origem": "o", "observacoes": "o", "paginas": ["p"], "esperado": esperado}
        | extra
    )


def _cat(valor: str) -> CategoriaEvidencia:
    return CategoriaEvidencia(valor=valor, trecho="t", pagina=1)


def _valor(numero: str | None) -> ValorEvidencia:
    return ValorEvidencia(numero=None if numero is None else Decimal(numero), trecho="t", pagina=1)


def _atestado(quantidade: str | None, unidade: str | None) -> Atestado:
    return Atestado(
        descricao="d",
        quantidade=None if quantidade is None else Decimal(quantidade),
        unidade=unidade,
        trecho="t",
        pagina=1,
    )


# --- categóricos ----------------------------------------------------------------------------


def test_consorcio_vedado_passa_e_ausente_falha() -> None:
    caso = _caso([{"campo": "consorcio", "valor": "vedado"}])
    assert conferir_caso(caso, Exigencias(consorcio=_cat("vedado"))) == []
    assert conferir_caso(caso, Exigencias()) == ["consorcio valor=vedado: 0 < 1 (devolvido: nada)"]
    assert conferir_caso(caso, Exigencias(consorcio=_cat("permitido"))) == [
        "consorcio valor=vedado: 0 < 1 (devolvido: valor=permitido)"
    ]


def test_consorcio_nao_permitido_aceita_vedado_e_ausente() -> None:
    caso = _caso([{"campo": "consorcio", "valor": "permitido", "maximo": 0}])
    assert conferir_caso(caso, Exigencias()) == []
    assert conferir_caso(caso, Exigencias(consorcio=_cat("vedado"))) == []
    assert conferir_caso(caso, Exigencias(consorcio=_cat("permitido"))) == [
        "consorcio valor=permitido: 1 > 0 (devolvido: valor=permitido)"
    ]


def test_valor_em_lista_e_um_dos_valores() -> None:
    caso = _caso([{"campo": "me_epp", "valor": ["exclusiva", "cota"]}])
    assert conferir_caso(caso, Exigencias(me_epp=_cat("cota"))) == []
    assert conferir_caso(caso, Exigencias(me_epp=_cat("ampla")))


def test_texto_compara_sem_acento_e_sem_caixa() -> None:
    caso = _caso([{"campo": "municipio_execucao", "valor": "Altônia"}])
    assert conferir_caso(caso, Exigencias(municipio_execucao=_cat("ALTONIA"))) == []


# --- escalares --------------------------------------------------------------------------------


def test_garantia_com_numero_na_tolerancia() -> None:
    caso = _caso([{"campo": "garantia_contratual_percentual", "numero": 5}])
    assert conferir_caso(caso, Exigencias(garantia_contratual_percentual=_valor("5.00"))) == []
    assert conferir_caso(caso, Exigencias(garantia_contratual_percentual=_valor("0"))) == [
        "garantia_contratual_percentual numero=5: 0 < 1 (devolvido: numero=0)"
    ]
    assert conferir_caso(caso, Exigencias(garantia_contratual_percentual=_valor(None)))
    assert conferir_caso(caso, Exigencias())


def test_numero_min_e_max() -> None:
    # A garantia de proposta em reais lida como percentual (15509 "%"): nenhum valor >= 100.
    caso = _caso([{"campo": "garantia_proposta_percentual", "numero_min": 100, "maximo": 0}])
    assert conferir_caso(caso, Exigencias()) == []
    assert conferir_caso(caso, Exigencias(garantia_proposta_percentual=_valor("1"))) == []
    assert conferir_caso(caso, Exigencias(garantia_proposta_percentual=_valor("15509.2")))
    caso = _caso([{"campo": "garantia_proposta_percentual", "numero_max": 10}])
    assert conferir_caso(caso, Exigencias(garantia_proposta_percentual=_valor("1"))) == []
    # Número nulo não passa em limite numérico.
    assert conferir_caso(caso, Exigencias(garantia_proposta_percentual=_valor(None)))


def test_nulo_esperado() -> None:
    caso = _caso([{"campo": "garantia_contratual_percentual", "numero": None, "maximo": 0}])
    assert conferir_caso(caso, Exigencias(garantia_contratual_percentual=_valor("5"))) == []
    assert conferir_caso(caso, Exigencias(garantia_contratual_percentual=_valor(None)))


# --- listas -----------------------------------------------------------------------------------


def test_atestado_compara_quantidade_na_unidade_canonica() -> None:
    caso = _caso([{"campo": "atestados", "quantidade": 75.74, "unidade": "m"}])
    assert conferir_caso(caso, Exigencias(atestados=[_atestado("0.07574", "km")])) == []
    assert conferir_caso(caso, Exigencias(atestados=[_atestado("75.74", "metros")])) == []
    assert conferir_caso(caso, Exigencias(atestados=[_atestado(None, "m")])) == [
        "atestados quantidade=75.74 unidade=m: 0 < 1 (devolvido: quantidade=None unidade=km)"
    ]


def test_atestado_quantidade_min_e_contagem() -> None:
    caso = _caso([{"campo": "atestados", "quantidade_min": 1, "minimo": 2}])
    dois = Exigencias(
        atestados=[_atestado("8", "un"), _atestado("41", "un"), _atestado(None, None)]
    )
    assert conferir_caso(caso, dois) == []
    um = Exigencias(atestados=[_atestado("8", "un"), _atestado("0", "un")])
    assert conferir_caso(caso, um)


def test_quantidade_um_atestado_nao_e_quantidade_do_servico() -> None:
    caso = _caso([{"campo": "atestados", "quantidade": 1, "maximo": 0}])
    assert conferir_caso(caso, Exigencias(atestados=[_atestado(None, None)])) == []
    assert conferir_caso(caso, Exigencias(atestados=[_atestado("1", "un")]))


def test_indices_contabeis() -> None:
    caso = _caso(
        [
            {"campo": "indices_contabeis", "indice": i, "operador": ">=", "numero": 1}
            for i in ("lc", "lg")
        ]
    )
    lc = IndiceContabil(indice="lc", operador=">=", numero=Decimal(1), trecho="t", pagina=1)
    assert conferir_caso(caso, Exigencias(indices_contabeis=[lc])) == [
        "indices_contabeis indice=lg operador=>= numero=1: 0 < 1 "
        "(devolvido: indice=lc operador=>= numero=1)"
    ]


def test_riscos_por_campo() -> None:
    caso = _caso([{"campo": "riscos.bdi_referencia", "maximo": 0}])
    pagamento = ItemRisco(campo="pagamento", numero=Decimal(30), trecho="t", pagina=1)
    bdi = ItemRisco(campo="bdi_referencia", numero=Decimal(32), trecho="t", pagina=1)
    assert conferir_caso(caso, Exigencias(riscos=[pagamento])) == []
    assert conferir_caso(caso, Exigencias(riscos=[pagamento, bdi])) == [
        "riscos.bdi_referencia: 1 > 0 (devolvido: 1 item)"
    ]


def test_prazo_de_impugnacao_e_hora_da_sessao() -> None:
    caso = _caso(
        [
            {"campo": "prazos_processo", "tipo": "impugnacao", "dias_antes": 3},
            {"campo": "prazos_processo", "tipo": "sessao", "data": "2026-12-17", "hora": "10:00"},
        ]
    )
    impugnacao = PrazoProcesso(
        tipo="impugnacao", dias_antes=3, dias_uteis=True, trecho="t", pagina=1
    )
    sessao = PrazoProcesso(
        tipo="sessao", data=date(2026, 12, 17), hora="10:00", trecho="t", pagina=1
    )
    assert conferir_caso(caso, Exigencias(prazos_processo=[impugnacao, sessao])) == []
    sem_hora = sessao.model_copy(update={"hora": None})
    assert len(conferir_caso(caso, Exigencias(prazos_processo=[sem_hora]))) == 2


def test_extras_auditados() -> None:
    caso = _caso([{"campo": "soma_em_consorcio", "maximo": 0}, {"campo": "orcamento_sigiloso"}])
    assert conferir_caso(caso, Exigencias(orcamento_sigiloso=_cat("sigiloso"))) == []
    soma = Exigencias(soma_em_consorcio=[_cat("patrimonio_liquido_minimo")])
    assert conferir_caso(caso, soma) == [
        "soma_em_consorcio: 1 > 0 (devolvido: 1 item)",
        "orcamento_sigiloso: 0 < 1 (devolvido: nada)",
    ]


def test_maximo_e_minimo_antigos_continuam() -> None:
    caso = CasoEval.model_validate(
        {
            "nome": "x",
            "origem": "o",
            "observacoes": "o",
            "paginas": ["p"],
            "maximo": {"atestados": 0},
        }
    )
    assert caso.esperado == []
    assert conferir_caso(caso, Exigencias(atestados=[_atestado("5", "%")]))[0].startswith(
        "atestados: 1 > 0"
    )


# --- validação --------------------------------------------------------------------------------


def _raiz(tmp_path: Path, caso: dict[str, object]) -> Path:
    raiz = tmp_path / "evals"
    (raiz / "casos").mkdir(parents=True)
    shutil.copytree(EVALS / "gabarito", raiz / "gabarito")
    shutil.copytree(EVALS / "referencia", raiz / "referencia")
    shutil.copytree(EVALS / "textos", raiz / "textos")
    base = {"nome": "x", "origem": "o", "observacoes": "o", "paginas": ["p"]}
    (raiz / "casos" / "x.json").write_text(json.dumps(base | caso), encoding="utf-8")
    return raiz


def _erros_do_caso(raiz: Path) -> list[str]:
    return [e for e in validar_gabaritos(raiz) if e.startswith("casos/")]


@pytest.mark.parametrize(
    ("esperado", "erro"),
    [
        ([{"campo": "consorsio", "valor": "vedado"}], "campo desconhecido consorsio"),
        ([{"campo": "riscos.bdi", "maximo": 0}], "campo desconhecido riscos.bdi"),
        ([{"campo": "consorcio", "numero": 1}], "consorcio não tem numero"),
        ([{"campo": "atestados", "quantidade_minn": 1}], "atestados não tem quantidade_minn"),
        ([{"campo": "consorcio", "minimo": 2, "maximo": 1}], "minimo maior que maximo"),
        ([{"campo": "consorcio", "maximo": -1}], "limite negativo"),
        ([{"campo": "atestados", "quantidade_min": "muito"}], "quantidade_min precisa de número"),
    ],
)
def test_validacao_do_esperado(tmp_path: Path, esperado: list[object], erro: str) -> None:
    erros = _erros_do_caso(_raiz(tmp_path, {"esperado": esperado}))
    assert len(erros) == 1 and erro in erros[0], erros


def test_esperado_sozinho_basta(tmp_path: Path) -> None:
    raiz = _raiz(tmp_path, {"esperado": [{"campo": "consorcio", "valor": "vedado"}]})
    assert _erros_do_caso(raiz) == []
    raiz = _raiz(tmp_path / "b", {})
    assert _erros_do_caso(raiz) == ["casos/x.json: sem maximo, minimo nem esperado"]


def test_texto_do_conjunto_teste_da_referencia_tambem_e_barrado(tmp_path: Path) -> None:
    # sanepar~OE-307/26 é do conjunto teste só na referência (não tem gabarito à mão).
    raiz = _raiz(tmp_path, {"edital": "sanepar~OE-307/26", "esperado": [{"campo": "consorcio"}]})
    assert _erros_do_caso(raiz) == ["casos/x.json: texto do conjunto teste (sanepar~OE-307/26)"]


def test_pagina_do_caso_precisa_ser_do_texto_do_edital(tmp_path: Path) -> None:
    edital = "sanepar~OE-299/26"
    texto = json.loads((EVALS / "textos" / "sanepar_OE-299_26.json").read_text("utf-8"))
    pagina = texto["paginas"][4]
    esperado = [{"campo": "consorcio", "valor": "vedado"}]
    raiz = _raiz(tmp_path, {"edital": edital, "paginas": [pagina], "esperado": esperado})
    assert _erros_do_caso(raiz) == []
    editada = pagina.replace("consórcio", "consorcio")
    raiz = _raiz(tmp_path / "b", {"edital": edital, "paginas": [editada], "esperado": esperado})
    assert _erros_do_caso(raiz) == [
        "casos/x.json: página 1 não é cópia de nenhuma página de textos/sanepar_OE-299_26.json"
    ]


# --- a bateria do repositório ------------------------------------------------------------------


def test_bateria_tem_casos_com_esperado_e_valida() -> None:
    casos = ler_casos(EVALS)
    armadilhas = [c for c in casos if c.esperado]
    assert 12 <= len(armadilhas) <= 20
    assert all(1 <= len(c.paginas) <= 3 for c in armadilhas)
    assert all(c.edital for c in armadilhas)  # texto real, de edital do corpus
    assert [e for e in validar_gabaritos(EVALS) if e.startswith("casos/")] == []


def test_bateria_tem_negativos_e_positivos() -> None:
    regras = [r for c in ler_casos(EVALS) for r in c.esperado]
    assert any(r.maximo == 0 for r in regras)
    assert any(r.maximo is None for r in regras)


# --- a resposta ideal passa; a vazia passa só nos negativos -----------------------------------


def _a(
    campo: str, valor: str, numero: float | None, unidade: str, *trecho: str
) -> dict[str, object]:
    return {
        "campo": campo,
        "valor": valor,
        "numero": numero,
        "unidade": unidade,
        "trecho": "".join(trecho),
    }


IMPUGNACAO_076 = (
    "Qualquer pessoa é parte legítima para impugnar este Edital por irregularidade na aplicação "
    "da Lei nº 14.133, de 2021, devendo protocolar o pedido até 3 (três) dias úteis antes da "
    "data da abertura do certame."
)
PRAZO_039 = (
    "Qualquer pessoa poderá impugnar este edital de licitação por irregularidade na aplicação "
    "da Lei ou para solicitar esclarecimentos sobre os seus termos, através do e- mail: "
    "licitacao@pains.mg.gov.br ou através de carta protocolizada na Seção de Licitações da "
    "Prefeitura Municipal de Pains, até o 3º (terceiro) dia útil que anteceder a data de "
    "abertura do certame, isto é, até 27/01/2027"
)
# 017: o nome do índice na p. 29 e o limite na p. 30; o trecho atravessa a quebra de página.
INDICES_017 = (
    "{inicio} PC+ELP AC - Ativo Circulante PC - Passivo Circulante RLP - Realizável a Longo "
    "Prazo ELP - Exigível a Longo Prazo PL - Patrimônio Líquido AT - Ativo Total ET - Exigível "
    "Total 16.6.3.1 - A empresa licitante deverá apresentar resultado IGUAL OU MAIOR A 1,00 (UM)"
)
# O que um modelo que acerta devolveria em cada armadilha (trechos literais das páginas).
IDEAIS: dict[str, list[dict[str, object]]] = {
    "consorcio-art14-sem-clausula": [],
    "consorcio-art14-e-consorcio-publico": [],
    "consorcio-vedado-depois-do-art14": [
        _a(
            "consorcio",
            "vedado",
            None,
            "",
            "pessoas jurídicas reunidas em consórcio, uma vez que existem empresas do ramo ",
            "aptas a participar da licitação",
        ),
    ],
    "consorcio-vedado-sanepar-12-2-e": [
        _a(
            "consorcio", "vedado", None, "", "e) que estejam constituídas sob a forma de consórcio."
        ),
        _a(
            "atestado_tecnico",
            "execução de reservatório em concreto armado",
            300,
            "m³",
            "Execução de reservatório em concreto armado para Sistema de Abastecimento de ",
            "Água, com capacidade igual ou superior a 300 m³.",
        ),
    ],
    "consorcio-vedado-nota-explicativa": [
        _a(
            "consorcio",
            "vedado",
            None,
            "",
            "entende-se que é conveniente a vedação de participação de empresas em “consórcio” ",
            "no Pregão em tela.",
        ),
    ],
    "consorcio-vedado-com-soma-condicional": [
        _a("consorcio", "vedado", None, "", "2.6.8. Pessoas jurídicas reunidas em consórcio;"),
    ],
    "garantia-contratual-caucao-5": [
        _a(
            "garantia_contratual",
            "caução",
            5,
            "%",
            "Fica a Contratada obrigada a prestar uma caução equivalente a 5% (cinco por cento) ",
            "sobre o valor do contrato",
        ),
    ],
    "garantia-em-reais-e-indices-estritos": [
        _a(
            "indice_contabil",
            "lg",
            1,
            ">",
            "ILG = Ativo Circulante + Realizável a Longo Prazo ______________________________ ",
            "Passivo Circulante + Exigível a Longo Prazo > 1,00",
        ),
        _a(
            "indice_contabil",
            "lc",
            1,
            ">",
            "ILC = Ativo Circulante ______________________________ Passivo Circulante > 1,00",
        ),
        _a(
            "indice_contabil",
            "eg",
            0.5,
            "<",
            "IEG = Passivo Circulante + Exigível a Longo Prazo______________________________ ",
            "Ativo Total < 0,50",
        ),
    ],
    "atestado-quantidades-por-lote": [
        _a(
            "atestado_tecnico",
            "sub base ou base solo brita",
            530.40,
            "m³",
            "Sub base ou base solo brita c/cim. 5% com transp. Jazida até o local da aplicação ",
            "– espessura 20cm: 530,40m³.",
        ),
        _a(
            "atestado_tecnico",
            "camada de rolamento em CBUQ",
            106.08,
            "m³",
            "Camada de rolamento em concreto betuminoso usinado quente – CBUQ – espessura 4cm: ",
            "106,08m³.",
        ),
        _a(
            "atestado_tecnico",
            "poste de concreto circular",
            8,
            "unidades",
            "Poste de concreto circular, 200Kg, H=9,00m: 8 unidades.",
        ),
        _a(
            "atestado_tecnico",
            "luminária pública LED",
            41,
            "unidades",
            "potência de 100 W/120 W: 41 unidades.",
        ),
    ],
    "atestado-um-atestado-nao-e-quantidade": [
        _a(
            "atestado_tecnico",
            "fornecimento compatível com o objeto",
            None,
            "",
            "Apresentação de, no mínimo, 01 (um) atestado de capacidade técnica, fornecido por ",
            "pessoa jurídica de direito público ou privado",
        ),
    ],
    "proposta-tecnica-pontuacao": [],
    "bdi-maximo-do-licitante": [],
    "indices-nome-e-limite-separados": [
        _a("indice_contabil", indice, 1, ">=", INDICES_017.format(inicio=inicio))
        for indice, inicio in (
            (
                "lc",
                "a) Liquidez Corrente LC = AC PC b) Liquidez Geral LG = AC + RLP PC + ELP c) "
                "Solvência Geral SG = AT",
            ),
            ("lg", "b) Liquidez Geral LG = AC + RLP PC + ELP c) Solvência Geral SG = AT"),
            ("sg", "c) Solvência Geral SG = AT"),
        )
    ],
    "impugnacao-3-dias-uteis": [
        _a("prazo_processo", "impugnacao", 3, "dias uteis", IMPUGNACAO_076),
    ],
    "impugnacao-3o-dia-util-com-data": [
        _a("prazo_processo", "impugnacao", 3, "dias uteis", PRAZO_039),
        _a("prazo_processo", "esclarecimento", 3, "dias uteis", PRAZO_039),
    ],
    "sessao-hora-sem-minutos": [
        _a(
            "prazo_processo",
            "sessao",
            None,
            "",
            "Dia e hora da Abertura da sessão pública:10h do dia 17/12/2026.",
        ),
    ],
    "cabecalho-participacao-exclusiva": [
        _a("me_epp", "exclusiva", None, "", "PARTICIPAÇÃO EXCLUSIVA"),
        _a("prazo_processo", "sessao", None, "", "DATA DA SESSÃO PÚBLICA: 23/03/2026 ÀS 08H00M"),
        _a("criterio_julgamento", "menor_preco", None, "", "CRITÉRIO DE JULGAMENTO: menor preço"),
        _a("modo_disputa", "aberto", None, "", "MODO DE DISPUTA: aberto"),
    ],
    "orcamento-sigiloso": [
        _a(
            "valor_estimado",
            "sigiloso",
            None,
            "",
            "O custo estimado da contratação possui caráter sigiloso e será tornado público ",
            "apenas e imediatamente após o julgamento das propostas.",
        ),
    ],
    "plano-de-trabalho-nao-e-mobilizacao": [],
    "pagamento-repetido-no-termo": [
        _a(
            "pagamento",
            "após o recebimento da nota fiscal",
            30,
            "dias",
            "O pagamento será efetuado no prazo de até 30 (trinta) dias, a contar do primeiro ",
            "dia útil após o recebimento da Nota Fiscal/Fatura",
        ),
    ],
}

_MARCADOR = re.compile(r"\[\[pagina \d+\]\]")


class Fixo:
    """Devolve sempre os mesmos achados: os que estão no texto de cada pedido (sem os
    marcadores de página, como o modelo copiaria um trecho que atravessa a quebra)."""

    def __init__(self, achados: list[dict[str, object]]) -> None:
        self.achados = achados

    def gerar(self, pedido: Pedido) -> Resposta:
        texto = " ".join(_MARCADOR.sub(" ", pedido.texto).split())
        presentes = [a for a in self.achados if " ".join(str(a["trecho"]).split()) in texto]
        corpo = json.dumps({"achados": presentes}, ensure_ascii=False)
        return Resposta(texto=corpo, tokens_entrada=1, tokens_saida=1, latencia_ms=1)


def _armadilhas() -> dict[str, CasoEval]:
    return {c.nome: c for c in ler_casos(EVALS) if c.esperado}


def test_toda_armadilha_tem_resposta_ideal() -> None:
    assert set(IDEAIS) == set(_armadilhas())


# Armadilhas em que a falha é do código, não do modelo (`limite_conhecido` começa com
# "código"): nem a resposta ideal passa. Quem corrigir o código vê este teste falhar e tira o
# limite do caso. Valor: o pedaço da falha que o código causa.
LIMITES_DO_CODIGO = {
    "consorcio-art14-sem-clausula": "consorcio: 1 > 0",
    "consorcio-art14-e-consorcio-publico": "consorcio: 1 > 0",
    "consorcio-vedado-com-soma-condicional": "soma_em_consorcio: 2 > 0",
    "sessao-hora-sem-minutos": "hora=None",
    "orcamento-sigiloso": "orcamento_sigiloso: 0 < 1",
}


def test_limites_do_codigo_batem_com_os_casos() -> None:
    marcados = {n for n, c in _armadilhas().items() if c.limite_conhecido}
    assert marcados == set(LIMITES_DO_CODIGO)
    assert all(_armadilhas()[n].limite_conhecido.startswith("código") for n in marcados)


def _conferir(nome: str, achados: list[dict[str, object]]) -> list[str]:
    caso = _armadilhas()[nome]
    extracao = extrair_exigencias(caso.paginas, Fixo(achados), MODELO, CONFIG, None)
    return conferir_caso(caso, extracao.exigencias)


@pytest.mark.parametrize("nome", sorted(IDEAIS))
def test_resposta_ideal_passa(nome: str) -> None:
    falhas = _conferir(nome, IDEAIS[nome])
    if nome in LIMITES_DO_CODIGO:
        assert len(falhas) == 1 and LIMITES_DO_CODIGO[nome] in falhas[0], falhas
    else:
        assert falhas == []


@pytest.mark.parametrize("nome", sorted(IDEAIS))
def test_resposta_vazia_so_passa_nos_negativos(nome: str) -> None:
    """Negativo (o ideal é não devolver nada) passa com a resposta vazia; positivo falha. O
    negativo com limite do código falha mesmo vazio: o achado errado vem do código."""
    falhas = _conferir(nome, [])
    esperado_falhar = bool(IDEAIS[nome]) or nome in LIMITES_DO_CODIGO
    assert bool(falhas) == esperado_falhar, falhas


def test_conjunto_casos_roda_so_a_bateria(tmp_path: Path) -> None:
    """`--conjunto casos`: só os casos, nenhum edital do corpus (barato a cada troca de prompt)."""
    raiz = tmp_path / "evals"
    shutil.copytree(EVALS / "casos", raiz / "casos")
    shutil.copytree(EVALS / "gabarito", raiz / "gabarito")
    shutil.copytree(EVALS / "textos", raiz / "textos")
    provedor = Fixo([])
    relatorio = avaliar(raiz, provedor, MODELO, CONFIG, "casos", replay=False)
    assert set(relatorio.casos) == {c.nome for c in ler_casos(EVALS)}
    assert relatorio.editais_medidos == 0 and relatorio.por_campo == {}


def test_cli_aceita_conjunto_casos(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from radar import cli

    raiz = tmp_path / "evals"
    shutil.copytree(EVALS / "casos", raiz / "casos")
    resultado = CliRunner().invoke(
        cli.app, ["avaliar", "rodar", "--conjunto", "casos", "--raiz", str(raiz)]
    )
    # Replay sem respostas gravadas: sai com erro pelas ausentes, não pela opção.
    assert "--conjunto ajuste|teste|todos" not in resultado.output
    assert "respostas ausentes" in resultado.output
