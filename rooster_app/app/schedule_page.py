"""Wat het tabblad Rooster nodig heeft: kalender, week en dag.

Staat los van main.py. Alles hier is gegevens klaarzetten; het sjabloon
rooster.html tekent het.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta

import storage
from dates import WEEKDAYS, month_name, parse_month
from overview import shift_card, month_weeks

VIEWS = {"month", "week", "day"}


class InvalidRequest(ValueError):
    """Een adres met een onbekende weergave of een ongeldige datum."""


def without_leave(shifts: list[dict], leave: list[dict]) -> list[dict]:
    """Haal goedgekeurd verlof van de diensten af. Alleen voor het tabblad Rooster."""
    out = []
    for shift in shifts:
        date_ = shift["date"]
        start, end = shift["start_minutes"], shift["end_minutes"]
        if end < start:
            end += 24 * 60
        pieces = [(start, end)]
        for v in leave:
            if v.get("requested") or not v["first_day"] <= date_ <= v["last_day"]:
                continue
            gone_from, gone_to = 0, 48 * 60  # hele dag
            if v.get("partial"):
                if date_ == v["first_day"]:
                    gone_from = v["from_minutes"]
                if date_ == v["last_day"]:
                    gone_to = v["to_minutes"]
            pieces = [
                (a, b)
                for s, e in pieces
                for a, b in ((s, min(e, gone_from)), (max(s, gone_to), e))
                if b > a
            ]
        if pieces == [(start, end)]:
            out.append(shift)
            continue
        for a, b in pieces:
            break_ = sum(
                max(0, min(b, break_end) - max(a, break_start)) for break_start, break_end in shift.get("breaks") or []
            )
            if b - a <= break_:
                continue
            out.append({
                **shift,
                "start_minutes": a % (24 * 60),
                "end_minutes": b % (24 * 60),
                "break_minutes": break_,
                "total_minutes": b - a - break_,
            })
    return out


def choose_period(args, day: date) -> tuple[str, date, int, int]:
    """Weergave, het ankerpunt en de maand waar het overzicht over gaat."""
    chosen = parse_month(args.get("month") or "")
    view = args.get("view", "month")
    if view not in VIEWS:
        raise InvalidRequest("Onbekende kalenderweergave.")
    date_text = args.get("date")
    if date_text:
        try:
            anchor = date.fromisoformat(date_text)
        except ValueError:
            raise InvalidRequest("Ongeldige datum.") from None
        if not 2 <= anchor.year <= 9998:
            raise InvalidRequest("Datum buiten het bereik van de kalender.")
        if view != "month" or chosen is None:
            chosen = (anchor.year, anchor.month)
        elif chosen != (anchor.year, anchor.month):
            anchor = date(*chosen, 1)
    else:
        anchor = day if not chosen or chosen == (day.year, day.month) else date(*chosen, 1)
    year, month = chosen or (day.year, day.month)
    return view, anchor, year, month


def _week_title(begin: date, end: date) -> str:
    if (begin.year, begin.month) == (end.year, end.month):
        return f"{begin.day} – {end.day} {month_name(end.year, end.month)}"
    if begin.year == end.year:
        return f"{begin.day} {month_name(begin.year, begin.month).split()[0]} – {end.day} {month_name(end.year, end.month)}"
    return f"{begin.day} {month_name(begin.year, begin.month)} – {end.day} {month_name(end.year, end.month)}"


def _grid_weeks(year, month, day, cards, leave, holidays, mark, deviating_ids) -> list[list[dict]]:
    return [
        [
            {
                "number": d.day if d.month == month else 0,
                "today": d == day,
                "shifts": [x for x in cards if x["date"] == d],
                "holiday": d in holidays,
                "leave": [v for v in leave if v["first_day"] <= d <= v["last_day"]],
                "deviating": mark and any(
                    x["date"] == d and x.get("hour_code_id") in deviating_ids for x in cards
                ),
            }
            for d in week
        ]
        for week in calendar.Calendar().monthdatescalendar(year, month)
    ]


def _days(begin, count, day, shifts, leave, holidays) -> list[dict]:
    cards = [shift_card(d, day) for d in sorted(shifts, key=lambda d: (d["date"], d["start_minutes"]))]
    out = []
    for i in range(count):
        date_ = begin + timedelta(days=i)
        out.append({
            "date": date_,
            "weekday": WEEKDAYS[date_.weekday()],
            "today": date_ == day,
            "shifts": [d for d in cards if d["date"] == date_],
            "holiday": date_ in holidays,
            "leave": [v for v in leave if v["first_day"] <= date_ <= v["last_day"]],
        })
    return out


def build_context(args, day: date, moment: datetime, last_sync: str) -> dict:
    """Alles wat rooster.html nodig heeft. Gooit OngeldigeAanvraag bij een fout adres."""
    view, anchor, year, month = choose_period(args, day)
    leave = storage.all_leave()
    visible = storage.visible_shifts(storage.all_shifts())
    shifts = without_leave(visible, leave)
    mark = storage.mark_hour_codes()
    deviating_ids = storage.deviating_hour_codes()
    holidays = storage.all_holidays()
    names = {c["id"]: f"{c['code']} {c['name']}".strip() for c in storage.read_hour_codes()}
    overview = month_weeks(year, month, shifts, moment.date())
    weeks = _grid_weeks(year, month, day, overview["shifts"], leave, holidays, mark, deviating_ids)
    days = []
    title, previous, next_ = overview["title"], overview["previous"], overview["next"]
    if view != "month":
        begin = anchor - timedelta(days=anchor.weekday()) if view == "week" else anchor
        count = 7 if view == "week" else 1
        end = begin + timedelta(days=count - 1)
        previous = (anchor - timedelta(days=count)).isoformat()
        next_ = (anchor + timedelta(days=count)).isoformat()
        if view == "week":
            title = _week_title(begin, end)
        else:
            title = f"{WEEKDAYS[anchor.weekday()]} {anchor.day} {month_name(anchor.year, anchor.month)}"
        days = _days(begin, count, day, shifts, leave, holidays)
    _name, _password, source = storage.credentials()
    return {
        "o": overview,
        "weeks": weeks,
        "days": days,
        "view": view,
        "anchor": anchor,
        "title": title,
        "previous": previous,
        "next": next_,
        "now_date": day,
        "mark": mark,
        "deviating_ids": deviating_ids,
        "holidays": holidays,
        "hour_code_names": names,
        "own_branch": (storage.meta_get("store") or "").strip().lower(),
        "source": source,
        "last_sync": last_sync,
        "last_error": storage.meta_get("last_error") or "",
    }
