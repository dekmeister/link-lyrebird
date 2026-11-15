"""Helpers for running nested pytest sessions under the project plugin."""

import os
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def plugin_pytester(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> pytest.Pytester:
    """A pytester whose subprocess runs load ``lyrebird_pytest_plugin``.

    Writes a minimal requirement registry with one identifier, CONV-1-01.
    """
    existing = os.environ.get("PYTHONPATH")
    path = str(TESTS_DIR) + (os.pathsep + existing if existing else "")
    monkeypatch.setenv("PYTHONPATH", path)
    monkeypatch.delenv("LYREBIRD_FROZEN_EXE", raising=False)
    monkeypatch.delenv("LYREBIRD_REFERENCE_DATA", raising=False)
    pytester.makefile(
        ".toml",
        **{
            "docs/requirements": (
                '[[requirement]]\nid = "CONV-1-01"\nsection = "1"\nstage = 0\ntext = "x"\n'
            )
        },
    )
    pytester.makeini("[pytest]\naddopts = -p lyrebird_pytest_plugin -p no:cacheprovider\n")
    return pytester
