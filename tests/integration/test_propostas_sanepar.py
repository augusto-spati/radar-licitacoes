"""Gravação das propostas da Sanepar (idempotente), agregado por empresa e a rodada da coleta."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, func, inspect, select
from sqlalchemy.orm import Session

from radar.coleta import ClienteEducado, ErroFonte
from radar.coleta.sanepar_resultados import ler_resultado, url_detalhe, url_encerradas
from radar.editais import carregar_criterios
from radar.editais.modelos import Edital
from radar.editais.propostas import (
    ContratoSanepar,
    LicitacaoSanepar,
    PropostaLicitante,
    concorrentes,
    gravar_licitacao_sanepar,
    propostas_do_edital,
)
from radar.processador.resultados_sanepar import _nova, rodar_resultados_sanepar

RAIZ = Path(__file__).resolve().parent.parent.parent
DADOS = RAIZ / "tests" / "dados" / "fontes"
CRITERIOS = carregar_criterios(RAIZ / "config" / "filtro.toml")
FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 11, 29, 22, 0, tzinfo=FUSO)


def _html(nome: str) -> str:
    return (DADOS / nome).read_text(encoding="utf-8")


def _gravar(sessao: Session, arquivo: str, numero: str, agora: datetime = AGORA) -> None:
    lido = ler_resultado(_html(arquivo), numero)
    gravar_licitacao_sanepar(sessao, _nova(lido, ["perdas"]), agora)
    sessao.flush()


def _contar(sessao: Session, modelo: type) -> int:
    return sessao.scalar(select(func.count()).select_from(modelo)) or 0


def test_gravar_duas_vezes_da_o_mesmo_estado(sessao: Session) -> None:
    _gravar(sessao, "sanepar-detalhe-115-26-concluido.html", "115/26")
    _gravar(sessao, "sanepar-detalhe-115-26-concluido.html", "115/26", AGORA + timedelta(days=7))

    assert _contar(sessao, PropostaLicitante) == 9
    assert _contar(sessao, ContratoSanepar) == 1
    assert _contar(sessao, LicitacaoSanepar) == 1
    vencedora = sessao.scalars(
        select(PropostaLicitante).where(PropostaLicitante.situacao == "vencedora")
    ).one()
    assert vencedora.desconto == Decimal("0.4053")
    assert vencedora.linhas == ["perdas"]
    assert (vencedora.uf, vencedora.orgao_cnpj) == ("PR", "76484013000145")
    assert vencedora.data_resultado == date(2026, 6, 19)


def test_proposta_que_sumiu_do_html_some_da_tabela(sessao: Session) -> None:
    html = _html("sanepar-detalhe-115-26-concluido.html")
    _gravar(sessao, "sanepar-detalhe-115-26-concluido.html", "115/26")
    inicio = html.index('<div class="sli-proposal-row">')
    fim = html.index('<div class="sli-proposals-divider">', inicio)
    menos_uma = html[:inicio] + html[fim:]
    gravar_licitacao_sanepar(sessao, _nova(ler_resultado(menos_uma, "115/26"), ["perdas"]), AGORA)
    sessao.flush()

    nomes = [p.proponente for p in propostas_do_edital(sessao, "sanepar", "OE-115/26")]
    assert len(nomes) == 8
    assert "RIO GRANDE SANEAMENTO LTDA" not in nomes


def test_licitacao_sem_propostas_fica_registrada_como_lida(sessao: Session) -> None:
    _gravar(sessao, "sanepar-detalhe-230-24-sem-propostas.html", "230/24")

    lida = sessao.get(LicitacaoSanepar, "OE-230/24")
    assert lida is not None
    assert (lida.propostas, lida.contratos) == (0, 0)
    assert _contar(sessao, PropostaLicitante) == 0


def test_concorrentes_por_linha(sessao: Session) -> None:
    for arquivo, numero in [
        ("sanepar-detalhe-115-26-concluido.html", "115/26"),
        ("sanepar-detalhe-372-25-concluido.html", "372/25"),
        ("sanepar-detalhe-247-24-concluido.html", "247/24"),
    ]:
        _gravar(sessao, arquivo, numero)

    lido = concorrentes(sessao, "perdas", "PR")

    assert (lido.licitacoes, lido.disputas) == (3, 3)
    primeiro = lido.concorrentes[0]
    # Mogno disputou as três e venceu duas (372/25 e 247/24).
    assert (primeiro.proponente, primeiro.participacoes, primeiro.vitorias) == (
        "CONSTRUTORA MOGNO LTDA",
        3,
        2,
    )
    assert primeiro.posicao_media == Decimal("2.0")  # 4º, 1º e 1º
    assert primeiro.ultima_participacao == date(2026, 6, 19)
    sociedade = next(c for c in lido.concorrentes if c.proponente.startswith("SOCIEDADE CIVIL"))
    assert (sociedade.participacoes, sociedade.vitorias) == (2, 0)
    assert concorrentes(sessao, "redes", "PR").concorrentes == []
    assert concorrentes(sessao, "perdas", "PE").licitacoes == 0
    assert concorrentes(sessao, "perdas", "PR", desde=date(2026, 1, 1)).licitacoes == 1


def _cliente(rotas: dict[str, httpx.Response], chamadas: list[str]) -> ClienteEducado:
    def tratar(requisicao: httpx.Request) -> httpx.Response:
        url = str(requisicao.url)
        chamadas.append(url)
        return rotas.get(url, httpx.Response(200, text='<div class="edt-empty"></div>'))

    return ClienteEducado(
        httpx.Client(transport=httpx.MockTransport(tratar)), dormir=lambda _s: None
    )


def _rotas() -> dict[str, httpx.Response]:
    return {
        url_encerradas("VAZAMENTO", 0): httpx.Response(
            200, text=_html("sanepar-lista-concluido-vazamento-p0.html")
        ),
        url_detalhe("115/26"): httpx.Response(
            200, text=_html("sanepar-detalhe-115-26-concluido.html")
        ),
        url_detalhe("372/25"): httpx.Response(
            200, text=_html("sanepar-detalhe-372-25-concluido.html")
        ),
    }


def test_rodada_le_as_encerradas_ate_o_limite_e_nao_rele(sessao: Session) -> None:
    chamadas: list[str] = []
    rotas = _rotas()
    rotas[url_detalhe("229/26")] = httpx.Response(404)
    rotas[url_detalhe("219/26")] = httpx.Response(
        200, text=_html("sanepar-detalhe-230-24-sem-propostas.html")
    )
    with _cliente(rotas, chamadas) as cliente:
        resumo = rodar_resultados_sanepar(
            sessao,
            cliente,
            CRITERIOS,
            desde=date(2025, 10, 1),
            limite=4,
            agora=AGORA,
            termos=("VAZAMENTO",),
        )

    # 229/26 (404), 219/26, 115/26 e 372/25: a lista para em 255/25 (julho de 2025).
    assert resumo.alvos["lista"] == 4
    assert (resumo.lidas, resumo.com_propostas, resumo.falhas) == (3, 2, 1)
    assert resumo.propostas == 15
    assert resumo.requisicoes == 5
    assert _contar(sessao, PropostaLicitante) == 15

    chamadas.clear()
    with _cliente(rotas, chamadas) as cliente:
        segunda = rodar_resultados_sanepar(
            sessao,
            cliente,
            CRITERIOS,
            desde=date(2025, 10, 1),
            limite=4,
            agora=AGORA,
            termos=("VAZAMENTO",),
        )
    # Só o 229/26 (que falhou) volta a ser alvo; os lidos não são pedidos de novo.
    assert segunda.alvos["lista"] == 1
    assert url_detalhe("115/26") not in chamadas


def test_rodada_rele_edital_do_radar_que_encerrou(sessao: Session) -> None:
    sessao.add(
        Edital(
            fonte="sanepar",
            id_na_fonte="OE-115/26",
            objeto="EXECUCAO DE SERVICOS ESPECIALIZADOS DE DETECCAO DE VAZAMENTOS",
            orgao_cnpj="76484013000145",
            orgao_nome="SANEPAR",
            uf="PR",
            modalidade_nome="Licitação Eletrônica",
            situacao_original="saiu da lista",
            situacao_normalizada="encerrada",
            data_atualizacao=datetime(2026, 6, 1),
            bruto={},
        )
    )
    sessao.flush()
    chamadas: list[str] = []
    with _cliente(_rotas(), chamadas) as cliente:
        resumo = rodar_resultados_sanepar(
            sessao, cliente, CRITERIOS, desde=date(2026, 1, 1), limite=1, agora=AGORA, termos=()
        )

    assert resumo.alvos == {"radar": 1, "lista": 0, "contrato": 0}
    assert chamadas == [url_detalhe("115/26")]
    assert len(propostas_do_edital(sessao, "sanepar", "OE-115/26")) == 9


def test_rodada_para_no_bloqueio(sessao: Session) -> None:
    rotas = _rotas()
    rotas[url_detalhe("229/26")] = httpx.Response(429)
    with _cliente(rotas, []) as cliente, pytest.raises(ErroFonte):
        rodar_resultados_sanepar(
            sessao,
            cliente,
            CRITERIOS,
            desde=date(2025, 10, 1),
            limite=4,
            agora=AGORA,
            termos=("VAZAMENTO",),
        )


def test_rodada_respeita_o_teto_de_requisicoes(sessao: Session) -> None:
    chamadas: list[str] = []
    with _cliente(_rotas(), chamadas) as cliente:
        resumo = rodar_resultados_sanepar(
            sessao,
            cliente,
            CRITERIOS,
            desde=date(2025, 10, 1),
            limite=10,
            agora=AGORA,
            termos=("VAZAMENTO",),
            max_requisicoes=2,
        )

    assert len(chamadas) == 2
    assert resumo.requisicoes == 2


def test_migracao_0028_sobe_e_desce(banco_migracao: tuple[AlembicConfig, Engine]) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "0028")
    assert {"licitacao_sanepar", "proposta_licitante", "contrato_sanepar"} <= set(
        inspect(alvo).get_table_names()
    )
    command.downgrade(config, "0019")
    assert "proposta_licitante" not in inspect(alvo).get_table_names()
    command.upgrade(config, "0028")
