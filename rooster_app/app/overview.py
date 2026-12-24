"""Wat de kalender van het tabblad Rooster nodig heeft: diensten per maand.

Hier staan alleen de dienstkaarten en de maandkalender; de uren en het saldo
komen van MyManus (tabblad Plus/min).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from dates import month_name, minutes_to_clock, shift_month, WEEKDAYS


def _minutes_to_hours(minutes) -> Decimal:
    return (Decimal(str(minutes)) / Decimal(60)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def shift_card(shift: dict, today: date) -> dict:
    return {
        "date": shift["date"],
        "weekday": WEEKDAYS[shift["date"].weekday()],
        "start": minutes_to_clock(shift["start_minutes"]),
        "end": minutes_to_clock(shift["end_minutes"]),
        "store": shift.get("store") or "",
        "department": shift.get("department") or "",
        "break": int(shift.get("break_minutes") or 0),
        "hours": _minutes_to_hours(shift.get("total_minutes") or 0),
        "today": shift["date"] == today,
        "hour_code_id": shift.get("hour_code_id"),
        "present": shift.get("present"),
    }


def month_weeks(year: int, month: int, shifts: list[dict], today: date) -> dict:
    """Titel, buurmaanden en de dienstkaarten van één kalendermaand."""
    previous = shift_month(year, month, -1)
    next_ = shift_month(year, month, 1)
    return {
        "year": year,
        "month": month,
        "title": month_name(year, month),
        "previous": f"{previous[0]:04d}-{previous[1]:02d}",
        "next": f"{next_[0]:04d}-{next_[1]:02d}",
        "shifts": [shift_card(d, today) for d in from_month(shifts, year, month)],
    }


def from_month(shifts, year, month):
    return sorted(
        (d for d in shifts if d["date"].year == year and d["date"].month == month),
        key=lambda d: (d["date"], d["start_minutes"]),
    )
