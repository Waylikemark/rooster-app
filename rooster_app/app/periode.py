"""Het tabblad Periode: één MyManus-periode met uren, plus/min en een salarisschatting.

Alle uren komen uit MyManus (het periodeoverzicht). De app telt zelf geen
uren, verlof of plus/min meer op. Bij een periode die nog loopt zijn het
uren op het rooster; MyManus rekent ze bij het afsluiten definitief uit.
Een periode hoort bij de kalendermaand waarin hij eindigt: daar horen het
uurloon, de loonheffingstabel en het vakantiegeld bij.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from datums import maand_uit_periodenaam, maandnaam
from overzicht import perioden_uit_rijen
from salaris import (
    Deel,
    deel_uit_uren,
    geld,
    mei_waarin_vakantiegeld_valt,
    periode_op,
    rond_uren,
)


def _uren(minuten) -> Decimal:
    return rond_uren(Decimal(str(minuten or 0)) / Decimal(60))


def is_afgesloten(samenvatting: dict, vandaag: date) -> bool:
    """Zonder vlag (van vóór 1.15.0) telt een periode die al voorbij is als afgesloten."""
    vlag = samenvatting.get("afgesloten")
    if vlag is not None:
        return bool(vlag)
    tot = samenvatting.get("tot")
    return bool(tot and tot <= vandaag)


def periodelijst(samenvattingen: list[dict]) -> list[dict]:
    """Eén rij per periode-id, op datum. Rijen zonder datums kunnen we niet plaatsen."""
    per_id: dict[int, dict] = {}
    for s in samenvattingen:
        if s.get("van") and s.get("tot"):
            per_id[s["periode_id"]] = s
    return sorted(per_id.values(), key=lambda s: (s["van"], s["periode_id"]))


def standaard_periode(lijst: list[dict], vandaag: date) -> dict | None:
    for s in lijst:
        if s["van"] <= vandaag <= s["tot"]:
            return s
    voorbij = [s for s in lijst if s["tot"] < vandaag]
    if voorbij:
        return voorbij[-1]
    return lijst[0] if lijst else None


def datumtekst(van: date, tot: date) -> str:
    def stuk(dag: date, jaar: bool) -> str:
        maand = maandnaam(dag.year, dag.month).split()[0][:3]
        return f"{dag.day} {maand}" + (f" {dag.year}" if jaar else "")

    return f"{stuk(van, van.year != tot.year)} – {stuk(tot, True)}"


def deel_voor(
    s: dict,
    perioden: list,
    vandaag: date,
    *,
    geboortedatum: date | None = None,
    loonschaal: str = "",
) -> Deel | None:
    """Salarisschatting over de uren die MyManus voor deze periode geeft."""
    jaar, maand = maand_uit_periodenaam(s.get("naam"), s.get("van"), s.get("tot")) or (s["tot"].year, s["tot"].month)
    contract = periode_op(perioden, s["tot"]) or periode_op(perioden, date(jaar, maand, 1))
    if contract is None:
        return None
    # compensationGained is de toeslag zelf, in minuten, niet de uren
    # waarover hij berekend is. Bij 50% is 300 minuten de helft van 10 uur.
    percentage = contract.avond_percentage if contract.avond_percentage > 0 else Decimal(50)
    # Pas op het eind afronden: eerst afronden gaf 9,38 in plaats van 9,375.
    minuten = Decimal(str(s.get("compensatie_minuten") or 0))
    toeslag_uren = rond_uren(minuten / Decimal(60) / (percentage / Decimal(100)))
    plusmin = s.get("plusmin_minuten")
    return deel_uit_uren(
        jaar,
        maand,
        _uren(s.get("gerealiseerd_minuten")),
        [(toeslag_uren, percentage)] if toeslag_uren > 0 else [],
        contract,
        perioden,
        verlof_uren=_uren(s.get("verlof_minuten")),
        definitief=is_afgesloten(s, vandaag),
        plusmin_manus=_uren(plusmin) if plusmin is not None else None,
        geboortedatum=geboortedatum,
        loonschaal=loonschaal,
    )


def vakantiegeld_open(delen: list[Deel], vandaag: date) -> Decimal:
    """Opbouw die nog niet bij een mei hoort die al geweest is.

    Het bedrag is een reservering. Het wordt niet bij het netto van mei
    opgeteld.
    """
    totaal = Decimal(0)
    for deel in delen:
        if mei_waarin_vakantiegeld_valt(deel.werk_jaar, deel.werk_maand) > (vandaag.year, vandaag.month):
            totaal += deel.vakantiegeld_opbouw
    return geld(totaal)


def bouw_periode(
    samenvattingen: list[dict],
    gekozen_id: int | None,
    periode_rijen: list[dict],
    vandaag: date,
    *,
    geboortedatum: date | None = None,
    loonschaal: str = "",
) -> dict:
    lijst = periodelijst(samenvattingen)
    perioden = perioden_uit_rijen(periode_rijen)
    leeg = {"heeft_perioden": bool(perioden), "periode": None, "vakantiegeld_open": Decimal(0)}
    if not lijst:
        return leeg
    s = next((x for x in lijst if x["periode_id"] == gekozen_id), None) or standaard_periode(lijst, vandaag)
    plek = lijst.index(s)
    afgesloten = is_afgesloten(s, vandaag)
    lopend = s["van"] <= vandaag <= s["tot"]
    if afgesloten:
        status, badge, klasse = "afgesloten", "afgesloten", "definitief"
    elif lopend:
        status, badge, klasse = "lopend", "lopend, verwacht", "geschat"
    elif s["tot"] < vandaag:
        status, badge, klasse = "wacht", "nog niet afgesloten", "geschat"
    else:
        status, badge, klasse = "komend", "komend, verwacht", "geschat"

    def deel(x: dict) -> Deel | None:
        return deel_voor(x, perioden, vandaag, geboortedatum=geboortedatum, loonschaal=loonschaal)

    reservering = [d for x in lijst if is_afgesloten(x, vandaag) or x is s for d in [deel(x)] if d is not None]
    plusmin = s.get("plusmin_minuten")
    return {
        **leeg,
        "periode": s["periode_id"],
        "titel": s.get("naam") or "Periode",
        "datums": datumtekst(s["van"], s["tot"]),
        "afgesloten": afgesloten,
        "status": status,
        "badge": badge,
        "badge_klasse": klasse,
        "vorige": lijst[plek - 1]["periode_id"] if plek > 0 else None,
        "volgende": lijst[plek + 1]["periode_id"] if plek + 1 < len(lijst) else None,
        # Minuten blijven minuten: het scherm toont ze als uu:mm, zoals MyManus.
        "uren": s.get("gerealiseerd_minuten") or 0,
        "plusmin": plusmin,
        "weken": [
            {"week": w.get("week"), "uren": w.get("gerealiseerd_minuten") or 0}
            for w in s.get("weken") or []
        ],
        "compensatie": s.get("compensatie_minuten") or 0,
        "toeslagen_manus": s.get("toeslagen"),
        "deel": deel(s),
        "vakantiegeld_open": vakantiegeld_open(reservering, vandaag),
    }
