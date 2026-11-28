from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import null, select
from sqlalchemy.dialects import postgresql

from radar.editais import (
    CRITERIOS,
    ORDEM_PADRAO,
    Prioridade,
    criterios_disponiveis,
    resolver_prioridade,
)
from radar.editais.filtro import _ordenacao
from radar.editais.modelos import Edital


def test_ordem_padrao_e_a_dos_criterios():
    assert ORDEM_PADRAO == CRITERIOS == ("prazo", "aderencia", "valor", "local")


def test_disponiveis_dependem_do_perfil():
    assert criterios_disponiveis(False, None, None) == ("prazo",)
    assert criterios_disponiveis(True, "SP", Decimal("5000000")) == CRITERIOS
    assert criterios_disponiveis(False, "SP", None) == ("prazo", "local")


def test_sem_ordem_usa_os_disponiveis_na_ordem_padrao():
    prioridade = resolver_prioridade(None, True, None, Decimal("1"))
    assert prioridade.ordem == ("prazo", "aderencia", "valor")
    assert prioridade.valor_maximo_obra == Decimal("1")
    assert prioridade.uf_sede is None


def test_ordem_parcial_e_completada():
    prioridade = resolver_prioridade(["local"], True, "SP", Decimal("1"))
    assert prioridade.ordem == ("local", "prazo", "aderencia", "valor")
    assert prioridade.uf_sede == "SP"


@pytest.mark.parametrize(
    ("ordem", "mensagem"),
    [
        (["prazo", "prazo"], "critério repetido: prazo"),
        (["aderencia"], "critério indisponível: aderencia"),  # perfil de exemplo
        (["valor"], "critério indisponível: valor"),  # sem valor_maximo_obra
        (["peso"], "critério indisponível: peso"),
    ],
)
def test_ordem_invalida(ordem, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        resolver_prioridade(ordem, False, None, None)


def test_prioridade_padrao_e_so_prazo():
    assert Prioridade().ordem == ("prazo",)


def test_prioridade_recusa_local_sem_uf_sede():
    with pytest.raises(ValueError):
        Prioridade(ordem=("local",))


def test_prioridade_recusa_valor_sem_maximo():
    with pytest.raises(ValueError):
        Prioridade(ordem=("valor",))


@pytest.mark.parametrize("ordem", [("peso",), ("prazo", "prazo")])
def test_prioridade_recusa_desconhecido_e_repetido(ordem):
    with pytest.raises(ValueError):
        Prioridade(ordem=ordem)


def test_uf_e_valor_entram_como_parametros_ligados():
    agora = datetime(2026, 11, 26, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
    p = Prioridade(ordem=("local", "valor"), uf_sede="ZZ", valor_maximo_obra=Decimal("123.45"))
    compilado = (
        select(Edital.id_na_fonte)
        .order_by(*_ordenacao(p, agora, null()))
        .compile(dialect=postgresql.dialect())
    )
    assert "ZZ" not in str(compilado)
    assert "123.45" not in str(compilado)
    assert {"ZZ", Decimal("123.45")} <= set(compilado.params.values())
