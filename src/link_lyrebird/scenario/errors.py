"""Error types for scenario loading.

Every error names the scenario file and, for each problem, the key path
(``links[0].frequency``) and the line in the file when it is known.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Issue:
    """One problem found while loading a scenario."""

    location: str
    """Key path in the scenario, for example ``platforms[0].antennas[1].radio``; empty
    for the whole document."""
    message: str
    line: int | None = None
    """One-based line number in the scenario file, when known."""

    def format(self, source: Path | None) -> str:
        where = str(source) if source is not None else "<scenario>"
        if self.line is not None:
            where += f":{self.line}"
        if self.location:
            return f"{where}: {self.location}: {self.message}"
        return f"{where}: {self.message}"


class ScenarioError(Exception):
    """Base class: a scenario could not be loaded."""

    def __init__(self, source: Path | None, issues: Sequence[Issue]) -> None:
        if not issues:
            raise ValueError("a ScenarioError needs at least one issue")
        self.source = source
        self.issues: tuple[Issue, ...] = tuple(issues)
        super().__init__("\n".join(issue.format(source) for issue in self.issues))


class ScenarioFileError(ScenarioError):
    """The scenario file cannot be read (missing, unreadable or not UTF-8)."""


class ScenarioYamlError(ScenarioError):
    """The file is not valid YAML in the accepted subset (syntax, duplicate keys, tags)."""


class ScenarioVersionError(ScenarioError):
    """``schema_version`` is missing or names a version this software does not read."""


class ScenarioSchemaError(ScenarioError):
    """The document does not match the schema: unknown or missing keys, wrong types,
    missing or wrong units, values out of range."""


class ScenarioReferenceError(ScenarioError):
    """The document is well formed but inconsistent: duplicate identifiers, references
    to antennas that do not exist, or a link whose radios cannot form a budget."""
