"""What the schedule page shows: the month, the week and everything about one day.

Separate from main.py. Everything here prepares data; the template schedule.html draws
it. Hours and balances are not here: those come from MyManus, on the other pages.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta

import alarm
import formats
import storage
from dates import minutes_to_clock, parse_month, shift_month
from i18n import t
from ics import END_OF_DAY

DAY = 24 * 60
UPCOMING = 8  # shifts in the list under the calendar


class InvalidRequest(ValueError):
    """An address with an unknown view or an invalid date."""


# --- Shifts --------------------------------------------------------------------

def without_leave(shifts: list[dict], leave: list[dict]) -> list[dict]:
    """Take approved leave off the shifts. Only for the schedule page."""
    out = []
    for shift in shifts:
        date_ = shift["date"]
        start, end = shift["start_minutes"], shift["end_minutes"]
        if end < start:
            end += DAY
        pieces = [(start, end)]
        for v in leave:
            if v.get("requested") or not v["first_day"] <= date_ <= v["last_day"]:
                continue
            gone_from, gone_to = 0, 2 * DAY  # whole day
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
                "start_minutes": a % DAY,
                "end_minutes": b % DAY,
                "break_minutes": break_,
                "total_minutes": b - a - break_,
            })
    return out


def partial_text(leave: dict, date_: date) -> str:
    """'Vrij vanaf 12:00', for the first or last day of leave that is not a whole day."""
    start = leave["from_minutes"] if date_ == leave["first_day"] else 0
    end = leave["to_minutes"] if date_ == leave["last_day"] else END_OF_DAY
    if start and end not in (None, END_OF_DAY):
        return t("schedule.off_between", start=minutes_to_clock(start), end=minutes_to_clock(end))
    if start:
        return t("schedule.off_from", time=minutes_to_clock(start))
    if end not in (None, END_OF_DAY):
        return t("schedule.off_until", time=minutes_to_clock(end))
    return t("schedule.leave")


class Schedule:
    """The shifts, leave and holidays, ready for the screen."""

    def __init__(self, moment: datetime, with_colleagues: bool = False):
        self.colleagues = storage.all_colleagues() if with_colleagues else {}
        # MyManus only sends a code. Without a name of the user it is shown as it is.
        self.functions = storage.function_names() if with_colleagues else {}
        self.moment = moment
        self.today = moment.date()
        self.leave = storage.all_leave()
        self.holidays = storage.all_holidays()
        self.mark = storage.mark_hour_codes()
        self.deviating = storage.deviating_hour_codes()
        self.codes = {c["id"]: (c["code"], c["name"]) for c in storage.read_hour_codes()}
        self.own_branch = (storage.meta_get("store") or "").strip().casefold()
        visible = storage.visible_shifts(storage.all_shifts())
        rules = storage.read_alarm_rules()
        # On the shifts as they are in the calendars, so that the screen shows the same
        # alarm as the iPhone gets.
        self.alarms = {
            shift["date"]: shift["alarm"]
            for shift in alarm.with_alarms(visible, self.codes, rules, alarm.days_off(self.leave))
            if shift.get("alarm")
        }
        self.by_day: dict[date, list[dict]] = {}
        for shift in sorted(without_leave(visible, self.leave), key=lambda d: (d["date"], d["start_minutes"])):
            self.by_day.setdefault(shift["date"], []).append(self._card(shift))

    def _card(self, shift: dict) -> dict:
        store = (shift.get("store") or "").strip()
        department = (shift.get("department") or "").strip()
        # "Afdeling" is what MyManus says when there is no real department.
        if department.rstrip(": ").casefold() in ("afdeling", store.casefold()):
            department = ""
        code = " ".join(self.codes.get(shift.get("hour_code_id"), ())).strip()
        start, end = shift["start_minutes"], shift["end_minutes"]
        return {
            "date": shift["date"],
            "start": minutes_to_clock(start),
            "end": minutes_to_clock(end),
            "from": start,
            "to": end if end > start else end + DAY,
            "store": store,
            "store_code": str(shift.get("store_code") or "").strip(),
            "department": department,
            "break": int(shift.get("break_minutes") or 0),
            "hours": (shift.get("total_minutes") or 0) / 60,
            "code": code,
            "own": not self.own_branch or not store or store.casefold() == self.own_branch,
            "marked": self.mark and shift.get("hour_code_id") in self.deviating,
        }

    def day(self, date_: date) -> dict:
        """Everything about one day. `kind` is what the calendar draws."""
        shifts = self.by_day.get(date_, [])
        leave = [v for v in self.leave if v["first_day"] <= date_ <= v["last_day"]]
        approved = [v for v in leave if not v.get("requested")]
        holiday = date_ in self.holidays
        if shifts:
            kind = "shift"
        elif holiday:
            kind = "holiday"
        elif leave:
            kind = "leave" if approved else "requested"
        else:
            kind = ""
        if not leave:
            leave_text = ""
        elif not approved:
            leave_text = t("schedule.requested")
        else:
            leave_text = partial_text(approved[0], date_) if all(v.get("partial") for v in approved) else t("schedule.leave")
        found = self.alarms.get(date_) if date_ >= self.today else None
        return {
            "date": date_,
            "today": date_ == self.today,
            "past": date_ < self.today,
            "kind": kind,
            "shifts": shifts,
            "own": all(card["own"] for card in shifts),
            "marked": any(card["marked"] for card in shifts),
            "holiday": holiday,
            "partial": bool(shifts and approved),
            "leave": leave_text,
            "colleagues": [
                {
                    "name": one["name"], "person": one["person"], "photo": one["photo"],
                    "function": self.functions.get(one["function"], one["function"]),
                    "start": minutes_to_clock(one["start_minutes"]), "end": minutes_to_clock(one["end_minutes"]),
                }
                for one in self.colleagues.get(date_, [])
            ] if shifts else [],
            "alarm": t("shift.alarm_choose") if found == alarm.UNKNOWN else found,
        }

    def shifts_from(self, first: date, last: date | None = None) -> list[dict]:
        """The days with a shift in this period."""
        return [
            self.day(date_) for date_ in sorted(self.by_day) if date_ >= first and (last is None or date_ <= last)
        ]

    def next_shift(self) -> dict | None:
        """The shift that is going on or comes next, with how long that takes."""
        coming = []
        for date_ in sorted(self.by_day):
            midnight = datetime.combine(date_, time(), self.moment.tzinfo)
            for card in self.by_day[date_]:
                start, end = (midnight + timedelta(minutes=card[key]) for key in ("from", "to"))
                if end > self.moment:
                    coming.append((start, end, card))
            if len(coming) > 1:
                break
        if not coming:
            return None
        start, end, card = coming[0]
        days = (card["date"] - self.today).days
        if start <= self.moment:
            distance = t("next.left", time=formats.distance(end - self.moment))
        elif days <= 0:
            distance = t("next.in", time=formats.distance(start - self.moment))
        elif days == 1:
            distance = t("next.tomorrow")
        else:
            distance = t("next.days", count=days)
        after = ""
        if len(coming) > 1:
            later = coming[1][2]
            near = 0 < (later["date"] - card["date"]).days < 7
            day = formats.weekday(later["date"]) if near else formats.day_short(later["date"])
            after = t("next.after", day="" if later["date"] == card["date"] else day, time=later["start"])
            after = " ".join(after.split())
        return {"card": card, "today": days <= 0, "distance": distance, "after": after}


# --- Month and week ----------------------------------------------------------------

def choose_period(args, day: date) -> tuple[str, date]:
    """The view and the day it is about."""
    view = args.get("view", "month")
    if view not in ("month", "week"):
        raise InvalidRequest("unknown view")
    if args.get("date"):
        try:
            anchor = date.fromisoformat(args["date"])
        except ValueError:
            raise InvalidRequest("invalid date") from None
    else:
        chosen = parse_month(args.get("month") or "")
        if chosen is None or chosen == (day.year, day.month):
            anchor = day
        elif not 2 <= chosen[0] <= 9998:
            raise InvalidRequest("date outside the calendar")
        else:
            anchor = date(*chosen, 1)
    if not 2 <= anchor.year <= 9998:
        raise InvalidRequest("date outside the calendar")
    return view, anchor


def month_weeks(schedule: Schedule, year: int, month: int) -> list[list[dict | None]]:
    """The weeks of the month. Days of another month are None.

    Leave of several days is drawn as one strip: `first` and `last` are its ends, also
    where the strip runs on into the next row.
    """
    weeks = []
    for dates in calendar.Calendar().monthdatescalendar(year, month):
        week = [schedule.day(date_) if date_.month == month else None for date_ in dates]
        for index, day in enumerate(week):
            if day is None or day["kind"] not in ("leave", "requested"):
                continue
            before = week[index - 1] if index else None
            after = week[index + 1] if index < 6 else None
            day["first"] = before is None or before["kind"] != day["kind"]
            day["last"] = after is None or after["kind"] != day["kind"]
        weeks.append(week)
    return weeks


def week_axis(days: list[dict]) -> dict:
    """The hours above the week, from two hours apart, wide enough for every shift."""
    cards = [card for day in days for card in day["shifts"]]
    first = min([8 * 60, *(card["from"] for card in cards)]) // 120 * 120
    last = -(-max([22 * 60, *(card["to"] for card in cards)]) // 120) * 120
    length = last - first
    for card in cards:
        card["left"] = round((card["from"] - first) / length * 100, 2)
        card["width"] = round((card["to"] - card["from"]) / length * 100, 2)
    return {"hours": [hour // 60 % 24 for hour in range(first, last + 1, 120)], "steps": length // 120}


def _legend(days: list[dict]) -> list[str]:
    """Only what is in this month."""
    found = []
    shifts = [day for day in days if day["shifts"]]
    if any(not card["own"] for day in shifts for card in day["shifts"]):
        found += ["own", "other"]
    if any(day["kind"] == "leave" for day in days):
        found.append("leave")
    if any(day["kind"] == "requested" for day in days):
        found.append("requested")
    if any(day["partial"] for day in shifts):
        found.append("partial")
    if any(day["marked"] for day in shifts):
        found.append("code")
    if any(day["holiday"] for day in shifts):
        found.append("holiday")
    return found


def range_text(today: date) -> str:
    """The period the app fetches: '1 oktober 2026 tot en met 28 januari 2027'."""
    first, last = storage.sync_range(today)
    return t(
        "fetch.range_dates",
        first=f"{formats.day_month(first)} {first.year}", last=f"{formats.day_month(last)} {last.year}",
    )


def build_context(args, moment: datetime, with_colleagues: bool = False) -> dict:
    """Everything schedule.html needs. Raises InvalidRequest for a wrong address."""
    today = moment.date()
    view, anchor = choose_period(args, today)
    schedule = Schedule(moment, with_colleagues)
    context = {"view": view, "anchor": anchor, "next_shift": schedule.next_shift()}
    if view == "month":
        first = anchor.replace(day=1)
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        weeks = month_weeks(schedule, first.year, first.month)
        days = [day for week in weeks for day in week if day]
        current = first <= today <= last
        before, after = shift_month(first.year, first.month, -1), shift_month(first.year, first.month, 1)
        context.update(
            title=formats.month(first).capitalize(), subtitle=str(first.year), weeks=weeks, legend=_legend(days),
            previous={"month": "%04d-%02d" % before}, next={"month": "%04d-%02d" % after},
            weekday_names=[formats.weekday_short(day["date"]) for week in weeks[1:2] for day in week],
        )
        if current:
            context.update(list_title=t("schedule.upcoming"), list_empty=t("schedule.no_upcoming"),
                           listing=schedule.shifts_from(today + timedelta(days=1))[:UPCOMING])
        else:
            context.update(list_title=t("schedule.in_month", month=formats.month(first)),
                           list_empty=t("schedule.no_shifts"), listing=schedule.shifts_from(first, last))
    else:
        first = anchor - timedelta(days=anchor.weekday())
        last = first + timedelta(days=6)
        days = [schedule.day(first + timedelta(days=i)) for i in range(7)]
        current = first <= today <= last
        context.update(
            title=t("schedule.week_number", number=first.isocalendar().week),
            subtitle=formats.day_range(first, last), days=days, axis=week_axis(days),
            previous={"view": "week", "date": (first - timedelta(days=7)).isoformat()},
            next={"view": "week", "date": (first + timedelta(days=7)).isoformat()},
            list_title=t("schedule.next_week"), list_empty=t("schedule.no_shifts"),
            listing=schedule.shifts_from(first + timedelta(days=7), first + timedelta(days=13)),
        )
    # One sheet per day that can be tapped.
    tappable = [*days, *context["listing"]]
    if context["next_shift"]:
        tappable.append(schedule.day(context["next_shift"]["card"]["date"]))
    sheets = {day["date"]: day for day in tappable if day["kind"]}
    fetched_from, fetched_to = storage.sync_range(today)
    _name, _password, source = storage.credentials()
    context.update(
        current=current,
        sheets=[sheets[date_] for date_ in sorted(sheets)],
        # The first time there is nothing to draw: ask for the login instead of showing an
        # empty calendar. A schedule from earlier stays visible.
        waiting_for_login=source == "none" and not schedule.by_day,
        login_missing=source == "none",
        account=storage.read_secret(),
        outside="" if last >= fetched_from and first <= fetched_to else range_text(today),
        last_error=storage.meta_get("last_error") or "",
        last_success=storage.meta_get("last_success"),
    )
    return context
