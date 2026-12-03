"""What the viewer shows of a stored run (design doc 12.4; decision 0025).

The core makes these values from the run folder, as it does for an export, so
that the viewer and the server only pass them on. Nothing is interpolated.

**Signs.** In a budget row a loss is a negative contribution, so that the values
add up to the received power. This is for display only (decision 0025, an owner
ruling): the stored columns and the exports keep positive losses (design doc 3.1).

**Margin state** of a margin M (dB): ``failed`` if M < 0, ``marginal`` if
0 <= M < the link's marginal limit, otherwise ``good``; ``no_data`` if missing.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

from link_lyrebird.geometry.antenna_frame import antenna_position_ecef
from link_lyrebird.geometry.attitude import Attitude
from link_lyrebird.geometry.frames import ecef_to_geodetic, ecef_vector_to_ned, geodetic_to_ecef
from link_lyrebird.results.envelopes import primary_excess_db
from link_lyrebird.results.exports.data import FloatArray, runs_of
from link_lyrebird.results.exports.outages import outage_intervals

DEFAULT_MARGINAL_DB = 3.0
"""The marginal limit of a link that gives none (the owner's UI handover, UI-SPEC 7)."""
STATISTICS = {"worst": "min", "best": "max"}
"""Statistics with a complete budget: the terms of one stored sample (decision 0011)."""


def marginal_limit_db(link: Mapping[str, Any]) -> float:
    """The link's marginal limit from its manifest record."""
    value = link.get("marginal_margin_db")
    return DEFAULT_MARGINAL_DB if value is None else float(value)


def margin_state(margin_db: float, marginal_db: float) -> str:
    if math.isnan(margin_db):
        return "no_data"
    if margin_db < 0.0:
        return "failed"
    return "marginal" if margin_db < marginal_db else "good"


# --------------------------------------------------------------------------
# Flags
# --------------------------------------------------------------------------

_INPUT = frozenset(
    {
        "leap_second_assumed",
        "missing_tx_position",
        "missing_tx_attitude",
        "missing_rx_position",
        "missing_rx_attitude",
        "coincident_antennas",
        "empty_window",
    }
)


def flag_kind(name: str) -> str:
    if name in _INPUT or name.endswith("terrain_missing"):
        return "Input data"
    if name.startswith(("tx_pattern_", "rx_pattern_")) or name == "polarisation_undefined":
        return "Antenna"
    return "Propagation model"


def flag_term(name: str) -> str | None:
    """The budget row a flag qualifies, or None if it concerns the whole step."""
    if name.startswith("tx_pattern_") or name == "missing_tx_attitude":
        return "tx_gain"
    if name.startswith("rx_pattern_") or name == "missing_rx_attitude":
        return "rx_gain"
    if name == "polarisation_undefined":
        return "polarisation_loss"
    return None if name in _INPUT else "basic_loss"


@dataclass(frozen=True)
class FlagInterval:
    """Consecutive steps of one link that carry one flag."""

    id: str
    """F1, F2 and so on, in order of start time, then link, then name; fixed for a run."""
    name: str
    link_id: str
    kind: str
    text: str
    term: str | None
    start_s: float
    """Start of the first step's window."""
    end_s: float
    """End of the last step's window."""


def flag_intervals(
    links: Sequence[tuple[str, npt.NDArray[np.int64], tuple[tuple[str, ...], ...]]],
    analysis_step_s: float,
    texts: Mapping[str, str],
) -> list[FlagInterval]:
    """Every flag interval of a run, from (link id, steps, flags of each step) per link."""
    found: list[tuple[float, int, str, float]] = []
    for position, (_, step, flags) in enumerate(links):
        open_at: dict[str, int] = {}
        for first, last, state in runs_of(flags):
            assert isinstance(state, tuple)
            for name in [n for n in open_at if n not in state]:
                start = (int(step[open_at.pop(name)]) - 0.5) * analysis_step_s
                found.append((start, position, name, (int(step[first]) - 0.5) * analysis_step_s))
            for name in state:
                open_at.setdefault(name, first)
            if last == len(flags):
                end = (int(step[last - 1]) + 0.5) * analysis_step_s
                found += [
                    ((int(step[at]) - 0.5) * analysis_step_s, position, name, end)
                    for name, at in open_at.items()
                ]
    return [
        FlagInterval(
            f"F{number}",
            name,
            links[position][0],
            flag_kind(name),
            texts.get(name, name.replace("_", " ")),
            flag_term(name),
            start,
            end,
        )
        for number, (start, position, name, end) in enumerate(sorted(found), start=1)
    ]


# --------------------------------------------------------------------------
# The whole link
# --------------------------------------------------------------------------


def link_summary(
    step: npt.NDArray[np.int64],
    margin_db: FloatArray,
    analysis_step_s: float,
    marginal_db: float,
) -> dict[str, object]:
    """Margin states over the run, outages and their totals, from one margin statistic.

    ``availability_percent`` is the share of the steps *with a result* whose
    margin is not below 0 dB; steps without one are in ``no_data_s``.
    """
    states = [margin_state(m, marginal_db) for m in margin_db.tolist()]
    counts = {name: states.count(name) for name in ("good", "marginal", "failed", "no_data")}
    with_result = len(states) - counts["no_data"]
    intervals = outage_intervals(step, margin_db, analysis_step_s, 0.0)
    present = margin_db[~np.isnan(margin_db)]
    return {
        "marginal_margin_db": marginal_db,
        "states": [
            {
                "state": state,
                "start_s": (int(step[first]) - 0.5) * analysis_step_s,
                "end_s": (int(step[last - 1]) + 0.5) * analysis_step_s,
            }
            for first, last, state in runs_of(states)
        ],
        "outages": [asdict(i) for i in intervals if i.kind == "outage"],
        "outage_s": counts["failed"] * analysis_step_s,
        "no_data_s": counts["no_data"] * analysis_step_s,
        "availability_percent": None
        if with_result == 0
        else 100.0 * (with_result - counts["failed"]) / with_result,
        "lowest_margin_db": float(present.min()) if present.size else math.nan,
        "highest_margin_db": float(present.max()) if present.size else math.nan,
    }


# --------------------------------------------------------------------------
# The budget at one step
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class BudgetRow:
    key: str
    label: str
    value: float
    """Signed as shown: a loss is negative. NaN is missing."""
    unit: str
    kind: str
    """``contribution`` (adds to the level), ``component`` (part of its parent), ``result`` or
    ``reference``."""
    parent: str | None
    level_dbm: float
    """Running level after this contribution; NaN for every other kind."""
    level_label: str | None
    source: str
    """The stored column, or the manifest key, the value comes from."""
    formula: str | None
    flags: tuple[str, ...]
    """Names of the step's flags that qualify this row."""


def _number(row: Mapping[str, object], name: str) -> float:
    value = row.get(name)
    if value is None:
        return math.nan
    return float(value)  # type: ignore[arg-type]  # a stored float, or "-inf" as JSON text


def budget_rows(
    row: Mapping[str, object], link: Mapping[str, Any], statistic: str
) -> list[BudgetRow]:
    """The budget of a stored step as signed rows, in display order.

    ``row`` holds one results row by column name and ``link`` is the link's manifest
    record. The contributions add up to the received power (linkbudget.budget):

        P_r = P_t - L_tx + G_t - L_b - L_pol + G_r - L_rx
    """
    end = STATISTICS[statistic]
    flags = [str(f) for f in row.get("flags") or ()]  # type: ignore[attr-defined]
    rows: list[BudgetRow] = []
    level = 0.0

    def add(
        key: str,
        label: str,
        value: float,
        unit: str,
        source: str,
        kind: str = "contribution",
        parent: str | None = None,
        level_label: str | None = None,
        formula: str | None = None,
    ) -> None:
        nonlocal level
        shown = math.nan
        if kind == "contribution":
            level += value
            shown = level
        mine = tuple(f for f in flags if flag_term(f) == key)
        rows.append(
            BudgetRow(
                key, label, value, unit, kind, parent, shown, level_label, source, formula, mine
            )
        )

    def stored(name: str) -> tuple[float, str]:
        return _number(row, name), name

    def loss(name: str) -> tuple[float, str]:
        value = -_number(row, name)
        return value + 0.0, name  # no negative zero

    value, source = stored("tx_power_dbm")
    add("tx_power", "Transmit power", value, "dBm", source)
    value, source = loss("tx_feeder_loss_db")
    add("tx_feeder_loss", "Transmit feeder loss", value, "dB", source)
    value, source = stored(f"tx_gain_at_{end}_dbi")
    add("tx_gain", "Transmit antenna gain", value, "dBi", source, level_label="EIRP")
    value, source = loss(f"basic_loss_at_{end}_db")
    add(
        "basic_loss",
        "Basic transmission loss",
        value,
        "dB",
        source,
        formula="free space + excess over free space + ground reflection",
    )
    value, source = loss(f"free_space_loss_at_{end}_db")
    add("free_space_loss", "Free space", value, "dB", source, "component", "basic_loss")
    excess, additive = _number(row, "model_excess_db"), _number(row, "additive_loss_db")
    if not math.isnan(excess):
        # Both are at the step centre and apply to every sample of the step (decision 0011).
        primary = float(primary_excess_db(excess, additive))
        add(
            "model_excess",
            "Propagation model, excess over free space",
            -primary + 0.0,
            "dB",
            "model_excess_db" if math.isnan(additive) else "model_excess_db - additive_loss_db",
            "component",
            "basic_loss",
        )
        if not math.isnan(additive):
            value, source = loss("additive_loss_db")
            add(
                "additive_loss", "Terrain diffraction", value, "dB", source, "component",
                "basic_loss",
            )  # fmt: skip
    value, source = loss(f"ground_reflection_loss_at_{end}_db")
    if not math.isnan(value):
        add(
            "ground_reflection_loss", "Ground reflection", value, "dB", source, "component",
            "basic_loss",
        )  # fmt: skip
    value, source = loss(f"polarisation_loss_at_{end}_db")
    add("polarisation_loss", "Polarisation loss", value, "dB", source)
    value, source = stored(f"rx_gain_at_{end}_dbi")
    add("rx_gain", "Receive antenna gain", value, "dBi", source)
    value, source = loss("rx_feeder_loss_db")
    add("rx_feeder_loss", "Receive feeder loss", value, "dB", source)

    value, source = stored(f"rx_power_{end}_dbm")
    add(
        "rx_power", "Received power", value, "dBm", source, "result",
        formula="at the receiver input: the sum of the contributions",
    )  # fmt: skip
    if link["margin_mode"] == "snr":
        # SNR is referred to the antenna terminals (design doc 6.2).
        value, source = stored("rx_feeder_loss_db")
        add(
            "rx_feeder_back", "Receive feeder loss, back to the antenna terminals", value, "dB",
            source, "reference",
        )  # fmt: skip
        value, source = stored("noise_power_dbm")
        add("noise", "Noise", value, "dBm", source, "reference", formula="k T_sys B")
        value, source = stored(f"snr_{end}_db")
        add("snr", "SNR", value, "dB", source, "result", formula="P_r + L_rx - N")
        add(
            "required_snr", "Required SNR", float(link["required_snr_db"]), "dB",
            "links[].required_snr_db", "reference",
        )  # fmt: skip
        formula = "SNR - required SNR"
    else:
        add(
            "sensitivity", "Sensitivity", float(link["sensitivity_dbm"]), "dBm",
            "links[].sensitivity_dbm", "reference",
        )  # fmt: skip
        formula = "P_r - sensitivity"
    value, source = stored(f"margin_{end}_db")
    add("margin", "Margin", value, "dB", source, "result", formula=formula)
    return rows


def mean_rows(row: Mapping[str, object]) -> list[dict[str, object]]:
    """The three values that have a mean: the terms of a mean do not add up (decision 0025)."""
    return [
        {"key": key, "label": label, "value": _number(row, name), "unit": unit, "source": name}
        for key, label, name, unit in (
            ("rx_power", "Received power", "rx_power_mean_dbm", "dBm"),
            ("snr", "SNR", "snr_mean_db", "dB"),
            ("margin", "Margin", "margin_mean_db", "dB"),
        )
    ]


# --------------------------------------------------------------------------
# One budget row over time
# --------------------------------------------------------------------------


def term_column(key: str, statistic: str) -> tuple[str, str, float]:
    """(stem, unit, sign) of the envelope series behind a budget row (``envelopes.TERMS``).

    The shown value is sign x stored value: -1 for a loss, as in :func:`budget_rows`.
    Raises KeyError for a row that has no series.
    """
    end = STATISTICS[statistic]
    fixed = {
        "tx_power": ("tx_power", "dbm", 1.0),
        "tx_feeder_loss": ("tx_feeder_loss", "db", -1.0),
        "rx_feeder_loss": ("rx_feeder_loss", "db", -1.0),
        "model_excess": ("primary_excess", "db", -1.0),
        "additive_loss": ("additive_loss", "db", -1.0),
        "rx_power": (f"rx_power_{end}", "dbm", 1.0),
        "snr": (f"snr_{end}", "db", 1.0),
        "margin": (f"margin_{end}", "db", 1.0),
    }
    if key in fixed:
        return fixed[key]
    if key in ("tx_gain", "rx_gain"):
        return f"{key}_at_{end}", "dbi", 1.0
    if key in ("polarisation_loss", "free_space_loss", "basic_loss", "ground_reflection_loss"):
        return f"{key}_at_{end}", "db", -1.0
    raise KeyError(key)


# --------------------------------------------------------------------------
# Geometry at a step, and the path profile
# --------------------------------------------------------------------------


def platform_pose(record: Mapping[str, Any], row: Mapping[str, Any] | None) -> dict[str, float]:
    """A platform's position and yaw, pitch and roll (radians); NaN where missing.

    ``record`` is its manifest record and ``row`` its tracks row (None if it is fixed).
    """
    if row is None:
        position = record["position"]
        place = {k: float(position[k]) for k in ("lat_rad", "lon_rad", "height_m")}
        quaternion = [float(q) for q in position["body_to_ned_xyzw"]]
    else:
        place = {k: float(row[k]) for k in ("lat_rad", "lon_rad", "height_m")}
        quaternion = [float(row[f"body_to_ned_q{c}"]) for c in "xyzw"]
    angles = [math.nan] * 3
    if not any(math.isnan(q) for q in quaternion):
        angles = [float(a) for a in Attitude.from_quaternion_xyzw(quaternion).euler_ypr()]
    keys = ("yaw_rad", "pitch_rad", "roll_rad")
    return {
        **place,
        **dict(zip(keys, angles, strict=True)),
        **{f"body_to_ned_q{c}": q for c, q in zip("xyzw", quaternion, strict=True)},
    }


def antenna_ecef(
    record: Mapping[str, Any], antenna_id: str, pose: Mapping[str, float]
) -> FloatArray:
    """An antenna's phase centre (ECEF, metres); NaN where the pose is missing."""
    (antenna,) = [a for a in record["antennas"] if a["id"] == antenna_id]
    quaternion = [pose[f"body_to_ned_q{c}"] for c in "xyzw"]
    if any(math.isnan(v) for v in (*quaternion, pose["lat_rad"])):
        return np.full(3, np.nan)
    return antenna_position_ecef(
        geodetic_to_ecef(pose["lat_rad"], pose["lon_rad"], pose["height_m"]),
        Attitude.from_quaternion_xyzw(quaternion),
        np.asarray(antenna["lever_arm_body_m"], dtype=np.float64),
    )


def look_from(observer_ecef_m: FloatArray, target_ecef_m: FloatArray) -> dict[str, float]:
    """Azimuth from true north, clockwise, and elevation above the local horizontal (radians),
    at the observer, and the straight-line range. NaN if a point is missing."""
    if np.isnan(observer_ecef_m).any() or np.isnan(target_ecef_m).any():
        return {"azimuth_rad": math.nan, "elevation_rad": math.nan, "range_m": math.nan}
    lat, lon, _ = ecef_to_geodetic(observer_ecef_m)
    delta = target_ecef_m - observer_ecef_m
    north, east, down = (float(v) for v in ecef_vector_to_ned(delta, lat, lon))
    return {
        "azimuth_rad": math.atan2(east, north) % (2.0 * math.pi),
        "elevation_rad": math.atan2(-down, math.hypot(north, east)),
        "range_m": float(np.linalg.norm(delta)),
    }


def profile_drawing(columns: Mapping[str, Sequence[Any]]) -> dict[str, list[float]]:
    """The curves of a stored profile over the curved Earth, for drawing.

    Terrain and surface have the stored bulge added. The first Fresnel zone is the ray
    plus and minus its radius, measured vertically.
    """

    def get(name: str) -> FloatArray:
        return np.array([math.nan if v is None else v for v in columns[name]], dtype=np.float64)

    bulge, ray, radius = get("bulge_m"), get("ray_height_m"), get("fresnel_radius_m")
    return {
        "terrain_m": (get("terrain_m") + bulge).tolist(),
        "surface_m": (get("height_m") + bulge).tolist(),
        "fresnel_low_m": (ray - radius).tolist(),
        "fresnel_high_m": (ray + radius).tolist(),
    }
