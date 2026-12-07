"""OCR for scanned pages (< 100 chars of text layer).

Engines (OCR_ENGINES in .env sets the order; default tesseract, qwen_vision):
  tesseract     - open source, any operating system (Linux servers, Windows, macOS, Docker); languages per installed
                  package (eng, tha, msa). The engine a deployment relies on: the laptop and any server read alike.
  qwen_vision   - the LM Studio Qwen model, one page image per call (if it accepts images); slow, for pages
                  Tesseract cannot read
  windows_ocr   - Windows.Media.Ocr, Windows 10/11 only; off unless OCR_ENGINES lists it
For each page the first engine that can read the country's script is used; when it fails or reads the page badly
(confidence below LOW_CONFIDENCE) the next ones are tried and the best reading is kept (read_page).
If no engine is available the file stays at stage 'text' with scanned_pages set.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)
DPI = 200
WORD = re.compile(r"[A-Za-z]{2,}")
COMMON = set(
    """the of and to in a is that for be by with as on or this shall any under such which from
notification rule rules vehicle vehicles motor government central india section sub said date new delhi
ministry road transport highways no namely amendment hereby following published gazette part ii extraordinary
order made act year with effect provided be may an at are has have it its not other all""".split()
)


class OcrPage(BaseModel):
    text: str = Field(description="All text visible on the page, in reading order, plain text")
    english: bool = Field(description="True if the page is mainly English")


def render_png(pdf_path: Path, page_no: int, dpi: int = DPI) -> bytes:
    import pymupdf

    with pymupdf.open(pdf_path) as d:
        pg = d[page_no - 1]
        return pg.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY).tobytes("png")


THAI = re.compile("[ก-๛]")
THAI_GAP = re.compile("(?<=[ก-๛]) +(?=[ก-๛])")  # Tesseract's spaces between Thai letters
THAI_WORDS = ("มาตรฐาน", "ผลิตภัณฑ์", "อุตสาหกรรม", "ที่", "และ", "ของ", "ให้", "ใน", "การ", "ตาม", "ต้อง", "รถ")


def join_thai(text: str) -> str:
    """'ท ่ อ ไอ เส ี ย' -> 'ท่อไอเสีย': Thai has no spaces between letters; Tesseract's Thai output adds them."""
    return THAI_GAP.sub("", text)


def thai_confidence(text: str) -> float:
    """Share of Thai letters / digits / usual punctuation among the characters, scaled by common Thai words."""
    chars = [c for c in text if not c.isspace()]
    if len(chars) < 20:
        return 0.0
    ok = sum(1 for c in chars if THAI.match(c) or c.isdigit() or c in ".,()-/:%")
    words = sum(text.count(w) for w in THAI_WORDS)
    return round(min(1.0, ok / len(chars) * min(1.0, 0.5 + words / 10)), 3)


def heuristic_confidence(text: str) -> float:
    """No engine here reports a calibrated score; estimate from the share of recognisable words (Thai or English)."""
    if len(THAI.findall(text)) > len(re.findall(r"[A-Za-z]", text)):
        return thai_confidence(text)
    tokens = text.split()
    if len(tokens) < 5:
        return 0.0
    good = sum(1 for t in tokens if GOOD_TOKEN.match(t))
    common = sum(1 for t in tokens if t.strip(".,;:()").lower() in COMMON)
    return round(min(1.0, good / len(tokens) * min(1.0, 0.5 + 2 * common / len(tokens))), 3)


GOOD_TOKEN = re.compile(
    r"^[(\[\"']?(?:[A-Z]?[a-z]+|[A-Z]+|\d+(?:[.,/\-]\d+)*(?:st|nd|rd|th)?|[A-Z]\.(?:[A-Z]\.)*)"
    r"(?:\([A-Za-z0-9]+\))?[)\]\"']?[.,;:\-—]*$"
)


# ------------------------------------------------------------------ engines
# OCR language per country: Thai script needs Thai; Malay (Latin script) reads well with English
OCR_LANG = {"TH": ("th", "tha+eng"), "MY": ("en-US", "eng+msa"), "IN": ("en-US", "eng")}


def ocr_lang(cc: str | None) -> tuple[str, str]:
    """(Windows OCR language tag, tesseract -l) for a country; English for any other."""
    return OCR_LANG.get((cc or "").upper(), ("en-US", "eng"))


@lru_cache(maxsize=8)
def windows_language_installed(tag: str) -> bool:
    """Windows OCR has only the languages installed in Settings (Thai: Language & region > Thai, with OCR)."""
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine

        return bool(OcrEngine.is_language_supported(Language(tag)))
    except Exception:  # noqa: BLE001
        return False


@lru_cache(maxsize=1)
def windows_ocr_available() -> bool:
    try:
        from winrt.windows.globalization import Language  # noqa: F401
        from winrt.windows.media.ocr import OcrEngine

        return OcrEngine.try_create_from_language(Language("en-US")) is not None
    except Exception:  # noqa: BLE001
        return False


async def _win_ocr_async(png: bytes, lang: str = "en-US") -> str:
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    stream = InMemoryRandomAccessStream()
    w = DataWriter(stream)
    w.write_bytes(png)
    await w.store_async()
    await w.flush_async()
    w.detach_stream()
    stream.seek(0)
    decoder = await BitmapDecoder.create_async(stream)
    bmp = await decoder.get_software_bitmap_async()
    engine = OcrEngine.try_create_from_language(Language(lang))
    res = await engine.recognize_async(bmp)
    return "\n".join(line.text for line in res.lines)


def windows_ocr(png: bytes, lang: str = "en-US") -> str:
    return asyncio.run(_win_ocr_async(png, lang))


def tesseract_cmd() -> str | None:
    """TESSERACT_CMD (e.g. D:/tesseract/Library/bin/tesseract.exe, a conda-forge env), else tesseract on PATH."""
    from regtrack.config import get_settings

    cmd = get_settings().tesseract_cmd
    return str(cmd) if cmd and Path(cmd).exists() else shutil.which("tesseract")


def _tess_env() -> dict:
    import os

    from regtrack.config import get_settings

    env = dict(os.environ)
    if get_settings().tessdata_prefix:
        env["TESSDATA_PREFIX"] = str(get_settings().tessdata_prefix)
    return env


def tesseract_available() -> bool:
    return tesseract_cmd() is not None


def tesseract_ocr(png: bytes, lang: str = "eng") -> str:
    r = subprocess.run(
        [tesseract_cmd(), "stdin", "stdout", "-l", lang], input=png, capture_output=True, timeout=300, env=_tess_env()
    )
    return r.stdout.decode("utf-8", "ignore")


_vision_ok: bool | None = None


def qwen_vision_available() -> bool:
    """Probe once per process: does the LM Studio model accept an image?"""
    global _vision_ok
    if _vision_ok is not None:
        return _vision_ok
    from regtrack import llm

    ok, _ = llm.reachable()
    if not ok:
        return False  # do not cache: the laptop may come back
    try:
        import pymupdf

        doc = pymupdf.open()
        page = doc.new_page(width=300, height=100)
        page.insert_text((20, 60), "MOTOR VEHICLES 42", fontsize=20)
        png = page.get_pixmap(dpi=100).tobytes("png")
        r = llm.structured_with_image(
            OcrPage, "You transcribe page images.", "Transcribe this image.", png, timeout=120
        )
        _vision_ok = "42" in r.text
    except Exception as e:  # noqa: BLE001
        log.info("Qwen vision probe failed: %s", e)
        _vision_ok = False
    return _vision_ok


QWEN_OCR_PROMPT = {  # per country: the page's language and the numbers that must stay exact
    "IN": ("scanned Indian Gazette pages", "Keep numbers, dates and G.S.R./S.O. numbers exact."),
    "TH": (
        "scanned Thai regulatory documents (Thai script, sometimes English)",
        "Write Thai in Thai script exactly as printed; keep มอก. numbers, Thai or Arabic numerals and dates exact.",
    ),
    "MY": (
        "scanned Malaysian regulatory documents (Malay or English)",
        "Keep P.U. (A) numbers, Act numbers and dates exact.",
    ),
}


def qwen_ocr(png: bytes, cc: str | None = None) -> str:
    from regtrack import llm

    what, keep = QWEN_OCR_PROMPT.get((cc or "IN").upper(), QWEN_OCR_PROMPT["IN"])
    r = llm.structured_with_image(
        OcrPage,
        f"You transcribe {what} exactly. Output plain text only, no commentary, no translation.",
        f"Transcribe all text on this page in reading order. {keep}",
        png,
    )
    return r.text


@lru_cache(maxsize=4)
def tesseract_has(lang: str) -> bool:
    """tesseract --list-langs includes this traineddata (Thai: 'tha', from the installer's language options)."""
    if not tesseract_available():
        return False
    r = subprocess.run([tesseract_cmd(), "--list-langs"], capture_output=True, timeout=30, env=_tess_env())
    return lang in r.stdout.decode("utf-8", "ignore").split()


ENGINES = ("tesseract", "qwen_vision", "windows_ocr")
LOW_CONFIDENCE = 0.6  # below this a reading is retried with the next engine (stages.LOW_OCR flags it)
MIN_CHARS = 50  # fewer characters: the engine read nothing useful


def tesseract_langs(cc: str | None) -> str | None:
    """The country's Tesseract languages that are installed (Malay without 'msa' reads with English); None when
    the script the country needs is missing (Thai without 'tha')."""
    want = ocr_lang(cc)[1].split("+")
    have = [x for x in want if tesseract_has(x)]
    return "+".join(have) if have and have[0] == want[0] else None


def usable(engine: str, cc: str | None, probe_ai: bool = True) -> bool:
    """Installed here, and able to read the country's script."""
    if engine == "tesseract":
        return tesseract_available() and tesseract_langs(cc) is not None
    if engine == "windows_ocr":
        return windows_ocr_available() and windows_language_installed(ocr_lang(cc)[0])
    if engine == "qwen_vision":
        return probe_ai and qwen_vision_available()
    return False


def engine_order(cc: str | None = None, probe_ai: bool = True) -> list[str]:
    """The engines to use for a country, best first (OCR_ENGINES), only those usable on this machine.
    probe_ai=False leaves Qwen vision out without asking LM Studio (the health check)."""
    from regtrack.config import get_settings

    order = [e for e in get_settings().ocr_engines if e in ENGINES] or list(ENGINES)
    return [e for e in dict.fromkeys(order) if usable(e, cc, probe_ai)]


INSTALL_HINT = (
    "install Tesseract with English, Thai and Malay: Linux 'sudo apt install tesseract-ocr tesseract-ocr-eng "
    "tesseract-ocr-tha tesseract-ocr-msa', macOS 'brew install tesseract tesseract-lang', Windows the UB Mannheim "
    "installer or conda-forge (README 'OCR'); then TESSERACT_CMD in .env if it is not on the PATH"
)


def status(countries: list[str] | None = None) -> dict[str, list[str]]:
    """The OCR engines each country's scanned pages would use on this machine (without asking LM Studio)."""
    from regtrack.scheduler import CRAWLERS_BY_COUNTRY

    return {cc: engine_order(cc, probe_ai=False) for cc in (countries or list(CRAWLERS_BY_COUNTRY))}


def pick_engine(cc: str | None = None) -> str | None:
    """The first engine for the country (engine_order), None when none can read it here."""
    order = engine_order(cc)
    return order[0] if order else None


def can_ocr(engine: str | None, cc: str | None) -> bool:
    """False when the engine is missing or cannot read this country's script (Thai without Thai data)."""
    if engine is None:
        return False
    if engine == "windows_ocr":
        return windows_language_installed(ocr_lang(cc)[0])
    if engine == "tesseract":
        return tesseract_available() and tesseract_langs(cc) is not None
    return True


def read_page(pdf_path: Path, page_no: int, engines: list[str], cc: str | None = None) -> tuple[str, float, str | None]:
    """OCR one page with fallback: engines in order until one reads it well (confidence >= LOW_CONFIDENCE); an
    engine that fails or reads almost nothing is skipped. Qwen vision (slow) is tried after a weak reading only
    when the others read almost nothing. Returns (text, confidence, engine) of the best reading."""
    best: tuple[str, float, str | None] = ("", 0.0, None)
    for engine in engines:
        if engine == "qwen_vision" and best[2] and len(best[0].strip()) >= MIN_CHARS:
            continue  # a weak but real reading exists: not worth a slow AI call per page
        try:
            text, conf = ocr_page(pdf_path, page_no, engine, cc)
        except Exception as e:  # noqa: BLE001  one engine failing is not the page failing
            log.warning("OCR %s failed on p%s: %s", engine, page_no, e)
            continue
        if len(text.strip()) < MIN_CHARS and len(text.strip()) <= len(best[0].strip()):
            continue
        if best[2] is None or (conf, len(text)) > (best[1], len(best[0])):
            best = (text, conf, engine)
        if conf >= LOW_CONFIDENCE and len(text.strip()) >= MIN_CHARS:
            break
    return best


def ocr_page(pdf_path: Path, page_no: int, engine: str, cc: str | None = None) -> tuple[str, float]:
    png = render_png(pdf_path, page_no)
    win_lang, tess_lang = ocr_lang(cc)
    if engine == "qwen_vision":
        text = qwen_ocr(png, cc)
    elif engine == "windows_ocr":
        text = windows_ocr(png, win_lang)
    elif engine == "tesseract":
        langs = tesseract_langs(cc) or "eng"  # only installed languages: 'eng+msa' without msa fails otherwise
        text = tesseract_ocr(png, langs)
        if "tha" in langs:
            text = join_thai(text)
    else:
        raise ValueError(engine)
    return text, heuristic_confidence(text)
