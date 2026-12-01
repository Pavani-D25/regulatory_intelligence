"""Auto-sync for every country: `cli schedule` runs one process per country and restarts them, a country is never
served twice, another country's files are processed for that country, a local-import folder absent on this machine
is skipped, and each country's "auto-sync running" comes from its own heartbeat."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from regtrack import config, scheduler


@pytest.fixture()
def test_db(migrated, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", migrated[0].replace("postgresql://", "postgresql+psycopg://", 1))
    monkeypatch.delenv("REGTRACK_COUNTRY", raising=False)
    config.get_settings.cache_clear()
    yield migrated[0]
    config.get_settings.cache_clear()


def test_schedule_countries(monkeypatch):
    monkeypatch.delenv("REGTRACK_SCHEDULE_COUNTRIES", raising=False)
    assert scheduler.schedule_countries() == ["IN", "TH", "MY"]
    monkeypatch.setenv("REGTRACK_SCHEDULE_COUNTRIES", " th, in ,XX,TH")
    assert scheduler.schedule_countries() == ["TH", "IN"]  # unknown and repeated codes dropped
    keys = {scheduler.country_lock_key(c) for c in ("IN", "TH", "MY")}
    assert len(keys) == 3 and scheduler.PIPELINE_LOCK not in keys


def test_a_country_is_never_served_twice(test_db, monkeypatch):
    from regtrack.db import connect

    monkeypatch.setenv("REGTRACK_COUNTRY", "TH")
    config.get_settings.cache_clear()
    with connect(autocommit=True) as other:  # another auto-sync already serving Thailand
        other.execute("SELECT pg_advisory_lock(%s)", (scheduler.country_lock_key("TH"),))
        assert scheduler.main() == scheduler.ALREADY_RUNNING


class FakeProc:
    started: list[str] = []

    def __init__(self, cmd, env):
        self.cc = env["REGTRACK_COUNTRY"]
        assert cmd[-2:] == ["--country", self.cc]
        FakeProc.started.append(self.cc)
        self.pid = len(FakeProc.started)
        # Malaysia is already served elsewhere; Thailand's first process crashes; India keeps running
        self.returncode = {"MY": scheduler.ALREADY_RUNNING, "TH": 1}.get(self.cc) if self.pid <= 3 else None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = -15

    def wait(self, _t):
        return self.returncode


def test_main_all_starts_and_restarts_each_country(monkeypatch):
    FakeProc.started = []
    clock = {"t": 1000.0, "ticks": 0}

    def sleep(_s):
        clock["ticks"] += 1
        clock["t"] += 31  # Thailand's restart waits 30 s after its first failure
        if clock["ticks"] == 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(scheduler.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(scheduler.time, "time", lambda: clock["t"])
    monkeypatch.setattr(scheduler.time, "sleep", sleep)
    with pytest.raises(KeyboardInterrupt):
        scheduler.main_all(["IN", "TH", "MY"])
    # all three at once; Thailand again after its crash; Malaysia not again within 10 minutes
    assert FakeProc.started == ["IN", "TH", "MY", "TH"]


def test_other_country_files_are_processed_for_that_country(test_db, monkeypatch):
    calls = []

    def fake_run(cmd, env, check):
        calls.append((cmd[-3:], env["REGTRACK_COUNTRY"]))

        class R:
            returncode = 0

        return R()

    monkeypatch.setattr(scheduler.subprocess, "run", fake_run)
    assert scheduler.run_pipeline_locked("TH") == {"country": "TH", "returncode": 0}
    assert calls == [(["run", "--country", "TH"], "TH")]


def test_missing_local_folder_is_skipped(tmp_path, monkeypatch):
    from regtrack.sources import local_import

    monkeypatch.setenv("IMPORT_DIR", str(tmp_path / "absent"))
    config.get_settings.cache_clear()
    try:
        out = local_import.crawl("TH_LOCAL")  # returns before touching the database
    finally:
        config.get_settings.cache_clear()
    assert out["status"] == "skipped"


def test_auto_sync_status_per_country():
    from regtrack.api.portal import scheduler_status

    now = datetime.now().astimezone()
    settings = {
        "scheduler_heartbeat": now.isoformat(),
        "scheduler_heartbeat_IN": now.isoformat(),
        "scheduler_heartbeat_TH": (now - timedelta(hours=2)).isoformat(),
    }
    assert scheduler_status(settings, "IN")["alive"] is True
    assert scheduler_status(settings, "TH")["alive"] is False  # India's loop does not make Thailand look alive
    assert scheduler_status({"scheduler_heartbeat": now.isoformat()}, "MY")["alive"] is True  # older loop
