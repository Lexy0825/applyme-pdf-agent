"""Typed errors with the machine-readable envelope the backend already expects."""

from __future__ import annotations

from typing import Any

VALIDATION_ERROR = "validation_error"
UNAUTHORIZED = "unauthorized"
PAYLOAD_TOO_LARGE = "payload_too_large"
UNSUPPORTED_MEDIA = "unsupported_media_type"
RENDERER_UNAVAILABLE = "renderer_unavailable"
RENDER_FAILED = "render_failed"
INTERNAL_ERROR = "internal_error"


class ApiError(Exception):
    """An error that maps to ``{"error": {"code", "message", "details"}}``."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}

    def to_envelope(self, request_id: str | None = None) -> dict[str, Any]:
        error: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "details": self.details,
        }
        if request_id:
            error["request_id"] = request_id
        return {"error": error}


def unauthorized(message: str = "Missing or invalid service token.") -> ApiError:
    return ApiError(401, UNAUTHORIZED, message)


def bad_request(message: str, *, code: str = VALIDATION_ERROR) -> ApiError:
    return ApiError(400, code, message)


def payload_too_large(message: str) -> ApiError:
    return ApiError(413, PAYLOAD_TOO_LARGE, message)


def renderer_unavailable(message: str) -> ApiError:
    return ApiError(503, RENDERER_UNAVAILABLE, message)


def render_failed(message: str) -> ApiError:
    return ApiError(500, RENDER_FAILED, message)
