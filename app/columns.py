"""Detect the columns of a CV page.

CVs often use a narrow sidebar plus a main column. Reading the page as a single
block interleaves the two columns line by line, which breaks section detection
and produces "ESPERIENZA FORMAZIONE" headings. The gutter between columns is a
vertical band with no ink (images) or no words (text layer), so a coverage
profile is enough to split the page without a layout model.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True, slots=True)
class ColumnRange:
    """Horizontal slice of a page, in points (text) or pixels (images)."""

    x0: float
    x1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0


def _empty_runs(empty: np.ndarray, start: int, stop: int) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    run_start: int | None = None
    for index in range(start, stop):
        if empty[index] and run_start is None:
            run_start = index
        elif not empty[index] and run_start is not None:
            runs.append((run_start, index))
            run_start = None
    if run_start is not None:
        runs.append((run_start, stop))
    return runs


def _ranges_from_coverage(
    coverage: np.ndarray,
    *,
    min_gutter_ratio: float,
    margin_ratio: float,
    max_columns: int = 3,
) -> list[ColumnRange]:
    width = float(len(coverage))
    full = [ColumnRange(0.0, width)]
    if width < 200 or coverage.max() <= 0:
        return full

    margin = int(width * margin_ratio)
    stop = int(width - margin)
    if stop <= margin + 50:
        return full

    # A gutter is not *perfectly* empty: a header word or an accent can cross
    # it. Very low coverage is the practical signal.
    threshold = max(float(coverage.max()) * 0.01, 1e-6)
    empty = coverage < threshold
    min_gutter = max(16, int(width * min_gutter_ratio))
    candidates = [
        (start, end)
        for start, end in _empty_runs(empty, margin, stop)
        if end - start >= min_gutter
    ]
    if not candidates:
        return full

    total = float(coverage.sum())
    boundaries: list[float] = [0.0, width]
    for start, end in sorted(candidates, key=lambda run: run[1] - run[0], reverse=True):
        if len(boundaries) - 1 >= max_columns:
            break
        cut = (start + end) / 2
        # Every resulting column must carry real content, otherwise it is just
        # an indentation gap inside a single column.
        pieces = sorted(boundaries + [cut])
        columns = list(zip(pieces[:-1], pieces[1:], strict=False))
        shares = [
            float(coverage[int(left) : int(right)].sum()) / total
            for left, right in columns
        ]
        valid = all(
            share >= 0.08 and right - left >= width * 0.12
            for (left, right), share in zip(columns, shares, strict=True)
        )
        if valid:
            boundaries = pieces

    if len(boundaries) <= 2:
        return full
    return [
        ColumnRange(left, right)
        for left, right in zip(boundaries[:-1], boundaries[1:], strict=True)
    ]


def detect_image_columns(
    image: Any,
    *,
    ink_threshold: int = 200,
    min_gutter_ratio: float = 0.02,
    margin_ratio: float = 0.05,
) -> list[ColumnRange]:
    """Split a rendered page on the vertical whitespace between columns."""
    gray = np.asarray(image.convert("L"))
    if gray.ndim != 2 or gray.shape[1] < 200:
        return [ColumnRange(0.0, float(gray.shape[1] if gray.ndim == 2 else 0))]
    coverage = (gray < ink_threshold).mean(axis=0)
    return _ranges_from_coverage(
        coverage, min_gutter_ratio=min_gutter_ratio, margin_ratio=margin_ratio
    )


def detect_span_columns(
    spans: Sequence[tuple[float, float]],
    page_width: float,
    *,
    min_gutter_ratio: float = 0.02,
    margin_ratio: float = 0.05,
) -> list[ColumnRange]:
    """Split words/boxes on the vertical band no span crosses."""
    if page_width < 200 or len(spans) < 12:
        return [ColumnRange(0.0, page_width)]
    bins = max(1, int(page_width))
    coverage = np.zeros(bins, dtype=float)
    for x0, x1 in spans:
        left = max(0, min(bins - 1, int(x0)))
        right = max(left + 1, min(bins, int(x1)))
        coverage[left:right] += 1
    return _ranges_from_coverage(
        coverage, min_gutter_ratio=min_gutter_ratio, margin_ratio=margin_ratio
    )
