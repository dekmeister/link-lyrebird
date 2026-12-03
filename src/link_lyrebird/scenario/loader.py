"""Load and validate a scenario file (design doc section 9).

:func:`load_scenario` reads the file, parses it with the strict YAML rules,
checks the schema version, validates it against the schema and then checks
that the document is consistent. Each step raises its own
:class:`~link_lyrebird.scenario.errors.ScenarioError` subclass, and every problem
names the file, the key path and the line.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from link_lyrebird.scenario.errors import (
    Issue,
    ScenarioFileError,
    ScenarioReferenceError,
    ScenarioSchemaError,
    ScenarioVersionError,
)
from link_lyrebird.scenario.schema import (
    SCHEMA_VERSION,
    Antenna,
    Link,
    ModelSelection,
    Platform,
    ScenarioDocument,
)
from link_lyrebird.scenario.yaml_strict import (
    KeyPath,
    YamlDocument,
    format_key_path,
    load_strict_yaml,
)


@dataclass(frozen=True)
class Scenario:
    """A validated scenario.

    ``source`` is the absolute path of the scenario file and ``text`` its
    content exactly as read, for the run manifest. All paths inside
    ``document`` are absolute, resolved against the scenario file's folder.
    """

    source: Path
    text: str
    document: ScenarioDocument

    @property
    def base_dir(self) -> Path:
        return self.source.parent

    def antenna(self, ref: str) -> tuple[Platform, Antenna]:
        """Return the platform and antenna named by ``"platform/antenna"``."""
        platform_id, _, antenna_id = ref.partition("/")
        for platform in self.document.platforms:
            if platform.id == platform_id:
                for antenna in platform.antennas:
                    if antenna.id == antenna_id:
                        return platform, antenna
        raise KeyError(f"no antenna {ref!r} in scenario {self.source}")


def load_scenario(path: Path | str) -> Scenario:
    """Load, validate and check a scenario file.

    Raises a :class:`~link_lyrebird.scenario.errors.ScenarioError` subclass naming
    the file, key path and line of every problem found in the failing step.
    """
    source = Path(path).resolve()
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise ScenarioFileError(
            source, [Issue("", f"cannot read the scenario file: {exc.strerror or exc}")]
        ) from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ScenarioFileError(
            source, [Issue("", f"the scenario file is not UTF-8 text (byte {exc.start})")]
        ) from exc
    return load_scenario_text(text, source)


def load_scenario_text(text: str, source: Path) -> Scenario:
    """Validate scenario text as if read from ``source`` (which fixes relative paths)."""
    source = source.resolve()
    yaml_doc = load_strict_yaml(text, source)
    data = yaml_doc.data
    if not isinstance(data, dict):
        raise ScenarioSchemaError(
            source,
            [Issue("", "the scenario must be a mapping of keys to values", yaml_doc.line_for(()))],
        )
    _check_version(data, yaml_doc, source)
    try:
        document = ScenarioDocument.model_validate(data, context={"base_dir": source.parent})
    except ValidationError as exc:
        raise ScenarioSchemaError(source, _schema_issues(exc, yaml_doc)) from exc
    issues = list(_consistency_issues(document, yaml_doc))
    if issues:
        raise ScenarioReferenceError(source, issues)
    return Scenario(source=source, text=text, document=document)


def _check_version(data: dict[str, Any], yaml_doc: YamlDocument, source: Path) -> None:
    if "schema_version" not in data:
        raise ScenarioVersionError(
            source,
            [
                Issue(
                    "",
                    f"schema_version is missing (this software reads version {SCHEMA_VERSION})",
                    1,
                )
            ],
        )
    version = data["schema_version"]
    if isinstance(version, bool) or version != SCHEMA_VERSION or not isinstance(version, int):
        raise ScenarioVersionError(
            source,
            [
                Issue(
                    "schema_version",
                    f"unsupported schema version {version!r} "
                    f"(this software reads version {SCHEMA_VERSION})",
                    yaml_doc.line_for(("schema_version",)),
                )
            ],
        )


def _data_path(loc: Sequence[int | str], data: Any, keep_last: bool) -> KeyPath:
    """Map a pydantic error location onto the document's key path.

    Pydantic inserts union tags (``"parametric"``, ``"file"``) into locations;
    they are dropped by following the location through the data. With
    ``keep_last`` the final element is kept even though it is not in the data
    (a missing key).
    """
    path: list[str | int] = []
    current = data
    for index, element in enumerate(loc):
        last = index == len(loc) - 1
        in_dict = isinstance(current, dict) and element in current
        in_list = (
            isinstance(current, list) and isinstance(element, int) and 0 <= element < len(current)
        )
        if in_dict or in_list:
            path.append(element)
            current = current[element]
        elif last and keep_last:
            path.append(element)
    return tuple(path)


def _short_repr(value: object, limit: int = 60) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _schema_issues(exc: ValidationError, yaml_doc: YamlDocument) -> list[Issue]:
    issues: list[Issue] = []
    seen: set[tuple[str, str]] = set()
    errors = exc.errors(include_url=False)
    nested = [tuple(error["loc"]) for error in errors]
    for error in errors:
        kind = error["type"]
        loc = tuple(error["loc"])
        if kind == "too_short" and any(
            len(other) > len(loc) and other[: len(loc)] == loc for other in nested
        ):
            # A list whose items failed is also reported as too short; the
            # item errors are the real problem.
            continue
        if kind == "missing":
            path = _data_path(error["loc"], yaml_doc.data, keep_last=True)
            location = format_key_path(path[:-1])
            if isinstance(path[-1], int):
                message = f"missing item at index {path[-1]} (too few values)"
            else:
                message = f"required key {path[-1]!r} is missing"
            line = yaml_doc.line_for(path[:-1])
        elif kind == "extra_forbidden":
            path = _data_path(error["loc"], yaml_doc.data, keep_last=True)
            location = format_key_path(path[:-1])
            message = f"unknown key {path[-1]!r}"
            line = yaml_doc.line_for(path)
        else:
            path = _data_path(error["loc"], yaml_doc.data, keep_last=False)
            location = format_key_path(path)
            message = str(error["msg"]).removeprefix("Value error, ")
            if kind not in ("value_error", "assertion_error") and "input" in error:
                message += f" (got {_short_repr(error['input'])})"
            line = yaml_doc.line_for(path)
        if (location, message) not in seen:
            seen.add((location, message))
            issues.append(Issue(location, message, line))
    return issues


def _duplicates(ids: Iterable[str]) -> list[int]:
    seen: set[str] = set()
    repeated: list[int] = []
    for index, item in enumerate(ids):
        if item in seen:
            repeated.append(index)
        seen.add(item)
    return repeated


def _consistency_issues(doc: ScenarioDocument, yaml_doc: YamlDocument) -> Iterable[Issue]:
    def issue(path: KeyPath, message: str) -> Issue:
        return Issue(format_key_path(path), message, yaml_doc.line_for(path))

    for index in _duplicates(p.id for p in doc.platforms):
        yield issue(
            ("platforms", index, "id"), f"duplicate platform id {doc.platforms[index].id!r}"
        )
    antennas: dict[str, Antenna] = {}
    for p_index, platform in enumerate(doc.platforms):
        for a_index in _duplicates(a.id for a in platform.antennas):
            yield issue(
                ("platforms", p_index, "antennas", a_index, "id"),
                f"duplicate antenna id {platform.antennas[a_index].id!r} "
                f"on platform {platform.id!r}",
            )
        for antenna in platform.antennas:
            antennas.setdefault(f"{platform.id}/{antenna.id}", antenna)
    yield from _datum_issues(doc, issue)
    for index in _duplicates(link.id for link in doc.links):
        yield issue(("links", index, "id"), f"duplicate link id {doc.links[index].id!r}")
    for index, link in enumerate(doc.links):
        yield from _link_issues(index, link, antennas, issue)
        yield from _model_issues(index, link, doc, issue)


# Model-selection keys as written in the scenario -> the ModelSelection field holding them.
SELECTION_KEYS = {
    "time_percent": "time_percent",
    "polarisation": "polarisation",
    "msl_datum": "msl_datum",
    "ground_permittivity": "ground_permittivity",
    "ground_conductivity": "ground_conductivity_s_per_m",
    "location_percent": "location_percent",
    "situation_percent": "situation_percent",
    "climate": "climate",
    "surface_refractivity": "surface_refractivity_n_units",
    "variability_mode": "variability_mode",
    "eliminate_location_variability": "eliminate_location_variability",
    "eliminate_situation_variability": "eliminate_situation_variability",
    "reflecting_surface_height": "reflecting_surface_height_m",
}


def _given(selection: ModelSelection) -> frozenset[str]:
    """The keys of a model selection that were given, besides ``model``."""
    return frozenset(
        key for key, field in SELECTION_KEYS.items() if getattr(selection, field) is not None
    )


def _model_issues(index: int, link: Link, doc: ScenarioDocument, issue: Any) -> Iterable[Issue]:
    """Model identifiers, parameters and combinations (design doc 10.3; decision 0014)."""
    from link_lyrebird.propagation.registry import selection_issues

    propagation = link.propagation
    found = selection_issues(
        (propagation.primary.model, _given(propagation.primary)),
        [(m.model, _given(m)) for m in propagation.additional],
    )
    for which, message in found:
        path: KeyPath = (
            ("links", index, "propagation", "primary")
            if which is None
            else ("links", index, "propagation", "additional", which)
        )
        yield issue(path, message)
    from link_lyrebird.propagation.registry import UnknownModelError, get_model

    for which, selection in [(None, propagation.primary), *enumerate(propagation.additional)]:
        try:
            needs_profile = get_model(selection.model).needs_profile
        except UnknownModelError:
            needs_profile = False  # reported above
        if needs_profile and doc.environment.dem is None:
            path = (
                ("links", index, "propagation", "primary")
                if which is None
                else ("links", index, "propagation", "additional", which)
            )
            yield issue(
                path,
                f"{selection.model!r} needs a terrain profile; add environment.dem "
                "(design doc 7.1)",
            )
        datum = selection.msl_datum
        if datum is not None and datum not in doc.environment.geoid_grids:
            path = (
                ("links", index, "propagation", "primary", "msl_datum")
                if which is None
                else ("links", index, "propagation", "additional", which, "msl_datum")
            )
            yield issue(
                path,
                f"msl_datum {datum!r} has no geoid grid in environment.geoid_grids "
                "(heights above mean sea level need one; decision 0014)",
            )


def _link_issues(
    index: int, link: Link, antennas: dict[str, Antenna], issue: Any
) -> Iterable[Issue]:
    tx = antennas.get(link.tx)
    rx = antennas.get(link.rx)
    if tx is None:
        yield issue(("links", index, "tx"), f"no antenna {link.tx!r} (expected 'platform/antenna')")
    if rx is None:
        yield issue(("links", index, "rx"), f"no antenna {link.rx!r} (expected 'platform/antenna')")
    if link.tx == link.rx:
        yield issue(("links", index, "rx"), "a link needs two different antennas")
        return
    if tx is not None and (tx.radio is None or tx.radio.tx_power_dbm is None):
        yield issue(("links", index, "tx"), f"antenna {link.tx!r} has no radio with tx_power")
    if rx is not None:
        radio = rx.radio
        if radio is None:
            yield issue(("links", index, "rx"), f"antenna {link.rx!r} has no radio")
            return
        snr_mode = (radio.noise_figure_db, radio.bandwidth_hz, radio.required_snr_db)
        has_snr_mode = all(value is not None for value in snr_mode)
        if link.measured is not None and link.measured.value.quantity == "snr" and not has_snr_mode:
            yield issue(
                ("links", index, "measured"),
                f"measured SNR needs a predicted SNR: the radio of {link.rx!r} is not in SNR mode",
            )
        has_sensitivity = radio.sensitivity_dbm is not None
        if has_snr_mode and has_sensitivity:
            yield issue(
                ("links", index, "rx"),
                f"the radio of {link.rx!r} declares both required_snr and sensitivity; "
                "declare one margin mode",
            )
        elif not has_snr_mode and not has_sensitivity:
            yield issue(
                ("links", index, "rx"),
                f"the radio of {link.rx!r} cannot give a margin: declare noise_figure, bandwidth "
                "and required_snr, or a sensitivity",
            )
        elif has_snr_mode:
            # The noise model (design doc 6.2) needs T_a, and T_phys when the
            # feeder has loss. Neither has a default in the design doc.
            if radio.antenna_temperature_k is None:
                yield issue(
                    ("links", index, "rx"),
                    f"the radio of {link.rx!r} needs antenna_temperature for its noise "
                    "temperature (design doc 6.2; there is no default)",
                )
            if radio.feeder_loss_db > 0.0 and radio.feeder_temperature_k is None:
                yield issue(
                    ("links", index, "rx"),
                    f"the radio of {link.rx!r} has feeder loss, so it needs feeder_temperature "
                    "(design doc 6.2; there is no default)",
                )


def _datum_issues(doc: ScenarioDocument, issue: Any) -> Iterable[Issue]:
    """Check CRS codes and height datums (design doc 4.2, 4.3; decision 0007).

    No data file is opened: a geoid grid named here is only checked to be
    declared, not read.
    """
    from link_lyrebird.geometry.datum import (
        RESERVED_VERTICAL_DATUMS,
        DatumError,
        position_converter,
    )

    grids = doc.environment.geoid_grids
    for name in grids:
        if name in RESERVED_VERTICAL_DATUMS:
            yield issue(
                ("environment", "geoid_grids", name),
                f"{name!r} is an ellipsoidal height datum and takes no geoid grid",
            )

    def check(path: KeyPath, crs: str, datum: str) -> Iterable[Issue]:
        try:
            position_converter(crs, datum, grids)
        except DatumError as exc:
            yield issue(path, str(exc))

    for index, platform in enumerate(doc.platforms):
        if platform.position is not None:
            yield from check(
                ("platforms", index, "position"),
                platform.position.crs,
                platform.position.height_datum,
            )
        if platform.trajectory is not None:
            yield from check(
                ("platforms", index, "trajectory"),
                platform.trajectory.crs,
                platform.trajectory.height_datum,
            )
    env = doc.environment
    if env.dem is not None:
        yield from check(
            ("environment", "dem", "vertical_datum"), "EPSG:4326", env.dem.vertical_datum
        )
    if env.buildings is not None and env.buildings.height_datum is not None:
        yield from check(
            ("environment", "buildings", "height_datum"), "EPSG:4326", env.buildings.height_datum
        )
