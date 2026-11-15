"""Link budget assembly (design doc section 6).

Received power at the receiver input:

    P_r = P_t - L_tx + G_t - L_b - L_pol + G_r - L_rx            (dBm)

SNR is referred to the antenna terminals, and the margin is against the
required SNR, or (simpler mode) the received power against a sensitivity:

    SNR = (P_r + L_rx) - N,   M = SNR - SNR_req   or   M = P_r - S

Losses are positive dB; gains are signed. Every function works element-wise
on arrays of fast samples. Missing inputs (NaN) give missing outputs.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from link_lyrebird.linkbudget.noise import NoiseModel

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class Radios:
    """The constant radio terms of one link."""

    tx_power_dbm: float
    tx_feeder_loss_db: float
    rx_feeder_loss_db: float
    noise: NoiseModel | None
    """SNR mode; None in sensitivity mode."""
    required_snr_db: float | None
    sensitivity_dbm: float | None

    def __post_init__(self) -> None:
        snr_mode = self.noise is not None and self.required_snr_db is not None
        if snr_mode == (self.sensitivity_dbm is not None):
            raise ValueError("a link has exactly one margin mode: SNR or sensitivity")

    @property
    def margin_mode(self) -> str:
        return "snr" if self.noise is not None else "sensitivity"


def received_power_dbm(
    radios: Radios,
    tx_gain_dbi: npt.ArrayLike,
    basic_loss_db: npt.ArrayLike,
    polarisation_loss_db: npt.ArrayLike,
    rx_gain_dbi: npt.ArrayLike,
) -> FloatArray:
    """P_r in dBm at the receiver input (design doc 6.1)."""
    p: FloatArray = (
        radios.tx_power_dbm
        - radios.tx_feeder_loss_db
        + np.asarray(tx_gain_dbi, dtype=np.float64)
        - np.asarray(basic_loss_db, dtype=np.float64)
        - np.asarray(polarisation_loss_db, dtype=np.float64)
        + np.asarray(rx_gain_dbi, dtype=np.float64)
        - radios.rx_feeder_loss_db
    )
    return p


def snr_db(radios: Radios, rx_power_dbm: npt.ArrayLike) -> FloatArray | None:
    """SNR in dB at the antenna terminals; None in sensitivity mode (design doc 6.2)."""
    if radios.noise is None:
        return None
    result: FloatArray = (
        np.asarray(rx_power_dbm, dtype=np.float64)
        + radios.rx_feeder_loss_db
        - radios.noise.noise_power_dbm
    )
    return result


def margin_db(radios: Radios, rx_power_dbm: npt.ArrayLike) -> FloatArray:
    """Margin in dB: SNR - SNR_req, or P_r - sensitivity."""
    snr = snr_db(radios, rx_power_dbm)
    if snr is not None:
        assert radios.required_snr_db is not None
        result: FloatArray = snr - radios.required_snr_db
        return result
    assert radios.sensitivity_dbm is not None
    result = np.asarray(rx_power_dbm, dtype=np.float64) - radios.sensitivity_dbm
    return result
