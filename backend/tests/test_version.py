"""The app version is written in several files (scripts/bump-version.sh sets them all): they must agree."""
import json
import re
from pathlib import Path

from app import __version__

ROOT = Path(__file__).resolve().parents[2]


def test_version_is_the_same_everywhere():
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", __version__)
    pyproject = re.search(r'^version = "(.*)"', (ROOT / "backend/pyproject.toml").read_text(), re.M).group(1)
    pkg = json.loads((ROOT / "frontend/package.json").read_text())["version"]
    lock = json.loads((ROOT / "frontend/package-lock.json").read_text())
    assert {pyproject, pkg, lock["version"], lock["packages"][""]["version"]} == {__version__}
