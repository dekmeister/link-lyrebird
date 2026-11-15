"""``lyrebird pattern`` (Stage 5): read a pattern file and look up its gain."""

import json
import math
from pathlib import Path

import pytest
from synthetic.patterns import PEAK_DBI, lobe, write_grid_3d, write_two_cut

from link_lyrebird.cli.main import EXIT_INVALID_INPUT, EXIT_OK, main


@pytest.mark.e2e
@pytest.mark.req("CONV-5.1-04")
def test_pattern_command_reports_metadata_and_the_lobe(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "lobe file.csv"
    write_grid_3d(path, lobe(30.0, 120.0))
    code = main(
        [
            "pattern",
            str(path),
            "--theta=30deg",
            "--phi=120deg",
            "--theta=90deg",
            "--phi=0deg",
            "--frequency=2.4GHz",
        ]
    )
    assert code == EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert out["lookups"][0]["gain_dbi"] == pytest.approx(PEAK_DBI, abs=1e-12)
    assert out["lookups"][1]["theta_deg"] == pytest.approx(90.0)
    assert out["flags"] == ["pattern_out_of_band"]
    assert out["quantity"] == "realised_gain"
    assert out["grid"] == {"theta_points": 37, "phi_points": 72, "coarse": False}
    assert out["approximation"] is None


@pytest.mark.e2e
def test_pattern_command_two_cut_and_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "cuts.csv"
    write_two_cut(path, lobe(60.0, 0.0))
    assert main(["pattern", str(path), "--frequency=1.35GHz"]) == EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert out["approximation"] == "lyrebird-two-cut-blend-1"
    assert out["flags"] == ["pattern_approximation"]
    assert main(["pattern", str(path), "--theta=1deg"]) == EXIT_INVALID_INPUT
    assert "same number" in capsys.readouterr().err
    assert main(["pattern", str(path), "--theta=1", "--phi=1deg"]) == EXIT_INVALID_INPUT
    assert "argument" in capsys.readouterr().err
    assert main(["pattern", str(tmp_path / "absent.csv")]) == EXIT_INVALID_INPUT
    assert "cannot read pattern" in capsys.readouterr().err
    assert math.isfinite(1.0)
