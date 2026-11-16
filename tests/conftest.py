"""Pytest setup for the PDF Agent service."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SERVICE_DIR = Path(__file__).resolve().parent.parent
for candidate in (SERVICE_DIR, SERVICE_DIR / "tests"):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from app.config import get_settings  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_settings():
    """Settings are cached for the process; tests change the environment."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
