"""Offline access to GDAL for DEM and vector readers (decision 0017, hard rule 9).

rasterio (rasters) and pyogrio (vectors) ship their own GDAL and PROJ in their
wheels. Every read of a DEM, building file or image goes through
:func:`offline_env` and :func:`require_local_path`, so a scenario cannot make
the core open a network location, and a PROJ grid cannot be fetched from the
network. The libraries are imported inside the functions so that importing
``link_lyrebird`` stays light and works where a command needs no terrain.

Units and frames: nothing here handles coordinates; it is configuration and
path checking only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


class RemotePathError(ValueError):
    """A terrain, building or image path names a remote or virtual GDAL location."""


@dataclass(frozen=True)
class GdalVersions:
    """Versions that reach the run manifest when a run reads terrain.

    The two libraries bundle different GDAL builds (they are separate wheels),
    so both are recorded; a result that depends on terrain depends on both.
    """

    rasterio: str
    rasterio_gdal: str
    pyogrio: str
    pyogrio_gdal: str


def gdal_versions() -> GdalVersions:
    """Versions of rasterio, pyogrio and the GDAL each one bundles."""
    import pyogrio
    import rasterio

    return GdalVersions(
        rasterio=str(rasterio.__version__),
        rasterio_gdal=str(rasterio.__gdal_version__),
        pyogrio=str(pyogrio.__version__),
        pyogrio_gdal=".".join(str(part) for part in pyogrio.__gdal_version__),
    )


def require_local_path(path: Path | str) -> Path:
    """Return ``path`` as a :class:`Path` if it is an ordinary local file path.

    GDAL accepts URLs and virtual file systems (``/vsicurl/``, ``/vsis3/``,
    ``zip+https://``) in place of paths. Any of them could reach the network,
    so they are refused before GDAL sees them.

    Raises:
        RemotePathError: ``path`` contains ``://`` or starts with ``/vsi``
            (checked case-insensitively, on the text as given).
    """
    text = str(path)
    lowered = text.lower()
    if "://" in lowered or lowered.startswith(("/vsi", "\\vsi")):
        raise RemotePathError(
            f"{text!r} is not a local file path; terrain, building and image files "
            "must be ordinary files (the core never opens a network location)"
        )
    return Path(text)


def offline_env(**options: Any) -> Any:
    """A ``rasterio.Env`` with network access to PROJ and GDAL switched off.

    Use as ``with offline_env(): ...`` around every rasterio read. Extra GDAL
    configuration options may be given as keyword arguments. PROJ networking is
    forced off after them so a caller cannot turn it on.
    """
    import rasterio

    settings = dict(options)
    settings["PROJ_NETWORK"] = "OFF"
    return rasterio.Env(**settings)
