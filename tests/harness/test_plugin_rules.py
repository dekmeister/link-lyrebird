"""Rules enforced by the project pytest plugin (PLAN.md, "Test strategy")."""

import json

import pytest


@pytest.mark.unit
def test_missing_class_marker_is_a_collection_error(plugin_pytester: pytest.Pytester) -> None:
    plugin_pytester.makepyfile("def test_unmarked():\n    pass\n")
    result = plugin_pytester.runpytest_subprocess()
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*test_unmarked*no test-class marker*"])


@pytest.mark.unit
@pytest.mark.parametrize(
    ("req_id", "message"),
    [
        ("CONV-9-99", "*not in the requirement registry*"),
        ("conv-1-1", "*malformed requirement identifier*"),
    ],
)
def test_bad_requirement_is_a_collection_error(
    plugin_pytester: pytest.Pytester, req_id: str, message: str
) -> None:
    plugin_pytester.makepyfile(
        f"import pytest\n\n@pytest.mark.unit\n@pytest.mark.req({req_id!r})\n"
        "def test_x():\n    pass\n"
    )
    result = plugin_pytester.runpytest_subprocess()
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines([message])


@pytest.mark.unit
def test_known_requirement_is_accepted(plugin_pytester: pytest.Pytester) -> None:
    plugin_pytester.makepyfile(
        "import pytest\n\n@pytest.mark.unit\n@pytest.mark.req('CONV-1-01')\n"
        "def test_x():\n    pass\n"
    )
    plugin_pytester.runpytest_subprocess().assert_outcomes(passed=1)


@pytest.mark.unit
def test_unregistered_marker_is_rejected(plugin_pytester: pytest.Pytester) -> None:
    plugin_pytester.makepyfile(
        "import pytest\n\n@pytest.mark.unit\n@pytest.mark.unitt\ndef test_x():\n    pass\n"
    )
    result = plugin_pytester.runpytest_subprocess("--strict-markers")
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*'unitt' not found*"])


_NEEDS_REFERENCE = (
    "import pytest\n\n@pytest.mark.reference\n"
    "@pytest.mark.needs_reference('GeographicLib test set')\ndef test_r():\n    pass\n"
)


@pytest.mark.unit
def test_needs_reference_skips_by_default(plugin_pytester: pytest.Pytester) -> None:
    plugin_pytester.makepyfile(_NEEDS_REFERENCE)
    result = plugin_pytester.runpytest_subprocess("-rs")
    result.assert_outcomes(skipped=1)
    result.stdout.fnmatch_lines(["*reference data missing: GeographicLib test set*"])


@pytest.mark.unit
def test_needs_reference_fails_when_required(plugin_pytester: pytest.Pytester) -> None:
    plugin_pytester.makepyfile(_NEEDS_REFERENCE)
    result = plugin_pytester.runpytest_subprocess("--require-reference")
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["*--require-reference*GeographicLib test set*"])


_REFERENCE_FILE = (
    "import pytest\n\n@pytest.mark.reference\ndef test_r(reference_data):\n"
    "    path = reference_data.path('itu/p528.csv', source='ITU-R P.528 data files')\n"
    "    assert path.read_text() == 'data'\n"
)


@pytest.mark.unit
def test_absent_reference_file_skips_then_fails_when_required(
    plugin_pytester: pytest.Pytester,
) -> None:
    plugin_pytester.makepyfile(_REFERENCE_FILE)
    result = plugin_pytester.runpytest_subprocess("-rs")
    result.assert_outcomes(skipped=1)
    result.stdout.fnmatch_lines(["*p528.csv (obtain from: ITU-R P.528 data files)*"])
    plugin_pytester.runpytest_subprocess("--require-reference").assert_outcomes(failed=1)


@pytest.mark.unit
def test_present_reference_file_is_used(plugin_pytester: pytest.Pytester) -> None:
    plugin_pytester.makepyfile(_REFERENCE_FILE)
    target = plugin_pytester.path / "reference_data" / "itu"
    target.mkdir(parents=True)
    (target / "p528.csv").write_text("data")
    plugin_pytester.runpytest_subprocess("--require-reference").assert_outcomes(passed=1)


@pytest.mark.unit
def test_frozen_tests_skip_without_executable(plugin_pytester: pytest.Pytester) -> None:
    plugin_pytester.makepyfile(
        "import pytest\n\n@pytest.mark.frozen\ndef test_f(frozen_exe):\n    pass\n"
    )
    result = plugin_pytester.runpytest_subprocess("-rs")
    result.assert_outcomes(skipped=1)
    result.stdout.fnmatch_lines(["*no executable given*"])


@pytest.mark.unit
def test_requirement_report_records_outcomes(plugin_pytester: pytest.Pytester) -> None:
    plugin_pytester.makepyfile(
        "import pytest\n\n"
        "@pytest.mark.unit\n@pytest.mark.req('CONV-1-01')\ndef test_pass():\n    pass\n\n"
        "@pytest.mark.unit\n@pytest.mark.req('CONV-1-01')\ndef test_fail():\n    assert False\n\n"
        "@pytest.mark.construct\ndef test_skip():\n    pytest.skip('later')\n"
    )
    report_path = plugin_pytester.path / "out" / "req.json"
    plugin_pytester.runpytest_subprocess(f"--req-report={report_path}")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    outcomes = {t["nodeid"].split("::")[-1]: t for t in report["tests"]}
    assert outcomes["test_pass"]["outcome"] == "passed"
    assert outcomes["test_fail"]["outcome"] == "failed"
    assert outcomes["test_skip"]["outcome"] == "skipped"
    assert outcomes["test_pass"]["requirements"] == ["CONV-1-01"]
    assert outcomes["test_skip"]["classes"] == ["construct"]
