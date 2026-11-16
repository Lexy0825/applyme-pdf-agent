"""Column detection: the gutter of a two-column page must split the page."""

from __future__ import annotations

from PIL import Image, ImageDraw

from app.columns import detect_image_columns, detect_span_columns


def _page(*blocks: tuple[int, int, int, int]) -> Image.Image:
    image = Image.new("L", (1000, 700), color=255)
    draw = ImageDraw.Draw(image)
    for x0, x1, y0, y1 in blocks:
        draw.rectangle((x0, y0, x1, y1), fill=0)
    return image


def test_two_columns_are_split_on_the_gutter() -> None:
    image = _page((60, 380, 40, 660), (520, 940, 40, 660))

    columns = detect_image_columns(image)

    assert len(columns) == 2
    # The cut falls inside the gutter, never inside a text block.
    assert 380 <= columns[0].x1 <= 520
    assert columns[1].x0 == columns[0].x1
    assert all(column.width > 300 for column in columns)


def test_single_column_page_stays_whole() -> None:
    image = _page((60, 940, 40, 660))

    columns = detect_image_columns(image)

    assert len(columns) == 1
    assert columns[0].x0 <= 1 and columns[0].x1 >= 999


def test_short_span_list_is_not_split() -> None:
    spans = [(60, 200), (210, 300)]

    assert len(detect_span_columns(spans, 1000)) == 1


def test_words_in_two_columns_are_split() -> None:
    spans = [(60, 170)] * 8 + [(560, 700)] * 8

    columns = detect_span_columns(spans, 1000)

    assert len(columns) == 2
    assert 170 <= columns[0].x1 <= 560
    assert columns[0].x0 == 0 and columns[1].x1 == 1000
