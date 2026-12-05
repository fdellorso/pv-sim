"""Remote PV computation through the pvlib HTTP service (pvlib-service).

Used when ``PVLIB_ENDPOINT`` is configured: the year-1 AC power series is
fetched from ``POST /v1/pv/production`` instead of being computed locally,
so pv-sim and remote clients share the exact same calculation.
"""

from __future__ import annotations

import httpx
import pandas as pd

from src.engine.pv.model import PVSystemParams


class PvSourceError(RuntimeError):
    """The remote pvlib service could not provide the series."""


class HttpPvSource:
    """Year-1 PV series (kW, 15 min) from a pvlib service endpoint."""

    def __init__(
        self, endpoint: str, *, api_key: str | None = None, timeout_s: float = 120.0
    ) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._api_key = api_key or None
        self._timeout_s = timeout_s

    def compute_series(self, params: PVSystemParams) -> pd.Series:
        payload = {
            "location": {"lat": params.lat, "lon": params.lon, "tz": params.tz},
            "arrays": [
                {"tilt": params.tilt, "azimuth": params.azimuth, "power_kw": params.power_kw}
            ],
            "inverter_power_kw": params.inverter_power_kw,
            "system_losses_pct": params.system_losses_pct,
            "output": {"series": "15min"},
        }
        headers = {"X-API-Key": self._api_key} if self._api_key else {}
        try:
            response = httpx.post(
                f"{self._endpoint}/v1/pv/production",
                json=payload,
                timeout=self._timeout_s,
                headers=headers,
            )
            response.raise_for_status()
            body = response.json()
            series = body["series"]
            if not isinstance(series, dict):
                raise PvSourceError("service returned no series")
            columns = series["columns"]
            kw = [float(v) for v in columns["kw"]]
            minutes = int(series["resolution_minutes"])
            # the service serializes a fixed-offset ISO instant (+01:00);
            # convert to the site timezone so DST labels match the local engine
            # (charts plot index.hour and would otherwise shift by one hour)
            start = pd.Timestamp(series["start"]).tz_convert(params.tz)
        except PvSourceError:
            raise
        except httpx.HTTPError as exc:
            raise PvSourceError(f"HTTP failure calling {self._endpoint}: {exc}") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise PvSourceError(f"unexpected response from {self._endpoint}: {exc}") from exc

        index = pd.date_range(start=start, periods=len(kw), freq=f"{minutes}min")
        return pd.Series(kw, index=index, name="ac_power_kw")
