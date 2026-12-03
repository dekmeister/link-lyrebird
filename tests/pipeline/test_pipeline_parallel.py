"""Serial and parallel runs give the same bytes (PLAN.md Stage 10; decision 0022)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from synthetic.geoid import write_gtx
from synthetic.logs import coordinated_turn, sample_times_ns
from synthetic.scenarios import GCS, write_link_scenario
from synthetic.terrain import ridge, write_geographic_dem

from link_lyrebird import pipeline
from link_lyrebird.cli.main import main
from link_lyrebird.pipeline import RunError, RunOutput, Timelines, compute_run
from link_lyrebird.results import write_run
from link_lyrebird.scenario import load_scenario

TENTH_NS = 100_000_000
P528 = "{model: itu_p528, polarisation: vertical, msl_datum: EGM96}"
P526 = (
    "      additional:\n"
    "        - {model: itu_p526_obstacles, polarisation: vertical, msl_datum: EGM96,\n"
    "           ground_permittivity: 15, ground_conductivity: 5 mS/m}\n"
)


def _two_links(path: Path, frequency: str = "2.4 GHz") -> Path:
    """Add a second link between the same antennas, at another frequency."""
    text = path.read_text(encoding="utf-8")
    link = text[text.index("  - id: up") :]
    link = link.replace("id: up", "id: up2").replace("1.35 GHz", frequency)
    path.write_text(text + link, encoding="utf-8")
    return path


def _scenario(tmp_path: Path, terrain: bool, keys: str, samples: int = 301) -> Path:
    """An aircraft in a banked turn around the station, with a dropout in its log."""
    environment = ""
    if terrain:
        write_gtx(tmp_path / "geoid.gtx", -31.0, 139.0, 0.5, 5, 5, lambda la, lo: la * 0.0 + 20.0)
        write_geographic_dem(
            tmp_path / "dem.tif", ridge(140.01, 0.004, 320.0, 150.0),
            west_deg=139.94, north_deg=-29.94, step_deg=0.0005, columns=440, rows=240,
        )  # fmt: skip
        environment = (
            "environment:\n  dem: {path: dem.tif, vertical_datum: EGM96, kind: DTM}\n"
            "  geoid_grids: {EGM96: geoid.gtx}\n"
        )
    path = write_link_scenario(
        tmp_path,
        coordinated_turn(GCS[0], GCS[1], GCS[2] + 100.0, 2000.0, 60.0),
        sample_times_ns(0, TENTH_NS, samples),
        scenario_keys=keys,
        log_rows=slice(150, 170),  # a 2 s dropout
        environment=environment,
        uav_pattern="{parametric: half_wave_dipole}",
        uav_polarisation="linear_z",
        primary=P528 if terrain else "{model: itu_p525}",
        link_extra=P526 if terrain else "",
    )
    return _two_links(path)


def _bytes(output: RunOutput, folder: Path) -> tuple[bytes, bytes, dict[str, object]]:
    write_run(
        folder,
        output.table,
        output.manifest,
        tracks=output.tracks,
        measured=output.measured,
        patterns=output.patterns,
        buildings=output.buildings,
    )
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    del manifest["run_time_utc"]
    return (
        (folder / "results.parquet").read_bytes(),
        (folder / "envelopes.parquet").read_bytes(),
        manifest,
    )


@pytest.mark.e2e
@pytest.mark.req("CONV-11.3-02")
@pytest.mark.parametrize(
    ("terrain", "keys", "samples"),
    [
        (False, "  gap_limit: 0.5 s\n", 301),
        (True, "  gap_limit: 0.5 s\n  analysis_step: 1 s\n", 301),
        # No analysis_step: the terrain step limit is also found in the workers.
        (True, "  gap_limit: 0.5 s\n", 61),
    ],
    ids=["free-space", "terrain", "terrain-default-step"],
)
def test_serial_and_parallel_runs_are_byte_identical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, terrain: bool, keys: str, samples: int
) -> None:
    # Small chunks, so there are many tasks. Only this process cuts the chunks.
    monkeypatch.setattr(pipeline, "CHUNK_FAST_SAMPLES", 40)
    monkeypatch.setattr(pipeline, "CHUNK_SLOW_STEPS", 7)
    scenario = load_scenario(_scenario(tmp_path, terrain, keys, samples))
    serial = _bytes(compute_run(scenario, jobs=1), tmp_path / "serial")
    parallel = _bytes(compute_run(scenario, jobs=3), tmp_path / "parallel")
    assert serial == parallel


@pytest.mark.e2e
@pytest.mark.req("CONV-11.3-02")
def test_cli_jobs_option_gives_the_same_bytes(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path, True, "  gap_limit: 0.5 s\n  analysis_step: 0.1 s\n")
    for jobs in ("1", "2"):
        assert main(["run", str(scenario), "--jobs", jobs, "--out", str(tmp_path / jobs)]) == 0
    for name in ("results.parquet", "envelopes.parquet"):
        assert (tmp_path / "1" / name).read_bytes() == (tmp_path / "2" / name).read_bytes()


@pytest.mark.unit
def test_cli_rejects_a_bad_number_of_jobs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    example = Path(__file__).resolve().parents[2] / "examples" / "free-space"
    shutil.copytree(example, tmp_path / "ex")
    assert main(["run", str(tmp_path / "ex" / "scenario.yaml"), "--jobs", "0"]) == 1
    assert "--jobs must be 1 to 61" in capsys.readouterr().err


@pytest.mark.construct
@pytest.mark.parametrize("terrain", [False, True])
def test_the_chunk_size_does_not_change_the_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, terrain: bool
) -> None:
    # A window cut at a chunk's edge, or a step lost or repeated, would show here. 1e-9 in each
    # column's unit: the arrays have other lengths, so a maths library may round the last bit
    # differently (PLAN.md, Platforms).
    scenario = load_scenario(
        _scenario(tmp_path, terrain, "  gap_limit: 0.5 s\n  analysis_step: 0.7 s\n")
    )
    whole = compute_run(scenario).table
    monkeypatch.setattr(pipeline, "CHUNK_FAST_SAMPLES", 25)
    cut = compute_run(scenario).table
    assert whole.names() == cut.names()
    for a, b in zip(whole.columns, cut.columns, strict=True):
        if isinstance(a.values, np.ndarray) and a.values.dtype == np.float64:
            assert np.allclose(a.values, b.values, rtol=0.0, atol=1e-9, equal_nan=True), a.name
        else:
            assert list(a.values) == list(b.values), a.name


def _timelines(steps: int, analysis_step_s: float) -> Timelines:
    centres = np.arange(steps) * analysis_step_s
    return Timelines(0, 1.0, 0.01, "", analysis_step_s, "", {}, np.empty(0), centres)


@pytest.mark.unit
@pytest.mark.parametrize("steps", [1, 127, 128, 129, 14_400])
@pytest.mark.parametrize("slow", [False, True])
def test_chunks_cover_every_step_once(steps: int, slow: bool) -> None:
    bounds = pipeline.chunk_bounds(_timelines(steps, 1.0), slow)
    covered = [k for first, last in bounds for k in range(first, last)]
    assert covered == list(range(steps))
    # 1 s steps of 0.01 s samples: 100 per step, so at most 50 000 / 100 = 500 steps.
    assert max(last - first for first, last in bounds) <= (128 if slow else 500)


@pytest.mark.unit
def test_a_step_longer_than_a_chunk_is_a_chunk_of_its_own() -> None:
    # 1000 s at 0.01 s is 100 000 samples, more than CHUNK_FAST_SAMPLES.
    assert pipeline.chunk_bounds(_timelines(3, 1000.0), False) == [(0, 1), (1, 2), (2, 3)]


@pytest.mark.unit
def test_a_model_error_in_a_worker_reads_as_in_a_serial_run(tmp_path: Path) -> None:
    # 50 MHz is below P.528's 100 MHz limit: strict mode refuses the first step with inputs.
    path = _scenario(tmp_path, True, "  gap_limit: 0.5 s\n  analysis_step: 0.1 s\n")
    path.write_text(path.read_text(encoding="utf-8").replace("1.35 GHz", "50 MHz"), "utf-8")
    scenario = load_scenario(path)
    messages = []
    for jobs in (1, 2):
        with pytest.raises(RunError) as caught:
            compute_run(scenario, strict=True, jobs=jobs)
        messages.append(str(caught.value))
    assert messages[0] == messages[1]
    assert "link 'up', t = " in messages[0]


@pytest.mark.unit
def test_the_automatic_number_of_processes_follows_the_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pipeline, "default_jobs", lambda: 24)
    assert pipeline.automatic_jobs(2, slow=True) == 24
    assert pipeline.automatic_jobs(31, slow=False) == 1
    assert pipeline.automatic_jobs(32, slow=False) == 24
