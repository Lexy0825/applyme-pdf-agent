"""Profile photo extraction from the first CV page.

The photo is optional: a text-only CV, or one without a recognisable face,
simply returns ``None``. Detection is local (OpenCV YuNet, vendored in
``assets``) so no model is downloaded at runtime and no image leaves the
service.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

ASSETS = Path(__file__).resolve().parent / "assets"
MODEL_PATH = ASSETS / "face_detection_yunet_2023mar.onnx"

DEFAULT_DPI = 180
DEFAULT_OFFSET = 0.35
MAX_SIDE = 320
JPEG_QUALITY = 82
# A CV photo is small: 28mm on A4 at 180 dpi is ~198px, and the face inside it
# is ~65px. A page-relative threshold of 5% (~74px) rejected exactly those
# photos, so the floor is lower and only guards against noise.
FACE_MIN_RATIO = 0.025
FACE_MIN_PIXELS = 28


def minimum_face_side(size: tuple[int, int]) -> int:
    """Smallest face side, in pixels, worth cropping on a page of ``size``."""
    if size[0] <= 0 or size[1] <= 0:
        return FACE_MIN_PIXELS
    return max(FACE_MIN_PIXELS, int(min(size) * FACE_MIN_RATIO))


def _detector() -> Any | None:
    """A fresh YuNet detector. Cheap, and safe across concurrent requests."""
    try:
        import cv2
    except ImportError:
        return None
    if not MODEL_PATH.exists():
        return None
    try:
        return cv2.FaceDetectorYN.create(
            str(MODEL_PATH), "", (320, 320), 0.6, 0.3, 5000
        )
    except Exception:  # noqa: BLE001 - optional model, never break parsing
        return None


def face_crop_box(
    face: tuple[int, int, int, int],
    page: tuple[int, int],
    *,
    offset: float = DEFAULT_OFFSET,
) -> tuple[int, int, int, int] | None:
    """Square crop around a face, padded by ``offset`` and clamped to the page."""
    x, y, width, height = face
    page_width, page_height = page
    if width <= 0 or height <= 0 or page_width <= 0 or page_height <= 0:
        return None
    side = int(round(max(width, height) * (1 + 2 * max(0.0, offset))))
    side = min(side, page_width, page_height)
    if side <= 0:
        return None
    centre_x = x + width / 2
    centre_y = y + height / 2
    left = min(max(0, int(round(centre_x - side / 2))), page_width - side)
    top = min(max(0, int(round(centre_y - side / 2))), page_height - side)
    return left, top, left + side, top + side


def extract_profile_photo(
    pdf_bytes: bytes,
    *,
    dpi: int = DEFAULT_DPI,
    offset: float = DEFAULT_OFFSET,
) -> str | None:
    """Return a small JPEG data URL for the largest face on page 1, if any."""
    detector = _detector()
    if detector is None or not pdf_bytes:
        return None

    import cv2
    import numpy as np
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(pdf_bytes)
    except Exception:  # noqa: BLE001 - optional endpoint, never fail a CV
        return None
    try:
        if len(document) == 0:
            return None
        image = document[0].render(scale=dpi / 72).to_pil().convert("RGB")
        try:
            frame = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
            detector.setInputSize((image.width, image.height))
            _, detected = detector.detect(frame)
            minimum = minimum_face_side(image.size)
            faces = [
                tuple(int(value) for value in row[:4])
                for row in (detected if detected is not None else [])
                if row[2] >= minimum and row[3] >= minimum
            ]
            if not faces:
                return None
            largest = max(faces, key=lambda face: face[2] * face[3])
            box = face_crop_box(largest, image.size, offset=offset)
            if box is None:
                return None
            crop = image.crop(box)
            crop.thumbnail((MAX_SIDE, MAX_SIDE))
            buffer = io.BytesIO()
            crop.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            crop.close()
        finally:
            image.close()
    except Exception:  # noqa: BLE001 - a photo must never fail the extraction
        return None
    finally:
        document.close()

    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"
