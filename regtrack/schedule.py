"""When each source is collected (Admin › Scraping schedule).

A source's schedule lives in sources.config['schedule']:
    {"mode": "interval", "hours": 6}                              every N hours (1, 3, 6, 12)
    {"mode": "daily", "time": "02:00"}                            every day at that time
    {"mode": "weekly", "weekday": "mon", "time": "02:00"}         every week, that day and time
    {"mode": "manual"}                                            never automatically (Sync still works)
Times are the scheduler's time zone (Asia/Kolkata). A source without one keeps the old rule: every
sync_frequency_minutes, at most 6 hours. sources.sync_frequency_minutes is kept in step (0 = manual).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

TZ = "Asia/Kolkata"
MODES = ("interval", "daily", "weekly", "manual")
HOURS = (1, 3, 6, 12)
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_NAME = dict(
    zip(WEEKDAYS, ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"), strict=True)
)
TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def of(config: dict | None, frequency_minutes: int | None) -> dict:
    """The source's schedule (its stored one, else every sync_frequency_minutes capped at 6 h, the old rule)."""
    s = (config or {}).get("schedule")
    if isinstance(s, dict) and s.get("mode") in MODES:
        return s
    if not frequency_minutes:
        return {"mode": "manual"}
    return {"mode": "interval", "hours": max(1, min(round(frequency_minutes / 60), 6))}


def validate(body: dict) -> dict:
    """A schedule from the Admin form; ValueError with a readable reason when it is not one."""
    mode = body.get("mode")
    if mode not in MODES:
        raise ValueError("mode is interval, daily, weekly or manual")
    if mode == "manual":
        return {"mode": "manual"}
    if mode == "interval":
        try:
            hours = int(body.get("hours"))
        except (TypeError, ValueError):
            hours = 0
        if hours not in HOURS:
            raise ValueError(f"hours is one of {', '.join(map(str, HOURS))}")
        return {"mode": "interval", "hours": hours}
    time = str(body.get("time") or "")
    if not TIME.match(time):
        raise ValueError("time is HH:MM (24-hour), e.g. 02:00")
    if mode == "daily":
        return {"mode": "daily", "time": time}
    day = str(body.get("weekday") or "").lower()[:3]
    if day not in WEEKDAYS:
        raise ValueError("weekday is mon … sun")
    return {"mode": "weekly", "weekday": day, "time": time}


def minutes(s: dict) -> int:
    """sources.sync_frequency_minutes for a schedule (0 = not scheduled)."""
    return {"interval": s.get("hours", 6) * 60, "daily": 1440, "weekly": 10080}.get(s["mode"], 0)


def label(s: dict) -> str:
    if s["mode"] == "interval":
        return f"every {s['hours']} h"
    if s["mode"] == "daily":
        return f"daily at {s['time']}"
    if s["mode"] == "weekly":
        return f"weekly on {DAY_NAME[s['weekday']]} at {s['time']}"
    return "manual only"


def trigger(s: dict) -> tuple[str, dict] | None:
    """APScheduler trigger name and arguments; None for manual."""
    if s["mode"] == "interval":
        return "interval", {"hours": s["hours"]}
    if s["mode"] in ("daily", "weekly"):
        h, m = (int(x) for x in s["time"].split(":"))
        args = {"hour": h, "minute": m, "timezone": TZ}
        if s["mode"] == "weekly":
            args["day_of_week"] = s["weekday"]
        return "cron", args
    return None


def next_run(s: dict, last_run: datetime | None, now: datetime) -> datetime | None:
    """When the source is next due (for the Admin list): last run + interval, else the next daily / weekly time."""
    if s["mode"] == "manual":
        return None
    if s["mode"] == "interval":
        return last_run + timedelta(hours=s["hours"]) if last_run else None
    h, m = (int(x) for x in s["time"].split(":"))
    from zoneinfo import ZoneInfo

    local = now.astimezone(ZoneInfo(TZ))
    t = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if s["mode"] == "daily":
        return t if t > local else t + timedelta(days=1)
    t += timedelta(days=(WEEKDAYS.index(s["weekday"]) - t.weekday()) % 7)
    return t if t > local else t + timedelta(days=7)
