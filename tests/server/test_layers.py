"""Dependencies point one way (design doc 8): the core never imports the server."""

import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "link_lyrebird"


@pytest.mark.unit
def test_no_core_package_imports_the_server_or_the_tiles() -> None:
    pattern = re.compile(r"^\s*(from|import) link_lyrebird\.(server|tiles)", re.MULTILINE)
    importers = {
        path.relative_to(PACKAGE).parts[0]
        for path in PACKAGE.rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    }
    assert importers <= {"cli", "server", "tiles"}
    assert "cli" in importers  # the search finds what it looks for
