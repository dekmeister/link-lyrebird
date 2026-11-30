"""HFSS far-field (.ffd) files: a strict reader into a typed record (ISSUE-011, decision 0020).

This module only reads the file. It does not convert fields to gain, map
HFSS angles onto the antenna frame of design doc 5.1, interpolate, or form
polarisation; those belong to the pattern adapter that will use this record
(ISSUE-011). The companion XML, JSON and ``eep.txt`` files are not read.

Format, and where each part comes from (decision 0020 gives the detail):

- Ansys HFSS 2024 R2 help, "Export Element Pattern": "the first two lines are
  the theta, phi angle definitions (i.e. start, end angle and # of angles)",
  followed in its example by ``Frequencies 1`` and ``Frequency <value>``; "Each
  data line contains the eTheta and ePhi in complex #". Files whose first line
  is ``AzOverEl`` or ``ElOverAz`` use other angles; there is no sample of
  either, so they are rejected.
- Angles are taken as degrees and frequencies as hertz: the page's examples
  (``0 180 91``, ``5.000000000000000e+09``) and PyAEDT's reader (``deg2rad``
  on the axes, frequency treated as Hz) agree; the page does not state units.
- Column order Re E_theta, Im E_theta, Re E_phi, Im E_phi: PyAEDT's reader,
  ``__init_ffd`` in ``src/ansys/aedt/core/visualization/advanced/
  farfield_visualization.py`` (ansys/pyaedt commit 506de9bd, MIT). This is
  Ansys's implementation, not a written specification. Only its behaviour is
  followed; no code is reused.
- Loop order: phi varies fastest, then theta, then frequency. The help page
  says "The second angle is always the outer loop, same as for theta phi",
  which read literally makes phi the outer loop; the sample files contradict
  that. In three PyAEDT samples, with phi fastest, the field at theta = 0 is
  an exact rotation with phi (one direction, one field) and
  E(-theta, phi) = -E(theta, phi + 180 deg) holds to round-off; with theta
  fastest both fail at order one. PyAEDT also reshapes to (n_theta, n_phi).
- Field unit: ``r E`` in volts, peak amplitude. No written source states this.
  It is inferred from PyAEDT's ``combine_farfield``, which computes gain as
  2 pi |rE|^2 / (377 P) (radiation intensity |rE|^2 / (2 eta) for peak
  phasors), and from a local integration of |rE|^2 / (2 eta) over the sphere,
  which matched the recorded radiated power of two sample sets to within
  0.04 to 0.22 dB. ISSUE-011 asks for a dipole export to confirm it.

Validation is strict: every malformed header, wrong token count, non-numeric
or non-finite value, short or long block, frequency count mismatch, duplicate
frequency or unsupported variant is a :class:`PatternError` naming the file
and line. Nothing is padded, truncated or defaulted. A file with no frequency
lines (PyAEDT's T04 sample) is read with ``frequency_hz = None``: the
frequency is unknown, and no value is invented.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt

from link_lyrebird.antenna.pattern import FloatArray, PatternError
from link_lyrebird.ingest.trajectory import IngestError, read_raw

ComplexArray = npt.NDArray[np.complex128]

# A decimal number as HFSS writes it: optional sign, digits with an optional
# fraction, optional exponent. Python's float() alone would also accept
# "nan", "inf", "1_0" and surrounding text, none of which a field file holds.
_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_COUNT = re.compile(r"\d+")
_VARIANTS = ("AzOverEl", "ElOverAz")
_FREQUENCIES = "Frequencies"
_FREQUENCY = "Frequency"
_COLUMNS = 4


@dataclass(frozen=True)
class FfdFile:
    """The content of one .ffd file, as stored: no folding, no reordering.

    - ``name``: the file path as given; ``sha256``: hash of the bytes read.
    - ``theta_rad`` (M,), ``phi_rad`` (N,): the header's angle samples,
      ``linspace(start, stop, count)`` in degrees converted to radians. They
      are HFSS's angles, not yet mapped to the antenna frame: theta may be
      negative and a duplicated endpoint (-180 and 180) is kept.
    - ``frequency_hz`` (K,): one per block in file order, or ``None`` when the
      file has no frequency lines (then K = 1 and the frequency is unknown).
    - ``r_e_theta_v``, ``r_e_phi_v`` (K, M, N), indexed [frequency, theta,
      phi]: complex far-field components r E_theta and r E_phi in volts, peak
      phasors. The unit and the peak convention are inferred, not documented
      (module docstring, decision 0020).
    """

    name: str
    sha256: str
    theta_rad: FloatArray
    phi_rad: FloatArray
    frequency_hz: FloatArray | None
    r_e_theta_v: ComplexArray
    r_e_phi_v: ComplexArray

    def __post_init__(self) -> None:
        m, n = self.theta_rad.shape[0], self.phi_rad.shape[0]
        if self.theta_rad.ndim != 1 or self.phi_rad.ndim != 1 or m < 1 or n < 1:
            raise PatternError(f"{self.name}: angle axes must be non-empty 1-D arrays")
        k = 1 if self.frequency_hz is None else self.frequency_hz.shape[0]
        if self.frequency_hz is not None and (self.frequency_hz.ndim != 1 or k < 1):
            raise PatternError(f"{self.name}: frequencies must be a non-empty 1-D array")
        for label, field in (("r_e_theta_v", self.r_e_theta_v), ("r_e_phi_v", self.r_e_phi_v)):
            if field.shape != (k, m, n):
                raise PatternError(
                    f"{self.name}: {label} has shape {field.shape}, expected {(k, m, n)} "
                    "(frequencies, theta, phi)"
                )
        arrays: list[npt.NDArray[np.generic]] = [
            self.theta_rad,
            self.phi_rad,
            self.r_e_theta_v,
            self.r_e_phi_v,
        ]
        if self.frequency_hz is not None:
            arrays.append(self.frequency_hz)
        for array in arrays:
            if not np.all(np.isfinite(array)):
                raise PatternError(f"{self.name}: values must be finite")
            array.setflags(write=False)


def _fail(path: Path, message: str, line: int | None = None) -> PatternError:
    where = f"{path}: line {line}: " if line is not None else f"{path}: "
    return PatternError(where + message)


def _number(token: str, what: str, path: Path, line: int) -> float:
    if not _NUMBER.fullmatch(token):
        raise _fail(path, f"{what}: not a number: {token!r}", line)
    value = float(token)
    if not math.isfinite(value):
        raise _fail(path, f"{what}: not finite: {token!r}", line)
    return value


def _count(token: str, what: str, path: Path, line: int) -> int:
    if not _COUNT.fullmatch(token):
        raise _fail(
            path, f"{what} must be a whole number written as an integer, got {token!r}", line
        )
    value = int(token)
    if value < 1:
        raise _fail(path, f"{what} must be at least 1, got {value}", line)
    return value


def _axis(text: str, what: str, path: Path, line: int) -> FloatArray:
    """One angle header line, ``start stop count`` in degrees, to radians."""
    tokens = text.split()
    if len(tokens) != 3:
        raise _fail(
            path,
            f"the {what} header must hold 3 values (start, stop, count), got {len(tokens)}",
            line,
        )
    start = _number(tokens[0], f"{what} start", path, line)
    stop = _number(tokens[1], f"{what} stop", path, line)
    count = _count(tokens[2], f"{what} count", path, line)
    if count == 1 and start != stop:
        raise _fail(path, f"{what}: start and stop must be equal when the count is 1", line)
    if count > 1 and not start < stop:
        raise _fail(
            path,
            f"{what}: start must be below stop when the count is above 1 "
            "(a descending or zero-width range is not supported)",
            line,
        )
    result: FloatArray = np.radians(np.linspace(start, stop, count))
    return result


def _block(
    lines: list[str], begin: int, rows: int, path: Path, label: str
) -> tuple[ComplexArray, ComplexArray]:
    """Parse ``rows`` data rows from ``lines[begin:]`` (0-based); returns flat fields."""
    values = np.empty((rows, _COLUMNS))
    for r in range(rows):
        index = begin + r
        if index >= len(lines):
            raise _fail(path, f"{label}: expected {rows} rows, the file ends after {r}")
        line = index + 1
        tokens = lines[index].split()
        if not tokens:
            raise _fail(path, f"{label}: blank line inside the data (row {r + 1} of {rows})", line)
        if tokens[0] in (_FREQUENCY, _FREQUENCIES):
            raise _fail(path, f"{label}: expected {rows} rows, found {r} before this line", line)
        if len(tokens) != _COLUMNS:
            raise _fail(path, f"{len(tokens)} fields in a data row, expected 4 values", line)
        for c, token in enumerate(tokens):
            values[r, c] = _number(token, f"column {c + 1}", path, line)
    return values[:, 0] + 1j * values[:, 1], values[:, 2] + 1j * values[:, 3]


def read_ffd(path: Path) -> FfdFile:
    """Read an HFSS .ffd file (theta-phi layout) into an :class:`FfdFile`.

    The file is opened read-only, read once and hashed (``read_raw``). Errors
    are :class:`PatternError` with the file and, where one is at fault, the
    1-based line number.
    """
    try:
        data, source = read_raw(path)
    except IngestError as exc:
        raise PatternError(str(exc)) from None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _fail(path, f"not UTF-8 text (byte {exc.start})") from None
    lines = text.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        raise _fail(path, "the file is empty")
    first = lines[0].strip()
    if first in _VARIANTS:
        raise _fail(
            path,
            f"{first} far-field files are not supported: only the theta-phi layout is read "
            "(no sample of this variant; ISSUE-011)",
            1,
        )
    theta = _axis(lines[0], "theta", path, 1)
    if len(lines) < 2:
        raise _fail(path, "the phi header (line 2) is missing")
    phi = _axis(lines[1], "phi", path, 2)
    if len(lines) < 3:
        raise _fail(path, "no data after the angle headers")
    m, n = theta.size, phi.size
    rows = m * n

    third = lines[2].split()
    frequencies: list[float] | None
    blocks: list[tuple[ComplexArray, ComplexArray]] = []
    if third and third[0] == _FREQUENCIES:
        if len(third) != 2:
            raise _fail(path, "expected 'Frequencies <count>'", 3)
        expected = _count(third[1], "the Frequencies count", path, 3)
        frequencies = []
        index = 3
        for b in range(expected):
            label = f"frequency block {b + 1} of {expected}"
            if index >= len(lines):
                raise _fail(
                    path,
                    f"the header announces {expected} frequency blocks, the file holds {b}",
                )
            line = index + 1
            tokens = lines[index].split()
            if not tokens or tokens[0] != _FREQUENCY or len(tokens) != 2:
                raise _fail(
                    path,
                    f"expected 'Frequency <Hz>' to open {label}"
                    + (" (the previous block has more rows than " + f"{rows})" if b else ""),
                    line,
                )
            value = _number(tokens[1], "frequency", path, line)
            if value <= 0.0:
                raise _fail(path, f"the frequency must be positive, got {tokens[1]!r}", line)
            if value in frequencies:
                raise _fail(path, f"duplicate frequency {tokens[1]!r}", line)
            frequencies.append(value)
            blocks.append(_block(lines, index + 1, rows, path, label))
            index += 1 + rows
        if index < len(lines):
            tokens = lines[index].split()
            if tokens and tokens[0] == _FREQUENCY:
                raise _fail(
                    path,
                    f"more frequency blocks than the {expected} the header announces",
                    index + 1,
                )
            raise _fail(
                path, f"unexpected text after the last frequency block of {rows} rows", index + 1
            )
    elif third and third[0] == _FREQUENCY:
        raise _fail(path, "expected 'Frequencies <count>' before the first 'Frequency' line", 3)
    else:
        frequencies = None
        blocks.append(_block(lines, 2, rows, path, "the data (no frequency lines)"))
        index = 2 + rows
        if index < len(lines):
            raise _fail(path, f"unexpected text after the last of {rows} data rows", index + 1)

    e_theta = np.stack([b[0] for b in blocks]).reshape(len(blocks), m, n)  # phi fastest
    e_phi = np.stack([b[1] for b in blocks]).reshape(len(blocks), m, n)
    return FfdFile(
        name=str(path),
        sha256=source.sha256,
        theta_rad=theta,
        phi_rad=phi,
        frequency_hz=None if frequencies is None else np.array(frequencies),
        r_e_theta_v=e_theta,
        r_e_phi_v=e_phi,
    )
