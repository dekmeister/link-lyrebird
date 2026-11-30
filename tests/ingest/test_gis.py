"""Offline GDAL access (decision 0017; hard rule 9): path checks, network switch, versions."""

from pathlib import Path

import pytest

from link_lyrebird.ingest.gis import (
    RemotePathError,
    gdal_versions,
    offline_env,
    require_local_path,
)


@pytest.mark.unit
@pytest.mark.req("CONV-2-07")
@pytest.mark.parametrize(
    "text",
    [
        "https://example.com/dem.tif",
        "http://example.com/dem.tif",
        "/vsicurl/https://example.com/dem.tif",
        "/VSIS3/bucket/dem.tif",
        "zip+https://example.com/dem.zip",
        "s3://bucket/dem.tif",
        "\\vsicurl\\dem.tif",
    ],
)
def test_remote_and_virtual_paths_are_refused(text: str) -> None:
    # Each of these could make GDAL open a network location. A scheme separator or a
    # /vsi prefix (GDAL's virtual file systems) is enough to refuse; case does not matter.
    with pytest.raises(RemotePathError, match="not a local file path"):
        require_local_path(text)


@pytest.mark.unit
def test_ordinary_paths_pass_unchanged(tmp_path: Path) -> None:
    # Spaces and non-ASCII characters are legal in install and data folders (rule 13).
    path = tmp_path / "terrain ünï" / "dem v2.tif"
    assert require_local_path(path) == path
    assert require_local_path(str(path)) == path
    assert require_local_path("relative/dem.tif") == Path("relative/dem.tif")


@pytest.mark.unit
@pytest.mark.req("CONV-2-07")
def test_proj_network_is_off_and_cannot_be_turned_on() -> None:
    import rasterio

    with offline_env():
        assert rasterio.env.get_gdal_config("PROJ_NETWORK") is False  # rasterio maps OFF to False
    # A caller asking for the network still gets it off: the setting is applied last.
    with offline_env(PROJ_NETWORK="ON"):
        assert rasterio.env.get_gdal_config("PROJ_NETWORK") is False


@pytest.mark.unit
def test_versions_name_both_gdal_builds() -> None:
    versions = gdal_versions()
    # The wheels bundle separate GDAL builds; both are recorded for the manifest.
    for gdal in (versions.rasterio_gdal, versions.pyogrio_gdal):
        assert int(gdal.split(".")[0]) >= 3
    assert versions.rasterio and versions.pyogrio
