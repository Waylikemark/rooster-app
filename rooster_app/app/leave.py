"""Leave on the screen: what MyManus says, without calculations of our own.

MyManus gives the balance per account, with the date it applies to, the leave year and
whether it is in hours or days. The app shows that and adds or subtracts nothing. A line
of leave only gets hours when MyManus puts them on that line; otherwise there is no
number.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

# (label, key in the balance block)
ROWS = (
    ("Meegenomen", "start"),
    ("Opbouw", "entitlement"),
    ("Opgenomen", "used"),
    ("Correcties", "corrections"),
    ("Vervalt", "expiry"),
    ("Saldo", "end"),
)


def week_key(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-{week:02d}"


def weeks_needed(leaves: list[dict], from_: date, today: date) -> list[tuple[int, int]]:
    """The past ISO weeks that contain leave, newest first.

    Only weeks that are completely over: a week that is still running can change. Past
    weeks do not change any more, so they only have to be fetched once.
    """
    weeks: set[tuple[int, int]] = set()
    for leave in leaves:
        day = max(leave["first_day"], from_)
        while day <= leave["last_day"] and day < today:
            year, week, weekday = day.isocalendar()
            if day + timedelta(days=7 - weekday) < today:
                weeks.add((year, week))
            day += timedelta(days=1)
    return sorted(weeks, reverse=True)


def _date(text) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def _cell(block: dict | None, key: str) -> dict | None:
    value = (block or {}).get(key)
    if not isinstance(value, dict):
        return None
    minutes, days = value.get("minutes"), value.get("days")
    if minutes is None and days is None:
        return None
    return {
        "hours": None if minutes is None else Decimal(str(minutes)) / Decimal(60),
        "days": None if days is None else Decimal(str(days)),
    }


def _zero(cell: dict | None) -> bool:
    if cell is None:
        return True
    return all(not (value or 0) for value in cell.values())


def _rows(current: dict | None, finish: dict | None) -> list[dict]:
    out = []
    for label, key in ROWS:
        now, soon = _cell(current, key), _cell(finish, key)
        if key != "end" and _zero(now) and _zero(soon):
            continue
        same = now is not None and now == soon
        out.append({"label": label, "key": key, "now": now, "finish": soon, "same": same})
    return out


def _hours_from_schedule(leave: dict, days: dict, done: set, first_day: date | None = None, last_day: date | None = None) -> tuple[int | None, list[dict]]:
    """The hours of a line of leave from the schedule, and per day.

    A day of leave is in the schedule with the hours you should have worked that day;
    those hours are taken from the balance. When not all weeks of the line are in yet,
    or a day is only partly leave, we return no total: no number is better than a wrong
    one.
    """
    total, per_day, full = 0, [], True
    day = max(leave["first_day"], first_day) if first_day else leave["first_day"]
    finish = min(leave["last_day"], last_day) if last_day else leave["last_day"]
    while day <= finish:
        if week_key(day) not in done:
            return None, []
        if day.isoformat() in days:
            minutes = days[day.isoformat()]
            if minutes is None:
                full = False
            else:
                total += minutes
                if minutes:
                    per_day.append({"date": day, "hours": Decimal(str(minutes)) / Decimal(60)})
        day += timedelta(days=1)
    return (total if full else None), per_day


def _line(leave: dict, days: dict | None = None, done: set | None = None, first_day: date | None = None, last_day: date | None = None) -> dict:
    minutes = leave.get("duration_minutes")
    per_day: list[dict] = []
    if minutes in (None, "") and days is not None:
        minutes, per_day = _hours_from_schedule(leave, days, done or set(), first_day, last_day)
    return {
        "title": leave.get("title") or "Verlof",
        "first_day": max(leave["first_day"], first_day) if first_day else leave["first_day"],
        "last_day": min(leave["last_day"], last_day) if last_day else leave["last_day"],
        "kind": leave.get("kind") or "",
        "requested": bool(leave.get("requested")),
        "hours": None if minutes in (None, "") else Decimal(str(minutes)) / Decimal(60),
        "days": per_day,
    }


def _per_period(earlier: list[dict], periods: list[dict], year_start: date, year_end: date, boundary: date, days=None, done=None):
    """The leave taken per salary period of MyManus.

    The hours per period are in the summary of MyManus (vacationUsed), so they are real
    hours and not an estimate. A line of leave that spans two periods is listed in both.
    Only periods that are closed count: a running period has no final hours yet.
    """
    groups = []
    used: set[int] = set()
    for period in sorted(periods, key=lambda p: p["first_day"] or date.min, reverse=True):
        first_day, last_day = period.get("first_day"), period.get("last_day")
        if not first_day or not last_day or last_day > boundary or last_day < year_start or first_day > year_end:
            continue
        lines = [
            (index, v) for index, v in enumerate(earlier) if v["first_day"] <= last_day and v["last_day"] >= first_day
        ]
        minutes = period.get("leave_minutes") or 0
        if not lines and not minutes:
            continue
        used.update(index for index, _ in lines)
        hour_lines = [_line(v, days, done, first_day, last_day)["hours"] for _, v in lines]
        difference = None
        if hour_lines and all(u is not None for u in hour_lines):
            difference = sum(hour_lines, Decimal(0)) - Decimal(str(minutes)) / Decimal(60)
            if abs(difference) < Decimal("0.01"):
                difference = None
        groups.append({
            "difference": difference,
            "name": period.get("name") or "",
            "first_day": first_day,
            "last_day": last_day,
            "hours": Decimal(str(minutes)) / Decimal(60),
            "lines": [
                _line(v, days, done, first_day, last_day)
                for _, v in sorted(lines, key=lambda r: r[1]["first_day"], reverse=True)
            ],
        })
    without = [_line(v, days, done) for index, v in enumerate(earlier) if index not in used]
    return groups, without


def view(balance: dict | None, leaves: list[dict], today: date, periods: list[dict] | None = None, leave_days: dict | None = None) -> dict | None:
    """None when MyManus gives no balance: the screen then explains why."""
    if not balance:
        return None
    poll = _date(balance.get("reference_date"))
    year_start = _date(balance.get("year_start")) or date(today.year, 1, 1)
    year_end = _date(balance.get("year_end")) or date(today.year, 12, 31)
    boundary = poll or today
    in_days = bool(balance.get("in_days"))

    current, finish = balance.get("current"), balance.get("finish")
    accounts = [
        {"name": account.get("name") or "", "rows": _rows(account.get("current"), account.get("finish"))}
        for account in (balance.get("accounts") or [])
    ]

    inside = [v for v in leaves if v["last_day"] >= year_start and v["first_day"] <= year_end]
    earlier = sorted((v for v in inside if v["last_day"] <= boundary), key=lambda v: v["first_day"], reverse=True)
    later = sorted((v for v in inside if v["last_day"] > boundary), key=lambda v: v["first_day"])
    days = (leave_days or {}).get("days") or {}
    done = set((leave_days or {}).get("done") or [])
    groups, without = _per_period(earlier, periods or [], year_start, year_end, boundary, days, done)
    return {
        "in_days": in_days,
        "unit": "days" if in_days else "hour",
        "reference_date": poll,
        "boundary": boundary,
        "year_start": year_start,
        "year_end": year_end,
        "not_calculated": bool(balance.get("not_calculated")),
        "now": _cell(current, "end"),
        "finish": _cell(finish, "end"),
        "rows": _rows(current, finish),
        "accounts": accounts if len(accounts) > 1 else [],
        "earlier": [_line(v, days, done) for v in earlier],
        "groups": groups,
        "without_period": without,
        "taken": _cell(current, "used"),
        "later": [_line(v, days, done) for v in later],
    }
