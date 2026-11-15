"""Propagation models (design doc section 10). Stage 6 has free space only."""

from rflink.propagation.p525 import (
    IMPLEMENTATION,
    MODEL_ID,
    SPEED_OF_LIGHT_M_S,
    STANDARD,
    free_space_loss_db,
)

__all__ = ["IMPLEMENTATION", "MODEL_ID", "SPEED_OF_LIGHT_M_S", "STANDARD", "free_space_loss_db"]
