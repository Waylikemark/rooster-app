"""The plus/minus balance on the screen: what MyManus says, without calculations of our
own.

For each period MyManus gives the opening and closing balance and the plus/minus of that
period. The closing balance of one period is the opening balance of the next, and the
balance carries on over the years. An employer that starts the year at zero shows that
in the balance itself; no setting is needed for it.

When the balance drops by more than the plus/minus of the period explains, hours were
taken or paid out. MyManus only gives the difference, and that is what we show. A
running period is a forecast from the schedule.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from i18n import t

# The names MyManus uses, for the screen. Unknown names stay as they are.
LABELS = {
    "report_period.balance_plus_minus": "balance.title",
    "compensation": "balance.compensation",
    "allowances": "balance.allowances",
}


def _normalized(name: str) -> str:
    return name.lower().replace(" ", "").replace("_", "").replace("-", "").replace("/", "")


def is_time_balance(name: str) -> bool:
    return any(piece in _normalized(name) for piece in ("plus", "minuur", "minuren", "tvt", "overuur", "overuren", "meeruren", "tijdvoortijd", "urensaldo"))


def is_leave(name: str) -> bool:
    text = name.lower()
    return any(piece in text for piece in ("verlof", "vakant", "vacation", "leave"))


def label(name: str) -> str:
    key = LABELS.get(name.lower())
    return t(key) if key else name


def choose_time_balance(names: list[str], chosen: str = "") -> str | None:
    """The balance that is the plus/minus balance: the user's choice, otherwise
    recognised by name.

    A single balance without a recognisable name counts too, except a leave balance.
    """
    if chosen and chosen in names:
        return chosen
    matching = [name for name in names if is_time_balance(name)]
    if matching:
        return matching[-1]
    if len(names) == 1 and not is_leave(names[0]):
        return names[0]
    return None


def balance_names(summaries: list[dict]) -> list[str]:
    """All balances that MyManus gives, except leave (that has its own page)."""
    seen: list[str] = []
    for s in summaries:
        for balance in s.get("balances") or []:
            name = balance.get("name")
            if name and name not in seen and not is_leave(name):
                seen.append(name)
    return seen


def _hours(minutes) -> Decimal | None:
    return None if minutes is None else Decimal(str(minutes)) / Decimal(60)


def _balance_of(s: dict, name: str | None) -> tuple[float | None, float | None]:
    for balance in s.get("balances") or []:
        if balance.get("name") == name:
            return balance.get("begin_minutes"), balance.get("end_minutes")
    # A row from before 1.15.0 only has the plus/minus balance, in separate columns.
    if not s.get("balances"):
        return s.get("manus_begin_minutes"), s.get("manus_end_minutes")
    return None, None


def _period(s: dict, name: str | None, today: date) -> dict:
    begin, end = _balance_of(s, name)
    winning = s.get("time_balance_minutes")
    other = None
    if begin is not None and end is not None and winning is not None:
        difference = end - begin - winning
        other = difference if abs(difference) >= 1 else None
    weeks = [
        {"week": w.get("week"), "hours": _hours(w.get("realized_minutes"))}
        for w in s.get("weeks") or []
    ]
    return {
        "name": s.get("name") or "",
        "first_day": s.get("first_day"),
        "last_day": s.get("last_day"),
        # Without a flag (from before 1.15.0) a period that has not ended yet counts as
        # a forecast.
        "closed": s["closed"] if s.get("closed") is not None else not (s.get("last_day") and s["last_day"] > today),
        "begin": _hours(begin),
        "end": _hours(end),
        "time_balance": _hours(winning),
        "other": _hours(other),
        "other_label": None if other is None else t("balance.taken" if other < 0 else "balance.correction"),
        "worked": _hours(s.get("realized_minutes")),
        "leave": _hours(s.get("leave_minutes")) or None,
        "weeks": weeks,
        "schedule_until_week": next((w["week"] for w in reversed(s.get("weeks") or []) if (w.get("realized_minutes") or 0) > 0), None),
    }


CHART_PERIODS = 13  # a year of periods of four weeks


def chart(history: list[dict], expected: dict | None) -> dict | None:
    """The closing balances as points of a line, in percent of the width and height.

    `history` is oldest first. The expected balance is the last point, drawn dashed.
    """
    periods = [p for p in history if p["last_day"]][-CHART_PERIODS:]
    if expected and expected["last_day"]:
        periods = [*periods, expected]
    if len(periods) < 3:
        return None
    values = [float(p["end"]) for p in periods]
    low, high = min(values), max(values)
    # A nearly flat line stays flat: less than eight hours of difference is not a mountain.
    if high - low < 8:
        low, high = (low + high) / 2 - 4, (low + high) / 2 + 4
    first, length = periods[0]["last_day"], (periods[-1]["last_day"] - periods[0]["last_day"]).days or 1

    def height(value: float) -> float:
        return round((value - low) / (high - low) * 100, 2)

    points, label_at = [], None
    for period, value in zip(periods, values):
        points.append({
            "x": round((period["last_day"] - first).days / length * 100, 2),
            "y": height(value),
            "day": period["last_day"],
            "end": period["end"],
            "expected": period is expected,
            "month": False,
        })
    # Months under the line, from the right so that the newest always has one.
    for point in reversed(points):
        if label_at is None or label_at - point["x"] >= 14:
            point["month"], label_at = True, point["x"]
    closed = [p for p in points if not p["expected"]]
    return {"points": points, "closed": closed, "zero": height(0) if low < 0 < high else None}


def view(
    summaries: list[dict],
    today: date,
    chosen: str = "",
    extra: list[str] | None = None,
) -> dict | None:
    """None when MyManus gives no plus/minus balance: the screen then explains why."""
    name = choose_time_balance(balance_names(summaries), chosen)
    if name is None and any(s.get("manus_end_minutes") is not None for s in summaries):
        name = ""  # only the separate columns of an older version
    if name is None:
        return None
    periods = [
        _period(s, name, today)
        for s in sorted(summaries, key=lambda s: (s.get("last_day") or date.min, s.get("period_id") or 0))
    ]
    periods = [p for p in periods if p["end"] is not None]
    if not periods:
        return None
    closed_state = [p for p in periods if p["closed"]]
    open_ = [p for p in periods if not p["closed"]]
    latest = closed_state[-1] if closed_state else None
    ongoing = next((p for p in open_ if p["last_day"] and p["last_day"] >= today), None)
    expected = None
    if ongoing is not None:
        difference = None if latest is None else ongoing["end"] - latest["end"]
        expected = {**ongoing, "difference": difference}
    others = []
    for extra_name in extra or []:
        if extra_name == name:
            continue
        for s in sorted(summaries, key=lambda s: (s.get("last_day") or date.min), reverse=True):
            if s.get("closed") is False or (s.get("closed") is None and (s.get("last_day") or date.min) > today):
                continue
            _begin, end = _balance_of(s, extra_name)
            if end is not None:
                others.append({"label": label(extra_name), "hours": _hours(end), "last_day": s.get("last_day")})
                break
    return {
        "name": name,
        "label": label(name) if name else t("balance.title"),
        "state": latest,
        "expected": expected,
        "others": others,
        "history": list(reversed(closed_state)),
        "chart": chart(closed_state, expected),
    }
