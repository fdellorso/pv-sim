"""Golden vectors: the PV model must produce byte-identical results over time.

These values were captured from the implementation as it stood before the
``pv_model`` → ``pv`` package refactor (2026-12-05). They pin the numeric
contract also used to validate the future PHP port.
"""

from __future__ import annotations

import json
from pathlib import Path

from golden_fixtures import build_system_cases, build_weather_day

from src.engine.pv import PVSystemParams, run_pv_model

GOLDEN_PATH = Path(__file__).parent.parent / "golden" / "pv_model_single_array.json"


def _load_golden() -> dict:
    with GOLDEN_PATH.open() as fh:
        return json.load(fh)


def test_pv_model_matches_golden_vectors() -> None:
    golden = _load_golden()
    weather = build_weather_day()

    for name, kwargs in build_system_cases().items():
        expected = golden["cases"][name]
        ac = run_pv_model(weather, PVSystemParams(**kwargs))

        series_sum_kw = float(ac.sum())
        annual_kwh = series_sum_kw * 0.25  # 15-minute steps
        assert name in golden["cases"], f"missing golden case: {name}"
        assert len(ac) == expected["n_points"]
        assert annual_kwh == expected["annual_kwh"]
        assert series_sum_kw == expected["series_sum_kw"]
        assert float(ac.max()) == expected["max_kw"]
        assert float(ac.iloc[0]) == expected["first_kw"]
        assert float(ac.iloc[-1]) == expected["last_kw"]
