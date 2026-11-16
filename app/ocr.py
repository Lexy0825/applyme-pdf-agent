"""OCR for pages without a text layer (optional extra).

RapidOCR on onnxruntime (CPU): ``pip install .[ocr]``. It is opt-in because the
model download and the extra dependencies are heavy.

The engine returns a flat list of boxes; joining them as-is loses the reading
order and the spaces between words ("MarioRossi"). Text is therefore rebuilt
into lines: boxes sharing a baseline are grouped and sorted left to right.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.columns import detect_image_columns

Box = tuple[float, float, float, str]  # (y centre, x left, height, text)


@lru_cache(maxsize=1)
def _engine() -> Any | None:
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        return None
    try:
        # The default 2000 px side cap downscales a 300 dpi A4 page and loses
        # the spaces between words. 3600 keeps the rendered page at full size.
        return RapidOCR(max_side_len=3600)
    except Exception:  # noqa: BLE001 - a broken optional extra must not break the API
        return None


def ocr_available() -> bool:
    return _engine() is not None


def _boxes(items: Any) -> list[Box]:
    """Return one entry per recognised box."""
    boxes: list[Box] = []
    for item in items or []:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        text = str(item[1]).strip()
        if not text:
            continue
        try:
            points = [(float(point[0]), float(point[1])) for point in item[0]]
        except (TypeError, ValueError, IndexError):
            boxes.append((0.0, 0.0, 0.0, text))
            continue
        if not points:
            continue
        ys = [point[1] for point in points]
        xs = [point[0] for point in points]
        boxes.append((sum(ys) / len(ys), min(xs), max(ys) - min(ys), text))
    return boxes


def _lines(boxes: list[Box]) -> list[str]:
    """Group boxes by baseline, then order each line from left to right."""
    if not boxes:
        return []
    heights = [height for _, _, height, _ in boxes if height > 0]
    tolerance = max(4.0, 0.6 * (sum(heights) / len(heights))) if heights else 8.0

    ordered = sorted(boxes, key=lambda box: (box[0], box[1]))
    groups: list[list[Box]] = []
    for box in ordered:
        if groups and abs(box[0] - groups[-1][-1][0]) <= tolerance:
            groups[-1].append(box)
        else:
            groups.append([box])

    return [
        " ".join(text for _, _, _, text in sorted(group, key=lambda box: box[1])).strip()
        for group in groups
    ]


def ocr_pdf_pages(pdf_bytes: bytes, pages: list[int], *, dpi: int = 300) -> dict[int, str]:
    """OCR the requested 1-based page numbers; unknown pages are skipped.

    Each detected column is recognised on its own crop: the OCR engine sees a
    narrower image (more characters per pixel), and columns are emitted one
    after the other instead of interleaving their lines.
    """
    engine = _engine()
    if engine is None or not pages:
        return {}

    import pypdfium2 as pdfium

    result: dict[int, str] = {}
    document = pdfium.PdfDocument(pdf_bytes)
    try:
        total = len(document)
        for number in pages:
            if not 1 <= number <= total:
                continue
            image = document[number - 1].render(scale=dpi / 72).to_pil()
            try:
                width, height = image.size
                columns = detect_image_columns(image)
                blocks: list[str] = []
                for column in columns:
                    crop = (
                        image
                        if len(columns) == 1
                        else image.crop((int(column.x0), 0, int(column.x1), height))
                    )
                    try:
                        raw = engine(crop)
                    except Exception:  # noqa: BLE001 - one bad column must not lose the page
                        continue
                    finally:
                        if crop is not image:
                            crop.close()
                    detected = raw[0] if isinstance(raw, tuple) and raw else raw
                    lines = _lines(_boxes(detected))
                    if lines:
                        blocks.append("\n".join(lines))
                if blocks:
                    result[number] = "\n".join(blocks)
            finally:
                image.close()
    finally:
        document.close()
    return result
