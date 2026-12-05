"""Environment-driven configuration for the service (no shared web config).

All numeric settings are validated at startup (``validate()``) so a
misconfiguration fails fast at boot instead of as per-request 500s.
"""

from __future__ import annotations

import os


def _positive_int(name: str, default: str) -> int:
    raw = os.getenv(name, default)
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a positive integer (got {raw!r})") from exc
    if value < 1:
        raise RuntimeError(f"{name} must be >= 1 (got {value})")
    return value


def api_key() -> str | None:
    """Shared secret for the X-API-Key header; empty/missing disables auth."""
    return os.getenv("API_KEY") or None


def batch_max_sites() -> int:
    """Maximum number of sites accepted by the batch endpoint."""
    return _positive_int("BATCH_MAX_SITES", "10")


def batch_array_budget() -> int:
    """Cumulative array budget across all sites of one batch request."""
    return _positive_int("BATCH_ARRAY_BUDGET", "50")


def pvgis_cache_size() -> int:
    """Sites held in the in-process PVGIS fetch cache (LRU)."""
    return _positive_int("PVGIS_CACHE_SIZE", "32")


def validate() -> None:
    """Parse every setting eagerly; called from the app lifespan."""
    api_key()
    batch_max_sites()
    batch_array_budget()
    pvgis_cache_size()
