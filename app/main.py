"""HTTP surface of the PDF Agent.

Contract (see ``backend/app/pdf_agent.py``, which is the client):

    GET  /health      -> {"status", "version", "ocr"}
    POST /v1/extract  -> multipart ``file`` [+ ``language``] ->
                         {"document", "provenance", "warnings", "pages", "ocr_used"}
    POST /v1/photo    -> multipart ``file`` -> {"photo": data-url | null}
    POST /v1/render   -> {"content", "template"} -> application/pdf

Errors always use ``{"error": {"code", "message", "details"}}``. No request or
document content is ever logged: only counters, durations and status codes.
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, File, Form, Request, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import errors
from app.config import get_settings
from app.extract import extract_cv
from app.logging import configure_logging, get_logger
from app.ocr import ocr_available
from app.photo import extract_profile_photo
from app.render import render_pdf
from app.sanitize import sanitize_pdf
from app.security import require_token

logger = get_logger("api")

settings = get_settings()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Structured logging is configured when the real server starts.

    Only counters and durations are logged, never document content.
    """
    configure_logging(get_settings().log_level)
    logger.info(
        "service_start",
        extra={"version": get_settings().version, "ocr": ocr_available()},
    )
    yield


app = FastAPI(
    title="ApplyMe PDF Agent",
    version=settings.version,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=_lifespan,
)


class RenderRequest(BaseModel):
    content: dict[str, Any] = Field(default_factory=dict)
    template: str = Field(default="classic", max_length=40)


def _request_id(request: Request) -> str:
    return request.headers.get("x-request-id") or uuid4().hex


@app.middleware("http")
async def _access_log(request: Request, call_next):  # type: ignore[no-untyped-def]
    started = time.perf_counter()
    response = await call_next(request)
    logger.info(
        "request",
        extra={
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        },
    )
    return response


@app.exception_handler(errors.ApiError)
async def _api_error_handler(request: Request, exc: errors.ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=exc.to_envelope(request_id=_request_id(request)),
    )


@app.exception_handler(RequestValidationError)
async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": errors.VALIDATION_ERROR,
                "message": "Invalid request payload.",
                "details": {"errors": jsonable_encoder(exc.errors())},
                "request_id": _request_id(request),
            }
        },
    )


@app.exception_handler(Exception)
async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled_error", extra={"reason": exc.__class__.__name__})
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": errors.INTERNAL_ERROR,
                "message": "The PDF service failed.",
                "details": {},
                "request_id": _request_id(request),
            }
        },
    )


async def _read_limited(upload: UploadFile, limit: int) -> bytes:
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise errors.payload_too_large(f"The file exceeds the {limit} byte limit.")
    return data


@app.get("/health")
def health() -> dict[str, Any]:
    """Liveness probe. Does not touch storage, the database or any document."""
    return {"status": "ok", "version": get_settings().version, "ocr": ocr_available()}


@app.post("/v1/extract")
async def extract_endpoint(
    request: Request,
    file: UploadFile = File(...),  # noqa: B008 - the FastAPI dependency idiom
    language: str | None = Form(default=None),
) -> dict[str, Any]:
    require_token(request)
    current = get_settings()
    raw = await _read_limited(file, current.max_bytes)

    sanitized = await run_in_threadpool(sanitize_pdf, raw, settings=current)
    extraction = await run_in_threadpool(
        extract_cv, sanitized.data, settings=current, language=language
    )

    logger.info(
        "extract_ok",
        extra={
            "bytes_in": len(raw),
            "bytes_out": len(sanitized.data),
            "pages": extraction.pages,
            "scanned_pages": len(extraction.scanned_pages),
            "ocr_used": extraction.ocr_used,
            "removed": len(sanitized.removed),
            "warnings": len(extraction.warnings) + len(sanitized.warnings),
        },
    )
    return {
        "document": extraction.document,
        "provenance": extraction.provenance,
        "warnings": [*sanitized.warnings, *extraction.warnings],
        "pages": extraction.pages,
        "ocr_used": extraction.ocr_used,
    }


@app.post("/v1/photo")
async def photo_endpoint(
    request: Request,
    file: UploadFile = File(...),  # noqa: B008 - the FastAPI dependency idiom
) -> dict[str, Any]:
    """Extract the profile photo only; used for CVs parsed before the feature."""
    require_token(request)
    current = get_settings()
    if not current.photo_enabled:
        return {"photo": None}
    raw = await _read_limited(file, current.max_bytes)
    sanitized = await run_in_threadpool(sanitize_pdf, raw, settings=current)
    photo = await run_in_threadpool(
        extract_profile_photo,
        sanitized.data,
        dpi=current.photo_dpi,
        offset=current.photo_offset,
    )
    return {"photo": photo}


@app.post("/v1/render")
async def render_endpoint(request: Request, payload: RenderRequest) -> Response:
    require_token(request)
    pdf_bytes = await run_in_threadpool(render_pdf, payload.content, payload.template)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "X-Request-Id": _request_id(request),
            "Content-Disposition": 'inline; filename="cv.pdf"',
            "Cache-Control": "no-store",
        },
    )
