"""OCR engines: Tesseract first on every machine, Windows OCR only when OCR_ENGINES lists it, fallback per page."""

from pathlib import Path
from unittest import mock

from regtrack.pipeline import ocr


def _settings(engines):
    """The settings with another OCR_ENGINES (Settings is frozen: a modified copy)."""
    import dataclasses

    from regtrack.config import get_settings

    changed = dataclasses.replace(get_settings(), ocr_engines=tuple(engines))
    return mock.patch("regtrack.config.get_settings", return_value=changed)


def test_default_order_does_not_use_windows_ocr():
    from regtrack.config import get_settings

    assert get_settings().ocr_engines[0] == "tesseract" and "windows_ocr" not in get_settings().ocr_engines
    with mock.patch.object(ocr, "usable", return_value=True):
        assert "windows_ocr" not in ocr.engine_order("IN")
    with _settings(["tesseract", "windows_ocr"]), mock.patch.object(ocr, "usable", return_value=True):
        assert ocr.engine_order("IN") == ["tesseract", "windows_ocr"]  # only when switched on


def test_no_engine_without_tesseract_on_a_server():
    with mock.patch.object(ocr, "tesseract_available", return_value=False):
        assert ocr.engine_order("IN", probe_ai=False) == []
        assert all(not e for e in ocr.status(["IN", "TH", "MY"]).values())


def test_fallback_keeps_the_better_reading():
    good = "Government of India Ministry of Road Transport and Highways notification " * 3

    def fake(path, page, engine, cc=None):
        return {"tesseract": ("x y", 0.1), "windows_ocr": (good, 0.9)}[engine]

    with mock.patch.object(ocr, "ocr_page", side_effect=fake):
        text, conf, engine = ocr.read_page(Path("x.pdf"), 1, ["tesseract", "windows_ocr"], "IN")
    assert engine == "windows_ocr" and conf == 0.9 and text == good

    calls = []

    def first_good(path, page, engine, cc=None):
        calls.append(engine)
        return good, 0.9

    with mock.patch.object(ocr, "ocr_page", side_effect=first_good):
        assert ocr.read_page(Path("x.pdf"), 1, ["tesseract", "qwen_vision"], "IN")[2] == "tesseract"
    assert calls == ["tesseract"]  # a good first reading: no second engine


def test_slow_ai_only_when_the_others_read_nothing():
    weak = "some words but not many real ones here, still more than fifty characters long"
    seen = []

    def fake(path, page, engine, cc=None):
        seen.append(engine)
        return weak, 0.3

    with mock.patch.object(ocr, "ocr_page", side_effect=fake):
        ocr.read_page(Path("x.pdf"), 1, ["tesseract", "qwen_vision"], "IN")
    assert seen == ["tesseract"]


def test_malay_reads_without_the_malay_package():
    with mock.patch.object(ocr, "tesseract_has", side_effect=lambda lang: lang == "eng"):
        assert ocr.tesseract_langs("MY") == "eng" and ocr.tesseract_langs("IN") == "eng"
        assert ocr.tesseract_langs("TH") is None  # Thai needs its own data
