"""Scenario files: strict YAML reading, schema and validation."""

from link_lyrebird.scenario.errors import (
    Issue,
    ScenarioError,
    ScenarioFileError,
    ScenarioReferenceError,
    ScenarioSchemaError,
    ScenarioVersionError,
    ScenarioYamlError,
)
from link_lyrebird.scenario.loader import Scenario, load_scenario, load_scenario_text
from link_lyrebird.scenario.schema import SCHEMA_VERSION, ScenarioDocument

__all__ = [
    "SCHEMA_VERSION",
    "Issue",
    "Scenario",
    "ScenarioDocument",
    "ScenarioError",
    "ScenarioFileError",
    "ScenarioReferenceError",
    "ScenarioSchemaError",
    "ScenarioVersionError",
    "ScenarioYamlError",
    "load_scenario",
    "load_scenario_text",
]
