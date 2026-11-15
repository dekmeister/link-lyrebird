"""``lyrebird validate`` (Stage 1)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from design_doc import example_scenario_yaml

from link_lyrebird.cli.main import EXIT_INVALID_INPUT, EXIT_OK, main


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "cli scenarios ü"
    path.mkdir()
    return path


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-01")
def test_valid_scenario(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = folder / "example.yaml"
    path.write_text(example_scenario_yaml(), encoding="utf-8")
    assert main(["validate", str(path)]) == EXIT_OK
    out = capsys.readouterr()
    assert out.out.startswith(f"valid: {path.resolve()}: scenario 'example-flight'")
    assert "2 platform(s), 2 antenna(s), 1 link(s)" in out.out
    assert out.err == ""


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-01")
def test_invalid_scenario(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = example_scenario_yaml().replace("frequency: 1.35 GHz", "frequency: 1.35")
    path = folder / "broken.yaml"
    path.write_text(text, encoding="utf-8")
    assert main(["validate", str(path)]) == EXIT_INVALID_INPUT
    out = capsys.readouterr()
    assert out.out == ""
    line = text[: text.index("frequency: 1.35")].count("\n") + 1
    assert "invalid scenario (ScenarioSchemaError):" in out.err
    assert f"{path.resolve()}:{line}: links[0].frequency: a unit is required" in out.err


@pytest.mark.unit
def test_missing_file(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", str(folder / "nope.yaml")]) == EXIT_INVALID_INPUT
    assert "ScenarioFileError" in capsys.readouterr().err


@pytest.mark.unit
def test_validate_needs_a_file(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main(["validate"])
    assert info.value.code == 2
    assert "the following arguments are required: scenario" in capsys.readouterr().err


@pytest.mark.e2e
@pytest.mark.req("CONV-12.7-03")
def test_python_dash_m_validate(folder: Path) -> None:
    good = folder / "example.yaml"
    good.write_text(example_scenario_yaml(), encoding="utf-8")
    bad = folder / "broken.yaml"
    bad.write_text(example_scenario_yaml().replace("schema_version: 1", "schema_version: 9"))
    for path, code, stream, text in [
        (good, EXIT_OK, "stdout", "valid:"),
        (bad, EXIT_INVALID_INPUT, "stderr", "unsupported schema version 9"),
    ]:
        result = subprocess.run(
            [sys.executable, "-m", "link_lyrebird", "validate", str(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        assert result.returncode == code, result.stderr
        assert text in getattr(result, stream)


@pytest.mark.e2e
@pytest.mark.req("CONV-12.7-03")
def test_output_is_utf8_whatever_the_console_code_page(tmp_path: Path) -> None:
    # CLAUDE.md rule 13: paths may hold any character. The first Windows CI run
    # showed piped output using the locale code page (cp1252). PYTHONIOENCODING=ascii
    # stands in for a code page that cannot hold these characters; before the fix
    # the command crashed printing the path, and with cp1252 the bytes were not UTF-8.
    folder = tmp_path / "σενάριο ü"  # Greek letters are not in cp1252
    folder.mkdir()
    scenario = folder / "example.yaml"
    scenario.write_text(example_scenario_yaml(), encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0"}
    result = subprocess.run(
        [sys.executable, "-m", "link_lyrebird", "validate", str(scenario)],
        capture_output=True,
        env=env,
        check=False,
    )
    assert result.returncode == EXIT_OK, result.stderr.decode("utf-8", "replace")
    assert "σενάριο ü" in result.stdout.decode("utf-8")
