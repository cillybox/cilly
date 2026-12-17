"""Schedules: messages that go to an agent at set times (the config's "schedules" list).

Daily and weekly times are this PC's local time, as you typed them, so a daily 06:00 stays at 06:00
when the clocks change.  "every" counts from when the schedule was made, and "once" is a moment in UTC.
A schedule runs at most once per slot: the latest time it was meant to run, after its last run."""

from __future__ import annotations

import datetime as dt
import json
import re
import time

from .projects import clean_text

KINDS = ("once", "daily", "weekly", "every")
MAX = 50
NAME_MAX, PROMPT_MAX, ERROR_MAX = 60, 4000, 300
HOURS = (1, 168)
AHEAD_MAX = 30 * 86400  # how far ahead an agent may ask to be woken
FILE = "schedule.json"  # an agent's follow-up request, in its ~/outbox/
ID = re.compile(r"[0-9a-f]{8}")
AT = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
BY = re.compile(r"[A-Za-z0-9 ._-]{1,48}")  # "you", or the agent that asked (agent names follow this)
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class ScheduleError(ValueError):
    pass


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def parse_iso(s) -> float:
    """A time with its offset ("2026-12-16T18:00:00Z"), as seconds since the epoch."""
    try:
        d = dt.datetime.fromisoformat(s) if isinstance(s, str) and len(s) <= 40 else None
    except ValueError:
        d = None
    if d is None or d.tzinfo is None:
        raise ScheduleError("the time must look like 2026-12-16T18:00:00Z")
    return d.timestamp()


def _local(day: dt.date, at: str) -> float:
    h, m = map(int, at.split(":"))
    return time.mktime((day.year, day.month, day.day, h, m, 0, 0, 0, -1))  # -1: whether DST applies is looked up


def _today(now: float) -> dt.date:
    t = time.localtime(now)
    return dt.date(t.tm_year, t.tm_mon, t.tm_mday)


def slot(s: dict, now: float) -> float | None:
    """The latest time s was meant to run at, up to now.  None: not yet."""
    if s["kind"] == "once":
        t = parse_iso(s["time"])
        return t if t <= now else None
    if s["kind"] == "every":
        step, start = s["hours"] * 3600, parse_iso(s["created"])
        n = int((now - start) // step)
        return start + n * step if n >= 1 else None
    day = _today(now)
    if s["kind"] == "weekly":
        day -= dt.timedelta(days=(day.weekday() - s["day"]) % 7)
    t = _local(day, s["at"])
    return t if t <= now else _local(day - dt.timedelta(days=7 if s["kind"] == "weekly" else 1), s["at"])


def next_run(s: dict, now: float) -> float | None:
    """When s runs next, if it's on.  None: a "once" that ran or was turned off."""
    if not s["enabled"]:
        return None
    if s["kind"] == "once":
        return None if s.get("last_run") else parse_iso(s["time"])
    if s["kind"] == "every":
        step, start = s["hours"] * 3600, parse_iso(s["created"])
        return start + (max(0, int((now - start) // step)) + 1) * step
    day = _today(now)
    if s["kind"] == "weekly":
        day += dt.timedelta(days=(s["day"] - day.weekday()) % 7)
    t = _local(day, s["at"])
    return t if t > now else _local(day + dt.timedelta(days=7 if s["kind"] == "weekly" else 1), s["at"])


def due(s: dict, now: float) -> bool:
    """Whether s should run now: on, and its latest slot came after its last run (or after it was
    turned on or changed, so a slot it missed while off never runs late)."""
    if not s["enabled"]:
        return False
    if s["kind"] == "once":
        return not s.get("last_run") and parse_iso(s["time"]) <= now
    t = slot(s, now)
    after = max(parse_iso(x) for x in (s["created"], s.get("armed"), s.get("last_run")) if x)
    return t is not None and t > after


def when_text(t: float, now: float) -> str:
    """A moment in this PC's local time: "today at 18:00", "tomorrow at 06:00", "Dec 16 at 18:00"."""
    day, hm = _today(t), time.strftime("%H:%M", time.localtime(t))
    if day == _today(now):
        return f"today at {hm}"
    if day == _today(now) + dt.timedelta(days=1):
        return f"tomorrow at {hm}"
    return f"{time.strftime('%b', time.localtime(t))} {day.day} at {hm}"


def _line(v, what: str, limit: int) -> str:
    s = " ".join(clean_text(v, 10 * limit).split()) if isinstance(v, str) else None
    if not s:
        raise ScheduleError(f"{what} is empty")
    if len(s) > limit:
        raise ScheduleError(f"{what} is longer than {limit} characters")
    return s


def clean_prompt(v) -> str:
    s = clean_text(v, 10 * PROMPT_MAX) if isinstance(v, str) else ""
    if not s:
        raise ScheduleError("the message is empty")
    if len(s) > PROMPT_MAX:
        raise ScheduleError(f"the message is longer than {PROMPT_MAX} characters")
    return s


def _timing(body: dict, now: float) -> dict:
    """The fields of each kind, from what you typed.  "once" takes a local date and time."""
    kind = body.get("kind")
    if kind not in KINDS:
        raise ScheduleError("pick once, daily, weekly or every few hours")
    at = body.get("at")
    if kind != "every" and not (isinstance(at, str) and AT.fullmatch(at)):
        raise ScheduleError("the time must look like 06:00")
    if kind == "daily":
        return {"kind": kind, "at": at}
    if kind == "weekly":
        if type(body.get("day")) is not int or not 0 <= body["day"] <= 6:
            raise ScheduleError("pick a day of the week")
        return {"kind": kind, "at": at, "day": body["day"]}
    if kind == "every":
        h = body.get("hours")
        if type(h) is not int or not HOURS[0] <= h <= HOURS[1]:
            raise ScheduleError(f"every {HOURS[0]} to {HOURS[1]} hours")
        return {"kind": kind, "hours": h}
    d = body.get("date")
    try:
        day = dt.date.fromisoformat(d) if isinstance(d, str) and DATE.fullmatch(d) else None
    except ValueError:
        day = None
    if day is None:
        raise ScheduleError("the date must look like 2026-12-16")
    t = _local(day, at)
    if t <= now:
        raise ScheduleError("that time has passed")
    return {"kind": kind, "time": iso(t)}


def make(body: dict, now: float, old: dict | None = None, *, sid: str = "", by: str = "you") -> dict:
    """A schedule from the Add or Edit form.  Editing keeps its id, author and last run, and a slot
    from before the edit never runs."""
    if not isinstance(body, dict):
        raise ScheduleError("a schedule is an object")
    agent = body.get("agent")
    if not (isinstance(agent, str) and ID.fullmatch(agent)):
        raise ScheduleError("pick an agent")
    s = {"id": old["id"] if old else sid, "name": _line(body.get("name"), "the name", NAME_MAX), "agent": agent,
         "prompt": clean_prompt(body.get("prompt")), **_timing(body, now),
         "enabled": body.get("enabled", True) is not False, "last_run": old.get("last_run") if old else None,
         "created": old["created"] if old else iso(now), "by": old["by"] if old else by, "armed": iso(now)}
    check(s)
    return s


def proposal(text, now: float) -> dict:
    """An agent's ~/outbox/schedule.json: {"when": "+12h" | "+30m" | a UTC time, "prompt": "..."}.
    The file comes from the VM, so every part is checked and anything off is refused with the reason."""
    try:
        doc = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        doc = None
    if not isinstance(doc, dict):
        raise ScheduleError("the file isn't a JSON object")
    when = doc.get("when")
    m = re.fullmatch(r"\+([0-9]{1,6})([hm])", when) if isinstance(when, str) else None
    try:
        t = now + int(m.group(1)) * (3600 if m.group(2) == "h" else 60) if m else parse_iso(when)
    except ScheduleError:
        raise ScheduleError('"when" must be +12h, +30m or a UTC time like 2026-12-16T18:00:00Z') from None
    if t <= now:
        raise ScheduleError('"when" has passed')
    if t > now + AHEAD_MAX:
        raise ScheduleError('"when" is more than 30 days ahead')
    return {"time": iso(t), "prompt": clean_prompt(doc.get("prompt"))}


def check(s, where: str = "schedule") -> None:
    """A stored schedule, field by field (ValueError with the reason)."""
    if not isinstance(s, dict):
        raise ValueError(f"{where} must be an object")
    def bad(field, what):
        raise ValueError(f"{where}.{field} {what}")
    if not (isinstance(s.get("id"), str) and ID.fullmatch(s["id"])):
        bad("id", "must be 8 hex digits")
    if not (isinstance(s.get("agent"), str) and ID.fullmatch(s["agent"])):
        bad("agent", "must be an agent id")
    for field, limit in (("name", NAME_MAX), ("prompt", PROMPT_MAX)):
        v = s.get(field)
        if not isinstance(v, str) or not v.strip() or len(v) > limit or clean_text(v, limit) != v.strip():
            bad(field, f"must be plain text of 1 to {limit} characters")
    if s.get("kind") not in KINDS:
        bad("kind", f"must be one of {', '.join(KINDS)}")
    if s["kind"] in ("daily", "weekly") and not (isinstance(s.get("at"), str) and AT.fullmatch(s["at"])):
        bad("at", "must be a time like 06:00")
    if s["kind"] == "weekly" and (type(s.get("day")) is not int or not 0 <= s["day"] <= 6):
        bad("day", "must be 0 (Monday) to 6 (Sunday)")
    if s["kind"] == "every" and (type(s.get("hours")) is not int or not HOURS[0] <= s["hours"] <= HOURS[1]):
        bad("hours", f"must be {HOURS[0]} to {HOURS[1]}")
    for field in ("created", *(("time",) if s["kind"] == "once" else ()), "last_run", "armed"):
        v = s.get(field)
        if v is None and field in ("last_run", "armed"):
            continue
        try:
            parse_iso(v)
        except ScheduleError:
            bad(field, "must be a time like 2026-12-16T18:00:00Z")
    if not isinstance(s.get("enabled"), bool):
        bad("enabled", "must be true or false")
    if not (isinstance(s.get("by"), str) and BY.fullmatch(s["by"])):
        bad("by", "must be you or an agent's name")
    if s.get("error") is not None and not (isinstance(s["error"], str) and len(s["error"]) <= ERROR_MAX):
        bad("error", f"must be text of up to {ERROR_MAX} characters")


def check_all(schedules) -> None:
    if not isinstance(schedules, list) or len(schedules) > MAX:
        raise ValueError(f"schedules must be a list of at most {MAX}")
    for i, s in enumerate(schedules):
        check(s, f"schedules[{i}]")
    if len({s["id"] for s in schedules}) < len(schedules):
        raise ValueError("schedules: two have the same id")
