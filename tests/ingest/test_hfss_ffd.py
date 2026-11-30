"""HFSS far-field (.ffd) reader (ISSUE-011, decision 0020).

Oracle: two small synthetic files in tests/data/hfss/, written by hand for
these tests. Their values follow a closed form, so the expected arrays come
from the formula below and never from the reader.

``two_freq.ffd``: theta header ``0 90 3`` (0, 45, 90 deg), phi header
``-90 90 2`` (-90, 90 deg), ``Frequencies 2`` at 1e9 Hz and 2.5e9 Hz. Rows run
with phi fastest, then theta, then frequency (decision 0020). For the row at
frequency index k, theta index i and phi index j, all from zero, column c
(1 to 4) holds

    s_c * (1000 (k + 1) + 100 (i + 1) + 10 (j + 1) + c),   s = (+1, -1, -1, +1)

so, for example, k = 1, i = 2, j = 0 gives 2.311e3, -2.312e3, -2.313e3, 2.314e3.
Block 1 is written as plain integers, block 2 in scientific notation. The
columns are Re E_theta, Im E_theta, Re E_phi, Im E_phi (decision 0020, after
PyAEDT), so

    r_e_theta_v[k, i, j] = V(k, i, j, 1) - 1j V(k, i, j, 2)
    r_e_phi_v[k, i, j]   = -V(k, i, j, 3) + 1j V(k, i, j, 4)

with V the unsigned value. Every column has distinct digits and its own sign,
and the theta and phi counts differ, so a swapped column pair, a swapped real
and imaginary part, or a swapped loop order changes the answer. All values are
integers, exact in binary, so the comparisons are exact.

``no_freq.ffd``: the layout of PyAEDT's T04 sample (scientific notation in the
header, no frequency lines). Theta ``-90 90 3``, phi ``45 45 1``. Row i
(1 to 3) holds i + 0.25, -(i + 0.5), 10 i + 0.75, -10 i: binary-exact.
"""

import hashlib
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from link_lyrebird.antenna import PatternError
from link_lyrebird.ingest.hfss_ffd import FfdFile, read_ffd

DATA = Path(__file__).resolve().parent.parent / "data" / "hfss"
SIGNS = (1, -1, -1, 1)


def closed_form_two_freq() -> tuple[np.ndarray, np.ndarray]:
    """Expected fields of two_freq.ffd from the formula in the module docstring."""
    e_theta = np.empty((2, 3, 2), dtype=complex)
    e_phi = np.empty((2, 3, 2), dtype=complex)
    for k in range(2):
        for i in range(3):
            for j in range(2):
                v = [
                    SIGNS[c - 1] * (1000 * (k + 1) + 100 * (i + 1) + 10 * (j + 1) + c)
                    for c in (1, 2, 3, 4)
                ]
                e_theta[k, i, j] = complex(v[0], v[1])
                e_phi[k, i, j] = complex(v[2], v[3])
    return e_theta, e_phi


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "ffd ünï"
    path.mkdir()
    return path


@pytest.fixture
def two_freq(folder: Path) -> Path:
    path = folder / "two freq.ffd"
    shutil.copyfile(DATA / "two_freq.ffd", path)
    return path


def check_two_freq(ffd: FfdFile) -> None:
    e_theta, e_phi = closed_form_two_freq()
    # Spot check of the formula itself against the docstring example (k=1, i=2, j=0).
    assert e_theta[1, 2, 0] == complex(2311, -2312)
    assert e_phi[1, 2, 0] == complex(-2313, 2314)
    assert ffd.r_e_theta_v.shape == (2, 3, 2)
    assert ffd.r_e_phi_v.shape == (2, 3, 2)
    assert ffd.r_e_theta_v.dtype == np.complex128
    np.testing.assert_array_equal(ffd.r_e_theta_v, e_theta)  # exact: integers
    np.testing.assert_array_equal(ffd.r_e_phi_v, e_phi)
    assert ffd.frequency_hz is not None
    np.testing.assert_array_equal(ffd.frequency_hz, [1.0e9, 2.5e9])
    # Angles: radians(deg); 1e-15 rad covers one rounding in the conversion.
    np.testing.assert_allclose(ffd.theta_rad, [0.0, math.pi / 4, math.pi / 2], rtol=0, atol=1e-15)
    np.testing.assert_allclose(ffd.phi_rad, [-math.pi / 2, math.pi / 2], rtol=0, atol=1e-15)


@pytest.mark.construct
def test_two_frequency_file_matches_closed_form(two_freq: Path) -> None:
    ffd = read_ffd(two_freq)
    check_two_freq(ffd)
    assert ffd.name == str(two_freq)
    assert ffd.sha256 == hashlib.sha256(two_freq.read_bytes()).hexdigest()


@pytest.mark.construct
def test_crlf_and_bom_give_the_same_record(folder: Path, two_freq: Path) -> None:
    text = two_freq.read_text(encoding="utf-8")
    crlf = folder / "crlf.ffd"
    crlf.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    check_two_freq(read_ffd(crlf))
    bom = folder / "bom.ffd"
    bom.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    check_two_freq(read_ffd(bom))


@pytest.mark.construct
def test_trailing_blank_lines_are_allowed(folder: Path, two_freq: Path) -> None:
    path = folder / "trailing.ffd"
    path.write_text(two_freq.read_text(encoding="utf-8") + "\n  \n\n", encoding="utf-8")
    check_two_freq(read_ffd(path))


@pytest.mark.construct
def test_file_without_frequency_lines_has_no_frequency(folder: Path) -> None:
    path = folder / "no freq.ffd"
    shutil.copyfile(DATA / "no_freq.ffd", path)
    ffd = read_ffd(path)
    assert ffd.frequency_hz is None
    assert ffd.r_e_theta_v.shape == (1, 3, 1)
    # Row i (1..3): i + 0.25 - 1j (i + 0.5), and 10 i + 0.75 - 1j 10 i.
    np.testing.assert_array_equal(ffd.r_e_theta_v[0, :, 0], [1.25 - 1.5j, 2.25 - 2.5j, 3.25 - 3.5j])
    np.testing.assert_array_equal(ffd.r_e_phi_v[0, :, 0], [10.75 - 10j, 20.75 - 20j, 30.75 - 30j])
    # theta -90, 0, 90 deg; phi 45 deg (pi/4). 1e-15 rad: one rounding.
    np.testing.assert_allclose(ffd.theta_rad, [-math.pi / 2, 0.0, math.pi / 2], rtol=0, atol=1e-15)
    np.testing.assert_allclose(ffd.phi_rad, [math.pi / 4], rtol=0, atol=1e-15)


@pytest.mark.unit
def test_raw_file_is_not_modified(two_freq: Path) -> None:
    before = two_freq.read_bytes()
    mtime = two_freq.stat().st_mtime_ns
    read_ffd(two_freq)
    assert two_freq.read_bytes() == before
    assert two_freq.stat().st_mtime_ns == mtime


@pytest.mark.unit
def test_record_arrays_are_read_only(two_freq: Path) -> None:
    ffd = read_ffd(two_freq)
    for array in (ffd.theta_rad, ffd.phi_rad, ffd.r_e_theta_v, ffd.r_e_phi_v, ffd.frequency_hz):
        assert array is not None
        with pytest.raises(ValueError):
            array.flat[0] = 0


@pytest.mark.unit
def test_record_rejects_inconsistent_shapes() -> None:
    good = np.zeros((1, 2, 3), dtype=complex)
    theta = np.array([0.0, 1.0])
    phi = np.array([0.0, 1.0, 2.0])
    FfdFile("x", "0" * 64, theta, phi, np.array([1e9]), good, good)
    with pytest.raises(PatternError, match="shape"):
        FfdFile("x", "0" * 64, theta, phi, np.array([1e9]), np.zeros((1, 3, 2), complex), good)
    with pytest.raises(PatternError, match="frequenc"):
        FfdFile("x", "0" * 64, theta, phi, np.array([1e9, 2e9]), good, good)


# ---------------------------------------------------------------------------
# Error cases. Each mutation of a valid file must fail with a message naming
# the file and, where a line is at fault, that line.

TWO = (DATA / "two_freq.ffd").read_text(encoding="utf-8").splitlines()
NOF = (DATA / "no_freq.ffd").read_text(encoding="utf-8").splitlines()


def lines_with(base: list[str], index: int, new: str | None) -> str:
    out = list(base)
    if new is None:
        del out[index]
    else:
        out[index] = new
    return "\n".join(out) + "\n"


def insert(base: list[str], index: int, new: str) -> str:
    out = list(base)
    out.insert(index, new)
    return "\n".join(out) + "\n"


ROW = "1 2 3 4"
ERROR_CASES: list[tuple[str, str, int | None, str]] = [
    # (id, file text, expected line number or None, message fragment)
    ("empty", "", None, "empty"),
    ("blank only", "\n\n", None, "empty"),
    ("theta header 2 tokens", lines_with(TWO, 0, "0 90"), 1, "3 values"),
    ("theta header 4 tokens", lines_with(TWO, 0, "0 90 3 1"), 1, "3 values"),
    ("phi header non-numeric", lines_with(TWO, 1, "-90 abc 2"), 2, "not a number"),
    ("theta start nan", lines_with(TWO, 0, "nan 90 3"), 1, "not a number"),
    ("count not integer", lines_with(TWO, 0, "0 90 3.0"), 1, "integer"),
    ("count scientific", lines_with(TWO, 0, "0 90 3e0"), 1, "integer"),
    ("count zero", lines_with(TWO, 0, "0 90 0"), 1, "at least 1"),
    ("count negative", lines_with(TWO, 0, "0 90 -3"), 1, "integer"),
    ("count 1 range", lines_with(TWO, 1, "-90 90 1"), 2, "start and stop"),
    ("descending", lines_with(TWO, 0, "90 0 3"), 1, "descending"),
    ("equal start stop count 3", lines_with(TWO, 0, "0 0 3"), 1, "descending"),
    ("AzOverEl", insert(TWO, 0, "AzOverEl"), 1, "AzOverEl"),
    ("ElOverAz", insert(TWO, 0, "ElOverAz"), 1, "ElOverAz"),
    ("missing phi header", "0 90 3\n", None, "phi"),
    ("no data", "0 90 3\n-90 90 2\n", None, "no data"),
    ("Frequencies bad", lines_with(TWO, 2, "Frequencies two"), 3, "integer"),
    ("Frequencies zero", lines_with(TWO, 2, "Frequencies 0"), 3, "at least 1"),
    ("Frequencies negative", lines_with(TWO, 2, "Frequencies -2"), 3, "integer"),
    ("Frequencies extra token", lines_with(TWO, 2, "Frequencies 2 3"), 3, "Frequencies"),
    ("fewer blocks", lines_with(TWO, 2, "Frequencies 3"), None, "3 frequency blocks"),
    ("more blocks", lines_with(TWO, 2, "Frequencies 1"), 11, "more frequency blocks"),
    ("Frequency non-numeric", lines_with(TWO, 3, "Frequency 1GHz"), 4, "not a number"),
    ("Frequency inf", lines_with(TWO, 3, "Frequency inf"), 4, "not a number"),
    ("Frequency zero", lines_with(TWO, 3, "Frequency 0"), 4, "positive"),
    ("Frequency negative", lines_with(TWO, 3, "Frequency -1e9"), 4, "positive"),
    ("Frequency missing value", lines_with(TWO, 3, "Frequency"), 4, "Frequency"),
    ("duplicate frequency", lines_with(TWO, 10, "Frequency 1.0e9"), 11, "duplicate"),
    ("block without Frequency line", lines_with(TWO, 3, ROW), 4, "Frequency"),
    ("row 3 tokens", lines_with(TWO, 4, "1 2 3"), 5, "4 values"),
    ("row 5 tokens", lines_with(TWO, 5, "1 2 3 4 5"), 6, "4 values"),
    ("row word", lines_with(TWO, 6, "1 abc 3 4"), 7, "not a number"),
    ("row underscore", lines_with(TWO, 6, "1 1_0 3 4"), 7, "not a number"),
    ("row hex", lines_with(TWO, 6, "1 0x1 3 4"), 7, "not a number"),
    ("row nan", lines_with(TWO, 7, "1 2 nan 4"), 8, "not a number"),
    ("row inf", lines_with(TWO, 7, "1 2 3 -inf"), 8, "not a number"),
    ("row overflow", lines_with(TWO, 7, "1 2 3 1e999"), 8, "not finite"),
    ("short block", lines_with(TWO, 9, None), 10, "rows"),
    ("short last block", lines_with(TWO, 16, None), None, "rows"),
    ("extra row in block", insert(TWO, 10, ROW), 11, "rows"),
    ("extra row at end", insert(TWO, 17, ROW), 18, "after the last"),
    ("trailing text", insert(TWO, 17, "end"), 18, "after the last"),
    ("blank line in data", insert(TWO, 6, ""), 7, "blank"),
    ("no-frequency extra row", insert(NOF, 5, ROW), 6, "after the last"),
    ("no-frequency short", lines_with(NOF, 4, None), None, "rows"),
    ("no-frequency then Frequency", insert(NOF, 5, "Frequency 1e9"), 6, "after the last"),
    ("Frequency line before data", insert(NOF, 2, "Frequency 1e9"), 3, "Frequencies"),
]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "line", "fragment"),
    [pytest.param(t, n, f, id=i) for i, t, n, f in ERROR_CASES],
)
def test_malformed_files_fail_naming_file_and_line(
    folder: Path, text: str, line: int | None, fragment: str
) -> None:
    path = folder / "bad.ffd"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(PatternError) as caught:
        read_ffd(path)
    message = str(caught.value)
    assert message.startswith(f"{path}: "), message
    if line is not None:
        assert message.startswith(f"{path}: line {line}: "), message
    assert fragment in message, message


@pytest.mark.unit
def test_not_utf8_fails(folder: Path, two_freq: Path) -> None:
    path = folder / "latin1.ffd"
    path.write_bytes(two_freq.read_bytes() + b"\xff\n")
    with pytest.raises(PatternError, match="not UTF-8") as caught:
        read_ffd(path)
    assert str(caught.value).startswith(f"{path}: ")


@pytest.mark.unit
def test_missing_file_fails(folder: Path) -> None:
    path = folder / "absent.ffd"
    with pytest.raises(PatternError, match="cannot read") as caught:
        read_ffd(path)
    assert str(path) in str(caught.value)
