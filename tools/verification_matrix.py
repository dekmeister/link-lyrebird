"""Build docs/verification-status.md from the requirement registry and test results.

Inputs:

- ``docs/requirements.toml``: every registered design doc statement.
- ``docs/conventions-architecture.md``: the design doc. Each registered
  statement must still appear in it, under the section its identifier names
  (ISSUE-004). The comparison ignores Markdown emphasis (``**``), backslash
  escapes, letter case and runs of white space; anything else that differs is
  an error, so editing a registered statement in the design doc forces the
  registry to be reviewed in the same change.
- One or more requirement reports written by ``pytest --req-report PATH``
  (for example one from Linux and one from Windows CI). With no reports, every
  requirement is listed as unverified.

A requirement is *verified* when at least one test citing it passed and no
test citing it failed in any report. It is *failing* when any citing test
failed, and *unverified* otherwise (no citing test, or all skipped).

Usage::

    pytest --req-report build/req-report.json
    python tools/verification_matrix.py --report build/req-report.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REGISTRY = REPO_ROOT / "docs" / "requirements.toml"
DEFAULT_DESIGN_DOC = REPO_ROOT / "docs" / "conventions-architecture.md"
DEFAULT_OUTPUT = REPO_ROOT / "docs" / "verification-status.md"


class MatrixError(Exception):
    """Inconsistent registry or report; the message names the file and entry."""


@dataclass(frozen=True)
class Requirement:
    id: str
    section: str
    stage: int
    text: str

    @property
    def sort_key(self) -> tuple[int, tuple[int, ...], int, str]:
        """Order by stage, then numerically by section and statement number.

        ``CONV-2-07`` sorts before ``CONV-12.7-02`` (ISSUE-009). Identifiers
        that do not follow the scheme sort after those that do, by text.
        """
        match = _ID_PARTS.match(self.id)
        if match is None:
            return (self.stage, (sys.maxsize,), sys.maxsize, self.id)
        section = tuple(int(part) for part in match["section"].split("."))
        return (self.stage, section, int(match["number"]), self.id)


_ID_PARTS = re.compile(r"^[A-Z]+-(?P<section>\d+(?:\.\d+)*)-(?P<number>\d+)$")


@dataclass
class Evidence:
    passed: set[str] = field(default_factory=set)
    failed: set[str] = field(default_factory=set)
    skipped: set[str] = field(default_factory=set)

    @property
    def status(self) -> str:
        if self.failed:
            return "failing"
        if self.passed:
            return "verified"
        return "unverified"


def load_registry(path: Path) -> list[Requirement]:
    """Load and validate the requirement registry."""
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    requirements: list[Requirement] = []
    seen: set[str] = set()
    for index, entry in enumerate(data.get("requirement", [])):
        try:
            req = Requirement(
                id=str(entry["id"]),
                section=str(entry["section"]),
                stage=int(entry["stage"]),
                text=str(entry["text"]),
            )
        except KeyError as exc:
            raise MatrixError(f"{path}: requirement #{index + 1} is missing {exc}") from exc
        if req.id in seen:
            raise MatrixError(f"{path}: duplicate requirement {req.id!r}")
        match = _ID_PARTS.match(req.id)
        if match is not None and match["section"] != req.section:
            raise MatrixError(
                f"{path}: requirement {req.id!r} names section {match['section']} "
                f"but declares section = {req.section!r}"
            )
        seen.add(req.id)
        requirements.append(req)
    return requirements


def normalise_statement(text: str) -> str:
    """Reduce text to the form used to compare registry and design doc statements."""
    text = text.replace("**", "")
    text = re.sub(r"\\(.)", r"\1", text)
    return " ".join(text.split()).casefold()


def design_doc_sections(text: str) -> dict[str, str]:
    """Split the design doc into numbered sections, normalised for comparison.

    A top-level section ``N`` is the text after ``## N. Title`` up to its first
    ``###`` subsection (statements made directly in the section). Subsection
    ``N.k`` is the k-th ``###`` heading in section ``N`` up to the next heading.
    Headings inside fenced code blocks are ignored.
    """
    sections: dict[str, list[str]] = {}
    current: str | None = None
    top: str | None = None
    subsection = 0
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence:
            top_match = re.match(r"^## (\d+)\.\s", line)
            if top_match:
                top = top_match.group(1)
                subsection = 0
                current = top
                sections[current] = []
                continue
            if line.startswith("### ") and top is not None:
                subsection += 1
                current = f"{top}.{subsection}"
                sections[current] = []
                continue
            if line.startswith("## "):
                current = top = None
                continue
        if current is not None:
            sections[current].append(line)
    return {key: normalise_statement("\n".join(lines)) for key, lines in sections.items()}


def check_against_design_doc(requirements: Sequence[Requirement], doc_text: str) -> list[str]:
    """Return one problem per registered statement not found in its design doc section."""
    sections = design_doc_sections(doc_text)
    problems: list[str] = []
    for req in requirements:
        body = sections.get(req.section)
        if body is None:
            problems.append(f"{req.id}: the design doc has no section {req.section}")
        elif normalise_statement(req.text) not in body:
            problems.append(
                f"{req.id}: statement not found in design doc section {req.section}: {req.text!r}"
            )
    return problems


def load_report(path: Path) -> dict[str, Any]:
    """Load one ``--req-report`` file."""
    try:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MatrixError(f"{path}: cannot read requirement report: {exc}") from exc
    if "tests" not in data or "platform" not in data:
        raise MatrixError(f"{path}: not a requirement report (missing 'tests' or 'platform')")
    return data


def collect(
    requirements: Sequence[Requirement], reports: Sequence[tuple[Path, dict[str, Any]]]
) -> dict[str, Evidence]:
    """Map each requirement to the tests that cite it, by outcome."""
    evidence = {req.id: Evidence() for req in requirements}
    for path, report in reports:
        platform = report["platform"]
        for test in report["tests"]:
            label = f"{test['nodeid']} [{platform}]"
            for req_id in test.get("requirements", []):
                if req_id not in evidence:
                    raise MatrixError(
                        f"{path}: test {test['nodeid']} cites {req_id!r}, "
                        "which is not in the registry"
                    )
                outcome = test["outcome"]
                if outcome == "passed":
                    evidence[req_id].passed.add(label)
                elif outcome == "failed":
                    evidence[req_id].failed.add(label)
                else:
                    evidence[req_id].skipped.add(label)
    return evidence


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render(
    requirements: Sequence[Requirement],
    evidence: dict[str, Evidence],
    platforms: Sequence[str],
) -> str:
    """Render the matrix as Markdown. Output depends only on the inputs."""
    counts = {s: 0 for s in ("verified", "failing", "unverified")}
    for req in requirements:
        counts[evidence[req.id].status] += 1
    lines = [
        "# Verification status",
        "",
        "Generated by `tools/verification_matrix.py` from `docs/requirements.toml` "
        "and pytest requirement reports. Do not edit by hand.",
        "",
        f"Reports from: {', '.join(sorted(platforms)) if platforms else 'none'}",
        "",
        f"Requirements: {len(requirements)}; verified {counts['verified']}, "
        f"failing {counts['failing']}, unverified {counts['unverified']}.",
        "",
        "| Requirement | Stage | Statement | Status | Passed | Failed | Skipped |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    ordered = sorted(requirements, key=lambda r: r.sort_key)
    for req in ordered:
        ev = evidence[req.id]
        lines.append(
            f"| {req.id} | {req.stage} | {_cell(req.text)} | {ev.status} "
            f"| {len(ev.passed)} | {len(ev.failed)} | {len(ev.skipped)} |"
        )
    if not requirements:
        lines.append("| (none registered) | | | | | | |")

    detail = [
        r
        for r in ordered
        if evidence[r.id].passed or evidence[r.id].failed or evidence[r.id].skipped
    ]
    if detail:
        lines += ["", "## Tests per requirement", ""]
        for req in detail:
            ev = evidence[req.id]
            lines.append(f"### {req.id}")
            lines.append("")
            for outcome, tests in (
                ("failed", ev.failed),
                ("passed", ev.passed),
                ("skipped", ev.skipped),
            ):
                lines += [f"- {outcome}: `{name}`" for name in sorted(tests)]
            lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the verification status matrix.")
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--design-doc",
        type=Path,
        default=DEFAULT_DESIGN_DOC,
        help="design doc that every registered statement must appear in",
    )
    parser.add_argument(
        "--report",
        type=Path,
        action="append",
        help="requirement report from pytest --req-report; repeat for several platforms "
        "(none given: every requirement is listed as unverified)",
    )
    args = parser.parse_args(argv)

    report_paths: list[Path] = args.report or []
    try:
        requirements = load_registry(args.registry)
        try:
            doc_text = args.design_doc.read_text(encoding="utf-8")
        except OSError as exc:
            raise MatrixError(f"{args.design_doc}: cannot read design doc: {exc}") from exc
        problems = check_against_design_doc(requirements, doc_text)
        if problems:
            raise MatrixError(
                f"{args.registry}: registry does not match {args.design_doc}:\n  "
                + "\n  ".join(problems)
            )
        reports = [(path, load_report(path)) for path in report_paths]
        evidence = collect(requirements, reports)
    except MatrixError as exc:
        print(f"verification matrix: {exc}", file=sys.stderr)
        return 1

    platforms = [str(report["platform"]) for _, report in reports]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(requirements, evidence, platforms), encoding="utf-8")
    unverified = [r.id for r in requirements if evidence[r.id].status != "verified"]
    print(
        f"verification matrix: wrote {args.output} "
        f"({len(requirements) - len(unverified)}/{len(requirements)} verified)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
