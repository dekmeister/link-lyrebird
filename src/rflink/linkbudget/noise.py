"""Receiver noise (design doc section 6.2).

Noise is referred to the receive antenna terminals, so the feeder loss is not
counted twice:

    T_sys = T_a + T_phys (l_rx - 1) + l_rx T_0 (f - 1)
    N     = 10 log10(k T_sys B / 1 mW)  dBm

with l_rx = 10^(L_rx / 10) the linear feeder loss, f = 10^(NF / 10) the
receiver noise factor, T_0 = 290 K, k the Boltzmann constant and B the noise
bandwidth.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

BOLTZMANN_J_PER_K = 1.380649e-23
"""Exact, by the 2019 SI definition of the kelvin."""
T0_K = 290.0
"""Reference temperature for the noise factor (design doc 6.2)."""


def system_noise_temperature_k(
    antenna_temperature_k: float,
    feeder_temperature_k: float | None,
    feeder_loss_db: float,
    noise_figure_db: float,
) -> float:
    """T_sys at the antenna terminals, kelvin (design doc 6.2)."""
    l_rx = math.pow(10.0, feeder_loss_db / 10.0)
    f = math.pow(10.0, noise_figure_db / 10.0)
    feeder_term = 0.0
    if feeder_loss_db > 0.0:
        if feeder_temperature_k is None:
            raise ValueError("a feeder with loss needs its physical temperature")
        feeder_term = feeder_temperature_k * (l_rx - 1.0)
    return antenna_temperature_k + feeder_term + l_rx * T0_K * (f - 1.0)


def noise_power_dbm(system_temperature_k: float, bandwidth_hz: float) -> float:
    """Noise power k T B in dBm (reference 1 mW)."""
    if not (system_temperature_k > 0.0 and bandwidth_hz > 0.0):
        raise ValueError("noise needs a positive temperature and bandwidth")
    return 10.0 * math.log10(BOLTZMANN_J_PER_K * system_temperature_k * bandwidth_hz / 1e-3)


@dataclass(frozen=True)
class NoiseModel:
    """A receiver's noise, in SNR mode."""

    system_temperature_k: float
    bandwidth_hz: float
    noise_power_dbm: float

    @classmethod
    def build(
        cls,
        antenna_temperature_k: float,
        feeder_temperature_k: float | None,
        feeder_loss_db: float,
        noise_figure_db: float,
        bandwidth_hz: float,
    ) -> NoiseModel:
        t_sys = system_noise_temperature_k(
            antenna_temperature_k, feeder_temperature_k, feeder_loss_db, noise_figure_db
        )
        return cls(t_sys, bandwidth_hz, noise_power_dbm(t_sys, bandwidth_hz))
