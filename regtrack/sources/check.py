"""`cli check-sources`: can this machine reach every country's sources? One polite request to each source's main
page or API (no downloads, nothing written) and a start of the headless browser the ARAI and TISI crawlers use.

Run it on a new server before relying on the auto-sync: government sites sometimes refuse requests from abroad or
from cloud data centres, which then shows here as an error or a 403 instead of an empty country in the portal.
"""

from __future__ import annotations

import time

from regtrack.scheduler import CRAWLERS_BY_COUNTRY

BROWSER_SOURCES = {"ARAI_AIS", "TH_TISI_MANDATORY"}  # crawled with the headless browser (regtrack/sources/browser.py)


def probe_url(code: str) -> str | None:
    """The page or API a source's crawl starts from; None for sources that read a local folder."""
    from regtrack.sources import arai, egazette, indiacode, malaysia, morth, thailand_tisi, wto_eping

    if code.endswith("_LOCAL"):
        return None
    fixed = {
        "MORTH_API": morth.API.format(slug=morth.SLUGS[0], page=1, per=1),
        "ARAI_AIS": arai.URL,
        "EGAZETTE": egazette.HOME,
        "INDIACODE": indiacode.BASE,
        "TH_TISI_MANDATORY": thailand_tisi.URL,
        "TH_EPING_TBT": f"{wto_eping.SEARCH}?language=1&domainIds=1&countryIds=C764&page=1&pageSize=1",
        "MY_EPING_TBT": f"{wto_eping.SEARCH}?language=1&domainIds=1&countryIds=C458&page=1&pageSize=1",
    }
    if code in fixed:
        return fixed[code]
    page = malaysia.PAGES.get(code)
    return page[0] if isinstance(page, list) else page


def check_url(url: str, timeout: float = 25.0) -> tuple[bool, str]:
    """(reachable, what happened). Any answer below 500 means the site talks to this machine; 401/403 means it
    answered but refuses this machine."""
    from regtrack.sources import http

    t = time.time()
    try:
        with http.client() as c:
            r = c.get(url, timeout=timeout, follow_redirects=True)
    except Exception as e:  # noqa: BLE001
        return False, f"no answer: {type(e).__name__}: {str(e)[:120]}"
    took = f"{time.time() - t:.1f} s"
    if r.status_code in (401, 403):
        return False, f"refused this machine (HTTP {r.status_code}, {took})"
    if r.status_code >= 500:
        return False, f"server error HTTP {r.status_code} ({took})"
    return True, f"HTTP {r.status_code} in {took}"


def check_browser() -> tuple[bool, str]:
    try:
        from playwright.sync_api import sync_playwright

        from regtrack.sources.browser import launch

        with sync_playwright() as p:
            b = launch(p)
            name = f"{b.browser_type.name} {b.version}"
            b.close()
        return True, name
    except Exception as e:  # noqa: BLE001
        return False, f"{str(e).splitlines()[0][:200]}  ->  python -m playwright install --with-deps chromium"


def check_ocr() -> tuple[bool, str]:
    """Scanned PDFs are read with OCR; Thai scans need Tesseract with its Thai data ('tha')."""
    from regtrack.pipeline import ocr

    if not ocr.tesseract_available():
        return (
            False,
            "Tesseract not found  ->  Linux: apt install tesseract-ocr tesseract-ocr-tha (or set TESSERACT_CMD)",
        )
    missing = [lang for lang in ("eng", "tha") if not ocr.tesseract_has(lang)]
    if missing:
        return False, f"Tesseract has no {', '.join(missing)} data  ->  apt install tesseract-ocr-{'/'.join(missing)}"
    return True, f"Tesseract with English and Thai ({ocr.tesseract_cmd()})"


def run(countries: list[str]) -> list[dict]:
    rows = []
    for cc in countries:
        for code in CRAWLERS_BY_COUNTRY.get(cc, {}):
            url = probe_url(code)
            if url is None:
                rows.append({"country": cc, "source": code, "ok": None, "detail": "local folder, not scraped"})
                continue
            ok, detail = check_url(url)
            if code in BROWSER_SOURCES:
                detail += "  (crawled with the headless browser)"
            rows.append({"country": cc, "source": code, "ok": ok, "detail": detail, "url": url})
    ok, detail = check_browser()
    rows.append({"country": "-", "source": "headless browser", "ok": ok, "detail": detail})
    ok, detail = check_ocr()
    rows.append({"country": "-", "source": "OCR (scanned PDFs)", "ok": ok, "detail": detail})
    return rows
