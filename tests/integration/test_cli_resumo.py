"""`radar resumo enviar`: idempotência, dry-run, falha do SES e o `GET /api/agenda.ics`."""

from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from test_api import (
    AGORA,
    _perfil_real,
    _registro,
    _SessaoEmprestada,
    config_filtro,  # noqa: F401 (fixture)
)
from test_cli import _truncar
from typer.testing import CliRunner

from radar import cli
from radar.api.app import criar_app
from radar.comum import CorreioMemoria, fabrica_sessao
from radar.editais import ResumoEnviado, gravar_triagem, mudancas_desde, registrar
from radar.editais.modelos import Edital

runner = CliRunner()
DESTINO = "destino@exemplo.com"
PERTO = "pncp-perto/2026"
LONGE = "pncp-longe/2026"


@pytest.fixture
def fabrica(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    config_filtro: Path,  # noqa: F811
) -> Iterator[sessionmaker[Session]]:
    fabrica = fabrica_sessao(engine)
    monkeypatch.setattr(cli, "_criar_sessao", lambda: fabrica())
    monkeypatch.setattr(cli, "_agora", lambda: AGORA)
    monkeypatch.setenv("RADAR_RESUMO_DESTINATARIOS", DESTINO)
    monkeypatch.setenv("RADAR_RESUMO_REMETENTE", "remetente@exemplo.com")
    monkeypatch.setenv("RADAR_URL_PAINEL", "https://painel.exemplo")
    # Sem coleta no banco o PNCP sai "atrasado"; a falha de coleta tem teste unitário próprio.
    monkeypatch.setattr(cli, "falhas_de_coleta", lambda *_: [])
    yield fabrica
    _truncar(engine)


@pytest.fixture
def correio(monkeypatch: pytest.MonkeyPatch) -> CorreioMemoria:
    memoria = CorreioMemoria()
    monkeypatch.setattr(cli, "_criar_correio", lambda: memoria)
    return memoria


def _base(fabrica: sessionmaker[Session]) -> None:
    """Um triado que encerra em 2 dias e um novo que encerra em 15."""
    with fabrica() as sessao:
        registrar(
            sessao,
            [
                _registro(PERTO, "Troca de hidrometro", encerramento="2026-11-28T10:00:00"),
                _registro(LONGE, "Pesquisa de vazamento"),
            ],
        )
        sessao.execute(update(Edital).values(primeiro_visto_em=AGORA - timedelta(days=10)))
        sessao.execute(
            update(Edital)
            .where(Edital.id_na_fonte == LONGE)
            .values(primeiro_visto_em=AGORA - timedelta(hours=2))
        )
        gravar_triagem(sessao, "pncp", PERTO, "participar", None, "local", AGORA)
        _perfil_real(sessao)
        sessao.commit()


def _enviar(config: Path, *extra: str) -> object:
    return runner.invoke(cli.app, ["resumo", "enviar", "--config", str(config), *extra])


def test_envia_uma_vez_por_dia(
    fabrica: sessionmaker[Session],
    correio: CorreioMemoria,
    config_filtro: Path,  # noqa: F811
) -> None:
    _base(fabrica)

    primeiro = _enviar(config_filtro)
    segundo = _enviar(config_filtro)

    assert primeiro.exit_code == 0, primeiro.output  # type: ignore[attr-defined]
    assert segundo.exit_code == 0, segundo.output  # type: ignore[attr-defined]
    assert "já enviado hoje" in segundo.output  # type: ignore[attr-defined]
    assert len(correio.enviadas) == 1
    mensagem = correio.enviadas[0]
    assert mensagem.destinatario == DESTINO
    assert mensagem.assunto == "Radar 26/11: 1 prazo crítico, 1 novo"
    assert "https://painel.exemplo/#/edital/pncp~pncp-perto%2F2026" in mensagem.texto
    assert "resultado:" not in primeiro.output  # type: ignore[attr-defined]
    (anexo,) = mensagem.anexos
    ics = anexo.conteudo.decode("utf-8")
    assert anexo.nome == "radar.ics" and ics.count("BEGIN:VEVENT") == 1
    with fabrica() as sessao:
        linha = sessao.scalars(select(ResumoEnviado)).one()
    assert linha.dia == AGORA.date() and linha.destinatario == DESTINO
    assert linha.id_mensagem == "memoria-1"


def test_dry_run_imprime_e_nao_grava(
    fabrica: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_filtro: Path,  # noqa: F811
) -> None:
    _base(fabrica)
    monkeypatch.setattr(cli, "_criar_correio", lambda: pytest.fail("dry-run não cria correio"))

    resultado = _enviar(config_filtro, "--dry-run")

    assert resultado.exit_code == 0, resultado.output  # type: ignore[attr-defined]
    assert "Assunto: Radar 26/11: 1 prazo crítico, 1 novo" in resultado.output  # type: ignore[attr-defined]
    assert "PRAZOS CRÍTICOS" in resultado.output  # type: ignore[attr-defined]
    assert "anexo radar.ics: 1 eventos" in resultado.output  # type: ignore[attr-defined]
    with fabrica() as sessao:
        assert sessao.scalar(select(func.count()).select_from(ResumoEnviado)) == 0


def test_dry_run_sem_destinatario_configurado(
    fabrica: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_filtro: Path,  # noqa: F811
) -> None:
    monkeypatch.delenv("RADAR_RESUMO_DESTINATARIOS")
    resultado = _enviar(config_filtro, "--dry-run")
    assert resultado.exit_code == 0, resultado.output  # type: ignore[attr-defined]
    assert "nada novo" in resultado.output  # type: ignore[attr-defined]


def test_sem_destinatario_sai_com_2(
    fabrica: sessionmaker[Session],
    correio: CorreioMemoria,
    monkeypatch: pytest.MonkeyPatch,
    config_filtro: Path,  # noqa: F811
) -> None:
    monkeypatch.delenv("RADAR_RESUMO_DESTINATARIOS")
    assert _enviar(config_filtro).exit_code == 2  # type: ignore[attr-defined]
    assert correio.enviadas == []


def test_falha_do_ses_nao_grava_e_a_proxima_reenvia(
    fabrica: sessionmaker[Session],
    correio: CorreioMemoria,
    config_filtro: Path,  # noqa: F811
) -> None:
    _base(fabrica)
    correio.falhar = True

    falhou = _enviar(config_filtro)

    assert falhou.exit_code == 1  # type: ignore[attr-defined]
    with fabrica() as sessao:
        assert sessao.scalar(select(func.count()).select_from(ResumoEnviado)) == 0
    correio.falhar = False
    assert _enviar(config_filtro).exit_code == 0  # type: ignore[attr-defined]
    assert len(correio.enviadas) == 1


def test_novos_contam_desde_o_ultimo_envio(
    fabrica: sessionmaker[Session],
    correio: CorreioMemoria,
    config_filtro: Path,  # noqa: F811
) -> None:
    _base(fabrica)
    with fabrica() as sessao:
        # Resumo de ontem, depois que o LONGE apareceu: hoje ele não é mais novo.
        sessao.add(
            ResumoEnviado(
                dia=AGORA.date() - timedelta(days=1),
                destinatario=DESTINO,
                enviado_em=AGORA - timedelta(hours=1),
            )
        )
        sessao.commit()

    assert _enviar(config_filtro).exit_code == 0  # type: ignore[attr-defined]
    assert correio.enviadas[0].assunto == "Radar 26/11: 1 prazo crítico"


def test_mudancas_sem_tabela_e_com_tabela(sessao: Session) -> None:
    # Banco de antes da 0020 (o que mudou): sem a tabela. O DDL é desfeito no rollback.
    sessao.execute(text("DROP TABLE edital_mudanca"))
    assert sessao.scalar(text("SELECT to_regclass('edital_mudanca')")) is None
    assert mudancas_desde(sessao, AGORA) is None
    # Tabela mínima, sem a coluna `relevante` (rollback ao fim do teste).
    sessao.execute(
        text(
            "CREATE TABLE edital_mudanca (fonte text, id_na_fonte text, momento timestamptz, "
            "campo text, valor_anterior text, valor_novo text)"
        )
    )
    sessao.execute(
        text(
            "INSERT INTO edital_mudanca VALUES "
            "('pncp', 'a', :antes, 'objeto', 'x', 'y'), ('pncp', 'b', :depois, 'objeto', 'x', 'z')"
        ),
        {"antes": AGORA - timedelta(days=2), "depois": AGORA},
    )
    (mudanca,) = mudancas_desde(sessao, AGORA - timedelta(days=1)) or []
    assert (mudanca.id_na_fonte, mudanca.valor_novo) == ("b", "z")


def test_agenda_ics_so_dos_triados(sessao: Session, config_filtro: Path) -> None:  # noqa: F811
    registrar(
        sessao,
        [
            _registro(PERTO, "Troca de hidrometro", encerramento="2026-11-28T10:00:00"),
            _registro(LONGE, "Pesquisa de vazamento"),
        ],
    )
    gravar_triagem(sessao, "pncp", PERTO, "avaliando", None, "local", AGORA)
    _perfil_real(sessao)
    sessao.flush()
    fabrica = cast(Callable[[], Session], lambda: _SessaoEmprestada(sessao))
    cliente = TestClient(criar_app(fabrica, config_filtro, relogio=lambda: AGORA))

    resposta = cliente.get("/api/agenda.ics")

    assert resposta.status_code == 200
    assert resposta.headers["content-type"].startswith("text/calendar")
    assert 'filename="radar.ics"' in resposta.headers["content-disposition"]
    corpo = resposta.text
    assert corpo.count("BEGIN:VEVENT") == 1
    assert "DTSTART:20261128T130000Z" in corpo
    assert "\r\n" in corpo


def test_agenda_le_prazos_do_processo_da_analise(sessao: Session) -> None:
    from test_api import _gravar_analise

    from radar.analise import carregar_config_ia
    from radar.editais import carregar_criterios as carregar
    from radar.editais import eventos_da_agenda, filtrar

    registrar(sessao, [_registro(LONGE, "Pesquisa de vazamento")])
    _gravar_analise(sessao, LONGE)
    sessao.execute(
        text("UPDATE analise_edital SET exigencias = CAST(:e AS jsonb) WHERE id_na_fonte = :id"),
        {
            "e": '{"prazos_processo": [{"tipo": "visita_tecnica", "data": "2026-12-02", '
            '"hora": "09:00"}, {"tipo": "impugnacao", "dias_antes": 3}]}',
            "id": LONGE,
        },
    )
    modelo = carregar_config_ia(Path(cli.RAIZ_REPOSITORIO) / "config" / "ia.toml").modelo_padrao
    criterios = carregar(Path(cli.RAIZ_REPOSITORIO) / "config" / "filtro.toml")
    editais = [e for e in filtrar(sessao, criterios, AGORA, limite=None) if e.id_na_fonte == LONGE]

    eventos = eventos_da_agenda(sessao, editais, modelo, None)

    assert sorted(e.uid.split("-")[0] for e in eventos) == ["encerramento", "visita_tecnica"]
    # Sem análise do modelo: só o encerramento.
    assert len(eventos_da_agenda(sessao, editais, "outro-modelo", None)) == 1


def _suspender(fabrica: sessionmaker[Session], id_na_fonte: str) -> None:
    with fabrica() as sessao:
        sessao.execute(
            update(Edital)
            .where(Edital.id_na_fonte == id_na_fonte)
            .values(situacao_normalizada="outra", situacao_original="Suspensa")
        )
        sessao.commit()


def test_triado_suspenso_entra_em_alterados_e_cancela_na_agenda(
    fabrica: sessionmaker[Session],
    correio: CorreioMemoria,
    engine: Engine,
    config_filtro: Path,  # noqa: F811
) -> None:
    """I1: sem a tabela de mudanças, o triado que saiu dos abertos aparece pela situação."""
    _base(fabrica)
    _suspender(fabrica, PERTO)
    # Banco de antes da 0020: tira a tabela do caminho só durante o envio.
    with engine.begin() as conexao:
        conexao.execute(text("ALTER TABLE edital_mudanca RENAME TO edital_mudanca_fora"))
    try:
        resultado = _enviar(config_filtro)
    finally:
        with engine.begin() as conexao:
            conexao.execute(text("ALTER TABLE edital_mudanca_fora RENAME TO edital_mudanca"))

    assert resultado.exit_code == 0, resultado.output  # type: ignore[attr-defined]
    mensagem = correio.enviadas[0]
    assert mensagem.assunto == "Radar 26/11: 1 novo, 1 alterado"
    assert "[Vamos participar] " in mensagem.texto
    assert "saiu dos abertos: Suspensa" in mensagem.texto
    ics = mensagem.anexos[0].conteudo.decode("utf-8")
    assert ics.count("BEGIN:VEVENT") == 1 and "STATUS:CANCELLED" in ics


def test_mudanca_de_situacao_de_triado_fora_dos_abertos_com_tabela(
    fabrica: sessionmaker[Session],
    correio: CorreioMemoria,
    engine: Engine,
    config_filtro: Path,  # noqa: F811
) -> None:
    """I1 com a frente "o que mudou": a mudança do edital suspenso entra; a natural, não."""
    _base(fabrica)
    _suspender(fabrica, PERTO)
    # A tabela de verdade (0020): a coluna `relevante` separa a suspensão da mudança natural.
    with engine.begin() as conexao:
        conexao.execute(
            text(
                "INSERT INTO edital_mudanca (fonte, id_na_fonte, momento, campo, "
                "valor_anterior, valor_novo, origem, relevante) VALUES "
                "('pncp', :perto, :quando, 'situacao', 'Divulgada no PNCP', 'Suspensa', "
                "'coleta', true),"
                "('pncp', :longe, :quando, 'situacao', 'Divulgada no PNCP', 'Em julgamento', "
                "'coleta', false)"
            ),
            {"perto": PERTO, "longe": LONGE, "quando": AGORA - timedelta(hours=1)},
        )
    try:
        assert _enviar(config_filtro).exit_code == 0  # type: ignore[attr-defined]
    finally:
        with engine.begin() as conexao:
            conexao.execute(text("DELETE FROM edital_mudanca"))
    texto = correio.enviadas[0].texto
    assert "ALTERADOS (1)" in texto
    assert "situação: Divulgada no PNCP → Suspensa" in texto
    assert "Em julgamento" not in texto


def test_varios_destinatarios_com_falha_parcial(
    fabrica: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_filtro: Path,  # noqa: F811
) -> None:
    from radar.comum import ErroCorreio, MensagemEmail

    class _FalhaNoPrimeiro(CorreioMemoria):
        def enviar(self, mensagem: MensagemEmail) -> str:
            if mensagem.destinatario == "a@exemplo.com":
                raise ErroCorreio("falha simulada")
            return super().enviar(mensagem)

    correio = _FalhaNoPrimeiro()
    monkeypatch.setattr(cli, "_criar_correio", lambda: correio)
    monkeypatch.setenv("RADAR_RESUMO_DESTINATARIOS", "a@exemplo.com,b@exemplo.com")
    _base(fabrica)

    resultado = _enviar(config_filtro)

    assert resultado.exit_code == 1  # type: ignore[attr-defined]
    assert [m.destinatario for m in correio.enviadas] == ["b@exemplo.com"]
    with fabrica() as sessao:
        assert sessao.scalars(select(ResumoEnviado.destinatario)).all() == ["b@exemplo.com"]


def _tabela_mudanca(sessao: Session, schema: str = "public", relevante: bool = False) -> None:
    coluna = ", relevante boolean NOT NULL" if relevante else ""
    # Troca a tabela da 0020 por uma mínima; o DDL é desfeito no rollback da sessão de teste.
    sessao.execute(text(f"DROP TABLE IF EXISTS {schema}.edital_mudanca"))
    sessao.execute(
        text(
            f"CREATE TABLE {schema}.edital_mudanca (fonte text, id_na_fonte text, "
            f"momento timestamptz, campo text, valor_anterior text, valor_novo text{coluna})"
        )
    )


def test_com_coluna_relevante_vale_so_ela(sessao: Session) -> None:
    """R2: a reabertura ("Divulgada no PNCP") é relevante para a frente "o que mudou" e não
    casa com o regex; com a coluna, o resumo confia nela."""
    _tabela_mudanca(sessao, relevante=True)
    sessao.execute(
        text(
            "INSERT INTO edital_mudanca VALUES "
            "('pncp', 'reaberto', :q, 'situacao', 'Suspensa', 'Divulgada no PNCP', true),"
            "('pncp', 'natural', :q, 'situacao', 'Divulgada no PNCP', 'Em julgamento', false),"
            "('pncp', 'irrelevante', :q, 'objeto', 'a', 'b', false)"
        ),
        {"q": AGORA},
    )
    mudancas = mudancas_desde(sessao, AGORA - timedelta(days=1)) or []
    assert [m.id_na_fonte for m in mudancas] == ["reaberto"]


def test_sem_coluna_relevante_o_regex_filtra_e_so_conta_o_schema_atual(sessao: Session) -> None:
    """R3: uma `edital_mudanca` com `relevante` noutro schema não liga o filtro da coluna."""
    sessao.execute(text("CREATE SCHEMA outro"))
    _tabela_mudanca(sessao, schema="outro", relevante=True)
    _tabela_mudanca(sessao)
    sessao.execute(
        text(
            "INSERT INTO edital_mudanca VALUES "
            "('pncp', 'suspenso', :q, 'situacao', 'Divulgada no PNCP', 'Suspensa'),"
            "('pncp', 'natural', :q, 'situacao', 'Divulgada no PNCP', 'Em julgamento'),"
            "('pncp', 'data', :q, 'data_encerramento_proposta', 'x', 'y')"
        ),
        {"q": AGORA},
    )
    mudancas = mudancas_desde(sessao, AGORA - timedelta(days=1)) or []
    assert sorted(m.id_na_fonte for m in mudancas) == ["data", "suspenso"]


def test_editais_das_mudancas_numa_consulta_nas_ufs_e_na_janela(
    sessao: Session,
    config_filtro: Path,  # noqa: F811
) -> None:
    """R1: só UFs do filtro, sem o "Não vamos", e fora dos abertos só com prazo recente."""
    from radar.editais import Mudanca, carregar_criterios, editais_das_mudancas

    registrar(
        sessao,
        [
            _registro("sp/2026", "Troca de hidrometro"),
            _registro("rj/2026", "Troca de hidrometro", uf="RJ"),
            _registro("velho/2026", "Troca de hidrometro", encerramento="2026-08-01T10:00:00"),
            _registro("recente/2026", "Troca de hidrometro", encerramento="2026-11-24T10:00:00"),
            _registro("descartado/2026", "Troca de hidrometro"),
            _registro("outra-linha/2026", "Compra de cadeiras"),
        ],
    )
    sessao.execute(
        update(Edital)
        .where(Edital.id_na_fonte.in_(["velho/2026", "recente/2026"]))
        .values(situacao_normalizada="encerrada", situacao_original="Revogada")
    )
    gravar_triagem(sessao, "pncp", "descartado/2026", "nao_vamos", None, "local", AGORA)
    sessao.flush()
    chaves = [
        "sp/2026",
        "rj/2026",
        "velho/2026",
        "recente/2026",
        "descartado/2026",
        "outra-linha/2026",
        "inexistente/2026",
    ]
    mudancas = [Mudanca("pncp", c, AGORA, "objeto", "a", "b") for c in chaves]
    criterios = carregar_criterios(config_filtro)

    achados = editais_das_mudancas(sessao, criterios, mudancas, [], None, AGORA)

    assert sorted(e.id_na_fonte for e in achados) == ["recente/2026", "sp/2026"]
    # Os conhecidos (a base dos abertos) não são carregados de novo.
    conhecidos = [("pncp", "sp/2026")]
    assert [
        e.id_na_fonte
        for e in editais_das_mudancas(sessao, criterios, mudancas, conhecidos, None, AGORA)
    ] == ["recente/2026"]
