"""Tests for energy aggregation helpers (annual/monthly kWh)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.engine.pv import annual_kwh, monthly_kwh


def test_annual_kwh_from_15min_series() -> None:
    index = pd.date_range("2020-01-01", periods=96, freq="15min", tz="Europe/Rome")
    series = pd.Series(np.full(96, 4.0), index=index)

    assert annual_kwh(series) == pytest.approx(96.0)


def test_annual_kwh_from_hourly_series() -> None:
    index = pd.date_range("2020-01-01", periods=24, freq="1h", tz="Europe/Rome")
    series = pd.Series(np.full(24, 2.0), index=index)

    assert annual_kwh(series) == pytest.approx(48.0)


def test_monthly_kwh_buckets_by_calendar_month() -> None:
    index = pd.date_range("2020-01-31", periods=48, freq="1h", tz="Europe/Rome")
    series = pd.Series(np.full(48, 2.0), index=index)

    months = monthly_kwh(series)
    assert len(months) == 12
    assert months[0] == pytest.approx(48.0)  # 24h × 2 kW in January
    assert months[1] == pytest.approx(48.0)  # 24h × 2 kW in February
    assert all(v == 0.0 for v in months[2:])


def test_monthly_kwh_missing_months_are_zero() -> None:
    index = pd.date_range("2020-07-01", periods=48, freq="1h", tz="Europe/Rome")
    series = pd.Series(np.full(48, 1.0), index=index)

    months = monthly_kwh(series)
    assert months[6] == pytest.approx(48.0)
    assert months[0] == 0.0
    assert months[11] == 0.0
