"""Tests for the PV source selection in the worker (local vs remote API)."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pandas as pd
import pvlib.iotools
import pytest

from src.engine import weather
from src.engine.pv import remote
from src.worker import jobs

SERVICE_BODY = {
    "annual_kwh": 1234.0,
    "monthly_kwh": [0.0] * 12,
    "series": {
        "resolution_minutes": 15,
        "start": "2020-01-01T00:00:00+01:00",
        "columns": {"kw": [0.0, 1.0, 2.0, 3.0]},
    },
}


def _sim() -> SimpleNamespace:
    return SimpleNamespace(
        lat=41.9,
        lon=12.5,
        tz="Europe/Rome",
        pv_power_kw=6.0,
        tilt=30.0,
        azimuth=180.0,
        inverter_power_kw=6.0,
        system_losses_pct=14.0,
    )


@pytest.fixture()
def fake_pvgis(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake_get(lat: float, lon: float) -> tuple[pd.DataFrame, dict]:
        hourly = pd.DataFrame(
            {
                "temp_air": [10.0] * 24,
                "ghi": [0.0] * 6 + [500.0] * 12 + [0.0] * 6,
                "dni": [0.0] * 6 + [600.0] * 12 + [0.0] * 6,
                "dhi": [50.0] * 24,
            },
            index=pd.date_range("2020-01-01", periods=24, freq="1h"),
        )
        return hourly, {"meta": {}}

    monkeypatch.setattr(pvlib.iotools, "get_pvgis_tmy", _fake_get)
    weather.clear_weather_cache()


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    """Isolate get_settings from environment changes in every test.

    Clearing before and after each test prevents cached settings from
    leaking between tests when an assertion fails mid-test.
    """
    jobs.get_settings.cache_clear()
    yield
    jobs.get_settings.cache_clear()


def test_local_source_when_endpoint_unset(
    monkeypatch: pytest.MonkeyPatch, fake_pvgis: None
) -> None:
    monkeypatch.setenv("PVLIB_ENDPOINT", "")

    series = jobs._build_pv_series(_sim())

    index = pd.DatetimeIndex(series.index)
    assert len(series) == 93  # 24 hourly TMY samples interpolated to 15 min
    assert index.freq == "15min"
    assert str(index.tz) == "Europe/Rome"


def test_remote_source_when_endpoint_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PVLIB_ENDPOINT", "https://svc.example")

    def _fake_post(url: str, **kwargs: object) -> httpx.Response:
        return httpx.Response(200, json=SERVICE_BODY, request=httpx.Request("POST", url))

    monkeypatch.setattr(remote.httpx, "post", _fake_post)
    series = jobs._build_pv_series(_sim())

    assert series.to_list() == [0.0, 1.0, 2.0, 3.0]


def test_remote_failure_yields_user_friendly_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PVLIB_ENDPOINT", "https://svc.example")

    def _boom(url: str, **kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(remote.httpx, "post", _boom)

    with pytest.raises(RuntimeError, match="Servizio di calcolo FV non disponibile"):
        jobs._build_pv_series(_sim())
