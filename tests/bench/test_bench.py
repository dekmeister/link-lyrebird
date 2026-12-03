"""Time and memory budgets for a 4-hour, 100 Hz log with two links (PLAN.md Stage 10).

Run with ``pytest -m bench --bench -s`` (several minutes). ``budgets.toml``
holds the limits of each machine that has been measured. A machine that is not
listed is held to the reference machine's limits, which are loose for a faster
one: the test prints what it measured, so the machine can be added.

The two links are an uplink and a downlink, so their profiles run in opposite
directions and the profile cache helps neither: the less favourable case.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from synthetic.geoid import write_gtx
from synthetic.logs import coordinated_turn, sample_times_ns
from synthetic.scenarios import GCS, write_link_scenario
from synthetic.terrain import write_geographic_dem

HERE = Path(__file__).resolve().parent
SAMPLES = 4 * 3600 * 100 + 1
RADIO = "{tx_power: 10 W, feeder_loss: 2 dB, sensitivity: -100 dBm}"


def machine_name() -> str:
    """Processor model, logical processors and system, for example in budgets.toml."""
    model = platform.processor() or platform.machine()
    if sys.platform == "linux":
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                model = line.split(":", 1)[1].strip()
                break
    return f"{model}, {os.cpu_count()} logical, {platform.system()}"


def _budget(case: str) -> dict[str, float]:
    data = tomllib.loads((HERE / "budgets.toml").read_text(encoding="utf-8"))
    machines = {m["name"]: m for m in data["machine"]}
    chosen = machines.get(machine_name(), machines[data["reference"]])
    result: dict[str, float] = chosen[case]
    return result


@pytest.fixture(scope="module")
def scenarios(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("bench")
    write_gtx(folder / "geoid.gtx", -31.0, 139.0, 0.5, 5, 5, lambda la, lo: la * 0.0 + 20.0)
    # Rolling hills 90 to 210 m above sea level, about 30 m between points, 60 km square.
    write_geographic_dem(
        folder / "dem.tif",
        lambda lon, lat: 150.0 + 60.0 * np.sin(lon * 900.0) * np.cos(lat * 700.0),
        west_deg=139.7, north_deg=-29.7, step_deg=0.0003, columns=2000, rows=2000,
    )  # fmt: skip
    motion = coordinated_turn(GCS[0], GCS[1], GCS[2] + 300.0, 12_000.0, 60.0)
    path = write_link_scenario(
        folder, motion, sample_times_ns(0, 10_000_000, SAMPLES), rx_radio=RADIO,
        uav_pattern="{parametric: half_wave_dipole}", uav_polarisation="linear_z",
    )  # fmt: skip
    text = path.read_text(encoding="utf-8")
    text = text.replace("{tx_power: 10 W, feeder_loss: 2 dB}", RADIO)
    link = text[text.index("  - id: up") :]
    down = link.replace("id: up", "id: down").replace("tx: gcs/mast", "tx: uav1/ant")
    down = down.replace("rx: uav1/ant", "rx: gcs/mast")
    text += down
    free_space = folder / "free-space.yaml"
    free_space.write_text(text, encoding="utf-8")
    terrain = text.replace(
        "  gap_limit: 0.5 s\n",
        "  gap_limit: 0.5 s\n  analysis_step: 1 s\n"
        "environment:\n  dem: {path: dem.tif, vertical_datum: EGM96, kind: DTM}\n"
        "  geoid_grids: {EGM96: geoid.gtx}\n",
    ).replace(
        "      primary: {model: itu_p525}\n",
        "      primary: {model: itu_p528, polarisation: vertical, msl_datum: EGM96}\n"
        "      additional:\n"
        "        - {model: itu_p526_obstacles, polarisation: vertical, msl_datum: EGM96,\n"
        "           ground_permittivity: 15, ground_conductivity: 5 mS/m}\n",
    )
    (folder / "terrain.yaml").write_text(terrain, encoding="utf-8")
    return {"free_space": free_space, "terrain": folder / "terrain.yaml"}


def _measure(scenario: Path, out: Path, jobs: str) -> dict[str, float]:
    result = subprocess.run(
        [sys.executable, str(HERE / "driver.py"), str(scenario), str(out), jobs],
        capture_output=True, text=True, encoding="utf-8", timeout=3600, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    values: dict[str, float] = json.loads(result.stdout)
    return values


def _report(case: str, got: dict[str, float], budget: dict[str, float]) -> None:
    print(
        f"\n  {machine_name()}\n  {case}: {got['seconds']:.1f} s (budget {budget['budget_s']} s), "
        f"peak {got['peak_mb']:.0f} MiB (limit {budget['limit_mb']} MiB)"
    )


@pytest.mark.bench
def test_free_space_time_and_memory(
    scenarios: dict[str, Path], tmp_path: Path, core_dependency: Callable[[str], Any]
) -> None:
    # The scenario gives no analysis_step, so the default applies: the fast step, 1 440 001
    # steps per link. The most rows this log can give. One process, so the peak is all of it.
    core_dependency("pyarrow")
    budget = _budget("free_space")
    got = _measure(scenarios["free_space"], tmp_path / "run", "1")
    _report("free_space", got, budget)
    assert got["rows"] == 2 * SAMPLES
    assert got["seconds"] <= budget["budget_s"]
    assert got["peak_mb"] <= budget["limit_mb"]


@pytest.mark.bench
def test_terrain_time_and_memory(
    scenarios: dict[str, Path], tmp_path: Path, core_dependency: Callable[[str], Any]
) -> None:
    # P.528 with P.526 over terrain at a 1 s analysis step, all processors. The peak is the
    # main process's; the workers' memory is in docs/performance.md.
    core_dependency("pyarrow")
    budget = _budget("terrain")
    got = _measure(scenarios["terrain"], tmp_path / "run", "auto")
    _report("terrain", got, budget)
    assert got["rows"] == 2 * 14_401
    assert got["seconds"] <= budget["budget_s"]
    assert got["peak_mb"] <= budget["limit_mb"]


@pytest.mark.bench
def test_series_request_time(
    scenarios: dict[str, Path], tmp_path: Path, core_dependency: Callable[[str], Any]
) -> None:
    # PLAN.md Stage 12: a time-series request over a 4-hour run, through the envelopes. The
    # free-space run has the most steps this log can give (1 440 001 per link).
    core_dependency("pyarrow")
    from link_lyrebird.server import RunApi

    budget = _budget("series")
    _measure(scenarios["free_space"], tmp_path / "run", "1")
    start = time.perf_counter()
    api = RunApi(tmp_path / "run")
    opened_s = time.perf_counter() - start
    times_s = []
    for query in ({"link": ["up"]}, {"link": ["down"]}, {"link": ["up"], "from_s": ["7000"]}):
        start = time.perf_counter()
        response = api("series", query)
        times_s.append(time.perf_counter() - start)
        assert response.status == 200
        assert len(response.body) < 2_000_000
    start = time.perf_counter()
    assert api("budget", {"link": ["down"], "time": ["7000 s"]}).status == 200
    budget_s = time.perf_counter() - start
    print(
        f"\n  {machine_name()}\n  series: opening {opened_s:.2f} s; requests "
        f"{', '.join(f'{t:.3f}' for t in times_s)} s (budget {budget['budget_s']} s); "
        f"link budget {budget_s:.2f} s"
    )
    assert max(times_s) <= budget["budget_s"]
