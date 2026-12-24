"""Dates the way MyManus sends them, and the weeks we fetch for them.

The schedule answers with day numbers instead of calendar dates. 46303 is 10 October
2026; that was checked against the weekdays in the schedule and against the ISO times
next to the same leave. The Excel epoch of 30 December 1899, which is the usual
explanation, is two days earlier and would put 46303 on 8 October. That is why we count
from 1 January 1900.
"""
from __future__ import annotations

from datetime import date, timedelta

# 1 January 1900 + the serial. See the explanation above.
EPOCH = date(1900, 1, 1)


def excel_to_date(serial) -> date | None:
    """A MyManus day number as a date. Unusable input becomes None."""
    if serial is None or serial == "":
        return None
    try:
        days = int(serial)
    except (TypeError, ValueError):
        return None
    # Negative numbers and the Lotus ghost day 60 do not occur here; everything we fetch
    # is far beyond 1900.
    if days < 0 or days > 200000:
        return None
    return EPOCH + timedelta(days=days)


def date_to_excel(day: date) -> int:
    """The reverse of excel_to_date, for the upcoming call."""
    return (day - EPOCH).days


def parse_month(key: str) -> tuple[int, int] | None:
    try:
        year_text, month_text = key.split("-", 1)
        year, month = int(year_text), int(month_text)
    except (ValueError, AttributeError):
        return None
    if month < 1 or month > 12:
        return None
    return year, month


def shift_month(year: int, month: int, step: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + step
    return index // 12, index % 12 + 1


def minutes_to_clock(minutes: int) -> str:
    """Minutes since midnight, as the schedule gives them, as 09:00."""
    minutes = int(minutes) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def iso_week_days(year: int, week: int) -> tuple[date, date]:
    """Monday and Sunday of an ISO week.

    The week year is not the calendar year. 1 January 2021 falls in week 53 of 2020; the
    API expects the week year, otherwise you get another week back.
    """
    monday = date.fromisocalendar(year, week, 1)
    return monday, monday + timedelta(days=6)


def weeks_in_range(first_day: date, last_day: date) -> list[tuple[int, int]]:
    """The ISO (year, week) pairs that touch the range, ascending and without
    duplicates.
    """
    if last_day < first_day:
        return []
    seen: list[tuple[int, int]] = []
    day = first_day
    while day <= last_day:
        iso = day.isocalendar()
        key = (iso.year, iso.week)
        if not seen or seen[-1] != key:
            seen.append(key)
        day += timedelta(days=1)
    return seen


def range_around(today: date, months_back: int = 2, weeks_ahead: int = 5) -> tuple[date, date]:
    """The past we want to keep, and the schedule that is already published.

    Two months back is plenty to still see a period that was just closed; five weeks
    ahead covers what MyManus usually has.
    """
    year, month = shift_month(today.year, today.month, -months_back)
    first_day = date(year, month, 1)
    last_day = today + timedelta(weeks=weeks_ahead)
    return first_day, last_day
