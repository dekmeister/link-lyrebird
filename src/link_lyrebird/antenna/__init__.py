"""Antennas: gain patterns, lookup and polarisation (design doc section 5)."""

from link_lyrebird.antenna.parametric import (
    HALF_WAVE_DIPOLE_PEAK_DIRECTIVITY,
    HalfWaveDipole,
    Isotropic,
)
from link_lyrebird.antenna.pattern import (
    COARSE_GRID_LIMIT_RAD,
    POLE_TOLERANCE_DB,
    Band,
    GainPattern,
    GainQuantity,
    PatternError,
    PatternFlag,
    PatternGrid,
    PatternInfo,
    Provenance,
    sample_to_grid,
)
from link_lyrebird.antenna.polarisation import (
    Polarisation,
    field_vector,
    mismatch_loss_db,
    polarisation_loss_factor,
)

__all__ = [
    "COARSE_GRID_LIMIT_RAD",
    "HALF_WAVE_DIPOLE_PEAK_DIRECTIVITY",
    "POLE_TOLERANCE_DB",
    "Band",
    "GainPattern",
    "GainQuantity",
    "HalfWaveDipole",
    "Isotropic",
    "PatternError",
    "PatternFlag",
    "PatternGrid",
    "PatternInfo",
    "Polarisation",
    "Provenance",
    "field_vector",
    "mismatch_loss_db",
    "polarisation_loss_factor",
    "sample_to_grid",
]
