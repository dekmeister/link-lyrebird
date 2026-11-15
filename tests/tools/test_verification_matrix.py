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


DESIGN_DOC = """# Title

## 1. First

- **First** statement, with more words after it.
- Never   tested.

```python
### not a heading
```

## 2. Second

Text: Second \\| statement.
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


@pytest.fixture
def doc_args(tmp_path: Path) -> list[str]:
    path = tmp_path / "design.md"
    path.write_text(DESIGN_DOC, encoding="utf-8")
    return ["--design-doc", str(path)]


def status_rows(markdown: str) -> dict[str, str]:
    rows = {}
    for line in markdown.splitlines():
        if line.startswith("| CONV-"):
            cells = [c.strip() for c in line.strip("|").split(" | ")]
            rows[cells[0]] = cells[3]
    return rows


@pytest.mark.unit
def test_empty_matrix_lists_everything_unverified(
    registry: Path, tmp_path: Path, doc_args: list[str]
) -> None:
    out = tmp_path / "status.md"
    assert vm.main(["--registry", str(registry), "--output", str(out), *doc_args]) == 0
    text = out.read_text(encoding="utf-8")
    assert status_rows(text) == {
        "CONV-1-01": "unverified",
        "CONV-1-02": "unverified",
        "CONV-2-01": "unverified",
    }
    assert "Reports from: none" in text


@pytest.mark.unit
def test_statuses_combine_platforms(registry: Path, tmp_path: Path, doc_args: list[str]) -> None:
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
    args = ["--registry", str(registry), "--output", str(out), *doc_args]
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
def test_rows_are_ordered_by_stage_then_id(
    registry: Path, tmp_path: Path, doc_args: list[str]
) -> None:
    out = tmp_path / "status.md"
    assert vm.main(["--registry", str(registry), "--output", str(out), *doc_args]) == 0
    assert list(status_rows(out.read_text(encoding="utf-8"))) == [
        "CONV-1-01",
        "CONV-1-02",
        "CONV-2-01",
    ]


@pytest.mark.unit
def test_unknown_requirement_in_report_is_an_error(
    registry: Path, tmp_path: Path, doc_args: list[str]
) -> None:
    report = write_report(tmp_path / "r.json", "linux", [entry("t::a", "passed", "CONV-9-09")])
    out = tmp_path / "status.md"
    args = ["--registry", str(registry), "--output", str(out), "--report", str(report), *doc_args]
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


@pytest.mark.unit
def test_numeric_section_order() -> None:
    # ISSUE-009: as text, "CONV-12.7-02" < "CONV-2-07"; numerically 2 < 12.7.
    reqs = [
        vm.Requirement("CONV-12.7-02", "12.7", 0, "t"),
        vm.Requirement("CONV-2-07", "2", 0, "t"),
        vm.Requirement("CONV-2-10", "2", 0, "t"),
        vm.Requirement("CONV-3.1-01", "3.1", 0, "t"),
        vm.Requirement("CONV-1-01", "1", 1, "t"),
    ]
    assert [r.id for r in sorted(reqs, key=lambda r: r.sort_key)] == [
        "CONV-2-07",
        "CONV-2-10",
        "CONV-3.1-01",
        "CONV-12.7-02",
        "CONV-1-01",  # later stage
    ]


@pytest.mark.unit
def test_design_doc_sections_split_on_headings_outside_code() -> None:
    doc = (
        "# T\n\n## 3. Three\n\nIntro **text**.\n\n### Units\n\n- a\n\n```\n### no\n```\n"
        "\n### Time\n\n- b\n\n## 12. Twelve\n\n- c\n"
    )
    sections = vm.design_doc_sections(doc)
    assert sections["3"] == "intro text."
    assert sections["3.1"] == "- a ``` ### no ```"
    assert sections["3.2"] == "- b"
    assert sections["12"] == "- c"
    assert "3.3" not in sections


@pytest.mark.unit
def test_statement_check_reports_changed_and_misplaced_text() -> None:
    reqs = [
        vm.Requirement("CONV-1-01", "1", 1, "First statement"),  # found (emphasis ignored)
        vm.Requirement("CONV-1-02", "1", 1, "Second | statement"),  # in section 2, not 1
        vm.Requirement("CONV-2-01", "2", 1, "Second statement"),  # wording differs
        vm.Requirement("CONV-7-01", "7", 1, "Anything"),  # no such section
    ]
    problems = vm.check_against_design_doc(reqs, DESIGN_DOC)
    assert [p.split(":")[0] for p in problems] == ["CONV-1-02", "CONV-2-01", "CONV-7-01"]
    assert "no section 7" in problems[2]


@pytest.mark.unit
def test_registry_mismatch_fails_the_cli(tmp_path: Path, doc_args: list[str]) -> None:
    registry = tmp_path / "requirements.toml"
    registry.write_text(
        '[[requirement]]\nid = "CONV-1-01"\nsection = "1"\nstage = 1\ntext = "Edited"\n',
        encoding="utf-8",
    )
    out = tmp_path / "status.md"
    assert vm.main(["--registry", str(registry), "--output", str(out), *doc_args]) == 1
    assert not out.exists()


@pytest.mark.unit
def test_section_must_match_identifier(tmp_path: Path) -> None:
    path = tmp_path / "requirements.toml"
    path.write_text(
        '[[requirement]]\nid = "CONV-3.1-01"\nsection = "3.2"\nstage = 1\ntext = "t"\n',
        encoding="utf-8",
    )
    with pytest.raises(vm.MatrixError, match=r"names section 3\.1"):
        vm.load_registry(path)


@pytest.mark.unit
def test_project_registry_matches_design_doc() -> None:
    # ISSUE-004: every registered statement still appears, under its section,
    # in the design doc. Fails when a registered statement is edited or moved.
    requirements = vm.load_registry(vm.DEFAULT_REGISTRY)
    doc = vm.DEFAULT_DESIGN_DOC.read_text(encoding="utf-8")
    assert vm.check_against_design_doc(requirements, doc) == []
