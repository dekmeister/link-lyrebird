"""P.528 as a slow model in the run pipeline (Stage 7; decisions 0011, 0014).

Construction: an aircraft on a 2 km orbit 1000 m above a ground station,
logged at 10 Hz, run with a 1 s analysis step. A synthetic geoid grid gives
N = 20 m everywhere (a constant is reproduced exactly by bilinear
interpolation), so each antenna's height above mean sea level is its
ellipsoidal height minus 20 m. At every step centre T_k (a log sample) the
expected P.528 loss is the reference implementation called directly with:

- d: the WGS 84 geodesic distance between the true antenna ground points
  (lever arms are zero, so the antennas are at the logged positions);
- h1 <= h2: the true ellipsoidal heights minus 20 m;
- f = 1350 MHz, T_pol = 1 (vertical, the scenario's key), p = 50 % (the
  default, design doc 6.3).

The reference implementation itself is checked against the ITU tables in
tests/propagation.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import write_gtx
from synthetic.logs import circular_orbit, sample_times_ns
from synthetic.scenarios import GCS, write_link_scenario

from link_lyrebird.cli.main import EXIT_OK, main
from link_lyrebird.geometry import ecef_to_geodetic, geodesic_inverse, geodetic_to_ecef
from link_lyrebird.pipeline import RunError, compute_run
from link_lyrebird.propagation.p528 import call_p528
from link_lyrebird.scenario import load_scenario

N_M = 20.0
SECOND_NS = 1_000_000_000
P528_SELECTION = "{model: itu_p528, polarisation: vertical, msl_datum: EGM96}"


def scenario(tmp_path: Path, *, frequency: str = "1.35 GHz", keys: str | None = None) -> Path:
    write_gtx(tmp_path / "geoid.gtx", -31.0, 139.0, 0.5, 5, 5, lambda la, lo: la * 0.0 + N_M)
    return write_link_scenario(
        tmp_path,
        circular_orbit(GCS[0], GCS[1], GCS[2] + 1000.0, 2000.0, 60.0),
        sample_times_ns(0, SECOND_NS // 10, 301),
        scenario_keys=keys if keys is not None else "  gap_limit: 0.5 s\n  analysis_step: 1 s\n",
        environment="environment:\n  geoid_grids: {EGM96: geoid.gtx}\n",
        primary=P528_SELECTION,
        frequency=frequency,
    )


def col(out: object, name: str) -> np.ndarray:
    return np.asarray(out.table.column(name).values)  # type: ignore[attr-defined]


@pytest.mark.construct
@pytest.mark.req("CONV-11.2-05")
@pytest.mark.req("CONV-4.3-05")
@pytest.mark.req("CONV-6.1-01")
def test_p528_is_evaluated_at_step_centres_and_applied_as_excess(tmp_path: Path) -> None:
    out = compute_run(load_scenario(scenario(tmp_path)), strict=True)
    t = col(out, "time_s")
    ok = np.isfinite(col(out, "rx_power_min_dbm"))
    assert np.count_nonzero(ok) == t.size - 2  # the edge windows reach outside the log
    motion = circular_orbit(GCS[0], GCS[1], GCS[2] + 1000.0, 2000.0, 60.0)
    station = np.asarray(geodetic_to_ecef(math.radians(GCS[0]), math.radians(GCS[1]), GCS[2]))
    model_loss = col(out, "model_loss_db")
    for k in np.flatnonzero(ok):
        aircraft = motion.position(np.array([t[k]]))[0]
        lat_a, lon_a, h_a = ecef_to_geodetic(aircraft)
        d_m = float(
            geodesic_inverse(
                math.radians(GCS[0]), math.radians(GCS[1]), float(lat_a), float(lon_a)
            ).distance_m
        )
        h_low, h_high = sorted((GCS[2] - N_M, float(h_a) - N_M))
        expected = call_p528(d_m / 1000.0, h_low, h_high, 1350.0, 1, 50.0)
        # 1e-6 dB: positions come through 17-digit text and ECEF conversions (~1e-9 m).
        assert model_loss[k] == pytest.approx(expected.a_db, abs=1e-6)
        assert col(out, "model_distance_m")[k] == pytest.approx(d_m, abs=1e-6)
        assert col(out, "propagation_mode")[k] == "line_of_sight"
        assert col(out, "atmospheric_absorption_db")[k] == pytest.approx(expected.a_a_db, abs=1e-6)
        assert col(out, "model_free_space_loss_db")[k] == pytest.approx(expected.a_fs_db, abs=1e-6)
        # Excess over free space at the step centre (decision 0011).
        range_m = float(np.linalg.norm(aircraft - station))
        fsl = 20.0 * math.log10(4.0 * math.pi * range_m * 1.35e9 / 299_792_458.0)
        assert col(out, "model_excess_db")[k] == pytest.approx(expected.a_db - fsl, abs=1e-6)
    # Every fast sample of a step carries that step's excess, so the worst row's
    # basic loss is its own free-space loss plus the step's excess.
    basic = col(out, "basic_loss_at_min_db")[ok]
    fs = col(out, "free_space_loss_at_min_db")[ok]
    assert np.allclose(basic, fs + col(out, "model_excess_db")[ok], rtol=0.0, atol=1e-9)
    # The orbit keeps range constant, so P.528's loss is nearly constant too.
    assert np.ptp(model_loss[ok]) < 0.01


@pytest.mark.unit
@pytest.mark.req("CONV-10.2-02")
@pytest.mark.req("CONV-10.2-03")
def test_out_of_envelope_is_flagged_or_refused_in_strict_mode(tmp_path: Path) -> None:
    path = scenario(tmp_path, frequency="50 MHz")
    with pytest.raises(RunError, match="outside its validity envelope in frequency"):
        compute_run(load_scenario(path), strict=True)
    out = compute_run(load_scenario(path))
    flags = out.table.column("flags").values
    inner = [row for row in flags if "missing_rx_position" not in row]
    assert inner and all(
        {"itu_p528_out_of_envelope_frequency", "itu_p528_p528_not_computed"} <= set(row)
        for row in inner
    )
    assert np.isnan(col(out, "rx_power_min_dbm")).all()  # never a clamped value
    described = out.manifest["flags"]
    assert isinstance(described, dict)
    assert "itu_p528_out_of_envelope_frequency" in described


@pytest.mark.unit
@pytest.mark.req("CONV-6.3-02")
def test_a_slow_model_needs_an_explicit_analysis_step(tmp_path: Path) -> None:
    path = scenario(tmp_path, keys="  gap_limit: 0.5 s\n")
    with pytest.raises(RunError, match=r"needs scenario\.analysis_step"):
        compute_run(load_scenario(path))


@pytest.mark.e2e
@pytest.mark.req("CONV-6.3-01")
@pytest.mark.req("CONV-6.3-02")
@pytest.mark.req("CONV-13.1-04")
def test_manifest_records_standard_implementation_and_time_percent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """PLAN.md Stage 7: a scenario using P.528 records the standard, implementation
    version and time percentage in the manifest."""
    path = scenario(tmp_path)
    folder = tmp_path / "run p528"
    assert main(["run", str(path), "--out", str(folder)]) == EXIT_OK, capsys.readouterr().err
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    primary = manifest["links"][0]["propagation"]["primary"]
    assert primary["model"] == "itu_p528"
    assert primary["standard"] == "ITU-R P.528-5 (09/2021), Annex 2"
    assert "release v5.1" in primary["implementation"]
    assert "MODIFICATIONS.md" in primary["implementation"]
    assert "library sha256" in primary["implementation"]
    assert primary["time_percent"] == 50.0
    assert primary["time_percent_source"] == "default: the median (design doc 6.3)"
    assert primary["polarisation"] == "vertical" and primary["msl_datum"] == "EGM96"
    assert primary["rate"].startswith("slow")
    roles = [entry["role"] for entry in manifest["inputs"]]
    assert "geoid grid EGM96" in roles


@pytest.mark.unit
@pytest.mark.req("CONV-10.3-01")
def test_each_link_runs_the_model_it_names_and_nothing_is_chosen_for_it(tmp_path: Path) -> None:
    from link_lyrebird.scenario import ScenarioError

    path = scenario(tmp_path)
    text = path.read_text(encoding="utf-8")
    # No automatic selection: a link without a primary model is a load error.
    path.write_text(text.replace(f"      primary: {P528_SELECTION}\n", ""), encoding="utf-8")
    with pytest.raises(ScenarioError, match="propagation"):
        load_scenario(path)
    # Two links between the same antennas, naming different models, each run the one named.
    second = (
        "  - id: up_fs\n    tx: gcs/mast\n    rx: uav1/ant\n    frequency: 1.35 GHz\n"
        "    propagation:\n      primary: {model: itu_p525}\n"
    )
    path.write_text(text + second, encoding="utf-8")
    out = compute_run(load_scenario(path), strict=True)
    links = out.manifest["links"]
    assert isinstance(links, list)
    assert [link["propagation"]["primary"]["model"] for link in links] == ["itu_p528", "itu_p525"]
    ids = out.table.column("link_id").values
    model_loss = col(out, "model_loss_db")
    assert np.isfinite(model_loss[ids == "up"]).any()
    assert np.isnan(model_loss[ids == "up_fs"]).all()  # free space has no slow term
