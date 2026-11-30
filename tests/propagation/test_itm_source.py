"""Provenance of the vendored NTIA ITM source (Stage 9; decision 0021).

Oracle: the NTIA/ITS ITM release v1.4 source archive, ``Source code (zip)``
from https://github.com/NTIA/itm/releases/tag/v1.4, kept in reference_data/.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
VENDORED = ROOT / "third_party" / "ntia-itm"
NTIA_ZIP = "ntia/itm-1.4.zip"
NTIA_SOURCE = (
    "NTIA/ITS itm release v1.4, 'Source code (zip)', https://github.com/NTIA/itm/releases/tag/v1.4"
)
# Files added beside the release, not part of it (MODIFICATIONS.md lists them).
ADDED = {"MODIFICATIONS.md", "LICENSE.master-2026-11-24.md"}


@pytest.mark.reference
def test_vendored_source_is_the_v1_4_release_unchanged(reference_data: object) -> None:
    archive = zipfile.ZipFile(reference_data.path(NTIA_ZIP, NTIA_SOURCE))  # type: ignore[attr-defined]
    theirs = {name.partition("/")[2]: name for name in archive.namelist() if not name.endswith("/")}
    ours = sorted(p.relative_to(VENDORED).as_posix() for p in VENDORED.rglob("*") if p.is_file())
    compared = 0
    for rel in ours:
        if rel in ADDED:
            continue
        assert rel in theirs, f"{rel} is not in the v1.4 release"
        assert (VENDORED / rel).read_bytes() == archive.read(theirs[rel]), rel
        compared += 1
    # include/ (4 headers), src/ (22 sources), LICENSE.md, README.md, ERRORS_AND_WARNINGS.md.
    assert compared == 29
    # Every C++ source and header of the release is vendored.
    for rel in theirs:
        if rel.startswith(("src/", "include/")):
            assert rel in ours, f"{rel} of the release is not vendored"


@pytest.mark.unit
def test_added_licence_differs_only_in_the_title_17_correction() -> None:
    # NTIA/itm master, commit of 2026-11-24 ("Update LICENSE.md", PR 27): the
    # release's licence cites Title 15 of the US Code; the correction cites Title 17.
    a = (VENDORED / "LICENSE.md").read_text(encoding="utf-8").splitlines()
    b = (VENDORED / "LICENSE.master-2026-11-24.md").read_text(encoding="utf-8").splitlines()
    changed = [(x, y) for x, y in zip(a, b, strict=True) if x != y]
    assert len(changed) == 1
    assert "Title 15 United States Code" in changed[0][0]
    assert changed[0][1] == changed[0][0].replace("Title 15", "Title 17")
