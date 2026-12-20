"""Wat de kalender van het tabblad Rooster nodig heeft: diensten per maand.

Het maandscherm met salaris en saldo is vervangen door het tabblad Periode
(periode.py). Hier staan alleen nog de dienstkaarten.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from datums import maandnaam, minuten_naar_klok, verschuif_maand, WEEKDAGEN
from salaris import periode_uit_dict, rond_uren


def perioden_uit_rijen(rijen: list[dict]):
    return [periode_uit_dict(rij) for rij in rijen]


def _minuten_naar_uren(minuten) -> Decimal:
    return rond_uren(Decimal(str(minuten)) / Decimal(60))


def dienst_kaart(dienst: dict, vandaag: date) -> dict:
    return {
        "datum": dienst["datum"],
        "weekdag": WEEKDAGEN[dienst["datum"].weekday()],
        "van": minuten_naar_klok(dienst["start_minuten"]),
        "tot": minuten_naar_klok(dienst["eind_minuten"]),
        "winkel": dienst.get("winkel") or "",
        "afdeling": dienst.get("afdeling") or "",
        "pauze": int(dienst.get("pauze_minuten") or 0),
        "uren": _minuten_naar_uren(dienst.get("totaal_minuten") or 0),
        "vandaag": dienst["datum"] == vandaag,
        "uurcode_id": dienst.get("uurcode_id"),
        "aanwezig": dienst.get("aanwezig"),
    }


def kalender_maand(jaar: int, maand: int, diensten: list[dict], vandaag: date) -> dict:
    """Titel, buurmaanden en de dienstkaarten van één kalendermaand."""
    vorige = verschuif_maand(jaar, maand, -1)
    volgende = verschuif_maand(jaar, maand, 1)
    return {
        "jaar": jaar,
        "maand": maand,
        "titel": maandnaam(jaar, maand),
        "vorige": f"{vorige[0]:04d}-{vorige[1]:02d}",
        "volgende": f"{volgende[0]:04d}-{volgende[1]:02d}",
        "diensten": [dienst_kaart(d, vandaag) for d in van_maand(diensten, jaar, maand)],
    }


def van_maand(diensten, jaar, maand):
    return sorted(
        (d for d in diensten if d["datum"].year == jaar and d["datum"].month == maand),
        key=lambda d: (d["datum"], d["start_minuten"]),
    )
