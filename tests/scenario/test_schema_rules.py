"""Individual schema and consistency rules (Stage 1; decision 0006).

Each case edits the design doc example in one place. Expected outcomes come
from the rule being tested, stated in the case's comment or name.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from link_lyrebird.scenario import (
    ScenarioReferenceError,
    ScenarioSchemaError,
    load_scenario,
    load_scenario_text,
)
from link_lyrebird.scenario.schema import Buildings, parse_utc_timestamp

WriteScenario = Callable[..., Path]


def _replace(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, old
    return text.replace(old, new)


@pytest.mark.unit
@pytest.mark.req("CONV-3.1-04")
def test_dimensionless_and_unit_named_values_are_bare_numbers(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    doc = load_scenario(write_scenario(example_yaml)).document
    assert doc.environment.k_factor == 1.3333
    assert doc.links[0].propagation.primary.time_percent == 50.0
    for old, new in [
        ("k_factor: 1.3333", "k_factor: 1.3333 dB"),
        ("time_percent: 50", "time_percent: 50 %"),
    ]:
        with pytest.raises(ScenarioSchemaError, match="Input should be a valid number"):
            load_scenario(write_scenario(_replace(example_yaml, old, new), "bad.yaml"))


@pytest.mark.unit
@pytest.mark.req("CONV-3.1-04")
def test_unit_symbols_are_case_sensitive_in_scenarios(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    # "10 MW" would be a megawatt: it is not read as milliwatts or watts.
    text = _replace(example_yaml, "tx_power: 10 W", "tx_power: 10 MW")
    with pytest.raises(ScenarioSchemaError) as info:
        load_scenario(write_scenario(text))
    assert info.value.issues[0].location == "platforms[1].antennas[0].radio.tx_power"


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-03")
@pytest.mark.parametrize("path", ["data\\\\dem.tif", "C:\\\\data\\\\dem.tif", "'data\\dem.tif'"])
def test_backslash_in_any_path_is_an_error(
    write_scenario: WriteScenario, example_yaml: str, path: str
) -> None:
    text = _replace(
        example_yaml,
        "path: data/dem.tif",
        f'path: "{path}"' if "'" not in path else f"path: {path}",
    )
    with pytest.raises(ScenarioSchemaError, match="use '/' as the path separator") as info:
        load_scenario(write_scenario(text))
    assert info.value.issues[0].location == "environment.dem.path"


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-03")
def test_forward_slash_subfolders_resolve_on_this_platform(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    text = _replace(example_yaml, "path: data/dem.tif", "path: data/terrain/dem.tif")
    path = write_scenario(text)
    dem = load_scenario(path).document.environment.dem
    assert dem is not None
    assert dem.path == path.parent.resolve() / "data" / "terrain" / "dem.tif"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("old", "new", "location", "message"),
    [
        ("path: data/dem.tif", "path: ''", "environment.dem.path", "must not be empty"),
        ("path: data/dem.tif", "path: 5", "environment.dem.path", "a path must be text"),
        ("analysis_step: 1 s", "analysis_step: 0 s", "scenario.analysis_step", "greater than zero"),
        ("k_factor: 1.3333", "k_factor: 0", "environment.k_factor", "greater than zero"),
        ("frequency: 1.35 GHz", "frequency: -1 GHz", "links[0].frequency", "greater than zero"),
        (
            "bandwidth: 500 kHz",
            "bandwidth: 0 kHz",
            "platforms[0].antennas[0].radio.bandwidth",
            "greater than zero",
        ),
        (
            "time_percent: 50",
            "time_percent: 100",
            "links[0].propagation.primary.time_percent",
            "between 0 and 100",
        ),
        (
            "time_percent: 50",
            "time_percent: 0",
            "links[0].propagation.primary.time_percent",
            "between 0 and 100",
        ),
        (
            "lon: 140.0 deg",
            "lon: 181 deg",
            "platforms[1].position.lon",
            "between -180 deg and 180 deg",
        ),
        (
            "epoch_utc: 2026-01-01T00:00:00Z",
            "epoch_utc: 2026",
            "scenario.epoch_utc",
            "expected an ISO 8601 UTC timestamp as text",
        ),
        (
            "antenna_temperature: 290 K",
            "antenna_temperature: -1 K",
            "platforms[0].antennas[0].radio.antenna_temperature",
            "must not be negative",
        ),
        (
            "feeder_temperature: 290 K}",
            "feeder_temperature: 0 K}",
            "platforms[0].antennas[0].radio.feeder_temperature",
            "greater than zero",
        ),
        (
            "polarisation: linear_z\n        radio: {noise",
            "polarisation: linear_z\n        cross_polar_limit: 0 dB\n        radio: {noise",
            "platforms[0].antennas[0].cross_polar_limit",
            "greater than zero",
        ),
        (
            "dem_rule: replace}",
            "dem_rule: replace, height_datum: AHD}",
            "environment.buildings",
            "height_datum applies only to absolute",
        ),
        (
            "height: above_ground",
            "height: absolute",
            "environment.buildings",
            "absolute building heights need a height_datum",
        ),
    ],
)
def test_value_rules(
    write_scenario: WriteScenario,
    example_yaml: str,
    old: str,
    new: str,
    location: str,
    message: str,
) -> None:
    with pytest.raises(ScenarioSchemaError) as info:
        load_scenario(write_scenario(_replace(example_yaml, old, new)))
    assert any(i.location == location and message in i.message for i in info.value.issues), str(
        info.value
    )


@pytest.mark.unit
def test_absolute_building_heights_with_a_datum_load(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    text = _replace(example_yaml, "height: above_ground", "height: absolute, height_datum: AHD")
    buildings = load_scenario(write_scenario(text)).document.environment.buildings
    assert isinstance(buildings, Buildings)
    assert buildings.height_datum == "AHD"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        # A platform with both sources, or with neither.
        (
            "    attitude_ypr: [0 deg, 0 deg, 0 deg]\n",
            "    attitude_ypr: [0 deg, 0 deg, 0 deg]\n    trajectory: {adapter: csv_generic, "
            "path: g.csv, time_base: UTC, height_datum: AHD, reference_point: mast}\n",
            "exactly one of 'trajectory' or 'position'",
        ),
        (
            "    position: {lat: -30.0 deg, lon: 140.0 deg, height: 215 m, height_datum: AHD}\n",
            "",
            "exactly one of 'trajectory' or 'position'",
        ),
        (
            "      reference_point: imu\n",
            "      reference_point: imu\n    attitude_ypr: [0 deg, 0 deg, 0 deg]\n",
            "'attitude_ypr' applies only to fixed platforms",
        ),
    ],
)
def test_platform_sources(
    write_scenario: WriteScenario, example_yaml: str, old: str, new: str, message: str
) -> None:
    with pytest.raises(ScenarioSchemaError, match=message):
        load_scenario(write_scenario(_replace(example_yaml, old, new)))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("old", "new", "location", "message"),
    [
        (
            "      - id: mast\n",
            "      - id: mast\n        lever_arm_body: [0 m, 0 m, 0 m]\n"
            "        mounting_ypr: [0 deg, 0 deg, 0 deg]\n"
            "        pattern: {parametric: isotropic}\n"
            "        polarisation: rhcp\n      - id: mast\n",
            "platforms[1].antennas[1].id",
            "duplicate antenna id 'mast' on platform 'gcs'",
        ),
        (
            "links:\n",
            "links:\n  - id: c2_uplink\n    tx: gcs/mast\n    rx: uav1/c2_belly\n"
            "    frequency: 1 GHz\n    propagation: {primary: {model: itu_p525}}\n",
            "links[1].id",
            "duplicate link id 'c2_uplink'",
        ),
        ("rx: uav1/c2_belly", "rx: gcs/mast", "links[0].rx", "two different antennas"),
        ("tx: gcs/mast", "tx: gcs/nothing", "links[0].tx", "no antenna 'gcs/nothing'"),
        (
            "required_snr: 9 dB,",
            "required_snr: 9 dB, sensitivity: -100 dBm,",
            "links[0].rx",
            "declares both required_snr and sensitivity",
        ),
        (
            "        radio: {noise_figure: 4 dB, feeder_loss: 1.5 dB, bandwidth: 500 kHz, "
            "required_snr: 9 dB,\n                antenna_temperature: 290 K, "
            "feeder_temperature: 290 K}\n",
            "",
            "links[0].rx",
            "has no radio",
        ),
    ],
)
def test_consistency_rules(
    write_scenario: WriteScenario,
    example_yaml: str,
    old: str,
    new: str,
    location: str,
    message: str,
) -> None:
    with pytest.raises(ScenarioReferenceError) as info:
        load_scenario(write_scenario(_replace(example_yaml, old, new)))
    assert any(i.location == location and message in i.message for i in info.value.issues), str(
        info.value
    )


@pytest.mark.unit
def test_sensitivity_mode_is_a_valid_receiver(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    text = _replace(
        example_yaml,
        "{noise_figure: 4 dB, feeder_loss: 1.5 dB, bandwidth: 500 kHz, required_snr: 9 dB,\n"
        "                antenna_temperature: 290 K, feeder_temperature: 290 K}",
        "{feeder_loss: 1.5 dB, sensitivity: -100 dBm}",
    )
    radio = load_scenario(write_scenario(text)).document.platforms[0].antennas[0].radio
    assert radio is not None
    assert radio.sensitivity_dbm == -100.0


@pytest.mark.unit
def test_antenna_lookup(write_scenario: WriteScenario, example_yaml: str) -> None:
    path = write_scenario(example_yaml)
    scenario = load_scenario(path)
    assert scenario.base_dir == path.parent.resolve()
    with pytest.raises(KeyError, match="no antenna 'gcs/none'"):
        scenario.antenna("gcs/none")
    with pytest.raises(KeyError, match="no antenna 'nobody/mast'"):
        scenario.antenna("nobody/mast")


@pytest.mark.unit
def test_paths_need_a_scenario_folder() -> None:
    # The schema is only ever validated through the loader, which supplies the
    # folder; validating it directly without one is an internal error.
    from link_lyrebird.scenario.schema import Dem

    with pytest.raises(ValueError, match="no scenario folder"):
        Dem.model_validate({"path": "a.tif", "vertical_datum": "EGM96", "kind": "DTM"})


@pytest.mark.unit
def test_timestamp_parser_rejects_non_text() -> None:
    with pytest.raises(ValueError, match="as text"):
        parse_utc_timestamp(20260101)


@pytest.mark.unit
def test_issue_without_location_or_file(scenario_dir: Path) -> None:
    from link_lyrebird.scenario import Issue, ScenarioError

    assert Issue("", "whole document").format(None) == "<scenario>: whole document"
    with pytest.raises(ValueError, match="at least one issue"):
        ScenarioError(None, [])
    with pytest.raises(ScenarioSchemaError):
        load_scenario_text("schema_version: 1\n", scenario_dir / "s.yaml")
