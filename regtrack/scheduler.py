"""Each source crawls on its own schedule (regtrack/schedule.py: every N hours, daily, weekly or manual, set in
Admin › Scraping schedule; re-read every 2 minutes); every crawl is followed by
a pipeline run that moves new files through all stages. Runs never fail because the LLM is down.

    python -m regtrack.cli schedule                  # every country: one auto-sync process each (main_all)
    python -m regtrack.cli schedule --country TH     # one country's blocking APScheduler loop (main)
    python -m regtrack.cli crawl MORTH_API           # one run now (what Windows Task Scheduler calls)

A process sees one country's rows (regtrack/country.py), so each country's auto-sync is its own process; `schedule`
with no country starts and supervises one per country. A country's loop holds a database lock for as long as it runs,
so however the auto-syncs are started (one `schedule`, a window per country, both), each country runs exactly once.

The loop writes app_settings 'scheduler_heartbeat' and 'scheduler_heartbeat_<CC>' every 5 minutes so the portal can
show whether it is alive, and skips scheduled crawls while app_settings 'auto_sync' is 'false' (the Admin switch).
Manual runs are not affected.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time

from regtrack import country
from regtrack.db import connect

log = logging.getLogger(__name__)
_lock = threading.Lock()  # one pipeline run at a time


# source code -> module in regtrack.sources, per country (Thai crawlers are added here when they exist)
CRAWLERS_BY_COUNTRY: dict[str, dict[str, str]] = {
    "IN": {"MORTH_API": "morth", "ARAI_AIS": "arai", "EGAZETTE": "egazette", "INDIACODE": "indiacode"},
    "TH": {"TH_TISI_MANDATORY": "thailand_tisi", "TH_EPING_TBT": "wto_eping", "TH_LOCAL": "local_import"},
    # one module for the five JPJ / DOE pages: its crawl(code) takes the source code
    "MY": {
        c: "malaysia"
        for c in (
            "MY_JPJ_VTA",
            "MY_JPJ_CTA",
            "MY_JPJ_AED",
            "MY_DOE_EMISSION",
            "MY_DOE_VTA_GUIDE",
            "MY_JPJ_ACTS",
            "MY_DOE_REGS",
        )
    }
    | {"MY_EPING_TBT": "wto_eping"}
    | {"MY_LOCAL": "local_import"},
}
CRAWLERS = CRAWLERS_BY_COUNTRY["IN"]  # India's; code that runs crawls uses crawlers()


def crawlers(cc: str | None = None) -> dict[str, str]:
    """The crawlers of the current country (or of `cc`)."""
    return CRAWLERS_BY_COUNTRY.get(country.code(cc), {})


HEARTBEAT_MIN = 5
REPORT_CHECK_MIN = 15  # how often due scheduled reports are looked for (a new schedule's first report)


def crawl_source(code: str, cc: str | None = None) -> dict:
    mods = crawlers(cc)
    if code not in mods:
        raise ValueError(f"no crawler for {code} in country {country.code(cc)}")
    import importlib

    mod = importlib.import_module(f"regtrack.sources.{mods[code]}")
    return mod.crawl(code) if getattr(mod, "CRAWLS_BY_CODE", False) else mod.crawl()


PIPELINE_LOCK = 774201  # pg advisory lock: one pipeline run at a time across processes (scheduler, API sync)


def run_pipeline_locked(cc: str | None = None):
    """One pipeline run over the files of `cc` (default: this process's country). Another country's files (Admin ›
    Sync now on Thailand, served by the API whose own country is India) are processed by a child process for that
    country, since the pipeline only sees its process's country."""
    with _lock, connect() as lk:
        lk.execute("SELECT pg_advisory_lock(%s)", (PIPELINE_LOCK,))
        try:
            if cc and country.code(cc) != country.code():
                return _pipeline_in_child(country.code(cc))
            from regtrack.pipeline.runner import run_pipeline

            return run_pipeline()
        finally:
            lk.execute("SELECT pg_advisory_unlock(%s)", (PIPELINE_LOCK,))


def _pipeline_in_child(cc: str) -> dict:
    rc = subprocess.run(
        [sys.executable, "-m", "regtrack.cli", "run", "--country", cc],
        env={**os.environ, "REGTRACK_COUNTRY": cc},
        check=False,
    ).returncode
    if rc:
        log.error("pipeline run for %s ended with exit code %s", cc, rc)
    return {"country": cc, "returncode": rc}


def run_source(code: str, process: bool = True, cc: str | None = None) -> dict:
    out = {"crawl": crawl_source(code, cc)}
    if process:
        out["pipeline"] = run_pipeline_locked(cc)
    return out


def run_all(on_step=None, cc: str | None = None) -> dict:
    """Crawl every source one after another (a failing source does not stop the others), then one pipeline run."""
    out: dict = {"crawl": {}, "errors": {}}
    for code in crawlers(cc):
        if on_step:
            on_step(code)
        try:
            out["crawl"][code] = crawl_source(code, cc)
        except Exception as e:  # noqa: BLE001
            log.exception("crawl %s failed", code)
            out["errors"][code] = f"{type(e).__name__}: {e}"[:300]
    if on_step:
        on_step("pipeline")
    out["pipeline"] = run_pipeline_locked(cc)
    return out


def source_schedules() -> dict[str, dict]:
    """The current country's crawled sources and their schedules (regtrack/schedule.py)."""
    from regtrack import schedule

    with connect() as conn:
        rows = conn.execute(
            "SELECT code, config, sync_frequency_minutes FROM sources "
            f"WHERE is_active AND {country.region_sql()} AND code = ANY(%s) ORDER BY id",
            (list(crawlers()),),
        ).fetchall()
    return {r["code"]: schedule.of(r["config"], r["sync_frequency_minutes"]) for r in rows}


def sync_jobs(sched, applied: dict[str, dict], first: bool = False) -> None:
    """Add, change or remove each source's job when its schedule (Admin › Scraping schedule) changed; runs at start
    and every 2 minutes, so a change applies without restarting the scheduler."""
    from regtrack import schedule

    try:
        wanted = source_schedules()
    except Exception:  # noqa: BLE001  the database may be restarting: keep the jobs as they are
        log.exception("reading the source schedules failed")
        return
    for i, (code, s) in enumerate(wanted.items()):
        if applied.get(code) == s:
            continue
        if sched.get_job(code):
            sched.remove_job(code)
        trig = schedule.trigger(s)
        if trig:
            kind, args = trig
            extra = {"next_run_time": _staggered(i)} if first and kind == "interval" else {}
            sched.add_job(
                _scheduled_run,
                kind,
                args=[code],
                id=code,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=3600,
                **args,
                **extra,
            )
        log.info("scheduled %s: %s", code, schedule.label(s))
        applied[code] = s
    for code in [c for c in applied if c not in wanted]:  # a source no longer active
        if sched.get_job(code):
            sched.remove_job(code)
        applied.pop(code)


SCHEDULER_LOCK = 774300  # + the country's place in CRAWLERS_BY_COUNTRY: held by that country's running auto-sync
ALREADY_RUNNING = 3  # exit code of a country's auto-sync that found another one already serving the country


def schedule_countries() -> list[str]:
    """Countries `cli schedule` serves: env REGTRACK_SCHEDULE_COUNTRIES (e.g. "IN,TH"), else every country with
    crawlers."""
    raw = os.getenv("REGTRACK_SCHEDULE_COUNTRIES", "")
    wanted = [c.strip().upper() for c in raw.split(",") if c.strip()] or list(CRAWLERS_BY_COUNTRY)
    return [c for c in dict.fromkeys(wanted) if c in CRAWLERS_BY_COUNTRY]


def country_lock_key(cc: str) -> int:
    return SCHEDULER_LOCK + list(CRAWLERS_BY_COUNTRY).index(country.code(cc))


def main() -> int:
    """This process's country's auto-sync (blocking). Returns ALREADY_RUNNING at once when another auto-sync already
    serves the country, 1 when it lost the database connection holding that lock (its supervisor restarts it)."""
    from apscheduler.schedulers.blocking import BlockingScheduler

    cc = country.code()
    holder = connect(autocommit=True)  # open for as long as the loop runs: its session holds the country's lock
    if not holder.execute("SELECT pg_try_advisory_lock(%s) AS ok", (country_lock_key(cc),)).fetchone()["ok"]:
        log.warning("an auto-sync for %s is already running: this one stops", cc)
        holder.close()
        return ALREADY_RUNNING
    log.info("auto-sync for %s started", cc)
    lost = threading.Event()
    sched = BlockingScheduler(timezone="Asia/Kolkata")
    applied: dict[str, dict] = {}
    sync_jobs(sched, applied, first=True)
    sched.add_job(
        sync_jobs, "interval", minutes=2, args=[sched, applied], id="schedules", max_instances=1, coalesce=True
    )
    # pipeline catch-up every hour: picks up files left behind while the LLM / embeddings were offline
    sched.add_job(_catch_up, "interval", hours=1, id="pipeline", max_instances=1, coalesce=True)
    # scheduled reports (portal: Reports > Schedules) whose date has come
    sched.add_job(
        _reports,
        "interval",
        minutes=REPORT_CHECK_MIN,
        id="reports",
        max_instances=1,
        coalesce=True,
        next_run_time=_staggered(-2),
    )
    sched.add_job(
        heartbeat,
        "interval",
        minutes=HEARTBEAT_MIN,
        args=[cc, holder, sched, lost],
        id="heartbeat",
        next_run_time=_staggered(-1),
    )
    try:
        sched.start()
    finally:
        holder.close()
    return 1 if lost.is_set() else 0


def main_all(countries: list[str] | None = None, poll: float = 10.0) -> int:
    """`cli schedule`: one auto-sync process per country, each restarted when it stops (backing off up to 10 minutes
    when it keeps failing). A country already served by another auto-sync is retried every 10 minutes, so this
    takes over if that one stops."""
    import signal

    ccs = countries or schedule_countries()
    procs: dict[str, subprocess.Popen] = {}
    due = dict.fromkeys(ccs, 0.0)
    started: dict[str, float] = {}
    fails = dict.fromkeys(ccs, 0)

    def stop(*_):
        raise SystemExit(0)

    try:
        signal.signal(signal.SIGTERM, stop)
    except (ValueError, OSError):  # not the main thread / not supported here
        pass
    log.info("auto-sync for %s", ", ".join(ccs))
    try:
        while True:
            now = time.time()
            for cc in ccs:
                p = procs.get(cc)
                if p is not None and p.poll() is None:
                    continue
                if p is not None:
                    procs.pop(cc)
                    if p.returncode == ALREADY_RUNNING:
                        wait = 600
                        log.info("%s is served by another auto-sync: checking again in 10 minutes", cc)
                    else:
                        fails[cc] = fails[cc] + 1 if now - started[cc] < 600 else 1
                        wait = min(600, 15 * 2 ** fails[cc])
                        log.warning("auto-sync %s stopped (exit %s): restarting in %d s", cc, p.returncode, wait)
                    due[cc] = now + wait
                if now >= due[cc]:
                    procs[cc] = subprocess.Popen(
                        [sys.executable, "-m", "regtrack.cli", "schedule", "--country", cc],
                        env={**os.environ, "REGTRACK_COUNTRY": cc},
                    )
                    started[cc] = now
                    log.info("auto-sync %s: process %s", cc, procs[cc].pid)
            time.sleep(poll)
    finally:
        for p in procs.values():
            if p.poll() is None:
                p.terminate()
        for p in procs.values():
            try:
                p.wait(15)
            except subprocess.TimeoutExpired:
                p.kill()


def _reports() -> None:
    from regtrack.api.workspace import run_due_schedules

    try:
        for name in run_due_schedules():
            log.info("scheduled report written: %s", name)
    except Exception:  # noqa: BLE001  a report failure must not stop the scheduler
        log.exception("scheduled reports failed")


def heartbeat(cc: str | None = None, holder=None, sched=None, lost: threading.Event | None = None) -> None:
    """'scheduler_heartbeat' (any country) and 'scheduler_heartbeat_<CC>'. When the connection holding the
    country's lock is gone (database restarted), the loop stops so its supervisor starts a fresh one."""
    if holder is not None:
        try:
            holder.execute("SELECT 1")
        except Exception:  # noqa: BLE001
            log.error("lost the database session holding the %s auto-sync lock: restarting", cc)
            if lost is not None:
                lost.set()
            if sched is not None:
                sched.shutdown(wait=False)
            return
    cc = country.code(cc)
    with connect() as conn:
        for key in ("scheduler_heartbeat", f"scheduler_heartbeat_{cc}"):
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (%s, to_jsonb(now()::text)) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (key,),
            )
        conn.commit()


def auto_sync_enabled() -> bool:
    with connect() as conn:
        r = conn.execute("SELECT value #>> '{}' AS value FROM app_settings WHERE key='auto_sync'").fetchone()
    return not r or r["value"] != "false"


def _scheduled_run(code: str) -> None:
    if not auto_sync_enabled():
        log.info("auto_sync is off: skipping scheduled crawl of %s", code)
        return
    run_source(code)


def _staggered(i: int):
    from datetime import datetime, timedelta

    return datetime.now() + timedelta(minutes=2 + 10 * i) if i >= 0 else datetime.now()


def _catch_up() -> None:
    if _lock.acquire(blocking=False):
        try:
            with connect() as lk:
                if not lk.execute("SELECT pg_try_advisory_lock(%s) AS ok", (PIPELINE_LOCK,)).fetchone()["ok"]:
                    return
                try:
                    from regtrack.pipeline.runner import run_pipeline

                    run_pipeline()
                finally:
                    lk.execute("SELECT pg_advisory_unlock(%s)", (PIPELINE_LOCK,))
        finally:
            _lock.release()
