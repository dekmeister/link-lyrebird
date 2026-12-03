"""Licence guard: GPL/AGPL in the core dependency tree fails (CLAUDE.md hard rule 10).

Distributions are synthetic ``.dist-info`` folders under a temporary
directory, so each case controls exactly what metadata the guard sees.
"""

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import licence_guard as lg
import pytest


def make_dist(
    root: Path,
    name: str,
    *,
    version: str = "1.0",
    expression: str | None = None,
    licence: str | None = None,
    classifiers: Sequence[str] = (),
    requires: Sequence[str] = (),
) -> None:
    lines = ["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}"]
    if expression is not None:
        lines.append(f"License-Expression: {expression}")
    if licence is not None:
        lines.append(f"License: {licence}")
    lines += [f"Classifier: {c}" for c in classifiers]
    lines += [f"Requires-Dist: {r}" for r in requires]
    info = root / f"{name.replace('-', '_')}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("\n".join(lines) + "\n", encoding="utf-8")


def check(root: Path, core: Sequence[str], **kwargs: object) -> lg.Report:
    return lg.check({"core": list(core)}, [str(root)], **kwargs)  # type: ignore[arg-type]


def verdicts(report: lg.Report) -> dict[str, str]:
    return {e.name: e.verdict for e in report.entries}


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-01")
@pytest.mark.parametrize("expression", ["GPL-3.0-only", "GPL-2.0-or-later", "AGPL-3.0-only"])
def test_gpl_core_dependency_fails(tmp_path: Path, expression: str) -> None:
    make_dist(tmp_path, "copyleft", expression=expression)
    report = check(tmp_path, ["copyleft"])
    assert report.failed
    assert verdicts(report) == {"copyleft": "fail"}


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-01")
def test_adding_gpl_package_to_pyproject_fails_the_cli(tmp_path: Path) -> None:
    # Exit criterion: adding a GPL-licensed package to the core dependencies
    # fails the guard. The same environment passes before it is added.
    site = tmp_path / "site"
    make_dist(site, "okpkg", expression="MIT")
    make_dist(site, "gplpkg", expression="GPL-3.0-or-later")
    pyproject = tmp_path / "pyproject.toml"
    args = ["--pyproject", str(pyproject), "--path", str(site), "--overrides", str(tmp_path / "x")]
    args.append("--no-lock")

    pyproject.write_text('[project]\nname = "demo"\ndependencies = ["okpkg"]\n', encoding="utf-8")
    assert lg.main(args) == 0

    pyproject.write_text(
        '[project]\nname = "demo"\ndependencies = ["okpkg", "gplpkg>=1"]\n', encoding="utf-8"
    )
    assert lg.main(args) == 1


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-01")
def test_transitive_gpl_dependency_fails(tmp_path: Path) -> None:
    make_dist(tmp_path, "top", expression="MIT", requires=["middle"])
    make_dist(tmp_path, "middle", expression="BSD-3-Clause", requires=["bottom>=2"])
    make_dist(tmp_path, "bottom", expression="GPL-3.0-only")
    report = check(tmp_path, ["top"])
    assert report.failed
    assert verdicts(report) == {"top": "ok", "middle": "ok", "bottom": "fail"}
    assert {e.name: e.required_by for e in report.entries}["bottom"] == "middle"


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-01")
def test_inactive_markers_and_extras_are_not_followed(tmp_path: Path) -> None:
    make_dist(
        tmp_path,
        "top",
        expression="MIT",
        requires=['gplextra; extra == "docs"', 'gplold; python_version < "3.0"'],
    )
    report = check(tmp_path, ["top"])
    assert not report.failed
    assert verdicts(report) == {"top": "ok"}


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-01")
def test_requested_extra_is_followed(tmp_path: Path) -> None:
    make_dist(tmp_path, "top", expression="MIT", requires=['gplextra; extra == "docs"'])
    make_dist(tmp_path, "gplextra", expression="GPL-3.0-only")
    assert check(tmp_path, ["top[docs]"]).failed


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-01")
def test_missing_dependency_fails(tmp_path: Path) -> None:
    report = check(tmp_path, ["not-installed"])
    assert report.failed
    assert report.missing == ("core: not-installed (required by pyproject.toml) is not installed",)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("expression", "category"),
    [
        ("MIT", lg.Category.PERMISSIVE),
        ("Apache-2.0 OR BSD-2-Clause", lg.Category.PERMISSIVE),
        ("MIT OR GPL-3.0-only", lg.Category.PERMISSIVE),
        ("MIT AND GPL-3.0-only", lg.Category.STRONG_COPYLEFT),
        ("(MIT OR GPL-2.0-only) AND LGPL-2.1-only", lg.Category.WEAK_COPYLEFT),
        ("GPL-2.0-or-later WITH Classpath-exception-2.0", lg.Category.STRONG_COPYLEFT),
        ("LGPL-3.0-or-later", lg.Category.WEAK_COPYLEFT),
        ("MPL-2.0", lg.Category.WEAK_COPYLEFT),
        ("LicenseRef-Proprietary", lg.Category.UNKNOWN),
        ("MIT AND", lg.Category.UNKNOWN),
        ("(MIT", lg.Category.UNKNOWN),
        ("", lg.Category.UNKNOWN),
    ],
)
def test_expression_classification(expression: str, category: lg.Category) -> None:
    assert lg.classify_expression(expression) is category


@pytest.mark.unit
@pytest.mark.parametrize(
    ("licence", "classifiers", "category", "source"),
    [
        ("BSD", (), lg.Category.PERMISSIVE, "License"),
        ("GNU GPL v3", (), lg.Category.STRONG_COPYLEFT, "License"),
        ("GNU Lesser General Public License", (), lg.Category.WEAK_COPYLEFT, "License"),
        (
            None,
            ("License :: OSI Approved :: GNU General Public License v3 (GPLv3)",),
            lg.Category.STRONG_COPYLEFT,
            "classifiers",
        ),
        (
            None,
            (
                "License :: OSI Approved :: Apache Software License",
                "License :: OSI Approved :: GNU General Public License v2 (GPLv2)",
            ),
            lg.Category.STRONG_COPYLEFT,
            "classifiers",
        ),
        (
            "Long licence text\nwith several lines mentioning the GPL",
            ("License :: OSI Approved :: MIT License",),
            lg.Category.PERMISSIVE,
            "classifiers",
        ),
        ("Some custom terms", (), lg.Category.UNKNOWN, "none"),
        (None, (), lg.Category.UNKNOWN, "none"),
    ],
)
def test_metadata_fallbacks(
    tmp_path: Path,
    licence: str | None,
    classifiers: tuple[str, ...],
    category: lg.Category,
    source: str,
) -> None:
    # Multi-line License fields are written as RFC 822 continuation lines.
    text = licence.replace("\n", "\n        ") if licence else None
    make_dist(tmp_path, "pkg", licence=text, classifiers=classifiers)
    (info,) = (lg.licence_of(d) for d in lg.metadata.distributions(path=[str(tmp_path)]))
    assert (info.category, info.source) == (category, source)


@pytest.mark.unit
@pytest.mark.parametrize("expression", ["LGPL-2.1-or-later", "MPL-2.0"])
def test_unreviewed_weak_copyleft_core_dependency_fails(tmp_path: Path, expression: str) -> None:
    # Decision 0002 as amended by the owner (2026-11-15).
    make_dist(tmp_path, "lesser", expression=expression)
    report = check(tmp_path, ["lesser"])
    assert report.failed
    assert verdicts(report) == {"lesser": "fail"}


def _weak_override(tmp_path: Path, groups: str) -> dict[lg.NormalizedName, lg.Override]:
    path = tmp_path / "overrides.toml"
    path.write_text(
        "[package.lesser]\n"
        'licence = "MPL-2.0"\n'
        'category = "weak_copyleft"\n'
        f"allowed_groups = {groups}\n"
        'reason = "used unmodified; notice shipped"\n',
        encoding="utf-8",
    )
    return lg.load_overrides(path)


@pytest.mark.unit
def test_reviewed_weak_copyleft_core_dependency_warns(tmp_path: Path) -> None:
    site = tmp_path / "site"
    make_dist(site, "lesser", expression="MPL-2.0")
    report = lg.check({"core": ["lesser"]}, [str(site)], _weak_override(tmp_path, '["core"]'))
    assert not report.failed
    assert verdicts(report) == {"lesser": "warn"}
    assert report.entries[0].note.startswith("reviewed override")


@pytest.mark.unit
def test_weak_copyleft_override_for_another_group_does_not_apply(tmp_path: Path) -> None:
    site = tmp_path / "site"
    make_dist(site, "lesser", expression="MPL-2.0")
    report = lg.check({"core": ["lesser"]}, [str(site)], _weak_override(tmp_path, '["build"]'))
    assert report.failed


@pytest.mark.unit
def test_unknown_licence_fails(tmp_path: Path) -> None:
    make_dist(tmp_path, "mystery", licence="See website")
    assert check(tmp_path, ["mystery"]).failed


def _build_override(tmp_path: Path) -> dict[lg.NormalizedName, lg.Override]:
    path = tmp_path / "overrides.toml"
    path.write_text(
        "[package.Freezer_Tool]\n"
        'licence = "GPL-2.0-or-later WITH bootloader exception"\n'
        'category = "strong_copyleft"\n'
        'allowed_groups = ["build"]\n'
        'reason = "exception permits distributing bundles"\n',
        encoding="utf-8",
    )
    return lg.load_overrides(path)


@pytest.mark.unit
@pytest.mark.req("CONV-12.7-05")
def test_reviewed_build_tool_passes_in_build_group(tmp_path: Path) -> None:
    site = tmp_path / "site"
    make_dist(site, "freezer-tool", expression="GPL-2.0-or-later")
    report = lg.check({"build": ["freezer-tool"]}, [str(site)], _build_override(tmp_path))
    assert not report.failed
    assert report.entries[0].note.startswith("reviewed override")


@pytest.mark.unit
@pytest.mark.req("CONV-12.7-05")
@pytest.mark.req("CONV-15.1-01")
def test_reviewed_build_tool_still_fails_in_core(tmp_path: Path) -> None:
    site = tmp_path / "site"
    make_dist(site, "freezer-tool", expression="GPL-2.0-or-later")
    report = lg.check({"core": ["freezer-tool"]}, [str(site)], _build_override(tmp_path))
    assert report.failed


@pytest.mark.unit
@pytest.mark.req("CONV-12.7-05")
def test_unreviewed_gpl_build_tool_fails(tmp_path: Path) -> None:
    make_dist(tmp_path, "freezer-tool", expression="GPL-2.0-or-later")
    assert lg.check({"build": ["freezer-tool"]}, [str(tmp_path)]).failed


@pytest.mark.unit
def test_incomplete_override_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "overrides.toml"
    path.write_text('[package.x]\nlicence = "MIT"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="package 'x' override"):
        lg.load_overrides(path)


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-05")
def test_inventory_is_written_and_deterministic(tmp_path: Path) -> None:
    site = tmp_path / "site"
    make_dist(site, "zeta", expression="MIT", requires=["alpha"])
    make_dist(site, "alpha", expression="LGPL-3.0-only")
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "demo"\ndependencies = ["zeta"]\n', encoding="utf-8")
    overrides = tmp_path / "overrides.toml"
    overrides.write_text(
        '[package.alpha]\nlicence = "LGPL-3.0-only"\ncategory = "weak_copyleft"\n'
        'allowed_groups = ["core"]\nreason = "reviewed"\n',
        encoding="utf-8",
    )
    inventory = tmp_path / "out" / "licences.md"
    args = ["--pyproject", str(pyproject), "--path", str(site), "--inventory", str(inventory)]
    args += ["--overrides", str(overrides), "--no-lock"]
    assert lg.main(args) == 0
    first = inventory.read_text(encoding="utf-8")
    assert lg.main(args) == 0
    assert inventory.read_text(encoding="utf-8") == first
    rows = [line for line in first.splitlines() if line.startswith("| core |")]
    assert [row.split(" | ")[1] for row in rows] == ["alpha", "zeta"]
    assert "| warn |" in rows[0]


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-01")
@pytest.mark.req("CONV-12.7-05")
def test_project_environment_passes(core_dependency: Callable[[str], Any]) -> None:
    # The real pyproject.toml, overrides and installed environment. The build
    # group is checked only if the freeze extra is installed. A declared core
    # dependency that is not installed fails the guard; that blocks the stage
    # gate (--require-reference) rather than the fast loop.
    core_dependency("pyarrow")
    try:
        lg.metadata.distribution("pyinstaller")
        args = ["--build"]
    except lg.metadata.PackageNotFoundError:
        args = []
    assert lg.main(args) == 0


def write_lock(path: Path, packages: dict[str, str | None]) -> Path:
    """Write a minimal uv.lock; a package whose version is None has a dynamic version."""
    blocks = ["version = 1", 'requires-python = "==3.12.*"']
    for name, version in packages.items():
        blocks.append(f'\n[[package]]\nname = "{name}"')
        if version is not None:
            blocks.append(f'version = "{version}"')
    path.write_text("\n".join(blocks) + "\n", encoding="utf-8")
    return path


def lock_cli(tmp_path: Path, lock_args: Sequence[str]) -> int:
    site = tmp_path / "site"
    if not site.exists():
        make_dist(site, "okpkg", version="2.3.1", expression="MIT")
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "demo"\ndependencies = ["okpkg"]\n', encoding="utf-8")
    args = ["--pyproject", str(pyproject), "--path", str(site), "--overrides", str(tmp_path / "x")]
    return lg.main([*args, *lock_args])


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-05")
def test_lock_matching_the_installed_set_passes(tmp_path: Path) -> None:
    # Lock names are normalised (PEP 503): "OKPKG" and "okpkg" are one distribution.
    # The project itself (dynamic version) and a package held only for another
    # platform (installed nowhere here) do not matter.
    lock = write_lock(tmp_path / "uv.lock", {"OKPKG": "2.3.1", "demo": None, "pywin32": "311"})
    assert lock_cli(tmp_path, ["--lock", str(lock)]) == 0


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-05")
def test_lock_is_found_next_to_pyproject_by_default(tmp_path: Path) -> None:
    assert lock_cli(tmp_path, []) == 1  # no uv.lock there: a missing lock fails
    write_lock(tmp_path / "uv.lock", {"okpkg": "2.3.1"})
    assert lock_cli(tmp_path, []) == 0


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-05")
def test_installed_version_that_differs_from_the_lock_fails(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    lock = write_lock(tmp_path / "uv.lock", {"okpkg": "2.3.0"})
    assert lock_cli(tmp_path, ["--lock", str(lock)]) == 1
    out = capsys.readouterr().out
    assert "okpkg is 2.3.1 here but the lock file says 2.3.0" in out


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-05")
def test_installed_package_missing_from_the_lock_fails(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    lock = write_lock(tmp_path / "uv.lock", {"another": "1.0"})
    assert lock_cli(tmp_path, ["--lock", str(lock)]) == 1
    assert "okpkg 2.3.1 is installed but not in the lock file" in capsys.readouterr().out


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-05")
def test_unreadable_lock_fails_and_names_the_file(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    bad = tmp_path / "uv.lock"
    bad.write_text("this is = not [valid", encoding="utf-8")
    assert lock_cli(tmp_path, ["--lock", str(bad)]) == 1
    assert str(bad) in capsys.readouterr().out
    bad.write_text("version = 1\n", encoding="utf-8")  # valid TOML, but not a lock file
    assert lock_cli(tmp_path, ["--lock", str(bad)]) == 1


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-05")
def test_no_lock_skips_the_check(tmp_path: Path) -> None:
    assert lock_cli(tmp_path, ["--no-lock"]) == 0


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-05")
def test_lock_problems_appear_in_the_inventory(tmp_path: Path) -> None:
    lock = write_lock(tmp_path / "uv.lock", {"okpkg": "9.9"})
    inventory = tmp_path / "inv.md"
    assert lock_cli(tmp_path, ["--lock", str(lock), "--inventory", str(inventory)]) == 1
    text = inventory.read_text(encoding="utf-8")
    assert "## Differs from the lock file" in text and "the lock file says 9.9" in text


def write_npm_lock(path: Path, packages: dict[str, dict[str, object]]) -> Path:
    text = json.dumps({"lockfileVersion": 3, "packages": {"": {"name": "viewer"}, **packages}})
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.unit
@pytest.mark.req("CONV-15.1-01")
def test_npm_packages_are_judged_by_group(tmp_path: Path) -> None:
    lock = write_npm_lock(
        tmp_path / "package-lock.json",
        {
            "node_modules/a": {"version": "1.0.0", "license": "MIT"},
            "node_modules/a/node_modules/@s/b": {"version": "2.0.0", "license": "GPL-3.0-only"},
            "node_modules/tool": {"version": "3.0.0", "license": "MPL-2.0", "dev": True},
            "node_modules/none": {"version": "4.0.0"},
        },
    )
    reviewed = lg.Override("MPL-2.0", lg.Category.WEAK_COPYLEFT, frozenset({"viewer-build"}), "r")
    found = {
        e.name: (e.group, e.verdict)
        for e in lg.npm_entries(lock, {lg.canonicalize_name("tool"): reviewed})
    }
    assert found == {
        "a": ("viewer", "ok"),
        "@s/b": ("viewer", "fail"),
        "none": ("viewer", "fail"),
        "tool": ("viewer-build", "warn"),
    }


@pytest.mark.unit
def test_npm_override_for_tests_does_not_allow_shipping(tmp_path: Path) -> None:
    lock = write_npm_lock(
        tmp_path / "package-lock.json",
        {"node_modules/tool": {"version": "3.0.0", "license": "MPL-2.0"}},
    )
    reviewed = lg.Override("MPL-2.0", lg.Category.WEAK_COPYLEFT, frozenset({"viewer-build"}), "r")
    (entry,) = lg.npm_entries(lock, {lg.canonicalize_name("tool"): reviewed})
    assert (entry.group, entry.verdict) == ("viewer", "fail")


@pytest.mark.unit
def test_unreadable_npm_lock_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(lg.LockError, match="package-lock"):
        lg.npm_entries(tmp_path / "package-lock.json")
