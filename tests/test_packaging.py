"""Installing without a build toolchain, as `uvx git+https://...` does."""

import tomllib
from pathlib import Path

LOCK = Path(__file__).resolve().parents[1] / "uv.lock"


def test_every_locked_dependency_ships_a_wheel():
    # A dependency that only has a source distribution may need a compiler or
    # system libraries (psycopg2 needed pg_config), and then `uvx` fails on a
    # machine without them.
    packages = tomllib.loads(LOCK.read_text())["package"]
    source_only = sorted(p["name"] for p in packages if p["name"] != "mcp-gateway" and not p.get("wheels"))
    assert source_only == []
