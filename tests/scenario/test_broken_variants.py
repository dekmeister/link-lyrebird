"""Broken variants of the design doc example (Stage 1 exit criterion).

Each variant changes the example scenario in one way and states the error
type, the key path, part of the message and the line the error must report.
The line is located by searching the broken text for ``line_of``, so it
follows the design doc if the example moves.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from link_lyrebird.scenario import (
    ScenarioError,
    ScenarioReferenceError,
    ScenarioSchemaError,
    ScenarioVersionError,
    ScenarioYamlError,
    load_scenario,
)

WriteScenario = Callable[..., Path]


@dataclass(frozen=True)
class Variant:
    name: str
    old: str
    new: str
    error: type[ScenarioError]
    location: str
    message: str
    line_of: str  # text on the line the error must point at

    def apply(self, text: str) -> str:
        assert text.count(self.old) == 1, f"{self.name}: {self.old!r} must occur once"
        return text.replace(self.old, self.new)


VARIANTS = [
    Variant(
        "bare number where a unit is required",
        "frequency: 1.35 GHz",
        "frequency: 1.35",
        ScenarioSchemaError,
        "links[0].frequency",
        "a unit is required: got the bare number 1.35",
        "frequency: 1.35",
    ),
    Variant(
        "unknown top-level key (typo)",
        "environment:",
        "enviroment:",
        ScenarioSchemaError,
        "",
        "unknown key 'enviroment'",
        "enviroment:",
    ),
    Variant(
        "unknown nested key",
        "required_snr: 9 dB",
        "required_snr: 9 dB, squelch: 3 dB",
        ScenarioSchemaError,
        "platforms[0].antennas[0].radio",
        "unknown key 'squelch'",
        "squelch",
    ),
    Variant(
        "unit with the wrong case",
        "frequency: 1.35 GHz",
        "frequency: 1.35 Ghz",
        ScenarioSchemaError,
        "links[0].frequency",
        "did you mean 'GHz'",
        "frequency: 1.35 Ghz",
    ),
    Variant(
        "unit of the wrong dimension",
        "bandwidth: 500 kHz",
        "bandwidth: 500 m",
        ScenarioSchemaError,
        "platforms[0].antennas[0].radio.bandwidth",
        "'m' is a length unit",
        "bandwidth: 500 m",
    ),
    Variant(
        "height with no vertical datum",
        ", height_datum: AHD}",
        "}",
        ScenarioSchemaError,
        "platforms[1].position",
        "required key 'height_datum' is missing",
        "position:",
    ),
    Variant(
        "link to an antenna that does not exist",
        "rx: uav1/c2_belly",
        "rx: uav1/c2_top",
        ScenarioReferenceError,
        "links[0].rx",
        "no antenna 'uav1/c2_top'",
        "rx: uav1/c2_top",
    ),
    Variant(
        "duplicate platform id",
        "id: gcs",
        "id: uav1",
        ScenarioReferenceError,
        "platforms[1].id",
        "duplicate platform id 'uav1'",
        "- id: uav1\n    position",
    ),
    Variant(
        "duplicate YAML key",
        "  name: example-flight\n",
        "  name: example-flight\n  name: other-flight\n",
        ScenarioYamlError,
        "scenario.name",
        "duplicate key 'name' (first defined on line 3)",
        "name: other-flight",
    ),
    Variant(
        "unsupported schema version",
        "schema_version: 1",
        "schema_version: 2",
        ScenarioVersionError,
        "schema_version",
        "unsupported schema version 2",
        "schema_version: 2",
    ),
    Variant(
        "negative loss",
        "feeder_loss: 2 dB",
        "feeder_loss: -2 dB",
        ScenarioSchemaError,
        "platforms[1].antennas[0].radio.feeder_loss",
        "must not be negative",
        "feeder_loss: -2 dB",
    ),
    Variant(
        "YAML syntax error",
        "links:\n",
        "links: [\n",
        ScenarioYamlError,
        "",
        "YAML error",
        "  - id: c2_uplink",
    ),
    Variant(
        "backslash in a path",
        "path: logs/uav1.csv",
        "path: logs\\uav1.csv",
        ScenarioSchemaError,
        "platforms[0].trajectory.path",
        "use '/' as the path separator",
        "logs\\uav1.csv",
    ),
    Variant(
        "epoch without a time zone",
        "epoch_utc: 2026-01-01T00:00:00Z",
        "epoch_utc: 2026-01-01T00:00:00",
        ScenarioSchemaError,
        "scenario.epoch_utc",
        "not an ISO 8601 UTC timestamp",
        "epoch_utc:",
    ),
    Variant(
        "receiver that cannot give a margin",
        ", required_snr: 9 dB,",
        ",",
        ScenarioReferenceError,
        "links[0].rx",
        "cannot give a margin",
        "rx: uav1/c2_belly",
    ),
    Variant(
        "transmitter with no power",
        "tx_power: 10 W, ",
        "",
        ScenarioReferenceError,
        "links[0].tx",
        "has no radio with tx_power",
        "tx: gcs/mast",
    ),
    Variant(
        "unknown polarisation",
        "polarisation: linear_z\n        radio: {tx",
        "polarisation: vertical\n        radio: {tx",
        ScenarioSchemaError,
        "platforms[1].antennas[0].polarisation",
        "Input should be 'linear_x', 'linear_y', 'linear_z', 'rhcp' or 'lhcp'",
        "polarisation: vertical",
    ),
    Variant(
        "unknown parametric pattern",
        "parametric: itu_f1336_omni",
        "parametric: itu_f1336_sector",
        ScenarioSchemaError,
        "platforms[1].antennas[0].pattern",
        "does not match any of the expected tags",
        "parametric: itu_f1336_sector",
    ),
    Variant(
        "parametric pattern with a bare-number gain",
        "peak_gain: 6 dBi",
        "peak_gain: 6",
        ScenarioSchemaError,
        "platforms[1].antennas[0].pattern.peak_gain",
        "a unit is required",
        "peak_gain: 6",
    ),
    Variant(
        "latitude out of range",
        "lat: -30.0 deg",
        "lat: -95.0 deg",
        ScenarioSchemaError,
        "platforms[1].position.lat",
        "latitude must be between -90 deg and 90 deg",
        "lat: -95.0 deg",
    ),
    Variant(
        "fixed platform with no attitude",
        "    attitude_ypr: [0 deg, 0 deg, 0 deg]\n",
        "",
        ScenarioSchemaError,
        "platforms[1]",
        "a fixed platform needs 'attitude_ypr'",
        "- id: gcs",
    ),
    Variant(
        "lever arm with two components",
        "[0.42 m, 0.00 m, 0.18 m]",
        "[0.42 m, 0.00 m]",
        ScenarioSchemaError,
        "platforms[0].antennas[0].lever_arm_body",
        "missing item at index 2",
        "lever_arm_body",
    ),
]


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-01")
@pytest.mark.parametrize("variant", VARIANTS, ids=lambda v: v.name)
def test_broken_variant_fails_with_expected_error(
    variant: Variant, example_yaml: str, write_scenario: WriteScenario
) -> None:
    text = variant.apply(example_yaml)
    path = write_scenario(text)
    with pytest.raises(ScenarioError) as info:
        load_scenario(path)
    error = info.value
    assert type(error) is variant.error, str(error)
    matching = [
        issue
        for issue in error.issues
        if issue.location == variant.location and variant.message in issue.message
    ]
    assert matching, f"expected {variant.location!r}: {variant.message!r} in:\n{error}"
    expected_line = text[: text.index(variant.line_of)].count("\n") + 1
    assert matching[0].line == expected_line, str(error)
    assert error.source == path.resolve()
    assert str(path.resolve()) in str(error)


@pytest.mark.unit
def test_at_least_ten_variants() -> None:
    # PLAN.md Stage 1: "ten deliberately broken variants each fail with the expected error".
    assert len(VARIANTS) >= 10
    assert len({v.name for v in VARIANTS}) == len(VARIANTS)
