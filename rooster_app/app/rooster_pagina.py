"""Wat het tabblad Rooster nodig heeft: kalender, week en dag.

Staat los van main.py. Alles hier is gegevens klaarzetten; het sjabloon
rooster.html tekent het.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta

import opslag
from datums import WEEKDAGEN, maandnaam, parse_maand
from overzicht import bouw_maand, dienst_kaart

WEERGAVEN = {"maand", "week", "dag"}


class OngeldigeAanvraag(ValueError):
    """Een adres met een onbekende weergave of een ongeldige datum."""


def zonder_verlof(diensten: list[dict], verlof: list[dict]) -> list[dict]:
    """Haal goedgekeurd verlof van de diensten af. Alleen voor het tabblad Rooster."""
    uit = []
    for dienst in diensten:
        datum = dienst["datum"]
        start, eind = dienst["start_minuten"], dienst["eind_minuten"]
        if eind < start:
            eind += 24 * 60
        stukken = [(start, eind)]
        for v in verlof:
            if v.get("aangevraagd") or not v["van"] <= datum <= v["tot"]:
                continue
            weg_van, weg_tot = 0, 48 * 60  # hele dag
            if v.get("gedeeltelijk"):
                if datum == v["van"]:
                    weg_van = v["van_minuten"]
                if datum == v["tot"]:
                    weg_tot = v["tot_minuten"]
            stukken = [
                (a, b)
                for s, e in stukken
                for a, b in ((s, min(e, weg_van)), (max(s, weg_tot), e))
                if b > a
            ]
        if stukken == [(start, eind)]:
            uit.append(dienst)
            continue
        for a, b in stukken:
            pauze = sum(
                max(0, min(b, tot) - max(a, van)) for van, tot in dienst.get("pauzes") or []
            )
            if b - a <= pauze:
                continue
            uit.append({
                **dienst,
                "start_minuten": a % (24 * 60),
                "eind_minuten": b % (24 * 60),
                "pauze_minuten": pauze,
                "totaal_minuten": b - a - pauze,
            })
    return uit


def kies_periode(args, dag: date) -> tuple[str, date, int, int]:
    """Weergave, het ankerpunt en de maand waar het overzicht over gaat."""
    gekozen = parse_maand(args.get("maand") or "")
    weergave = args.get("weergave", "maand")
    if weergave not in WEERGAVEN:
        raise OngeldigeAanvraag("Onbekende kalenderweergave.")
    datum_tekst = args.get("datum")
    if datum_tekst:
        try:
            anker = date.fromisoformat(datum_tekst)
        except ValueError:
            raise OngeldigeAanvraag("Ongeldige datum.") from None
        if not 2 <= anker.year <= 9998:
            raise OngeldigeAanvraag("Datum buiten het bereik van de kalender.")
        if weergave != "maand" or gekozen is None:
            gekozen = (anker.year, anker.month)
        elif gekozen != (anker.year, anker.month):
            anker = date(*gekozen, 1)
    else:
        anker = dag if not gekozen or gekozen == (dag.year, dag.month) else date(*gekozen, 1)
    jaar, maand = gekozen or (dag.year, dag.month)
    return weergave, anker, jaar, maand


def _weektitel(begin: date, eind: date) -> str:
    if (begin.year, begin.month) == (eind.year, eind.month):
        return f"{begin.day} – {eind.day} {maandnaam(eind.year, eind.month)}"
    if begin.year == eind.year:
        return f"{begin.day} {maandnaam(begin.year, begin.month).split()[0]} – {eind.day} {maandnaam(eind.year, eind.month)}"
    return f"{begin.day} {maandnaam(begin.year, begin.month)} – {eind.day} {maandnaam(eind.year, eind.month)}"


def _kalenderweken(jaar, maand, dag, kaarten, verlof, feestdagen, markeren, afwijkend_ids) -> list[list[dict]]:
    return [
        [
            {
                "nummer": d.day if d.month == maand else 0,
                "vandaag": d == dag,
                "diensten": [x for x in kaarten if x["datum"] == d],
                "feestdag": d in feestdagen,
                "verlof": [v for v in verlof if v["van"] <= d <= v["tot"]],
                "afwijkend": markeren and any(
                    x["datum"] == d and x.get("uurcode_id") in afwijkend_ids for x in kaarten
                ),
            }
            for d in week
        ]
        for week in calendar.Calendar().monthdatescalendar(jaar, maand)
    ]


def _dagen(begin, aantal, dag, diensten, verlof, feestdagen) -> list[dict]:
    kaarten = [dienst_kaart(d, dag) for d in sorted(diensten, key=lambda d: (d["datum"], d["start_minuten"]))]
    uit = []
    for i in range(aantal):
        datum = begin + timedelta(days=i)
        uit.append({
            "datum": datum,
            "weekdag": WEEKDAGEN[datum.weekday()],
            "vandaag": datum == dag,
            "diensten": [d for d in kaarten if d["datum"] == datum],
            "feestdag": datum in feestdagen,
            "verlof": [v for v in verlof if v["van"] <= datum <= v["tot"]],
        })
    return uit


def bouw_context(args, dag: date, moment: datetime, geboortedatum, laatste_sync: str) -> dict:
    """Alles wat rooster.html nodig heeft. Gooit OngeldigeAanvraag bij een fout adres."""
    weergave, anker, jaar, maand = kies_periode(args, dag)
    verlof = opslag.alle_verlof()
    zichtbaar = opslag.zichtbare_diensten(opslag.alle_diensten())
    diensten = zonder_verlof(zichtbaar, verlof)
    markeren = opslag.uurcode_markeren()
    afwijkend_ids = opslag.afwijkende_uurcodes()
    feestdagen = opslag.alle_feestdagen()
    namen = {c["id"]: f"{c['code']} {c['naam']}".strip() for c in opslag.lees_uurcodes()}
    overzicht = bouw_maand(
        jaar,
        maand,
        diensten,
        verlof,
        opslag.perioden_dicts(),
        opslag.afgesloten_samenvattingen(),
        opslag.lees_verlofsaldo(),
        moment.date(),
        moment.hour * 60 + moment.minute,
        geboortedatum=geboortedatum,
        loonschaal=opslag.meta_get("loonschaal") or "",
    )
    weken = _kalenderweken(jaar, maand, dag, overzicht["diensten"], verlof, feestdagen, markeren, afwijkend_ids)
    dagen = []
    titel, vorige, volgende = overzicht["titel"], overzicht["vorige"], overzicht["volgende"]
    if weergave != "maand":
        begin = anker - timedelta(days=anker.weekday()) if weergave == "week" else anker
        aantal = 7 if weergave == "week" else 1
        eind = begin + timedelta(days=aantal - 1)
        vorige = (anker - timedelta(days=aantal)).isoformat()
        volgende = (anker + timedelta(days=aantal)).isoformat()
        if weergave == "week":
            titel = _weektitel(begin, eind)
        else:
            titel = f"{WEEKDAGEN[anker.weekday()]} {anker.day} {maandnaam(anker.year, anker.month)}"
        dagen = _dagen(begin, aantal, dag, diensten, verlof, feestdagen)
    _naam, _wachtwoord, bron = opslag.inloggegevens()
    return {
        "o": overzicht,
        "weken": weken,
        "dagen": dagen,
        "weergave": weergave,
        "anker": anker,
        "titel": titel,
        "vorige": vorige,
        "volgende": volgende,
        "nu_datum": dag,
        "markeren": markeren,
        "afwijkend_ids": afwijkend_ids,
        "feestdagen": feestdagen,
        "uurcode_namen": namen,
        "eigen_filiaal": (opslag.meta_get("winkel") or "").strip().lower(),
        "bron": bron,
        "laatste_sync": laatste_sync,
        "laatste_fout": opslag.meta_get("laatste_fout") or "",
    }
