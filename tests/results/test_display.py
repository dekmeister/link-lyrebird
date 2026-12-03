"""What the viewer shows, made by the core (decision 0025)."""

import math

import numpy as np
import pytest

from link_lyrebird.results.display import (
    budget_rows,
    flag_intervals,
    link_summary,
    look_from,
    margin_state,
    marginal_limit_db,
    mean_rows,
    profile_drawing,
)

# One stored row, worked by hand with P_r = P_t - L_tx + G_t - L_b - L_pol + G_r - L_rx:
#   worst: 40 - 2 + 3 - 130 - 0.5 + 6 - 1.5 = -85.0 dBm;  L_b = 120 + 9 + 1 = 130 dB
#   best:  40 - 2 + 4 - 128 - 0.25 + 7 - 1.5 = -80.75 dBm; L_b = 118 + 9 + 1 = 128 dB
#   SNR = P_r + L_rx - N: worst -85 + 1.5 + 100 = 16.5 dB, best -80.75 + 1.5 + 100 = 20.75 dB
#   margin over 12 dB: worst 4.5 dB, best 8.75 dB
ROW: dict[str, object] = {
    "tx_power_dbm": 40.0,
    "tx_feeder_loss_db": 2.0,
    "rx_feeder_loss_db": 1.5,
    "tx_gain_at_min_dbi": 3.0,
    "rx_gain_at_min_dbi": 6.0,
    "polarisation_loss_at_min_db": 0.5,
    "free_space_loss_at_min_db": 120.0,
    "basic_loss_at_min_db": 130.0,
    "rx_power_min_dbm": -85.0,
    "snr_min_db": 16.5,
    "margin_min_db": 4.5,
    "tx_gain_at_max_dbi": 4.0,
    "rx_gain_at_max_dbi": 7.0,
    "polarisation_loss_at_max_db": 0.25,
    "free_space_loss_at_max_db": 118.0,
    "basic_loss_at_max_db": 128.0,
    "rx_power_max_dbm": -80.75,
    "snr_max_db": 20.75,
    "margin_max_db": 8.75,
    "model_excess_db": 10.0,
    "additive_loss_db": 1.0,
    "ground_reflection_loss_at_min_db": None,
    "ground_reflection_loss_at_max_db": None,
    "noise_power_dbm": -100.0,
    "rx_power_mean_dbm": -83.0,
    "snr_mean_db": 18.5,
    "margin_mean_db": 6.5,
    "flags": ["itu_p526_obstacles_obstructed", "tx_pattern_coarse_grid", "leap_second_assumed"],
}
SNR_LINK = {"margin_mode": "snr", "required_snr_db": 12.0, "sensitivity_dbm": None}


@pytest.mark.unit
@pytest.mark.req("CONV-12.4-03")
@pytest.mark.req("CONV-12.3-05")
@pytest.mark.parametrize(
    ("statistic", "signed", "levels", "power"),
    [
        (
            "worst",
            {
                "tx_power": 40.0,
                "tx_feeder_loss": -2.0,
                "tx_gain": 3.0,
                "basic_loss": -130.0,
                "polarisation_loss": -0.5,
                "rx_gain": 6.0,
                "rx_feeder_loss": -1.5,
            },
            [40.0, 38.0, 41.0, -89.0, -89.5, -83.5, -85.0],
            -85.0,
        ),
        (
            "best",
            {
                "tx_power": 40.0,
                "tx_feeder_loss": -2.0,
                "tx_gain": 4.0,
                "basic_loss": -128.0,
                "polarisation_loss": -0.25,
                "rx_gain": 7.0,
                "rx_feeder_loss": -1.5,
            },
            [40.0, 38.0, 42.0, -86.0, -86.25, -79.25, -80.75],
            -80.75,
        ),
    ],
)
def test_signed_contributions_add_up_to_the_received_power(
    statistic: str, signed: dict[str, float], levels: list[float], power: float
) -> None:
    rows = budget_rows(ROW, SNR_LINK, statistic)
    contributions = [r for r in rows if r.kind == "contribution"]
    # Every value is a short binary fraction, so the comparisons are exact.
    assert {r.key: r.value for r in contributions} == signed
    assert [r.level_dbm for r in contributions] == levels
    by_key = {r.key: r for r in rows}
    assert by_key["rx_power"].value == power == levels[-1]
    assert by_key["tx_gain"].level_label == "EIRP"
    parts = [r.value for r in rows if r.parent == "basic_loss"]
    # -free space, -(10 - 1) model excess, -1 terrain.
    assert parts == [signed["basic_loss"] + 10.0, -9.0, -1.0]
    assert sum(parts) == signed["basic_loss"]


@pytest.mark.unit
def test_snr_and_margin_rows_can_be_followed_by_hand() -> None:
    rows = {r.key: r for r in budget_rows(ROW, SNR_LINK, "worst")}
    # P_r + L_rx - N = SNR; without the feeder row the column would be 1.5 dB out.
    power, back, noise = (rows[k].value for k in ("rx_power", "rx_feeder_back", "noise"))
    assert power + back - noise == rows["snr"].value == 16.5
    assert rows["snr"].value - rows["required_snr"].value == rows["margin"].value == 4.5
    link = {"margin_mode": "sensitivity", "required_snr_db": None, "sensitivity_dbm": -90.0}
    keys = [r.key for r in budget_rows(ROW, link, "worst")]
    assert keys[-3:] == ["rx_power", "sensitivity", "margin"]
    assert "snr" not in keys and "noise" not in keys


@pytest.mark.unit
def test_missing_terms_stay_missing() -> None:
    rows = {r.key: r for r in budget_rows({**ROW, "tx_gain_at_min_dbi": None}, SNR_LINK, "worst")}
    assert math.isnan(rows["tx_gain"].value)
    assert rows["tx_feeder_loss"].level_dbm == 38.0
    assert all(math.isnan(rows[k].level_dbm) for k in ("tx_gain", "basic_loss", "rx_feeder_loss"))
    # A pattern null is a value, not a missing one.
    null = {r.key: r for r in budget_rows({**ROW, "tx_gain_at_min_dbi": "-inf"}, SNR_LINK, "worst")}
    assert null["tx_gain"].value == -math.inf


@pytest.mark.unit
def test_flags_go_to_the_rows_they_qualify() -> None:
    rows = {r.key: r.flags for r in budget_rows(ROW, SNR_LINK, "worst") if r.flags}
    assert rows == {
        "basic_loss": ("itu_p526_obstacles_obstructed",),
        "tx_gain": ("tx_pattern_coarse_grid",),
    }  # leap_second_assumed concerns the whole step


@pytest.mark.unit
def test_mean_has_three_rows() -> None:
    assert [(r["key"], r["value"]) for r in mean_rows(ROW)] == [
        ("rx_power", -83.0),
        ("snr", 18.5),
        ("margin", 6.5),
    ]


@pytest.mark.unit
@pytest.mark.req("CONV-12.3-04")
def test_margin_states_at_their_bounds() -> None:
    below = math.nextafter(0.0, -1.0)
    cases = {below: "failed", 0.0: "marginal", 2.9999: "marginal", 3.0: "good", -math.inf: "failed"}
    assert {m: margin_state(m, 3.0) for m in cases} == cases
    assert margin_state(math.nan, 3.0) == "no_data"
    assert marginal_limit_db({}) == 3.0  # the handover's default
    assert marginal_limit_db({"marginal_margin_db": 6.0}) == 6.0


@pytest.mark.unit
def test_flag_intervals_and_their_identifiers() -> None:
    # Steps 0 to 5 of 2 s; a step k covers [2k - 1, 2k + 1) s.
    step = np.arange(6, dtype=np.int64)
    a = (("x",), ("x", "y"), ("y",), (), ("x",), ("x",))
    b = ((), (), ("y",), (), (), ())
    found = flag_intervals([("a", step, a), ("b", step, b)], 2.0, {"x": "text of x"})
    assert [(f.id, f.link_id, f.name, f.start_s, f.end_s) for f in found] == [
        ("F1", "a", "x", -1.0, 3.0),  # steps 0 and 1
        ("F2", "a", "y", 1.0, 5.0),  # steps 1 and 2
        ("F3", "b", "y", 3.0, 5.0),  # step 2
        ("F4", "a", "x", 7.0, 11.0),  # steps 4 and 5, to the end of the run
    ]
    assert (found[0].text, found[1].text) == ("text of x", "y")


@pytest.mark.unit
def test_link_summary_counts_by_hand() -> None:
    # Steps 10 to 17 of 0.5 s: 2 good, 1 marginal, 2 failed, 1 missing, 1 failed, 1 good.
    margin = np.array([5.0, 3.0, 1.0, -0.5, -2.0, np.nan, -1.0, 4.0])
    s = link_summary(np.arange(10, 18, dtype=np.int64), margin, 0.5, 3.0)
    assert [(x["state"], x["start_s"], x["end_s"]) for x in s["states"]] == [  # type: ignore[attr-defined]
        ("good", 4.75, 5.75),
        ("marginal", 5.75, 6.25),
        ("failed", 6.25, 7.25),
        ("no_data", 7.25, 7.75),
        ("failed", 7.75, 8.25),
        ("good", 8.25, 8.75),
    ]
    assert [(x["start_s"], x["end_s"]) for x in s["outages"]] == [(6.25, 7.25), (7.75, 8.25)]  # type: ignore[attr-defined]
    assert (s["outage_s"], s["no_data_s"]) == (1.5, 0.5)
    # 7 steps with a result, 3 of them failed: 100 x 4 / 7. One rounding of the division.
    assert s["availability_percent"] == pytest.approx(400.0 / 7.0, rel=1e-15)
    assert (s["lowest_margin_db"], s["highest_margin_db"]) == (-2.0, 5.0)
    empty = link_summary(np.arange(1, dtype=np.int64), np.array([np.nan]), 0.5, 3.0)
    assert empty["availability_percent"] is None


@pytest.mark.unit
def test_look_angles_by_hand() -> None:
    """At 0 N 0 E: ECEF x is up, y is east and z is north. Target 300 m east and 400 m up."""
    origin = np.array([6378137.0, 0.0, 0.0])
    look = look_from(origin, origin + np.array([400.0, 300.0, 0.0]))
    # Azimuth 90 deg (east; north would be 0), elevation atan(4/3), range 500 m. 1e-9 covers
    # the rounding of 6e6 m coordinates over 500 m.
    assert look["azimuth_rad"] == pytest.approx(math.pi / 2, abs=1e-9)
    assert look["elevation_rad"] == pytest.approx(math.atan2(4.0, 3.0), abs=1e-9)
    assert look["range_m"] == pytest.approx(500.0, abs=1e-6)
    west = look_from(origin, origin + np.array([0.0, -300.0, 0.0]))
    assert west["azimuth_rad"] == pytest.approx(1.5 * math.pi, abs=1e-9)
    assert math.isnan(look_from(origin, np.full(3, np.nan))["range_m"])


@pytest.mark.unit
def test_profile_curves_by_hand() -> None:
    curves = profile_drawing(
        {
            "terrain_m": [10.0, None],
            "height_m": [30.0, None],
            "bulge_m": [2.0, 2.0],
            "ray_height_m": [50.0, 51.0],
            "fresnel_radius_m": [5.0, 6.0],
        }
    )
    assert (curves["terrain_m"][0], curves["surface_m"][0]) == (12.0, 32.0)
    assert (curves["fresnel_low_m"], curves["fresnel_high_m"]) == ([45.0, 45.0], [55.0, 57.0])
    assert math.isnan(curves["terrain_m"][1]) and math.isnan(curves["surface_m"][1])
