"""Request/response schemas for the pvlib service API."""

from __future__ import annotations

from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, BaseModel, Field


def _validate_timezone(value: str) -> str:
    """Reject unknown IANA timezones at validation time (422, not 500)."""
    try:
        ZoneInfo(value)
    except (KeyError, ValueError, OSError) as exc:
        raise ValueError(f"unknown timezone: {value!r}") from exc
    return value


Timezone = Annotated[str, AfterValidator(_validate_timezone)]

# Each facade runs its own pvlib ModelChain on the full-year series: bound the
# per-site work so one request cannot exhaust the Render free instance (512 MB).
MAX_ARRAYS_PER_SITE = 20


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    tz: Timezone = "UTC"


class ArraySpec(BaseModel):
    tilt: float = Field(ge=0, le=90)
    azimuth: float = Field(ge=0, le=360)
    power_kw: float = Field(gt=0, le=1000)


class ModelSpec(BaseModel):
    """pvlib model choices; free strings validated by pvlib itself."""

    temperature: str = "sapm"
    aoi: str = "no_loss"
    spectral: str = "no_loss"
    gamma_pdc: float = -0.004
    racking_model: str = "open_rack"
    module_type: str = "glass_polymer"


class OutputSpec(BaseModel):
    series: Literal["15min", "hourly"] | None = None


class ProductionRequest(BaseModel):
    location: Location
    arrays: list[ArraySpec] = Field(min_length=1, max_length=MAX_ARRAYS_PER_SITE)
    inverter_power_kw: float | None = Field(default=None, gt=0)
    system_losses_pct: float = Field(default=14.0, ge=0, le=100)
    models: ModelSpec = Field(default_factory=ModelSpec)
    output: OutputSpec = Field(default_factory=OutputSpec)
    year: int = Field(default=2020, ge=1900, le=2100)


class BatchRequest(BaseModel):
    sites: list[ProductionRequest] = Field(min_length=1)


class BatchSiteError(BaseModel):
    """A site that failed inside an otherwise valid batch request."""

    site_index: int
    code: str
    message: str


class SeriesPayload(BaseModel):
    resolution_minutes: int
    start: str
    columns: dict[str, list[float]]


class ProductionResponse(BaseModel):
    location: Location
    inverter_power_kw: float
    installed_kw: float
    annual_kwh: float
    monthly_kwh: list[float]
    specific_yield_kwh_per_kwp: float
    series: SeriesPayload | None = None


class WeatherResponse(BaseModel):
    location: Location
    ghi_annual_kwh_m2: float
    ghi_monthly_kwh_m2: list[float]
    temp_air_mean_c: float
    n_points: int
    series: SeriesPayload | None = None


class BatchResponse(BaseModel):
    n_sites: int
    results: list[ProductionResponse]
    errors: list[BatchSiteError] = Field(default_factory=list)
