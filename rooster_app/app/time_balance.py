"""Het plus/min-saldo op het scherm: wat MyManus zegt, zonder eigen berekening.

MyManus geeft per periode het begin- en eindsaldo en de plus/min van die
periode. Het eindsaldo van de ene periode is het beginsaldo van de volgende,
en het saldo loopt door over de jaren. Een werkgever die het jaar op nul laat
beginnen, laat dat in het saldo zelf zien; daar is geen instelling voor nodig.

Gaat het saldo meer omlaag dan de plus/min van de periode verklaart, dan is
dat een opname of uitbetaling. MyManus geeft alleen het verschil, en dat laten
we zien. Een lopende periode is een verwachting uit het rooster.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

# De namen die MyManus gebruikt, voor het scherm. Onbekende namen blijven staan zoals ze zijn.
LABELS = {
    "report_period.balance_plus_minus": "Plus/min",
    "compensation": "Compensatie",
    "allowances": "Toeslagen",
}


def _normalized(name: str) -> str:
    return name.lower().replace(" ", "").replace("_", "").replace("-", "").replace("/", "")


def is_time_balance(name: str) -> bool:
    return any(piece in _normalized(name) for piece in ("plus", "minuur", "minuren", "tvt", "overuur", "overuren", "meeruren", "tijdvoortijd", "urensaldo"))


def is_leave(name: str) -> bool:
    text = name.lower()
    return any(piece in text for piece in ("verlof", "vakant", "vacation", "leave"))


def label(name: str) -> str:
    return LABELS.get(name.lower(), name)


def choose_time_balance(names: list[str], chosen: str = "") -> str | None:
    """Het saldo dat het plus/min-saldo is: je eigen keuze, anders herkend aan de naam.

    Eén saldo zonder herkenbare naam telt ook, behalve een verlofsaldo.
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
    """Alle saldi die MyManus geeft, behalve verlof (dat heeft een eigen tabblad)."""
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
    # Een rij van vóór 1.15.0 heeft alleen het plus/min-saldo, in losse kolommen.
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
        # Zonder vlag (van vóór 1.15.0) telt een periode die nog niet is afgelopen als verwachting.
        "closed": s["closed"] if s.get("closed") is not None else not (s.get("last_day") and s["last_day"] > today),
        "begin": _hours(begin),
        "end": _hours(end),
        "time_balance": _hours(winning),
        "other": _hours(other),
        "other_label": None if other is None else ("Opgenomen of uitbetaald" if other < 0 else "Correctie"),
        "worked": _hours(s.get("realized_minutes")),
        "leave": _hours(s.get("leave_minutes")) or None,
        "weeks": weeks,
        "schedule_until_week": next((w["week"] for w in reversed(s.get("weeks") or []) if (w.get("realized_minutes") or 0) > 0), None),
    }


def view(
    summaries: list[dict],
    today: date,
    chosen: str = "",
    extra: list[str] | None = None,
) -> dict | None:
    """None als MyManus geen plus/min-saldo geeft: dan toont het scherm een uitleg."""
    name = choose_time_balance(balance_names(summaries), chosen)
    if name is None and any(s.get("manus_end_minutes") is not None for s in summaries):
        name = ""  # alleen de losse kolommen van een oudere versie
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
        "label": label(name) if name else "Plus/min",
        "state": latest,
        "expected": expected,
        "others": others,
        "history": list(reversed(closed_state)),
    }
