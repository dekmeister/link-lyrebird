"""ITU-R P.528-5 through the NTIA reference implementation (decision 0014).

Recommendation ITU-R P.528-5 (09/2021), "A propagation prediction method
for aeronautical mobile and radionavigation services using the VHF, UHF and
SHF bands". Annex 2 gives the step-by-step method; the Recommendation
(recommends 1) says its integral software should be used. link-lyrebird calls the
NTIA/ITS reference implementation, release v5.1, vendored in
``third_party/ntia-p528`` with one correction that makes it match the
integral software (``third_party/ntia-p528/MODIFICATIONS.md``). It is built
by ``tools/build_p528.py`` and called through ctypes.

Inputs (P.528-5 Annex 2 section 1; NTIA README):

- ``d__km``: great-circle distance between the terminals, km. link-lyrebird passes
  the WGS 84 geodesic distance between the antennas' ground points (design
  doc 4.1), converted to km.
- ``h_1__meter`` <= ``h_2__meter``: terminal heights above mean sea level,
  m, low terminal first. link-lyrebird converts each antenna's ellipsoidal height
  with the geoid grid named by the selection's ``msl_datum``.
- ``f__mhz``: frequency, MHz. ``T_pol``: 0 horizontal, 1 vertical (the
  selection's required ``polarisation``). ``p``: time percentage.

Envelope (P.528-5 Annex 2 section 1): 100 MHz <= f <= 30 GHz;
1.5 m <= h <= 20 000 m; 1 <= p <= 99; d >= 0. The NTIA code computes
heights from 20 km to 80 km with a warning ("results should be treated as
informative"); link-lyrebird flags them out of envelope. Outside what the code
accepts (below 1.5 m, above 80 km, f or p out of range, or coincident
terminals) the result is NaN with the flag, never a clamped value.

Outputs: ``A__db`` (basic transmission loss, eq. 26 or 37), ``A_fs__db``
(the model's own free-space loss along the ray, eq. 25 or 36), ``A_a__db``
(median atmospheric absorption, eq. 23), the propagation mode and warning
flags. The model handles Earth curvature and refraction itself (ray tracing
through the P.835 reference atmosphere, section 5), so it takes no profile.
"""

from __future__ import annotations

import ctypes
import hashlib
import math
import sys
from functools import cache
from typing import Literal

from link_lyrebird.propagation.model import (
    Envelope,
    ModelResult,
    Parameters,
    PathInputs,
    Range,
)
from link_lyrebird.resources import native_library

MODEL_ID = "itu_p528"
STANDARD = "ITU-R P.528-5 (09/2021), Annex 2"
IMPLEMENTATION_BASE = (
    "NTIA/ITS P.528 reference implementation, release v5.1, with one correction "
    "(third_party/ntia-p528/MODIFICATIONS.md), called through ctypes"
)

# Return codes and warning flags, from include/p528.h (NTIA v5.1).
SUCCESS = 0
SUCCESS_WITH_WARNINGS = 11
_ERRORS = {
    1: "path distance must be >= 0 km",
    2: "low terminal height must be >= 1.5 m (and <= 80 km)",
    3: "high terminal height must be >= 1.5 m (and <= 80 km)",
    4: "low terminal must not be above the high terminal",
    5: "frequency must be >= 100 MHz",
    6: "frequency must be <= 30 000 MHz",
    7: "time percentage must be >= 1",
    8: "time percentage must be <= 99",
    9: "polarisation must be horizontal or vertical",
    10: "the terminals are at the same point",
}
WARNING_DFRAC_TROPO_REGION = 0x01
WARNING_HEIGHT_LIMIT_H_1 = 0x02
WARNING_HEIGHT_LIMIT_H_2 = 0x04
_MODES = {1: "line_of_sight", 2: "diffraction", 3: "troposcatter"}
_POLARISATION = {"horizontal": 0, "vertical": 1}


class _Result(ctypes.Structure):
    """``struct Result`` from include/p528.h, field for field."""

    _fields_ = [
        ("propagation_mode", ctypes.c_int),
        ("warnings", ctypes.c_int),
        ("d__km", ctypes.c_double),
        ("A__db", ctypes.c_double),
        ("A_fs__db", ctypes.c_double),
        ("A_a__db", ctypes.c_double),
        ("theta_h1__rad", ctypes.c_double),
    ]


def library_name() -> str:
    return "p528.dll" if sys.platform == "win32" else "libp528.so"


@cache
def _library() -> tuple[ctypes.CDLL, str]:
    path = native_library(library_name())
    lib = ctypes.CDLL(str(path))
    lib.P528.argtypes = [
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_int,
        ctypes.c_double,
        ctypes.POINTER(_Result),
    ]
    lib.P528.restype = ctypes.c_int
    return lib, hashlib.sha256(path.read_bytes()).hexdigest()


def library_sha256() -> str:
    """SHA-256 of the loaded library, recorded in the run manifest."""
    return _library()[1]


class P528Call:
    """The raw outputs of one call to the reference implementation."""

    __slots__ = ("a_a_db", "a_db", "a_fs_db", "d_km", "mode", "return_code", "warnings")

    def __init__(self, return_code: int, result: _Result) -> None:
        self.return_code = return_code
        ok = return_code in (SUCCESS, SUCCESS_WITH_WARNINGS)
        self.a_db = result.A__db if ok else math.nan
        self.a_fs_db = result.A_fs__db if ok else math.nan
        self.a_a_db = result.A_a__db if ok else math.nan
        self.d_km = result.d__km if ok else math.nan
        self.mode = _MODES.get(result.propagation_mode) if ok else None
        self.warnings = result.warnings if ok else 0


def call_p528(
    d_km: float, h_1_m: float, h_2_m: float, f_mhz: float, t_pol: int, p: float
) -> P528Call:
    """Call ``P528`` exactly as the reference implementation defines it."""
    lib, _ = _library()
    result = _Result()
    code = int(lib.P528(d_km, h_1_m, h_2_m, f_mhz, t_pol, p, ctypes.byref(result)))
    return P528Call(code, result)


class P528:
    """ITU-R P.528-5 as a slow primary plugin (design doc 10.3; decision 0011)."""

    id = MODEL_ID
    standard = STANDARD
    envelope = Envelope(
        source="ITU-R P.528-5 Annex 2 section 1",
        frequency_hz=Range(100e6, 30_000e6),
        height_m=Range(1.5, 20_000.0),
        distance_m=Range(0.0, math.inf),
        time_percent=Range(1.0, 99.0),
    )
    needs_profile = False
    handles_curvature = True
    kind: Literal["primary", "additive"] = "primary"
    # time_percent defaults to the median (design doc 6.3: "median by default").
    parameters = Parameters(
        required=frozenset({"polarisation", "msl_datum"}), optional=frozenset({"time_percent"})
    )
    height_reference: Literal["ellipsoidal", "msl"] = "msl"
    allowed_primaries: frozenset[str] = frozenset()
    slow = True

    @property
    def implementation(self) -> str:
        return f"{IMPLEMENTATION_BASE}; library sha256 {library_sha256()}"

    def evaluate(self, path: PathInputs) -> ModelResult:
        if path.time_percent is None or path.polarisation is None:
            raise ValueError("itu_p528 needs time_percent and polarisation")
        h_low, h_high = sorted(path.heights_m)
        if any(math.isnan(v) for v in (h_low, h_high, path.distance_m)):
            return ModelResult(math.nan, flags=frozenset({"p528_missing_input"}))
        raw = call_p528(
            path.distance_m / 1000.0,
            h_low,
            h_high,
            path.frequency_hz / 1e6,
            _POLARISATION[path.polarisation],
            path.time_percent,
        )
        flags: set[str] = set()
        if raw.return_code not in (SUCCESS, SUCCESS_WITH_WARNINGS):
            flags.add("p528_not_computed")
        if raw.warnings & WARNING_DFRAC_TROPO_REGION:
            flags.add("p528_warning_diffraction_troposcatter")
        if raw.warnings & (WARNING_HEIGHT_LIMIT_H_1 | WARNING_HEIGHT_LIMIT_H_2):
            flags.add("p528_warning_height_limit")
        return ModelResult(
            loss_db=raw.a_db,
            components_db={
                "model_free_space_loss_db": raw.a_fs_db,
                "atmospheric_absorption_db": raw.a_a_db,
            },
            mode=raw.mode,
            flags=frozenset(flags),
        )


def error_text(code: int) -> str:
    """What a P.528 return code means (include/p528.h, ERRORS_AND_WARNINGS.md)."""
    return _ERRORS.get(code, f"return code {code}")
