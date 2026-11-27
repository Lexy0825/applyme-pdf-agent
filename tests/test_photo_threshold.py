"""Regression: the face-size floor must accept a normal CV photo."""

from __future__ import annotations

from app.photo import minimum_face_side


def test_a4_at_180_dpi_accepts_the_face_of_a_28mm_photo():
    # Page 1 of A4 at 180 dpi is 1489 x 2105 px. The face inside a 28 mm photo
    # is about 65 px wide, and it used to be filtered out by a 74 px floor.
    floor = minimum_face_side((1489, 2105))
    assert floor <= 65
    assert floor >= 24


def test_small_pages_keep_the_absolute_floor():
    assert minimum_face_side((300, 400)) == 28


def test_degenerate_size_is_safe():
    assert minimum_face_side((0, 0)) == 28
