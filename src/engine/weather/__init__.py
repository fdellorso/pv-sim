"""Weather data retrieval (PVGIS-SARAH3 TMY) and 15-minute interpolation."""

from __future__ import annotations

import pandas as pd

from src.engine.weather.provider import PvgisTmyProvider, WeatherProvider

__all__ = ["PvgisTmyProvider", "WeatherProvider", "clear_weather_cache", "get_weather"]

_default_provider = PvgisTmyProvider()


def get_weather(lat: float, lon: float, tz: str, year: int = 2020) -> pd.DataFrame:
    """Return a local 15-minute weather series for a reference year.

    Fetches the PVGIS-SARAH3 typical meteorological year and interpolates the
    hourly values to 15-minute resolution. The returned index is a timezone
    aware ``DatetimeIndex`` spanning the given reference ``year``.
    """
    return _default_provider.get_weather(lat, lon, tz, year)


def clear_weather_cache() -> None:
    """Drop the default provider's cached PVGIS fetches."""
    _default_provider.cache_clear()
