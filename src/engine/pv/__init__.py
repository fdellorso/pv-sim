"""PV production: model (pvlib ModelChain) and energy aggregations."""

from __future__ import annotations

from src.engine.pv.aggregate import annual_kwh, monthly_kwh
from src.engine.pv.model import (
    PVArray,
    PVModelOptions,
    PVSystemParams,
    run_pv_arrays,
    run_pv_model,
)
from src.engine.pv.remote import HttpPvSource, PvSourceError

__all__ = [
    "PVArray",
    "PVModelOptions",
    "PVSystemParams",
    "HttpPvSource",
    "PvSourceError",
    "annual_kwh",
    "monthly_kwh",
    "run_pv_arrays",
    "run_pv_model",
]
