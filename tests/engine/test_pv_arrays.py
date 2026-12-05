"""Tests for multi-facade arrays (arrays[]) in the PV model."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from golden_fixtures import build_weather_day

from src.engine.pv import PVArray, PVModelOptions, PVSystemParams, run_pv_arrays, run_pv_model

SYSTEM = {
    "lat": 41.9,
    "lon": 12.5,
    "tz": "Europe/Rome",
    "inverter_power_kw": 100.0,  # no clipping unless stated otherwise
    "system_losses_pct": 14.0,
}
EAST = PVArray(tilt=30.0, azimuth=90.0, power_kw=3.0)
WEST = PVArray(tilt=30.0, azimuth=270.0, power_kw=3.0)


def test_multi_array_is_sum_of_per_facade_contributions() -> None:
    weather = build_weather_day()

    east = run_pv_arrays(weather, [EAST], **SYSTEM)
    west = run_pv_arrays(weather, [WEST], **SYSTEM)
    both = run_pv_arrays(weather, [EAST, WEST], **SYSTEM)

    # float associativity: losses applied once vs per contribution → rtol only
    pd.testing.assert_series_equal(both, east + west, check_exact=False, rtol=1e-12, atol=1e-12)


def test_multi_array_clips_on_common_inverter() -> None:
    weather = build_weather_day()
    system = {**SYSTEM, "inverter_power_kw": 2.0, "system_losses_pct": 14.0}

    both = run_pv_arrays(weather, [EAST, WEST], **system)

    assert float(both.max()) <= 2.0 * (1 - 0.14) + 1e-9
    assert float(both.max()) > 0.0


def test_single_element_arrays_matches_run_pv_model() -> None:
    weather = build_weather_day()
    params = PVSystemParams(
        lat=41.9,
        lon=12.5,
        tz="Europe/Rome",
        power_kw=6.0,
        tilt=30.0,
        azimuth=180.0,
        inverter_power_kw=6.0,
        system_losses_pct=14.0,
    )

    via_arrays = run_pv_arrays(
        weather,
        [PVArray(tilt=30.0, azimuth=180.0, power_kw=6.0)],
        lat=params.lat,
        lon=params.lon,
        tz=params.tz,
        inverter_power_kw=params.inverter_power_kw,
        system_losses_pct=params.system_losses_pct,
    )
    via_params = run_pv_model(weather, params)

    pd.testing.assert_series_equal(via_arrays, via_params, check_exact=True)


def test_params_arrays_field_overrides_single_facade() -> None:
    weather = build_weather_day()
    params = PVSystemParams(
        lat=41.9,
        lon=12.5,
        tz="Europe/Rome",
        power_kw=6.0,
        tilt=30.0,
        azimuth=180.0,
        inverter_power_kw=100.0,
        arrays=(EAST, WEST),
    )

    combined = run_pv_model(weather, params)
    system = {"lat": 41.9, "lon": 12.5, "tz": "Europe/Rome", "inverter_power_kw": 100.0}
    east = run_pv_arrays(weather, [EAST], **system)
    west = run_pv_arrays(weather, [WEST], **system)

    pd.testing.assert_series_equal(combined, east + west, check_exact=False, rtol=1e-12, atol=1e-12)


def test_facade_energy_peaks_follow_orientation() -> None:
    """East contributes mainly in the morning, west in the afternoon."""
    weather = build_weather_day()
    east = run_pv_arrays(weather, [EAST], **SYSTEM)
    west = run_pv_arrays(weather, [WEST], **SYSTEM)

    hours = east.index.hour + east.index.minute / 60
    morning = (hours >= 7) & (hours <= 11)
    afternoon = (hours >= 14) & (hours <= 18)

    assert float(east[morning].sum()) > float(east[afternoon].sum())
    assert float(west[afternoon].sum()) > float(west[morning].sum())


def test_empty_arrays_is_rejected() -> None:
    weather = build_weather_day()
    with pytest.raises(ValueError):
        run_pv_arrays(weather, [], **SYSTEM)


def test_model_options_change_the_pvlib_models() -> None:
    weather = build_weather_day()

    base = run_pv_arrays(weather, [EAST], **SYSTEM)
    with_aoi = run_pv_arrays(weather, [EAST], **SYSTEM, models=PVModelOptions(aoi_model="ashrae"))
    assert not np.allclose(base.to_numpy(), with_aoi.to_numpy())


def test_default_model_options_match_baseline() -> None:
    weather = build_weather_day()

    base = run_pv_arrays(weather, [EAST], **SYSTEM)
    explicit = run_pv_arrays(weather, [EAST], **SYSTEM, models=PVModelOptions())
    pd.testing.assert_series_equal(explicit, base, check_exact=True)


def test_model_options_gamma_pdc_changes_output() -> None:
    """The panel temperature coefficient is economically meaningful
    (-0.25..-0.45 %/°C range) and must be client-configurable."""
    weather = build_weather_day()

    base = run_pv_arrays(weather, [EAST], **SYSTEM)
    other = run_pv_arrays(weather, [EAST], **SYSTEM, models=PVModelOptions(gamma_pdc=-0.001))
    assert not np.allclose(base.to_numpy(), other.to_numpy())


def test_model_options_racking_and_module_type_change_output() -> None:
    weather = build_weather_day()

    base = run_pv_arrays(weather, [EAST], **SYSTEM)
    glass = run_pv_arrays(
        weather, [EAST], **SYSTEM, models=PVModelOptions(module_type="glass_glass")
    )
    assert not np.allclose(base.to_numpy(), glass.to_numpy())
