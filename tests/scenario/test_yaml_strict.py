"""Strict YAML reading (Stage 1; decision 0006).

Expected values follow from the rules in the module docstring: the YAML 1.2
core schema restricted to null, booleans, decimal integers and decimal floats.
Each case where PyYAML's YAML 1.1 loader would give something else is noted.
"""

from typing import Any

import pytest

from link_lyrebird.scenario import ScenarioYamlError
from link_lyrebird.scenario.yaml_strict import load_strict_yaml


def value_of(scalar: str) -> Any:
    return load_strict_yaml(f"key: {scalar}\n").data["key"]


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-04")
@pytest.mark.parametrize(
    ("scalar", "expected"),
    [
        ("null", None),
        ("~", None),
        ("", None),
        ("true", True),
        ("False", False),
        ("42", 42),
        ("-7", -7),
        ("010", 10),  # YAML 1.1: octal 8
        ("1.5", 1.5),
        ("-2.5e3", -2500.0),
        (".5", 0.5),
        ("12:30", "12:30"),  # YAML 1.1: sexagesimal 750
        ("yes", "yes"),  # YAML 1.1: True
        ("NO", "NO"),  # YAML 1.1: False
        ("on", "on"),  # YAML 1.1: True
        ("2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),  # YAML 1.1: datetime
        ("2026-01-01", "2026-01-01"),  # YAML 1.1: date
        ("0x1F", "0x1F"),  # YAML 1.1: 31
        ("0o17", "0o17"),
        ("1_000", "1_000"),  # YAML 1.1: 1000
        (".inf", ".inf"),  # stays text; the schema rejects it
        (".nan", ".nan"),
        ("'42'", "42"),  # quoted: always text
        ("'true'", "true"),
        ("!!str 5", "5"),
        ("!!float 5", 5.0),
        ("1.35 GHz", "1.35 GHz"),
    ],
)
def test_scalar_resolution(scalar: str, expected: Any) -> None:
    value = value_of(scalar)
    assert value == expected
    assert type(value) is type(expected)


@pytest.mark.unit
@pytest.mark.req("CONV-9.1-04")
def test_duplicate_key_is_an_error_with_both_lines() -> None:
    text = "a: 1\nb:\n  c: 2\n  c: 3\n"
    with pytest.raises(ScenarioYamlError) as info:
        load_strict_yaml(text)
    (issue,) = info.value.issues
    assert issue.location == "b.c"
    assert issue.line == 4
    assert "duplicate key 'c' (first defined on line 3)" in issue.message


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("1: a\n", "mapping keys must be text, got '1'"),
        ("true: a\n", "mapping keys must be text"),
        ("? [a, b]\n: c\n", "mapping keys must be text, got 'a collection'"),
        ("a: !!timestamp 2026-01-01\n", "YAML tag 'tag:yaml.org,2002:timestamp' is not allowed"),
        ("a: !!python/object:os.system x\n", "is not allowed"),
        ("a: !custom x\n", "YAML tag '!custom' is not allowed"),
        ("a: !!int x\n", "'x' is not a valid int"),
        ("a: !!str [1]\n", "a sequence cannot have the tag"),
        ("a: !!seq {b: 1}\n", "a mapping cannot have the tag"),
        ("a: &x [1, *x]\n", "recursive alias"),
    ],
)
def test_rejected_constructs(text: str, message: str) -> None:
    with pytest.raises(ScenarioYamlError, match=message):
        load_strict_yaml(text)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "message", "line"),
    [
        ("a: 1\n---\nb: 2\n", "expected a single document", 2),
        ("a: [1, 2\nb: 3\n", "YAML error", 2),
        ("a:\n  - 1\n - 2\n", "YAML error", 3),
    ],
)
def test_syntax_errors_name_the_line(text: str, message: str, line: int) -> None:
    with pytest.raises(ScenarioYamlError, match=message) as info:
        load_strict_yaml(text)
    assert info.value.issues[0].line == line


@pytest.mark.unit
@pytest.mark.parametrize("text", ["", "# only a comment\n"])
def test_empty_document_is_an_error(text: str) -> None:
    with pytest.raises(ScenarioYamlError, match="no YAML document"):
        load_strict_yaml(text)


@pytest.mark.unit
def test_aliases_are_expanded() -> None:
    data = load_strict_yaml("base: &b {x: 1 m}\ncopy: *b\n").data
    assert data == {"base": {"x": "1 m"}, "copy": {"x": "1 m"}}


@pytest.mark.unit
def test_merge_key_is_an_ordinary_key() -> None:
    # YAML 1.1 merge keys are not supported; "<<" stays a key and the schema
    # rejects it as unknown.
    data = load_strict_yaml("base: &b {x: 1}\nother:\n  <<: *b\n").data
    assert data["other"] == {"<<": {"x": 1}}


@pytest.mark.unit
def test_lines_of_keys_and_items() -> None:
    doc = load_strict_yaml("a: 1\nb:\n  - x: 2\n    y: 3\n  - 4\n")
    assert doc.lines[("a",)] == 1
    assert doc.lines[("b",)] == 2
    assert doc.lines[("b", 0)] == 3
    assert doc.lines[("b", 0, "y")] == 4
    assert doc.lines[("b", 1)] == 5
    assert doc.line_for(("b", 0, "y", "missing")) == 4
    assert doc.line_for(("zzz",)) == 1
