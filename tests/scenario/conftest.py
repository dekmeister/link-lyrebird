"""Fixtures for scenario tests."""

from collections.abc import Callable
from pathlib import Path

import pytest
from design_doc import example_scenario_yaml

WriteScenario = Callable[..., Path]


@pytest.fixture
def scenario_dir(tmp_path: Path) -> Path:
    """A folder whose path contains spaces and non-ASCII characters (CLAUDE.md rule 13)."""
    folder = tmp_path / "scenario folder ünï"
    folder.mkdir()
    return folder


@pytest.fixture
def write_scenario(scenario_dir: Path) -> WriteScenario:
    """Write scenario text to a file in ``scenario_dir`` and return its path."""

    def write(text: str, name: str = "scenario.yaml") -> Path:
        path = scenario_dir / name
        path.write_text(text, encoding="utf-8")
        return path

    return write


@pytest.fixture
def example_yaml() -> str:
    """The example scenario, verbatim from design doc section 9."""
    return example_scenario_yaml()
