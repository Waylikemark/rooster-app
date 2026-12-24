"""Numbers, dates and times the way they appear on the screen."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from i18n import language, names, t, tn


def hours(value, sign: bool = False) -> str:
    """Hours (a decimal number) as hh:mm, the way MyManus shows them."""
    if value is None:
        return "–"
    minutes = int((Decimal(str(value)) * 60).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    text = f"{abs(minutes) // 60}:{abs(minutes) % 60:02d}"
    if minutes < 0:
        return "−" + text
    return "+" + text if sign and minutes > 0 else text


def number(value) -> str:
    """Remove needless decimals but keep the zeros of the whole number.

    50 must not become 5: rstrip on the whole text also eats the zero of 50.
    """
    text = format(Decimal(value), "f")
    if "." in text:
        whole, fraction = text.split(".", 1)
        fraction = fraction.rstrip("0")
        text = f"{whole}.{fraction}" if fraction else whole
    return text.replace(".", ",") if language() == "nl" else text


def days(value) -> str:
    """11,4 dagen"""
    return t("days.one" if Decimal(value) == 1 else "days.other", count=number(value))


def month(day: date) -> str:
    return names("months")[day.month - 1]


def month_short(day: date) -> str:
    return names("months_short")[day.month - 1]


def weekday(day: date) -> str:
    return names("weekdays")[day.weekday()]


def weekday_short(day: date) -> str:
    return names("weekdays_short")[day.weekday()]


def day_month(day: date) -> str:
    """28 december"""
    return f"{day.day} {month(day)}"


def day_short(day: date) -> str:
    """28 dec"""
    return f"{day.day} {month_short(day)}"


def day_long(day: date) -> str:
    """Maandag 28 december"""
    text = f"{weekday(day)} {day_month(day)}"
    return text[:1].upper() + text[1:]


def day_range(first: date, last: date) -> str:
    """14 – 17 dec, or 28 dec – 3 jan"""
    if first == last:
        return day_short(first)
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day} – {day_short(last)}"
    return f"{day_short(first)} – {day_short(last)}"


def moment(iso: str | None, now: datetime) -> str:
    """When something happened or will happen: 'om 09:05', 'gisteren om 09:05', '22 dec om 09:05'."""
    then = parse(iso, now)
    if then is None:
        return t("time.never")
    clock = then.strftime("%H:%M")
    distance = (then.date() - now.date()).days
    if distance == 0:
        return t("time.at", time=clock)
    if distance == -1:
        return t("time.yesterday", time=clock)
    if distance == 1:
        return t("time.tomorrow", time=clock)
    return t("time.on", day=day_short(then.date()), time=clock)


def parse(iso: str | None, now: datetime) -> datetime | None:
    if not iso:
        return None
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return then.replace(tzinfo=now.tzinfo) if then.tzinfo is None else then.astimezone(now.tzinfo)


def distance(delta: timedelta) -> str:
    """The rough length of a period: '45 min' or '6 uur'."""
    minutes = max(0, int(delta.total_seconds() // 60))
    if minutes < 60:
        return t("time.minutes", count=minutes)
    return tn("time.hours", minutes // 60)


def report_text(report: dict) -> str:
    """What a calendar update did: '31 afspraken, 2 nieuw en 1 gewijzigd'."""
    changes = [
        t(f"report.{key}", count=report[key]) for key in ("created", "updated", "deleted") if report.get(key)
    ]
    return ", ".join([tn("report.events", report.get("wanted", 0)), *changes])
