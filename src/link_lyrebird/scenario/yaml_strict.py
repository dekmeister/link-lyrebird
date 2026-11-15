"""A strict YAML reader for scenario files (decision 0006).

Plain YAML 1.1, as implemented by PyYAML's default loaders, turns many
innocent-looking values into something else: ``NO`` becomes ``False``,
``12:30`` becomes 750, ``010`` becomes 8 and ``2026-01-01T00:00:00Z`` becomes
a ``datetime``. It also keeps the last of two duplicate keys without a word.
For an analysis input each of those is a silent error, so this reader accepts
a smaller language:

- Plain scalars resolve as in the YAML 1.2 core schema, restricted to:
  null (``null``, ``Null``, ``NULL``, ``~`` or empty), booleans (``true``,
  ``True``, ``TRUE``, ``false``, ``False``, ``FALSE``), decimal integers and
  decimal floats. Everything else, including timestamps, ``yes``/``no``,
  octal, hexadecimal, sexagesimal, ``.inf`` and ``.nan``, stays a string, and
  the schema decides whether a string is acceptable.
- Mapping keys must be strings and must be unique within their mapping.
- Explicit tags other than the standard ``!!str``, ``!!int``, ``!!float``,
  ``!!bool``, ``!!null``, ``!!seq`` and ``!!map`` are rejected.
- Anchors and aliases are allowed; a recursive alias is an error.
- The file holds exactly one document.

PyYAML is used only to parse the text into a node tree. Python values are
built from the nodes here, so no PyYAML constructor runs. The reader also
records the line of every key and sequence item, so errors found later can
point at the line in the file.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from yaml.composer import Composer
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode
from yaml.parser import Parser
from yaml.reader import Reader
from yaml.resolver import BaseResolver
from yaml.scanner import Scanner

from link_lyrebird.scenario.errors import Issue, ScenarioYamlError

KeyPath = tuple[str | int, ...]

_TAG_STR = "tag:yaml.org,2002:str"
_TAG_INT = "tag:yaml.org,2002:int"
_TAG_FLOAT = "tag:yaml.org,2002:float"
_TAG_BOOL = "tag:yaml.org,2002:bool"
_TAG_NULL = "tag:yaml.org,2002:null"
_TAG_SEQ = "tag:yaml.org,2002:seq"
_TAG_MAP = "tag:yaml.org,2002:map"
_ALLOWED_TAGS = frozenset(
    {_TAG_STR, _TAG_INT, _TAG_FLOAT, _TAG_BOOL, _TAG_NULL, _TAG_SEQ, _TAG_MAP}
)

_NULL = re.compile(r"^(?:~|null|Null|NULL|)$")
_BOOL = re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$")
_INT = re.compile(r"^[-+]?[0-9]+$")
_FLOAT = re.compile(r"^[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?$")


class _StrictResolver(BaseResolver):
    """Resolves plain scalars with the restricted YAML 1.2 core rules above."""

    yaml_implicit_resolvers: dict[Any, Any] = {}  # noqa: RUF012 (PyYAML's registry)


_StrictResolver.add_implicit_resolver(_TAG_NULL, _NULL, ["~", "n", "N", ""])
_StrictResolver.add_implicit_resolver(_TAG_BOOL, _BOOL, list("tTfF"))
_StrictResolver.add_implicit_resolver(_TAG_INT, _INT, list("-+0123456789"))
_StrictResolver.add_implicit_resolver(_TAG_FLOAT, _FLOAT, list("-+.0123456789"))


class _NodeLoader(Reader, Scanner, Parser, Composer, _StrictResolver):
    """Parses text into a node tree; constructs no Python objects."""

    def __init__(self, stream: str) -> None:
        Reader.__init__(self, stream)
        Scanner.__init__(self)
        Parser.__init__(self)
        Composer.__init__(self)
        _StrictResolver.__init__(self)


@dataclass(frozen=True)
class YamlDocument:
    """A parsed document and the line of each key path in it."""

    data: Any
    lines: dict[KeyPath, int] = field(default_factory=dict)

    def line_for(self, path: KeyPath) -> int | None:
        """Return the line of the longest prefix of ``path`` that has one."""
        for end in range(len(path), -1, -1):
            line = self.lines.get(path[:end])
            if line is not None:
                return line
        return None


def format_key_path(path: KeyPath) -> str:
    """Format a key path as ``platforms[0].antennas[1].radio``."""
    text = ""
    for part in path:
        text += f"[{part}]" if isinstance(part, int) else (f".{part}" if text else part)
    return text


class _Builder:
    """Builds Python values from nodes, collecting every problem found."""

    def __init__(self) -> None:
        self.issues: list[Issue] = []
        self.lines: dict[KeyPath, int] = {}
        self._active: set[int] = set()

    def problem(self, path: KeyPath, message: str, node: Node) -> None:
        self.issues.append(Issue(format_key_path(path), message, node.start_mark.line + 1))

    def build(self, node: Node, path: KeyPath) -> Any:
        self.lines.setdefault(path, node.start_mark.line + 1)
        if node.tag not in _ALLOWED_TAGS:
            self.problem(path, f"YAML tag {node.tag!r} is not allowed", node)
            return None
        if id(node) in self._active:
            self.problem(path, "recursive alias", node)
            return None
        if isinstance(node, ScalarNode):
            return self._scalar(node, path)
        self._active.add(id(node))
        try:
            if isinstance(node, SequenceNode):
                if node.tag != _TAG_SEQ:
                    self.problem(path, f"a sequence cannot have the tag {node.tag!r}", node)
                return [self.build(item, (*path, index)) for index, item in enumerate(node.value)]
            if isinstance(node, MappingNode):
                if node.tag != _TAG_MAP:
                    self.problem(path, f"a mapping cannot have the tag {node.tag!r}", node)
                return self._mapping(node, path)
        finally:
            self._active.discard(id(node))
        self.problem(path, "unsupported YAML node", node)  # pragma: no cover (PyYAML has 3 kinds)
        return None  # pragma: no cover

    def _scalar(self, node: ScalarNode, path: KeyPath) -> Any:
        value = str(node.value)
        tag = node.tag
        if tag == _TAG_STR:
            return value
        if tag == _TAG_NULL and _NULL.match(value):
            return None
        if tag == _TAG_BOOL and _BOOL.match(value):
            return value.lower() == "true"
        if tag == _TAG_INT and _INT.match(value):
            return int(value, 10)
        if tag == _TAG_FLOAT and (_FLOAT.match(value) or _INT.match(value)):
            return float(value)
        self.problem(path, f"{value!r} is not a valid {tag.rsplit(':', 1)[-1]}", node)
        return None

    def _mapping(self, node: MappingNode, path: KeyPath) -> dict[str, Any]:
        result: dict[str, Any] = {}
        first_line: dict[str, int] = {}
        for key_node, value_node in node.value:
            line = key_node.start_mark.line + 1
            if not (isinstance(key_node, ScalarNode) and key_node.tag == _TAG_STR):
                shown = key_node.value if isinstance(key_node, ScalarNode) else "a collection"
                self.problem(path, f"mapping keys must be text, got {shown!r}", key_node)
                continue
            key = str(key_node.value)
            child = (*path, key)
            if key in first_line:
                self.problem(
                    child,
                    f"duplicate key {key!r} (first defined on line {first_line[key]})",
                    key_node,
                )
                continue
            first_line[key] = line
            self.lines.setdefault(child, line)
            result[key] = self.build(value_node, child)
        return result


def iter_key_paths(data: Any, path: KeyPath = ()) -> Iterator[KeyPath]:
    """Yield every key path in built data, depth first (used in tests)."""
    yield path
    if isinstance(data, dict):
        for key, value in data.items():
            yield from iter_key_paths(value, (*path, key))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            yield from iter_key_paths(value, (*path, index))


def load_strict_yaml(text: str, source: Path | None = None) -> YamlDocument:
    """Parse one YAML document with the strict rules in this module.

    Raises :class:`ScenarioYamlError` with the line of each problem.
    """
    loader = _NodeLoader(text)
    try:
        root = loader.get_single_node()
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark or exc.context_mark
        line = mark.line + 1 if mark is not None else None
        problem = " ".join(part for part in (exc.context, exc.problem) if part)
        raise ScenarioYamlError(source, [Issue("", f"YAML error: {problem}", line)]) from exc
    except yaml.YAMLError as exc:  # pragma: no cover (PyYAML raises marked errors when parsing)
        raise ScenarioYamlError(source, [Issue("", f"YAML error: {exc}")]) from exc
    finally:
        loader.dispose()
    if root is None:
        raise ScenarioYamlError(source, [Issue("", "the file holds no YAML document")])
    builder = _Builder()
    data = builder.build(root, ())
    if builder.issues:
        raise ScenarioYamlError(source, builder.issues)
    return YamlDocument(data=data, lines=builder.lines)
