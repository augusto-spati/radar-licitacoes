"""Ordem da fila do `analisar` quando a versão do prompt muda."""

from decimal import Decimal

from radar.cli import _reanalise_que_ganha_primeiro
from radar.editais import EditalResumo


def _edital(
    id_na_fonte: str,
    fonte: str = "pncp",
    valor: Decimal | None = Decimal("100000"),
    municipio: str | None = "Holambra",
) -> EditalResumo:
    return EditalResumo(
        fonte=fonte,
        id_na_fonte=id_na_fonte,
        objeto="obj",
        orgao_nome="org",
        uf="PR",
        municipio=municipio,
        modalidade_id=None,
        modalidade_nome="m",
        valor_estimado=valor,
        data_encerramento_proposta=None,
        link_origem=None,
        linhas=[],
        veredito=None,
        motivo_verificar=None,
        primeiro_visto_em=None,
        triagem=None,
        prazo_a_confirmar=False,
    )


def test_reanalise_de_quem_ja_tem_valor_e_municipio_vai_para_o_fim() -> None:
    candidatos = [
        _edital("completo-velho"),
        _edital("novo"),
        _edital("OE-1/26", fonte="sanepar", valor=None, municipio=None),
        _edital("sem-municipio-velho", municipio=None),
        _edital("valor-zero-velho", valor=Decimal(0)),
        _edital("completo-velho-2"),
    ]
    desatualizados = {
        ("pncp", "completo-velho"),
        ("sanepar", "OE-1/26"),
        ("pncp", "sem-municipio-velho"),
        ("pncp", "valor-zero-velho"),
        ("pncp", "completo-velho-2"),
    }

    ordem = [e.id_na_fonte for e in _reanalise_que_ganha_primeiro(candidatos, desatualizados)]

    assert ordem == [
        "novo",
        "OE-1/26",
        "sem-municipio-velho",
        "valor-zero-velho",
        "completo-velho",
        "completo-velho-2",
    ]


def test_sem_desatualizados_a_ordem_nao_muda() -> None:
    candidatos = [_edital("b"), _edital("a"), _edital("c", valor=None)]
    assert _reanalise_que_ganha_primeiro(candidatos, set()) == candidatos
