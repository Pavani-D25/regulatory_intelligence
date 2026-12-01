"""An original Word / web-page document as PDF (GET /files/{sha}?as=pdf), for users who want every download as PDF.

The original stays exactly as stored (write-once, regtrack/storage.py); a converted copy is kept under
<STORAGE_DIR>/../derived/pdf/<sha[:2]>/<sha>.pdf, made once and then reused. Converters, best first:
  1. LibreOffice (soffice, on PATH or env SOFFICE): the usual one on a Linux server (apt install libreoffice-writer)
  2. Microsoft Word through its COM interface (Windows with Word installed, e.g. the project laptop)
  3. a text-only PDF of the document's extracted text, labelled as such (always available; layout not kept).
The text version is never cached, so a server that later gets LibreOffice converts properly from then on.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from regtrack.config import get_settings

log = logging.getLogger(__name__)
_lock = threading.Lock()  # one conversion at a time (Word and soffice each run a single instance)
TIMEOUT = 180
WORD_PS = r"""
$ErrorActionPreference = 'Stop'
$w = New-Object -ComObject Word.Application
$w.Visible = $false
$w.DisplayAlerts = 0
try {
  $d = $w.Documents.Open($env:RT_SRC, $false, $true, $false)
  $d.ExportAsFixedFormat($env:RT_DST, 17)
  $d.Close(0)
} finally { $w.Quit() }
"""


def derived_path(sha: str) -> Path:
    return get_settings().storage_dir.parent / "derived" / "pdf" / sha[:2] / f"{sha}.pdf"


def soffice() -> str | None:
    found = os.getenv("SOFFICE") or shutil.which("soffice") or shutil.which("libreoffice")
    for p in (r"C:\Program Files\LibreOffice\program\soffice.exe", r"D:\LibreOffice\program\soffice.exe"):
        if not found and Path(p).exists():
            found = p
    return found


def word_available() -> bool:
    if sys.platform != "win32":
        return False
    return any(
        Path(p).exists()
        for p in (
            r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
        )
    )


def _by_libreoffice(src: Path, tmp: Path) -> bytes | None:
    exe = soffice()
    if not exe:
        return None
    subprocess.run(
        [exe, "--headless", "--convert-to", "pdf", "--outdir", str(tmp), str(src)],
        check=False,
        capture_output=True,
        timeout=TIMEOUT,
    )
    out = tmp / f"{src.stem}.pdf"
    return out.read_bytes() if out.exists() else None


def _by_word(src: Path, tmp: Path) -> bytes | None:
    if not word_available():
        return None
    out = tmp / f"{src.stem}.pdf"
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", WORD_PS],
        check=False,
        capture_output=True,
        timeout=TIMEOUT,
        env={**os.environ, "RT_SRC": str(src), "RT_DST": str(out)},
    )
    return out.read_bytes() if out.exists() else None


def text_pdf(sha: str, name: str) -> bytes:
    """The document's extracted text as a plain PDF, saying it is not the original layout."""
    from reportlab.platypus import PageBreak, Spacer

    from regtrack.api.pdfkit import Kit
    from regtrack.pipeline.text import load_pages

    k = Kit()
    story = [
        k.P(name, "title"),
        k.P(
            "Text version of the original document: its words without its layout (no Word / LibreOffice converter "
            "on this server). Open the original Word file for the exact formatting.",
            "note",
        ),
        Spacer(1, 6),
    ]
    pages = [p for p in load_pages(sha) if (p.text or "").strip()]
    for i, p in enumerate(pages):
        if i:
            story.append(PageBreak())
        story += [k.P(line, "p") for line in p.text.splitlines() if line.strip()]
    if not pages:
        story.append(k.P("No text could be read from this document.", "note"))
    return k.build(story, name, f"RegTrack · text version of {name}")


def as_pdf(sha: str, src: Path, ext: str, name: str) -> tuple[bytes, str]:
    """(PDF bytes, how: 'original' / 'cached' / 'libreoffice' / 'word' / 'text')."""
    if ext.lower() == "pdf":
        return src.read_bytes(), "original"
    cached = derived_path(sha)
    if cached.exists():
        return cached.read_bytes(), "cached"
    with _lock, tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        copy = tmp / f"{sha[:16]}.{ext.lower()}"  # converters choose the reader by the extension
        shutil.copyfile(src, copy)
        for how, fn in (("libreoffice", _by_libreoffice), ("word", _by_word)):
            try:
                data = fn(copy, tmp)
            except (OSError, subprocess.SubprocessError) as e:
                log.warning("%s could not convert %s: %s", how, sha[:12], e)
                data = None
            if data and data.startswith(b"%PDF"):
                cached.parent.mkdir(parents=True, exist_ok=True)
                cached.write_bytes(data)
                return data, how
    return text_pdf(sha, name), "text"
