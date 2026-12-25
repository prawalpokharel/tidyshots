"""Naming accuracy on the labelled set of 46 made-up screenshots (tests/evalset.py)."""

import pytest

from tidyshots import ocr

import evalset


@pytest.mark.skipif("vision" not in ocr.available_engines(), reason="needs Apple Vision")
def test_accuracy_with_apple_vision(tmp_path):
    _, rows = evalset.evaluate(tmp_path, "vision")
    assert len(rows) >= 40
    wrong_folder = [(c.name, got) for c, got, _, ok, _ in rows if not ok]
    poor_name = [(c.name, name) for c, _, name, _, ok in rows if not ok]
    assert len(wrong_folder) <= 2, wrong_folder       # at least 95% in the right folder
    assert len(poor_name) <= 4, poor_name             # at least 90% with a useful name


@pytest.mark.skipif("tesseract" not in ocr.available_engines(), reason="needs tesseract")
def test_accuracy_with_tesseract(tmp_path):
    _, rows = evalset.evaluate(tmp_path, "tesseract")
    right = sum(ok for _, _, _, ok, _ in rows)
    assert right >= len(rows) * 0.75, [(c.name, got) for c, got, _, ok, _ in rows if not ok]
