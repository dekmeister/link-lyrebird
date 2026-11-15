"""The propagation model registry (design doc 10.3; decision 0014).

Maps a scenario's model identifier to its plugin. Looking a model up loads
no native code: P.528's library is loaded on its first evaluation. Plugins
can be added with :func:`register` (tests use this for models that exist
only to exercise the composition rules).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from link_lyrebird.propagation.model import (
    Envelope,
    ModelResult,
    Parameters,
    PathInputs,
    PropagationModel,
)
from link_lyrebird.propagation.p525 import P525
from link_lyrebird.propagation.p528 import P528


class PlannedModel:
    """A model the design doc names that a later stage implements.

    It validates with its declared role, so a scenario can name it, but it
    cannot be evaluated: a run refuses it, naming the stage that adds it.
    """

    needs_profile = True
    handles_curvature = False
    height_reference: Literal["ellipsoidal", "msl"] = "ellipsoidal"
    slow = True

    def __init__(
        self,
        model_id: str,
        kind: Literal["primary", "additive"],
        stage: int,
        allowed_primaries: frozenset[str],
        source: str,
    ) -> None:
        self.id = model_id
        self.kind: Literal["primary", "additive"] = kind
        self.stage = stage
        self.allowed_primaries = allowed_primaries
        self.standard = f"not implemented until Stage {stage}"
        self.envelope = Envelope(source=source)
        self.parameters = Parameters()

    @property
    def implementation(self) -> str:
        return self.standard

    def evaluate(self, path: PathInputs) -> ModelResult:
        raise NotImplementedError(f"{self.id} is implemented in Stage {self.stage}")


_PLANNED = (
    # Design doc 10.3: P.526 is additive terrain and building diffraction; 10.4:
    # v1's composite method is P.528 plus masking and P.526. The allowed primary
    # is provisional until Stage 8 implements the model (decision 0014).
    PlannedModel(
        "itu_p526_obstacles", "additive", 8, frozenset({"itu_p528"}), "design doc 10.3, 10.4"
    ),
)

_MODELS: dict[str, PropagationModel] = {m.id: m for m in (P525(), P528(), *_PLANNED)}


class UnknownModelError(KeyError):
    """No plugin has this identifier."""


def get_model(model_id: str) -> PropagationModel:
    try:
        return _MODELS[model_id]
    except KeyError:
        raise UnknownModelError(model_id) from None


def model_ids() -> list[str]:
    return sorted(_MODELS)


def register(model: PropagationModel) -> None:
    if model.id in _MODELS:
        raise ValueError(f"a model {model.id!r} is already registered")
    _MODELS[model.id] = model


def unregister(model_id: str) -> None:
    _MODELS.pop(model_id, None)


@contextmanager
def registered(model: PropagationModel) -> Iterator[PropagationModel]:
    """Register a model for the duration of a ``with`` block."""
    register(model)
    try:
        yield model
    finally:
        unregister(model.id)


def selection_issues(
    primary: tuple[str, frozenset[str]], additional: list[tuple[str, frozenset[str]]]
) -> list[tuple[int | None, str]]:
    """Problems with a link's model selection.

    Each model is (identifier, keys given besides ``model``). Returns
    (index of the additional model or None for the primary, message) pairs.
    """
    issues: list[tuple[int | None, str]] = []
    entries: list[tuple[int | None, str, frozenset[str]]] = [(None, *primary)]
    entries += [(i, model_id, keys) for i, (model_id, keys) in enumerate(additional)]
    primary_model: PropagationModel | None = None
    for index, model_id, keys in entries:
        try:
            model = get_model(model_id)
        except UnknownModelError:
            issues.append((index, f"unknown model {model_id!r} (known: {', '.join(model_ids())})"))
            continue
        expected = "primary" if index is None else "additive"
        if model.kind != expected:
            issues.append((index, f"{model_id!r} is a {model.kind} model, not {expected}"))
            continue
        if index is None:
            primary_model = model
        missing = sorted(model.parameters.required - keys)
        extra = sorted(keys - model.parameters.accepted)
        if missing:
            issues.append((index, f"{model_id!r} needs {', '.join(missing)} (no default)"))
        if extra:
            issues.append((index, f"{model_id!r} does not take {', '.join(extra)}"))
        if (
            index is not None
            and primary_model is not None
            and primary_model.id not in model.allowed_primaries
        ):
            allowed = ", ".join(sorted(model.allowed_primaries)) or "none"
            issues.append(
                (
                    index,
                    f"{model_id!r} cannot be combined with primary {primary_model.id!r} "
                    f"(allowed primaries: {allowed}); it would count a loss twice",
                )
            )
    return issues
