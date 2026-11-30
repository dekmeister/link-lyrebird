"""`lyrebird profile`: read a scenario's DEM and buildings and print a profile (Stage 8).

The scenario folder holds a GeoTIFF DEM in a projected CRS (EPSG:7854,
GDA2020 / MGA zone 54) and a GeoPackage of buildings (EPSG:4326), so the
command exercises GDAL's raster and vector drivers and PROJ's data. The same
folder is used by the frozen checks (tests/frozen/test_frozen_terrain.py).

Expected values: the DEM is 50 m above the ellipsoid everywhere (datum
"ellipsoidal" of GDA2020's GRS80, treated as WGS 84, design doc 4.2), and the
building adds 25 m above ground (rule add), so profile points inside its
footprint are 75 m and all others 50 m.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from synthetic.geoid import write_gtx
from synthetic.logs import circular_orbit, sample_times_ns
from synthetic.scenarios import GCS, write_link_scenario
from synthetic.terrain import Building, flat, write_buildings_gpkg, write_projected_dem

from link_lyrebird.cli.main import EXIT_INVALID_INPUT, EXIT_OK, main

# A footprint across the line of latitude 30 S, about 1 km east of gcs.
BUILDING = Building(140.0100, 140.0110, -30.002, -29.998, 25.0)
PROFILE_ARGS = ["--from-lat=-30deg", "--from-lon=140deg", "--to-lat=-30deg", "--to-lon=140.03deg"]


def write_terrain_scenario(folder: Path) -> Path:
    """A P.528 + P.526 scenario over a projected DEM with a GeoPackage building."""
    write_gtx(folder / "geoid.gtx", -31.0, 139.0, 0.5, 5, 5, lambda la, lo: la * 0.0 + 20.0)
    # 140 E, 30 S is (403 550 E, 6 680 794 N) in MGA 54; a 30 m grid 12 km square around it.
    write_projected_dem(
        folder / "dem ü.tif", flat(50.0), epsg=7854, west_m=397_500.0, north_m=6_686_800.0,
        step_m=30.0, columns=400, rows=400,
    )  # fmt: skip
    write_buildings_gpkg(folder / "buildings ü.gpkg", [BUILDING])
    environment = (
        "environment:\n"
        "  dem: {path: dem ü.tif, vertical_datum: ellipsoidal, kind: DTM}\n"
        "  buildings: {path: buildings ü.gpkg, height_attribute: height_m, height: above_ground,\n"
        "              dem_rule: add}\n"
        "  geoid_grids: {EGM96: geoid.gtx}\n"
    )
    return write_link_scenario(
        folder,
        circular_orbit(GCS[0], GCS[1], GCS[2] + 300.0, 3000.0, 50.0),
        sample_times_ns(0, 100_000_000, 51),
        scenario_keys="  gap_limit: 0.5 s\n  analysis_step: 1 s\n",
        environment=environment,
        primary="{model: itu_p528, polarisation: vertical, msl_datum: EGM96}",
        link_extra=(
            "      additional:\n"
            "        - {model: itu_p526_obstacles, polarisation: vertical, msl_datum: EGM96,\n"
            "           ground_permittivity: 15, ground_conductivity: 5 mS/m}\n"
        ),
    )


@pytest.mark.e2e
@pytest.mark.req("CONV-7.1-01")
@pytest.mark.req("CONV-7.4-01")
def test_profile_reads_the_dem_and_the_geopackage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "terrain ünï"
    folder.mkdir()
    path = write_terrain_scenario(folder)
    assert main(["profile", str(path), *PROFILE_ARGS, "--msl-datum=EGM96"]) == EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert out["terrain"]["dem"]["crs"] == "EPSG:7854"
    assert out["terrain"]["buildings"]["features"] == 1
    assert out["profile"]["complete"] and out["profile"]["building_points"] > 0
    for point in out["points"]:
        inside = BUILDING.lon_min_deg <= point["lon_deg"] <= BUILDING.lon_max_deg
        assert point["building"] == inside
        # float32 storage of 50 m is exact; the building adds 25 m (rule add).
        assert point["height_m"] == pytest.approx(75.0 if inside else 50.0, abs=1e-6)
        assert point["msl_m"] == pytest.approx(point["height_m"] - 20.0, abs=1e-6)
    # 0.03 deg of longitude at 30 S along the geodesic: about 2 895 m.
    assert out["profile"]["length_m"] == pytest.approx(0.03 * 96_486.0, rel=1e-3)
    assert math.isclose(out["points"][0]["lon_deg"], 140.0)


@pytest.mark.unit
def test_profile_without_a_dem_or_with_bad_angles_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_terrain_scenario(tmp_path)
    assert main(["profile", str(path), "--from-lat=-30", "--from-lon=140deg",
                 "--to-lat=-30deg", "--to-lon=141deg"]) == EXIT_INVALID_INPUT  # fmt: skip
    assert "cannot build the profile" in capsys.readouterr().err
    # Leaving the DEM: the profile is reported incomplete, with nulls, not zeros.
    assert main(["profile", str(path), *PROFILE_ARGS[:3], "--to-lon=140.2deg"]) == EXIT_OK
    out = json.loads(capsys.readouterr().out)
    assert not out["profile"]["complete"]
    assert any(p["height_m"] is None for p in out["points"])
    assert all(p["height_m"] != 0.0 for p in out["points"])
