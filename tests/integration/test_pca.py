"""PCA ("Vai sair"): gravação idempotente, órgãos-alvo, casamento com edital, API e CLI."""

import copy
import json
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, func, select, text
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from radar import cli
from radar.api.app import criar_app
from radar.coleta import ErroPCA
from radar.comum import Base, fabrica_sessao
from radar.editais import Criterios, registrar
from radar.editais.modelos import Edital
from radar.pca import Orgao, PcaBusca, PcaItem, alvos_pca, gravar_pca, marcar_publicados, vai_sair

RAIZ = Path(__file__).resolve().parent.parent.parent
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
SEMAE: list[dict[str, Any]] = json.loads(
    (RAIZ / "tests" / "dados" / "pca" / "itens-semae-rio-preto-2026.json").read_text(
        encoding="utf-8"
    )
)
# Relevantes no SeMAE: 456 (detecção de vazamento) e 568 (setorização), ambos para 10/2026.
SETORIZACAO = next(b for b in SEMAE if b["numeroItem"] == 568)
FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 3, 10, 12, 0, tzinfo=FUSO)
CRITERIOS = Criterios(
    linhas={"perdas": ["vazamento", "setorizacao"], "redes": ["implantacao de rede"]},
    ufs=["SP", "PR"],
    modalidades=[6],
)
CNPJ_SEMAE = "04691691000178"
NOME_SEMAE = "SERVICO MUNICIPAL AUTONOMO DE AGUA E ESGOTO"
ORGAO = Orgao(CNPJ_SEMAE, NOME_SEMAE, "SP", "Rio Preto")


def _registro(
    seq: int,
    objeto: str,
    cnpj: str = CNPJ_SEMAE,
    nome: str = NOME_SEMAE,
    uf: str = "SP",
    publicacao: str = "2026-02-01T09:00:00",
    valor: float | None = 1000000.0,
    municipio: str = "São José do Rio Preto",
    unidade: str = "1",
    esfera: str = "M",
) -> dict[str, Any]:
    r = copy.deepcopy(AMOSTRA)
    r["numeroControlePNCP"] = f"{cnpj}-1-{seq:06d}/2026"
    r["objetoCompra"] = objeto
    r["orgaoEntidade"]["cnpj"] = cnpj
    r["orgaoEntidade"]["razaoSocial"] = nome
    r["orgaoEntidade"]["esferaId"] = esfera
    r["unidadeOrgao"]["ufSigla"] = uf
    r["unidadeOrgao"]["municipioNome"] = municipio
    r["unidadeOrgao"]["codigoUnidade"] = unidade
    r["dataPublicacaoPncp"] = publicacao
    r["valorTotalEstimado"] = valor
    return r


def _contar(sessao: Session) -> int:
    return sessao.scalar(select(func.count()).select_from(PcaItem)) or 0


def _item(sessao: Session, numero: int) -> PcaItem:
    sessao.expire_all()
    item = sessao.scalar(select(PcaItem).where(PcaItem.numero_item == numero))
    assert item is not None
    return item


def test_gravar_e_idempotente_e_tira_o_que_saiu_do_plano(sessao: Session) -> None:
    primeiro = gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA)
    assert primeiro.gravados == 2
    assert _contar(sessao) == 2

    de_novo = gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA + timedelta(days=7))
    assert de_novo.gravados == 2 and de_novo.removidos == 0

    # O casamento sobrevive ao upsert.
    sessao.execute(text("UPDATE pca_item SET casamento = 'publicado', publicado_fonte = 'pncp'"))
    gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA)
    assert sessao.scalar(select(func.count()).where(PcaItem.casamento == "publicado")) == 2

    sem_setorizacao = [b for b in SEMAE if b is not SETORIZACAO]
    terceiro = gravar_pca(sessao, ORGAO, 2026, {1: sem_setorizacao}, CRITERIOS, AGORA)
    assert terceiro.removidos == 1 and _contar(sessao) == 1

    busca = sessao.get(PcaBusca, (CNPJ_SEMAE, 2026))
    assert busca is not None and busca.itens_lidos == len(sem_setorizacao)


def test_um_204_passageiro_nao_apaga_dois_seguidos_apagam(sessao: Session) -> None:
    gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA)

    assert gravar_pca(sessao, ORGAO, 2026, {}, CRITERIOS, AGORA).removidos == 0
    assert _contar(sessao) == 2
    # O plano voltou: zera a contagem de vazias.
    gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA)
    gravar_pca(sessao, ORGAO, 2026, {}, CRITERIOS, AGORA)
    assert _contar(sessao) == 2

    assert gravar_pca(sessao, ORGAO, 2026, {}, CRITERIOS, AGORA).removidos == 2
    assert _contar(sessao) == 0


def test_alvos_sao_os_orgaos_das_linhas_ou_de_agua_e_os_nunca_lidos_primeiro(
    sessao: Session,
) -> None:
    registrar(
        sessao,
        [
            _registro(1, "Pesquisa de vazamento"),
            _registro(2, "Compra de papel", cnpj="11111111000111", nome="SAAE DE ALGUM LUGAR"),
            _registro(3, "Pesquisa de vazamento", cnpj="22222222000122", nome="PREFEITURA X"),
            _registro(4, "Compra de papel", cnpj="33333333000133", nome="PREFEITURA Y"),
            _registro(5, "Pesquisa de vazamento", cnpj="44444444000144", nome="SAAE MA", uf="MA"),
            # "Águas de Lindóia" é município, não autarquia de água.
            _registro(
                6, "Compra de papel", cnpj="55555555000155", nome="MUNICIPIO DE AGUAS DE LINDOIA"
            ),
        ],
    )

    alvos = alvos_pca(sessao, CRITERIOS, 2026, 10)
    assert [a.cnpj for a in alvos] == [CNPJ_SEMAE, "11111111000111", "22222222000122"]
    assert alvos[0].uf == "SP" and alvos[0].municipio == "São José do Rio Preto"

    gravar_pca(sessao, alvos[0], 2026, {}, CRITERIOS, AGORA)
    assert [a.cnpj for a in alvos_pca(sessao, CRITERIOS, 2026, 2)] == [
        "11111111000111",
        "22222222000122",
    ]
    # Outro ano: o SEMAE volta a ser nunca lido.
    assert alvos_pca(sessao, CRITERIOS, 2027, 1)[0].cnpj == CNPJ_SEMAE


def test_uf_do_item_vem_da_unidade_ou_fica_desconhecida(sessao: Session) -> None:
    estadual, federal, duas_ufs = "66666666000166", "77777777000177", "88888888000188"
    registrar(
        sessao,
        [
            _registro(1, "Pesquisa de vazamento", cnpj=estadual, nome="CIA X", unidade="10"),
            _registro(
                2, "Vazamento", cnpj=estadual, nome="CIA X", municipio="Campinas", unidade="20"
            ),
            _registro(3, "Vazamento", cnpj=federal, nome="FUNDACAO NACIONAL", esfera="F"),
            _registro(4, "Vazamento", cnpj=duas_ufs, nome="CONSORCIO Y", uf="SP"),
            _registro(5, "Vazamento", cnpj=duas_ufs, nome="CONSORCIO Y", uf="PR", unidade="9"),
        ],
    )
    por_cnpj = {o.cnpj: o for o in alvos_pca(sessao, CRITERIOS, 2026, 10)}

    cia = por_cnpj[estadual]
    assert (cia.uf, cia.municipio) == ("SP", None)  # dois municípios: o do órgão fica nulo
    assert cia.lugar("20") == ("SP", "Campinas")
    assert cia.lugar("99") == ("SP", None)
    assert cia.sequenciais == 2  # duas unidades: indício de mais de um plano
    assert por_cnpj[federal].uf is None
    assert por_cnpj[duas_ufs].uf is None and por_cnpj[duas_ufs].lugar("9") == (
        "PR",
        "São José do Rio Preto",
    )

    gravar_pca(
        sessao,
        por_cnpj[federal],
        2026,
        {1: [{**SETORIZACAO, "codigoUnidade": "999"}]},  # unidade sem edital
        CRITERIOS,
        AGORA,
    )
    # UF desconhecida não some com o filtro de UF.
    resultado = vai_sair(sessao, date(2026, 3, 10), 12, ["PR"])
    assert [(i.orgao_cnpj, i.uf) for i in resultado.itens] == [(federal, None)]


def _casamentos(sessao: Session) -> dict[int, tuple[str | None, str | None]]:
    sessao.expire_all()
    return {
        i.numero_item: (i.casamento, i.publicado_id_na_fonte)
        for i in sessao.scalars(select(PcaItem))
    }


def _id(seq: int, cnpj: str = CNPJ_SEMAE) -> str:
    return f"{cnpj}-1-{seq:06d}/2026"


def test_casamento_objeto_parecido_no_ano_e_mais_perto_da_data_desejada(sessao: Session) -> None:
    gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA)
    registrar(
        sessao,
        [
            # Recorrente publicado no ano anterior (PCA 2025): não conta.
            _registro(
                9,
                "Obras de setorização e integração de redes do sistema Alto Alegre",
                publicacao="2025-11-20T09:00:00",
            ),
            _registro(
                10,
                "Obras de setorização e integração de redes do sistema Alto Alegre",
                publicacao="2026-02-01T09:00:00",
            ),
            # O mais perto da data desejada (10/2026) vence.
            _registro(
                11,
                "Obras de setorização e integração de redes do sistema Alto Alegre",
                publicacao="2026-09-15T09:00:00",
            ),
            # Outro órgão com o mesmo objeto: não casa.
            _registro(12, "Obras de setorização e integração de redes", cnpj="22222222000122"),
            # Mesma linha (perdas), objeto diferente: não casa com a setorização.
            _registro(
                13, "Fornecimento de corante para vazamento", publicacao="2026-09-30T09:00:00"
            ),
        ],
    )

    resumo = marcar_publicados(sessao, CRITERIOS, AGORA)

    casados = _casamentos(sessao)
    assert casados[568] == ("publicado", _id(11))
    assert casados[456][1] != _id(13) or casados[456][0] == "possivel"
    assert resumo.publicados >= 1
    # Refazer sem mudança não mexe em nada.
    assert marcar_publicados(sessao, CRITERIOS, AGORA).desfeitos == 0


def test_um_edital_marca_um_item_e_o_casamento_se_desfaz(sessao: Session) -> None:
    gemeo = {**SETORIZACAO, "numeroItem": 900, "descricao": SETORIZACAO["descricao"] + " lote 2"}
    gravar_pca(sessao, ORGAO, 2026, {1: [SETORIZACAO, gemeo]}, CRITERIOS, AGORA)
    registrar(
        sessao, [_registro(10, "Obras de setorização e integração de redes do sistema Alto Alegre")]
    )

    marcar_publicados(sessao, CRITERIOS, AGORA)
    casados = _casamentos(sessao)
    assert sorted(v[1] or "" for v in casados.values()) == ["", _id(10)]

    # O edital saiu do banco (ou a regra mudou): a marca é desfeita na rodada seguinte.
    sessao.execute(delete(Edital).where(Edital.id_na_fonte == _id(10)))
    resumo = marcar_publicados(sessao, CRITERIOS, AGORA)
    assert resumo.desfeitos == 1
    assert all(v == (None, None) for v in _casamentos(sessao).values())


class _SessaoEmprestada:
    def __init__(self, sessao: Session) -> None:
        self._sessao = sessao

    def __enter__(self) -> Session:
        return self._sessao

    def __exit__(self, *_args: object) -> None:
        return None


@pytest.fixture
def config_filtro(tmp_path: Path) -> Path:
    caminho = tmp_path / "filtro.toml"
    caminho.write_text(
        'ufs = ["SP", "PR"]\nmodalidades = [6]\n\n'
        '[linhas]\nperdas = ["vazamento", "setorizacao"]\nredes = ["implantacao de rede"]\n',
        encoding="utf-8",
    )
    return caminho


def test_api_vai_sair_filtra_no_servidor_e_diz_o_total(
    sessao: Session, config_filtro: Path
) -> None:
    gravar_pca(sessao, ORGAO, 2026, {1: SEMAE}, CRITERIOS, AGORA)
    outro = Orgao("78079639000100", "SAAE de Ibiporã", "PR", "Ibiporã")
    rede = {
        **SETORIZACAO,
        "numeroItem": 1,
        "dataDesejada": "2026-04-01",
        "descricao": "Implantação de rede de distribuição",
    }
    gravar_pca(sessao, outro, 2026, {1: [rede]}, CRITERIOS, AGORA)
    sessao.execute(
        text(
            "UPDATE pca_item SET casamento = 'publicado', publicado_fonte = 'pncp', "
            "publicado_id_na_fonte = 'x' WHERE numero_item = 568"
        )
    )
    sessao.execute(
        text(
            "UPDATE pca_item SET casamento = 'possivel', publicado_fonte = 'pncp', "
            "publicado_id_na_fonte = 'y' WHERE numero_item = 456"
        )
    )
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, config_filtro, relogio=lambda: AGORA))

    corpo = cliente.get("/api/vai-sair", params={"meses": 12}).json()
    datas = [i["data_desejada"] for i in corpo["itens"]]
    assert datas == sorted(datas)
    assert corpo["total"] == 3 and corpo["truncado"] is False and corpo["lido_em"] is not None
    por_numero = {i["id"].rsplit("-", 1)[1]: i for i in corpo["itens"]}
    assert por_numero["568"]["publicado"] is True and por_numero["568"]["casamento"] == "publicado"
    assert por_numero["456"]["publicado"] is False and por_numero["456"]["casamento"] == "possivel"
    assert por_numero["456"]["edital_id"] == "pncp~y"

    assert {i["uf"] for i in cliente.get("/api/vai-sair", params={"uf": "PR"}).json()["itens"]} == {
        "PR"
    }
    so_redes = cliente.get("/api/vai-sair", params={"linha": "redes"}).json()
    assert so_redes["total"] == 1 and so_redes["itens"][0]["orgao_nome"] == "SAAE de Ibiporã"
    # "Previstos" tira o publicado e deixa o possível.
    previstos = cliente.get("/api/vai-sair", params={"previstos": "true"}).json()
    assert sorted(i["id"].rsplit("-", 1)[1] for i in previstos["itens"]) == ["1", "456"]
    assert cliente.get("/api/vai-sair", params={"meses": 0}).status_code == 422
    assert cliente.get("/api/vai-sair", params={"uf": "MA"}).status_code == 422

    cortado = vai_sair(sessao, AGORA.date(), 12, limite=2)
    assert cortado.total == 3 and len(cortado.itens) == 2


def _truncar(engine: Engine) -> None:
    tabelas = ", ".join(tabela.name for tabela in Base.metadata.sorted_tables)
    with engine.begin() as conexao:
        conexao.execute(text(f"TRUNCATE {tabelas} RESTART IDENTITY CASCADE"))


@pytest.fixture
def fabrica(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    fabrica = fabrica_sessao(engine)
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    monkeypatch.setattr(cli, "_agora", lambda: AGORA)
    yield fabrica
    _truncar(engine)


class _ClienteFalso:
    def __init__(
        self,
        planos: dict[tuple[str, int], dict[int, list[dict[str, Any]]]],
        falham: frozenset[str] = frozenset(),
    ) -> None:
        self._planos = planos
        self._falham = falham
        self.requisicoes = 0
        self.pedidos: list[tuple[str, int, int]] = []

    def planos(self, cnpj: str, ano: int, sequenciais: int = 1) -> dict[int, list[dict[str, Any]]]:
        self.pedidos.append((cnpj, ano, sequenciais))
        self.requisicoes += 1
        if cnpj in self._falham:
            raise ErroPCA("HTTP 400: ruim")
        return self._planos.get((cnpj, ano), {})

    def fechar(self) -> None:
        return None


def test_cli_coletar_pca_isola_o_orgao_que_falha(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with fabrica() as sessao:
        registrar(
            sessao,
            [
                _registro(
                    1,
                    "Obras de setorização e integração de redes do sistema Alto Alegre",
                    publicacao="2026-09-01T09:00:00",
                ),
                _registro(2, "Pesquisa de vazamento", cnpj="22222222000122", nome="PREFEITURA X"),
            ],
        )
        sessao.commit()
    falso = _ClienteFalso({(CNPJ_SEMAE, 2026): {1: SEMAE}}, frozenset({"22222222000122"}))
    monkeypatch.setattr(cli, "_criar_cliente_pca", lambda: falso)

    resultado = CliRunner().invoke(
        cli.app,
        ["coletar", "pca", "--ano", "2026", "--limite", "5", "--config", str(config_filtro)],
    )

    assert resultado.exit_code == 0, resultado.output
    assert "pca: 1 órgãos lidos" in resultado.output and "1 falhas" in resultado.output
    assert (CNPJ_SEMAE, 2026, 1) in falso.pedidos
    with fabrica() as sessao:
        assert _contar(sessao) == 2
        assert sessao.scalar(select(func.count()).where(PcaItem.casamento == "publicado")) == 1


def test_casamento_estavel_entre_gemeos_em_varias_rodadas(sessao: Session) -> None:
    gemeo = {**SETORIZACAO, "numeroItem": 901}
    primeiro = {**SETORIZACAO, "numeroItem": 900}
    gravar_pca(sessao, ORGAO, 2026, {1: [gemeo, primeiro]}, CRITERIOS, AGORA)
    registrar(
        sessao, [_registro(10, "Obras de setorização e integração de redes do sistema Alto Alegre")]
    )

    marcar_publicados(sessao, CRITERIOS, AGORA)
    donos = {n for n, (c, _id) in _casamentos(sessao).items() if c is not None}
    assert donos == {900}  # desempate pela chave natural: o menor número do item
    marcado_em = _item(sessao, 900).publicado_em

    for rodada in range(1, 5):
        # Mexe só no vencedor (muda a ordem física) e às vezes relê o órgão (upsert).
        sessao.execute(text("UPDATE pca_item SET visto_em = now() WHERE numero_item = 900"))
        if rodada % 2:
            gravar_pca(sessao, ORGAO, 2026, {1: [primeiro, gemeo]}, CRITERIOS, AGORA)
        depois = AGORA + timedelta(days=rodada)
        assert marcar_publicados(sessao, CRITERIOS, depois).desfeitos == 0
        donos = {n for n, (c, _id) in _casamentos(sessao).items() if c is not None}
        assert donos == {900}
        assert _item(sessao, 900).publicado_em == marcado_em
