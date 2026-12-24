"""Dates the way MyManus sends them, and the weeks we fetch for them.

The schedule answers with day numbers instead of calendar dates. 46303 is 10 October
2026; that was checked against the weekdays in the schedule and against the ISO times
next to the same leave. The Excel epoch of 30 December 1899, which is the usual
explanation, is two days earlier and would put 46303 on 8 October. That is why we count
from 1 January 1900.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

# 1 January 1900 + the serial. See the explanation above.
EPOCH = date(1900, 1, 1)

MONTH_NAMES = [
    "",
    "januari",
    "februari",
    "maart",
    "april",
    "mei",
    "juni",
    "juli",
    "augustus",
    "september",
    "oktober",
    "november",
    "december",
]

WEEKDAYS = [
    "maandag",
    "dinsdag",
    "woensdag",
    "donderdag",
    "vrijdag",
    "zaterdag",
    "zondag",
]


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


def month_name(year: int, month: int) -> str:
    return f"{MONTH_NAMES[month]} {year}"


def month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def parse_month(key: str) -> tuple[int, int] | None:
    try:
        year_text, month_text = key.split("-", 1)
        year, month = int(year_text), int(month_text)
    except (ValueError, AttributeError):
        return None
    if month < 1 or month > 12:
        return None
    return year, month


def days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def shift_month(year: int, month: int, step: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + step
    return index // 12, index % 12 + 1


def minutes_to_clock(minutes: int) -> str:
    """Minutes since midnight, as the schedule gives them, as 09:00."""
    minutes = int(minutes) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def clock_to_minutes(text: str) -> int | None:
    try:
        hour, minute = text.strip().split(":")
        total = int(hour) * 60 + int(minute)
    except (ValueError, AttributeError):
        return None
    if total < 0 or total > 24 * 60:
        return None
    return total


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


def easter(year: int) -> date:
    """Easter Sunday, Gregorian.

    The anonymous computus. Ascension Day and Pentecost depend on it, and those dates
    are not a fixed list in the collective agreement.
    """
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def holidays(year: int) -> set[date]:
    """Holidays from the Dutch DIY retail agreement, article 2.10.

    King's Day moves to 26 April when 27 April is a Sunday. Liberation Day only counts
    in a jubilee year, once every five years.
    """
    first_easter = easter(year)
    days = {
        date(year, 1, 1),
        first_easter,
        first_easter + timedelta(days=1),
        first_easter + timedelta(days=39),
        first_easter + timedelta(days=49),
        first_easter + timedelta(days=50),
        date(year, 12, 25),
        date(year, 12, 26),
    }
    kings_day = date(year, 4, 27)
    if kings_day.weekday() == 6:
        kings_day = date(year, 4, 26)
    days.add(kings_day)
    if year % 5 == 0:
        days.add(date(year, 5, 5))
    return days
