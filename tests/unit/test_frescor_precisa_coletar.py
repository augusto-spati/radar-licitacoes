from datetime import UTC, datetime, timedelta

from radar.coleta.frescor import precisa_coletar

AGORA = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def test_sem_dado_coleta() -> None:
    assert precisa_coletar(None, AGORA, 12)


def test_dado_recente_pula() -> None:
    assert not precisa_coletar(AGORA - timedelta(hours=3), AGORA, 12)


def test_dado_de_ontem_coleta() -> None:
    assert precisa_coletar(AGORA - timedelta(hours=26), AGORA, 12)


def test_no_limite_coleta() -> None:
    assert precisa_coletar(AGORA - timedelta(hours=12), AGORA, 12)
