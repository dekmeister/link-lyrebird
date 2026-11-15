"""Provenance of the vendored NTIA P.528 source (Stage 7; decision 0014).

Oracles: the NTIA v5.1 release source archive and the integral software in
the ITU-R P.528-5 supplement, both user-supplied in reference_data/; and
P.528-5 Tables 4 and 5 (Nakagami-Rice) for the corrected interpolation.
"""

from __future__ import annotations

import ctypes
import re
import zipfile
from pathlib import Path

import pytest
from p528_tables import ZIP_NAME, ZIP_SOURCE

from link_lyrebird.propagation.p528 import _library

ROOT = Path(__file__).resolve().parents[2]
VENDORED = ROOT / "third_party" / "ntia-p528"
NTIA_ZIP = "ntia/p528-5.1.zip"
NTIA_SOURCE = (
    "NTIA/ITS p528 release v5.1, 'Source code (zip)', https://github.com/NTIA/p528/releases"
)
FIXED_FILE = "src/p528/NakagamiRice.cpp"


def _function_body(data: bytes) -> list[str]:
    """The code of NakagamiRice(), from its signature on, ignoring white space.

    The ITU copy differs from NTIA's only in its comment banners above the
    function, so the comparison starts at the signature.
    """
    text = data.decode("utf-8-sig", "replace")
    text = text[text.index("double NakagamiRice(") :]
    return [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]


@pytest.mark.reference
def test_vendored_source_is_the_v5_1_release_with_one_line_changed(reference_data: object) -> None:
    archive = zipfile.ZipFile(reference_data.path(NTIA_ZIP, NTIA_SOURCE))  # type: ignore[attr-defined]
    compared = 0
    for name in archive.namelist():
        rel = name.partition("/")[2]
        if name.endswith("/") or not (VENDORED / rel).is_file():
            continue
        ours, theirs = (VENDORED / rel).read_bytes(), archive.read(name)
        compared += 1
        if rel != FIXED_FILE:
            assert ours == theirs, rel
            continue
        a, b = ours.decode().splitlines(), theirs.decode().splitlines()
        changed = [(x, y) for x, y in zip(a, b, strict=True) if x != y]
        assert len(changed) == 1
        assert changed[0][1].strip().endswith("data::NakagamiRiceCurves[d_K - 1][d_p] - 1, K);")
        assert changed[0][0].strip().endswith("data::NakagamiRiceCurves[d_K - 1][d_p - 1], K);")
    assert compared == 38


@pytest.mark.reference
def test_corrected_file_matches_the_itu_integral_software(reference_data: object) -> None:
    archive = zipfile.ZipFile(reference_data.path(ZIP_NAME, ZIP_SOURCE))  # type: ignore[attr-defined]
    itu = archive.read(f"Source Code/{FIXED_FILE}")
    assert _function_body((VENDORED / FIXED_FILE).read_bytes()) == _function_body(itu)


def _nakagami_rice(k: float, p: float) -> float:
    lib, _ = _library()
    lib.NakagamiRice.argtypes = [ctypes.c_double, ctypes.c_double]
    lib.NakagamiRice.restype = ctypes.c_double
    return float(lib.NakagamiRice(k, p))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("k", "p", "expected"),
    [
        # P.528-5 Step 15-1: linear interpolation in K, then in p, of Tables 4 and 5.
        # K = -11 lies midway between rows -12 and -10.
        # Table 5, p = 92.5 between 90 and 95:
        #   K=-12: 2.1808, 2.9119; K=-10: 2.7975, 3.7820
        #   at K=-11: 2.48915 (p 90), 3.34695 (p 95); at p 92.5: 2.91805.
        #   The uncorrected line would give 2.850825.
        (-11.0, 92.5, 2.91805),
        # Table 4, p = 7.5 between 5 and 10:
        #   K=-12: -2.1831, -1.7455; K=-10: -2.6407, -2.1218
        #   at K=-11: -2.4119 (p 5), -1.93365 (p 10); at p 7.5: -2.172775.
        (-11.0, 7.5, -2.172775),
        # On a table point the corrected term has no weight: Table 5, K=-10, p=90.
        (-10.0, 90.0, 2.7975),
    ],
)
def test_nakagami_rice_interpolates_the_published_tables(
    k: float, p: float, expected: float
) -> None:
    # Tolerance 1e-9: four-digit table values combined by two linear interpolations.
    assert _nakagami_rice(k, p) == pytest.approx(expected, abs=1e-9)
