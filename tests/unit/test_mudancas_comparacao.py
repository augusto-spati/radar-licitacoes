"""Comparação pura do edital gravado com o coletado (sem banco)."""

from datetime import datetime
from decimal import Decimal

import pytest

from radar.editais.mudancas import (
    anexos_mudaram,
    diferencas,
    documentos_novos,
    tipo_documento,
)

BASE = {
    "situacao_normalizada": "aberta",
    "data_encerramento_proposta": datetime(2026, 12, 10, 9),
    "data_abertura_proposta": None,
    "situacao_original": "Abertura",
    "valor_estimado": Decimal("1000.50"),
    "objeto": "Pesquisa de vazamentos",
    "modalidade_nome": "Licitação Eletrônica",
}


def test_igual_nao_gera_diferenca() -> None:
    assert diferencas(BASE, dict(BASE)) == []


def test_espacos_e_escala_do_decimal_nao_contam() -> None:
    novo = BASE | {"objeto": "  Pesquisa   de vazamentos ", "valor_estimado": Decimal("1000.500")}
    assert diferencas(BASE, novo) == []


def test_data_adiada_vira_texto_iso() -> None:
    novo = BASE | {"data_encerramento_proposta": datetime(2026, 12, 22, 9, 30)}
    (dif,) = diferencas(BASE, novo)
    assert (dif.campo, dif.valor_anterior, dif.valor_novo) == (
        "data_encerramento_proposta",
        "2026-12-10T09:00:00",
        "2026-12-22T09:30:00",
    )


def test_situacao_valor_e_modalidade() -> None:
    novo = BASE | {
        "situacao_original": "Suspensa",
        "valor_estimado": None,
        "modalidade_nome": "Pregão",
    }
    campos = {d.campo: (d.valor_anterior, d.valor_novo) for d in diferencas(BASE, novo)}
    assert campos == {
        "situacao": ("Abertura", "Suspensa"),
        "valor_estimado": ("1000.5", None),
        "modalidade": ("Licitação Eletrônica", "Pregão"),
    }


def test_documento_novo_pelo_id() -> None:
    antes = [{"nome": "Edital.pdf", "id": "a1"}]
    depois = [*antes, {"nome": "Adendo 01 - Republicação.pdf", "id": "a2"}]
    (dif,) = documentos_novos(antes, depois)
    assert (dif.campo, dif.valor_novo, dif.tipo_documento) == (
        "documento_novo",
        "Adendo 01 - Republicação.pdf",
        "adendo",
    )
    assert anexos_mudaram(antes, depois)


def test_sem_lista_antiga_ou_lista_nova_vazia_nao_compara() -> None:
    depois = [{"nome": "Edital.pdf", "id": "a1"}]
    assert documentos_novos(None, depois) == []
    assert not anexos_mudaram(None, depois)
    assert documentos_novos(depois, None) == []
    assert not anexos_mudaram(depois, None)
    # Lista vazia de verdade (vinda do detalhe) é referência: o anexo seguinte é novo.
    assert [d.valor_novo for d in documentos_novos([], depois)] == ["Edital.pdf"]


@pytest.mark.parametrize(
    ("nome", "tipo"),
    [
        ("Resposta ao pedido de impugnação 01.pdf", "resposta"),
        ("ESCLARECIMENTO 02.pdf", "resposta"),
        ("Errata do edital.pdf", "errata"),
        ("Edital retificado.pdf", "retificacao"),
        ("Adendo 1.pdf", "adendo"),
        ("Edital republicado.pdf", "republicacao"),
        ("Planilha orçamentária.xlsx", None),
    ],
)
def test_tipo_documento(nome: str, tipo: str | None) -> None:
    assert tipo_documento(nome) == tipo


@pytest.mark.parametrize(
    "nome",
    [
        "Impugnação - Empresa X.pdf",
        "Estudo de recursos hídricos.pdf",
        "Diário Oficial da República.pdf",
        "Edital.pdf",
    ],
)
def test_tipo_documento_sem_falso_casamento(nome: str) -> None:
    assert tipo_documento(nome) is None


def test_resposta_a_impugnacao_e_decisao_sao_resposta() -> None:
    assert tipo_documento("Decisão sobre a impugnação.pdf") == "resposta"
    assert tipo_documento("Resposta_impugnacao_01.pdf") == "resposta"


def test_situacao_compara_sem_caixa_nem_acento_e_pela_normalizada() -> None:
    antes = BASE | {"situacao_original": "Em Análise", "situacao_normalizada": "aberta"}
    assert diferencas(antes, antes | {"situacao_original": "em analise"}) == []
    (dif,) = diferencas(antes, antes | {"situacao_normalizada": "em_julgamento"})
    assert dif.campo == "situacao" and not dif.relevante


@pytest.mark.parametrize(
    ("de", "para", "relevante"),
    [
        (("Abertura", "aberta"), ("Julgamento", "em_julgamento"), False),
        (("Julgamento", "em_julgamento"), ("Encerrada", "encerrada"), False),
        (("Abertura", "aberta"), ("Suspensa", "outra"), True),
        (("Abertura", "aberta"), ("Revogada", "encerrada"), True),
        (("Abertura", "aberta"), ("Adiada", "aberta"), True),
        (("saiu da lista", "encerrada"), ("Abertura", "aberta"), True),
    ],
)
def test_relevancia_da_situacao(
    de: tuple[str, str], para: tuple[str, str], relevante: bool
) -> None:
    antes = BASE | {"situacao_original": de[0], "situacao_normalizada": de[1]}
    depois = BASE | {"situacao_original": para[0], "situacao_normalizada": para[1]}
    (dif,) = diferencas(antes, depois)
    assert dif.relevante is relevante


def test_demais_campos_sao_relevantes() -> None:
    novo = BASE | {"valor_estimado": Decimal("1"), "objeto": "Outro"}
    assert all(d.relevante for d in diferencas(BASE, novo))


def test_prazo_que_chega_atrasado_nao_acende() -> None:
    sem_prazo = BASE | {"data_encerramento_proposta": None}
    (dif,) = diferencas(sem_prazo, BASE)
    assert dif.campo == "data_encerramento_proposta" and dif.valor_anterior is None
    assert not dif.relevante
    (removido,) = diferencas(BASE, sem_prazo)
    assert removido.relevante
