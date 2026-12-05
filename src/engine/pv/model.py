"""PV production model: pvlib ModelChain, inverter clipping, system losses."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

import numpy as np
import pandas as pd
from pvlib.location import Location
from pvlib.modelchain import ModelChain
from pvlib.pvsystem import PVSystem


@dataclass(frozen=True)
class PVArray:
    """A single PV facade (orientation and DC power)."""

    tilt: float
    azimuth: float
    power_kw: float


@dataclass(frozen=True)
class PVModelOptions:
    """pvlib model choices, defaulting to the historical pv-sim behavior."""

    temperature_model: str = "sapm"
    aoi_model: str = "no_loss"
    spectral_model: str = "no_loss"
    gamma_pdc: float = -0.004
    racking_model: str = "open_rack"
    module_type: str = "glass_polymer"


@dataclass(frozen=True)
class PVSystemParams:
    lat: float
    lon: float
    tz: str
    power_kw: float
    tilt: float
    azimuth: float
    inverter_power_kw: float
    system_losses_pct: float = 14.0
    arrays: tuple[PVArray, ...] = ()


def _run_array_chain(
    weather: pd.DataFrame,
    array: PVArray,
    *,
    lat: float,
    lon: float,
    tz: str,
    models: PVModelOptions,
) -> pd.Series:
    """Run the pvlib ModelChain for one facade; AC power in kW."""
    location = Location(lat, lon, tz=tz)
    system = PVSystem(
        surface_tilt=cast(int, array.tilt),
        surface_azimuth=cast(int, array.azimuth),
        module_parameters={"pdc0": array.power_kw * 1000, "gamma_pdc": models.gamma_pdc},
        inverter_parameters={"pdc0": array.power_kw * 1000},
        racking_model=models.racking_model,
        module_type=models.module_type,
    )
    model_chain = ModelChain(
        system,
        location,
        aoi_model=models.aoi_model,
        spectral_model=models.spectral_model,
        temperature_model=models.temperature_model,
    )
    model_chain.run_model(weather)
    return cast(pd.Series, model_chain.results.ac).fillna(0) / 1000


def run_pv_arrays(
    weather: pd.DataFrame,
    arrays: Sequence[PVArray],
    *,
    lat: float,
    lon: float,
    tz: str,
    inverter_power_kw: float,
    system_losses_pct: float = 14.0,
    models: PVModelOptions | None = None,
) -> pd.Series:
    """AC power for a multi-facade system in kW (same index as ``weather``).

    Each facade runs its own ModelChain (identical to the single-facade
    path); contributions are summed, clipped on the common inverter
    (``ac = min(ac, inverter_power_kw)``) and reduced by the global system
    losses (cabling, soiling, mismatch) as a percentage of AC output.
    """
    if not arrays:
        raise ValueError("at least one array is required")

    choices = models if models is not None else PVModelOptions()
    contributions = [
        _run_array_chain(weather, a, lat=lat, lon=lon, tz=tz, models=choices) for a in arrays
    ]
    combined = contributions[0]
    for extra in contributions[1:]:
        combined = combined + extra
    combined = np.minimum(combined, inverter_power_kw)
    return combined * (1 - system_losses_pct / 100)


def run_pv_model(weather: pd.DataFrame, params: PVSystemParams) -> pd.Series:
    """Run the pvlib ModelChain and return AC power in kW (15-minute series).

    Applies inverter clipping (``ac = min(ac, inverter_power_kw)``) and global
    system losses (cabling, soiling, mismatch) as a percentage of AC output.
    When ``params.arrays`` is non-empty it drives the computation (multi
    facade); otherwise the single facade ``tilt``/``azimuth``/``power_kw`` is
    used.
    """
    arrays = params.arrays or (
        PVArray(tilt=params.tilt, azimuth=params.azimuth, power_kw=params.power_kw),
    )
    return run_pv_arrays(
        weather,
        arrays,
        lat=params.lat,
        lon=params.lon,
        tz=params.tz,
        inverter_power_kw=params.inverter_power_kw,
        system_losses_pct=params.system_losses_pct,
    )
