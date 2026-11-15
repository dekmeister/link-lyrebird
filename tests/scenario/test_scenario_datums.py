"""Datum declarations in scenario files (Stage 2; design doc 4.2, 4.3; decision 0007)."""

from collections.abc import Callable
from pathlib import Path

import pytest

from link_lyrebird.scenario import ScenarioReferenceError, ScenarioSchemaError, load_scenario

WriteScenario = Callable[..., Path]


def _replace(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, old
    return text.replace(old, new)


@pytest.mark.unit
@pytest.mark.req("CONV-4.3-02")
@pytest.mark.parametrize(
    ("old", "new", "location"),
    [
        (", height_datum: AHD}", "}", "platforms[1].position"),
        ("      height_datum: WGS84_ellipsoid\n", "", "platforms[0].trajectory"),
        ("vertical_datum: EGM2008, ", "", "environment.dem"),
    ],
)
def test_height_without_a_datum_is_a_load_error(
    write_scenario: WriteScenario, example_yaml: str, old: str, new: str, location: str
) -> None:
    with pytest.raises(ScenarioSchemaError) as info:
        load_scenario(write_scenario(_replace(example_yaml, old, new)))
    assert any(i.location == location and "is missing" in i.message for i in info.value.issues), (
        str(info.value)
    )


@pytest.mark.unit
@pytest.mark.req("CONV-4.3-06")
def test_orthometric_datum_needs_a_declared_grid(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    text = _replace(example_yaml, "AHD: geoid/AUSGeoid2020_20180201.gtx, ", "")
    with pytest.raises(ScenarioReferenceError) as info:
        load_scenario(write_scenario(text))
    (issue,) = info.value.issues
    assert issue.location == "platforms[1].position"
    assert "'AHD' is orthometric and needs a geoid grid" in issue.message


@pytest.mark.unit
@pytest.mark.req("CONV-4.3-06")
def test_declared_grids_resolve_relative_to_the_scenario(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    path = write_scenario(example_yaml)
    grids = load_scenario(path).document.environment.geoid_grids
    assert grids == {
        "AHD": path.parent.resolve() / "geoid" / "AUSGeoid2020_20180201.gtx",
        "EGM2008": path.parent.resolve() / "geoid" / "us_nga_egm08_25.tif",
    }


@pytest.mark.unit
@pytest.mark.req("CONV-4.3-06")
def test_ellipsoidal_names_take_no_grid(write_scenario: WriteScenario, example_yaml: str) -> None:
    text = _replace(example_yaml, "geoid_grids: {", "geoid_grids: {ellipsoidal: g.gtx, ")
    with pytest.raises(ScenarioReferenceError, match="takes no geoid grid"):
        load_scenario(write_scenario(text))


@pytest.mark.unit
@pytest.mark.req("CONV-4.2-04")
def test_crs_defaults_to_wgs84_and_can_be_declared(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    doc = load_scenario(write_scenario(example_yaml)).document
    assert doc.platforms[1].position is not None
    assert doc.platforms[1].position.crs == "EPSG:4326"
    trajectory = doc.platforms[0].trajectory
    assert trajectory is not None
    assert trajectory.crs == "EPSG:4326"
    text = _replace(example_yaml, "height: 215 m,", "height: 215 m, crs: 'EPSG:4283',")
    position = load_scenario(write_scenario(text, "gda94.yaml")).document.platforms[1].position
    assert position is not None
    assert position.crs == "EPSG:4283"


@pytest.mark.unit
@pytest.mark.req("CONV-4.2-05")
@pytest.mark.parametrize(
    ("crs", "message"),
    [
        ("EPSG:4269", "no usable transformation"),
        ("EPSG:28354", "not geographic"),
        ("EPSG:999999", "unknown CRS"),
    ],
)
def test_unusable_crs_is_a_load_error(
    write_scenario: WriteScenario, example_yaml: str, crs: str, message: str
) -> None:
    text = _replace(example_yaml, "height: 215 m,", f"height: 215 m, crs: '{crs}',")
    with pytest.raises(ScenarioReferenceError, match=message) as info:
        load_scenario(write_scenario(text))
    assert info.value.issues[0].location == "platforms[1].position"


@pytest.mark.unit
@pytest.mark.req("CONV-4.3-06")
def test_wgs84_ellipsoid_with_another_crs_is_contradictory(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    text = _replace(
        example_yaml,
        "      height_datum: WGS84_ellipsoid\n",
        "      crs: 'EPSG:4283'\n      height_datum: WGS84_ellipsoid\n",
    )
    with pytest.raises(ScenarioReferenceError, match="use 'ellipsoidal'") as info:
        load_scenario(write_scenario(text))
    assert info.value.issues[0].location == "platforms[0].trajectory"


@pytest.mark.unit
def test_crs_code_format(write_scenario: WriteScenario, example_yaml: str) -> None:
    text = _replace(example_yaml, "height: 215 m,", "height: 215 m, crs: GDA94,")
    with pytest.raises(ScenarioSchemaError, match="should match pattern"):
        load_scenario(write_scenario(text))


@pytest.mark.unit
def test_absolute_building_height_datum_is_checked(
    write_scenario: WriteScenario, example_yaml: str
) -> None:
    text = _replace(example_yaml, "height: above_ground", "height: absolute, height_datum: NAVD88")
    with pytest.raises(ScenarioReferenceError) as info:
        load_scenario(write_scenario(text))
    assert info.value.issues[0].location == "environment.buildings.height_datum"
