"""Logging that can never leak a CV.

Only counters, durations and status codes are passed to ``extra``; the
redaction list below is a second line of defence for the day someone forgets.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

REDACTED = "[redacted]"

SENSITIVE_KEY_PARTS = (
    "authorization",
    "token",
    "secret",
    "password",
    "email",
    "phone",
    "cv",
    "resume",
    "document",
    "content",
    "text",
    "payload",
    "raw",
)

LOGGER_NAME = "pdfagent"


def is_sensitive(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in SENSITIVE_KEY_PARTS)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key in logging.LogRecord.__dict__ or key in {
                "message",
                "asctime",
                "args",
                "exc_info",
                "exc_text",
                "stack_info",
                "msg",
                "levelname",
                "levelno",
                "name",
                "pathname",
                "filename",
                "module",
                "lineno",
                "funcName",
                "created",
                "msecs",
                "relativeCreated",
                "thread",
                "threadName",
                "processName",
                "process",
                "taskName",
            }:
                continue
            payload[key] = REDACTED if is_sensitive(key) else value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, (level or "INFO").upper(), logging.INFO))
    logging.getLogger("uvicorn.access").disabled = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"{LOGGER_NAME}.{name}")
