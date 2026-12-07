"""OCR Demo (portal Tools › OCR Demo): how RegTrack reads a scanned page, live.

A stored scanned regulation (or a PDF someone uploads for the demo) is shown page by page; a page is rendered to an
image and read by the OCR engine the viewer picks (Windows OCR, Tesseract, Qwen vision), with the time taken, the
text and RegTrack's confidence score, next to what the pipeline stored for that page. Nothing here changes stored
data: uploads go to data/tmp/ocr_demo (deleted after a day), never to the write-once originals.
"""

from __future__ import annotations

import re
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import Response

from regtrack import country
from regtrack.api.params import CountryParam, resolve_country
from regtrack.config import ROOT
from regtrack.db import connect
from regtrack.pipeline import ocr
from regtrack.storage import open_local

router = APIRouter(prefix="/portal/ocr", tags=["ocr-demo"])
UPLOADS = ROOT / "data" / "tmp" / "ocr_demo"
MAX_UPLOAD = 25 * 1024 * 1024
SHA = re.compile(r"^[0-9a-f]{64}$")
UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")
ENGINES = ("pdf_text", "windows_ocr", "tesseract", "qwen_vision")  # pdf_text: no OCR, the words the file holds
LANGS = {  # language choice -> (Windows OCR tag, Tesseract languages)
    "en": ("en-US", "eng"),
    "th": ("th", "tha+eng"),
    "ms": ("en-US", "eng+msa"),
}
COUNTRY_LANG = {"IN": "en", "TH": "th", "MY": "ms"}


def _pdf(sha: str | None, upload: str | None) -> tuple[Path, str | None]:
    """The PDF to show: a stored document (by sha256) or a demo upload; with the stored document's country."""
    if upload:
        if not UPLOAD_ID.match(upload):
            raise HTTPException(400, "bad upload id")
        p = UPLOADS / f"{upload}.pdf"
        if not p.exists():
            raise HTTPException(404, "upload expired: upload the PDF again")
        return p, None
    if not sha or not SHA.match(sha):
        raise HTTPException(400, "sha (64 hex) or upload is required")
    with connect() as conn:
        r = conn.execute(
            """SELECT d.storage_path, d.file_ext, rg.code AS cc FROM documents d JOIN regions rg ON rg.id = d.region_id
               WHERE d.checksum_sha256 = %s""",
            (sha,),
        ).fetchone()
    if not r or (r["file_ext"] or "").lower() != "pdf":
        raise HTTPException(404, "not a stored PDF")
    p = open_local(r["storage_path"])
    if not p.exists():
        raise HTTPException(404, "the original file is not on this machine")
    return p, r["cc"]


def _blank(page) -> bool:
    """Almost no dark pixels on a small grey thumbnail: an empty page, nothing to read."""
    pix = page.get_pixmap(dpi=24, colorspace="gray")
    data = pix.samples
    return sum(1 for b in data if b < 140) < max(20, len(data) // 400)


def _page_count(p: Path) -> int:
    import pymupdf

    with pymupdf.open(p) as d:
        return d.page_count


@router.get("/engines")
def engines(cc: CountryParam = None) -> dict:
    """Which engines can run here, and for which languages."""
    resolve_country(cc)
    win = ocr.windows_ocr_available()
    tess = ocr.tesseract_available()
    try:
        vision = ocr.qwen_vision_available()
    except Exception:  # noqa: BLE001
        vision = False
    return {
        "engines": [
            {
                "id": "pdf_text",
                "name": "Text inside the PDF",
                "available": True,
                "languages": list(LANGS),
                "note": "No OCR: copies the words the file already contains (PyMuPDF), as RegTrack does for most documents",
            },
            {
                "id": "tesseract",
                "name": "Tesseract",
                "available": tess,
                "languages": [
                    k for k, (_, t) in LANGS.items() if tess and all(ocr.tesseract_has(x) for x in t.split("+"))
                ],
                "note": "Open source, any operating system: RegTrack's OCR engine"
                if tess
                else "Not installed: scanned pages cannot be read (README 'OCR')",
            },
            {
                "id": "qwen_vision",
                "name": "Qwen vision (AI)",
                "available": vision,
                "languages": list(LANGS) if vision else [],
                "note": "The AI model reads the page image; needs LM Studio with a vision model"
                if vision
                else "Offline: needs LM Studio connected with a model that reads images",
            },
            {
                "id": "windows_ocr",
                "name": "Windows OCR",
                "available": win,
                "languages": [k for k, (w, _) in LANGS.items() if win and ocr.windows_language_installed(w)],
                "note": "Windows only; not used by RegTrack unless OCR_ENGINES lists it"
                if win
                else "Only on Windows (not on a Linux server)",
            },
        ],
        "languages": {"en": "English", "th": "Thai", "ms": "Malay / English"},
        "usage": _usage(),
    }


def _usage() -> dict:
    """What each engine has read in RegTrack so far, all countries: files and scanned pages."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT coalesce(ocr_engine, 'waiting') AS engine, count(*) AS files,
                      coalesce(sum(cardinality(scanned_pages)), 0) AS pages
               FROM documents WHERE cardinality(scanned_pages) > 0 GROUP BY 1"""
        ).fetchall()
    return {r["engine"]: {"files": r["files"], "pages": r["pages"]} for r in rows}


@router.get("/samples")
def samples(cc: CountryParam = None, limit: int = 40) -> dict:
    """Stored scanned PDFs of the country to demonstrate on: the ones RegTrack has OCR'd first (their stored text
    can be compared), then the ones still waiting for OCR."""
    cc = resolve_country(cc)
    with connect() as conn:
        rows = conn.execute(
            f"""SELECT d.checksum_sha256 AS sha, d.page_count AS pages, cardinality(d.scanned_pages) AS scanned,
                       d.scanned_pages[1:12] AS scanned_list, d.ocr_engine, d.ocr_confidence, d.text_layer,
                       g.external_code AS canonical_id, coalesce(g.title, g.summary, d.file_name) AS title, g.in_scope
                FROM documents d
                LEFT JOIN LATERAL (SELECT g.* FROM document_parts p JOIN regulations g ON g.id = p.regulation_id
                                   WHERE p.document_id = d.id ORDER BY p.is_best_copy DESC, g.in_scope DESC LIMIT 1) g ON true
                WHERE {country.region_sql("d", cc)} AND lower(d.file_ext) = 'pdf' AND cardinality(d.scanned_pages) > 0
                ORDER BY (d.text_layer IS NOT TRUE) DESC, (d.ocr_engine IS NOT NULL) DESC, g.in_scope DESC NULLS LAST,
                         (d.page_count <= 12) DESC,
                         d.downloaded_at DESC
                LIMIT %s""",
            (min(max(limit, 1), 100),),
        ).fetchall()
        # a few ordinary PDFs with text on every page: read directly, no OCR (the demo's other path)
        text_rows = conn.execute(
            f"""SELECT d.checksum_sha256 AS sha, d.page_count AS pages, 0 AS scanned, d.ocr_engine, d.ocr_confidence,
                       d.text_layer, g.external_code AS canonical_id, coalesce(g.title, g.summary, d.file_name) AS title,
                       g.in_scope
                FROM documents d
                JOIN LATERAL (SELECT g.* FROM document_parts p JOIN regulations g ON g.id = p.regulation_id
                              WHERE p.document_id = d.id ORDER BY p.is_best_copy DESC, g.in_scope DESC LIMIT 1) g ON true
                WHERE {country.region_sql("d", cc)} AND lower(d.file_ext) = 'pdf' AND d.text_layer
                  AND cardinality(d.scanned_pages) = 0 AND g.in_scope AND d.page_count BETWEEN 2 AND 30
                  AND g.external_code !~ '/Draft-[0-9a-f]+$' AND g.external_code NOT LIKE 'DOC-%%'
                ORDER BY d.downloaded_at DESC LIMIT 6"""
        ).fetchall()
    out = []
    for kind, group in (("scanned", rows), ("text", text_rows)):
        for r in group:
            r = dict(r)
            r["kind"] = kind
            r["ocr_confidence"] = float(r["ocr_confidence"]) if r["ocr_confidence"] is not None else None
            out.append(r)
    return {"samples": out, "language": COUNTRY_LANG.get(cc, "en")}


@router.get("/info")
def info(sha: str | None = None, upload: str | None = None) -> dict:
    """Pages of the PDF, how much text each page has inside the file (a scan has almost none), and the pages
    RegTrack OCR'd (stored text)."""
    import pymupdf

    p, cc = _pdf(sha, upload)
    with pymupdf.open(p) as d:
        chars = [len((pg.get_text() or "").strip()) for pg in d][:500]
        # a page without text is a scan, or an empty page (separators, backs of covers): a thumbnail tells which
        blank = [i + 1 for i, n in enumerate(chars) if n < 100 and _blank(d[i])]
    stored = {}
    if sha:
        from regtrack.pipeline.text import load_pages

        try:
            stored = {pg.page: pg.ocr for pg in load_pages(sha) if pg.ocr}
        except Exception:  # noqa: BLE001  no page store for this file
            stored = {}
    return {
        "pages": len(chars),
        "text_chars": chars,
        "scanned": [i + 1 for i, n in enumerate(chars) if n < 100 and i + 1 not in blank],
        "blank": blank,
        "stored_ocr_pages": sorted(stored),
        "language": COUNTRY_LANG.get(cc or "", None),
    }


@router.get("/page.png")
def page_png(page: int = Query(1, ge=1), sha: str | None = None, upload: str | None = None, dpi: int = 110) -> Response:
    """The page as an image (what the OCR engine is given, in colour and smaller for the screen)."""
    import pymupdf

    p, _ = _pdf(sha, upload)
    with pymupdf.open(p) as d:
        if page > d.page_count:
            raise HTTPException(404, "no such page")
        png = d[page - 1].get_pixmap(dpi=min(max(dpi, 60), 200)).tobytes("png")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/run")
def run(body: dict = Body(...)) -> dict:
    """Read one page with one engine: {sha | upload, page, engine, language}. Returns the text, the time taken,
    RegTrack's confidence score, the text the PDF itself had on that page, and the pipeline's stored text."""
    import pymupdf

    engine = body.get("engine")
    if engine not in ENGINES:
        raise HTTPException(400, f"engine is one of {', '.join(ENGINES)}")
    p, doc_cc = _pdf(body.get("sha"), body.get("upload"))
    page = int(body.get("page") or 1)
    lang = body.get("language") or COUNTRY_LANG.get(doc_cc or resolve_country(body.get("country")), "en")
    if lang not in LANGS:
        raise HTTPException(400, "language is en, th or ms")
    win_lang, tess_lang = LANGS[lang]
    with pymupdf.open(p) as d:
        if not 1 <= page <= d.page_count:
            raise HTTPException(400, "no such page")
        layer = (d[page - 1].get_text() or "").strip()
    started = time.monotonic()
    rendered = 0.0
    try:
        if engine == "pdf_text":  # no image, no OCR: the words stored in the file, as the text stage reads them
            with pymupdf.open(p) as d:
                text = d[page - 1].get_text() or ""
        else:
            png = ocr.render_png(p, page)
            rendered = time.monotonic() - started
        if engine == "pdf_text":
            pass
        elif engine == "windows_ocr":
            if not ocr.windows_ocr_available():
                raise HTTPException(409, "Windows OCR is only available on Windows")
            if not ocr.windows_language_installed(win_lang):
                raise HTTPException(409, f"Windows OCR has no {lang} language installed here; try Tesseract")
            text = ocr.windows_ocr(png, win_lang)
        elif engine == "tesseract":
            if not ocr.tesseract_available():
                raise HTTPException(409, "Tesseract is not installed here")
            langs = "+".join(x for x in tess_lang.split("+") if ocr.tesseract_has(x)) or "eng"
            text = ocr.tesseract_ocr(png, langs)
            if "tha" in langs:
                text = ocr.join_thai(text)
        else:
            if not ocr.qwen_vision_available():
                raise HTTPException(409, "Qwen vision is offline: LM Studio is not connected with a vision model")
            text = ocr.qwen_ocr(png, {"en": "IN", "th": "TH", "ms": "MY"}[lang])
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001  the demo shows the error instead of failing
        raise HTTPException(502, f"{engine} failed: {type(e).__name__}: {str(e)[:200]}") from e
    seconds = time.monotonic() - started
    stored = None
    if body.get("sha"):
        from regtrack.pipeline.text import load_pages

        try:
            pg = next((x for x in load_pages(body["sha"]) if x.page == page), None)
            if pg and (pg.text or "").strip():
                stored = {"engine": pg.ocr or "pdf_text", "text": pg.text}
        except Exception:  # noqa: BLE001
            stored = None
    text = (text or "").strip()
    return {
        "engine": engine,
        "language": lang,
        "page": page,
        "text": text,
        "chars": len(text),
        "words": len(re.findall(r"\S+", text)),
        "confidence": round(ocr.heuristic_confidence(text), 3),
        "seconds": round(seconds, 2),
        "render_seconds": round(rendered, 2),
        "text_layer_chars": len(layer),
        "stored": stored,
    }


@router.post("/upload")
async def upload(request: Request) -> dict:
    """A PDF for the demo (raw body, up to 25 MB). Kept a day in data/tmp/ocr_demo, never in the originals."""
    data = await request.body()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "the PDF is larger than 25 MB")
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "not a PDF file")
    UPLOADS.mkdir(parents=True, exist_ok=True)
    old = datetime.now() - timedelta(days=1)
    for f in UPLOADS.glob("*.pdf"):  # yesterday's demo files
        if datetime.fromtimestamp(f.stat().st_mtime) < old:
            f.unlink(missing_ok=True)
    uid = uuid.uuid4().hex
    path = UPLOADS / f"{uid}.pdf"
    path.write_bytes(data)
    try:
        pages = _page_count(path)
    except Exception as e:  # noqa: BLE001
        path.unlink(missing_ok=True)
        raise HTTPException(400, f"could not open the PDF: {type(e).__name__}") from e
    return {"upload": uid, "pages": pages}
