"""Read test oracles directly from the design doc.

Tests that check the code against something the design doc states (the units
table, the example scenario) read it from ``docs/conventions-architecture.md``
here, so a change to the design doc is a change to the test.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DESIGN_DOC = REPO_ROOT / "docs" / "conventions-architecture.md"


def design_doc_text() -> str:
    return DESIGN_DOC.read_text(encoding="utf-8")


def _subsection(heading: str) -> str:
    text = design_doc_text()
    start = text.index(f"### {heading}\n")
    end = text.find("\n### ", start + 1)
    end_top = text.find("\n## ", start + 1)
    ends = [e for e in (end, end_top) if e != -1]
    return text[start : min(ends)] if ends else text[start:]


def example_scenario_yaml() -> str:
    """Return the YAML of design doc section 9, "Example scenario", verbatim."""
    match = re.search(r"```yaml\n(.*?)```", _subsection("Example scenario"), re.S)
    assert match, "no yaml block under 'Example scenario' in the design doc"
    return match.group(1)


@dataclass(frozen=True)
class UnitRow:
    quantity: str
    internal_unit: str
    suffix: str
    boundary_units: tuple[str, ...]


def units_table() -> list[UnitRow]:
    """Return the rows of the units table in design doc section 3, "Units"."""
    rows: list[UnitRow] = []
    for line in _subsection("Units").splitlines():
        if not line.startswith("| ") or line.startswith("| ---") or line.startswith("| Quantity"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        quantity, internal, suffix, boundary = cells
        units = tuple(u.strip() for u in re.split(r",| or ", boundary) if u.strip())
        rows.append(UnitRow(quantity, internal, suffix.strip("`"), units))
    assert rows, "units table not found in the design doc"
    return rows
