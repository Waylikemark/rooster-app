"""Alarm rules: which alarm time belongs to which shift.

A rule says: a shift at this branch, with one of these hour codes and this start time,
gets an alarm at this time. When no rule fits, the note says "onbekend" (unknown) and
the user picks a time. The app only writes a line in the note of the event ("Wekker:
08:10"). Setting the alarm itself is done by the iPhone, with a shortcut in the
Shortcuts app.

The rules are plain settings without personal data. There are no default rules: every
employer and every branch is different.
"""
from __future__ import annotations

import re
from datetime import date

UNKNOWN = "onbekend"
_CLOCK = re.compile(r"^\s*(\d{1,2})[:.]?(\d{2})\s*$")


def clock_to_minutes(text) -> int | None:
    """"9:45", "09:45", "9.45" and "0945" become 585. Anything that is not a clock time
    gives None.
    """
    found = _CLOCK.match(str(text or ""))
    if not found:
        return None
    hour, minute = int(found.group(1)), int(found.group(2))
    if hour > 23 or minute > 59:
        return None
    return hour * 60 + minute


def minutes_to_clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _key(text) -> str:
    return " ".join(str(text or "").split()).casefold()


def rules_from_form(branches, hour_codes_per_row, start_times, alarm_times, removed=()) -> tuple[list[dict], str]:
    """Rules from the rows of the form. Returns (rules, error message).

    `hour_codes_per_row` holds the ticked hour codes for each row. A completely empty
    row, or a row marked for removal, is skipped. A half-filled row, a time that is not
    a time, an alarm at or after the start of the shift, and a duplicate rule (same
    branch and start time with an hour code that another rule already has) are errors.
    On an error nothing is saved.
    """
    rules: list[dict] = []
    seen: set[tuple[str, str, int]] = set()
    deleted = set(map(str, removed))
    rows = list(zip(branches, hour_codes_per_row, start_times, alarm_times))
    for number, (branch, codes, begin, alarm) in enumerate(rows):
        if str(number) in deleted:
            continue
        branch = " ".join(str(branch or "").split())
        codes = list(dict.fromkeys(" ".join(str(c).split()) for c in codes if str(c).strip()))
        begin, alarm = str(begin or "").strip(), str(alarm or "").strip()
        if not (branch or codes or begin or alarm):
            continue
        if not (branch and codes and begin and alarm):
            return [], f"Rij {number + 1} is half ingevuld. Vul filiaal, minstens één uurcode, begintijd en wekker in, of laat de hele rij leeg."
        begin_min, alarm_min = clock_to_minutes(begin), clock_to_minutes(alarm)
        if begin_min is None or alarm_min is None:
            return [], f"Rij {number + 1}: vul de tijden in als uu:mm, bijvoorbeeld 09:45."
        if alarm_min >= begin_min:
            return [], f"Rij {number + 1}: de wekker moet vóór het begin van de dienst gaan."
        for code in codes:
            key = (_key(branch), _key(code), begin_min)
            if key in seen:
                return [], f"Rij {number + 1}: uurcode {code} staat al in een andere regel met hetzelfde filiaal en dezelfde begintijd."
            seen.add(key)
        rules.append({"branch": branch, "hour_codes": codes, "begin": begin_min, "alarm": alarm_min})
    return rules, ""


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
