"""Propagation models as plugins (design doc section 10)."""

from link_lyrebird.propagation.model import (
    Dimension,
    Envelope,
    ModelResult,
    OutOfEnvelopeError,
    Parameters,
    PathInputs,
    PropagationModel,
    Range,
    check_envelope,
)
from link_lyrebird.propagation.p525 import (
    IMPLEMENTATION,
    MODEL_ID,
    SPEED_OF_LIGHT_M_S,
    STANDARD,
    free_space_loss_db,
)
from link_lyrebird.propagation.registry import (
    get_model,
    model_ids,
    register,
    registered,
    unregister,
)

__all__ = [
    "IMPLEMENTATION",
    "MODEL_ID",
    "SPEED_OF_LIGHT_M_S",
    "STANDARD",
    "Dimension",
    "Envelope",
    "ModelResult",
    "OutOfEnvelopeError",
    "Parameters",
    "PathInputs",
    "PropagationModel",
    "Range",
    "check_envelope",
    "free_space_loss_db",
    "get_model",
    "model_ids",
    "register",
    "registered",
    "unregister",
]
