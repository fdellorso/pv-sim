"""Tests for the WeatherProvider interface and the PVGIS provider.

The PVGIS network call is mocked at the ``pvlib.iotools`` seam — the outermost
boundary — so no test touches the network.
"""

from __future__ import annotations

from typing import cast

import numpy as np
import pandas as pd
import pvlib.iotools
import pytest

from src.engine.weather import (
    PvgisTmyProvider,
    WeatherProvider,
    clear_weather_cache,
    get_weather,
)


@pytest.fixture()
def fake_network(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Replace the PVGIS fetch with a 24-hour synthetic TMY frame.

    Tracks the call count and the raw frame handed to the code under test so
    tests can assert it is not mutated in place.
    """
    state: dict[str, object] = {"calls": 0, "last_raw": None}

    def _fake_get_pvgis_tmy(lat: float, lon: float) -> tuple[pd.DataFrame, dict]:
        state["calls"] = int(state["calls"]) + 1
        hourly = pd.DataFrame(
            {
                "temp_air": np.linspace(0, 20, 24),
                "ghi": np.concatenate([np.zeros(6), np.full(12, 500.0), np.zeros(6)]),
                "dni": np.concatenate([np.zeros(6), np.full(12, 600.0), np.zeros(6)]),
                "dhi": np.full(24, 50.0),
            },
            index=pd.date_range("2020-01-01", periods=24, freq="1h"),
        )
        state["last_raw"] = hourly
        return hourly, {"meta": {}}

    monkeypatch.setattr(pvlib.iotools, "get_pvgis_tmy", _fake_get_pvgis_tmy)
    clear_weather_cache()
    return state


def test_pvgis_provider_satisfies_weather_provider_protocol() -> None:
    assert isinstance(PvgisTmyProvider(), WeatherProvider)


def test_provider_returns_15min_tz_aware_weather(fake_network: dict[str, object]) -> None:
    provider = PvgisTmyProvider()
    df = provider.get_weather(46.0, 8.9, "Europe/Rome")

    index = cast(pd.DatetimeIndex, df.index)
    assert index.freq == "15min"
    assert str(index.tz) == "Europe/Rome"
    assert {"ghi", "dni", "dhi", "temp_air"} <= set(df.columns)


def test_provider_fetches_pvgis_once_per_site(fake_network: dict[str, object]) -> None:
    provider = PvgisTmyProvider()
    provider.get_weather(46.0, 8.9, "Europe/Rome")
    provider.get_weather(46.0, 8.9, "Europe/Rome", year=2021)

    assert fake_network["calls"] == 1


def test_provider_cache_size_is_configurable() -> None:
    """The service wires PVGIS_CACHE_SIZE into the provider (review finding)."""
    assert PvgisTmyProvider(max_cache=2).cache_maxsize == 2
    assert PvgisTmyProvider().cache_maxsize == 32


def test_module_get_weather_uses_default_provider(fake_network: dict[str, object]) -> None:
    df = get_weather(41.9, 12.5, "Europe/Rome", year=2021)
    index = cast(pd.DatetimeIndex, df.index)
    assert index.freq == "15min"
    assert index[0].year == 2021
    assert fake_network["calls"] == 1


def test_provider_does_not_mutate_fetched_data(fake_network: dict[str, object]) -> None:
    """The raw PVGIS frame is shared through the cache: building the local
    15-minute series must not modify it in place (index reassignment would
    corrupt every later call that reuses the same cached site)."""
    provider = PvgisTmyProvider()
    provider.get_weather(46.0, 8.9, "Europe/Rome")

    raw = cast(pd.DataFrame, fake_network["last_raw"])
    original = pd.date_range("2020-01-01", periods=24, freq="1h")
    assert raw.index.equals(original)
    assert raw.index.tz is None


def test_second_call_with_different_tz_and_year_is_correct(
    fake_network: dict[str, object],
) -> None:
    """Same site, different tz/year: both series must reflect their own call."""
    provider = PvgisTmyProvider()
    first = provider.get_weather(46.0, 8.9, "Europe/Rome", year=2020)
    second = provider.get_weather(46.0, 8.9, "UTC", year=2021)

    first_index = cast(pd.DatetimeIndex, first.index)
    second_index = cast(pd.DatetimeIndex, second.index)
    assert str(first_index.tz) == "Europe/Rome"
    assert first_index[0].year == 2020
    assert str(second_index.tz) == "UTC"
    assert second_index[0].year == 2021
