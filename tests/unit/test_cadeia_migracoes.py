from pathlib import Path

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory

RAIZ = Path(__file__).resolve().parents[2]


def test_cadeia_linear_ate_a_ultima() -> None:
    config = AlembicConfig(str(RAIZ / "alembic.ini"))
    config.set_main_option("script_location", str(RAIZ / "migrations"))
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ["0035"]
    assert script.get_revision("0035").down_revision == "0034"
    assert script.get_revision("0034").down_revision == "0033"
    assert script.get_revision("0033").down_revision == "0032"
    assert script.get_revision("0032").down_revision == "0031"
    assert script.get_revision("0031").down_revision == "0030"
    assert script.get_revision("0030").down_revision == "0029"
    assert script.get_revision("0029").down_revision == "0028"
    assert script.get_revision("0028").down_revision == "0027"
    assert script.get_revision("0027").down_revision == "0026"
    assert script.get_revision("0026").down_revision == "0025"
    assert script.get_revision("0025").down_revision == "0024"
    assert script.get_revision("0024").down_revision == "0023"
    assert script.get_revision("0023").down_revision == "0022"
    assert script.get_revision("0022").down_revision == "0021"
    assert script.get_revision("0021").down_revision == "0020"
    assert script.get_revision("0020").down_revision == "0019"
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
