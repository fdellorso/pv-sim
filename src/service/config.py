"""Environment-driven configuration for the service (no shared web config)."""

from __future__ import annotations

import os


def api_key() -> str | None:
    """Shared secret for the X-API-Key header; empty/missing disables auth."""
    return os.getenv("API_KEY") or None


def batch_max_sites() -> int:
    """Maximum number of sites accepted by the batch endpoint."""
    return int(os.getenv("BATCH_MAX_SITES", "10"))


def batch_array_budget() -> int:
    """Cumulative array budget across all sites of one batch request."""
    return int(os.getenv("BATCH_ARRAY_BUDGET", "50"))
