"""Alarm rules: which alarm time belongs to which shift.

A rule says: a shift at this branch, with one of these hour codes and this start time,
gets an alarm at this time. When no rule fits, the note says "onbekend" (unknown) and
the iPhone asks. The app only writes a line in the note of the event ("Wekker: 08:10").
Setting the alarm itself is done by the iPhone, with a shortcut in the Shortcuts app.

The rules are plain settings without personal data. There are no default rules: every
employer and every branch is different.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from dates import minutes_to_clock
from i18n import t

UNKNOWN = "onbekend"

_CLOCK = re.compile(r"^\s*(\d{1,2})[:.]?(\d{2})\s*$")


def clock_to_minutes(text) -> int | None:
    """"9:45", "09:45", "9.45" and "0945" become 585. Anything that is not a clock time gives None."""
    match = _CLOCK.match(str(text or ""))
    if not match:
        return None
    hours, minutes = int(match.group(1)), int(match.group(2))
    if hours > 23 or minutes > 59:
        return None
    return hours * 60 + minutes


def _key(text) -> str:
    return " ".join(str(text or "").split()).casefold()


def rule_from_form(branch, hour_codes, begin, alarm, others: list[dict]) -> tuple[dict | None, str]:
    """One rule from the form. Returns (rule, error message).

    `others` are the rules that already exist, without the one being edited. The same
    branch and start time may only appear twice when the hour codes differ; otherwise
    two rules would claim the same shift.
    """
    branch = " ".join(str(branch or "").split())
    codes = list(dict.fromkeys(code.strip() for code in hour_codes if code.strip()))
    if not branch:
        return None, t("alarms.error.branch")
    if not codes:
        return None, t("alarms.error.hour_code")
    begin_minutes, alarm_minutes = clock_to_minutes(begin), clock_to_minutes(alarm)
    if begin_minutes is None or alarm_minutes is None:
        return None, t("alarms.error.time")
    if alarm_minutes >= begin_minutes:
        return None, t("alarms.error.order")
    for other in others:
        if _key(other["branch"]) != _key(branch) or other["begin"] != begin_minutes:
            continue
        double = {_key(c) for c in other["hour_codes"]} & {_key(c) for c in codes}
        if double:
            return None, t("alarms.error.double", code=", ".join(sorted(double)))
    return {"branch": branch, "hour_codes": codes, "begin": begin_minutes, "alarm": alarm_minutes}, ""


def alarm_time(shift: dict, codes: dict, rules: list[dict]) -> int | None:
    """The alarm in minutes, or None when no rule fits the shift.

    The branch may be the name ("Sittard") or the code ("3176"). The hour code is the
    short code ("99"), not its name.
    """
    branches = {_key(shift.get("store")), _key(shift.get("store_code"))} - {""}
    code, _name = codes.get(shift.get("hour_code_id"), ("", ""))
    code = _key(code)
    for rule in rules:
        if (
            _key(rule.get("branch")) in branches
            and code in {_key(c) for c in rule.get("hour_codes", [])}
            and int(rule.get("begin", -1)) == int(shift.get("start_minutes", -2))
        ):
            return int(rule["alarm"])
    return None


def days_off(leave: list[dict]) -> set[date]:
    """Days that are leave from start to end. Partial leave does not count: you do work then."""
    out: set[date] = set()
    for row in leave:
        if row.get("partial") or row.get("requested"):
            continue
        day = row["first_day"]
        while day <= row["last_day"]:
            out.add(day)
            day += timedelta(days=1)
    return out


def with_alarms(shifts: list[dict], codes: dict, rules: list[dict], free_days: set[date] = frozenset()) -> list[dict]:
    """Put the alarm text on the first shift of each day and nothing on the others.

    Without rules nothing changes: the notes stay as they were. A day that is leave from
    start to end gets no alarm. A day with two shifts gets one, on the earliest.
    """
    if not rules:
        return list(shifts)
    earliest: dict[date, dict] = {}
    for shift in shifts:
        day = shift["date"]
        if day in free_days:
            continue
        current = earliest.get(day)
        if current is None or int(shift["start_minutes"]) < int(current["start_minutes"]):
            earliest[day] = shift
    out = []
    for shift in shifts:
        if earliest.get(shift["date"]) is shift:
            time_ = alarm_time(shift, codes, rules)
            out.append(dict(shift, alarm=UNKNOWN if time_ is None else minutes_to_clock(time_)))
        else:
            out.append(shift)
    return out
