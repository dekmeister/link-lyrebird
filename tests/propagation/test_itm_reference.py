"""ITM against NTIA's published examples (PLAN.md Stage 9; decision 0021).

Oracles, all published by NTIA/ITS and copied into tests/data/ntia_itm/
(US government works, see tests/data/README.md):

- ``p2p.csv`` and ``pfls.csv`` from NTIA/itm release v1.4: five
  point-to-point TLS cases (inputs and A__db printed to 0.01 dB) and their
  terrain profiles in PFL format.
- ``i_p2ptls.txt``, ``pfl.txt`` and ``o_p2ptls.txt`` from NTIA/itm v1.4
  cmd_examples: one TLS case with the intermediate values, printed by the
  v1.3 driver (v1.4 changed only the reported mode in diffraction and
  troposcatter; this case is line of sight).
- ``wiki-ITM-python.qmd``: NTIA propagation-library-wiki, models/ITM/python.qmd
  at commit 1d9fc65, "Site Specific Basic Transmission Loss (TLS)", whose
  asserts give A__db to 17 significant figures.

Each case is checked twice: the reference implementation called directly,
and through the plugin, so the adapter's mappings (climate, polarisation,
mdvar, PFL) are checked against the same published numbers.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np
import pytest

from link_lyrebird.geometry.profile import Profile
from link_lyrebird.propagation.itm import Itm, call_itm_p2p
from link_lyrebird.propagation.model import PathInputs

DATA = Path(__file__).resolve().parents[1] / "data" / "ntia_itm"
CLIMATE_NAMES = {
    1: "equatorial",
    2: "continental_subtropical",
    3: "maritime_subtropical",
    4: "desert",
    5: "continental_temperate",
    6: "maritime_temperate_over_land",
    7: "maritime_temperate_over_sea",
}
MODES = {0: "single_message", 1: "accidental", 2: "mobile", 3: "broadcast"}


def _p2p_cases() -> list[tuple[dict[str, str], list[float]]]:
    rows = list(csv.DictReader((DATA / "p2p.csv").open(encoding="utf-8")))
    pfls = [
        [float(v) for v in line.split(",")]
        for line in (DATA / "pfls.csv").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(rows) == len(pfls) == 5
    return list(zip(rows, pfls, strict=True))


def _profile(pfl: list[float]) -> Profile:
    """A profile whose heights above sea level are the PFL elevations (N = 0)."""
    n = int(pfl[0]) + 1
    elevations = np.array(pfl[2:], dtype=np.float64)
    assert elevations.size == n
    distance = np.arange(n, dtype=np.float64) * pfl[1]
    zeros = np.zeros(n)
    return Profile(
        distance, zeros, zeros, elevations, elevations, np.zeros(n, dtype=bool), zeros, "test"
    )


def _through_plugin(
    pfl: list[float],
    h_tx: float,
    h_rx: float,
    f_mhz: float,
    *,
    climate: int,
    n_0: float,
    pol: int,
    epsilon: float,
    sigma: float,
    mdvar: int,
    time: float,
    location: float,
    situation: float,
) -> float:
    profile = _profile(pfl)
    path = PathInputs(
        frequency_hz=f_mhz * 1e6,
        range_m=math.nan,
        distance_m=float(profile.length_m),
        heights_m=(h_tx, h_rx),
        time_percent=time,
        polarisation="vertical" if pol == 1 else "horizontal",
        ground_permittivity=epsilon,
        ground_conductivity_s_per_m=sigma,
        profile=profile,
        location_percent=location,
        situation_percent=situation,
        climate=CLIMATE_NAMES[climate],
        surface_refractivity_n_units=n_0,
        variability_mode=MODES[mdvar % 10],
        eliminate_location_variability=(mdvar % 20) >= 10,
        eliminate_situation_variability=mdvar >= 20,
    )
    return Itm().evaluate(path).loss_db


@pytest.mark.reference
@pytest.mark.req("CONV-14-12")
@pytest.mark.req("CONV-10.4-03")
@pytest.mark.parametrize("case", range(5))
def test_matches_the_ntia_p2p_vectors(case: int) -> None:
    # p2p.csv prints A__db to 0.01 dB, so the published value is the true one to
    # +/- 0.005 dB; differences between compilers are some 1e-12 dB, far below that.
    row, pfl = _p2p_cases()[case]
    args = dict(
        climate=int(row["climate"]),
        n_0=float(row["N_0"]),
        pol=int(row["pol"]),
        epsilon=float(row["epsilon"]),
        sigma=float(row["sigma"]),
        mdvar=int(row["mdvar"]),
        time=float(row["time"]),
        location=float(row["location"]),
        situation=float(row["situation"]),
    )
    h_tx, h_rx, f = float(row["h_tx__meter"]), float(row["h_rx__meter"]), float(row["f__mhz"])
    expected = float(row["A__db"])
    raw = call_itm_p2p(
        h_tx, h_rx, pfl, args["climate"], args["n_0"], f, args["pol"], args["epsilon"],
        args["sigma"], args["mdvar"], args["time"], args["location"], args["situation"],
    )  # fmt: skip
    assert raw.return_code in (0, 1)
    assert raw.a_db == pytest.approx(expected, abs=0.005)
    assert _through_plugin(pfl, h_tx, h_rx, f, **args) == pytest.approx(expected, abs=0.005)  # type: ignore[arg-type]


def _key_values(path: Path) -> dict[str, str]:
    return dict(
        line.split(",", 1) for line in path.read_text(encoding="utf-8").splitlines() if line
    )


@pytest.mark.reference
@pytest.mark.req("CONV-14-12")
@pytest.mark.req("CONV-10.4-03")
def test_matches_the_cmd_example_with_intermediate_values() -> None:
    # o_p2ptls.txt prints each value to the digits shown; the tolerance is half a unit
    # in the last printed digit.
    inputs = _key_values(DATA / "i_p2ptls.txt")
    pfl = [float(v) for v in (DATA / "pfl.txt").read_text(encoding="utf-8").split(",")]
    raw = call_itm_p2p(
        float(inputs["h_tx__meter"]), float(inputs["h_rx__meter"]), pfl,
        int(inputs["climate"]), float(inputs["N_0"]), float(inputs["f__mhz"]),
        int(inputs["pol"]), float(inputs["epsilon"]), float(inputs["sigma"]),
        int(inputs["mdvar"]), float(inputs["time"]), float(inputs["location"]),
        float(inputs["situation"]),
    )  # fmt: skip
    assert raw.return_code == 0 and raw.warnings == 0  # "0x0000 [No Warnings]", "0 [Success]"
    assert raw.a_db == pytest.approx(114.5, abs=0.05)  # Basic Transmission Loss 114.5 dB
    assert raw.a_fs_db == pytest.approx(114.5, abs=0.05)  # Free Space 114.5 dB
    assert raw.d_km == pytest.approx(3.635, abs=0.0005)
    assert raw.theta_hzn_rad[0] * 1e3 == pytest.approx(-1.949, abs=0.0005)  # mrad
    assert raw.theta_hzn_rad[1] * 1e3 == pytest.approx(-0.856, abs=0.0005)
    assert raw.d_hzn_m[0] == pytest.approx(14868, abs=0.5)
    assert raw.d_hzn_m[1] == pytest.approx(6494, abs=0.5)
    assert raw.h_e_m[0] == pytest.approx(15.0, abs=0.05)
    assert raw.h_e_m[1] == pytest.approx(3.0, abs=0.05)
    assert raw.n_s == pytest.approx(251.5, abs=0.05)
    assert raw.delta_h_m == pytest.approx(3.2, abs=0.05)
    assert raw.a_ref_db == pytest.approx(0.0, abs=0.05)
    assert raw.mode == "line_of_sight"  # "Mode of Propagation 1 [Line of Sight]"


@pytest.mark.reference
@pytest.mark.req("CONV-14-12")
@pytest.mark.req("CONV-10.4-03")
def test_matches_the_wiki_example_to_full_precision() -> None:
    # wiki-ITM-python.qmd, "Site Specific Basic Transmission Loss (TLS)":
    #   pfl = [5, 200, 5, 7, 2, 4, 7, 5]; f 3500 MHz; h_tx 10 m, h_rx 5 m; N_0 301;
    #   epsilon 15, sigma 0.005; ContinentalTemperate; Horizontal; mdvar 13; 50/50/50.
    #   assert(A__db == 105.85899333756423); h_e TX 10.222222222222221 m;
    #   A_fs 103.33136088700552 dB; mode LineOfSight; warnings == 0.
    # NTIA's value comes from its MSVC build; ours from g++ or MSVC without fused
    # multiply-adds. 1e-9 dB allows last-bit differences in the maths library (PLAN.md,
    # "Platforms": golden comparisons across platforms start at 1e-9 dB).
    pfl = [5.0, 200.0, 5.0, 7.0, 2.0, 4.0, 7.0, 5.0]
    raw = call_itm_p2p(10.0, 5.0, pfl, 5, 301.0, 3500.0, 0, 15.0, 0.005, 13, 50.0, 50.0, 50.0)
    assert raw.return_code == 0 and raw.warnings == 0
    assert raw.a_db == pytest.approx(105.85899333756423, abs=1e-9)
    assert raw.h_e_m[0] == pytest.approx(10.222222222222221, abs=1e-9)
    assert raw.a_fs_db == pytest.approx(103.33136088700552, abs=1e-9)
    assert raw.mode == "line_of_sight"
    through = _through_plugin(
        pfl, 10.0, 5.0, 3500.0, climate=5, n_0=301.0, pol=0, epsilon=15.0, sigma=0.005,
        mdvar=13, time=50.0, location=50.0, situation=50.0,
    )  # fmt: skip
    assert through == pytest.approx(105.85899333756423, abs=1e-9)
