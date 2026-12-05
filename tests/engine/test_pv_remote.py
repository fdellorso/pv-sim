"""Tests for the remote PV source (HTTP client of the pvlib service)."""

from __future__ import annotations

import httpx
import pandas as pd
import pvlib.iotools
import pytest

from src.engine.pv import PVSystemParams, remote
from src.engine.weather import clear_weather_cache, get_weather

PARAMS = PVSystemParams(
    lat=41.9,
    lon=12.5,
    tz="Europe/Rome",
    power_kw=6.0,
    tilt=30.0,
    azimuth=180.0,
    inverter_power_kw=6.0,
    system_losses_pct=14.0,
)

SERVICE_BODY = {
    "annual_kwh": 7200.0,
    "monthly_kwh": [0.0] * 12,
    "series": {
        "resolution_minutes": 15,
        "start": "2020-01-01T00:00:00+01:00",
        "columns": {"kw": [0.0, 1.5, 3.0, 1.5]},
    },
}


def _ok_response(url: str) -> httpx.Response:
    return httpx.Response(200, json=SERVICE_BODY, request=httpx.Request("POST", url))


def test_http_source_parses_series_from_response(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def _fake_post(url: str, **kwargs: object) -> httpx.Response:
        captured["url"] = url
        captured["payload"] = kwargs["json"]
        return _ok_response(url)

    monkeypatch.setattr(remote.httpx, "post", _fake_post)

    source = remote.HttpPvSource("https://svc.example/")
    series = source.compute_series(PARAMS)

    assert captured["url"] == "https://svc.example/v1/pv/production"
    payload = cast_payload(captured["payload"])
    assert payload["arrays"] == [{"tilt": 30.0, "azimuth": 180.0, "power_kw": 6.0}]
    assert payload["inverter_power_kw"] == 6.0
    assert payload["system_losses_pct"] == 14.0
    assert payload["output"] == {"series": "15min"}
    assert payload["location"] == {"lat": 41.9, "lon": 12.5, "tz": "Europe/Rome"}

    assert [round(v, 6) for v in series.to_list()] == [0.0, 1.5, 3.0, 1.5]
    index = pd.DatetimeIndex(series.index)
    assert index[0] == pd.Timestamp("2020-01-01 00:00:00+01:00")
    assert index.freq is not None and index.freq == "15min"


def test_http_source_sends_api_key_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def _fake_post(url: str, **kwargs: object) -> httpx.Response:
        captured["headers"] = kwargs["headers"]
        return _ok_response(url)

    monkeypatch.setattr(remote.httpx, "post", _fake_post)

    remote.HttpPvSource("https://svc.example", api_key="secret").compute_series(PARAMS)
    assert captured["headers"] == {"X-API-Key": "secret"}


def test_http_source_maps_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(url: str, **kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(remote.httpx, "post", _boom)

    with pytest.raises(remote.PvSourceError):
        remote.HttpPvSource("https://svc.example").compute_series(PARAMS)


def test_http_source_maps_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake_post(url: str, **kwargs: object) -> httpx.Response:
        return httpx.Response(
            502,
            json={"code": "pvgis_unavailable"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(remote.httpx, "post", _fake_post)

    with pytest.raises(remote.PvSourceError):
        remote.HttpPvSource("https://svc.example").compute_series(PARAMS)


def test_full_year_index_equals_local_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remote index must equal the local engine index (labels AND instants).

    The service returns a fixed-offset ISO start (+01:00): without converting
    to the site timezone, summer timestamps keep +01:00 labels while the local
    engine labels them +02:00 — charts plot ``index.hour`` and would shift by
    one hour in PVLIB_ENDPOINT mode.
    """

    def _fake_get(lat: float, lon: float) -> tuple[pd.DataFrame, dict]:
        hourly = pd.DataFrame(
            {
                "temp_air": [15.0] * 8760,
                "ghi": [100.0] * 8760,
                "dni": [50.0] * 8760,
                "dhi": [30.0] * 8760,
            },
            index=pd.date_range("2000-01-01", periods=8760, freq="1h"),
        )
        return hourly, {"meta": {}}

    monkeypatch.setattr(pvlib.iotools, "get_pvgis_tmy", _fake_get)
    clear_weather_cache()

    local = get_weather(PARAMS.lat, PARAMS.lon, PARAMS.tz)
    assert len(local) == 35037  # full year at 15 min (4*8760-3)

    body = {
        "annual_kwh": 0.0,
        "monthly_kwh": [0.0] * 12,
        "series": {
            "resolution_minutes": 15,
            "start": "2020-01-01T00:00:00+01:00",
            "columns": {"kw": [0.0] * len(local)},
        },
    }

    def _fake_post(url: str, **kwargs: object) -> httpx.Response:
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(remote.httpx, "post", _fake_post)
    remote_series = remote.HttpPvSource("https://svc.example").compute_series(PARAMS)

    assert remote_series.index.equals(local.index)
    # summer local labels must be +02:00 (CEST), not the fixed +01:00
    summer = pd.Timestamp("2020-07-15 12:00", tz="Europe/Rome")
    assert remote_series.index[remote_series.index.get_loc(summer)].hour == 12


def cast_payload(value: object) -> dict[str, object]:
    assert isinstance(value, dict)
    return value
