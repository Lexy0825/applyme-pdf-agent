"""Runtime configuration, read from ``PDF_AGENT_*`` environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Service configuration.

    Guard rails are part of the contract: a CV is a small document, so anything
    larger than ``max_bytes`` or longer than ``max_pages`` is refused before a
    parser ever touches it.
    """

    model_config = SettingsConfigDict(
        env_prefix="PDF_AGENT_",
        env_file=(str(SERVICE_DIR / ".env"),),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        str_strip_whitespace=True,
    )

    version: str = "0.1.0"
    log_level: str = "INFO"

    # Shared secret checked against the Authorization header. Empty disables
    # the check, which is only acceptable on a loopback development machine.
    token: str = ""

    max_bytes: int = 8 * 1024 * 1024
    max_pages: int = 12

    # A page with less text than this is treated as a scan without a text layer.
    min_chars_per_page: int = 120

    # auto | weasyprint | xhtml2pdf
    renderer: str = "auto"

    # OCR is opt-in: it needs the optional extra and a heavy model download.
    ocr_enabled: bool = False

    # Optional profile photo: first page, largest face + padding, no upload.
    photo_enabled: bool = True
    photo_dpi: int = 180
    photo_offset: float = 0.35
    # Rendering resolution for OCR. 300 dpi separates adjacent words far better
    # than 200 dpi (verified: "MarioRossi" -> "Mario Rossi") at a lower cost.
    ocr_dpi: int = 300


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
