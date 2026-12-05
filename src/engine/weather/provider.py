"""Weather data provider: interface and PVGIS-SARAH3 TMY implementation."""

from __future__ import annotations

from functools import lru_cache
from typing import Protocol, cast, runtime_checkable

import pandas as pd
import pvlib.iotools


def _pvgis_tmy(lat: float, lon: float) -> tuple[pd.DataFrame, dict]:
    """Fetch raw PVGIS-SARAH3 TMY data (the only network call of the engine)."""
    return cast(tuple[pd.DataFrame, dict], pvlib.iotools.get_pvgis_tmy(lat, lon))


@runtime_checkable
class WeatherProvider(Protocol):
    """A source of local weather series for a reference year."""

    def get_weather(self, lat: float, lon: float, tz: str, year: int = 2020) -> pd.DataFrame:
        """Return a 15-minute, timezone-aware weather series for the year."""
        ...


class PvgisTmyProvider:
    """PVGIS-SARAH3 typical meteorological year, cached in memory by site.

    Fetches the hourly TMY once per ``(lat, lon)`` pair (LRU, 32 sites) and
    interpolates it to 15-minute resolution. The returned index is a
    timezone-aware ``DatetimeIndex`` spanning the given reference ``year``.
    """

    def __init__(self, max_cache: int = 32) -> None:
        self._fetch = lru_cache(maxsize=max_cache)(_pvgis_tmy)

    def get_weather(self, lat: float, lon: float, tz: str, year: int = 2020) -> pd.DataFrame:
        raw, _ = self._fetch(lat, lon)
        index = pd.date_range(start=f"{year}-01-01", periods=len(raw), freq="1h", tz=tz)
        # set_index copies: the cached raw frame must never be mutated in place
        data = raw.set_index(index)
        return data.resample("15min").interpolate()

    def cache_clear(self) -> None:
        """Drop all cached PVGIS fetches (used by tests and operations)."""
        self._fetch.cache_clear()

    @property
    def cache_maxsize(self) -> int:
        """Maximum number of sites held in the fetch cache."""
        return int(cast(int, self._fetch.cache_info().maxsize))
