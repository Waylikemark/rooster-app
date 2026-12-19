"""Het verlof op het scherm: wat MyManus zegt, zonder eigen berekening.

MyManus levert het saldo per rekening, met de datum waarvoor het geldt, het
verlofjaar en of het in uren of dagen is. De app laat dat zien. Er wordt niets
bij opgeteld of afgetrokken. Een verlofregel krijgt alleen uren als MyManus
ze bij die regel zet; anders staat er geen getal.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

# (label, sleutel in het saldoblok)
RIJEN = (
    ("Meegenomen", "start"),
    ("Opbouw", "recht"),
    ("Opgenomen", "gebruikt"),
    ("Correcties", "correcties"),
    ("Vervalt", "verval"),
    ("Saldo", "eind"),
)


def _datum(tekst) -> date | None:
    try:
        return date.fromisoformat(tekst) if tekst else None
    except ValueError:
        return None


def _cel(blok: dict | None, sleutel: str) -> dict | None:
    waarde = (blok or {}).get(sleutel)
    if not isinstance(waarde, dict):
        return None
    minuten, dagen = waarde.get("minuten"), waarde.get("dagen")
    if minuten is None and dagen is None:
        return None
    return {
        "uren": None if minuten is None else Decimal(str(minuten)) / Decimal(60),
        "dagen": None if dagen is None else Decimal(str(dagen)),
    }


def _nul(cel: dict | None) -> bool:
    if cel is None:
        return True
    return all(not (waarde or 0) for waarde in cel.values())


def _rijen(huidig: dict | None, einde: dict | None) -> list[dict]:
    uit = []
    for label, sleutel in RIJEN:
        nu, straks = _cel(huidig, sleutel), _cel(einde, sleutel)
        if sleutel != "eind" and _nul(nu) and _nul(straks):
            continue
        gelijk = nu is not None and nu == straks
        uit.append({"label": label, "sleutel": sleutel, "nu": nu, "einde": straks, "gelijk": gelijk})
    return uit


def _regel(verlof: dict) -> dict:
    minuten = verlof.get("uren_minuten")
    return {
        "titel": verlof.get("titel") or "Verlof",
        "van": verlof["van"],
        "tot": verlof["tot"],
        "soort": verlof.get("soort") or "",
        "aangevraagd": bool(verlof.get("aangevraagd")),
        "uren": None if minuten in (None, "") else Decimal(str(minuten)) / Decimal(60),
    }


def _per_periode(eerder: list[dict], perioden: list[dict], jaar_van: date, jaar_tot: date, grens: date):
    """Het opgenomen verlof per salarisperiode van MyManus.

    De uren per periode staan in de samenvatting van MyManus (vacationUsed) en
    zijn dus echte uren, geen schatting. Een verlofregel die over twee periodes
    loopt, staat bij allebei. Alleen periodes die al zijn afgesloten tellen mee:
    een periode die nog loopt, heeft nog geen vaststaande uren.
    """
    groepen = []
    gebruikt: set[int] = set()
    for periode in sorted(perioden, key=lambda p: p["van"] or date.min, reverse=True):
        van, tot = periode.get("van"), periode.get("tot")
        if not van or not tot or tot > grens or tot < jaar_van or van > jaar_tot:
            continue
        regels = [
            (index, v) for index, v in enumerate(eerder) if v["van"] <= tot and v["tot"] >= van
        ]
        minuten = periode.get("verlof_minuten") or 0
        if not regels and not minuten:
            continue
        gebruikt.update(index for index, _ in regels)
        groepen.append({
            "naam": periode.get("naam") or "",
            "van": van,
            "tot": tot,
            "uren": Decimal(str(minuten)) / Decimal(60),
            "regels": [
                {**_regel(v), "begon_eerder": v["van"] < van, "loopt_door": v["tot"] > tot}
                for _, v in sorted(regels, key=lambda r: r[1]["van"], reverse=True)
            ],
        })
    zonder = [_regel(v) for index, v in enumerate(eerder) if index not in gebruikt]
    return groepen, zonder


def weergave(saldo: dict | None, verloven: list[dict], vandaag: date, perioden: list[dict] | None = None) -> dict | None:
    """None als MyManus geen saldo geeft: dan toont het scherm een uitleg."""
    if not saldo:
        return None
    peil = _datum(saldo.get("peildatum"))
    jaar_van = _datum(saldo.get("jaar_van")) or date(vandaag.year, 1, 1)
    jaar_tot = _datum(saldo.get("jaar_tot")) or date(vandaag.year, 12, 31)
    grens = peil or vandaag
    in_dagen = bool(saldo.get("in_dagen"))

    huidig, einde = saldo.get("huidig"), saldo.get("einde")
    rekeningen = [
        {"naam": rek.get("naam") or "", "rijen": _rijen(rek.get("huidig"), rek.get("einde"))}
        for rek in (saldo.get("rekeningen") or [])
    ]

    binnen = [v for v in verloven if v["tot"] >= jaar_van and v["van"] <= jaar_tot]
    eerder = sorted((v for v in binnen if v["tot"] <= grens), key=lambda v: v["van"], reverse=True)
    later = sorted((v for v in binnen if v["tot"] > grens), key=lambda v: v["van"])
    groepen, zonder = _per_periode(eerder, perioden or [], jaar_van, jaar_tot, grens)
    return {
        "in_dagen": in_dagen,
        "eenheid": "dagen" if in_dagen else "uur",
        "peildatum": peil,
        "grens": grens,
        "jaar_van": jaar_van,
        "jaar_tot": jaar_tot,
        "niet_berekend": bool(saldo.get("niet_berekend")),
        "nu": _cel(huidig, "eind"),
        "einde": _cel(einde, "eind"),
        "rijen": _rijen(huidig, einde),
        "rekeningen": rekeningen if len(rekeningen) > 1 else [],
        "eerder": [_regel(v) for v in eerder],
        "groepen": groepen,
        "zonder_periode": zonder,
        "opgenomen": _cel(huidig, "gebruikt"),
        "later": [_regel(v) for v in later],
    }
