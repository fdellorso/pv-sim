"""Deterministic weather fixtures shared by the golden-vector tests.

Pure builders (no pytest imports) so both the test module and one-off capture
scripts can import them with ``PYTHONPATH=tests/engine``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def build_weather_day(peak_ghi: float = 1000.0) -> pd.DataFrame:
    """One summer day of synthetic weather at 15-minute resolution."""
    index = pd.date_range("2020-07-15", periods=96, freq="15min", tz="Europe/Rome")
    hours = index.to_series().dt.hour + index.to_series().dt.minute / 60
    shape = np.clip(1 - np.abs(hours - 13) / 6, 0, 1)
    ghi = shape * peak_ghi
    return pd.DataFrame(
        {
            "ghi": ghi,
            "dni": ghi * 1.1,
            "dhi": ghi * 0.2,
            "temp_air": np.full(96, 25.0),
        },
        index=index,
    )


def build_system_cases() -> dict[str, dict[str, float | str]]:
    """Named system configurations pinned by the golden vectors."""
    return {
        "south_6kwp": {
            "lat": 41.9,
            "lon": 12.5,
            "tz": "Europe/Rome",
            "power_kw": 6.0,
            "tilt": 30.0,
            "azimuth": 180.0,
            "inverter_power_kw": 6.0,
            "system_losses_pct": 14.0,
        },
        "west_3kwp": {
            "lat": 41.9,
            "lon": 12.5,
            "tz": "Europe/Rome",
            "power_kw": 3.0,
            "tilt": 15.0,
            "azimuth": 270.0,
            "inverter_power_kw": 3.0,
            "system_losses_pct": 10.0,
        },
    }
