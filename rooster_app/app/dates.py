"""Datums zoals MyManus ze stuurt, en de weken die we daarvoor ophalen.

Het rooster antwoordt met dagnummers, geen kalenderdatums. 46303 is
10 oktober 2026 — dat is nagemeten aan de weekdagen in het rooster én aan de
ISO-tijden die naast hetzelfde verlof staan. Het Excel-nulpunt van
30 december 1899, dat je vaak als uitleg hoort, ligt twee dagen eerder en
zet 46303 op 8 oktober. Daarom rekenen we vanaf 1 januari 1900.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

# 1 januari 1900 + het serial. Zie de toelichting hierboven.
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
    """Een MyManus-dagnummer naar een datum. Onbruikbare invoer wordt None."""
    if serial is None or serial == "":
        return None
    try:
        days = int(serial)
    except (TypeError, ValueError):
        return None
    # Negatieve nummers en het Lotus-spookdagnummer 60 horen hier niet voor;
    # alles wat we ophalen ligt ver na 1900.
    if days < 0 or days > 200000:
        return None
    return EPOCH + timedelta(days=days)


def date_to_excel(day: date) -> int:
    """Omgekeerde van excel_naar_datum, voor de upcoming-aanroep."""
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
    """Minuten sinds middernacht, zoals het rooster ze geeft, naar 09:00."""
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
    """Maandag en zondag van een ISO-week.

    Het weekjaar is niet het kalenderjaar. 1 januari 2021 valt in week 53
    van 2020; de API verwacht dan het weekjaar, anders krijg je een andere
    week terug.
    """
    monday = date.fromisocalendar(year, week, 1)
    return monday, monday + timedelta(days=6)


def weeks_in_range(first_day: date, last_day: date) -> list[tuple[int, int]]:
    """ISO-(jaar, week) die het bereik raken, oplopend en zonder dubbelen."""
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
    """Verleden dat we willen bewaren, en het rooster dat al gepubliceerd is.

    Twee maanden terug is ruim genoeg om een net afgesloten periode nog te
    zien; vijf weken vooruit dekt het rooster dat MyManus meestal al heeft.
    """
    year, month = shift_month(today.year, today.month, -months_back)
    first_day = date(year, month, 1)
    last_day = today + timedelta(weeks=weeks_ahead)
    return first_day, last_day


def easter(year: int) -> date:
    """Eerste paasdag, Gregoriaans.

    De anonieme computus. Hemelvaart en Pinksteren hangen hieraan, en die
    data staan niet als vaste lijst in de cao.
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
    """Feestdagen uit de cao Doe-het-zelfbranche, artikel 2.10.

    Koningsdag schuift naar 26 april als 27 april een zondag is.
    Bevrijdingsdag telt alleen in een lustrumjaar, eens in de vijf jaar.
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
