"""FastAPI adapter exposing the pvlib engine as a generic HTTP service.

Endpoints:
- ``GET  /health``                  liveness (Render health check)
- ``GET  /v1/weather``              TMY irradiance/temperature aggregates
- ``POST /v1/pv/production``        PV production for one or more facades
- ``POST /v1/pv/production:batch``  the same for many sites (roof search)

Authentication is optional: set ``API_KEY`` to require ``X-API-Key``.
"""

from __future__ import annotations

from typing import Annotated, Literal, cast

import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from src.engine.pv import PVArray, PVModelOptions, annual_kwh, monthly_kwh, run_pv_arrays
from src.engine.weather import PvgisTmyProvider
from src.service import config
from src.service.schemas import (
    BatchRequest,
    BatchResponse,
    Location,
    ProductionRequest,
    ProductionResponse,
    SeriesPayload,
    Timezone,
    WeatherResponse,
)


class PvgisUnavailable(Exception):
    """The weather source (PVGIS) could not be reached."""


class InvalidModel(Exception):
    """The requested pvlib model choice does not exist."""


class TooManySites(Exception):
    """The batch request exceeds the configured site limit."""


class TooManyArrays(Exception):
    """The batch request exceeds the configured cumulative array budget."""


app = FastAPI(
    title="pvlib-service",
    version="1.0.0",
    description="Generic pvlib PV production and TMY weather API.",
)
app.state.provider = PvgisTmyProvider()


@app.exception_handler(PvgisUnavailable)
def _pvgis_unavailable_handler(request: Request, exc: PvgisUnavailable) -> JSONResponse:
    return JSONResponse(status_code=502, content={"code": "pvgis_unavailable", "message": str(exc)})


@app.exception_handler(InvalidModel)
def _invalid_model_handler(request: Request, exc: InvalidModel) -> JSONResponse:
    return JSONResponse(status_code=400, content={"code": "invalid_model", "message": str(exc)})


@app.exception_handler(TooManySites)
def _too_many_sites_handler(request: Request, exc: TooManySites) -> JSONResponse:
    return JSONResponse(status_code=400, content={"code": "too_many_sites", "message": str(exc)})


@app.exception_handler(TooManyArrays)
def _too_many_arrays_handler(request: Request, exc: TooManyArrays) -> JSONResponse:
    return JSONResponse(status_code=400, content={"code": "too_many_arrays", "message": str(exc)})


def _require_api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    expected = config.api_key()
    if expected is not None and x_api_key != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


def _fetch_weather(location: Location, year: int) -> pd.DataFrame:
    try:
        return app.state.provider.get_weather(location.lat, location.lon, location.tz, year)
    except (ConnectionError, TimeoutError, OSError) as exc:
        raise PvgisUnavailable(str(exc)) from exc


def _series_payload(frame: pd.DataFrame, minutes: int, start: pd.Timestamp) -> SeriesPayload:
    return SeriesPayload(
        resolution_minutes=minutes,
        start=start.isoformat(),
        columns={name: [float(v) for v in frame[name].to_numpy()] for name in frame.columns},
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/weather", dependencies=[Depends(_require_api_key)])
def weather(
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
    tz: Annotated[Timezone, Query()] = "UTC",
    year: Annotated[int, Query(ge=1900, le=2100)] = 2020,
    resolution: Literal["15min", "hourly"] | None = None,
) -> WeatherResponse:
    location = Location(lat=lat, lon=lon, tz=tz)
    frame = _fetch_weather(location, year)

    series = None
    if resolution is not None:
        if resolution == "hourly":
            series_frame = frame.resample("1h").mean()
            minutes = 60
        else:
            series_frame = frame.copy()
            minutes = 15
        series_frame = series_frame.rename(
            columns={
                "ghi": "ghi_wm2",
                "dni": "dni_wm2",
                "dhi": "dhi_wm2",
                "temp_air": "temp_air_c",
            }
        )
        series = _series_payload(
            series_frame,
            minutes,
            cast(pd.Timestamp, cast(pd.DatetimeIndex, series_frame.index)[0]),
        )

    ghi = cast(pd.Series, frame["ghi"])
    temp_air = cast(pd.Series, frame["temp_air"])
    return WeatherResponse(
        location=location,
        ghi_annual_kwh_m2=annual_kwh(ghi) / 1000.0,
        ghi_monthly_kwh_m2=[v / 1000.0 for v in monthly_kwh(ghi)],
        temp_air_mean_c=float(temp_air.mean()),
        n_points=len(frame),
        series=series,
    )


def _production_result(req: ProductionRequest, *, allow_series: bool) -> ProductionResponse:
    frame = _fetch_weather(req.location, req.year)
    arrays = [PVArray(tilt=a.tilt, azimuth=a.azimuth, power_kw=a.power_kw) for a in req.arrays]
    installed = sum(a.power_kw for a in req.arrays)
    inverter = req.inverter_power_kw if req.inverter_power_kw is not None else installed
    models = PVModelOptions(
        temperature_model=req.models.temperature,
        aoi_model=req.models.aoi,
        spectral_model=req.models.spectral,
        gamma_pdc=req.models.gamma_pdc,
        racking_model=req.models.racking_model,
        module_type=req.models.module_type,
    )

    try:
        ac = run_pv_arrays(
            frame,
            arrays,
            lat=req.location.lat,
            lon=req.location.lon,
            tz=req.location.tz,
            inverter_power_kw=inverter,
            system_losses_pct=req.system_losses_pct,
            models=models,
        )
    except (ValueError, KeyError) as exc:
        raise InvalidModel(str(exc)) from exc

    annual = annual_kwh(ac)
    series = None
    if allow_series and req.output.series is not None:
        if req.output.series == "hourly":
            series_frame = ac.resample("1h").mean()
            minutes = 60
        else:
            series_frame = ac
            minutes = 15
        start = cast(pd.Timestamp, cast(pd.DatetimeIndex, series_frame.index)[0])
        series = SeriesPayload(
            resolution_minutes=minutes,
            start=start.isoformat(),
            columns={"kw": [float(v) for v in series_frame.to_numpy()]},
        )

    return ProductionResponse(
        location=req.location,
        inverter_power_kw=inverter,
        installed_kw=installed,
        annual_kwh=annual,
        monthly_kwh=monthly_kwh(ac),
        specific_yield_kwh_per_kwp=annual / installed,
        series=series,
    )


@app.post("/v1/pv/production", dependencies=[Depends(_require_api_key)])
def production(req: ProductionRequest) -> ProductionResponse:
    return _production_result(req, allow_series=True)


@app.post("/v1/pv/production:batch", dependencies=[Depends(_require_api_key)])
def production_batch(req: BatchRequest) -> BatchResponse:
    limit = config.batch_max_sites()
    if len(req.sites) > limit:
        raise TooManySites(f"at most {limit} sites per request (got {len(req.sites)})")
    budget = config.batch_array_budget()
    total_arrays = sum(len(site.arrays) for site in req.sites)
    if total_arrays > budget:
        raise TooManyArrays(f"at most {budget} arrays per batch request (got {total_arrays})")
    results = [_production_result(site, allow_series=False) for site in req.sites]
    return BatchResponse(n_sites=len(results), results=results)
