"""Tests for the top-level ``lyrebird`` command (Stage 0: ``--version``)."""

import runpy
import subprocess
import sys
from importlib import metadata

import pytest

from link_lyrebird.cli.main import main

# Expected value: the version recorded in the installed distribution metadata,
# which hatchling writes at install time; not read from the CLI under test.
EXPECTED = f"lyrebird {metadata.version('link-lyrebird')}"


@pytest.mark.unit
def test_version_flag_prints_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == EXPECTED


@pytest.mark.unit
@pytest.mark.req("CONV-12.7-07")
def test_no_arguments_opens_the_viewer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Until Stage 13 this printed the help (design doc 12.7; decision 0025)."""
    calls: list[tuple[object, ...]] = []

    def opened(run: object, tiles: object, *, browser: bool, port: int) -> int:
        calls.append((run, tiles, browser, port))
        return 0

    monkeypatch.setattr("link_lyrebird.cli.view.run_view", opened)
    assert main([]) == 0
    assert calls == [(None, None, False, 0)]


@pytest.mark.unit
def test_unknown_option_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--no-such-option"])
    assert exit_info.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


@pytest.mark.unit
def test_module_entry_point(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["lyrebird", "--version"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("link_lyrebird", run_name="__main__")
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == EXPECTED


@pytest.mark.e2e
def test_python_dash_m_version() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "link_lyrebird", "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == EXPECTED
