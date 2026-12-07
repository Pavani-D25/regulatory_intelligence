"""Command line: python -m regtrack.cli <command>.

check                 DB / pgvector / LLM / structured output / embedding dimension
migrate               apply db/migrations + db/seeds (idempotent)
schemas               export JSON Schemas from the Pydantic models
import-seed           Phase 2: import SEED_CORPUS_DIR (read-only) into storage + DB
run [--stage S] [--limit N]   run pipeline stages on pending files (resumable)
crawl [SOURCE]        run the current country's live crawlers once (India: MORTH_API, ARAI_AIS, EGAZETTE, INDIACODE)
schedule              start the 6-hour scheduler (blocking)
rederive-mandates [--doc ID] [--apply]   after a mandate-parser fix: correct open mandate versions (dry run first)
user add EMAIL --name N [--role R] | user passwd EMAIL | user list | user disable EMAIL   portal sign-in accounts
report                write reports/VALIDATION_REPORT.md
api                   start the read-only FastAPI server
db start|stop|status  the PostgreSQL server on this machine (PG_BIN / PG_DATA in .env)
storage-upload [--limit N] [--switch]   one-time upload of local originals to S3/MinIO
snapshot-export [--with-files]          database dump (+ files zip) to share with a collaborator
snapshot-import FILE --yes              load a .dump (replaces the database) or a files .zip
"""

from __future__ import annotations

import argparse
import logging
import sys

from pydantic import BaseModel


class _Ping(BaseModel):
    answer: str
    number: int


def cmd_check(_args) -> int:
    from regtrack import llm
    from regtrack.config import get_settings
    from regtrack.db import connect, is_reachable, pgvector_installed

    s = get_settings()
    ok_all = True

    def line(name: str, ok: bool, detail: str) -> None:
        nonlocal ok_all
        ok_all &= ok
        print(f"[{'OK ' if ok else 'FAIL'}] {name:<26} {detail}")

    ok, detail = is_reachable()
    line("DB reachable", ok, detail)
    if ok:
        with connect(autocommit=True) as c:
            v = pgvector_installed(c)
        line("pgvector installed", bool(v) and "not yet" not in (v or ""), v or "not available")
    else:
        line("pgvector installed", False, "skipped (no DB)")

    ok, detail = llm.reachable(force=True)
    line("LLM reachable", ok, f"{s.llm_base_url} -> {detail}")
    if ok:
        try:
            r = llm.structured(_Ping, "Reply in JSON.", "Return answer='pong' and number=42.", timeout=120)
            line("structured output", r.answer.lower().startswith("pong") and r.number == 42, repr(r))
        except Exception as e:  # noqa: BLE001
            line("structured output", False, f"{type(e).__name__}: {str(e)[:200]}")
        try:
            vec = llm.embed(["seat belt reminder for M1 vehicles"])[0]
            line("embedding", True, f"model={s.embed_model} dim={len(vec)} (EMBED_DIM={s.embed_dim})")
            if len(vec) != s.embed_dim:
                print(f"  !! EMBED_DIM={s.embed_dim} but the model returns {len(vec)}: update .env and vector(N)")
                ok_all = False
        except Exception as e:  # noqa: BLE001
            line("embedding", False, f"{type(e).__name__}: {str(e)[:200]}")
    else:
        line("structured output", False, "skipped (LLM unreachable)")
        line("embedding", False, "skipped (LLM unreachable)")
    from regtrack.pipeline import ocr

    for cc, engines in ocr.status().items():
        line(f"OCR {cc}", bool(engines), ", ".join(engines) if engines else f"no engine: {ocr.INSTALL_HINT}")
    print(f"STORAGE_DIR={s.storage_dir}  SEED_CORPUS_DIR={s.seed_corpus_dir} (exists={s.seed_corpus_dir.exists()})")
    return 0 if ok_all else 1


def cmd_ocr_check(_args) -> int:
    """Which OCR engine reads each country's scanned pages here; exit 1 when a country has none (start scripts warn)."""
    from regtrack.config import get_settings
    from regtrack.pipeline import ocr

    st = ocr.status()
    print(f"OCR for scanned pages (OCR_ENGINES={','.join(get_settings().ocr_engines)}):")
    for cc, engines in st.items():
        print(f"  {cc}: {', '.join(engines) if engines else 'NONE - scanned pages stay unread'}")
    if not all(st.values()):
        print(f"  To fix: {ocr.INSTALL_HINT}")
        return 1
    return 0


def cmd_migrate(args) -> int:
    from regtrack.migrate import migrate

    for line in migrate(until=args.until):
        print(line)
    return 0


def cmd_schemas(_args) -> int:
    from regtrack.models import export_schemas

    print(f"wrote {len(export_schemas())} schema files")
    return 0


def cmd_import_seed(args) -> int:
    from regtrack.sources.seed_corpus import import_seed

    print(import_seed(limit=args.limit))
    return 0


def cmd_run(args) -> int:
    if (args.country or "").lower() == "all":
        import subprocess

        from regtrack.scheduler import schedule_countries

        rc = 0
        for cc in schedule_countries():  # one process per country, one after another
            cmd = [sys.executable, "-m", "regtrack.cli", "run", "--country", cc, "--workers", str(args.workers)]
            cmd += [x for st in args.stage or [] for x in ("--stage", st)]
            cmd += ["--limit", str(args.limit)] if args.limit else []
            rc = max(rc, subprocess.run(cmd, check=False).returncode)
        return rc
    if args.country:
        _use_country(args.country)
    from regtrack.pipeline.runner import run_pipeline

    print(run_pipeline(stages=args.stage, limit=args.limit, workers=args.workers))
    return 0


def _ask_password() -> str:
    """The new password, typed twice and never echoed (REGTRACK_NEW_PASSWORD for scripted use)."""
    import getpass
    import os

    from regtrack import auth

    pw = os.getenv("REGTRACK_NEW_PASSWORD")
    if not pw:
        pw = getpass.getpass("New password: ")
        if getpass.getpass("Repeat it: ") != pw:
            raise SystemExit("the passwords differ")
    if problem := auth.password_problem(pw):
        raise SystemExit(problem)
    return pw


def cmd_user(args) -> int:
    from regtrack import auth
    from regtrack.db import connect

    email = (args.email or "").strip().lower()
    with connect() as conn:
        if args.action == "list":
            for u in conn.execute(
                "SELECT email, name, role, is_active, password_hash IS NOT NULL AS pw, last_login_at "
                "FROM users ORDER BY email"
            ):
                print(
                    f"{u['email']:<36} {u['name']:<24} {u['role']:<7} {'active' if u['is_active'] else 'disabled':<9}"
                    f" {'password set' if u['pw'] else 'no password':<13} last sign-in: {u['last_login_at'] or '-'}"
                )
            return 0
        if not email:
            raise SystemExit("an e-mail address is required")
        u = conn.execute("SELECT id FROM users WHERE email=%s", (email,)).fetchone()
        if args.action == "add":
            if u:
                raise SystemExit("a user with this e-mail address exists (use: user passwd)")
            if args.role not in auth.ROLES:
                raise SystemExit("role is one of " + ", ".join(auth.ROLES))
            pw = _ask_password()
            conn.execute(
                "INSERT INTO users (email, name, role, password_hash) VALUES (%s,%s,%s,%s)",
                (email, args.name or email.split("@")[0], args.role, auth.hash_password(pw)),
            )
            conn.commit()
            print(f"created {email} ({args.role})")
            return 0
        if not u:
            raise SystemExit("no such user")
        if args.action == "passwd":
            auth.set_password(u["id"], _ask_password())
            print(f"password changed for {email}; their sessions were signed out")
        elif args.action == "disable":
            conn.execute("UPDATE users SET is_active=false WHERE id=%s", (u["id"],))
            conn.commit()
            auth.end_sessions(u["id"])
            print(f"disabled {email}")
    return 0


def cmd_rederive_mandates(args) -> int:
    from regtrack.db import connect
    from regtrack.pipeline.link import rederive_mandates

    with connect() as conn:
        out = rederive_mandates(conn, apply=args.apply, docs=args.doc or None)
        if args.apply:
            conn.commit()
        else:
            conn.rollback()
    for o in out:
        print(o)
    print(f"{len(out)} change(s)" + ("" if args.apply else " (dry run: --apply to write)"))
    return 0


def _use_country(cc: str) -> str:
    """Make this process serve country `cc` (it sees one country's rows: regtrack/country.py)."""
    import os

    from regtrack import country
    from regtrack.config import get_settings
    from regtrack.scheduler import CRAWLERS_BY_COUNTRY

    cc = country.code(cc)
    if cc not in CRAWLERS_BY_COUNTRY:
        raise SystemExit(f"unknown country {cc} (one of {', '.join(CRAWLERS_BY_COUNTRY)}, or all)")
    os.environ["REGTRACK_COUNTRY"] = cc
    get_settings.cache_clear()
    for h in logging.getLogger().handlers:  # tell the countries apart in a shared log
        h.setFormatter(logging.Formatter(f"%(asctime)s %(levelname)s [{cc}] %(name)s: %(message)s"))
    return cc


def cmd_crawl(args) -> int:
    import subprocess

    from regtrack.scheduler import crawlers, run_source, schedule_countries

    if (args.country or "").lower() == "all":
        rc = 0
        for cc in schedule_countries():  # one process per country, one after another
            cmd = [sys.executable, "-m", "regtrack.cli", "crawl", "--country", cc]
            rc = max(rc, subprocess.run(cmd + (["--no-process"] if args.no_process else []), check=False).returncode)
        return rc
    if args.country:
        _use_country(args.country)
    for code in args.sources or list(crawlers()):
        print(code, run_source(code, process=not args.no_process))
    return 0


def cmd_schedule(args) -> int:
    from regtrack import scheduler

    if (args.country or "all").lower() == "all":
        return scheduler.main_all()
    _use_country(args.country)
    return scheduler.main()


def cmd_reflag_boilerplate(_args) -> int:
    from regtrack.db import connect
    from regtrack.pipeline.chunk import reflag_boilerplate

    with connect() as conn:
        print(reflag_boilerplate(conn), "- then: python -m regtrack.cli run --country all --stage embed")
    return 0


def cmd_check_sources(args) -> int:
    from regtrack.scheduler import schedule_countries
    from regtrack.sources import check

    countries = schedule_countries() if (args.country or "all").lower() == "all" else [args.country.upper()]
    failed = 0
    for r in check.run(countries):
        mark = "--" if r["ok"] is None else "OK" if r["ok"] else "FAIL"
        failed += r["ok"] is False
        print(f"{mark:<5} {r['country']:<3} {r['source']:<20} {r['detail']}")
    print("all reachable" if not failed else f"{failed} not reachable from this machine")
    return 1 if failed else 0


def cmd_report(_args) -> int:
    from regtrack.pipeline.report import write_validation_report

    print(write_validation_report())
    return 0


def cmd_llm_smoke(args) -> int:
    from regtrack.llm_smoke import run

    return run(n=args.n, dry_run=args.dry_run)


def cmd_resolve_flags(_args) -> int:
    from regtrack.db import connect
    from regtrack.pipeline.resolve import resolve_all

    with connect() as conn:
        print(resolve_all(conn))
        conn.commit()
    return 0


def cmd_storage_upload(args) -> int:
    from regtrack.storage_upload import upload_all

    print(upload_all(limit=args.limit, switch=args.switch))
    if args.switch:
        print("storage_path now points to S3 for uploaded objects: set STORAGE_BACKEND=s3 in .env")
    return 0


def cmd_snapshot_export(args) -> int:
    from regtrack.snapshot import export

    for path in export(with_files=args.with_files):
        print(f"{path}  ({path.stat().st_size / 1e6:,.0f} MB)")
    return 0


def cmd_snapshot_import(args) -> int:
    from pathlib import Path

    from regtrack.snapshot import import_

    path = Path(args.file)
    if not path.exists():
        print(f"not found: {path}")
        return 1
    if path.suffix.lower() != ".zip" and not args.yes:
        print("This replaces everything in the local database with the snapshot. Run again with --yes to continue.")
        return 1
    print(import_(path))
    return 0


def cmd_db(args) -> int:
    from regtrack import localdb

    if args.action == "status":
        if not localdb.local_mode():
            print("PG_BIN is not set in .env: the folder with pg_ctl, pg_dump… (README: Database)")
            return 0
        running = localdb.status()
        print("running" if running else "not running")
        return 0 if running else 1
    print(localdb.start() if args.action == "start" else localdb.stop())
    return 0


def cmd_api(args) -> int:
    import uvicorn

    uvicorn.run("regtrack.api.app:app", host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    p = argparse.ArgumentParser(prog="regtrack")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    sub.add_parser("ocr-check", help="which OCR engine reads scanned pages, per country").set_defaults(fn=cmd_ocr_check)
    sp = sub.add_parser("migrate")
    sp.add_argument("--until", type=int, help="apply files up to this number only (e.g. 10)")
    sp.set_defaults(fn=cmd_migrate)
    sub.add_parser("schemas").set_defaults(fn=cmd_schemas)
    sp = sub.add_parser("import-seed")
    sp.add_argument("--limit", type=int)
    sp.set_defaults(fn=cmd_import_seed)
    sp = sub.add_parser("run")
    sp.add_argument("--stage", action="append", help="text|classify|split|extract|link|chunk|embed (repeatable)")
    sp.add_argument("--limit", type=int)
    sp.add_argument("--workers", type=int, default=2)
    sp.add_argument("--country", help="IN, TH, MY or all (default: REGTRACK_COUNTRY)")
    sp.set_defaults(fn=cmd_run)
    sp = sub.add_parser("user", help="portal sign-in accounts")
    sp.add_argument("action", choices=["add", "passwd", "list", "disable"])
    sp.add_argument("email", nargs="?")
    sp.add_argument("--name")
    sp.add_argument("--role", default="viewer")
    sp.set_defaults(fn=cmd_user)
    sp = sub.add_parser("rederive-mandates")
    sp.add_argument("--doc", action="append", help="limit the rule-obligation pass to this notification (repeatable)")
    sp.add_argument("--apply", action="store_true")
    sp.set_defaults(fn=cmd_rederive_mandates)
    sp = sub.add_parser("crawl")
    sp.add_argument("sources", nargs="*")
    sp.add_argument("--no-process", action="store_true")
    sp.add_argument("--country", help="IN, TH, MY or all (default: REGTRACK_COUNTRY)")
    sp.set_defaults(fn=cmd_crawl)
    sp = sub.add_parser("schedule", help="auto-sync: every country (default) or one")
    sp.add_argument("--country", default="all", help="IN, TH, MY or all (default all)")
    sp.set_defaults(fn=cmd_schedule)
    sub.add_parser(
        "reflag-boilerplate", help="re-check stored passages with the current boilerplate rule (idempotent)"
    ).set_defaults(fn=cmd_reflag_boilerplate)
    sp = sub.add_parser("check-sources", help="can this machine reach every country's sources?")
    sp.add_argument("--country", default="all", help="IN, TH, MY or all (default all)")
    sp.set_defaults(fn=cmd_check_sources)
    sub.add_parser("report").set_defaults(fn=cmd_report)
    sp = sub.add_parser("llm-smoke", help="Qwen extraction + embeddings on 10 documents (test LM Studio)")
    sp.add_argument("--n", type=int, default=10)
    sp.add_argument("--dry-run", action="store_true", help="call the LLM but write nothing")
    sp.set_defaults(fn=cmd_llm_smoke)
    sub.add_parser("resolve-flags", help="resolve quality flags whose evidence settles them").set_defaults(
        fn=cmd_resolve_flags
    )
    sp = sub.add_parser("storage-upload", help="one-time upload of local originals to S3/MinIO")
    sp.add_argument("--limit", type=int)
    sp.add_argument("--switch", action="store_true", help="rewrite documents.storage_path to s3:// URIs")
    sp.set_defaults(fn=cmd_storage_upload)
    sp = sub.add_parser("snapshot-export", help="database dump (+ files zip) to share with a collaborator")
    sp.add_argument("--with-files", action="store_true", help="also zip the stored originals and page text")
    sp.set_defaults(fn=cmd_snapshot_export)
    sp = sub.add_parser("snapshot-import", help="load a snapshot .dump (replaces the database) or files .zip")
    sp.add_argument("file")
    sp.add_argument("--yes", action="store_true", help="confirm replacing the database")
    sp.set_defaults(fn=cmd_snapshot_import)
    sp = sub.add_parser("db", help="start, stop or check the local PostgreSQL server")
    sp.add_argument("action", choices=["start", "stop", "status"])
    sp.set_defaults(fn=cmd_db)
    sp = sub.add_parser("api")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8000)
    sp.set_defaults(fn=cmd_api)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
