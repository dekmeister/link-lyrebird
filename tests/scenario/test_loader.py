"""Scenario loading (Stage 1; design doc sections 3 and 9).

The oracle for the example scenario is its text in the design doc: each
value below is the design doc's quantity string converted by hand to the
internal unit.
"""

import math
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from design_doc import REPO_ROOT, example_scenario_yaml

from link_lyrebird.scenario import (
    ScenarioFileError,
    ScenarioSchemaError,
    ScenarioVersionError,
    load_scenario,
    load_scenario_text,
)
from link_lyrebird.scenario.schema import ParametricF1336Omni

WriteScenario = Callable[..., Path]

# One decimal-to-binary rounding, or one multiplication by pi/180.
REL_TOL = 1e-15


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-01")
@pytest.mark.req("CONV-3-03")
def test_design_doc_example_loads_in_internal_units(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    scenario = load_scenario(write_scenario(example_yaml))
    doc = scenario.document

    assert doc.scenario.name == "example-flight"
    assert doc.scenario.epoch_utc == datetime(2026, 1, 1, tzinfo=UTC)
    assert doc.scenario.analysis_step_s == 1.0  # "1 s"
    assert doc.environment.k_factor == 1.3333  # bare number: dimensionless
    assert doc.environment.dem is not None
    assert doc.environment.dem.kind == "DSM"

    uav, gcs = doc.platforms
    belly = uav.antennas[0]
    assert belly.lever_arm_body_m == (0.42, 0.0, 0.18)  # "0.42 m", "0.00 m", "0.18 m"
    # [0 deg, 0 deg, 180 deg] = [0, 0, pi] rad
    assert belly.mounting_ypr_rad[:2] == (0.0, 0.0)
    assert math.isclose(belly.mounting_ypr_rad[2], math.pi, rel_tol=REL_TOL)
    assert belly.polarisation == "linear_z"
    assert belly.cross_polar_limit_db == 20.0  # design doc section 5 default
    radio = belly.radio
    assert radio is not None
    assert radio.noise_figure_db == 4.0
    assert radio.feeder_loss_db == 1.5
    assert radio.bandwidth_hz == 500e3  # "500 kHz"
    assert radio.required_snr_db == 9.0

    assert gcs.position is not None
    assert math.isclose(gcs.position.lat_rad, -math.pi / 6.0, rel_tol=REL_TOL)  # -30 deg
    assert math.isclose(gcs.position.lon_rad, 140.0 * math.pi / 180.0, rel_tol=REL_TOL)
    assert gcs.position.height_m == 215.0
    assert gcs.position.height_datum == "AHD"
    mast = gcs.antennas[0]
    assert isinstance(mast.pattern, ParametricF1336Omni)
    assert mast.pattern.peak_gain_dbi == 6.0
    assert mast.radio is not None
    # "10 W": 10 log10(10 W / 1e-3 W) = 40 dBm (decision 0004).
    assert mast.radio.tx_power_dbm == pytest.approx(40.0, abs=1e-12)

    (link,) = doc.links
    assert link.frequency_hz == 1.35e9  # "1.35 GHz"
    assert link.propagation.primary.model == "itu_p528"
    assert link.propagation.primary.time_percent == 50.0
    assert [m.model for m in link.propagation.additional] == ["itu_p526_obstacles"]
    assert scenario.antenna("uav1/c2_belly") == (uav, belly)


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-02")
def test_paths_resolve_relative_to_the_scenario_file(
    tmp_path: Path, write_scenario: WriteScenario, example_yaml: str
) -> None:
    original = write_scenario(example_yaml)
    first = load_scenario(original).document
    assert first.environment.dem is not None
    assert first.environment.dem.path == original.parent / "data" / "dem.tif"

    # Move the whole folder (to a path with spaces and non-ASCII characters):
    # every path follows it.
    moved_dir = tmp_path / "archive ü" / "moved scenario"
    shutil.copytree(original.parent, moved_dir)
    moved = load_scenario(moved_dir / original.name).document
    assert moved.environment.dem is not None
    assert moved.environment.dem.path == moved_dir.resolve() / "data" / "dem.tif"
    trajectory = moved.platforms[0].trajectory
    assert trajectory is not None
    assert trajectory.path == moved_dir.resolve() / "logs" / "uav1.csv"
    assert moved.platforms[0].antennas[0].pattern == moved_dir.resolve() / "patterns" / "blade.csv"


@pytest.mark.unit
def test_absolute_paths_are_kept(write_scenario: WriteScenario, example_yaml: str) -> None:
    absolute = (Path.cwd() / "elsewhere" / "dem.tif").resolve()
    text = example_yaml.replace("data/dem.tif", absolute.as_posix())
    dem = load_scenario(write_scenario(text)).document.environment.dem
    assert dem is not None
    assert dem.path == absolute


@pytest.mark.unit
def test_windows_drive_paths_are_absolute_not_joined_to_the_scenario_folder(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    # Decision 0006, item 5. PurePosixPath("D:/elsewhere/dem.tif") is *relative*,
    # so the first Windows CI run joined it onto the scenario folder. The path
    # must come back exactly as written, on every platform (this test failed on
    # Linux too before the fix: the result started with the scenario folder).
    text = example_yaml.replace("data/dem.tif", "D:/elsewhere/dem.tif")
    dem = load_scenario(write_scenario(text)).document.environment.dem
    assert dem is not None
    assert dem.path == Path("D:/elsewhere/dem.tif")


@pytest.mark.unit
def test_drive_relative_path_is_rejected(write_scenario: WriteScenario, example_yaml: str) -> None:
    # "D:elsewhere/dem.tif" means "relative to the current folder of drive D":
    # neither the scenario folder nor absolute, so it is an error, not a guess.
    text = example_yaml.replace("data/dem.tif", "D:elsewhere/dem.tif")
    with pytest.raises(ScenarioSchemaError, match="drive letter must be absolute"):
        load_scenario(write_scenario(text))


@pytest.mark.unit
def test_shipped_example_matches_design_doc() -> None:
    # examples/example-flight/scenario.yaml is the design doc example, so the
    # file users start from (and the frozen test uses) cannot drift.
    shipped = (REPO_ROOT / "examples" / "example-flight" / "scenario.yaml").read_text(
        encoding="utf-8"
    )
    assert shipped == example_scenario_yaml()


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-06")
def test_defaults_apply_only_where_the_design_doc_states_them(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    text = example_yaml.replace("  k_factor: 1.3333\n", "")
    doc = load_scenario(write_scenario(text)).document
    assert doc.environment.k_factor == 4.0 / 3.0  # section 7: "The default k is 4/3"
    no_env = text.split("environment:")[0] + "platforms:" + text.split("platforms:")[1]
    # Without an environment there are no geoid grids, so the fixed site's
    # orthometric height becomes ellipsoidal.
    no_env = no_env.replace("height_datum: AHD", "height_datum: WGS84_ellipsoid")
    # P.528's mean-sea-level heights need a geoid grid (decision 0014), so the
    # link uses free space here.
    no_env = no_env.replace(
        "primary: {model: itu_p528, time_percent: 50, polarisation: vertical, msl_datum: EGM2008}\n"
        "      additional:\n"
        "        - {model: itu_p526_obstacles, polarisation: vertical, msl_datum: EGM2008,\n"
        "           ground_permittivity: 15, ground_conductivity: 5 mS/m}",
        "primary: {model: itu_p525}",
    )
    env = load_scenario(write_scenario(no_env, "no-env.yaml")).document.environment
    assert env.dem is None
    assert env.k_factor == 4.0 / 3.0


@pytest.mark.unit
@pytest.mark.req("CONV-3.1-02")
def test_losses_must_be_positive_and_gains_are_signed(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    signed = example_yaml.replace("peak_gain: 6 dBi", "peak_gain: -3 dBi").replace(
        "required_snr: 9 dB", "required_snr: -2 dB"
    )
    doc = load_scenario(write_scenario(signed)).document
    pattern = doc.platforms[1].antennas[0].pattern
    assert isinstance(pattern, ParametricF1336Omni)
    assert pattern.peak_gain_dbi == -3.0
    radio = doc.platforms[0].antennas[0].radio
    assert radio is not None
    assert radio.required_snr_db == -2.0  # a ratio, not a loss: signed

    for old, new in [
        ("feeder_loss: 1.5 dB", "feeder_loss: -1.5 dB"),
        ("noise_figure: 4 dB", "noise_figure: -4 dB"),
    ]:
        with pytest.raises(ScenarioSchemaError, match="must not be negative"):
            load_scenario(write_scenario(example_yaml.replace(old, new), "neg.yaml"))


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-05")
@pytest.mark.parametrize(
    ("stamp", "expected"),
    [
        ("2026-01-01T00:00:00Z", datetime(2026, 1, 1, tzinfo=UTC)),
        ("2026-01-01T00:00:00+00:00", datetime(2026, 1, 1, tzinfo=UTC)),
        ("2026-06-30T23:59:59.25Z", datetime(2026, 6, 30, 23, 59, 59, 250000, tzinfo=UTC)),
    ],
)
def test_epoch_accepts_utc_timestamps(
    write_scenario: WriteScenario, example_yaml: str, stamp: str, expected: datetime
) -> None:
    text = example_yaml.replace("2026-01-01T00:00:00Z", stamp)
    assert load_scenario(write_scenario(text)).document.scenario.epoch_utc == expected


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-05")
@pytest.mark.parametrize(
    "stamp",
    [
        "2026-01-01T00:00:00",  # no zone: local time is not assumed
        "2026-01-01T10:00:00+10:00",  # an offset other than UTC
        "2026-01-01",
        "2026-01-01 00:00:00Z",
        "2026-02-30T00:00:00Z",
        "2026-12-31T23:59:60Z",  # leap second: not a valid epoch
        "2026-01-01T00:00:00.1234567Z",  # finer than microseconds
    ],
)
def test_epoch_rejects_other_timestamps(
    write_scenario: WriteScenario, example_yaml: str, stamp: str
) -> None:
    text = example_yaml.replace("2026-01-01T00:00:00Z", stamp)
    with pytest.raises(ScenarioSchemaError) as info:
        load_scenario(write_scenario(text))
    assert info.value.issues[0].location == "scenario.epoch_utc"


@pytest.mark.unit
def test_unreadable_files(scenario_dir: Path) -> None:
    with pytest.raises(ScenarioFileError, match="cannot read the scenario file"):
        load_scenario(scenario_dir / "missing.yaml")
    latin1 = scenario_dir / "latin1.yaml"
    latin1.write_bytes("name: caf\xe9\n".encode("latin-1"))
    with pytest.raises(ScenarioFileError, match="not UTF-8"):
        load_scenario(latin1)


@pytest.mark.unit
def test_utf8_byte_order_mark_is_accepted(scenario_dir: Path, example_yaml: str) -> None:
    path = scenario_dir / "bom.yaml"
    path.write_bytes(b"\xef\xbb\xbf" + example_yaml.encode("utf-8"))
    assert load_scenario(path).document.scenario.name == "example-flight"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("scenario: {}\n", "schema_version is missing"),
        ("schema_version: 2\n", "unsupported schema version 2"),
        ("schema_version: '1'\n", "unsupported schema version '1'"),
        ("schema_version: 1.0\n", "unsupported schema version 1.0"),
        ("schema_version: true\n", "unsupported schema version True"),
    ],
)
def test_schema_version(scenario_dir: Path, text: str, message: str) -> None:
    with pytest.raises(ScenarioVersionError, match=message):
        load_scenario_text(text, scenario_dir / "s.yaml")


@pytest.mark.unit
def test_document_must_be_a_mapping(scenario_dir: Path) -> None:
    with pytest.raises(ScenarioSchemaError, match="must be a mapping"):
        load_scenario_text("- a\n- b\n", scenario_dir / "s.yaml")


@pytest.mark.unit
def test_every_problem_in_a_step_is_reported(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    text = example_yaml.replace("1.35 GHz", "1.35").replace("bandwidth: 500 kHz", "bandwidth: 500")
    with pytest.raises(ScenarioSchemaError) as info:
        load_scenario(write_scenario(text))
    locations = {issue.location for issue in info.value.issues}
    assert locations == {"links[0].frequency", "platforms[0].antennas[0].radio.bandwidth"}
