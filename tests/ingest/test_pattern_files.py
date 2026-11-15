"""Pattern file importers: grid-3d and two-cut (Stage 5; design doc 5.1 to 5.3).

Oracle: the asymmetric single-lobe pattern of tests/synthetic/patterns.py,
written to each format by an independent writer. The lobe must come back at
the direction it was written toward; directions that a swapped angle, a
flipped phi or a front/back mix-up would map the lobe to must stay low.
"""

import hashlib
import math
from pathlib import Path

import numpy as np
import pytest
from synthetic.patterns import PEAK_DBI, SPAN_DB, lobe, write_grid_3d, write_two_cut

from link_lyrebird.antenna import (
    GainQuantity,
    HalfWaveDipole,
    Isotropic,
    PatternError,
    PatternFlag,
    Provenance,
)
from link_lyrebird.ingest.patterns import (
    CUT_AGREEMENT_DB,
    TWO_CUT_METHOD,
    load_pattern,
    read_pattern_file,
)
from link_lyrebird.scenario.schema import (
    ParametricF1336Omni,
    ParametricHalfWaveDipole,
    ParametricIsotropic,
)

EXACT = 1e-12  # written with repr(), so values round-trip exactly; 1e-12 dB for bilinear rounding


def lookup(pattern: object, theta_deg: float, phi_deg: float) -> float:
    return float(pattern.gain_dbi(math.radians(theta_deg), math.radians(phi_deg)))  # type: ignore[attr-defined]


def argmax_direction(grid: object) -> tuple[float, float]:
    g = grid.gain_dbi_grid  # type: ignore[attr-defined]
    i, j = np.unravel_index(int(np.argmax(g)), g.shape)
    return math.degrees(grid.theta_rad[i]), math.degrees(grid.phi_rad[j])  # type: ignore[attr-defined]


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "patterns ünï"
    path.mkdir()
    return path


@pytest.mark.construct
@pytest.mark.req("CONV-5.1-04")
@pytest.mark.req("CONV-5.3-01")
@pytest.mark.req("CONV-5-02")
@pytest.mark.parametrize("reverse", [False, True])
def test_grid_3d_lobe_appears_where_it_was_written(folder: Path, reverse: bool) -> None:
    # Lobe toward theta 30, phi 120. A theta/phi swap would put it at (120, 30);
    # phi measured the other way at (30, 240) (51 deg away, 5.6 dB down);
    # theta from -z at (150, 120).
    path = folder / "lobe.csv"
    write_grid_3d(path, lobe(30.0, 120.0), reverse_rows=reverse)
    grid = read_pattern_file(path)
    assert argmax_direction(grid) == pytest.approx((30.0, 120.0))
    assert lookup(grid, 30.0, 120.0) == pytest.approx(PEAK_DBI, abs=EXACT)
    assert lookup(grid, 150.0, 300.0) == pytest.approx(PEAK_DBI - SPAN_DB, abs=EXACT)
    for wrong in ((120.0, 30.0), (30.0, 240.0), (150.0, 120.0)):
        assert lookup(grid, *wrong) < PEAK_DBI - 1.0, wrong
    # Off-grid, the lookup follows the analytic pattern. Bound: G = P - S (1 - cos g) / 2
    # has second derivatives in theta and phi of at most S / 2 = 15 dB/rad^2, so
    # bilinear error <= h^2 / 8 * (15 + 15) = 0.0286 dB for h = 5 deg; 0.03 dB stated.
    assert lookup(grid, 31.3, 122.9) == pytest.approx(
        float(lobe(30.0, 120.0)(np.radians(31.3), np.radians(122.9))), abs=0.03
    )


@pytest.mark.unit
@pytest.mark.req("CONV-5.2-02")
@pytest.mark.req("CONV-5.2-04")
@pytest.mark.req("CONV-5.2-05")
def test_metadata_hash_and_raw_file_untouched(folder: Path) -> None:
    path = folder / "p.csv"
    write_grid_3d(
        path,
        lobe(90.0, 0.0),
        frequency="2.45 GHz",
        band="2.4 GHz to 2.5 GHz",
        quantity="directivity",
        provenance="installed",
    )
    before = path.read_bytes()
    grid = read_pattern_file(path)
    assert path.read_bytes() == before
    info = grid.info
    assert info.sha256 == hashlib.sha256(before).hexdigest()
    assert info.frequency_hz == 2.45e9
    assert info.band is not None and (info.band.low_hz, info.band.high_hz) == (2.4e9, 2.5e9)
    assert info.quantity is GainQuantity.DIRECTIVITY
    assert info.provenance is Provenance.INSTALLED
    assert info.approximation is None
    assert grid.flags(2.45e9) == frozenset()
    assert grid.flags(1.35e9) == {PatternFlag.OUT_OF_BAND}
    for provenance, expected in (
        ("datasheet", Provenance.DATASHEET),
        ("measured_isolated", Provenance.MEASURED_ISOLATED),
    ):
        write_grid_3d(path, lobe(90.0, 0.0), provenance=provenance)
        assert read_pattern_file(path).info.provenance is expected
    for quantity in GainQuantity:
        write_grid_3d(path, lobe(90.0, 0.0), quantity=quantity.value)
        assert read_pattern_file(path).info.quantity is quantity


@pytest.mark.unit
@pytest.mark.req("CONV-5.2-03")
def test_coarse_file_is_flagged(folder: Path) -> None:
    path = folder / "coarse.csv"
    write_grid_3d(path, lobe(90.0, 0.0), theta_step_deg=10.0, phi_step_deg=10.0)
    assert PatternFlag.COARSE_GRID in read_pattern_file(path).flags(1.35e9)


@pytest.mark.unit
def test_phi_360_rows_must_repeat_phi_0(folder: Path) -> None:
    path = folder / "wrap.csv"
    write_grid_3d(path, lobe(90.0, 0.0), theta_step_deg=30.0, phi_step_deg=90.0)
    text = path.read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.split(",")[1:2] == ["0"]]
    extra = "".join(line.replace(",0,", ",360,", 1) + "\n" for line in rows)
    path.write_text(text + extra, encoding="utf-8")
    grid = read_pattern_file(path)
    assert grid.phi_rad.size == 4
    path.write_text(
        text + rows[3].replace(",0,", ",360,", 1).rsplit(",", 1)[0] + ",1.5\n", encoding="utf-8"
    )
    with pytest.raises(PatternError, match="phi = 360"):
        read_pattern_file(path)


@pytest.mark.construct
@pytest.mark.req("CONV-5.1-04")
@pytest.mark.req("CONV-5.3-02")
@pytest.mark.req("CONV-5-02")
def test_two_cut_vertical_lobe_and_principal_planes(folder: Path) -> None:
    # Lobe at theta 60 in the front half of the vertical cut (phi 0). A psi
    # read as elevation would move it to theta 30; a front/back swap to phi 180.
    gain = lobe(60.0, 0.0)
    path = folder / "cuts.csv"
    write_two_cut(path, gain)
    grid = read_pattern_file(path)
    assert argmax_direction(grid) == pytest.approx((60.0, 0.0))
    assert lookup(grid, 30.0, 0.0) < PEAK_DBI - 1.0
    assert lookup(grid, 60.0, 180.0) < PEAK_DBI - 1.0
    # By construction the reconstruction reproduces both cuts exactly.
    for step in range(0, 37):
        t = 5.0 * step
        for phi in (0.0, 180.0):
            assert lookup(grid, t, phi) == pytest.approx(
                float(gain(np.radians(t), np.radians(phi))), abs=EXACT
            )
    for step in range(0, 72):
        p = 5.0 * step
        assert lookup(grid, 90.0, p) == pytest.approx(
            float(gain(np.radians(90.0), np.radians(p))), abs=EXACT
        )
    # Named, flagged approximation.
    assert grid.info.approximation == TWO_CUT_METHOD
    assert PatternFlag.APPROXIMATION in grid.flags(1.35e9)


@pytest.mark.construct
@pytest.mark.req("CONV-5.1-04")
@pytest.mark.req("CONV-5.3-02")
def test_two_cut_horizontal_lobe_keeps_the_phi_direction(folder: Path) -> None:
    # Lobe at phi 45 on the horizon: phi measured toward +y. A flipped phi
    # convention would put it at 315.
    path = folder / "h.csv"
    write_two_cut(path, lobe(90.0, 45.0))
    grid = read_pattern_file(path)
    horizon = np.array([lookup(grid, 90.0, 5.0 * j) for j in range(72)])
    assert int(np.argmax(horizon)) == 9
    assert lookup(grid, 90.0, 315.0) < PEAK_DBI - 1.0


@pytest.mark.unit
def test_two_cut_cuts_must_agree_where_they_meet(folder: Path) -> None:
    path = folder / "bad.csv"
    write_two_cut(path, lobe(60.0, 0.0))
    text = path.read_text(encoding="utf-8")
    line = next(row for row in text.splitlines() if row.startswith("vertical,90,"))
    value = float(line.split(",")[2])
    path.write_text(
        text.replace(line, f"vertical,90,{value + CUT_AGREEMENT_DB * 2}"), encoding="utf-8"
    )
    with pytest.raises(PatternError, match="disagree where they meet"):
        read_pattern_file(path)
    path.write_text(
        text.replace(line, f"vertical,90,{value + CUT_AGREEMENT_DB / 2}"), encoding="utf-8"
    )
    read_pattern_file(path)


HEADER = (
    "# lyrebird-pattern: grid-3d 1\n# frequency: 1 GHz\n# band: 0.9 GHz to 1.1 GHz\n"
    "# quantity: gain\n# provenance: datasheet\n"
)
TABLE = "theta_deg,phi_deg,gain_dbi\n" + "".join(
    f"{t},{p},0\n" for t in (0, 90, 180) for p in (0, 180)
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "message"),
    [
        (HEADER + TABLE, None),
        ("theta_deg,phi_deg,gain_dbi\n0,0,0\n", "starts with"),
        (HEADER.replace("grid-3d 1", "grid-4d 1") + TABLE, "unknown pattern format"),
        (HEADER.replace("grid-3d 1", "grid-3d 2") + TABLE, "unsupported grid-3d version"),
        (HEADER.replace("# quantity: gain\n", "") + TABLE, "missing required key 'quantity'"),
        (HEADER + "# colour: blue\n" + TABLE, "unknown key 'colour'"),
        (HEADER + "# quantity: gain\n" + TABLE, "duplicate key"),
        (HEADER + "# just text\n" + TABLE, "expected '# key: value'"),
        (HEADER.replace("1 GHz\n", "1000\n") + TABLE, "line 2"),
        (HEADER.replace("0.9 GHz to 1.1 GHz", "0.9 GHz - 1.1 GHz") + TABLE, "band must be"),
        (
            HEADER.replace("0.9 GHz to 1.1 GHz", "1.2 GHz to 1.3 GHz") + TABLE,
            "outside its declared band",
        ),
        (HEADER.replace("quantity: gain", "quantity: efficiency") + TABLE, "quantity must be"),
        (HEADER.replace("datasheet", "parametric") + TABLE, "provenance must be"),
        (HEADER + "theta,phi,gain\n0,0,0\n", "table columns must be"),
        (HEADER, "no table"),
        (HEADER + "theta_deg,phi_deg,gain_dbi\n", "no data rows"),
        (HEADER + TABLE.replace("90,0,0", "90,0,"), "not a number"),
        (HEADER + TABLE.replace("90,0,0", "90,0,nan"), "not finite"),
        (HEADER + TABLE.replace("90,0,0", "90,0,abc"), "not a number"),
        (HEADER + TABLE.replace("90,0,0\n", ""), "no value at theta 90"),
        (HEADER + TABLE + "90,0,0\n", "duplicate row"),
        (HEADER + TABLE.replace("90,0,0", "90,0,0,1"), "4 fields"),
        (HEADER + TABLE.replace("90,0,0", "200,0,0"), "outside \\[0, 180\\]"),
        (HEADER + TABLE.replace("90,0,0", "90,400,0"), "outside \\[0, 360\\]"),
        (HEADER + TABLE + "45,0,0\n45,180,0\n100,0,0\n", "not on the regular grid"),
        (HEADER + TABLE.replace("0,0,0\n", "0,0,1\n", 1), "theta = 0 deg varies with phi"),
        (
            HEADER + "theta_deg,phi_deg,gain_dbi\n" + "".join(f"{t},0,0\n" for t in (0, 70, 180)),
            "does not divide",
        ),
    ],
)
def test_grid_3d_errors_name_the_file_and_problem(
    folder: Path, text: str, message: str | None
) -> None:
    path = folder / "p.csv"
    path.write_text(text, encoding="utf-8")
    if message is None:
        read_pattern_file(path)
        return
    with pytest.raises(PatternError, match=message) as info:
        read_pattern_file(path)
    assert str(path) in str(info.value)


CUT_HEADER = HEADER.replace("grid-3d", "two-cut")
CUT_TABLE = (
    "cut,angle_deg,gain_dbi\n"
    + "".join(f"horizontal,{a},0\n" for a in range(0, 360, 90))
    + "".join(f"vertical,{a},0\n" for a in range(0, 360, 90))
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "message"),
    [
        (CUT_HEADER + CUT_TABLE, None),
        (CUT_HEADER + CUT_TABLE.replace("horizontal,90,0", "diagonal,90,0"), "cut must be"),
        (
            CUT_HEADER
            + "cut,angle_deg,gain_dbi\n"
            + "".join(f"vertical,{a},0\n" for a in range(0, 360, 90)),
            "no rows for the horizontal cut",
        ),
        (CUT_HEADER + CUT_TABLE.replace("vertical,180,0\n", ""), "no value at 180"),
        (CUT_HEADER + CUT_TABLE + "vertical,90,0\n", "duplicate vertical row"),
        (
            CUT_HEADER + CUT_TABLE.replace("vertical,270,0", "vertical,360,0"),
            "outside \\[0, 360\\)",
        ),
        (
            CUT_HEADER
            + "cut,angle_deg,gain_dbi\n"
            + "".join(f"horizontal,{a},0\n" for a in range(0, 360, 90))
            + "".join(f"vertical,{a},0\n" for a in range(0, 360, 120)),
            "vertical step 120 deg must divide 90 deg",
        ),
        (
            CUT_HEADER
            + "cut,angle_deg,gain_dbi\n"
            + "".join(f"horizontal,{a},0\n" for a in range(0, 360, 120))
            + "".join(f"vertical,{a},0\n" for a in range(0, 360, 90)),
            "horizontal step 120 deg must divide 180 deg",
        ),
    ],
)
def test_two_cut_errors(folder: Path, text: str, message: str | None) -> None:
    path = folder / "c.csv"
    path.write_text(text, encoding="utf-8")
    if message is None:
        read_pattern_file(path)
        return
    with pytest.raises(PatternError, match=message):
        read_pattern_file(path)


@pytest.mark.unit
def test_unreadable_and_non_utf8_files(folder: Path) -> None:
    with pytest.raises(PatternError, match="cannot read"):
        read_pattern_file(folder / "absent.csv")
    path = folder / "latin1.csv"
    path.write_bytes(HEADER.encode() + b"theta_deg,phi_deg,gain_dbi\n0,0,\xff\n")
    with pytest.raises(PatternError, match="not UTF-8"):
        read_pattern_file(path)
    # A byte-order mark is allowed.
    path.write_bytes(b"\xef\xbb\xbf" + (HEADER + TABLE).encode())
    read_pattern_file(path)


@pytest.mark.unit
@pytest.mark.req("CONV-5-01")
def test_load_pattern_dispatches_on_the_scenario_spec(folder: Path) -> None:
    assert isinstance(load_pattern(ParametricIsotropic(parametric="isotropic")), Isotropic)
    assert isinstance(
        load_pattern(ParametricHalfWaveDipole(parametric="half_wave_dipole")), HalfWaveDipole
    )
    path = folder / "p.csv"
    path.write_text(HEADER + TABLE, encoding="utf-8")
    assert load_pattern(path).info.sha256 is not None
    # ITU-R F.1336 is in the schema but needs the Recommendation's text: an
    # explicit error, never a stand-in pattern.
    spec = ParametricF1336Omni.model_validate(
        {"parametric": "itu_f1336_omni", "peak_gain": "6 dBi"}
    )
    with pytest.raises(PatternError, match="not implemented yet"):
        load_pattern(spec)
