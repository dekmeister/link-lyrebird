"""Verification matrix generator (PLAN.md, "Traceability")."""

import json
from pathlib import Path
from typing import Any

import pytest
import verification_matrix as vm

REGISTRY = """
[[requirement]]
id = "CONV-2-01"
section = "2"
stage = 2
text = "Second | statement"

[[requirement]]
id = "CONV-1-01"
section = "1"
stage = 1
text = "First statement"

[[requirement]]
id = "CONV-1-02"
section = "1"
stage = 1
text = "Never tested"
"""


def write_report(path: Path, platform: str, tests: list[dict[str, Any]]) -> Path:
    path.write_text(json.dumps({"platform": platform, "tests": tests}), encoding="utf-8")
    return path


def entry(nodeid: str, outcome: str, *reqs: str) -> dict[str, Any]:
    return {"nodeid": nodeid, "outcome": outcome, "requirements": list(reqs), "classes": ["unit"]}


@pytest.fixture
def registry(tmp_path: Path) -> Path:
    path = tmp_path / "requirements.toml"
    path.write_text(REGISTRY, encoding="utf-8")
    return path


def status_rows(markdown: str) -> dict[str, str]:
    rows = {}
    for line in markdown.splitlines():
        if line.startswith("| CONV-"):
            cells = [c.strip() for c in line.strip("|").split(" | ")]
            rows[cells[0]] = cells[3]
    return rows


@pytest.mark.unit
def test_empty_matrix_lists_everything_unverified(registry: Path, tmp_path: Path) -> None:
    out = tmp_path / "status.md"
    assert vm.main(["--registry", str(registry), "--output", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert status_rows(text) == {
        "CONV-1-01": "unverified",
        "CONV-1-02": "unverified",
        "CONV-2-01": "unverified",
    }
    assert "Reports from: none" in text


@pytest.mark.unit
def test_statuses_combine_platforms(registry: Path, tmp_path: Path) -> None:
    linux = write_report(
        tmp_path / "linux.json",
        "linux",
        [entry("t::a", "passed", "CONV-1-01"), entry("t::b", "passed", "CONV-2-01")],
    )
    windows = write_report(
        tmp_path / "win.json",
        "win32",
        [
            entry("t::a", "passed", "CONV-1-01"),
            entry("t::b", "failed", "CONV-2-01"),
            entry("t::c", "skipped", "CONV-1-02"),
        ],
    )
    out = tmp_path / "status.md"
    args = ["--registry", str(registry), "--output", str(out)]
    assert vm.main([*args, "--report", str(linux), "--report", str(windows)]) == 0
    text = out.read_text(encoding="utf-8")
    assert status_rows(text) == {
        "CONV-1-01": "verified",
        "CONV-1-02": "unverified",  # only skipped
        "CONV-2-01": "failing",  # passed on Linux, failed on Windows
    }
    assert "- failed: `t::b [win32]`" in text
    assert "Second \\| statement" in text  # pipes in statements are escaped

    # Deterministic: report order does not change the output.
    assert vm.main([*args, "--report", str(windows), "--report", str(linux)]) == 0
    assert out.read_text(encoding="utf-8") == text


@pytest.mark.unit
def test_rows_are_ordered_by_stage_then_id(registry: Path, tmp_path: Path) -> None:
    out = tmp_path / "status.md"
    assert vm.main(["--registry", str(registry), "--output", str(out)]) == 0
    assert list(status_rows(out.read_text(encoding="utf-8"))) == [
        "CONV-1-01",
        "CONV-1-02",
        "CONV-2-01",
    ]


@pytest.mark.unit
def test_unknown_requirement_in_report_is_an_error(registry: Path, tmp_path: Path) -> None:
    report = write_report(tmp_path / "r.json", "linux", [entry("t::a", "passed", "CONV-9-09")])
    out = tmp_path / "status.md"
    args = ["--registry", str(registry), "--output", str(out), "--report", str(report)]
    assert vm.main(args) == 1
    assert not out.exists()


@pytest.mark.unit
@pytest.mark.parametrize("content", ["not json", '{"tests": []}'])
def test_malformed_report_is_an_error(registry: Path, tmp_path: Path, content: str) -> None:
    report = tmp_path / "r.json"
    report.write_text(content, encoding="utf-8")
    with pytest.raises(vm.MatrixError, match=r"r\.json"):
        vm.load_report(report)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("content", "message"),
    [
        ('[[requirement]]\nid = "A-1-01"\n', "missing 'section'"),
        (
            '[[requirement]]\nid = "A-1-01"\nsection = "1"\nstage = 0\ntext = "t"\n' * 2,
            "duplicate requirement 'A-1-01'",
        ),
    ],
)
def test_bad_registry_is_an_error(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "requirements.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(vm.MatrixError, match=message):
        vm.load_registry(path)


@pytest.mark.unit
def test_project_registry_loads() -> None:
    requirements = vm.load_registry(vm.DEFAULT_REGISTRY)
    assert requirements, "docs/requirements.toml has no requirements"
