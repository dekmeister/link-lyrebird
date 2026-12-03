"""Dependency licence guard.

Resolves the core dependency set from ``pyproject.toml`` through the installed
distributions' metadata, classifies every licence, writes an optional
inventory, and exits non-zero if the policy is broken.

Policy (CLAUDE.md hard rule 10; design doc section 15.1; decision 0002):

- ``core`` group (``[project] dependencies`` and everything they pull in):
  strong copyleft (GPL, AGPL) fails; an unrecognised licence fails; weak
  copyleft (LGPL, MPL, EPL, CDDL) fails unless a reviewed override allows
  it, and then passes with a warning so its notice obligations stay visible
  in the inventory; permissive passes.
- ``build`` group (``[project.optional-dependencies] freeze``, checked with
  ``--build``): the same rules.
- A reviewed entry in the overrides file may allow a specific package, but
  only in the groups it names, for example a GPL build tool with an exception
  that permits distributing its output under any licence.
- A dependency that is required but not installed is a failure, never a skip.
- Lock file (ISSUE-006): every distribution the guard reports must be in
  ``uv.lock`` (next to ``pyproject.toml`` unless ``--lock`` says otherwise) at
  the installed version, so the inventory describes the locked set. A missing
  lock file fails; ``--no-lock`` skips the check. Packages that the lock holds
  only for other platforms (Windows or macOS markers) are not reported here
  and are not checked.

Usage::

    python tools/licence_guard.py [--build] [--inventory PATH] [--lock PATH | --no-lock]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from enum import IntEnum
from importlib import metadata
from pathlib import Path

from packaging.markers import Marker
from packaging.requirements import Requirement
from packaging.utils import NormalizedName, canonicalize_name

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PYPROJECT = REPO_ROOT / "pyproject.toml"
DEFAULT_OVERRIDES = REPO_ROOT / "tools" / "licence_overrides.toml"

BUILD_EXTRA = "freeze"


class Category(IntEnum):
    """Licence categories, ordered from least to most restrictive."""

    PERMISSIVE = 0
    WEAK_COPYLEFT = 1
    UNKNOWN = 2
    STRONG_COPYLEFT = 3


_PERMISSIVE_IDS = {
    "0bsd",
    "apache-2.0",
    "bsd-2-clause",
    "bsd-3-clause",
    "bsd-3-clause-clear",
    "cc0-1.0",
    "hpnd",
    "isc",
    "mit",
    "mit-0",
    "psf-2.0",
    "python-2.0",
    "unlicense",
    "zlib",
}

_CLASSIFIER_CATEGORIES = {
    "License :: OSI Approved :: Apache Software License": Category.PERMISSIVE,
    "License :: OSI Approved :: BSD License": Category.PERMISSIVE,
    "License :: OSI Approved :: ISC License (ISCL)": Category.PERMISSIVE,
    "License :: OSI Approved :: MIT License": Category.PERMISSIVE,
    "License :: OSI Approved :: MIT No Attribution License (MIT-0)": Category.PERMISSIVE,
    "License :: OSI Approved :: Python Software Foundation License": Category.PERMISSIVE,
    "License :: OSI Approved :: The Unlicense (Unlicense)": Category.PERMISSIVE,
    "License :: OSI Approved :: zlib/libpng License": Category.PERMISSIVE,
    "License :: CC0 1.0 Universal (CC0 1.0) Public Domain Dedication": Category.PERMISSIVE,
    "License :: OSI Approved :: Mozilla Public License 2.0 (MPL 2.0)": Category.WEAK_COPYLEFT,
    "License :: OSI Approved :: Eclipse Public License 2.0 (EPL-2.0)": Category.WEAK_COPYLEFT,
}

# Long License fields usually hold the full licence text, sometimes with the
# texts of bundled components; keyword-scanning those gives false answers.
_MAX_LICENSE_FIELD_CHARS = 100


def classify_identifier(identifier: str) -> Category:
    """Classify one SPDX licence identifier (or a common short form)."""
    ident = identifier.strip().lower().removesuffix("+")
    if ident in _PERMISSIVE_IDS or ident.startswith("bsd-"):
        return Category.PERMISSIVE
    if ident.startswith(("lgpl", "mpl-", "epl-", "cddl-")):
        return Category.WEAK_COPYLEFT
    if ident.startswith(("gpl", "agpl", "sspl")):
        return Category.STRONG_COPYLEFT
    return Category.UNKNOWN


_TOKEN = re.compile(r"\(|\)|[^\s()]+")


def classify_expression(expression: str) -> Category:
    """Classify an SPDX licence expression.

    ``A OR B`` takes the least restrictive alternative; ``A AND B`` the most
    restrictive. ``X WITH exception`` is classified as ``X``: exceptions are
    reviewed by hand through the overrides file, never assumed.
    """
    tokens = _TOKEN.findall(expression)
    if not tokens:
        return Category.UNKNOWN
    position = 0

    def parse_or() -> Category:
        nonlocal position
        result = parse_and()
        while position < len(tokens) and tokens[position].upper() == "OR":
            position += 1
            result = min(result, parse_and())
        return result

    def parse_and() -> Category:
        nonlocal position
        result = parse_with()
        while position < len(tokens) and tokens[position].upper() == "AND":
            position += 1
            result = max(result, parse_with())
        return result

    def parse_with() -> Category:
        nonlocal position
        result = parse_atom()
        if position < len(tokens) and tokens[position].upper() == "WITH":
            position += 2
        return result

    def parse_atom() -> Category:
        nonlocal position
        if position >= len(tokens):
            raise ValueError("unexpected end of expression")
        token = tokens[position]
        position += 1
        if token == "(":
            result = parse_or()
            if position >= len(tokens) or tokens[position] != ")":
                raise ValueError("unbalanced parentheses")
            position += 1
            return result
        if token.upper() in ("AND", "OR", "WITH", ")"):
            raise ValueError(f"unexpected {token!r}")
        return classify_identifier(token)

    try:
        category = parse_or()
    except ValueError:
        return Category.UNKNOWN
    if position != len(tokens):
        return Category.UNKNOWN
    return category


def classify_free_text(text: str) -> Category:
    """Classify a short free-text License field by keyword."""
    if re.search(r"lesser general public|\blgpl", text, re.IGNORECASE):
        return Category.WEAK_COPYLEFT
    if re.search(r"general public|affero|(?<![a-z])a?gpl", text, re.IGNORECASE):
        return Category.STRONG_COPYLEFT
    if re.search(r"\bmit\b|\bbsd\b|\bapache\b|\bisc\b", text, re.IGNORECASE):
        return Category.PERMISSIVE
    return Category.UNKNOWN


def classify_classifier(classifier: str) -> Category:
    """Classify one ``License ::`` trove classifier."""
    if classifier in _CLASSIFIER_CATEGORIES:
        return _CLASSIFIER_CATEGORIES[classifier]
    if "Lesser General Public" in classifier or "LGPL" in classifier:
        return Category.WEAK_COPYLEFT
    if "General Public" in classifier or "GPL" in classifier:
        return Category.STRONG_COPYLEFT
    return Category.UNKNOWN


@dataclass(frozen=True)
class LicenceInfo:
    """The licence a distribution declares and where it was read from."""

    text: str
    source: str
    category: Category


def licence_of(dist: metadata.Distribution) -> LicenceInfo:
    """Read and classify the licence declared in a distribution's metadata.

    Order: ``License-Expression`` (PEP 639), then a short ``License`` field,
    then ``License ::`` classifiers. Several classifiers are combined as AND
    (most restrictive), because metadata cannot say whether they mean a choice.
    """
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return LicenceInfo(expression, "License-Expression", classify_expression(expression))

    field = (meta.get("License") or "").strip()
    if field and "\n" not in field and len(field) <= _MAX_LICENSE_FIELD_CHARS:
        category = classify_expression(field)
        if category is Category.UNKNOWN:
            category = classify_free_text(field)
        if category is not Category.UNKNOWN:
            return LicenceInfo(field, "License", category)

    classifiers = sorted(c for c in meta.get_all("Classifier") or [] if c.startswith("License ::"))
    if classifiers:
        category = max(classify_classifier(c) for c in classifiers)
        names = "; ".join(c.rsplit(" :: ", 1)[-1] for c in classifiers)
        return LicenceInfo(names, "classifiers", category)

    return LicenceInfo(field.splitlines()[0] if field else "", "none", Category.UNKNOWN)


@dataclass(frozen=True)
class Override:
    """A reviewed licence decision for one package."""

    licence: str
    category: Category
    allowed_groups: frozenset[str]
    reason: str


def load_overrides(path: Path) -> dict[NormalizedName, Override]:
    """Load reviewed overrides from a TOML file (absent file means none)."""
    if not path.is_file():
        return {}
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    overrides: dict[NormalizedName, Override] = {}
    for name, entry in data.get("package", {}).items():
        try:
            category = Category[str(entry["category"]).upper()]
            overrides[canonicalize_name(name)] = Override(
                licence=str(entry["licence"]),
                category=category,
                allowed_groups=frozenset(entry["allowed_groups"]),
                reason=str(entry["reason"]),
            )
        except KeyError as exc:
            raise SystemExit(
                f"{path}: package {name!r} override is missing or has bad {exc}"
            ) from exc
    return overrides


@dataclass(frozen=True)
class Entry:
    """One resolved dependency and the verdict on its licence."""

    group: str
    name: str
    version: str
    required_by: str
    licence: LicenceInfo
    verdict: str  # "ok", "warn" or "fail"
    note: str


@dataclass(frozen=True)
class Report:
    entries: tuple[Entry, ...]
    missing: tuple[str, ...]
    lock_problems: tuple[str, ...] = ()

    @property
    def failed(self) -> bool:
        return (
            bool(self.missing)
            or bool(self.lock_problems)
            or any(e.verdict == "fail" for e in self.entries)
        )


class LockError(Exception):
    """The lock file is missing or unreadable; the message names the file."""


def load_lock(path: Path) -> dict[NormalizedName, str]:
    """Return ``{normalised name: version}`` for the packages in a ``uv.lock``.

    A package without a version (the project itself, whose version is dynamic)
    is left out.
    """
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except FileNotFoundError as exc:
        raise LockError(f"{path}: lock file not found; create it with 'uv lock'") from exc
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise LockError(f"{path}: cannot read lock file: {exc}") from exc
    packages = data.get("package")
    if not isinstance(packages, list):
        raise LockError(f"{path}: not a uv lock file (no [[package]] entries)")
    locked: dict[NormalizedName, str] = {}
    for package in packages:
        name, version = package.get("name"), package.get("version")
        if isinstance(name, str) and isinstance(version, str):
            locked[canonicalize_name(name)] = version
    return locked


def lock_problems(entries: Iterable[Entry], locked: dict[NormalizedName, str]) -> tuple[str, ...]:
    """Describe every reported distribution that the lock does not hold at its version."""
    problems: list[str] = []
    for e in entries:
        version = locked.get(canonicalize_name(e.name))
        if version is None:
            problems.append(
                f"{e.group}: {e.name} {e.version} is installed but not in the lock file"
            )
        elif version != e.version:
            problems.append(
                f"{e.group}: {e.name} is {e.version} here but the lock file says {version}"
            )
    return tuple(sorted(problems))


def _index_distributions(
    search_path: Sequence[str] | None,
) -> dict[NormalizedName, metadata.Distribution]:
    index: dict[NormalizedName, metadata.Distribution] = {}
    found = (
        metadata.distributions(path=list(search_path))
        if search_path is not None
        else metadata.distributions()
    )
    for dist in found:
        name = dist.metadata.get("Name")
        if name:
            index.setdefault(canonicalize_name(name), dist)
    return index


def _marker_applies(marker: Marker | None, extras: Iterable[str]) -> bool:
    if marker is None:
        return True
    return any(marker.evaluate({"extra": extra}) for extra in (*extras, ""))


def _verdict(group: str, info: LicenceInfo, override: Override | None) -> tuple[str, str]:
    # An override applies only in the groups it names; elsewhere the declared
    # licence is judged as if there were no override.
    if override is not None and group in override.allowed_groups:
        if override.category is Category.WEAK_COPYLEFT:
            return "warn", f"reviewed override: {override.reason}"
        return "ok", f"reviewed override: {override.reason}"
    category = info.category
    if category is Category.STRONG_COPYLEFT:
        return "fail", "strong copyleft (GPL/AGPL family)"
    if category is Category.UNKNOWN:
        return "fail", "licence not recognised; review and add an override"
    if category is Category.WEAK_COPYLEFT:
        # Decision 0002 as amended by the owner: weak copyleft needs review.
        return "fail", "weak copyleft; needs a reviewed override (decision 0002)"
    return "ok", ""


def check(
    requirements: dict[str, list[str]],
    search_path: Sequence[str] | None = None,
    overrides: dict[NormalizedName, Override] | None = None,
    exclude: Iterable[str] = (),
) -> Report:
    """Resolve each group's requirements through installed metadata and judge them.

    ``requirements`` maps a group name to PEP 508 requirement strings.
    ``search_path`` restricts where distributions are looked up (default:
    ``sys.path``). ``exclude`` names distributions not to report (the project).
    """
    overrides = overrides or {}
    index = _index_distributions(search_path)
    excluded = {canonicalize_name(n) for n in exclude}
    entries: list[Entry] = []
    missing: list[str] = []

    for group in sorted(requirements):
        seen: set[NormalizedName] = set()
        queue: list[tuple[Requirement, str]] = [
            (req, "pyproject.toml")
            for req in map(Requirement, requirements[group])
            if _marker_applies(req.marker, ())
        ]
        while queue:
            req, parent = queue.pop(0)
            name = canonicalize_name(req.name)
            if name in excluded or name in seen:
                continue
            seen.add(name)
            dist = index.get(name)
            if dist is None:
                missing.append(f"{group}: {req.name} (required by {parent}) is not installed")
                continue
            info = licence_of(dist)
            verdict, note = _verdict(group, info, overrides.get(name))
            entries.append(
                Entry(group, str(dist.metadata["Name"]), dist.version, parent, info, verdict, note)
            )
            for spec in dist.requires or []:
                child = Requirement(spec)
                if _marker_applies(child.marker, req.extras):
                    queue.append((child, str(dist.metadata["Name"])))

    entries.sort(key=lambda e: (e.group, canonicalize_name(e.name)))
    return Report(tuple(entries), tuple(sorted(missing)))


def npm_entries(
    lock: Path, overrides: dict[NormalizedName, Override] | None = None
) -> tuple[Entry, ...]:
    """The packages of a ``package-lock.json`` and the verdicts on their licences (decision 0025).

    Group ``viewer`` can end up in the bundle; ``viewer-build`` (npm's ``dev``) is used only to
    build or test it. The licence is the one the lock file records from each package.
    """
    try:
        packages = json.loads(lock.read_text(encoding="utf-8"))["packages"]
    except (OSError, ValueError, KeyError) as exc:
        raise LockError(f"cannot read {lock}: {exc}") from exc
    entries = []
    for path, package in packages.items():
        if not path:
            continue  # the project itself
        name = path.rpartition("node_modules/")[2]
        group = "viewer-build" if package.get("dev") else "viewer"
        text = str(package.get("license", ""))
        category = classify_expression(text) if text else Category.UNKNOWN
        info = LicenceInfo(text, lock.name, category)
        override = (overrides or {}).get(canonicalize_name(name))
        verdict, note = _verdict(group, info, override)
        entries.append(
            Entry(group, name, str(package.get("version", "")), lock.name, info, verdict, note)
        )
    return tuple(sorted(entries, key=lambda e: (e.group, e.name)))


def requirements_from_pyproject(
    path: Path, include_build: bool
) -> tuple[str, dict[str, list[str]]]:
    """Return the project name and its requirement groups from ``pyproject.toml``."""
    with path.open("rb") as handle:
        project = tomllib.load(handle)["project"]
    groups = {"core": list(project.get("dependencies", []))}
    if include_build:
        groups["build"] = list(project.get("optional-dependencies", {}).get(BUILD_EXTRA, []))
    return str(project["name"]), groups


def render_inventory(report: Report) -> str:
    """Render the inventory as Markdown; deterministic for a given environment."""
    lines = [
        "# Licence inventory",
        "",
        "Generated by `tools/licence_guard.py`. Do not edit by hand.",
        "",
        "| Group | Package | Version | Licence | Read from | Verdict | Note |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for e in report.entries:
        lines.append(
            f"| {e.group} | {e.name} | {e.version} | {e.licence.text or '(none)'} "
            f"| {e.licence.source} | {e.verdict} | {e.note} |"
        )
    if not report.entries:
        lines.append("| | (no dependencies) | | | | | |")
    if report.missing:
        lines += ["", "## Not installed", ""] + [f"- {m}" for m in report.missing]
    if report.lock_problems:
        lines += ["", "## Differs from the lock file", ""] + [
            f"- {m}" for m in report.lock_problems
        ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--pyproject", type=Path, default=DEFAULT_PYPROJECT)
    parser.add_argument("--overrides", type=Path, default=DEFAULT_OVERRIDES)
    parser.add_argument(
        "--build", action="store_true", help=f"also check the '{BUILD_EXTRA}' extra"
    )
    lock_group = parser.add_mutually_exclusive_group()
    lock_group.add_argument(
        "--lock", type=Path, help="uv.lock to check against (default: next to pyproject.toml)"
    )
    lock_group.add_argument("--no-lock", action="store_true", help="skip the lock file check")
    parser.add_argument(
        "--npm-lock",
        type=Path,
        help="package-lock.json to check (default: viewer/ next to pyproject.toml, if present)",
    )
    parser.add_argument("--path", action="append", help="look up distributions only here")
    parser.add_argument("--inventory", type=Path, help="write the Markdown inventory here")
    args = parser.parse_args(argv)

    project_name, groups = requirements_from_pyproject(args.pyproject, args.build)
    report = check(groups, args.path, load_overrides(args.overrides), exclude=[project_name])
    if not args.no_lock:
        lock_path = args.lock or args.pyproject.parent / "uv.lock"
        try:
            problems = lock_problems(report.entries, load_lock(lock_path))
        except LockError as exc:
            print(f"FAIL: {exc}")
            return 1
        report = replace(report, lock_problems=problems)

    npm_lock = args.npm_lock or args.pyproject.parent / "viewer" / "package-lock.json"
    if args.npm_lock is not None or npm_lock.is_file():
        try:
            npm = npm_entries(npm_lock, load_overrides(args.overrides))
        except LockError as exc:
            print(f"FAIL: {exc}")
            return 1
        report = replace(report, entries=report.entries + npm)

    if args.inventory is not None:
        args.inventory.parent.mkdir(parents=True, exist_ok=True)
        args.inventory.write_text(render_inventory(report), encoding="utf-8")

    for e in report.entries:
        if e.verdict != "ok":
            print(
                f"{e.verdict.upper()}: [{e.group}] {e.name} {e.version}: "
                f"{e.licence.text or '(none)'} — {e.note}"
            )
    for m in report.missing:
        print(f"FAIL: {m}")
    for m in report.lock_problems:
        print(f"FAIL: {m}")
    names = sorted({*groups, *(e.group for e in report.entries)})
    counted = ", ".join(f"{g}: {sum(e.group == g for e in report.entries)}" for g in names)
    print(f"licence guard: {'FAILED' if report.failed else 'passed'} ({counted})")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
