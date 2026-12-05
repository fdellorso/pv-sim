"""API tests for the pvlib service (PVGIS mocked at the network seam)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pvlib.iotools
import pytest
from fastapi.testclient import TestClient

from src.engine import pv as pv_engine
from src.service.main import app


@pytest.fixture()
def fake_network(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Replace the PVGIS fetch with a 24-hour synthetic TMY frame."""
    state: dict[str, object] = {"calls": 0}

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
        return hourly, {"meta": {}}

    monkeypatch.setattr(pvlib.iotools, "get_pvgis_tmy", _fake_get_pvgis_tmy)
    app.state.provider.cache_clear()
    return state


@pytest.fixture()
def client(fake_network: dict[str, object]) -> TestClient:
    return TestClient(app)


SITE = {"lat": 41.9, "lon": 12.5, "tz": "Europe/Rome"}
ARRAYS = [{"tilt": 30.0, "azimuth": 180.0, "power_kw": 6.0}]


def test_health(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_weather_returns_aggregates(client: TestClient) -> None:
    resp = client.get("/v1/weather", params=SITE)
    assert resp.status_code == 200
    body = resp.json()
    assert body["location"]["lat"] == 41.9
    assert body["ghi_annual_kwh_m2"] > 0
    assert len(body["ghi_monthly_kwh_m2"]) == 12
    assert isinstance(body["temp_air_mean_c"], float)
    assert body["series"] is None


def test_weather_series_on_demand(client: TestClient) -> None:
    resp = client.get("/v1/weather", params={**SITE, "resolution": "hourly"})
    assert resp.status_code == 200
    series = resp.json()["series"]
    assert series["resolution_minutes"] == 60
    assert len(series["columns"]["ghi_wm2"]) == 24


def test_weather_invalid_coordinates(client: TestClient) -> None:
    resp = client.get("/v1/weather", params={"lat": 999.0, "lon": 12.5})
    assert resp.status_code == 422


def test_production_returns_aggregates(client: TestClient) -> None:
    resp = client.post(
        "/v1/pv/production",
        json={
            "location": SITE,
            "arrays": ARRAYS,
            "inverter_power_kw": 6.0,
            "system_losses_pct": 14.0,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["installed_kw"] == 6.0
    assert body["annual_kwh"] > 0
    assert len(body["monthly_kwh"]) == 12
    assert body["specific_yield_kwh_per_kwp"] > 0
    assert body["series"] is None


def test_production_matches_engine_computation(client: TestClient) -> None:
    """The HTTP glue must not change the numbers the engine produces."""
    resp = client.post(
        "/v1/pv/production",
        json={"location": SITE, "arrays": ARRAYS, "inverter_power_kw": 6.0},
    )
    weather = app.state.provider.get_weather(**SITE)
    expected = pv_engine.annual_kwh(
        pv_engine.run_pv_arrays(
            weather,
            [pv_engine.PVArray(tilt=30.0, azimuth=180.0, power_kw=6.0)],
            lat=SITE["lat"],
            lon=SITE["lon"],
            tz=SITE["tz"],
            inverter_power_kw=6.0,
        )
    )
    assert resp.json()["annual_kwh"] == pytest.approx(expected, rel=1e-12)


def test_production_series_15min_and_hourly(client: TestClient) -> None:
    payload = {"location": SITE, "arrays": ARRAYS, "output": {"series": "15min"}}
    resp = client.post("/v1/pv/production", json=payload)
    series = resp.json()["series"]
    assert series["resolution_minutes"] == 15
    # 24 hourly samples → resample bins 00:00..23:00 = 4*24-3 = 93 points
    assert len(series["columns"]["kw"]) == 93

    payload["output"] = {"series": "hourly"}
    resp = client.post("/v1/pv/production", json=payload)
    series = resp.json()["series"]
    assert series["resolution_minutes"] == 60
    assert len(series["columns"]["kw"]) == 24


def test_production_default_inverter_is_total_dc(client: TestClient) -> None:
    resp = client.post(
        "/v1/pv/production",
        json={"location": SITE, "arrays": ARRAYS, "inverter_power_kw": None},
    )
    assert resp.status_code == 200
    assert resp.json()["inverter_power_kw"] == 6.0


def test_production_empty_arrays_rejected(client: TestClient) -> None:
    resp = client.post("/v1/pv/production", json={"location": SITE, "arrays": []})
    assert resp.status_code == 422


def test_production_multi_array(client: TestClient) -> None:
    arrays = [
        {"tilt": 30.0, "azimuth": 90.0, "power_kw": 3.0},
        {"tilt": 30.0, "azimuth": 270.0, "power_kw": 3.0},
    ]
    resp = client.post(
        "/v1/pv/production",
        json={"location": SITE, "arrays": arrays, "inverter_power_kw": 6.0},
    )
    assert resp.status_code == 200
    assert resp.json()["installed_kw"] == 6.0
    assert resp.json()["annual_kwh"] > 0


def test_production_unknown_model_is_a_client_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("API_KEY", "test-key")  # auth on: still a 400, not a 401
    resp = client.post(
        "/v1/pv/production",
        json={
            "location": SITE,
            "arrays": ARRAYS,
            "models": {"aoi": "not-a-real-model"},
        },
        headers={"X-API-Key": "test-key"},
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "invalid_model"


def test_pvgis_unavailable_returns_502(
    monkeypatch: pytest.MonkeyPatch, fake_network: dict[str, object]
) -> None:
    def _boom(lat: float, lon: float) -> tuple[pd.DataFrame, dict]:
        raise ConnectionError("PVGIS down")

    monkeypatch.setattr(pvlib.iotools, "get_pvgis_tmy", _boom)
    client = TestClient(app)

    resp = client.get("/v1/weather", params=SITE)
    assert resp.status_code == 502
    assert resp.json()["code"] == "pvgis_unavailable"

    resp = client.post("/v1/pv/production", json={"location": SITE, "arrays": ARRAYS})
    assert resp.status_code == 502


def test_batch_returns_one_result_per_site(client: TestClient) -> None:
    sites = [{"location": {**SITE, "lat": 41.9 + i}, "arrays": ARRAYS} for i in range(3)]
    resp = client.post("/v1/pv/production:batch", json={"sites": sites})
    assert resp.status_code == 200
    body = resp.json()
    assert body["n_sites"] == 3
    assert len(body["results"]) == 3
    assert all(r["annual_kwh"] > 0 for r in body["results"])


def test_batch_limit_is_configurable(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BATCH_MAX_SITES", "1")
    sites = [{"location": SITE, "arrays": ARRAYS} for _ in range(2)]
    resp = client.post("/v1/pv/production:batch", json={"sites": sites})
    assert resp.status_code == 400
    assert resp.json()["code"] == "too_many_sites"


def test_auth_disabled_by_default(client: TestClient) -> None:
    resp = client.get("/v1/weather", params=SITE)
    assert resp.status_code == 200


def test_auth_enforced_when_api_key_set(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    assert client.get("/v1/weather", params=SITE).status_code == 401
    ok = client.get("/v1/weather", params=SITE, headers={"X-API-Key": "test-key"})
    assert ok.status_code == 200


def test_invalid_timezone_is_422(client: TestClient) -> None:
    """A typo'd tz is client input, not a server error (5xx would be wrong)."""
    resp = client.get("/v1/weather", params={**SITE, "tz": "Not/AZone"})
    assert resp.status_code == 422

    resp = client.post(
        "/v1/pv/production",
        json={"location": {**SITE, "tz": "Rome/Italia"}, "arrays": ARRAYS},
    )
    assert resp.status_code == 422


def test_production_extended_model_params_change_output(client: TestClient) -> None:
    """gamma_pdc / racking_model / module_type must be client-configurable
    (plan §5 universality) with defaults = legacy pv-sim behavior."""
    base = {"location": SITE, "arrays": ARRAYS}
    default = client.post("/v1/pv/production", json=base).json()

    tuned = client.post("/v1/pv/production", json={**base, "models": {"gamma_pdc": -0.001}}).json()
    assert tuned["annual_kwh"] != default["annual_kwh"]

    glass = client.post(
        "/v1/pv/production", json={**base, "models": {"module_type": "glass_glass"}}
    ).json()
    assert glass["annual_kwh"] != default["annual_kwh"]


def test_production_rejects_too_many_arrays(client: TestClient) -> None:
    """Each facade runs its own ModelChain: bound the per-site work on the
    512 MB Render free instance (review: arrays had no upper limit)."""
    arrays = [{"tilt": 30.0, "azimuth": 180.0, "power_kw": 1.0}] * 21
    resp = client.post("/v1/pv/production", json={"location": SITE, "arrays": arrays})
    assert resp.status_code == 422


def test_batch_enforces_cumulative_array_budget(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sites × arrays per site must respect a batch-wide budget."""
    monkeypatch.setenv("BATCH_ARRAY_BUDGET", "5")
    site_arrays = [{"tilt": 30.0, "azimuth": 180.0, "power_kw": 2.0}] * 3

    over = [{"location": {**SITE, "lat": 41.9 + i}, "arrays": site_arrays} for i in range(2)]
    resp = client.post("/v1/pv/production:batch", json={"sites": over})
    assert resp.status_code == 400
    assert resp.json()["code"] == "too_many_arrays"

    under = [{"location": SITE, "arrays": site_arrays[:2]}]
    resp = client.post("/v1/pv/production:batch", json={"sites": under})
    assert resp.status_code == 200


def test_batch_partial_results_per_site(client: TestClient) -> None:
    """Option A: successes land in `results`, failures in `errors` with the
    site index — one bad candidate must not kill a roof-search batch."""
    sites = [
        {"location": SITE, "arrays": ARRAYS},
        {"location": SITE, "arrays": ARRAYS, "models": {"aoi": "not-a-real-model"}},
        {"location": {**SITE, "lat": 42.9}, "arrays": ARRAYS},
    ]
    resp = client.post("/v1/pv/production:batch", json={"sites": sites})
    assert resp.status_code == 200
    body = resp.json()
    assert body["n_sites"] == 3
    assert len(body["results"]) == 2
    assert len(body["errors"]) == 1
    assert body["errors"][0]["site_index"] == 1
    assert body["errors"][0]["code"] == "invalid_model"


def test_batch_pvgis_down_short_circuits_after_first_fetch(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """All sites share the weather source: one dead fetch fails the whole
    batch without N attempts against a down PVGIS."""
    calls = {"n": 0}

    def _boom(lat: float, lon: float) -> tuple[pd.DataFrame, dict]:
        calls["n"] += 1
        raise ConnectionError("PVGIS down")

    monkeypatch.setattr(pvlib.iotools, "get_pvgis_tmy", _boom)

    sites = [{"location": SITE, "arrays": ARRAYS} for _ in range(3)]
    resp = client.post("/v1/pv/production:batch", json={"sites": sites})
    body = resp.json()

    assert resp.status_code == 200
    assert body["results"] == []
    assert len(body["errors"]) == 3
    assert all(e["code"] == "pvgis_unavailable" for e in body["errors"])
    assert calls["n"] == 1


def test_errors_use_problem_json_shape(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """All error responses share one RFC-7807-ish shape and media type."""
    resp = client.get("/v1/weather", params={"lat": 999.0, "lon": 12.5})
    assert resp.status_code == 422
    assert resp.headers["content-type"].startswith("application/problem+json")
    body = resp.json()
    assert body["code"] == "validation_error"
    assert body["status"] == 422

    monkeypatch.setenv("API_KEY", "test-key")
    resp = client.get("/v1/weather", params=SITE)
    assert resp.status_code == 401
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.json()["code"] == "unauthorized"

    monkeypatch.delenv("API_KEY")

    def _boom(lat: float, lon: float) -> tuple[pd.DataFrame, dict]:
        raise ConnectionError("PVGIS down")

    monkeypatch.setattr(pvlib.iotools, "get_pvgis_tmy", _boom)
    resp = client.get("/v1/weather", params=SITE)
    assert resp.status_code == 502
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.json()["code"] == "pvgis_unavailable"


def test_invalid_config_fails_at_startup() -> None:
    """Misconfiguration must fail fast at boot, not as per-request 500s."""
    import os

    from src.service.main import app

    os.environ["BATCH_MAX_SITES"] = "not-a-number"
    try:
        with pytest.raises(RuntimeError, match="BATCH_MAX_SITES"):
            with TestClient(app):
                pass
    finally:
        del os.environ["BATCH_MAX_SITES"]


def test_pvgis_cache_size_configures_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """PVGIS_CACHE_SIZE flows from env into the service's provider (plan §7.4)."""
    from src.service import main

    monkeypatch.setenv("PVGIS_CACHE_SIZE", "2")
    assert main._build_provider().cache_maxsize == 2
