"""Energy aggregation helpers for PV power series (kW → kWh)."""

from __future__ import annotations

from typing import cast

import pandas as pd


def _step_hours(series: pd.Series) -> float:
    """Time step of a datetime-indexed power series, in hours."""
    index = cast(pd.DatetimeIndex, series.index)
    if len(index) < 2:
        raise ValueError("series must contain at least two points")
    return float((index[1] - index[0]).total_seconds()) / 3600.0


def annual_kwh(series: pd.Series) -> float:
    """Total energy of a power series: ``sum(kW) × step(h)``."""
    return float(series.sum()) * _step_hours(series)


def monthly_kwh(series: pd.Series) -> list[float]:
    """Energy per calendar month, January to December (missing months are 0).

    Assumes the series spans a single reference year (the engine's year-1
    power series).
    """
    index = cast(pd.DatetimeIndex, series.index)
    step = _step_hours(series)
    month_of = index.to_series().dt.month
    totals = cast("pd.Series", series.groupby(month_of).sum())
    result = [0.0] * 12
    for month, value in totals.items():
        result[int(cast(float, month)) - 1] = float(value) * step
    return result
