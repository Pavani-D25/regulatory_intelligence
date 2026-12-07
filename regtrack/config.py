"""Configuration loaded from .env (never committed)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def _clean(v: str | None) -> str:
    """Strip inline comments and whitespace (values in .env.example carry '# ...' notes)."""
    if v is None:
        return ""
    v = v.strip()
    if v.startswith("#"):  # "KEY=   # note" means empty
        return ""
    if " #" in v:
        v = v.split(" #", 1)[0].rstrip()
    return v.strip().strip('"').strip("'")


@dataclass(frozen=True)
class Settings:
    database_url: str
    storage_dir: Path
    seed_corpus_dir: Path
    text_dir: Path
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    embed_model: str
    embed_dim: int
    storage_backend: str = "local"  # local | s3 (MinIO or any S3-compatible store)
    s3_endpoint: str = "localhost:9000"
    s3_bucket: str = "regtrack-raw"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_secure: bool = False
    cache_dir: Path = ROOT / "data" / "cache"  # local copies of s3 objects for parsing/serving
    user_agent: str = "RegTrackIndia/0.1 (research)"
    country: str = "IN"  # whose rows this process sees (env REGTRACK_COUNTRY); see regtrack/country.py
    pg_bin: Path | None = None  # PostgreSQL programs (pg_ctl, pg_dump…), e.g. D:\pgsql\Library\bin
    pg_data: Path | None = None  # local PostgreSQL data folder (initdb -D)
    import_dir: Path = ROOT / "data" / "import"  # documents people saved by hand: <import_dir>/<TH|MY>/... (read-only)
    tesseract_cmd: Path | None = None  # tesseract.exe outside PATH (README: conda-forge env D:\tesseract)
    # OCR engines in order of preference (regtrack/pipeline/ocr.py engine_order): the first one installed that reads
    # the country's script is used, the next ones when it fails or reads a page badly. Tesseract runs on any server
    # and is the one engine a deployment relies on; Qwen vision needs LM Studio with a vision model; Windows OCR
    # (Windows only) is off unless listed here, e.g. OCR_ENGINES=tesseract,qwen_vision,windows_ocr.
    ocr_engines: tuple[str, ...] = ("tesseract", "qwen_vision")
    tessdata_prefix: Path | None = None  # its language data folder (tha, eng .traineddata)
    embed_scope: str = "all"  # all | priority (only current, in-scope chunks: metered tunnels)
    llm_workers: int = 1  # documents sent to the LLM at once in the catch-up pass: >1 only with LM Studio parallel slots (queued requests time out)
    llm_reasoning_effort: str = "none"  # sent with every chat call; "" = leave to the server (thinking models)

    @property
    def psycopg_dsn(self) -> str:
        """psycopg wants plain postgresql://, SQLAlchemy wants postgresql+psycopg://."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url) and "<" not in self.llm_base_url

    @property
    def embed_configured(self) -> bool:
        return self.llm_configured and bool(self.embed_model) and "<" not in self.embed_model


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv(ROOT / ".env", override=False)
    storage = Path(_clean(os.getenv("STORAGE_DIR")) or ROOT / "data" / "raw")
    return Settings(
        database_url=_clean(os.getenv("DATABASE_URL"))
        or "postgresql+psycopg://regtrack:regtrack@localhost:5432/regtrack",
        storage_dir=storage,
        seed_corpus_dir=Path(_clean(os.getenv("SEED_CORPUS_DIR")) or r"D:\Regulatory_Documents"),
        text_dir=Path(_clean(os.getenv("TEXT_DIR")) or storage.parent / "text"),
        llm_base_url=_clean(os.getenv("LLM_BASE_URL")).rstrip("/"),
        llm_model=_clean(os.getenv("LLM_MODEL")) or "qwen/qwen3.8-27b",
        llm_api_key=_clean(os.getenv("LLM_API_KEY")) or "lm-studio",
        embed_model=_clean(os.getenv("EMBED_MODEL")),
        embed_dim=int(_clean(os.getenv("EMBED_DIM")) or 768),
        storage_backend=(_clean(os.getenv("STORAGE_BACKEND")) or "local").lower(),
        s3_endpoint=_clean(os.getenv("S3_ENDPOINT")) or "localhost:9000",
        s3_bucket=_clean(os.getenv("S3_BUCKET")) or "regtrack-raw",
        s3_access_key=_clean(os.getenv("S3_ACCESS_KEY")),
        s3_secret_key=_clean(os.getenv("S3_SECRET_KEY")),
        s3_secure=(_clean(os.getenv("S3_SECURE")) or "false").lower() in ("1", "true", "yes"),
        cache_dir=Path(_clean(os.getenv("CACHE_DIR")) or storage.parent / "cache"),
        country=(_clean(os.getenv("REGTRACK_COUNTRY")) or "IN").upper(),
        pg_bin=Path(_clean(os.getenv("PG_BIN"))) if _clean(os.getenv("PG_BIN")) else None,
        pg_data=Path(_clean(os.getenv("PG_DATA"))) if _clean(os.getenv("PG_DATA")) else None,
        import_dir=Path(_clean(os.getenv("IMPORT_DIR")) or ROOT / "data" / "import"),
        tesseract_cmd=Path(_clean(os.getenv("TESSERACT_CMD"))) if _clean(os.getenv("TESSERACT_CMD")) else None,
        ocr_engines=tuple(
            e.strip().lower()
            for e in (_clean(os.getenv("OCR_ENGINES")) or "tesseract,qwen_vision").split(",")
            if e.strip()
        ),
        tessdata_prefix=Path(_clean(os.getenv("TESSDATA_PREFIX"))) if _clean(os.getenv("TESSDATA_PREFIX")) else None,
        embed_scope=(_clean(os.getenv("EMBED_SCOPE")) or "all").lower(),
        llm_workers=max(1, int(_clean(os.getenv("LLM_WORKERS")) or 1)),
        llm_reasoning_effort=(
            _clean(os.getenv("LLM_REASONING_EFFORT")) if os.getenv("LLM_REASONING_EFFORT") is not None else "none"
        ),
    )
