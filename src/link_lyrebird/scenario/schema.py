"""Scenario schema, version 1 (design doc section 9).

The models mirror the YAML keys. Each field that holds a physical quantity
is read from a quantity string (``"1.35 GHz"``) at the boundary and stored as
a float64 in the internal unit, under a name that ends in the unit suffix
(``frequency_hz``); the YAML key stays as written in the scenario file
(``frequency``). Paths are resolved relative to the scenario file.

Rules (decision 0006):

- Unknown keys are errors, at every level.
- A field with no default is required. Defaults exist only where the design
  doc states one: ``k_factor`` (4/3, section 7) and ``cross_polar_limit``
  (20 dB, section 5).
- Values whose key names their unit (``time_percent``) and dimensionless
  values (``k_factor``) are bare numbers; every other quantity needs a unit.

Semantic checks that need the whole document (identifiers, references,
radios able to form a link budget) are in :mod:`link_lyrebird.scenario.loader`.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    ValidationInfo,
    field_validator,
    model_validator,
)

from link_lyrebird.units import Dimension, parse_quantity

SCHEMA_VERSION = 1

# Default effective Earth radius factor, design doc section 7.3: "The default k
# is 4/3 and is configurable per scenario."
DEFAULT_K_FACTOR = 4.0 / 3.0
# Default cross-polar discrimination, design doc section 5.4: "capped at a
# configurable cross-polar discrimination per antenna (default 20 dB)".
DEFAULT_CROSS_POLAR_LIMIT_DB = 20.0

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_UTC_TIMESTAMP = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})T(?P<time>\d{2}:\d{2}:\d{2})(?P<fraction>\.\d{1,6})?(?:Z|\+00:00)$"
)


def _quantity(dimension: Dimension) -> BeforeValidator:
    return BeforeValidator(lambda value: parse_quantity(value, dimension))


def _non_negative(value: float) -> float:
    if value < 0.0:
        raise ValueError(f"must not be negative (losses are positive dB numbers), got {value} dB")
    return value


def _positive(value: float) -> float:
    if not value > 0.0:
        raise ValueError(f"must be greater than zero, got {value}")
    return value


Length_m = Annotated[float, _quantity(Dimension.LENGTH)]
Duration_s = Annotated[float, _quantity(Dimension.DURATION)]
Frequency_hz = Annotated[float, _quantity(Dimension.FREQUENCY)]
Angle_rad = Annotated[float, _quantity(Dimension.ANGLE)]
PowerLevel_dbm = Annotated[float, _quantity(Dimension.POWER_LEVEL)]
Gain_dbi = Annotated[float, _quantity(Dimension.GAIN)]
Ratio_db = Annotated[float, _quantity(Dimension.LOSS)]
Temperature_k = Annotated[float, _quantity(Dimension.TEMPERATURE)]
Conductivity_s_per_m = Annotated[float, _quantity(Dimension.CONDUCTIVITY)]
Identifier = Annotated[str, Field(pattern=_IDENTIFIER.pattern)]
# A horizontal CRS as "AUTHORITY:CODE", for example "EPSG:4283". Whether PROJ
# knows it and can use it is checked by the loader (decision 0007).
CrsCode = Annotated[str, Field(pattern=r"^[A-Za-z]+:[0-9]+$")]
# Horizontal CRS of a position or log that names none (decision 0007).
DEFAULT_CRS = "EPSG:4326"
# YAML sequences arrive as lists. The container is converted to a tuple (so
# models stay immutable) while every element is still validated strictly.
Vector3_m = Annotated[tuple[Length_m, Length_m, Length_m], Field(strict=False)]
Ypr_rad = Annotated[tuple[Angle_rad, Angle_rad, Angle_rad], Field(strict=False)]
DatumName = Annotated[str, Field(min_length=1)]


def _resolve_path(value: object, info: ValidationInfo) -> Path:
    """Resolve a scenario path relative to the scenario file's folder.

    Scenario paths use ``/`` as the separator on every platform, so a scenario
    folder can move between Windows and Linux unchanged. A backslash is an
    error rather than a guess.
    """
    if not isinstance(value, str):
        raise ValueError(f"a path must be text, got {type(value).__name__}")
    if not value.strip():
        raise ValueError("a path must not be empty")
    if "\\" in value:
        raise ValueError(
            f"use '/' as the path separator in scenario files (it works on Windows too): {value!r}"
        )
    context = info.context or {}
    base = context.get("base_dir")
    if not isinstance(base, Path):
        raise ValueError("internal error: no scenario folder given to resolve paths against")
    posix, windows = PurePosixPath(value), PureWindowsPath(value)
    if windows.drive and not windows.is_absolute():
        raise ValueError(
            f"a path with a drive letter must be absolute, as 'D:/folder/file': {value!r}"
        )
    # Absolute is a leading '/' or a Windows drive ('D:/...'): PurePosixPath alone
    # calls 'D:/data/dem.tif' relative and would join it onto the scenario folder.
    if posix.is_absolute() or windows.is_absolute():
        return Path(value)
    return (base / Path(*posix.parts)).resolve()


ScenarioPath = Annotated[Path, BeforeValidator(_resolve_path)]


def parse_utc_timestamp(value: object) -> datetime:
    """Parse an ISO 8601 UTC timestamp such as ``2026-01-01T00:00:00Z``.

    The timestamp must give date and time to the second, may give up to six
    fractional digits, and must end in ``Z`` or ``+00:00``. A timestamp with no
    zone or another offset is an error: the design doc keeps times in UTC at the
    boundary.
    """
    if not isinstance(value, str):
        raise ValueError(f"expected an ISO 8601 UTC timestamp as text, got {type(value).__name__}")
    match = _UTC_TIMESTAMP.match(value)
    if match is None:
        raise ValueError(
            f"not an ISO 8601 UTC timestamp: {value!r} "
            "(expected for example '2026-01-01T00:00:00Z', ending in 'Z' or '+00:00')"
        )
    fraction = match["fraction"] or ""
    try:
        parsed = datetime.fromisoformat(f"{match['date']}T{match['time']}{fraction}")
    except ValueError as exc:
        raise ValueError(f"not a valid UTC timestamp: {value!r} ({exc})") from exc
    return parsed.replace(tzinfo=UTC)


UtcTimestamp = Annotated[datetime, BeforeValidator(parse_utc_timestamp)]


class _Model(BaseModel):
    # Defaults are internal values already (for example 20.0 dB), so they are
    # not passed through the quantity parsers again.
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, validate_default=False)


# --------------------------------------------------------------------------
# Scenario and environment
# --------------------------------------------------------------------------


class LeapSeconds(_Model):
    """Leap seconds after the built-in table expires (decision 0010, owner amendment 1)."""

    file: ScenarioPath | None = None
    """A newer IERS leap-seconds.list, used when it expires later than the built-in table."""
    assume_none_after_expiry: bool = False
    """Opt in to assuming no leap second was added after the table's expiry (recorded, flagged)."""


class ScenarioInfo(_Model):
    name: Annotated[str, Field(min_length=1)]
    epoch_utc: UtcTimestamp
    gap_limit_s: Annotated[Duration_s, Field(alias="gap_limit")]
    """Longest interval between log samples that is interpolated across (decision 0010)."""
    fast_step_s: Annotated[Duration_s | None, Field(alias="fast_step")] = None
    """Fast timeline step; default the slowest log's median sample interval (decision 0010)."""
    analysis_step_s: Annotated[Duration_s | None, Field(alias="analysis_step")] = None
    """Analysis step; default from the error budget, which is the fast step with free space
    only (decision 0011)."""
    leap_seconds: LeapSeconds = LeapSeconds()

    @field_validator("analysis_step_s", "fast_step_s", "gap_limit_s")
    @classmethod
    def _step_positive(cls, value: float | None) -> float | None:
        return None if value is None else _positive(value)


class Dem(_Model):
    path: ScenarioPath
    vertical_datum: DatumName
    kind: Literal["DSM", "DTM"]


class Buildings(_Model):
    """Building footprints (design doc 7.4; merge rules in decision 0019)."""

    path: ScenarioPath
    height_attribute: Annotated[str, Field(min_length=1)]
    """The feature attribute holding each building's height, in metres."""
    height: Literal["above_ground", "absolute"]
    height_datum: DatumName | None = None
    dem_rule: Literal["replace", "add"]

    @model_validator(mode="after")
    def _datum_matches_height(self) -> Buildings:
        if self.height == "absolute" and self.height_datum is None:
            raise ValueError("absolute building heights need a height_datum (there is no default)")
        if self.height == "above_ground" and self.height_datum is not None:
            raise ValueError("height_datum applies only to absolute building heights")
        if self.height == "absolute" and self.dem_rule == "add":
            raise ValueError(
                "absolute building heights replace the DEM; dem_rule 'add' needs heights "
                "above ground (decision 0019)"
            )
        return self


class Imagery(_Model):
    path: ScenarioPath


class Environment(_Model):
    dem: Dem | None = None
    buildings: Buildings | None = None
    imagery: Imagery | None = None
    geoid_grids: Annotated[dict[DatumName, ScenarioPath], Field(strict=False)] = Field(
        default_factory=dict
    )
    """Orthometric vertical datum name -> geoid grid file (design doc 4.3; decision 0007)."""
    k_factor: float = DEFAULT_K_FACTOR

    @field_validator("k_factor")
    @classmethod
    def _k_positive(cls, value: float) -> float:
        return _positive(value)


# --------------------------------------------------------------------------
# Platforms and antennas
# --------------------------------------------------------------------------


ColumnName = Annotated[str, Field(min_length=1)]


class TimeColumn(_Model):
    """The time column of a log and how its values are written (decision 0010)."""

    column: ColumnName
    format: Literal["iso8601", "seconds", "gps_week_seconds"]
    week_column: ColumnName | None = None

    @model_validator(mode="after")
    def _week(self) -> TimeColumn:
        if (self.format == "gps_week_seconds") != (self.week_column is not None):
            raise ValueError("week_column is required for, and only for, format gps_week_seconds")
        return self


def _unit_symbol(dimension: Dimension) -> BeforeValidator:
    def check(value: object) -> object:
        from link_lyrebird.units import column_scale

        if not isinstance(value, str):
            raise ValueError(f"a unit must be text, got {type(value).__name__}")
        column_scale(value, dimension)
        return value

    return BeforeValidator(check)


class AngleColumn(_Model):
    column: ColumnName
    unit: Annotated[str, _unit_symbol(Dimension.ANGLE)]


class LengthColumn(_Model):
    column: ColumnName
    unit: Annotated[str, _unit_symbol(Dimension.LENGTH)]


class Columns(_Model):
    """Which log columns hold what, with their units.

    Attitude is optional: give yaw, pitch and roll (3-2-1, true heading unless
    the trajectory declares a magnetic declination), or the quaternion columns
    qx, qy, qz, qw (Hamilton, body to NED), or neither.
    """

    time: TimeColumn
    lat: AngleColumn
    lon: AngleColumn
    height: LengthColumn
    yaw: AngleColumn | None = None
    pitch: AngleColumn | None = None
    roll: AngleColumn | None = None
    qx: ColumnName | None = None
    qy: ColumnName | None = None
    qz: ColumnName | None = None
    qw: ColumnName | None = None

    @model_validator(mode="after")
    def _attitude_groups(self) -> Columns:
        euler = [self.yaw, self.pitch, self.roll]
        quat = [self.qx, self.qy, self.qz, self.qw]
        if any(v is not None for v in euler) and not all(v is not None for v in euler):
            raise ValueError("give all of yaw, pitch and roll, or none of them")
        if any(v is not None for v in quat) and not all(v is not None for v in quat):
            raise ValueError("give all of qx, qy, qz and qw, or none of them")
        if all(v is not None for v in euler) and all(v is not None for v in quat):
            raise ValueError("give attitude as yaw, pitch and roll or as a quaternion, not both")
        return self


class Trajectory(_Model):
    adapter: Literal["csv_generic"]
    path: ScenarioPath
    time_base: Literal["UTC", "GPS", "boot"]
    boot_epoch_utc: UtcTimestamp | None = None
    """UTC instant at which a boot-relative log's time is zero."""
    clock_offset_s: Annotated[Duration_s | None, Field(alias="clock_offset")] = None
    """Added to every log time: true time = log time + clock_offset (design doc 3.2)."""
    crs: CrsCode = DEFAULT_CRS
    height_datum: DatumName
    reference_point: Annotated[str, Field(min_length=1)]
    magnetic_declination_rad: Annotated[Angle_rad | None, Field(alias="magnetic_declination")] = (
        None
    )
    """If given, the yaw column is magnetic heading: true = magnetic + declination (east +)."""
    columns: Columns | None = None
    """Column mapping; if omitted, the canonical layout in link_lyrebird.ingest.csv_generic."""

    @model_validator(mode="after")
    def _boot(self) -> Trajectory:
        if (self.time_base == "boot") != (self.boot_epoch_utc is not None):
            raise ValueError("boot_epoch_utc is required for, and only for, time_base boot")
        return self


class FixedPosition(_Model):
    lat_rad: Annotated[Angle_rad, Field(alias="lat")]
    lon_rad: Annotated[Angle_rad, Field(alias="lon")]
    height_m: Annotated[Length_m, Field(alias="height")]
    crs: CrsCode = DEFAULT_CRS
    height_datum: DatumName

    @field_validator("lat_rad")
    @classmethod
    def _lat_range(cls, value: float) -> float:
        # The bound is converted the same way as the parsed value, so exactly
        # 90 deg is accepted.
        if not -math.radians(90.0) <= value <= math.radians(90.0):
            raise ValueError("latitude must be between -90 deg and 90 deg")
        return value

    @field_validator("lon_rad")
    @classmethod
    def _lon_range(cls, value: float) -> float:
        if not -math.radians(180.0) <= value <= math.radians(180.0):
            raise ValueError("longitude must be between -180 deg and 180 deg")
        return value


class ParametricIsotropic(_Model):
    parametric: Literal["isotropic"]


class ParametricHalfWaveDipole(_Model):
    parametric: Literal["half_wave_dipole"]


class ParametricF1336Omni(_Model):
    parametric: Literal["itu_f1336_omni"]
    peak_gain_dbi: Annotated[Gain_dbi, Field(alias="peak_gain")]


ParametricPattern = Annotated[
    ParametricIsotropic | ParametricHalfWaveDipole | ParametricF1336Omni,
    Field(discriminator="parametric"),
]


def _pattern_form(value: Any) -> str:
    return "<pattern file>" if isinstance(value, str) else "<parametric pattern>"


# A pattern is a file path or a parametric pattern. The form is chosen from the
# value's type, so an error message is about the form that was written. The tag
# names cannot be YAML keys, so the loader can drop them from error locations.
PatternSpec = Annotated[
    Annotated[ScenarioPath, Tag("<pattern file>")]
    | Annotated[ParametricPattern, Tag("<parametric pattern>")],
    Discriminator(_pattern_form),
]


class Radio(_Model):
    tx_power_dbm: Annotated[PowerLevel_dbm | None, Field(alias="tx_power")] = None
    feeder_loss_db: Annotated[Ratio_db, Field(alias="feeder_loss")]
    noise_figure_db: Annotated[Ratio_db | None, Field(alias="noise_figure")] = None
    bandwidth_hz: Annotated[Frequency_hz | None, Field(alias="bandwidth")] = None
    required_snr_db: Annotated[Ratio_db | None, Field(alias="required_snr")] = None
    sensitivity_dbm: Annotated[PowerLevel_dbm | None, Field(alias="sensitivity")] = None
    antenna_temperature_k: Annotated[Temperature_k | None, Field(alias="antenna_temperature")] = (
        None
    )
    feeder_temperature_k: Annotated[Temperature_k | None, Field(alias="feeder_temperature")] = None

    @field_validator("feeder_loss_db", "noise_figure_db")
    @classmethod
    def _losses_non_negative(cls, value: float | None) -> float | None:
        return None if value is None else _non_negative(value)

    @field_validator("bandwidth_hz", "feeder_temperature_k")
    @classmethod
    def _positive_or_none(cls, value: float | None) -> float | None:
        return None if value is None else _positive(value)

    @field_validator("antenna_temperature_k")
    @classmethod
    def _temperature_non_negative(cls, value: float | None) -> float | None:
        if value is not None and value < 0.0:
            raise ValueError(f"a temperature must not be negative, got {value} K")
        return value


class Antenna(_Model):
    id: Identifier
    lever_arm_body_m: Annotated[Vector3_m, Field(alias="lever_arm_body")]
    mounting_ypr_rad: Annotated[Ypr_rad, Field(alias="mounting_ypr")]
    pattern: PatternSpec
    polarisation: Literal["linear_x", "linear_y", "linear_z", "rhcp", "lhcp"]
    cross_polar_limit_db: Annotated[Ratio_db, Field(alias="cross_polar_limit")] = (
        DEFAULT_CROSS_POLAR_LIMIT_DB
    )
    radio: Radio | None = None

    @field_validator("cross_polar_limit_db")
    @classmethod
    def _xpd_positive(cls, value: float) -> float:
        return _positive(value)


class Platform(_Model):
    id: Identifier
    trajectory: Trajectory | None = None
    position: FixedPosition | None = None
    attitude_ypr_rad: Annotated[Ypr_rad | None, Field(alias="attitude_ypr")] = None
    antennas: Annotated[tuple[Antenna, ...], Field(min_length=1, strict=False)]

    @model_validator(mode="after")
    def _one_source(self) -> Platform:
        if (self.trajectory is None) == (self.position is None):
            raise ValueError("a platform needs exactly one of 'trajectory' or 'position'")
        if self.position is not None and self.attitude_ypr_rad is None:
            raise ValueError("a fixed platform needs 'attitude_ypr' (there is no default attitude)")
        if self.trajectory is not None and self.attitude_ypr_rad is not None:
            raise ValueError("'attitude_ypr' applies only to fixed platforms; logs give attitude")
        return self


# --------------------------------------------------------------------------
# Links
# --------------------------------------------------------------------------


class ModelSelection(_Model):
    """A propagation model and its parameters (design doc 10.3).

    Which parameters a model needs, accepts or refuses is declared by the
    model itself and checked by the loader (decision 0014).
    """

    model: Identifier
    time_percent: float | None = None
    polarisation: Literal["horizontal", "vertical"] | None = None
    """Linear polarisation the model assumes for ground effects (ITU-R P.528: T_pol)."""
    msl_datum: DatumName | None = None
    """Vertical datum, named in environment.geoid_grids, giving heights above mean sea level."""
    ground_permittivity: float | None = None
    """Effective relative permittivity of the ground (ITU-R P.526 eq. 11a; decision 0019)."""
    ground_conductivity_s_per_m: Annotated[
        Conductivity_s_per_m | None, Field(alias="ground_conductivity")
    ] = None
    """Effective conductivity of the ground, S/m (ITU-R P.526 eq. 11a; decision 0019)."""
    location_percent: float | None = None
    """ITM location variability, percent (NTIA ITM v1.4 README: 0 < location < 100)."""
    situation_percent: float | None = None
    """ITM situation variability, percent (NTIA ITM v1.4 README: 0 < situation < 100)."""
    climate: (
        Literal[
            "equatorial",
            "continental_subtropical",
            "maritime_subtropical",
            "desert",
            "continental_temperate",
            "maritime_temperate_over_land",
            "maritime_temperate_over_sea",
        ]
        | None
    ) = None
    """ITM radio climate (NTIA ITM v1.4 README, ``climate`` 1 to 7)."""
    surface_refractivity_n_units: Annotated[float | None, Field(alias="surface_refractivity")] = (
        None
    )
    """ITM N_0: minimum monthly mean surface refractivity reduced to sea level, N-units
    (dimensionless; NTIA ITM v1.4 README: 250 <= N_0 <= 400)."""
    variability_mode: Literal["single_message", "accidental", "mobile", "broadcast"] | None = None
    """ITM mode of variability, the units digit of ``mdvar`` (NTIA ITM v1.4 README)."""
    eliminate_location_variability: bool | None = None
    """ITM ``mdvar`` + 10: location variability eliminated (NTIA ITM v1.4 README)."""
    eliminate_situation_variability: bool | None = None
    """ITM ``mdvar`` + 20: direct situation variability eliminated (NTIA ITM v1.4 README)."""
    reflecting_surface_height_m: Annotated[
        Length_m | None, Field(alias="reflecting_surface_height")
    ] = None
    """Two-ray: height of the flat reflecting surface above mean sea level of ``msl_datum``
    (decision 0021)."""

    @field_validator("location_percent", "situation_percent")
    @classmethod
    def _variability_percent_range(cls, value: float | None, info: ValidationInfo) -> float | None:
        if value is not None and not 0.0 < value < 100.0:
            raise ValueError(
                f"{info.field_name} must be between 0 and 100 (exclusive), got {value}"
            )
        return value

    @field_validator("surface_refractivity_n_units")
    @classmethod
    def _refractivity_range(cls, value: float | None) -> float | None:
        # NTIA ITM v1.4 README, N_0 limits; ValidateInputs.cpp returns ERROR__REFRACTIVITY outside.
        if value is not None and not 250.0 <= value <= 400.0:
            raise ValueError(
                f"surface_refractivity must be between 250 and 400 N-units, got {value}"
            )
        return value

    @field_validator("ground_permittivity")
    @classmethod
    def _permittivity_range(cls, value: float | None) -> float | None:
        if value is not None and not value >= 1.0:
            raise ValueError(f"ground_permittivity must be at least 1, got {value}")
        return value

    @field_validator("ground_conductivity_s_per_m")
    @classmethod
    def _conductivity_range(cls, value: float | None) -> float | None:
        if value is not None and value < 0.0:
            raise ValueError(f"ground_conductivity must not be negative, got {value} S/m")
        return value

    @field_validator("time_percent")
    @classmethod
    def _percent_range(cls, value: float | None) -> float | None:
        if value is not None and not 0.0 < value < 100.0:
            raise ValueError(f"time_percent must be between 0 and 100 (exclusive), got {value}")
        return value


class Propagation(_Model):
    primary: ModelSelection
    additional: Annotated[tuple[ModelSelection, ...], Field(strict=False)] = ()


AntennaRef = Annotated[
    str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
]


class MeasuredValue(_Model):
    """The measured column: what it is, and its unit (decision 0023)."""

    column: ColumnName
    quantity: Literal["rx_power", "snr"]
    """``rx_power``: power at the receiver input (design doc 6.1); ``snr``: the SNR of 6.2."""
    unit: Literal["dBm", "dBW", "dB"]

    @model_validator(mode="after")
    def _unit_matches(self) -> MeasuredValue:
        allowed = ("dB",) if self.quantity == "snr" else ("dBm", "dBW")
        if self.unit not in allowed:
            raise ValueError(f"{self.quantity} is given in {' or '.join(allowed)}, not {self.unit}")
        return self


class Measured(_Model):
    """Recorded signal levels to compare with the link's prediction (decision 0023)."""

    path: ScenarioPath
    time_base: Literal["UTC", "GPS", "boot"]
    boot_epoch_utc: UtcTimestamp | None = None
    clock_offset_s: Annotated[Duration_s | None, Field(alias="clock_offset")] = None
    """Added to every log time: true time = log time + clock_offset (design doc 3.2)."""
    time: TimeColumn
    value: MeasuredValue

    @model_validator(mode="after")
    def _boot(self) -> Measured:
        if (self.time_base == "boot") != (self.boot_epoch_utc is not None):
            raise ValueError("boot_epoch_utc is required for, and only for, time_base boot")
        return self


class Link(_Model):
    id: Identifier
    tx: AntennaRef
    rx: AntennaRef
    frequency_hz: Annotated[Frequency_hz, Field(alias="frequency")]
    propagation: Propagation
    measured: Measured | None = None
    marginal_margin_db: Annotated[Ratio_db | None, Field(alias="marginal_margin")] = None
    """Margins from 0 dB to this are shown as marginal; display only (decision 0025)."""

    @field_validator("frequency_hz")
    @classmethod
    def _frequency_positive(cls, value: float) -> float:
        return _positive(value)

    @field_validator("marginal_margin_db")
    @classmethod
    def _marginal_non_negative(cls, value: float | None) -> float | None:
        return None if value is None else _non_negative(value)


# --------------------------------------------------------------------------
# Document
# --------------------------------------------------------------------------


class ScenarioDocument(_Model):
    schema_version: Literal[1]
    scenario: ScenarioInfo
    environment: Environment = Environment()
    platforms: Annotated[tuple[Platform, ...], Field(min_length=1, strict=False)]
    links: Annotated[tuple[Link, ...], Field(min_length=1, strict=False)]
