"""Een export van wat MyManus aanlevert, om op te sturen bij een vraag of fout.

Alleen lezen: de aanroepen zijn dezelfde GET's als bij het synchroniseren.
Voor het bestand klaar is, gaan de eigen id's, namen en vrije tekst eruit.
Tokens en wachtwoorden zitten er nooit in.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone

from manus import ManusError
from sync import (
    _get_retry,
    _ensure_token,
    identity_from,
    periods_from_list,
)

# Sleutels waarvan de waarde nooit mee mag.
_PRIVATE_KEY = re.compile(
    r"(token|password|wachtwoord|secret|email|mail|phone|mobile|iban|bsn|birth|geboorte|address|"
    r"register|employeeid|nodeid|userid|user_id|"
    r"(first|last|full|user|employee|display|approver|approved|processed|handled|created|modified|changed|manager)\w*name|"
    r"(by|door)$)",
    re.IGNORECASE,
)
# Vrije tekst kan alles bevatten; alleen de aanwezigheid blijft over.
_FREE_TEXT = {"memo", "rejectionnote", "note", "notes", "remark", "opmerking", "comment"}

_REMOVED = "<weggehaald>"
MAX_LEAVE_WEEKS = 8
# Van de extra weken blijft alleen het rooster zelf over; de rest staat al bij de eerste weken.
_WEEK_KEPT = ("label", "weekdays", "schedule", "isPublished")


def leave_weeks(leaves: list[dict], today: date) -> list[tuple[int, int]]:
    """De weken waarin je recent verlof had, per soort verlof de laatste twee.

    Zo zie ik hoe een verlofdag in het rooster staat en of de uren erbij staan.
    """
    past = sorted((v for v in leaves if v["first_day"] < today), key=lambda v: v["first_day"], reverse=True)
    chosen = list(past[:3])
    per_kind: dict[str, int] = {}
    for leave in past:
        kind = leave.get("kind") or ""
        if per_kind.get(kind, 0) < 2:
            per_kind[kind] = per_kind.get(kind, 0) + 1
            if leave not in chosen:
                chosen.append(leave)
    weeks: list[tuple[int, int]] = []
    for leave in chosen:
        iso = leave["first_day"].isocalendar()
        week = (iso[0], iso[1])
        if week not in weeks:
            weeks.append(week)
    return weeks[:MAX_LEAVE_WEEKS]


MAX_SUMMARIES = 4  # de nieuwste, naast alle periodes van dit jaar


# Extra sleutels bij het eigen profiel (user/me): daar is "name" een persoon.
_EXTRA_PROFILE_FIELDS = {"name", "surname", "initials", "login", "loginname", "title"}


def clean(value, extra: frozenset | set = frozenset()):
    """Kopie van de data zonder persoonlijke velden."""
    if isinstance(value, dict):
        out = {}
        for key, content in value.items():
            text = str(key)
            if text.lower() in extra:
                out[key] = _REMOVED if content not in (None, "") else content
            elif text.lower() in _FREE_TEXT:
                out[key] = _REMOVED if content not in (None, "") else content
            elif _PRIVATE_KEY.search(text):
                out[key] = _REMOVED if content not in (None, "") else content
            else:
                out[key] = clean(content, extra)
        return out
    if isinstance(value, list):
        return [clean(item, extra) for item in value]
    return value


def _fetch(client, storage, path, username, password, report, name):
    try:
        report[name] = {"path": name, "status": 200, "data": _get_retry(client, path, username, password, storage)}
    except ManusError as error:
        report[name] = {"path": name, "status": error.status or 0, "data": None}
    return report[name]["data"]


def make_export(client, storage, today: date) -> str:
    """Retourneert de tekst van het bestand (json, met inspringing)."""
    username, password, source = storage.credentials()
    if source == "none":
        raise ManusError("Vul eerst je MyManus-gebruikersnaam en wachtwoord in.")
    _ensure_token(client, storage, username, password)
    me = _get_retry(client, "user/me", username, password, storage)
    who = identity_from(me if isinstance(me, dict) else {}, None)
    if not who["node_id"] or not who["employee_id"]:
        raise ManusError("MyManus gaf geen winkel of medewerker terug.")
    base = f"node/{who['node_id']}/employee/{who['employee_id']}"
    employee = who["employee_id"]
    year = today.year

    answers: dict[str, dict] = {}
    for j in (year - 1, year, year + 1):
        _fetch(client, storage, f"{base}/vacation/{j}", username, password, answers, f"vacation/{j}")
        _fetch(client, storage, f"{base}/vacationrequest/{j}", username, password, answers, f"vacationrequest/{j}")
    _fetch(client, storage, f"{base}/vacation-status", username, password, answers, "vacation-status")

    periods = []
    for j in (year - 1, year):
        listing = _fetch(client, storage, f"{base}/salary-period/{j}", username, password, answers, f"salary-period/{j}")
        periods.extend(periods_from_list(listing))
    _fetch(client, storage, f"additionalinfo/lastagreedperiod/{employee}", username, password, answers, "lastagreedperiod")
    _fetch(client, storage, f"additionalinfo/lastagreedperiod-summary/{employee}", username, password, answers, "lastagreedperiod-summary")
    newest = sorted(periods, key=lambda p: (p.get("last_day") or date.min, p["period_id"]), reverse=True)
    chosen = newest[:MAX_SUMMARIES] + [
        p for p in newest[MAX_SUMMARIES:] if p.get("last_day") and p["last_day"].year == year
    ]
    for period in chosen:
        _fetch(
            client, storage, f"additionalinfo/periodsummary/{employee}/{period['period_id']}",
            username, password, answers, f"periodsummary/{period['period_id']}",
        )

    # Het ruwe weekrooster van deze en de vorige week, met alles wat MyManus erbij zet.
    for days_back in (0, 7):
        iso = (today - timedelta(days=days_back)).isocalendar()
        _fetch(client, storage, f"{base}/schedule/{iso[0]}/{iso[1]}/fromData", username, password, answers, f"schedule/{iso[0]}/{iso[1]}/fromData")

    completed = {(today - timedelta(days=days)).isocalendar()[:2] for days in (0, 7)}
    for year_week, week in leave_weeks(storage.all_leave(), today):
        if (year_week, week) in completed:
            continue
        data = _fetch(client, storage, f"{base}/schedule/{year_week}/{week}/fromData", username, password, answers, f"verlofweek/{year_week}/{week}")
        if isinstance(data, dict):
            answers[f"verlofweek/{year_week}/{week}"]["data"] = {k: data[k] for k in _WEEK_KEPT if k in data}

    out = {
        "made": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "today": today.isoformat(),
        "explanation": "Uren in MyManus staan in minuten. Datums zijn dagnummers; kijk naar de datumvelden ernaast.",
        "myManus": {name: {"status": item["status"], "data": clean(item["data"])} for name, item in answers.items()},
        "profile": clean(me, _EXTRA_PROFILE_FIELDS),
        "stored_in_app": {
            "leave_balance": storage.read_leave_balance(),
            "period_summaries": [
                {key: (value.isoformat() if isinstance(value, date) else value) for key, value in row.items()}
                for row in storage.all_summaries()
            ],
        },
    }
    text = json.dumps(out, indent=1, ensure_ascii=False, default=str)
    # Ook waar de id's als gewone tekst in een veld staan.
    for raw, substitute in ((who["employee_id"], "<medewerker>"), (who["node_id"], "<filiaal>")):
        if raw:
            text = text.replace(str(raw), substitute)
    return text
