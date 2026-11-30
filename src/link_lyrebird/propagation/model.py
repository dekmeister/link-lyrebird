"""The propagation model plugin interface (design doc section 10).

Every model declares what it needs, where it is valid and which standard and
version it implements. The core checks each call against that declaration:

- Inside the envelope the result is used as returned.
- Outside it the result is computed if the model allows, and flagged with the
  dimension that was out of range (``out_of_envelope_<dimension>``). A model
  that cannot compute there returns NaN, never a clamped or default value.
- Strict mode turns any out-of-envelope call into :class:`OutOfEnvelopeError`.

A link has one primary model and optional additive models. Each additive
model lists the primary models it may be combined with, which prevents
double counting (design doc 10.3).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from link_lyrebird.geometry.profile import Profile

Kind = Literal["primary", "additive"]
HeightReference = Literal["ellipsoidal", "msl", "above_ground"]
"""How a model wants antenna heights: above the WGS 84 ellipsoid, above mean sea level
of the selection's ``msl_datum``, or above the ground at the antenna's end of the
profile (ITM's structural heights; decision 0021)."""


class Dimension(Enum):
    """An envelope dimension; its value names the flag ``out_of_envelope_<value>``."""

    FREQUENCY = "frequency"
    HEIGHT = "height"
    DISTANCE = "distance"
    TIME_PERCENT = "time_percent"

    @property
    def flag(self) -> str:
        return f"out_of_envelope_{self.value}"


class OutOfEnvelopeError(ValueError):
    """Strict mode: a model was called outside its declared envelope."""


@dataclass(frozen=True)
class Range:
    """A closed interval; either end may be infinite."""

    low: float
    high: float

    def contains(self, value: float) -> bool:
        return self.low <= value <= self.high


@dataclass(frozen=True)
class Envelope:
    """Valid input ranges of a model, in SI units (design doc 10.1).

    ``source`` cites where the limits come from. Dimensions not listed are
    unrestricted.
    """

    source: str
    frequency_hz: Range | None = None
    height_m: Range | None = None
    """Applies to every terminal height the model is given."""
    distance_m: Range | None = None
    time_percent: Range | None = None

    def violations(self, path: PathInputs) -> frozenset[Dimension]:
        """The dimensions in which ``path`` lies outside the envelope."""
        out: set[Dimension] = set()
        if self.frequency_hz is not None and not self.frequency_hz.contains(path.frequency_hz):
            out.add(Dimension.FREQUENCY)
        if self.height_m is not None and any(
            not self.height_m.contains(h) for h in path.heights_m if not math.isnan(h)
        ):
            out.add(Dimension.HEIGHT)
        if (
            self.distance_m is not None
            and not math.isnan(path.distance_m)
            and not self.distance_m.contains(path.distance_m)
        ):
            out.add(Dimension.DISTANCE)
        if (
            self.time_percent is not None
            and path.time_percent is not None
            and not self.time_percent.contains(path.time_percent)
        ):
            out.add(Dimension.TIME_PERCENT)
        return frozenset(out)


@dataclass(frozen=True)
class PathInputs:
    """What a model is given for one evaluation (one analysis step of one link).

    - ``frequency_hz``: link frequency.
    - ``range_m``: straight-line ECEF distance between the antennas.
    - ``distance_m``: WGS 84 geodesic distance between the antennas' ground
      points (design doc 4.1).
    - ``heights_m``: the two antenna heights in the height reference the
      model asks for (``height_reference``), tx first.
    - ``time_percent``, ``polarisation``, ``ground_permittivity``,
      ``ground_conductivity_s_per_m``: from the model selection.
    - ``profile``: for a model with ``needs_profile``, the raw terrain profile
      between the antennas' ground points (design doc 7.2), with the geoid of
      the selection's ``msl_datum`` attached for an MSL model. Never curved
      for a model that handles curvature itself.
    - ``effective_radius_m``: k R1 from the scenario's k-factor (design doc
      7.3; decision 0019), for models that take it.
    - ``primary_mode``: for an additive model, the primary's mode at the step.
    - ``location_percent`` to ``eliminate_situation_variability``: ITM's
      selection keys, after defaults (decision 0021); None for other models.
    """

    frequency_hz: float
    range_m: float
    distance_m: float
    heights_m: tuple[float, float]
    time_percent: float | None = None
    polarisation: str | None = None
    ground_permittivity: float | None = None
    ground_conductivity_s_per_m: float | None = None
    profile: Profile | None = None
    effective_radius_m: float | None = None
    primary_mode: str | None = None
    """For an additive model: the primary model's propagation mode at this step."""
    location_percent: float | None = None
    situation_percent: float | None = None
    climate: str | None = None
    surface_refractivity_n_units: float | None = None
    variability_mode: str | None = None
    eliminate_location_variability: bool | None = None
    eliminate_situation_variability: bool | None = None


@dataclass(frozen=True)
class Default:
    """A value a model uses for a selection key the scenario leaves out (decision 0021).

    ``source`` cites where the value comes from; the run manifest records it
    beside every key that took its default.
    """

    value: float | str | bool
    source: str


@dataclass(frozen=True)
class ModelResult:
    """A model's answer for one evaluation (design doc 10.1).

    ``loss_db`` is the model's basic transmission loss (primary) or the loss it
    adds (additive); NaN if it could not be computed. ``components_db`` holds
    the parts the model reports, stored separately (design doc 6.1).
    """

    loss_db: float
    components_db: dict[str, float] = field(default_factory=dict)
    mode: str | None = None
    flags: frozenset[str] = frozenset()
    diagnostics: dict[str, float] = field(default_factory=dict)
    """Dimensionless values the model reports (for example a clearance fraction);
    each name says what it is, and none is in dB."""


@dataclass(frozen=True)
class Parameters:
    """Which model-selection keys a model requires and accepts (decision 0014)."""

    required: frozenset[str] = frozenset()
    optional: frozenset[str] = frozenset()

    @property
    def accepted(self) -> frozenset[str]:
        return self.required | self.optional


class PropagationModel(Protocol):
    """A propagation model plugin (design doc 10.1)."""

    id: str
    standard: str
    envelope: Envelope
    needs_profile: bool
    handles_curvature: bool
    kind: Kind
    parameters: Parameters
    allowed_primaries: frozenset[str]
    """For additive models: the primary models it may be combined with."""
    slow: bool
    """True if evaluated once per analysis step (decision 0011); free space is fast."""

    @property
    def height_reference(self) -> HeightReference:
        """The reference the model's antenna heights are given in (read-only)."""
        ...

    @property
    def implementation(self) -> str:
        """The implementation and its version, for the run manifest."""
        ...

    def evaluate(self, path: PathInputs) -> ModelResult: ...


def check_envelope(model: PropagationModel, path: PathInputs, strict: bool) -> frozenset[str]:
    """Flags for an evaluation outside the model's envelope; raises in strict mode."""
    violations = model.envelope.violations(path)
    if violations and strict:
        names = ", ".join(sorted(v.value for v in violations))
        raise OutOfEnvelopeError(
            f"{model.id}: outside its validity envelope in {names} "
            f"({model.envelope.source}); strict mode refuses it"
        )
    return frozenset(v.flag for v in violations)
