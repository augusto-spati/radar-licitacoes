"""Gravação das propostas da Sanepar (idempotente), agregado por empresa e a rodada da coleta."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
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
    SaneparVarredura,
    concorrentes,
    gravar_licitacao_sanepar,
    propostas_do_edital,
)
from radar.processador.resultados_sanepar import (
    ResumoResultados,
    TravaPerdida,
    _nova,
    rodar_resultados_sanepar,
)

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


def test_fora_da_faixa_fica_sem_desconto_e_sem_posicao(sessao: Session) -> None:
    _gravar(sessao, "sanepar-detalhe-115-26-concluido.html", "115/26")

    propostas = propostas_do_edital(sessao, "sanepar", "OE-115/26")
    por_nome = {p.proponente.split()[0]: p for p in propostas}
    # Sanesi 12 mi, Real Visão 15,7 mi e Atexara 50 mi num máximo de 5,04 mi.
    for nome in ("SANESI", "REAL", "ATEXARA"):
        assert (por_nome[nome].situacao, por_nome[nome].posicao, por_nome[nome].desconto) == (
            "acima_do_maximo",
            None,
            None,
        )
    # Engetami deu exatamente o máximo: válida, desconto zero.
    assert (por_nome["ENGETAMI"].posicao, por_nome["ENGETAMI"].desconto) == (6, Decimal("0"))
    # As válidas pela posição, as fora da faixa no fim.
    assert [p.posicao for p in propostas] == [1, 2, 3, 4, 5, 6, None, None, None]


def test_pessoa_fisica_e_cpf_de_mei(sessao: Session) -> None:
    html = (
        _html("sanepar-detalhe-115-26-concluido.html")
        .replace("RIO GRANDE SANEAMENTO LTDA", "JOAO DA SILVA 123.456.789-09", 1)
        .replace("CONSTRUTORA MOGNO LTDA", "MARIA SOUZA", 1)
        .replace(
            "<span>POTENCIAL PLUS SERVICOS E INFRAESTRUTURA LTDA</span>",
            "<span>JOSE PEREIRA 12345678909</span>",
            1,
        )
    )
    gravar_licitacao_sanepar(sessao, _nova(ler_resultado(html, "115/26"), ["perdas"]), AGORA)
    sessao.flush()

    nomes = {p.proponente for p in propostas_do_edital(sessao, "sanepar", "OE-115/26")}
    assert "Pessoa física" in nomes
    assert not any("123" in n or "MARIA" in n or "JOAO" in n for n in nomes)
    contrato = sessao.get(ContratoSanepar, "70906")
    assert contrato is not None and contrato.contratada == "Pessoa física"
    lista = concorrentes(sessao, "perdas", "PR")
    assert "Pessoa física" not in {c.proponente for c in lista.concorrentes}
    assert lista.disputas == 1


def test_dois_lotes_gravam_cada_um_com_o_seu_maximo(sessao: Session) -> None:
    _gravar(sessao, "sanepar-detalhe-sintetico-dois-lotes.html", "372/25")

    lote2 = [p for p in propostas_do_edital(sessao, "sanepar", "OE-372/25") if p.lote == "2"]
    assert [(p.proponente, p.posicao, p.situacao, p.desconto) for p in lote2] == [
        ("F. IMM. BRASIL LTDA", 1, "vencedora", Decimal("0.2500")),
        ("CONSTRUTORA MOGNO LTDA", 2, "participante", Decimal("0.0500")),
    ]
    lido = concorrentes(sessao, "perdas", "PR")
    assert lido.disputas == 2
    mogno = next(c for c in lido.concorrentes if c.proponente == "CONSTRUTORA MOGNO LTDA")
    assert (mogno.participacoes, mogno.vitorias) == (2, 1)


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
    assert primeiro.posicao_media == Decimal("2.0")  # 4ª, 1ª e 1ª
    assert primeiro.ultima_participacao == date(2026, 6, 19)
    # Atexara: só lances de 50 mi, todos fora da faixa: sem mediana e sem posição.
    atexara = next(c for c in lido.concorrentes if c.proponente.startswith("ATEXARA"))
    assert (atexara.participacoes, atexara.fora_da_faixa) == (2, 2)
    assert (atexara.desconto_mediano, atexara.posicao_media) == (None, None)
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


def _rodar(
    sessao: Session,
    rotas: dict[str, httpx.Response],
    chamadas: list[str] | None = None,
    **opcoes: Any,
) -> ResumoResultados:
    argumentos: dict[str, Any] = {
        "desde": date(2025, 10, 1),
        "limite": 4,
        "agora": AGORA,
        "termos": ("VAZAMENTO",),
    } | opcoes
    with _cliente(rotas, [] if chamadas is None else chamadas) as cliente:
        return rodar_resultados_sanepar(sessao, cliente, CRITERIOS, **argumentos)


def test_rodada_le_as_encerradas_ate_o_limite_e_nao_rele(sessao: Session) -> None:
    chamadas: list[str] = []
    rotas = _rotas()
    rotas[url_detalhe("229/26")] = httpx.Response(404)
    rotas[url_detalhe("219/26")] = httpx.Response(
        200, text=_html("sanepar-detalhe-230-24-sem-propostas.html")
    )
    resumo = _rodar(sessao, rotas, chamadas)

    # 229/26 (404), 219/26, 115/26 e 372/25: a lista para em 255/25 (julho de 2025).
    assert resumo.alvos["lista"] == 4
    assert (resumo.lidas, resumo.com_propostas, resumo.falhas) == (3, 2, 1)
    assert resumo.propostas == 15
    assert resumo.requisicoes == 5
    assert _contar(sessao, PropostaLicitante) == 15
    estado = sessao.get(SaneparVarredura, "VAZAMENTO")
    assert estado is not None and estado.concluida

    chamadas.clear()
    segunda = _rodar(sessao, rotas, chamadas)
    # O 229/26 deu 404 e ficou marcado; os lidos não são pedidos de novo: só a página 0, que
    # já tem licitação lida, encerra a passada do topo do termo concluído.
    assert segunda.alvos["lista"] == 0
    assert chamadas == [url_encerradas("VAZAMENTO", 0)]
    marcado = sessao.get(LicitacaoSanepar, "OE-229/26")
    assert marcado is not None and (marcado.erro or "").startswith("HTTP 404")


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
    resumo = _rodar(sessao, _rotas(), chamadas, desde=date(2026, 1, 1), limite=1, termos=())

    assert resumo.alvos["radar"] == 1
    assert chamadas == [url_detalhe("115/26")]
    assert len(propostas_do_edital(sessao, "sanepar", "OE-115/26")) == 9


def test_rodada_rele_quem_tem_propostas_e_ainda_nao_tem_contrato(sessao: Session) -> None:
    html = _html("sanepar-detalhe-115-26-concluido.html")
    sem_contrato = html[: html.index('<ul class="sli-contract-links">')] + "</body></html>"
    gravar_licitacao_sanepar(
        sessao, _nova(ler_resultado(sem_contrato, "115/26"), ["perdas"]), AGORA - timedelta(days=8)
    )
    sessao.commit()
    chamadas: list[str] = []

    resumo = _rodar(sessao, _rotas(), chamadas, termos=())

    # Homologada em 19/06/2026 (163 dias antes de AGORA): passou dos 120 dias, não relê.
    assert resumo.alvos["sem_contrato"] == 0

    agora = datetime(2026, 7, 20, 12, 0, tzinfo=FUSO)  # 31 dias depois da homologação
    resumo = _rodar(sessao, _rotas(), chamadas, termos=(), agora=agora)
    assert resumo.alvos["sem_contrato"] == 0  # lida há menos de 7 dias (AGORA - 8 > agora)
    licitacao = sessao.get(LicitacaoSanepar, "OE-115/26")
    assert licitacao is not None
    licitacao.lido_em = agora - timedelta(days=8)
    sessao.commit()
    resumo = _rodar(sessao, _rotas(), chamadas, termos=(), agora=agora)
    assert resumo.alvos["sem_contrato"] == 1
    assert sessao.get(ContratoSanepar, "70906") is not None


def test_pagina_da_lista_com_erro_para_so_o_termo_e_guarda_o_checkpoint(sessao: Session) -> None:
    rotas = _rotas()
    rotas[url_encerradas("PERDAS", 0)] = httpx.Response(500)
    rotas[url_detalhe("229/26")] = httpx.Response(404)
    rotas[url_detalhe("219/26")] = httpx.Response(404)

    resumo = _rodar(sessao, rotas, termos=("PERDAS", "VAZAMENTO"), limite=10)

    assert resumo.falhas_lista == 1
    assert resumo.alvos["lista"] == 4  # o VAZAMENTO seguiu depois do 500 no PERDAS
    perdas = sessao.get(SaneparVarredura, "PERDAS")
    assert perdas is not None
    assert (perdas.proxima_pagina, perdas.concluida, perdas.falhas) == (0, False, 1)


def test_varredura_retoma_da_pagina_onde_parou(sessao: Session) -> None:
    lista = _html("sanepar-lista-concluido-vazamento-p0.html")
    rotas = _rotas()
    rotas[url_encerradas("VAZAMENTO", 1)] = httpx.Response(200, text=lista)
    chamadas: list[str] = []

    # Com `desde` em 2023 a página 0 não encerra o termo; o teto de 1 GET acaba no meio dela.
    _rodar(sessao, rotas, chamadas, desde=date(2023, 1, 1), limite=1, max_requisicoes=1)
    estado = sessao.get(SaneparVarredura, "VAZAMENTO")
    assert estado is not None
    assert (estado.proxima_pagina, estado.concluida) == (0, False)  # limite no meio da página

    chamadas.clear()
    rotas[url_detalhe("229/26")] = httpx.Response(404)
    _rodar(sessao, rotas, chamadas, desde=date(2023, 1, 1), limite=40, max_requisicoes=200)
    assert url_encerradas("VAZAMENTO", 1) in chamadas
    estado = sessao.get(SaneparVarredura, "VAZAMENTO")
    assert estado is not None and estado.concluida  # página 1: 24 de 24, fim da lista


def test_detalhe_ilegivel_fica_registrado_e_a_rodada_segue(sessao: Session) -> None:
    rotas = _rotas()
    rotas[url_detalhe("229/26")] = httpx.Response(
        200, text=_html("sanepar-detalhe-115-26-concluido.html").replace("3.404.937,04", "3.404")
    )
    rotas[url_detalhe("219/26")] = httpx.Response(200, text="<html>sem título</html>")

    resumo = _rodar(sessao, rotas)

    assert (resumo.falhas, resumo.lidas) == (2, 2)
    erro = sessao.get(LicitacaoSanepar, "OE-229/26")
    assert erro is not None and erro.erro is not None and "ambíguo" in erro.erro
    assert erro.propostas == 0


def test_rodada_para_no_bloqueio(sessao: Session) -> None:
    rotas = _rotas()
    rotas[url_detalhe("229/26")] = httpx.Response(429)
    with pytest.raises(ErroFonte):
        _rodar(sessao, rotas)


def test_rodada_respeita_o_teto_de_requisicoes(sessao: Session) -> None:
    chamadas: list[str] = []
    resumo = _rodar(sessao, _rotas(), chamadas, limite=10, max_requisicoes=2)

    assert len(chamadas) == 2
    assert resumo.requisicoes == 2
    assert resumo.teto_atingido


def test_rodada_para_se_perder_a_trava(sessao: Session) -> None:
    respostas = iter([True, True, False])
    chamadas: list[str] = []
    with pytest.raises(TravaPerdida):
        _rodar(sessao, _rotas(), chamadas, renovar=lambda: next(respostas))
    assert len(chamadas) == 2


class _Rotas(dict[str, httpx.Response]):
    """Rotas com um padrão para o que não estiver nelas (404 ou detalhe ilegível)."""

    def __init__(self, base: dict[str, httpx.Response], padrao: httpx.Response) -> None:
        super().__init__(base)
        self.padrao = padrao

    def get(self, chave: str, _padrao: object = None) -> httpx.Response:  # type: ignore[override]
        return self[chave] if chave in self else self.padrao


def _listas(*termos: str) -> dict[str, httpx.Response]:
    lista = _html("sanepar-lista-concluido-vazamento-p0.html")
    return {url_encerradas(t, p): httpx.Response(200, text=lista) for t in termos for p in (0, 1)}


def test_termo_concluido_nao_rouba_a_verba_dos_outros(sessao: Session) -> None:
    """A simulação da re-revisão: VAZAMENTO concluído, PERDAS nunca visto, teto de 2 GETs."""
    rotas = _Rotas(_listas("VAZAMENTO", "PERDAS"), httpx.Response(404))
    _rodar(sessao, rotas, desde=date(2023, 1, 1), limite=100, max_requisicoes=500)
    estado = sessao.get(SaneparVarredura, "VAZAMENTO")
    assert estado is not None and estado.concluida

    pedidas: list[list[str]] = []
    for _ in range(3):
        chamadas: list[str] = []
        _rodar(
            sessao,
            rotas,
            chamadas,
            desde=date(2023, 1, 1),
            limite=100,
            max_requisicoes=2,
            termos=("VAZAMENTO", "PERDAS"),
        )
        pedidas.append(chamadas)

    # Rodízio: o PERDAS (nunca processado) vai primeiro e avança.
    perdas = sessao.get(SaneparVarredura, "PERDAS")
    assert perdas is not None
    assert pedidas[0][0] == url_encerradas("PERDAS", 0)
    # Os detalhes 404 ficaram marcados: nenhuma rodada pede de novo um que já deu 404.
    detalhes = [u for rodada in pedidas for u in rodada if "/licitacao/detalhe/" in u]
    assert len(detalhes) == len(set(detalhes))
    # O VAZAMENTO concluído também volta à vez dele, mas só a página do topo.
    assert url_encerradas("VAZAMENTO", 1) not in [u for rodada in pedidas for u in rodada]


def test_detalhe_ilegivel_nao_desfaz_o_checkpoint(sessao: Session) -> None:
    rotas = _Rotas(_listas("VAZAMENTO"), httpx.Response(200, text="<html>vazio</html>"))

    resumo = _rodar(sessao, rotas, desde=date(2023, 1, 1), limite=100, max_requisicoes=500)

    assert resumo.falhas > 0  # os detalhes ilegíveis
    estado = sessao.get(SaneparVarredura, "VAZAMENTO")
    assert estado is not None and estado.concluida
    # E as leituras com erro continuam gravadas depois dos rollbacks.
    erros = sessao.scalars(select(LicitacaoSanepar).where(LicitacaoSanepar.erro.is_not(None)))
    assert len(erros.all()) == resumo.falhas


def test_pagina_com_erro_permanente_e_pulada_depois_de_tres_falhas(sessao: Session) -> None:
    rotas = _Rotas(_listas("VAZAMENTO"), httpx.Response(404))
    rotas[url_encerradas("VAZAMENTO", 1)] = httpx.Response(500)
    opcoes: dict[str, Any] = {"desde": date(2023, 1, 1), "limite": 100, "max_requisicoes": 500}

    _rodar(sessao, rotas, **opcoes)
    for _ in range(2):
        estado = sessao.get(SaneparVarredura, "VAZAMENTO")
        assert estado is not None and estado.proxima_pagina == 1
        _rodar(sessao, rotas, **opcoes)

    estado = sessao.get(SaneparVarredura, "VAZAMENTO")
    assert estado is not None
    assert (estado.proxima_pagina, estado.falhas) == (2, 0)  # na 3ª falha, pulou a página 1


def test_migracao_0028_sobe_e_desce(banco_migracao: tuple[AlembicConfig, Engine]) -> None:
    config, alvo = banco_migracao
    command.upgrade(config, "0024")
    assert {
        "licitacao_sanepar",
        "proposta_licitante",
        "contrato_sanepar",
        "sanepar_varredura",
    } <= set(inspect(alvo).get_table_names())
    command.downgrade(config, "0019")
    assert "proposta_licitante" not in inspect(alvo).get_table_names()
    command.upgrade(config, "0024")
