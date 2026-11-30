"""The ITS Irregular Terrain Model (Longley-Rice) through the NTIA reference code (decision 0021).

link-lyrebird calls the NTIA/ITS ITM C++ implementation, release v1.4,
vendored unmodified in ``third_party/ntia-itm``, built by
``tools/build_itm.py`` and called through ctypes. Its README says version 1.3
of the C++ code "is functionally identical to version 1.2.2 of the FORTRAN
source". v1.4's only source change from v1.3 corrects the reported mode of
propagation, which v1.3 gave as troposcatter in diffraction and the other way
round (NTIA/itm issue 2, "All the prediction values it returns are correct").
Point-to-point mode with time, location and situation variability
(``ITM_P2P_TLS_Ex``) is used.

Inputs (NTIA ITM v1.4 README, "Inputs"):

- ``h_tx__meter``, ``h_rx__meter``: structural heights of the terminals,
  m. link-lyrebird gives each antenna's height above the profile's height at
  its end (``height_reference = "above_ground"``): the antenna's ellipsoidal
  height minus the DEM (with buildings merged) at its ground point.
- ``pfl``: the terrain profile from TX to RX in PFL format: number of
  intervals, spacing in metres, then elevations above sea level in metres.
  link-lyrebird passes the raw profile (ITM handles curvature and refraction
  itself, design doc 7.2), equally spaced at the DEM's native spacing, in
  heights above mean sea level of the selection's ``msl_datum``.
- ``climate``, ``N_0``, ``f__mhz``, ``pol``, ``epsilon``, ``sigma``,
  ``mdvar``, ``time``, ``location``, ``situation``: from the model selection,
  or the defaults below.

Envelope (README limits): 20 MHz <= f <= 20 GHz; 0.5 m <= h <= 3000 m;
distance greater than 1 km (README, first paragraph). Outside the height and
frequency limits ITM returns an error code and link-lyrebird returns NaN with
flags; it never clamps. ITM's own warning bits (ERRORS_AND_WARNINGS.md)
become flags.

Outputs: ``A__db`` (basic transmission loss), and from the intermediate values
the free-space loss ``A_fs__db``, the reference attenuation ``A_ref__db`` and
the mode of propagation.
"""

from __future__ import annotations

import ctypes
import hashlib
import math
import sys
from functools import cache
from typing import Literal

import numpy as np

from link_lyrebird.propagation.model import (
    Default,
    Envelope,
    HeightReference,
    ModelResult,
    Parameters,
    PathInputs,
    Range,
)
from link_lyrebird.resources import native_library

MODEL_ID = "ntia_itm"
STANDARD = (
    "ITS Irregular Terrain Model (Longley-Rice), point-to-point mode with time, location and "
    "situation variability; the algorithm of FORTRAN version 1.2.2 (NTIA ITM README)"
)
IMPLEMENTATION_BASE = (
    "NTIA/ITS ITM reference implementation, release v1.4, unmodified "
    "(third_party/ntia-itm/MODIFICATIONS.md), called through ctypes"
)
BUILD = "python tools/build_itm.py (decision 0021)"

# Return codes, from include/Errors.h and ERRORS_AND_WARNINGS.md (NTIA v1.4).
SUCCESS = 0
SUCCESS_WITH_WARNINGS = 1
ERRORS = {
    1000: "tx_terminal_height",
    1001: "rx_terminal_height",
    1002: "invalid_radio_climate",
    1003: "invalid_time",
    1004: "invalid_location",
    1005: "invalid_situation",
    1008: "refractivity",
    1009: "frequency",
    1010: "polarization",
    1011: "epsilon",
    1012: "sigma",
    1013: "ground_impedance",
    1014: "mdvar",
    1016: "effective_earth",
    1017: "path_distance",
    1018: "delta_h",
    1021: "surface_refractivity_small",
    1022: "surface_refractivity_large",
}
# Warning flags, from include/Warnings.h and ERRORS_AND_WARNINGS.md (NTIA v1.4).
WARNINGS = {
    0x0001: "tx_terminal_height",
    0x0002: "rx_terminal_height",
    0x0004: "frequency",
    0x0008: "path_distance_too_big_1",
    0x0010: "path_distance_too_big_2",
    0x0020: "path_distance_too_small_1",
    0x0040: "path_distance_too_small_2",
    0x0080: "tx_horizon_angle",
    0x0100: "rx_horizon_angle",
    0x0200: "tx_horizon_distance_1",
    0x0400: "rx_horizon_distance_1",
    0x0800: "tx_horizon_distance_2",
    0x1000: "rx_horizon_distance_2",
    0x2000: "extreme_variabilities",
    0x4000: "surface_refractivity",
}
# Descriptions for the run manifest, by flag suffix (ERRORS_AND_WARNINGS.md wording).
FLAG_TEXTS: dict[str, str] = {
    "itm_not_computed": "the ITM reference implementation refused the inputs; the "
    "itm_error_ flag names the return code",
    "itm_error_tx_terminal_height": "ITM error: TX terminal height is out of range",
    "itm_error_rx_terminal_height": "ITM error: RX terminal height is out of range",
    "itm_error_frequency": "ITM error: frequency is out of range",
    "itm_error_path_distance": "ITM error: path distance is out of range",
    "itm_error_delta_h": "ITM error: terrain irregularity parameter is out of range",
    "itm_error_ground_impedance": "ITM error: the imaginary part of the ground impedance is "
    "larger than the real part",
    "itm_error_effective_earth": "ITM error: internally computed effective earth radius is invalid",
    "itm_warning_tx_terminal_height": "ITM warning: TX terminal height is near its limits",
    "itm_warning_rx_terminal_height": "ITM warning: RX terminal height is near its limits",
    "itm_warning_frequency": "ITM warning: frequency is near its limits",
    "itm_warning_path_distance_too_big_1": "ITM warning: path distance is near its upper limit",
    "itm_warning_path_distance_too_big_2": "ITM warning: path distance is large; care must be "
    "taken with the result",
    "itm_warning_path_distance_too_small_1": "ITM warning: path distance is near its lower limit",
    "itm_warning_path_distance_too_small_2": "ITM warning: path distance is small; care must be "
    "taken with the result",
    "itm_warning_tx_horizon_angle": "ITM warning: TX horizon angle is large; small angle "
    "approximations could break down",
    "itm_warning_rx_horizon_angle": "ITM warning: RX horizon angle is large; small angle "
    "approximations could break down",
    "itm_warning_tx_horizon_distance_1": "ITM warning: TX horizon distance is less than 1/10 of "
    "the smooth earth horizon distance",
    "itm_warning_rx_horizon_distance_1": "ITM warning: RX horizon distance is less than 1/10 of "
    "the smooth earth horizon distance",
    "itm_warning_tx_horizon_distance_2": "ITM warning: TX horizon distance is greater than 3 "
    "times the smooth earth horizon distance",
    "itm_warning_rx_horizon_distance_2": "ITM warning: RX horizon distance is greater than 3 "
    "times the smooth earth horizon distance",
    "itm_warning_extreme_variabilities": "ITM warning: one of the variabilities is far in the "
    "tail of its distribution",
    "itm_warning_surface_refractivity": "ITM warning: internally computed surface refractivity "
    "is small; care must be taken with the result",
}
_MODES = {1: "line_of_sight", 2: "diffraction", 3: "troposcatter"}
_POLARISATION = {"horizontal": 0, "vertical": 1}
CLIMATES = {
    "equatorial": 1,
    "continental_subtropical": 2,
    "maritime_subtropical": 3,
    "desert": 4,
    "continental_temperate": 5,
    "maritime_temperate_over_land": 6,
    "maritime_temperate_over_sea": 7,
}
_VARIABILITY_MODES = {"single_message": 0, "accidental": 1, "mobile": 2, "broadcast": 3}

# Defaults for keys the scenario leaves out (decision 0021, owner's ruling of
# 2026-11-30: sensible defaults for every ITM key). Each value is cited.
_WIKI = (
    "NTIA propagation-library-wiki models/ITM/python.qmd at 1d9fc65 "
    "(tests/data/ntia_itm/wiki-ITM-python.qmd), the point-to-point TLS example"
)
_P528_GROUND = (
    'ITU-R P.528-5 Annex 2 section 9: "sigma = 0.005 S/m and epsilon_r = 15 (corresponding '
    'to average ground)"'
)
DEFAULTS: dict[str, Default] = {
    "location_percent": Default(50.0, f"{_WIKI}: location = 50, commented 'median'"),
    "situation_percent": Default(50.0, f"{_WIKI}: situation = 50, commented 'median'"),
    "climate": Default("continental_temperate", f"{_WIKI}: Climate.ContinentalTemperate"),
    "surface_refractivity": Default(301.0, f"{_WIKI}: N_0 = 301"),
    "polarisation": Default("horizontal", f"{_WIKI}: Polarization.Horizontal"),
    "ground_permittivity": Default(
        15.0, f"{_WIKI}: epsilon = 15, commented 'average ground'; {_P528_GROUND}"
    ),
    "ground_conductivity": Default(
        0.005, f"{_WIKI}: sigma = 0.005, commented 'average ground'; {_P528_GROUND}"
    ),
    "variability_mode": Default("broadcast", f"{_WIKI}: mdvar = 13 (broadcast + 10)"),
    "eliminate_location_variability": Default(True, f"{_WIKI}: mdvar = 13 (broadcast + 10)"),
    "eliminate_situation_variability": Default(False, f"{_WIKI}: mdvar = 13 (no + 20)"),
}


class _IntermediateValues(ctypes.Structure):
    """``struct IntermediateValues`` from include/itm.h (v1.4), field for field."""

    _fields_ = [
        ("theta_hzn", ctypes.c_double * 2),
        ("d_hzn__meter", ctypes.c_double * 2),
        ("h_e__meter", ctypes.c_double * 2),
        ("N_s", ctypes.c_double),
        ("delta_h__meter", ctypes.c_double),
        ("A_ref__db", ctypes.c_double),
        ("A_fs__db", ctypes.c_double),
        ("d__km", ctypes.c_double),
        ("mode", ctypes.c_int),
    ]


def library_name() -> str:
    return "itm.dll" if sys.platform == "win32" else "libitm.so"


@cache
def _library() -> tuple[ctypes.CDLL, str]:
    path = native_library(library_name(), BUILD)
    lib = ctypes.CDLL(str(path))
    d, i = ctypes.c_double, ctypes.c_int
    lib.ITM_P2P_TLS_Ex.argtypes = [
        d,  # h_tx__meter
        d,  # h_rx__meter
        ctypes.POINTER(d),  # pfl
        i,  # climate
        d,  # N_0
        d,  # f__mhz
        i,  # pol
        d,  # epsilon
        d,  # sigma
        i,  # mdvar
        d,  # time
        d,  # location
        d,  # situation
        ctypes.POINTER(d),  # A__db
        ctypes.POINTER(ctypes.c_long),  # warnings (C long: 32 bits on Windows, 64 on Linux)
        ctypes.POINTER(_IntermediateValues),
    ]
    lib.ITM_P2P_TLS_Ex.restype = i
    return lib, hashlib.sha256(path.read_bytes()).hexdigest()


def library_sha256() -> str:
    """SHA-256 of the loaded library, recorded in the run manifest."""
    return _library()[1]


class ItmCall:
    """The raw outputs of one call to ``ITM_P2P_TLS_Ex``."""

    __slots__ = (
        "a_db",
        "a_fs_db",
        "a_ref_db",
        "d_hzn_m",
        "d_km",
        "delta_h_m",
        "h_e_m",
        "mode",
        "n_s",
        "return_code",
        "theta_hzn_rad",
        "warnings",
    )

    def __init__(self, return_code: int, a_db: float, warnings: int, iv: _IntermediateValues):
        self.return_code = return_code
        ok = return_code in (SUCCESS, SUCCESS_WITH_WARNINGS)
        nan = math.nan
        self.a_db = a_db if ok else nan
        self.a_fs_db = iv.A_fs__db if ok else nan
        self.a_ref_db = iv.A_ref__db if ok else nan
        self.d_km = iv.d__km if ok else nan
        self.delta_h_m = iv.delta_h__meter if ok else nan
        self.n_s = iv.N_s if ok else nan
        self.h_e_m = (iv.h_e__meter[0], iv.h_e__meter[1]) if ok else (nan, nan)
        self.d_hzn_m = (iv.d_hzn__meter[0], iv.d_hzn__meter[1]) if ok else (nan, nan)
        self.theta_hzn_rad = (iv.theta_hzn[0], iv.theta_hzn[1]) if ok else (nan, nan)
        self.mode = _MODES.get(iv.mode) if ok else None
        self.warnings = warnings


def mdvar(variability_mode: str, eliminate_location: bool, eliminate_situation: bool) -> int:
    """ITM's ``mdvar`` code (README: mode, + 10 without location, + 20 without situation)."""
    return (
        _VARIABILITY_MODES[variability_mode]
        + (10 if eliminate_location else 0)
        + (20 if eliminate_situation else 0)
    )


def call_itm_p2p(
    h_tx_m: float,
    h_rx_m: float,
    pfl: list[float] | np.ndarray,
    climate: int,
    n_0: float,
    f_mhz: float,
    pol: int,
    epsilon: float,
    sigma: float,
    mdvar_code: int,
    time: float,
    location: float,
    situation: float,
) -> ItmCall:
    """Call ``ITM_P2P_TLS_Ex`` exactly as the reference implementation defines it."""
    lib, _ = _library()
    values = [float(v) for v in pfl]
    array = (ctypes.c_double * len(values))(*values)
    a_db = ctypes.c_double(math.nan)
    warnings = ctypes.c_long(0)
    iv = _IntermediateValues()
    code = int(
        lib.ITM_P2P_TLS_Ex(
            h_tx_m,
            h_rx_m,
            array,
            climate,
            n_0,
            f_mhz,
            pol,
            epsilon,
            sigma,
            mdvar_code,
            time,
            location,
            situation,
            ctypes.byref(a_db),
            ctypes.byref(warnings),
            ctypes.byref(iv),
        )
    )
    return ItmCall(code, a_db.value, int(warnings.value), iv)


def pfl_from_profile(distance_m: np.ndarray, height_msl_m: np.ndarray) -> list[float]:
    """PFL format (README): [intervals, spacing_m, elevations above sea level in m...].

    The profile must be equally spaced (``Terrain.profile(equal_spacing=True)``);
    a profile with uneven spacing is a programming error and raises ValueError.
    """
    n = distance_m.size
    if n < 2:
        raise ValueError("an ITM profile needs at least two points")
    spacing = float(distance_m[-1]) / (n - 1)
    # Equal spacing to well under a millimetre: geodesic_points spaces the points evenly.
    if not np.allclose(np.diff(distance_m), spacing, rtol=0.0, atol=1e-6):
        raise ValueError("ITM needs an equally spaced profile (PFL format has one spacing)")
    return [float(n - 1), spacing, *(float(h) for h in height_msl_m)]


class Itm:
    """ITM point-to-point as a slow primary plugin (design doc 10.4; decision 0021)."""

    id = MODEL_ID
    standard = STANDARD
    envelope = Envelope(
        source="NTIA ITM v1.4 README: Common Inputs limits (f, h) and distance greater than 1 km",
        frequency_hz=Range(20e6, 20_000e6),
        height_m=Range(0.5, 3000.0),
        distance_m=Range(1000.0, math.inf),
    )
    needs_profile = True
    handles_curvature = True
    equal_spacing = True
    """The PFL format has one spacing, so the profile has no grid-crossing points."""
    kind: Literal["primary", "additive"] = "primary"
    parameters = Parameters(
        required=frozenset({"msl_datum"}),
        optional=frozenset({"time_percent", *DEFAULTS}),
    )
    defaults = DEFAULTS
    allowed_primaries: frozenset[str] = frozenset()
    slow = True

    @property
    def height_reference(self) -> HeightReference:
        return "above_ground"

    @property
    def implementation(self) -> str:
        return f"{IMPLEMENTATION_BASE}; library sha256 {library_sha256()}"

    def evaluate(self, path: PathInputs) -> ModelResult:
        profile = path.profile
        if profile is None:
            raise ValueError(f"{MODEL_ID} needs a profile")
        needed = (
            path.time_percent,
            path.location_percent,
            path.situation_percent,
            path.climate,
            path.surface_refractivity_n_units,
            path.polarisation,
            path.ground_permittivity,
            path.ground_conductivity_s_per_m,
            path.variability_mode,
            path.eliminate_location_variability,
            path.eliminate_situation_variability,
        )
        if any(v is None for v in needed):
            raise ValueError(f"{MODEL_ID}: a selection key was not resolved to a value or default")
        h_tx, h_rx = path.heights_m
        if not profile.complete or math.isnan(h_tx) or math.isnan(h_rx):
            return ModelResult(math.nan, flags=frozenset({"terrain_missing"}))
        assert path.time_percent is not None and path.location_percent is not None
        assert path.situation_percent is not None and path.climate is not None
        assert path.surface_refractivity_n_units is not None and path.polarisation is not None
        assert path.ground_permittivity is not None
        assert path.ground_conductivity_s_per_m is not None
        assert path.variability_mode is not None
        raw = call_itm_p2p(
            h_tx,
            h_rx,
            pfl_from_profile(profile.distance_m, profile.msl_m),
            CLIMATES[path.climate],
            path.surface_refractivity_n_units,
            path.frequency_hz / 1e6,
            _POLARISATION[path.polarisation],
            path.ground_permittivity,
            path.ground_conductivity_s_per_m,
            mdvar(
                path.variability_mode,
                bool(path.eliminate_location_variability),
                bool(path.eliminate_situation_variability),
            ),
            path.time_percent,
            path.location_percent,
            path.situation_percent,
        )
        flags: set[str] = set()
        if raw.return_code not in (SUCCESS, SUCCESS_WITH_WARNINGS):
            flags.add("itm_not_computed")
            flags.add(f"itm_error_{ERRORS.get(raw.return_code, str(raw.return_code))}")
        for bit, name in WARNINGS.items():
            if raw.warnings & bit:
                flags.add(f"itm_warning_{name}")
        return ModelResult(
            loss_db=raw.a_db,
            components_db={
                "model_free_space_loss_db": raw.a_fs_db,
                "itm_reference_attenuation_db": raw.a_ref_db,
            },
            mode=raw.mode,
            flags=frozenset(flags),
            diagnostics={
                "itm_terrain_irregularity_m": raw.delta_h_m,
                "itm_surface_refractivity_n_units": raw.n_s,
                "itm_tx_effective_height_m": raw.h_e_m[0],
                "itm_rx_effective_height_m": raw.h_e_m[1],
                "itm_tx_horizon_distance_m": raw.d_hzn_m[0],
                "itm_rx_horizon_distance_m": raw.d_hzn_m[1],
                "itm_tx_horizon_angle_rad": raw.theta_hzn_rad[0],
                "itm_rx_horizon_angle_rad": raw.theta_hzn_rad[1],
            },
        )


def error_text(code: int) -> str:
    """The name of an ITM return code (ERRORS_AND_WARNINGS.md)."""
    return ERRORS.get(code, f"return code {code}")
