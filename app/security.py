"""Service-to-service authentication.

The browser never talks to this service: the backend sends a shared bearer
token. Comparison is constant-time and an unset token means "loopback only".
"""

from __future__ import annotations

import hmac

from starlette.requests import Request

from app import errors
from app.config import get_settings


def _bearer(header: str | None) -> str:
    value = (header or "").strip()
    if value.lower().startswith("bearer "):
        return value[7:].strip()
    return value


def require_token(request: Request) -> None:
    """Raise 401 unless the request carries the configured token."""
    expected = get_settings().token
    if not expected:
        return
    provided = _bearer(request.headers.get("authorization"))
    if not provided or not hmac.compare_digest(provided, expected):
        raise errors.unauthorized()
