"""Het verlof op het scherm: wat MyManus zegt, zonder eigen berekening.

MyManus levert het saldo per rekening, met de datum waarvoor het geldt, het
verlofjaar en of het in uren of dagen is. De app laat dat zien. Er wordt niets
bij opgeteld of afgetrokken. Een verlofregel krijgt alleen uren als MyManus
ze bij die regel zet; anders staat er geen getal.
"""
from __future__ import annotations

from datetime import date, timedelta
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


def weeksleutel(dag: date) -> str:
    jaar, week, _ = dag.isocalendar()
    return f"{jaar}-{week:02d}"


def weken_nodig(verloven: list[dict], vanaf: date, vandaag: date) -> list[tuple[int, int]]:
    """De afgelopen ISO-weken waarin verlof valt, nieuwste eerst.

    Alleen weken die helemaal voorbij zijn: een week die nog loopt, kan nog
    veranderen. Afgesloten weken veranderen niet meer, dus die hoeven maar
    één keer opgehaald.
    """
    weken: set[tuple[int, int]] = set()
    for verlof in verloven:
        dag = max(verlof["van"], vanaf)
        while dag <= verlof["tot"] and dag < vandaag:
            jaar, week, weekdag = dag.isocalendar()
            if dag + timedelta(days=7 - weekdag) < vandaag:
                weken.add((jaar, week))
            dag += timedelta(days=1)
    return sorted(weken, reverse=True)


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


def _uren_uit_rooster(verlof: dict, dagen: dict, klaar: set, van: date | None = None, tot: date | None = None) -> tuple[int | None, list[dict]]:
    """De uren van een verlofregel uit het rooster, en per dag.

    Een dag met verlof staat in het rooster met de uren die je die dag had
    moeten werken; die uren gaan van het saldo af. Staan niet alle weken van
    de regel al binnen, of is een dag maar gedeeltelijk verlof, dan geven we
    geen totaal: liever geen getal dan een verkeerd getal.
    """
    totaal, per_dag, volledig = 0, [], True
    dag = max(verlof["van"], van) if van else verlof["van"]
    einde = min(verlof["tot"], tot) if tot else verlof["tot"]
    while dag <= einde:
        if weeksleutel(dag) not in klaar:
            return None, []
        if dag.isoformat() in dagen:
            minuten = dagen[dag.isoformat()]
            if minuten is None:
                volledig = False
            else:
                totaal += minuten
                if minuten:
                    per_dag.append({"datum": dag, "uren": Decimal(str(minuten)) / Decimal(60)})
        dag += timedelta(days=1)
    return (totaal if volledig else None), per_dag


def _regel(verlof: dict, dagen: dict | None = None, klaar: set | None = None, van: date | None = None, tot: date | None = None) -> dict:
    minuten = verlof.get("uren_minuten")
    per_dag: list[dict] = []
    if minuten in (None, "") and dagen is not None:
        minuten, per_dag = _uren_uit_rooster(verlof, dagen, klaar or set(), van, tot)
    return {
        "titel": verlof.get("titel") or "Verlof",
        "van": max(verlof["van"], van) if van else verlof["van"],
        "tot": min(verlof["tot"], tot) if tot else verlof["tot"],
        "soort": verlof.get("soort") or "",
        "aangevraagd": bool(verlof.get("aangevraagd")),
        "uren": None if minuten in (None, "") else Decimal(str(minuten)) / Decimal(60),
        "dagen": per_dag,
    }


def _per_periode(eerder: list[dict], perioden: list[dict], jaar_van: date, jaar_tot: date, grens: date, dagen=None, klaar=None):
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
        uren_regels = [_regel(v, dagen, klaar, van, tot)["uren"] for _, v in regels]
        verschil = None
        if uren_regels and all(u is not None for u in uren_regels):
            verschil = sum(uren_regels, Decimal(0)) - Decimal(str(minuten)) / Decimal(60)
            if abs(verschil) < Decimal("0.01"):
                verschil = None
        groepen.append({
            "verschil": verschil,
            "naam": periode.get("naam") or "",
            "van": van,
            "tot": tot,
            "uren": Decimal(str(minuten)) / Decimal(60),
            "regels": [
                _regel(v, dagen, klaar, van, tot)
                for _, v in sorted(regels, key=lambda r: r[1]["van"], reverse=True)
            ],
        })
    zonder = [_regel(v, dagen, klaar) for index, v in enumerate(eerder) if index not in gebruikt]
    return groepen, zonder


def weergave(saldo: dict | None, verloven: list[dict], vandaag: date, perioden: list[dict] | None = None, verlofdagen: dict | None = None) -> dict | None:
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
    dagen = (verlofdagen or {}).get("dagen") or {}
    klaar = set((verlofdagen or {}).get("klaar") or [])
    groepen, zonder = _per_periode(eerder, perioden or [], jaar_van, jaar_tot, grens, dagen, klaar)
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
        "eerder": [_regel(v, dagen, klaar) for v in eerder],
        "groepen": groepen,
        "zonder_periode": zonder,
        "opgenomen": _cel(huidig, "gebruikt"),
        "later": [_regel(v, dagen, klaar) for v in later],
    }
