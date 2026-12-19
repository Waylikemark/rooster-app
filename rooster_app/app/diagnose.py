"""Een export van wat MyManus aanlevert, om op te sturen bij een vraag of fout.

Alleen lezen: de aanroepen zijn dezelfde GET's als bij het synchroniseren.
Voor het bestand klaar is, gaan de eigen id's, namen en vrije tekst eruit.
Tokens en wachtwoorden zitten er nooit in.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone

from manus import ManusFout
from synchronisatie import (
    _get_opnieuw,
    _zorg_voor_token,
    identiteit_uit,
    periodes_uit_lijst,
)

# Sleutels waarvan de waarde nooit mee mag.
_PRIVE_SLEUTEL = re.compile(
    r"(token|password|wachtwoord|secret|email|mail|phone|mobile|iban|bsn|birth|geboorte|address|"
    r"register|employeeid|nodeid|userid|user_id|"
    r"(first|last|full|user|employee|display|approver|approved|processed|handled|created|modified|changed|manager)\w*name|"
    r"(by|door)$)",
    re.IGNORECASE,
)
# Vrije tekst kan alles bevatten; alleen de aanwezigheid blijft over.
_VRIJE_TEKST = {"memo", "rejectionnote", "note", "notes", "remark", "opmerking", "comment"}

_WEGGEHAALD = "<weggehaald>"
MAX_VERLOFWEKEN = 8
# Van de extra weken blijft alleen het rooster zelf over; de rest staat al bij de eerste weken.
_WEEK_BEHOUDEN = ("label", "weekdays", "schedule", "isPublished")


def verlofweken(verloven: list[dict], vandaag: date) -> list[tuple[int, int]]:
    """De weken waarin je recent verlof had, per soort verlof de laatste twee.

    Zo zie ik hoe een verlofdag in het rooster staat en of de uren erbij staan.
    """
    verleden = sorted((v for v in verloven if v["van"] < vandaag), key=lambda v: v["van"], reverse=True)
    gekozen = list(verleden[:3])
    per_soort: dict[str, int] = {}
    for verlof in verleden:
        soort = verlof.get("soort") or ""
        if per_soort.get(soort, 0) < 2:
            per_soort[soort] = per_soort.get(soort, 0) + 1
            if verlof not in gekozen:
                gekozen.append(verlof)
    weken: list[tuple[int, int]] = []
    for verlof in gekozen:
        iso = verlof["van"].isocalendar()
        week = (iso[0], iso[1])
        if week not in weken:
            weken.append(week)
    return weken[:MAX_VERLOFWEKEN]


MAX_SAMENVATTINGEN = 4  # de nieuwste, naast alle periodes van dit jaar


# Extra sleutels bij het eigen profiel (user/me): daar is "name" een persoon.
_PROFIEL_EXTRA = {"name", "surname", "initials", "login", "loginname", "title"}


def schoon(waarde, extra: frozenset | set = frozenset()):
    """Kopie van de data zonder persoonlijke velden."""
    if isinstance(waarde, dict):
        uit = {}
        for sleutel, inhoud in waarde.items():
            tekst = str(sleutel)
            if tekst.lower() in extra:
                uit[sleutel] = _WEGGEHAALD if inhoud not in (None, "") else inhoud
            elif tekst.lower() in _VRIJE_TEKST:
                uit[sleutel] = _WEGGEHAALD if inhoud not in (None, "") else inhoud
            elif _PRIVE_SLEUTEL.search(tekst):
                uit[sleutel] = _WEGGEHAALD if inhoud not in (None, "") else inhoud
            else:
                uit[sleutel] = schoon(inhoud, extra)
        return uit
    if isinstance(waarde, list):
        return [schoon(item, extra) for item in waarde]
    return waarde


def _haal(client, opslag, pad, gebruikersnaam, wachtwoord, verslag, naam):
    try:
        verslag[naam] = {"pad": naam, "status": 200, "data": _get_opnieuw(client, pad, gebruikersnaam, wachtwoord, opslag)}
    except ManusFout as fout:
        verslag[naam] = {"pad": naam, "status": fout.status or 0, "data": None}
    return verslag[naam]["data"]


def maak_export(client, opslag, vandaag: date) -> str:
    """Retourneert de tekst van het bestand (json, met inspringing)."""
    gebruikersnaam, wachtwoord, bron = opslag.inloggegevens()
    if bron == "geen":
        raise ManusFout("Vul eerst je MyManus-gebruikersnaam en wachtwoord in.")
    _zorg_voor_token(client, opslag, gebruikersnaam, wachtwoord)
    me = _get_opnieuw(client, "user/me", gebruikersnaam, wachtwoord, opslag)
    wie = identiteit_uit(me if isinstance(me, dict) else {}, None)
    if not wie["node_id"] or not wie["employee_id"]:
        raise ManusFout("MyManus gaf geen winkel of medewerker terug.")
    basis = f"node/{wie['node_id']}/employee/{wie['employee_id']}"
    medewerker = wie["employee_id"]
    jaar = vandaag.year

    antwoorden: dict[str, dict] = {}
    for j in (jaar - 1, jaar, jaar + 1):
        _haal(client, opslag, f"{basis}/vacation/{j}", gebruikersnaam, wachtwoord, antwoorden, f"vacation/{j}")
        _haal(client, opslag, f"{basis}/vacationrequest/{j}", gebruikersnaam, wachtwoord, antwoorden, f"vacationrequest/{j}")
    _haal(client, opslag, f"{basis}/vacation-status", gebruikersnaam, wachtwoord, antwoorden, "vacation-status")

    periodes = []
    for j in (jaar - 1, jaar):
        lijst = _haal(client, opslag, f"{basis}/salary-period/{j}", gebruikersnaam, wachtwoord, antwoorden, f"salary-period/{j}")
        periodes.extend(periodes_uit_lijst(lijst))
    _haal(client, opslag, f"additionalinfo/lastagreedperiod/{medewerker}", gebruikersnaam, wachtwoord, antwoorden, "lastagreedperiod")
    _haal(client, opslag, f"additionalinfo/lastagreedperiod-summary/{medewerker}", gebruikersnaam, wachtwoord, antwoorden, "lastagreedperiod-summary")
    nieuwste = sorted(periodes, key=lambda p: (p.get("tot") or date.min, p["periode_id"]), reverse=True)
    gekozen = nieuwste[:MAX_SAMENVATTINGEN] + [
        p for p in nieuwste[MAX_SAMENVATTINGEN:] if p.get("tot") and p["tot"].year == jaar
    ]
    for periode in gekozen:
        _haal(
            client, opslag, f"additionalinfo/periodsummary/{medewerker}/{periode['periode_id']}",
            gebruikersnaam, wachtwoord, antwoorden, f"periodsummary/{periode['periode_id']}",
        )

    # Het ruwe weekrooster van deze en de vorige week, met alles wat MyManus erbij zet.
    for dagen_terug in (0, 7):
        iso = (vandaag - timedelta(days=dagen_terug)).isocalendar()
        _haal(client, opslag, f"{basis}/schedule/{iso[0]}/{iso[1]}/fromData", gebruikersnaam, wachtwoord, antwoorden, f"schedule/{iso[0]}/{iso[1]}/fromData")

    gedaan = {(vandaag - timedelta(days=dagen)).isocalendar()[:2] for dagen in (0, 7)}
    for jaar_week, week in verlofweken(opslag.alle_verlof(), vandaag):
        if (jaar_week, week) in gedaan:
            continue
        data = _haal(client, opslag, f"{basis}/schedule/{jaar_week}/{week}/fromData", gebruikersnaam, wachtwoord, antwoorden, f"verlofweek/{jaar_week}/{week}")
        if isinstance(data, dict):
            antwoorden[f"verlofweek/{jaar_week}/{week}"]["data"] = {k: data[k] for k in _WEEK_BEHOUDEN if k in data}

    uit = {
        "gemaakt": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "vandaag": vandaag.isoformat(),
        "uitleg": "Uren in MyManus staan in minuten. Datums zijn dagnummers; kijk naar de datumvelden ernaast.",
        "myManus": {naam: {"status": item["status"], "data": schoon(item["data"])} for naam, item in antwoorden.items()},
        "profiel": schoon(me, _PROFIEL_EXTRA),
        "opgeslagen_in_app": {
            "verlofsaldo": opslag.lees_verlofsaldo(),
            "periodesamenvattingen": [
                {sleutel: (waarde.isoformat() if isinstance(waarde, date) else waarde) for sleutel, waarde in rij.items()}
                for rij in opslag.alle_samenvattingen()
            ],
        },
    }
    tekst = json.dumps(uit, indent=1, ensure_ascii=False, default=str)
    # Ook waar de id's als gewone tekst in een veld staan.
    for ruw, vervanger in ((wie["employee_id"], "<medewerker>"), (wie["node_id"], "<filiaal>")):
        if ruw:
            tekst = tekst.replace(str(ruw), vervanger)
    return tekst
