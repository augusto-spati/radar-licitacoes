"""Dossiê de concorrência do edital (`HistoricoOrgao.concorrencia`). Nomes e CNPJs fictícios."""

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from radar.editais import (
    Concorrencia,
    Criterios,
    ResultadoBusca,
    ResultadoExterno,
    historico_do_edital,
)
from radar.editais.modelos import Edital

FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 11, 27, 12, 0, tzinfo=FUSO)
CRITERIOS = Criterios(
    linhas={"perdas": ["hidrometro"], "redes": ["rede de agua"]}, ufs=["SP", "PE"], modalidades=[6]
)
ORGAO = "11111111000111"
OUTRO = "22222222000122"
ALFA = ("33333333000133", "Alfa Saneamento Ficticia")
BETA = ("44444444000144", "Beta Obras Ficticia")
GAMA = ("55555555000155", "Gama Hidro Ficticia")


def _caso(
    sessao: Session,
    id_na_fonte: str,
    vencedor: tuple[str | None, str] | None = ALFA,
    objeto: str = "Troca de hidrometro",
    cnpj: str = OUTRO,
    uf: str = "SP",
    valor: str = "1000000",
    desconto: str | None = "0.20",
    situacao: str = "homologada",
    dias: int = 30,
) -> None:
    sessao.add(
        Edital(
            fonte="pncp",
            id_na_fonte=id_na_fonte,
            objeto=objeto,
            orgao_cnpj=cnpj,
            orgao_nome=f"Órgão {cnpj[:2]}",
            uf=uf,
            modalidade_id=6,
            modalidade_nome="Pregão",
            situacao_original="x",
            situacao_normalizada="encerrada",
            valor_estimado=Decimal(valor),
            data_encerramento_proposta=AGORA.replace(tzinfo=None) - timedelta(days=dias),
            data_atualizacao=AGORA.replace(tzinfo=None),
            bruto={},
        )
    )
    sessao.flush()
    if situacao == "sem_resultado":
        return
    homologado = Decimal(valor) * (1 - Decimal(desconto or 0))
    sessao.add(
        ResultadoBusca(
            fonte="pncp",
            id_na_fonte=id_na_fonte,
            buscado_em=AGORA,
            itens=1,
            situacao=situacao,
            desconto=None if desconto is None else Decimal(desconto),
            valor_estimado_considerado=Decimal(valor),
            valor_homologado_considerado=homologado if vencedor else None,
            vencedor_ni=None if vencedor is None else vencedor[0],
            vencedor_nome=None if vencedor is None else vencedor[1],
            vencedor_porte=None if vencedor is None else "EPP",
        )
    )
    sessao.flush()


def _alvo(sessao: Session, valor: str = "1000000", objeto: str = "Troca de hidrometro") -> None:
    _caso(
        sessao, "alvo", objeto=objeto, cnpj=ORGAO, valor=valor, dias=-10, situacao="sem_resultado"
    )


def _dossie(sessao: Session, id_na_fonte: str = "alvo") -> Concorrencia:
    historico = historico_do_edital(sessao, CRITERIOS, "pncp", id_na_fonte, AGORA)
    assert historico is not None
    assert historico.concorrencia is not None
    return historico.concorrencia


def test_concorrentes_na_linha_uf_e_faixa_de_valor(sessao: Session) -> None:
    _alvo(sessao)
    _caso(sessao, "a1", ALFA, desconto="0.10", dias=200)
    _caso(sessao, "a2", ALFA, desconto="0.30", dias=100, valor="600000")
    _caso(sessao, "a3", ALFA, desconto="0.90", situacao="parcial", dias=50, valor="1400000")
    _caso(sessao, "b1", BETA, desconto="0.25", dias=20)
    # Fora: outra UF, valor fora de ±50%, outra linha, sem vencedor, mais de 24 meses.
    _caso(sessao, "uf", GAMA, uf="PE")
    _caso(sessao, "caro", GAMA, valor="1600000")
    _caso(sessao, "barato", GAMA, valor="400000")
    _caso(sessao, "rede", GAMA, objeto="Obra de rede de agua")
    _caso(sessao, "deserta", None, situacao="deserta", desconto=None)
    _caso(sessao, "velho", GAMA, dias=800)

    dossie = _dossie(sessao)

    assert (dossie.linhas, dossie.uf) == (["perdas"], "SP")
    assert (dossie.valor_minimo, dossie.valor_maximo) == (
        Decimal("500000.00"),
        Decimal("1500000.00"),
    )
    assert (dossie.amostras, dossie.poucas_amostras) == (4, False)
    assert [(c.nome, c.vitorias) for c in dossie.concorrentes] == [
        (ALFA[1], 3),
        (BETA[1], 1),
    ]
    alfa = dossie.concorrentes[0]
    # O desconto da parcial é provisório: fica fora da mediana e do último contrato.
    assert alfa.desconto_mediano == Decimal("0.2000")
    assert (alfa.ultimo.id_publico, alfa.ultimo.desconto) == ("pncp~a3", None)
    assert alfa.ultimo.orgao_nome == "Órgão 22"
    assert alfa.ultimo.origem == "PNCP"


def test_poucas_amostras_e_edital_sem_valor(sessao: Session) -> None:
    _alvo(sessao, valor="0")
    _caso(sessao, "a1", ALFA, valor="9000000")
    _caso(sessao, "pf1", (None, "Pessoa física"))
    _caso(sessao, "pf2", (None, "Pessoa física"))

    dossie = _dossie(sessao)

    # Sem valor no edital, qualquer valor serve; pessoa física conta na amostra, não na lista.
    assert (dossie.valor_minimo, dossie.valor_maximo) == (None, None)
    assert (dossie.amostras, dossie.poucas_amostras) == (3, False)
    assert [c.nome for c in dossie.concorrentes] == [ALFA[1]]


def test_amostra_pequena_e_marcada(sessao: Session) -> None:
    _alvo(sessao)
    _caso(sessao, "a1", ALFA, dias=10)
    _caso(sessao, "b1", BETA, dias=60)

    dossie = _dossie(sessao)

    assert (dossie.amostras, dossie.poucas_amostras) == (2, True)
    # Empate em vitórias: primeiro quem ganhou por último.
    assert [c.nome for c in dossie.concorrentes] == [ALFA[1], BETA[1]]


def test_incumbente_e_concentracao_do_orgao(sessao: Session) -> None:
    _alvo(sessao)
    _caso(sessao, "o1", BETA, cnpj=ORGAO, dias=300, valor="5000000")
    _caso(sessao, "o2", BETA, cnpj=ORGAO, dias=200)
    _caso(sessao, "o3", GAMA, cnpj=ORGAO, dias=100)
    # Mais recente, mas de outra linha: entra na concentração, não é o incumbente.
    _caso(sessao, "o4", ALFA, cnpj=ORGAO, dias=10, objeto="Obra de rede de agua")
    # Mais recente sem vencedor: não conta.
    _caso(sessao, "o5", None, cnpj=ORGAO, dias=5, situacao="fracassada", desconto=None)

    dossie = _dossie(sessao)

    assert dossie.incumbente is not None
    assert dossie.incumbente.nome == GAMA[1]
    assert dossie.incumbente.contrato.id_publico == "pncp~o3"
    k = dossie.concentracao
    assert (k.amostras, k.maior_nome, k.poucas_amostras) == (4, BETA[1], False)
    assert k.maior_participacao == Decimal("0.5000")
    # (2/4)² + (1/4)² + (1/4)² = 0,375
    assert k.hhi == Decimal("0.3750")


def test_o_proprio_edital_nao_e_incumbente_nem_concorrente(sessao: Session) -> None:
    _caso(sessao, "alvo", ALFA, cnpj=ORGAO, dias=5)
    _caso(sessao, "o1", BETA, cnpj=ORGAO, dias=100)

    dossie = _dossie(sessao)

    assert dossie.incumbente is not None
    assert dossie.incumbente.nome == BETA[1]
    assert [c.nome for c in dossie.concorrentes] == [BETA[1]]
    # A concentração é o perfil do órgão: o próprio entra, como em "Quem vence".
    assert dossie.concentracao.amostras == 2


def test_orgao_sem_historico(sessao: Session) -> None:
    _alvo(sessao)

    dossie = _dossie(sessao)

    assert dossie.incumbente is None
    assert dossie.concorrentes == []
    k = dossie.concentracao
    assert (k.amostras, k.maior_nome, k.hhi, k.poucas_amostras) == (0, None, None, True)


def test_caso_do_tcepe_entra_no_dossie(sessao: Session) -> None:
    _caso(sessao, "alvo", None, cnpj=ORGAO, uf="PE", dias=-10, situacao="sem_resultado")
    sessao.add(
        ResultadoExterno(
            fonte="tce_pe",
            id_na_fonte="900",
            orgao_cnpj=OUTRO,
            orgao_nome="Companhia Ficticia",
            uf="PE",
            objeto="Substituicao de hidrometros",
            modalidade_nome="Licitação",
            numero="1/2026",
            linhas=["perdas"],
            data=AGORA.replace(tzinfo=None) - timedelta(days=40),
            data_resultado=AGORA - timedelta(days=30),
            situacao="homologada",
            valor_estimado=Decimal("900000"),
            valor_homologado=Decimal("720000"),
            desconto=Decimal("0.20"),
            vencedor_ni=GAMA[0],
            vencedor_nome=GAMA[1],
        )
    )
    sessao.flush()

    dossie = _dossie(sessao)

    assert [c.nome for c in dossie.concorrentes] == [GAMA[1]]
    ultimo = dossie.concorrentes[0].ultimo
    assert (ultimo.origem, ultimo.orgao_nome, ultimo.id_publico) == (
        "TCE-PE",
        "Companhia Ficticia",
        "tce_pe~900",
    )
