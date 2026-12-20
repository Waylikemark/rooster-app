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


def _genormaliseerd(naam: str) -> str:
    return naam.lower().replace(" ", "").replace("_", "").replace("-", "").replace("/", "")


def lijkt_plusmin(naam: str) -> bool:
    return any(stuk in _genormaliseerd(naam) for stuk in ("plus", "minuur", "minuren", "tvt", "overuur", "overuren", "meeruren", "tijdvoortijd", "urensaldo"))


def lijkt_verlof(naam: str) -> bool:
    tekst = naam.lower()
    return any(stuk in tekst for stuk in ("verlof", "vakant", "vacation", "leave"))


def label(naam: str) -> str:
    return LABELS.get(naam.lower(), naam)


def kies_plusmin(namen: list[str], gekozen: str = "") -> str | None:
    """Het saldo dat het plus/min-saldo is: je eigen keuze, anders herkend aan de naam.

    Eén saldo zonder herkenbare naam telt ook, behalve een verlofsaldo.
    """
    if gekozen and gekozen in namen:
        return gekozen
    passend = [naam for naam in namen if lijkt_plusmin(naam)]
    if passend:
        return passend[-1]
    if len(namen) == 1 and not lijkt_verlof(namen[0]):
        return namen[0]
    return None


def saldo_namen(samenvattingen: list[dict]) -> list[str]:
    """Alle saldi die MyManus geeft, behalve verlof (dat heeft een eigen tabblad)."""
    gezien: list[str] = []
    for s in samenvattingen:
        for saldo in s.get("saldi") or []:
            naam = saldo.get("naam")
            if naam and naam not in gezien and not lijkt_verlof(naam):
                gezien.append(naam)
    return gezien


def _uren(minuten) -> Decimal | None:
    return None if minuten is None else Decimal(str(minuten)) / Decimal(60)


def _saldo_van(s: dict, naam: str | None) -> tuple[float | None, float | None]:
    for saldo in s.get("saldi") or []:
        if saldo.get("naam") == naam:
            return saldo.get("begin_minuten"), saldo.get("eind_minuten")
    # Een rij van vóór 1.15.0 heeft alleen het plus/min-saldo, in losse kolommen.
    if not s.get("saldi"):
        return s.get("manus_begin_minuten"), s.get("manus_eind_minuten")
    return None, None


def _periode(s: dict, naam: str | None, vandaag: date) -> dict:
    begin, eind = _saldo_van(s, naam)
    gewonnen = s.get("plusmin_minuten")
    overig = None
    if begin is not None and eind is not None and gewonnen is not None:
        verschil = eind - begin - gewonnen
        overig = verschil if abs(verschil) >= 1 else None
    weken = [
        {"week": w.get("week"), "uren": _uren(w.get("gerealiseerd_minuten"))}
        for w in s.get("weken") or []
    ]
    return {
        "naam": s.get("naam") or "",
        "van": s.get("van"),
        "tot": s.get("tot"),
        # Zonder vlag (van vóór 1.15.0) telt een periode die nog niet is afgelopen als verwachting.
        "afgesloten": s["afgesloten"] if s.get("afgesloten") is not None else not (s.get("tot") and s["tot"] > vandaag),
        "begin": _uren(begin),
        "eind": _uren(eind),
        "plusmin": _uren(gewonnen),
        "overig": _uren(overig),
        "overig_label": None if overig is None else ("Opgenomen of uitbetaald" if overig < 0 else "Correctie"),
        "gewerkt": _uren(s.get("gerealiseerd_minuten")),
        "verlof": _uren(s.get("verlof_minuten")) or None,
        "weken": weken,
        "rooster_tot_week": next((w["week"] for w in reversed(s.get("weken") or []) if (w.get("gerealiseerd_minuten") or 0) > 0), None),
    }


def weergave(
    samenvattingen: list[dict],
    vandaag: date,
    gekozen: str = "",
    extra: list[str] | None = None,
) -> dict | None:
    """None als MyManus geen plus/min-saldo geeft: dan toont het scherm een uitleg."""
    naam = kies_plusmin(saldo_namen(samenvattingen), gekozen)
    if naam is None and any(s.get("manus_eind_minuten") is not None for s in samenvattingen):
        naam = ""  # alleen de losse kolommen van een oudere versie
    if naam is None:
        return None
    perioden = [
        _periode(s, naam, vandaag)
        for s in sorted(samenvattingen, key=lambda s: (s.get("tot") or date.min, s.get("periode_id") or 0))
    ]
    perioden = [p for p in perioden if p["eind"] is not None]
    if not perioden:
        return None
    dicht = [p for p in perioden if p["afgesloten"]]
    open_ = [p for p in perioden if not p["afgesloten"]]
    laatste = dicht[-1] if dicht else None
    lopend = next((p for p in open_ if p["tot"] and p["tot"] >= vandaag), None)
    verwacht = None
    if lopend is not None:
        verschil = None if laatste is None else lopend["eind"] - laatste["eind"]
        verwacht = {**lopend, "verschil": verschil}
    andere = []
    for extra_naam in extra or []:
        if extra_naam == naam:
            continue
        for s in sorted(samenvattingen, key=lambda s: (s.get("tot") or date.min), reverse=True):
            if s.get("afgesloten") is False or (s.get("afgesloten") is None and (s.get("tot") or date.min) > vandaag):
                continue
            _begin, eind = _saldo_van(s, extra_naam)
            if eind is not None:
                andere.append({"label": label(extra_naam), "uren": _uren(eind), "tot": s.get("tot")})
                break
    return {
        "naam": naam,
        "label": label(naam) if naam else "Plus/min",
        "stand": laatste,
        "verwacht": verwacht,
        "andere": andere,
        "geschiedenis": list(reversed(dicht)),
    }
