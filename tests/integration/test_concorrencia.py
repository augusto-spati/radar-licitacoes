"""Dossiê de concorrência do edital (`HistoricoOrgao.concorrencia`). Dados fictícios."""

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from radar.editais import (
    Concorrencia,
    Criterios,
    HistoricoOrgao,
    ResultadoBusca,
    ResultadoExterno,
    ResultadoItem,
    historico_do_edital,
)
from radar.editais.filtro import obter_edital
from radar.editais.historico import _casos, _concorrencia, _proprios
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
GAMA = ("55555555000155", "Gama Hidro Ficticia Ltda")
PF = (None, "Pessoa física")
REDE = "Obra de rede de agua"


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
    bruto: dict[str, Any] | None = None,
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
            bruto=bruto or {},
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


def _alvo(sessao: Session, valor: str = "1000000", uf: str = "SP") -> None:
    _caso(sessao, "alvo", cnpj=ORGAO, uf=uf, valor=valor, dias=-10, situacao="sem_resultado")


def _externo(
    sessao: Session,
    id_na_fonte: str,
    vencedor: tuple[str | None, str],
    orgao: str = OUTRO,
    numero: str = "1/2026",
) -> None:
    sessao.add(
        ResultadoExterno(
            fonte="tce_pe",
            id_na_fonte=id_na_fonte,
            orgao_cnpj=orgao,
            orgao_nome="Companhia Ficticia",
            uf="PE",
            objeto="Substituicao de hidrometros",
            modalidade_nome="Licitação",
            numero=numero,
            linhas=["perdas"],
            data=AGORA.replace(tzinfo=None) - timedelta(days=40),
            data_resultado=AGORA - timedelta(days=30),
            situacao="homologada",
            valor_estimado=Decimal("900000"),
            valor_homologado=Decimal("720000"),
            desconto=Decimal("0.20"),
            vencedor_ni=vencedor[0],
            vencedor_nome=vencedor[1],
        )
    )
    sessao.flush()


def _historico(sessao: Session, fonte: str = "pncp", id_na_fonte: str = "alvo") -> HistoricoOrgao:
    historico = historico_do_edital(sessao, CRITERIOS, fonte, id_na_fonte, AGORA)
    assert historico is not None
    return historico


def _dossie(sessao: Session, fonte: str = "pncp", id_na_fonte: str = "alvo") -> Concorrencia:
    dossie = _historico(sessao, fonte, id_na_fonte).concorrencia
    assert dossie is not None
    return dossie


def test_concorrentes_na_linha_uf_e_faixa_de_valor(sessao: Session) -> None:
    _alvo(sessao)
    _caso(sessao, "a1", ALFA, desconto="0.10", dias=200)
    _caso(sessao, "a2", ALFA, desconto="0.30", dias=100, valor="600000")
    _caso(sessao, "a4", ALFA, desconto="0.20", dias=90)
    _caso(sessao, "a3", ALFA, desconto="0.60", situacao="parcial", dias=50, valor="1400000")
    _caso(sessao, "b1", BETA, desconto="0.25", dias=20)
    # Fora: outra UF, valor fora de ±50%, outra linha, sem vencedor, mais de 24 meses.
    _caso(sessao, "uf", GAMA, uf="PE")
    _caso(sessao, "caro", GAMA, valor="1600000")
    _caso(sessao, "barato", GAMA, valor="400000")
    _caso(sessao, "rede", GAMA, objeto=REDE)
    _caso(sessao, "deserta", None, situacao="deserta", desconto=None)
    _caso(sessao, "velho", GAMA, dias=800)

    dossie = _dossie(sessao)

    assert (dossie.linhas, dossie.uf) == (["perdas"], "SP")
    assert (dossie.valor_minimo, dossie.valor_maximo) == (
        Decimal("500000.00"),
        Decimal("1500000.00"),
    )
    assert (dossie.amostras, dossie.pessoas_fisicas, dossie.poucas_amostras) == (5, 0, False)
    assert [(c.nome, c.vitorias, c.descontos) for c in dossie.concorrentes] == [
        (ALFA[1], 4, 3),
        (BETA[1], 1, 1),
    ]
    alfa, beta = dossie.concorrentes
    # O desconto da parcial é provisório: fica fora da mediana e do último contrato.
    assert alfa.desconto_mediano == Decimal("0.2000")
    assert beta.desconto_mediano is None  # 1 desconto só: sem mediana
    assert (alfa.ultimo.id_publico, alfa.ultimo.desconto) == ("pncp~a3", None)
    assert alfa.ultimo.orgao_nome == "Órgão 22"
    assert alfa.ultimo.origem == "PNCP"


def test_ultimo_contrato_tem_a_data_do_resultado_e_o_homologado_total(sessao: Session) -> None:
    _alvo(sessao)
    _caso(sessao, "a1", ALFA, dias=60)
    resultado = AGORA - timedelta(days=3)
    for numero, valor, sigiloso in [(1, "300000", False), (2, "500000", True)]:
        sessao.add(
            ResultadoItem(
                fonte="pncp",
                id_na_fonte="a1",
                numero_item=numero,
                descricao="d",
                orcamento_sigiloso=sigiloso,
                situacao="homologado",
                valor_total_homologado=Decimal(valor),
                data_resultado=resultado,
            )
        )
    sessao.add(
        ResultadoItem(
            fonte="pncp",
            id_na_fonte="a1",
            numero_item=3,
            descricao="d",
            orcamento_sigiloso=False,
            situacao="fracassado",
            valor_total_homologado=Decimal("999"),
        )
    )
    sessao.flush()

    [alfa] = _dossie(sessao).concorrentes

    # O sigiloso entra no valor do contrato (não no desconto); o fracassado não.
    assert alfa.ultimo.valor_homologado == Decimal("800000")
    assert alfa.ultimo.data == resultado


def test_mesma_empresa_matriz_filial_e_grafia_somam(sessao: Session) -> None:
    _alvo(sessao)
    _caso(sessao, "m", ALFA, dias=10)
    _caso(sessao, "f", ("33333333000214", "Alfa Saneamento Ficticia"), dias=20)
    _caso(sessao, "g", (None, "ALFA SANEAMENTO FICTICIA LTDA."), dias=30)
    _caso(sessao, "b1", BETA, dias=40)
    _caso(sessao, "b2", BETA, dias=50)
    _caso(sessao, "o1", BETA, cnpj=ORGAO, dias=60)
    _caso(sessao, "o2", ("44444444000225", "BETA OBRAS FICTICIA LTDA"), cnpj=ORGAO, dias=70)

    historico = _historico(sessao)

    assert historico.concorrencia is not None
    assert [(c.nome, c.vitorias) for c in historico.concorrencia.concorrentes] == [
        (BETA[1], 4),  # b1, b2 e as duas do próprio órgão (o1, o2)
        (ALFA[1], 3),
    ]
    # "Quem vence" agrupa do mesmo jeito: matriz e filial do órgão são uma empresa só.
    assert [(v.nome, v.vitorias) for v in historico.vencedores] == [(BETA[1], 2)]


def test_cnpj_do_pncp_e_nome_do_tcepe_somam(sessao: Session) -> None:
    _alvo(sessao, uf="PE")
    _caso(sessao, "g1", GAMA, uf="PE", dias=60)
    _externo(sessao, "900", (None, "GAMA HIDRO FICTICIA LTDA."))

    dossie = _dossie(sessao)

    [gama] = dossie.concorrentes
    assert (gama.nome, gama.vitorias) == (GAMA[1], 2)
    # O mais recente é o do TCE-PE (resultado há 30 dias).
    assert (gama.ultimo.origem, gama.ultimo.orgao_nome, gama.ultimo.id_publico) == (
        "TCE-PE",
        "Companhia Ficticia",
        "tce_pe~900",
    )
    assert gama.ultimo.valor_homologado == Decimal("720000")


def test_pessoa_fisica_nao_aparece_e_e_contada(sessao: Session) -> None:
    _alvo(sessao)
    _caso(sessao, "pf1", PF, dias=10)
    _caso(sessao, "pf2", (None, "FULANO DE TAL 12345678909"), dias=11)
    _caso(sessao, "pf3", (None, "Beltrano da Silva"), dias=12)  # documento mascarado
    _caso(sessao, "mei", ("66666666000166", "CICRANO DA SILVA 98765432100"), dias=13)
    _caso(sessao, "o1", (None, "FULANO DE TAL 12345678909"), cnpj=ORGAO, dias=14)

    historico = _historico(sessao)
    dossie = historico.concorrencia
    assert dossie is not None

    assert (dossie.amostras, dossie.pessoas_fisicas, dossie.poucas_amostras) == (5, 4, True)
    # O MEI aparece sem o CPF do titular; pessoa física não aparece.
    assert [c.nome for c in dossie.concorrentes] == ["CICRANO DA SILVA"]
    # Nem no histórico do órgão nem no incumbente sai o nome ou o CPF da pessoa.
    assert dossie.incumbente is not None
    assert dossie.incumbente.nome == "Pessoa física"
    assert [v.nome for v in historico.vencedores] == ["Pessoa física"]
    assert historico.ultimas[0].vencedor_nome == "Pessoa física"
    k = dossie.concentracao
    assert (k.amostras, k.pessoas_fisicas, k.maiores, k.hhi) == (0, 1, [], None)


def test_desconto_implausivel_fica_fora(sessao: Session) -> None:
    _alvo(sessao)
    # Gravados antes da regra: -9.570% (ata com estimado por unidade) e 85% de desconto.
    _caso(sessao, "x1", ALFA, desconto="-95.70", dias=5)
    _caso(sessao, "x2", ALFA, desconto="0.85", dias=6)
    for i, desconto in enumerate(["0.20", "0.25", "0.30"]):
        _caso(sessao, f"a{i}", ALFA, desconto=desconto, dias=10 + i)

    historico = _historico(sessao)
    assert historico.concorrencia is not None

    [alfa] = historico.concorrencia.concorrentes
    assert (alfa.vitorias, alfa.descontos, alfa.desconto_mediano) == (5, 3, Decimal("0.2500"))
    assert alfa.ultimo.desconto is None
    assert historico.reguas[0].casos == 3  # a régua também não conta os dois


def test_amostra_pequena_e_marcada_e_empate_pela_recencia(sessao: Session) -> None:
    _alvo(sessao)
    _caso(sessao, "a1", ALFA, dias=60)
    _caso(sessao, "b1", BETA, dias=10)

    dossie = _dossie(sessao)

    assert (dossie.amostras, dossie.poucas_amostras) == (2, True)
    # Empate em vitórias: primeiro quem ganhou por último (Beta, que também perde no alfabeto).
    assert [c.nome for c in dossie.concorrentes] == [BETA[1], ALFA[1]]


def test_edital_sem_valor_aceita_qualquer_valor(sessao: Session) -> None:
    _alvo(sessao, valor="0")
    _caso(sessao, "a1", ALFA, valor="9000000")

    dossie = _dossie(sessao)

    assert (dossie.valor_minimo, dossie.valor_maximo) == (None, None)
    assert [c.nome for c in dossie.concorrentes] == [ALFA[1]]


def test_faixa_nao_usa_o_valor_tirado_pela_ia(sessao: Session) -> None:
    _alvo(sessao, valor="0")
    _caso(sessao, "a1", ALFA, valor="9000000")
    edital = obter_edital(sessao, "pncp", "alvo", CRITERIOS)
    assert edital is not None
    pela_ia = replace(edital, valor_estimado=Decimal("1000000"), valor_do_edital=True)
    casos = _casos(CRITERIOS, AGORA)

    dossie = _concorrencia(
        sessao, casos, CRITERIOS, _proprios(sessao, casos, "pncp", "alvo", ORGAO), pela_ia
    )

    assert (dossie.valor_minimo, dossie.valor_maximo) == (None, None)
    assert [c.nome for c in dossie.concorrentes] == [ALFA[1]]


def test_incumbente_e_concentracao_do_orgao(sessao: Session) -> None:
    _alvo(sessao)
    _caso(sessao, "o1", BETA, cnpj=ORGAO, dias=300)
    _caso(sessao, "o2", BETA, cnpj=ORGAO, dias=200)
    _caso(sessao, "o5", BETA, cnpj=ORGAO, dias=150)
    # O incumbente é de qualquer valor; a tela marca que está fora da faixa.
    _caso(sessao, "o3", GAMA, cnpj=ORGAO, dias=100, valor="5000000")
    # Mais recentes, mas de outra linha: entram na concentração, não são o incumbente.
    _caso(sessao, "o4", ALFA, cnpj=ORGAO, dias=10, objeto=REDE)
    _caso(sessao, "pf", PF, cnpj=ORGAO, dias=8, objeto=REDE)
    # Mais recente sem vencedor: não conta.
    _caso(sessao, "o6", None, cnpj=ORGAO, dias=5, situacao="fracassada", desconto=None)

    dossie = _dossie(sessao)

    assert dossie.incumbente is not None
    assert (dossie.incumbente.nome, dossie.incumbente.na_faixa) == (GAMA[1], False)
    assert dossie.incumbente.contrato.id_publico == "pncp~o3"
    k = dossie.concentracao
    assert (k.amostras, k.pessoas_fisicas, k.maiores, k.poucas_amostras) == (
        5,
        1,
        [BETA[1]],
        False,
    )
    assert k.maior_participacao == Decimal("0.6000")
    # (3/5)² + (1/5)² + (1/5)² = 0,44 (a pessoa física fica fora)
    assert k.hhi == Decimal("0.4400")


def test_concentracao_com_menos_de_5_vitorias_so_conta(sessao: Session) -> None:
    _alvo(sessao)
    for i in range(4):
        _caso(sessao, f"o{i}", BETA, cnpj=ORGAO, dias=10 + i)

    k = _dossie(sessao).concentracao

    assert (k.amostras, k.maiores, k.maior_participacao, k.hhi, k.poucas_amostras) == (
        4,
        [],
        None,
        None,
        True,
    )


def test_concentracao_com_empate_traz_os_dois(sessao: Session) -> None:
    _alvo(sessao)
    for i in range(3):
        _caso(sessao, f"a{i}", ALFA, cnpj=ORGAO, dias=10 + i)
        _caso(sessao, f"b{i}", BETA, cnpj=ORGAO, dias=20 + i)

    k = _dossie(sessao).concentracao

    assert (k.maiores, k.maior_participacao, k.hhi) == (
        [ALFA[1], BETA[1]],
        Decimal("0.5000"),
        Decimal("0.5000"),
    )


def test_o_proprio_edital_nao_e_incumbente_nem_concorrente(sessao: Session) -> None:
    _caso(sessao, "alvo", ALFA, cnpj=ORGAO, dias=5)
    _caso(sessao, "o1", BETA, cnpj=ORGAO, dias=100)

    dossie = _dossie(sessao)

    assert dossie.incumbente is not None
    assert dossie.incumbente.nome == BETA[1]
    assert [c.nome for c in dossie.concorrentes] == [BETA[1]]
    # A concentração é o perfil do órgão: o próprio entra, como em "Quem vence".
    assert dossie.concentracao.amostras == 2


def test_processo_do_tcepe_do_proprio_edital_da_compesa_fica_fora(sessao: Session) -> None:
    sessao.add(
        Edital(
            fonte="compesa",
            id_na_fonte="2026LC213CEL-1",
            objeto="Troca de hidrometro",
            orgao_cnpj=ORGAO,
            orgao_nome="Companhia Ficticia",
            uf="PE",
            modalidade_nome="Licitação",
            situacao_original="Em andamento",
            situacao_normalizada="aberta",
            valor_estimado=Decimal("1000000"),
            data_encerramento_proposta=AGORA.replace(tzinfo=None) + timedelta(days=10),
            data_atualizacao=AGORA.replace(tzinfo=None),
            bruto={"numero": "LC 213/2026 CEL-1"},
        )
    )
    sessao.flush()
    _externo(sessao, "proprio", ALFA, orgao=ORGAO, numero="213/2026")
    _externo(sessao, "outro", BETA, orgao=ORGAO, numero="68/2026")

    dossie = _dossie(sessao, "compesa", "2026LC213CEL-1")

    assert [c.nome for c in dossie.concorrentes] == [BETA[1]]
    assert dossie.incumbente is not None
    assert dossie.incumbente.nome == BETA[1]


def test_mesmo_processo_no_pncp_e_no_tcepe_conta_uma_vez(sessao: Session) -> None:
    _alvo(sessao, uf="PE")
    _caso(sessao, "p68", GAMA, uf="PE", bruto={"numeroCompra": "068", "anoCompra": 2026})
    _externo(sessao, "68", GAMA, numero="68/2026")
    _externo(sessao, "69", GAMA, numero="69/2026")

    historico = _historico(sessao)
    assert historico.concorrencia is not None

    [gama] = historico.concorrencia.concorrentes
    assert gama.vitorias == 2  # o 68/2026 do PNCP e o 69/2026; o 68 do TCE-PE é o mesmo
    assert historico.reguas[0].casos == 2


def test_orgao_sem_historico(sessao: Session) -> None:
    _alvo(sessao)

    dossie = _dossie(sessao)

    assert dossie.incumbente is None
    assert dossie.concorrentes == []
    k = dossie.concentracao
    assert (k.amostras, k.maiores, k.hhi, k.poucas_amostras) == (0, [], None, True)


def test_nome_sem_cnpj_de_duas_raizes_fica_no_grupo_do_nome(sessao: Session) -> None:
    _alvo(sessao)
    # Duas empresas diferentes (raízes diferentes) com o mesmo nome normalizado.
    _caso(sessao, "r1", ("77777777000177", "CONSTRUTORA DELTA FICTICIA LTDA"), dias=10)
    _caso(sessao, "r2", ("88888888000188", "Construtora Delta Ficticia Ltda."), dias=20)
    _caso(sessao, "s1", (None, "CONSTRUTORA DELTA FICTICIA"), dias=30)
    _caso(sessao, "s2", (None, "CONSTRUTORA DELTA FICTICIA"), dias=40)

    dossie = _dossie(sessao)

    # Sem como saber de qual das duas são, as vitórias sem CNPJ ficam num grupo à parte.
    assert sorted(c.vitorias for c in dossie.concorrentes) == [1, 1, 2]
    [sem_cnpj] = [c for c in dossie.concorrentes if c.vitorias == 2]
    assert sem_cnpj.nome == "CONSTRUTORA DELTA FICTICIA"
