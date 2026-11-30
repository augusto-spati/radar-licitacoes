"""Retenção de pagina_bruta: o que sai, o que fica, simulação, lotes e idempotência depois."""

import copy
import json
import logging
import threading
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fakes import ClienteFalso, como_cliente
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from radar import cli
from radar.coleta import coletar_pendentes, planejar_janelas, retencao
from radar.coleta.modelos import ColetaJanela, ColetaRetrato, PaginaBruta
from radar.coleta.pncp import Pagina
from radar.coleta.retencao import limpar_paginas, medir_banco
from radar.comum import Base, Mensagem, fabrica_sessao
from radar.editais.modelos import Edital
from radar.processador import consumidor

RAIZ = Path(__file__).resolve().parent.parent.parent
AMOSTRA: dict[str, Any] = json.loads(
    (RAIZ / "tests" / "dados" / "registro_pregao.json").read_text(encoding="utf-8")
)
D1 = date(2026, 10, 1)
runner = CliRunner()


def _agora() -> datetime:
    return datetime.now(UTC)  # o banco carimba com now(): o corte usa o mesmo relógio


def _janela(sessao: Session, dia: date, status: str = "concluida", **campos: Any) -> ColetaJanela:
    base: dict[str, Any] = {"endpoint": "publicacao", "modalidade": 6, "paginas": 1}
    janela = ColetaJanela(
        **{**base, **campos}, data_ini=dia, data_fim=dia, status=status, registros=1
    )
    sessao.add(janela)
    sessao.flush()
    return janela


def _pagina(
    sessao: Session, janela: ColetaJanela, numero: int, idade_dias: float, processada: bool = True
) -> int:
    quando = _agora() - timedelta(days=idade_dias)
    pagina = PaginaBruta(
        janela_id=janela.id,
        numero_pagina=numero,
        conteudo={"data": [{"numeroControlePNCP": f"{janela.id}-{numero}"}] * 50},
        coletada_em=quando,
        processada_em=quando if processada else None,
    )
    sessao.add(pagina)
    sessao.flush()
    return pagina.id


def _ids(sessao: Session) -> set[int]:
    return set(sessao.scalars(select(PaginaBruta.id)))


def _cenario(sessao: Session) -> tuple[set[int], set[int]]:
    """(apagáveis, que ficam)."""
    concluida = _janela(sessao, D1)
    velha = {_pagina(sessao, concluida, 1, 40), _pagina(sessao, concluida, 2, 31)}
    ficam = {_pagina(sessao, concluida, 3, 10)}  # dentro da retenção
    ficam.add(_pagina(sessao, concluida, 4, 40, processada=False))  # o consumidor vai ler
    falha = _janela(sessao, D1 + timedelta(days=1), status="falha")
    ficam.add(_pagina(sessao, falha, 1, 40))  # a completude conta as páginas da janela
    andamento = _janela(sessao, D1 + timedelta(days=2), status="em_andamento")
    ficam.add(_pagina(sessao, andamento, 1, 40))
    pendente = _janela(sessao, D1 + timedelta(days=4), status="pendente")
    ficam.add(_pagina(sessao, pendente, 1, 40))
    vencido = _janela(  # lease vencido não protege
        sessao,
        D1 + timedelta(days=5),
        travada_por="morto",
        travada_ate=_agora() - timedelta(hours=1),
    )
    velha.add(_pagina(sessao, vencido, 1, 40))
    viva = _janela(
        sessao,
        D1 + timedelta(days=3),
        travada_por="outro",
        travada_ate=_agora() + timedelta(minutes=10),
    )
    ficam.add(_pagina(sessao, viva, 1, 40))  # lease vivo: alguém coleta agora
    retrato = ColetaRetrato(
        fonte="sanepar", status="concluido", iniciado_em=_agora() - timedelta(days=40)
    )
    sessao.add(retrato)
    sessao.flush()
    pagina_retrato = PaginaBruta(
        retrato_id=retrato.id,
        numero_pagina=1,
        formato="html",
        conteudo_texto="<html></html>",
        coletada_em=_agora() - timedelta(days=40),
        processada_em=_agora() - timedelta(days=40),
    )
    sessao.add(pagina_retrato)
    sessao.flush()
    ficam.add(pagina_retrato.id)  # retrato tem limpeza própria (limpar_brutos)
    sessao.commit()
    return velha, ficam


def test_apaga_so_as_paginas_que_ninguem_mais_le(sessao: Session) -> None:
    velha, ficam = _cenario(sessao)

    resumo = limpar_paginas(sessao, _agora(), dias=30)

    assert _ids(sessao) == ficam
    assert (resumo.linhas, resumo.lotes, resumo.simulado) == (3, 1, False)
    assert resumo.bytes_estimados > 0
    assert sessao.scalar(select(func.count()).select_from(ColetaJanela)) == 6  # janelas ficam


def test_dry_run_conta_igual_e_nao_apaga(sessao: Session) -> None:
    velha, ficam = _cenario(sessao)

    simulado = limpar_paginas(sessao, _agora(), dias=30, simular=True)

    assert _ids(sessao) == velha | ficam
    assert (simulado.linhas, simulado.lotes, simulado.simulado) == (3, 0, True)
    real = limpar_paginas(sessao, _agora(), dias=30)
    assert (real.linhas, real.bytes_estimados) == (simulado.linhas, simulado.bytes_estimados)


def test_apaga_em_lotes(sessao: Session) -> None:
    concluida = _janela(sessao, D1)
    for numero in range(1, 6):
        _pagina(sessao, concluida, numero, 40)
    sessao.commit()

    resumo = limpar_paginas(sessao, _agora(), dias=30, lote=2)

    assert (resumo.linhas, resumo.lotes) == (5, 3)
    assert _ids(sessao) == set()
    assert limpar_paginas(sessao, _agora(), dias=30, lote=2).linhas == 0


def test_dias_controla_o_corte(sessao: Session) -> None:
    velha, ficam = _cenario(sessao)
    assert limpar_paginas(sessao, _agora(), dias=35, simular=True).linhas == 2
    assert limpar_paginas(sessao, _agora(), dias=45, simular=True).linhas == 0


def test_parametros_invalidos(sessao: Session) -> None:
    with pytest.raises(ValueError):
        limpar_paginas(sessao, _agora(), dias=0)
    with pytest.raises(ValueError):
        limpar_paginas(sessao, _agora(), lote=0)


@pytest.fixture
def banco_limpo(engine: Engine) -> Iterator[Engine]:
    """Para testes com duas conexões de verdade (commits reais): esvazia as tabelas no fim."""
    yield engine
    with engine.begin() as conexao:
        conexao.execute(text("TRUNCATE pagina_bruta, coleta_janela RESTART IDENTITY CASCADE"))


def _esperar_bloqueio(engine: Engine, limite_s: float = 10.0) -> bool:
    """Espera alguma sessão parada em trava (o DELETE esperando a página regravada)."""
    fim = time.monotonic() + limite_s
    with engine.connect() as conexao:
        while time.monotonic() < fim:
            esperando = conexao.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity"
                    " WHERE wait_event_type = 'Lock' AND datname = current_database()"
                )
            ).scalar_one()
            conexao.rollback()
            if esperando:
                return True
            time.sleep(0.05)
    return False


def test_pagina_regravada_durante_o_delete_fica(banco_limpo: Engine) -> None:
    """A regrava a página 1 sem commitar; B limpa e bloqueia nela; A commita; a página fica.

    Quem garante é a repetição de `processada_em IS NOT NULL AND coletada_em < :corte` no
    próprio DELETE: na rechecagem (EvalPlanQual) a versão nova não passa. Sem ela, o
    `p.id = alvo.id` ainda casaria e a página regravada sumiria antes de o consumidor lê-la.
    """
    with Session(banco_limpo) as sessao:
        janela = _janela(sessao, D1, endpoint="atualizacao")
        ids = [_pagina(sessao, janela, n, 40) for n in (1, 2, 3)]
        sessao.commit()
    regravada = ids[0]

    a = banco_limpo.connect()
    transacao = a.begin()
    a.execute(
        text("UPDATE pagina_bruta SET processada_em = NULL, coletada_em = now() WHERE id = :id"),
        {"id": regravada},
    )
    resultado: dict[str, Any] = {}

    def limpar() -> None:
        try:
            with Session(banco_limpo) as sessao:
                resultado["resumo"] = limpar_paginas(sessao, _agora(), dias=30)
        except BaseException as erro:  # o assert de fora mostra o erro
            resultado["erro"] = erro

    b = threading.Thread(target=limpar)
    b.start()
    try:
        assert _esperar_bloqueio(banco_limpo), "o DELETE deveria esperar a página regravada"
    finally:
        transacao.commit()
        a.close()
        b.join(timeout=30)
    assert "erro" not in resultado, resultado.get("erro")
    assert resultado["resumo"].linhas == 2
    with Session(banco_limpo) as sessao:
        restam = sessao.execute(select(PaginaBruta.id, PaginaBruta.processada_em)).all()
    assert [tuple(linha) for linha in restam] == [(regravada, None)]  # ficou, ainda na fila


def _registro(numero: str) -> dict[str, Any]:
    registro = copy.deepcopy(AMOSTRA)
    registro["numeroControlePNCP"] = numero
    return registro


def _pagina_pncp(numero: int, total: int, registro: dict[str, Any]) -> Pagina:
    bruto = {"data": [registro], "totalPaginas": total, "numeroPagina": numero}
    return Pagina(registros=[registro], total_paginas=total, numero_pagina=numero, bruto=bruto)


def _processar_tudo(sessao: Session) -> list[str]:
    ids = sessao.scalars(
        select(PaginaBruta.id).where(PaginaBruta.processada_em.is_(None)).order_by(PaginaBruta.id)
    ).all()
    return [
        consumidor.processar_mensagem(
            sessao, Mensagem(pid, "pagina_coletada", {"pagina_id": pid}), {}, _agora()
        )
        for pid in ids
    ]


def _hashes(sessao: Session) -> list[str | None]:
    return list(sessao.scalars(select(Edital.hash_conteudo).order_by(Edital.id_na_fonte)))


def test_idempotencia_preservada_depois_da_limpeza(sessao: Session) -> None:
    planejar_janelas(sessao, "atualizacao", D1, D1, [6])
    roteiro = {
        ("atualizacao", D1, D1, 6, n): _pagina_pncp(n, 2, _registro(f"r{n}/2026")) for n in (1, 2)
    }
    coletar_pendentes(sessao, como_cliente(ClienteFalso(roteiro)), _agora())
    antigas = sessao.scalars(select(PaginaBruta.id)).all()
    assert _processar_tudo(sessao) == ["ok", "ok"]
    editais = _hashes(sessao)
    sessao.execute(update(PaginaBruta).values(coletada_em=func.now() - timedelta(days=40)))
    sessao.commit()

    assert limpar_paginas(sessao, _agora(), dias=30).linhas == 2

    # Mensagem repetida da página apagada: confirmada sem erro, edital intacto.
    for pid in antigas:
        mensagem = Mensagem(pid, "pagina_coletada", {"pagina_id": pid})
        assert consumidor.processar_mensagem(sessao, mensagem, {}, _agora()) == "ok"
    assert _hashes(sessao) == editais

    # Pelo caminho real de `_reabrir`: concluída antes de o dia acabar (em Brasília) volta a
    # ser coletada do zero, num lote novo, e conclui completa sem as páginas apagadas.
    lote_antes = sessao.scalars(select(ColetaJanela.lote)).one()
    cedo = datetime(D1.year, D1.month, D1.day, 12, tzinfo=ZoneInfo("America/Sao_Paulo"))
    sessao.execute(update(ColetaJanela).values(concluida_em=cedo))
    sessao.commit()
    falso = ClienteFalso(roteiro)
    resumo = coletar_pendentes(sessao, como_cliente(falso), _agora())
    assert (resumo.concluidas, resumo.falhas, resumo.registros) == (1, 0, 2)
    assert [chave[-1] for chave in falso.chamadas] == [1, 2]  # recomeçou da página 1
    janela = sessao.scalars(select(ColetaJanela)).one()
    assert (janela.status, janela.paginas, janela.registros) == ("concluida", 2, 2)
    assert janela.lote == lote_antes + 1
    assert _processar_tudo(sessao) == ["ok", "ok"]
    assert _hashes(sessao) == editais


def test_medir_banco_loga_e_avisa_acima_do_limite(
    sessao: Session, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    with caplog.at_level(logging.INFO, logger="radar.coleta.retencao"):
        tamanho = medir_banco(sessao)
    assert tamanho.total_bytes > 0
    assert len(tamanho.tabelas) == retencao.MAIORES_TABELAS
    assert [r.message for r in caplog.records] == ["banco_tamanho"]
    assert not tamanho.perto_do_limite

    caplog.clear()
    monkeypatch.setattr(retencao, "AVISO_BANCO_BYTES", 1)
    with caplog.at_level(logging.INFO, logger="radar.coleta.retencao"):
        assert medir_banco(sessao).perto_do_limite
    aviso = [r for r in caplog.records if r.message == "banco_perto_do_limite"]
    assert len(aviso) == 1 and aviso[0].levelno == logging.WARNING


# CLI: commita de verdade, então limpa as tabelas ao fim em vez de usar savepoint.


@pytest.fixture
def fabrica(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    fabrica = fabrica_sessao(engine)
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    monkeypatch.setattr(cli, "_agora", _agora)
    for variavel in (
        "RADAR_FILA",
        "RADAR_FILA_URL",
        "RADAR_FILA_JANELAS_URL",
        "RADAR_LIMPAR_PAGINAS",
        "RADAR_RETENCAO_PAGINAS_DIAS",
    ):
        monkeypatch.delenv(variavel, raising=False)
    yield fabrica
    tabelas = ", ".join(tabela.name for tabela in Base.metadata.sorted_tables)
    with engine.begin() as conexao:
        conexao.execute(text(f"TRUNCATE {tabelas} RESTART IDENTITY CASCADE"))


def test_cli_limpar_paginas_dry_run_e_real(fabrica: sessionmaker[Session]) -> None:
    with fabrica() as sessao:
        velha, ficam = _cenario(sessao)

    simulado = runner.invoke(cli.app, ["manutencao", "limpar-paginas", "--dry-run"])
    assert simulado.exit_code == 0, simulado.output
    assert "paginas brutas: 3 seriam apagadas" in simulado.output
    assert "banco:" in simulado.output and "pagina_bruta" in simulado.output
    with fabrica() as sessao:
        assert _ids(sessao) == velha | ficam

    real = runner.invoke(cli.app, ["manutencao", "limpar-paginas", "--dias", "30", "--lote", "1"])
    assert real.exit_code == 0, real.output
    assert "paginas brutas: 3 apagadas em 3 lotes" in real.output
    with fabrica() as sessao:
        assert _ids(sessao) == ficam


def _atualizar_sem_fontes(monkeypatch: pytest.MonkeyPatch, config: Path, *args: str) -> Any:
    monkeypatch.setattr(cli, "fontes_retrato", lambda: {})
    monkeypatch.setattr(cli, "_rodar_pncp", lambda *_a: 0)
    monkeypatch.setattr(cli, "_recusar_pncp_com_lease_vivo", lambda: None)  # o cenário tem lease
    return runner.invoke(cli.app, ["atualizar", "--config", str(config), *args])


@pytest.fixture
def config_filtro(tmp_path: Path) -> Path:
    caminho = tmp_path / "filtro.toml"
    caminho.write_text('ufs = ["SP"]\nmodalidades = [6]\n\n[linhas]\nperdas = ["x"]\n')
    return caminho


def test_atualizar_so_limpa_com_a_opcao(
    fabrica: sessionmaker[Session],
    config_filtro: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with fabrica() as sessao:
        velha, ficam = _cenario(sessao)
    medidas: list[int] = []

    def medir(sessao: Session) -> retencao.TamanhoBanco:
        tamanho = medir_banco(sessao)
        medidas.append(tamanho.total_bytes)
        return tamanho

    monkeypatch.setattr(cli, "medir_banco", medir)

    sem = _atualizar_sem_fontes(monkeypatch, config_filtro)
    assert sem.exit_code == 0, sem.output
    assert len(medidas) == 1 and medidas[0] > 0  # mede sempre, no fim
    with fabrica() as sessao:
        assert _ids(sessao) == velha | ficam

    monkeypatch.setenv("RADAR_LIMPAR_PAGINAS", "true")
    com = _atualizar_sem_fontes(monkeypatch, config_filtro)
    assert com.exit_code == 0, com.output
    assert "paginas brutas: 3 apagadas" in com.output
    assert com.output.strip().splitlines()[-1] == "resultado: sem falhas"
    with fabrica() as sessao:
        assert _ids(sessao) == ficam


def test_erro_na_limpeza_nao_falha_a_rodada(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def quebra(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("banco caiu")

    monkeypatch.setattr(cli, "limpar_paginas", quebra)
    monkeypatch.setattr(cli, "medir_banco", quebra)
    resultado = _atualizar_sem_fontes(monkeypatch, config_filtro, "--limpar-paginas")
    assert resultado.exit_code == 0, resultado.output
    assert resultado.output.strip().splitlines()[-1] == "resultado: sem falhas"


@pytest.mark.parametrize("valor", ["0", "30d"])
def test_retencao_invalida_sem_limpeza_nao_derruba_a_coleta(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch, valor: str
) -> None:
    monkeypatch.setenv("RADAR_RETENCAO_PAGINAS_DIAS", valor)
    resultado = _atualizar_sem_fontes(monkeypatch, config_filtro)
    assert resultado.exit_code == 0, resultado.output
    assert resultado.output.strip().splitlines()[-1] == "resultado: sem falhas"


@pytest.mark.parametrize("valor", ["0", "30d"])
def test_retencao_invalida_com_limpeza_pula_a_limpeza(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch, valor: str
) -> None:
    with fabrica() as sessao:
        velha, ficam = _cenario(sessao)
    monkeypatch.setenv("RADAR_LIMPAR_PAGINAS", "true")
    monkeypatch.setenv("RADAR_RETENCAO_PAGINAS_DIAS", valor)
    resultado = _atualizar_sem_fontes(monkeypatch, config_filtro)
    assert resultado.exit_code == 0, resultado.output
    assert "limpeza pulada" in resultado.output
    assert resultado.output.strip().splitlines()[-1] == "resultado: sem falhas"
    with fabrica() as sessao:
        assert _ids(sessao) == velha | ficam


def test_retencao_lida_do_ambiente(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with fabrica() as sessao:
        velha, ficam = _cenario(sessao)
    monkeypatch.setenv("RADAR_LIMPAR_PAGINAS", "true")
    monkeypatch.setenv("RADAR_RETENCAO_PAGINAS_DIAS", "45")  # nada tem mais de 40 dias
    resultado = _atualizar_sem_fontes(monkeypatch, config_filtro)
    assert resultado.exit_code == 0, resultado.output
    assert "paginas brutas: 0 apagadas" in resultado.output
    with fabrica() as sessao:
        assert _ids(sessao) == velha | ficam


def test_rollback_que_falha_tambem_e_contido(
    fabrica: sessionmaker[Session], config_filtro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def quebra(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("conexão caiu")

    monkeypatch.setattr(cli, "limpar_paginas", quebra)
    monkeypatch.setattr(cli, "medir_banco", quebra)
    monkeypatch.setattr(cli, "_medir_frescor", lambda *_a: {})
    monkeypatch.setattr(cli, "_com_fila", lambda *_a: (0, 0, 0))
    monkeypatch.setattr(Session, "rollback", quebra)  # o rollback do except também cai
    resultado = _atualizar_sem_fontes(monkeypatch, config_filtro, "--limpar-paginas")
    assert resultado.exit_code == 0, resultado.output
    assert resultado.output.strip().splitlines()[-1] == "resultado: sem falhas"
