"""Contenção dos campos da IA sem acerto medido (`[campos_medidos]` de config/ia.toml): o que
não tem acerto medido não aparece como fato, não elimina o edital e não sustenta ponto
contestável firme."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from radar.analise import (
    AnaliseEdital,
    AnaliseLida,
    Exigencias,
    ItemRisco,
    PrazoProcesso,
    ler_campos_medidos,
)
from radar.analise.comparacao import comparar
from radar.analise.contestaveis import (
    TEXTO_NAO_MEDIDO,
    Catalogo,
    DadosEdital,
    avaliar,
    carregar_catalogo,
)
from radar.analise.exigencias import CAMPOS
from radar.analise.medicao import CHAVE_PERCENTUAL, TODOS, chave_do_campo, medido
from radar.analise.perfil import IndicesPerfil, Perfil
from radar.api.modelos import analise_out

RAIZ = Path(__file__).resolve().parents[2]
MEDIDOS = ler_campos_medidos(RAIZ / "config" / "ia.toml")
# Para testar o mecanismo da contenção com campos ainda reais do PR #72: o registro sem os três
# liberados em 01/12/2026 (índices, qualificação do profissional e subcontratação).
CONTENCAO = MEDIDOS - {"subcontratacao", "qualificacao_pessoal", "indice_contabil"}
# Os 12 campos novos do PR #72 e o capital/PL em %: nenhum tem acerto medido.
NOVOS = {
    "subcontratacao",
    "qualificacao_pessoal",
    "indice_contabil",
    "pagamento",
    "penalidade",
    "mobilizacao",
    "exigencia_operacional",
    "reajuste",
    "criterio_julgamento",
    "modo_disputa",
    "prazo_processo",
    "bdi_referencia",
    CHAVE_PERCENTUAL,
}
HOJE = date(2026, 11, 30)


def _perfil(**extras: object) -> Perfil:
    base: dict[str, object] = dict(
        porte="demais",
        capital_social=Decimal("1000000"),
        patrimonio_liquido=Decimal("1500000"),
        garantia_maxima_percentual=Decimal("5"),
        faz_visita_tecnica=True,
        depende_de_consorcio=True,
        documentos=[],
    )
    return Perfil.model_validate({**base, **extras})


# --- Registro --------------------------------------------------------------------------------


def test_registro_do_repositorio_contem_os_campos_novos() -> None:
    assert NOVOS <= TODOS
    # 01/12/2026: os três medidos contra o gabarito arbitrado e aprovados pelo Augusto.
    liberados = {"subcontratacao", "qualificacao_pessoal", "indice_contabil"}
    assert liberados <= MEDIDOS
    assert not (NOVOS - liberados) & MEDIDOS
    # Antigos que decidem o veredito há tempo, com guardas: ficam como dado firme.
    assert {"atestado_tecnico", "capital_social_minimo", "consorcio", "me_epp"} <= MEDIDOS
    # Antigos que não decidem o veredito: contidos (na dúvida, conter).
    assert not {"prazo_execucao", "valor_estimado", "municipio_execucao"} & MEDIDOS


def test_registro_recusa_nome_desconhecido_e_sem_secao_contem_tudo(tmp_path: Path) -> None:
    errado = tmp_path / "errado.toml"
    errado.write_text('[campos_medidos]\nmedidos = ["consorcio", "consorsio"]\n', "utf-8")
    with pytest.raises(ValueError, match="consorsio"):
        ler_campos_medidos(errado)
    sem_secao = tmp_path / "sem.toml"
    sem_secao.write_text('regiao = "us-east-2"\n', "utf-8")
    assert ler_campos_medidos(sem_secao) == frozenset()


@pytest.mark.parametrize(
    ("campo", "exigencias", "chave"),
    [
        ("indice_lg", None, "indice_contabil"),
        ("atestados", None, "atestado_tecnico"),
        ("documentos", None, "documento_habilitacao"),
        ("garantia_proposta_percentual", None, "garantia_proposta"),
        ("prazo_execucao_dias", None, "prazo_execucao"),
        ("patrimonio_liquido_minimo", {"patrimonio_liquido_minimo": {"percentual": None}},
         "patrimonio_liquido_minimo"),
        ("patrimonio_liquido_minimo", {"patrimonio_liquido_minimo": {"percentual": "15"}},
         CHAVE_PERCENTUAL),
        ("pagamento", None, "pagamento"),
    ],
)  # fmt: skip
def test_chave_do_campo(campo: str, exigencias: dict[str, Any] | None, chave: str) -> None:
    assert chave_do_campo(campo, exigencias) == chave
    assert chave in TODOS and set(CAMPOS) < TODOS


# --- Veredito ------------------------------------------------------------------------------


def test_subcontratacao_vedada_nao_elimina_sem_acerto_medido() -> None:
    exigencias = Exigencias.model_validate(
        {"subcontratacao": {"valor": "vedada", "trecho": "t", "pagina": 1}}
    )
    perfil = _perfil(subcontratacao_percentual=Decimal("20"))

    contida = comparar(exigencias, perfil, False, medidos=CONTENCAO)
    [item] = contida.itens
    assert (item.situacao, item.medido, contida.veredito) == ("verificar", False, "verificar")
    assert "ainda sem acerto medido" in item.motivo
    # Com o campo medido, a regra de sempre: vedada elimina.
    assert comparar(exigencias, perfil, False, medidos=TODOS).veredito == "inapto"


def test_indice_fora_do_limite_e_pl_em_percentual_ficam_em_verificar() -> None:
    exigencias = Exigencias.model_validate(
        {
            "indices_contabeis": [
                {"indice": "lg", "operador": ">=", "numero": "1.5", "trecho": "t", "pagina": 1}
            ],
            "patrimonio_liquido_minimo": {
                "numero": "2000000",
                "percentual": "20",
                "trecho": "PL de 20% do valor estimado",
                "pagina": 2,
            },
        }
    )
    perfil = _perfil(depende_de_consorcio=False, indices_contabeis=IndicesPerfil(lg=Decimal("1")))

    assert comparar(exigencias, perfil, False, medidos=TODOS).veredito == "inapto"
    contida = comparar(exigencias, perfil, False, medidos=CONTENCAO)
    assert contida.veredito == "verificar"
    assert {(i.campo, i.situacao, i.medido) for i in contida.itens} == {
        ("patrimonio_liquido_minimo", "verificar", False),
        ("indice_lg", "verificar", False),
    }


def test_campo_medido_continua_decidindo_e_atende_nao_muda() -> None:
    exigencias = Exigencias.model_validate(
        {
            "consorcio": {"valor": "vedado", "trecho": "É vedado o consórcio.", "pagina": 1},
            "subcontratacao": {"valor": "permitida", "trecho": "t", "pagina": 2},
        }
    )
    comparacao = comparar(exigencias, _perfil(subcontratacao_percentual=Decimal("0")), False,
                          medidos=CONTENCAO)  # fmt: skip
    situacoes = {i.campo: (i.situacao, i.medido) for i in comparacao.itens}
    assert situacoes == {"consorcio": ("nao_atende", True), "subcontratacao": ("atende", False)}
    assert comparacao.veredito == "inapto"


def test_registro_padrao_vem_do_config_ia() -> None:
    exigencias = Exigencias.model_validate(
        {"subcontratacao": {"valor": "vedada", "trecho": "t", "pagina": 1}}
    )
    perfil = _perfil(subcontratacao_percentual=Decimal("20"))
    # Desde 01/12/2026 a subcontratação é medida: vedada com o perfil precisando de 20% elimina.
    assert comparar(exigencias, perfil, False).veredito == "inapto"


# --- Pontos contestáveis ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def catalogo() -> Catalogo:
    return carregar_catalogo(RAIZ / "config" / "catalogo_contestaveis.toml")


EDITAL = DadosEdital(
    fonte="pncp",
    orgao_nome="Prefeitura de Exemplo",
    valor_estimado=Decimal("1000000"),
    data_abertura=datetime(2026, 12, 20, 9),
    data_encerramento=datetime(2026, 12, 20, 9),
)


@pytest.mark.parametrize(
    ("exigencias", "id_ponto"),
    [
        (
            {"indices_contabeis": [
                {"indice": "lc", "operador": ">=", "numero": "2.5", "trecho": "LC >= 2.5",
                 "pagina": 14}
            ]},
            "indices-contabeis-extremos",
        ),
        (
            {"qualificacao_pessoal": [
                {"valor": "vinculo_profissional", "pagina": 8,
                 "trecho": "o vínculo do responsável técnico deverá ser comprovado por CTPS"}
            ]},
            "vinculo-empregaticio",
        ),
        (
            {"patrimonio_liquido_minimo": {
                "numero": None, "percentual": "15", "pagina": 3,
                "trecho": "Patrimônio líquido não inferior a 15% (quinze por cento) do valor"
                " estimado."
            }},
            "capital-pl-acima-10",
        ),
    ],
)  # fmt: skip
def test_ponto_de_campo_sem_acerto_medido_vira_hipotese(
    catalogo: Catalogo, exigencias: dict[str, Any], id_ponto: str
) -> None:
    [firme] = [p for p in avaliar(exigencias, EDITAL, catalogo, HOJE, TODOS).pontos]
    assert (firme.id, firme.condicional) == (id_ponto, False)

    [contido] = avaliar(exigencias, EDITAL, catalogo, HOJE, CONTENCAO).pontos
    assert (contido.id, contido.condicional, contido.forca) == (id_ponto, True, "fraca")
    assert contido.fundamentos == [] and "ainda não tem acerto medido" in contido.resumo
    # Texto de hipótese: sem pedido, sem lacuna de fato e sem o título da hipótese da proposta.
    assert contido.argumento == TEXTO_NAO_MEDIDO
    assert "Requer" not in contido.argumento and "(não informado)" not in contido.argumento
    assert "proposta" not in contido.titulo and "conferir" in contido.titulo.lower()


def test_ponto_de_campo_medido_continua_firme(catalogo: Catalogo) -> None:
    exigencias = {
        "patrimonio_liquido_minimo": {
            "numero": "200000",
            "trecho": "Patrimônio líquido mínimo de R$ 200.000,00",
            "pagina": 3,
        }
    }
    [ponto] = avaliar(exigencias, EDITAL, catalogo, HOJE, CONTENCAO).pontos
    assert (ponto.id, ponto.condicional) == ("capital-pl-acima-10", False)


# --- API -----------------------------------------------------------------------------------


def _lida(exigencias: Exigencias, comparacao: dict[str, Any], veredito: str) -> AnaliseLida:
    analise = AnaliseEdital(
        fonte="pncp",
        id_na_fonte="1-1-1/2026",
        modelo="m",
        versao_prompt="v",
        hash_documentos="h",
        veredito=veredito,
        incompleta=False,
        exigencias=exigencias.model_dump(mode="json"),
        comparacao=comparacao,
        criada_em=datetime(2026, 11, 29, 12, tzinfo=UTC),
    )
    return AnaliseLida(analise=analise, documentos=[])


def test_api_contem_a_analise_gravada_antes_do_registro() -> None:
    """Análise gravada com `nao_atende` de campo sem acerto medido (sem `medido` no JSON): a
    API já devolve `verificar`, sem esperar o `radar recomparar`."""
    exigencias = Exigencias.model_validate(
        {
            "subcontratacao": {"valor": "vedada", "trecho": "t", "pagina": 1},
            "riscos": [ItemRisco(campo="pagamento", trecho="medição mensal", pagina=2)],
            "prazos_processo": [PrazoProcesso(tipo="sessao", trecho="sessão", pagina=2)],
        }
    )
    item = {
        "campo": "subcontratacao",
        "situacao": "nao_atende",
        "exigido": "vedada",
        "perfil": "subcontrata 20% do contrato",
        "motivo": "subcontratação vedada",
        "trecho": "t",
        "pagina": 1,
    }
    saida = analise_out(_lida(exigencias, {"itens": [item]}, "inapto"), CONTENCAO)

    assert saida.veredito == "verificar"
    [contido] = saida.itens
    assert (contido.situacao, contido.medido) == ("verificar", False)
    assert [r.medido for r in saida.riscos] == [False]
    assert [p.medido for p in saida.prazos_processo] == [False]


def test_api_mantem_inapto_de_campo_medido() -> None:
    exigencias = Exigencias.model_validate(
        {"consorcio": {"valor": "vedado", "trecho": "É vedado o consórcio.", "pagina": 1}}
    )
    item = {
        "campo": "consorcio",
        "situacao": "nao_atende",
        "exigido": "vedado",
        "perfil": "depende de consórcio",
        "motivo": "consórcio vedado",
        "trecho": "É vedado o consórcio.",
        "pagina": 1,
    }
    saida = analise_out(_lida(exigencias, {"itens": [item]}, "inapto"), CONTENCAO)
    assert saida.veredito == "inapto" and saida.itens[0].medido is True
    assert medido("consorcio", CONTENCAO)


def test_atende_de_campo_sem_acerto_medido_nao_leva_a_apto() -> None:
    """Índice e subcontratação que a IA leu como `atende`: o item fica `atende` (a conferir),
    mas o veredito é `verificar`; com os campos medidos, `apto`."""
    exigencias = Exigencias.model_validate(
        {
            "indices_contabeis": [
                {"indice": "lg", "operador": ">=", "numero": "1", "trecho": "t", "pagina": 1}
            ],
            "subcontratacao": {"valor": "permitida", "trecho": "t", "pagina": 2},
        }
    )
    perfil = _perfil(
        subcontratacao_percentual=Decimal("0"), indices_contabeis=IndicesPerfil(lg=Decimal("2"))
    )
    contida = comparar(exigencias, perfil, False, medidos=CONTENCAO)
    assert {(i.campo, i.situacao, i.medido) for i in contida.itens} == {
        ("indice_lg", "atende", False),
        ("subcontratacao", "atende", False),
    }
    assert contida.veredito == "verificar"
    assert comparar(exigencias, perfil, False, medidos=TODOS).veredito == "apto"


def test_informativo_nao_medido_nao_tira_o_apto() -> None:
    exigencias = Exigencias.model_validate(
        {"prazo_execucao_dias": {"numero": "180", "trecho": "180 dias", "pagina": 1}}
    )
    comparacao = comparar(exigencias, _perfil(), False, medidos=CONTENCAO)
    assert [(i.situacao, i.medido) for i in comparacao.itens] == [("informativo", False)]
    assert comparacao.veredito == "apto"


def test_api_tira_o_apto_gravado_por_campo_sem_acerto_medido() -> None:
    exigencias = Exigencias.model_validate(
        {"subcontratacao": {"valor": "permitida", "trecho": "t", "pagina": 1}}
    )
    item = {
        "campo": "subcontratacao",
        "situacao": "atende",
        "exigido": "permitida",
        "perfil": "não subcontrata",
        "motivo": "sem impedimento",
        "trecho": "t",
        "pagina": 1,
    }
    saida = analise_out(_lida(exigencias, {"itens": [item]}, "apto"), CONTENCAO)
    assert saida.veredito == "verificar" and saida.itens[0].situacao == "atende"
    assert analise_out(_lida(exigencias, {"itens": [item]}, "apto"), TODOS).veredito == "apto"


def test_prazo_de_impugnacao_lido_pela_ia_nao_vira_limite_nem_ja_passou(
    catalogo: Catalogo,
) -> None:
    """A IA leu um limite já vencido (pode ser a data de publicação): sem acerto medido, o
    limite é o legal e a data lida vai à parte, a conferir."""
    exigencias = {
        "prazos_processo": [
            {"tipo": "impugnacao", "data": "2026-11-25", "trecho": "até 25/11/2026", "pagina": 2}
        ]
    }
    medido_ = avaliar(exigencias, EDITAL, catalogo, HOJE, TODOS).prazo
    assert (medido_.origem, medido_.vencido, medido_.data_limite) == (
        "edital",
        True,
        date(2026, 11, 25),
    )
    assert medido_.limite_lido_a_conferir is None

    contido = avaliar(exigencias, EDITAL, catalogo, HOJE, CONTENCAO).prazo
    assert contido.origem == "lei" and contido.vencido is False
    assert contido.data_limite is not None and contido.data_limite > HOJE
    assert contido.limite_lido_a_conferir == date(2026, 11, 25)
    assert contido.evidencia is not None and contido.evidencia.trecho == "até 25/11/2026"
    assert "ainda não tem acerto medido" in contido.aviso


def test_capital_em_reais_sobre_valor_lido_pela_ia_vira_hipotese(catalogo: Catalogo) -> None:
    """O valor estimado que a IA leu (a fonte não publica) não sustenta a razão firme."""
    exigencias = {
        "patrimonio_liquido_minimo": {
            "numero": "200000",
            "trecho": "Patrimônio líquido mínimo de R$ 200.000,00",
            "pagina": 3,
        }
    }
    da_ia = replace(EDITAL, valor_do_edital=True)
    [firme] = avaliar(exigencias, EDITAL, catalogo, HOJE, CONTENCAO).pontos
    [contido] = avaliar(exigencias, da_ia, catalogo, HOJE, CONTENCAO).pontos
    assert (firme.condicional, contido.condicional) == (False, True)
    assert contido.argumento == TEXTO_NAO_MEDIDO and contido.fundamentos == []
    medido_ = avaliar(exigencias, da_ia, catalogo, HOJE, CONTENCAO | {"valor_estimado"}).pontos
    assert [p.condicional for p in medido_] == [False]
