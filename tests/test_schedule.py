"""Admin › Scraping schedule (regtrack/schedule.py, PUT /portal/admin/schedule, the scheduler's jobs)."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from regtrack import auth, schedule

IST = ZoneInfo("Asia/Kolkata")


def test_validate_and_labels():
    assert schedule.validate({"mode": "interval", "hours": "12"}) == {"mode": "interval", "hours": 12}
    assert schedule.label(schedule.validate({"mode": "daily", "time": "02:30"})) == "daily at 02:30"
    w = schedule.validate({"mode": "weekly", "weekday": "Monday", "time": "23:00"})
    assert (
        w == {"mode": "weekly", "weekday": "mon", "time": "23:00"} and schedule.label(w) == "weekly on Monday at 23:00"
    )
    assert schedule.validate({"mode": "manual", "hours": 6}) == {"mode": "manual"}
    for bad in (
        {"mode": "interval", "hours": 5},
        {"mode": "daily", "time": "25:00"},
        {"mode": "weekly", "time": "02:00"},
        {"mode": "hourly"},
    ):
        with pytest.raises(ValueError):
            schedule.validate(bad)


def test_old_rule_without_a_stored_schedule():
    assert schedule.of({}, 360) == {"mode": "interval", "hours": 6}
    assert schedule.of(None, 1440) == {"mode": "interval", "hours": 6}  # capped at 6 h, as before
    assert schedule.of({}, 0) == {"mode": "manual"}
    assert schedule.of({"schedule": {"mode": "daily", "time": "02:00"}}, 360)["mode"] == "daily"


def test_triggers_and_next_run():
    assert schedule.trigger({"mode": "interval", "hours": 3}) == ("interval", {"hours": 3})
    kind, args = schedule.trigger({"mode": "weekly", "weekday": "fri", "time": "06:15"})
    assert kind == "cron" and args["day_of_week"] == "fri" and (args["hour"], args["minute"]) == (6, 15)
    assert schedule.trigger({"mode": "manual"}) is None
    now = datetime(2026, 11, 30, 10, 0, tzinfo=IST)  # a Monday
    assert schedule.next_run({"mode": "daily", "time": "02:00"}, None, now) == datetime(2026, 12, 1, 2, 0, tzinfo=IST)
    assert schedule.next_run({"mode": "daily", "time": "18:00"}, None, now) == datetime(2026, 11, 30, 18, 0, tzinfo=IST)
    assert schedule.next_run({"mode": "weekly", "weekday": "wed", "time": "02:00"}, None, now).day == 2
    assert schedule.next_run({"mode": "interval", "hours": 6}, now, now) == datetime(2026, 11, 30, 16, 0, tzinfo=IST)
    assert schedule.minutes({"mode": "weekly", "weekday": "mon", "time": "00:00"}) == 10080


def test_only_admins_change_the_schedule():
    assert auth.needed_role("PUT", "/portal/admin/schedule") == "admin"
