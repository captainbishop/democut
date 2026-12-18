from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.rate_limit import rate_limiter  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_rate_limiter_per_test() -> None:
    """Keep sliding-window rate limits isolated to each individual test."""
    rate_limiter.reset()
    yield
    rate_limiter.reset()
