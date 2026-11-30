"""HFSS .ffd reader on real HFSS exports (reference; ISSUE-011, decision 0020).

Samples: ansys/pyaedt (MIT), commit 506de9bd1144937b0287073b432d6377ed2119ba,
kept in ``reference_data/hfss/pyaedt-506de9bd/`` (never committed; source,
paths and SHA-256 in docs/reference-data.md). The tests skip when the files
are absent and fail under ``--require-reference``.

Expected values come from the files' own header text (read by eye and quoted
here) and from two physical identities derived below, never from the reader:

1. **Pole.** At theta = 0 every phi names the same direction (+z), so the
   Cartesian field (Ex, Ey) must not depend on phi. With
   theta_hat = (cos t cos p, cos t sin p, -sin t) and phi_hat = (-sin p, cos p, 0),
   at t = 0: Ex = E_theta cos p - E_phi sin p, Ey = E_theta sin p + E_phi cos p.
   A swapped loop order or a mis-paired column breaks this.
2. **Negative theta.** r_hat(-t, p) = r_hat(t, p + pi): the same direction.
   theta_hat(-t, p) = (cos t cos p, cos t sin p, +sin t) = -theta_hat(t, p + pi),
   and phi_hat(p + pi) = -phi_hat(p). So the same field vector gives
   E_theta(-t, p) = -E_theta(t, p + pi) and E_phi(-t, p) = -E_phi(t, p + pi).
   For T04 (phi = 0 only) the special case t = 180 deg: r_hat(-pi, 0) =
   r_hat(pi, 0) = -z, theta_hat(+-pi, 0) = (-1, 0, 0), phi_hat = (0, 1, 0), so
   the rows at theta -180 and +180 must be equal.

Neither identity can tell (E_theta, E_phi) from (-E_phi, E_theta), nor detect
a conjugation of both components: that needs the owner's dipole export.

Tolerance for both identities: 1e-12 of the block's largest |E|. The files
print 16 significant digits (relative rounding about 5e-17); the cos and sin
products and one subtraction add a few units in the last place. 1e-12 sits far
above that and far below the order-one failure a wrong layout gives.
"""

import hashlib
from functools import cache
from pathlib import Path

import numpy as np
import pytest

from link_lyrebird.ingest.hfss_ffd import FfdFile, read_ffd

SOURCE = (
    "ansys/pyaedt (MIT) commit 506de9bd1144937b0287073b432d6377ed2119ba; see "
    "docs/reference-data.md for the path of each file in that repository"
)
FOLDER = "hfss/pyaedt-506de9bd/"
SHA256 = {
    "T04_test.ffd": "82de5de2931846b4fbc812134016ca4543525e5bacdc5714905deaac46d960d7",
    "T46_eep_element_1_1.ffd": "a01dc9d8e92df8fed25241c107f6b7ca447e828d09852669cdc21c47ebbf9ce5",
    "T46_metadata_exportfield_0.ffd": (
        "b16a51a7df081b33dd3bd23992d6e303025cc0e22d3764d1cd95de374c28d8e1"
    ),
    "T46_pyaedt_exportfield_0.ffd": (
        "5e087bdb538b18ba54a15237e6f22f5fbbe22fafd473bd95f2f7956a547e080e"
    ),
}
# From each file's header text: (theta start, stop, count), (phi ...), frequencies in Hz.
HEADERS: dict[
    str, tuple[tuple[float, float, int], tuple[float, float, int], list[float] | None]
] = {
    "T04_test.ffd": ((-180.0, 180.0, 181), (0.0, 0.0, 1), None),
    "T46_eep_element_1_1.ffd": ((-180.0, 180.0, 181), (-180.0, 180.0, 181), [3.1e10]),
    "T46_metadata_exportfield_0.ffd": (
        (0.0, 180.0, 91),
        (-180.0, 180.0, 181),
        [2.1e10, 2.35e10, 2.6e10, 2.85e10, 3.1e10],
    ),
    "T46_pyaedt_exportfield_0.ffd": (
        (-180.0, 180.0, 181),
        (-180.0, 180.0, 181),
        [3.0e10, 3.1e10, 3.2e10],
    ),
}
T46 = [name for name in HEADERS if name.startswith("T46")]
FULL_THETA = ["T46_eep_element_1_1.ffd", "T46_pyaedt_exportfield_0.ffd"]
RELATIVE = 1e-12  # see the module docstring


@cache
def _read(path: Path) -> FfdFile:
    return read_ffd(path)


def sample(reference_data: object, name: str) -> FfdFile:
    path = reference_data.path(FOLDER + name, SOURCE)  # type: ignore[attr-defined]
    return _read(path)


@pytest.mark.reference
@pytest.mark.parametrize("name", list(HEADERS))
def test_sample_hash_and_layout_match_header(reference_data: object, name: str) -> None:
    path = reference_data.path(FOLDER + name, SOURCE)  # type: ignore[attr-defined]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == SHA256[name], f"{path} is not the recorded copy"
    ffd = _read(path)
    assert ffd.sha256 == digest
    theta, phi, frequencies = HEADERS[name]
    k = 1 if frequencies is None else len(frequencies)
    assert ffd.r_e_theta_v.shape == (k, theta[2], phi[2])
    assert ffd.r_e_phi_v.shape == (k, theta[2], phi[2])
    # Axes: start, stop and count from the header, in radians. 1e-13 rad: a few
    # roundings in linspace and the degree conversion.
    np.testing.assert_allclose(ffd.theta_rad, np.radians(np.linspace(*theta)), rtol=0, atol=1e-13)
    np.testing.assert_allclose(ffd.phi_rad, np.radians(np.linspace(*phi)), rtol=0, atol=1e-13)
    if frequencies is None:
        assert ffd.frequency_hz is None
    else:
        assert ffd.frequency_hz is not None
        np.testing.assert_array_equal(ffd.frequency_hz, frequencies)  # exact decimal text


@pytest.mark.reference
def test_first_row_matches_file_text(reference_data: object) -> None:
    ffd = sample(reference_data, "T46_pyaedt_exportfield_0.ffd")
    # Line 5 of the file, copied from its text:
    # 1.754727675302481e-01 -1.077161683791481e+00 1.043659024513880e-01 7.800723694410501e-01
    assert ffd.r_e_theta_v[0, 0, 0] == complex(1.754727675302481e-01, -1.077161683791481e00)
    assert ffd.r_e_phi_v[0, 0, 0] == complex(1.043659024513880e-01, 7.800723694410501e-01)


@pytest.mark.reference
@pytest.mark.parametrize("name", T46)
def test_field_at_theta_zero_is_one_vector(reference_data: object, name: str) -> None:
    ffd = sample(reference_data, name)
    (i,) = np.flatnonzero(ffd.theta_rad == 0.0)
    p = ffd.phi_rad
    for k in range(ffd.r_e_theta_v.shape[0]):
        e_t, e_p = ffd.r_e_theta_v[k, i], ffd.r_e_phi_v[k, i]
        ex = e_t * np.cos(p) - e_p * np.sin(p)
        ey = e_t * np.sin(p) + e_p * np.cos(p)
        scale = max(np.abs(ffd.r_e_theta_v[k]).max(), np.abs(ffd.r_e_phi_v[k]).max())
        assert np.abs(ex - ex[0]).max() <= RELATIVE * scale, (name, k)
        assert np.abs(ey - ey[0]).max() <= RELATIVE * scale, (name, k)
        assert np.abs(ex[0]) + np.abs(ey[0]) > 1e-3 * scale, "trivial pole: check is empty"


@pytest.mark.reference
@pytest.mark.parametrize("name", FULL_THETA)
def test_negative_theta_is_the_opposite_half_with_both_signs_flipped(
    reference_data: object, name: str
) -> None:
    ffd = sample(reference_data, name)
    # Both axes are -180..180 in 2 deg steps (header), so -theta is index m-1-i
    # and phi + 180 deg is index j + 90 (or j - 90 past +180).
    m, n = ffd.theta_rad.size, ffd.phi_rad.size
    assert (m, n) == (181, 181)
    mirror = m - 1 - np.arange(m)
    shift = np.array([j + 90 if j + 90 < n else j - 90 for j in range(n)])
    for k in range(ffd.r_e_theta_v.shape[0]):
        for field in (ffd.r_e_theta_v[k], ffd.r_e_phi_v[k]):
            # field[mirror[i], j] = E(-t_i, p_j); field[i, shift[j]] = E(t_i, p_j + 180)
            residual = field[mirror, :] + field[:, shift]
            scale = np.abs(field).max()
            assert np.abs(residual).max() <= RELATIVE * scale, (name, k)


@pytest.mark.reference
def test_t04_rows_at_theta_minus_and_plus_180_are_equal(reference_data: object) -> None:
    ffd = sample(reference_data, "T04_test.ffd")
    scale = max(np.abs(ffd.r_e_theta_v).max(), np.abs(ffd.r_e_phi_v).max())
    assert abs(ffd.r_e_theta_v[0, 0, 0] - ffd.r_e_theta_v[0, -1, 0]) <= RELATIVE * scale
    assert abs(ffd.r_e_phi_v[0, 0, 0] - ffd.r_e_phi_v[0, -1, 0]) <= RELATIVE * scale
