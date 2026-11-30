from pathlib import Path

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory

RAIZ = Path(__file__).resolve().parents[2]


def test_cadeia_linear_ate_a_fonte_caesb() -> None:
    config = AlembicConfig(str(RAIZ / "alembic.ini"))
    config.set_main_option("script_location", str(RAIZ / "migrations"))
    script = ScriptDirectory.from_config(config)
    # 0030 (avisos do Querido Diário) sai da 0019 até o controlador religar a cadeia no merge.
    assert script.get_heads() == ["0030"]
    assert script.get_revision("0030").down_revision == "0019"
    assert script.get_revision("0019").down_revision == "0018"
    assert script.get_revision("0018").down_revision == "0017"
    assert script.get_revision("0017").down_revision == "0016"
    assert script.get_revision("0016").down_revision == "0015"
    assert script.get_revision("0015").down_revision == "0014"
    assert script.get_revision("0014").down_revision == "0013"
    assert script.get_revision("0013").down_revision == "0012"
    assert script.get_revision("0012").down_revision == "0011"
    assert script.get_revision("0011").down_revision == "0010"
    assert script.get_revision("0010").down_revision == "0009"
    assert script.get_revision("0009").down_revision == "0008"
    assert script.get_revision("0008").down_revision == "0007"
