"""Van opgeslagen diensten naar wat het maandscherm laat zien.

Elke maand toont het loon van de uren die in díe maand zijn gewerkt.
De loonheffing hoort bij die maand alleen. Opgebouwd vakantiegeld blijft
een reservering en telt niet mee in het netto.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from datums import (
    dagen_in_maand,
    maand_uit_periodenaam,
    maandnaam,
    minuten_naar_klok,
    verschuif_maand,
    WEEKDAGEN,
)
from salaris import (
    Deel,
    deel_uit_uren,
    mei_waarin_vakantiegeld_valt,
    overwerk_uit_diensten,
    periode_op,
    periode_uit_dict,
    rond_uren,
    toeslag_specificatie,
    voeg_toeslagen_samen,
)
from urensaldo import jaarsaldo


def perioden_uit_rijen(rijen: list[dict]):
    return [periode_uit_dict(rij) for rij in rijen]


def _minuten_naar_uren(minuten) -> Decimal:
    return rond_uren(Decimal(str(minuten)) / Decimal(60))


def samenvatting_voor(jaar: int, maand: int, samenvattingen: list[dict]) -> dict | None:
    kandidaten = []
    for samenvatting in samenvattingen:
        if maand_uit_periodenaam(samenvatting.get("naam"), samenvatting.get("van"), samenvatting.get("tot")) == (jaar, maand):
            kandidaten.append(samenvatting)
    if not kandidaten:
        return None
    # Meerdere antwoorden voor dezelfde maand: de laatste periode-id is het
    # nieuwste overzicht dat we hebben zien langskomen.
    return max(kandidaten, key=lambda s: s.get("periode_id") or 0)


def verlofuren_in_maand(verloven: list[dict], jaar: int, maand: int, periode) -> Decimal:
    """Weekdagen in het verlof tellen als gewerkt: een vijfde van de weekuren.

    Een contract van 30 uur is dan 6 uur per vrije maandag tot en met vrijdag.
    Het weekend in een van-tot-reeks telt niet mee. Een deeltijdverlof is
    geen vrije dag: de dienst van die dag blijft zelf meetellen.
    """
    if periode.uren_per_week <= 0:
        return Decimal(0)
    per_dag = periode.uren_per_week / Decimal(5)
    eerste = date(jaar, maand, 1)
    laatste = date(jaar, maand, dagen_in_maand(jaar, maand))
    dagen = 0
    for verlof in verloven:
        if verlof.get("gedeeltelijk"):
            continue
        dag = max(verlof["van"], eerste)
        eind = min(verlof["tot"], laatste)
        while dag <= eind:
            if dag.weekday() < 5 and periode.dekt(dag):
                dagen += 1
            dag += timedelta(days=1)
    return rond_uren(per_dag * Decimal(dagen))


def ontdubbel_diensten(diensten: list[dict]) -> list[dict]:
    """Zelfde dag en dezelfde begin- en eindtijd is één dienst.

    Tot 1.3.0 was de sleutel datum, tijden en afdeling. Sindsdien is het
    datum plus het id uit MyManus. Het weekrooster en de komende diensten
    geven niet altijd hetzelfde id. Twee rijen met dezelfde kloktijd zijn
    dan één dienst. De uren, de dagen en het overwerk tellen hem één keer.
    """
    gekozen: dict[tuple, dict] = {}
    for dienst in diensten:
        sleutel = (dienst["datum"], int(dienst["start_minuten"]), int(dienst["eind_minuten"]))
        huidig = gekozen.get(sleutel)
        if huidig is None or _dienst_wint(dienst, huidig):
            gekozen[sleutel] = dienst
    return sorted(gekozen.values(), key=lambda dienst: (dienst["datum"], int(dienst["start_minuten"])))


def _soort_sleutel(uniek: str) -> int:
    tekst = uniek or ""
    if "-id-" in tekst:
        return 2
    if "-nr-" in tekst:
        return 1
    return 0


def _dienst_wint(nieuw: dict, oud: dict) -> bool:
    # Bij een gelijke sleutel wint de latere in de lijst: die is net opgehaald.
    return _soort_sleutel(nieuw.get("uniek") or "") >= _soort_sleutel(oud.get("uniek") or "")


def delen_van_maand(
    jaar: int,
    maand: int,
    diensten: list[dict],
    samenvattingen: list[dict],
    perioden: list,
    verloven: list[dict] | None = None,
    *,
    lege_meenemen: bool = False,
    geboortedatum: date | None = None,
    loonschaal: str = "",
) -> list[Deel]:
    verloven = verloven or []
    diensten = ontdubbel_diensten(diensten)
    van_deze_maand = [d for d in diensten if d["datum"].year == jaar and d["datum"].month == maand]
    samenvatting = samenvatting_voor(jaar, maand, samenvattingen)
    if samenvatting is not None:
        anker = samenvatting.get("tot") or date(jaar, maand, min(15, dagen_in_maand(jaar, maand)))
        periode = periode_op(perioden, anker) or periode_op(perioden, date(jaar, maand, 1))
        if periode is None:
            return []
        if samenvatting.get("van") and samenvatting.get("tot"):
            dagen = (samenvatting["tot"] - samenvatting["van"]).days + 1
        else:
            dagen = dagen_in_maand(jaar, maand)
        # compensationGained is de toeslag zélf, in minuten, niet de uren
        # waarover hij berekend is. Bij 50% is 300 minuten de helft van 10 uur.
        percentage = periode.avond_percentage if periode.avond_percentage > 0 else Decimal(50)
        # Pas op het eind afronden. 562,5 minuten is 9,375 uur; eerst
        # afronden gaf 9,38 en daarmee 18,76 in plaats van 18,75 (18:45).
        minuten = Decimal(str(samenvatting.get("compensatie_minuten") or 0))
        toeslag_uren = rond_uren(minuten / Decimal(60) / (percentage / Decimal(100)))
        toeslagen = [(toeslag_uren, percentage)] if toeslag_uren > 0 else []
        plusmin = samenvatting.get("plusmin_minuten")
        return [
            deel_uit_uren(
                jaar,
                maand,
                _minuten_naar_uren(samenvatting.get("gerealiseerd_minuten") or 0),
                toeslagen,
                periode,
                perioden,
                dagen=dagen,
                gewerkte_dagen=len({d["datum"] for d in van_deze_maand}),
                verlof_uren=_minuten_naar_uren(samenvatting.get("verlof_minuten") or 0),
                definitief=True,
                plusmin_manus=_minuten_naar_uren(plusmin) if plusmin is not None else None,
                geboortedatum=geboortedatum,
                loonschaal=loonschaal,
            )
        ]

    emmers: dict[int, dict] = {}
    for nummer in range(1, dagen_in_maand(jaar, maand) + 1):
        dag = date(jaar, maand, nummer)
        periode = periode_op(perioden, dag)
        if periode is None:
            continue
        emmer = emmers.setdefault(id(periode), {"periode": periode, "dagen": 0, "diensten": []})
        emmer["dagen"] += 1
    for dienst in van_deze_maand:
        periode = periode_op(perioden, dienst["datum"])
        if periode is None:
            continue
        emmers.setdefault(id(periode), {"periode": periode, "dagen": 0, "diensten": []})["diensten"].append(dienst)

    delen = []
    for emmer in emmers.values():
        if not emmer["diensten"] and not lege_meenemen:
            continue
        groepen = [
            toeslag_specificatie(
                dienst["datum"],
                dienst["start_minuten"],
                dienst["eind_minuten"],
                dienst.get("pauzes") or [],
                emmer["periode"],
            )
            for dienst in emmer["diensten"]
        ]
        totaal = sum(int(dienst["totaal_minuten"]) for dienst in emmer["diensten"])
        # Overwerk kijkt ook naar de weken rond deze maand. Alleen diensten
        # van ditzelfde contract tellen mee; dat filter zit in de functie.
        overwerk = overwerk_uit_diensten(diensten, emmer["periode"], jaar, maand)
        delen.append(
            deel_uit_uren(
                jaar,
                maand,
                _minuten_naar_uren(totaal),
                voeg_toeslagen_samen(groepen),
                emmer["periode"],
                perioden,
                dagen=emmer["dagen"],
                gewerkte_dagen=len({dienst["datum"] for dienst in emmer["diensten"]}),
                verlof_uren=verlofuren_in_maand(verloven, jaar, maand, emmer["periode"]),
                definitief=False,
                overwerk_uren=overwerk,
                geboortedatum=geboortedatum,
                loonschaal=loonschaal,
            )
        )
    return delen


def _maanden(diensten, samenvattingen, extra: set[tuple[int, int]]) -> set[tuple[int, int]]:
    maanden = set(extra)
    for dienst in diensten:
        maanden.add((dienst["datum"].year, dienst["datum"].month))
    for samenvatting in samenvattingen:
        gevonden = maand_uit_periodenaam(
            samenvatting.get("naam"), samenvatting.get("van"), samenvatting.get("tot")
        )
        if gevonden:
            maanden.add(gevonden)
    return maanden


def alle_delen(
    diensten,
    samenvattingen,
    perioden,
    middelpunt: tuple[int, int],
    verloven=None,
    *,
    geboortedatum: date | None = None,
    loonschaal: str = "",
) -> list[Deel]:
    # Alle maanden met rooster of een afsluiting, plus de maand op het scherm.
    # De oudere maanden zijn nodig voor de reservering vakantiegeld, niet
    # omdat hun loon bij deze maand hoort.
    maanden = _maanden(diensten, samenvattingen, {middelpunt})
    uit = []
    for jaar, maand in sorted(maanden):
        uit.extend(
            delen_van_maand(
                jaar,
                maand,
                diensten,
                samenvattingen,
                perioden,
                verloven,
                lege_meenemen=(jaar, maand) == middelpunt,
                geboortedatum=geboortedatum,
                loonschaal=loonschaal,
            )
        )
    return uit


def vakantiegeld_open(delen: list[Deel], vandaag: date) -> Decimal:
    """Opbouw die nog niet bij een mei hoort die al geweest is.

    Het bedrag is een reservering. Het wordt niet bij het netto van mei
    opgeteld.
    """
    totaal = Decimal(0)
    for deel in delen:
        mei = mei_waarin_vakantiegeld_valt(deel.werk_jaar, deel.werk_maand)
        if mei > (vandaag.year, vandaag.month):
            totaal += deel.vakantiegeld_opbouw
    return _geld(totaal)


def _geld(bedrag: Decimal) -> Decimal:
    from salaris import geld
    return geld(bedrag)


def _badge(werk: list[Deel]) -> tuple[str, str]:
    if werk and all(deel.definitief for deel in werk):
        return "definitief", "definitief"
    if werk and any(deel.definitief for deel in werk):
        return "deels definitief", "gemengd"
    return "gepland/geschat", "geschat"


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


def bouw_maand(
    jaar: int,
    maand: int,
    diensten: list[dict],
    verloven: list[dict],
    periode_rijen: list[dict],
    samenvattingen: list[dict],
    saldo: dict | None,
    vandaag: date,
    nu_minuten: int,
    *,
    geboortedatum: date | None = None,
    loonschaal: str = "",
) -> dict:
    perioden = perioden_uit_rijen(periode_rijen)
    delen = alle_delen(
        diensten,
        samenvattingen,
        perioden,
        (jaar, maand),
        verloven,
        geboortedatum=geboortedatum,
        loonschaal=loonschaal,
    )
    werk = [deel for deel in delen if (deel.werk_jaar, deel.werk_maand) == (jaar, maand)]
    badge, badge_klasse = _badge(werk)
    vorige = verschuif_maand(jaar, maand, -1)
    volgende = verschuif_maand(jaar, maand, 1)

    komende = []
    for dienst in diensten:
        if dienst["datum"] < vandaag:
            continue
        if dienst["datum"] == vandaag and dienst["eind_minuten"] <= nu_minuten and dienst["eind_minuten"] >= dienst["start_minuten"]:
            continue
        komende.append(dienst)
    komende.sort(key=lambda d: (d["datum"], d["start_minuten"]))

    vrije = [v for v in verloven if v["tot"] >= vandaag]
    vrije.sort(key=lambda v: v["van"])

    in_dagen = bool(saldo and saldo.get("in_dagen"))

    def _verlof_uren(sleutel, blok):
        if not saldo:
            return None
        if in_dagen:
            dagen = ((saldo.get(blok) or {}).get("eind") or {}).get("dagen")
            return None if dagen is None else Decimal(str(dagen))
        if saldo.get(sleutel) is None:
            return None
        return _minuten_naar_uren(saldo[sleutel])

    peil = None
    if saldo and saldo.get("peildatum"):
        try:
            peil = date.fromisoformat(saldo["peildatum"])
        except ValueError:
            peil = None

    return {
        "jaar": jaar,
        "maand": maand,
        "titel": maandnaam(jaar, maand),
        "badge": badge,
        "badge_klasse": badge_klasse,
        "vorige": f"{vorige[0]:04d}-{vorige[1]:02d}",
        "volgende": f"{volgende[0]:04d}-{volgende[1]:02d}",
        "werk": werk,
        "onvolledig": any(deel.onvolledig for deel in werk),
        "diensten": [dienst_kaart(d, vandaag) for d in van_maand(diensten, jaar, maand)],
        "eerstvolgende": [dienst_kaart(d, vandaag) for d in komende[:4]],
        "verlof_komt": vrije[:3],
        "verlof_nu": _verlof_uren("nu_minuten", "huidig"),
        "verlof_einde": _verlof_uren("einde_minuten", "einde"),
        "verlof_peil": peil,
        "verlof_eenheid": "dagen" if in_dagen else "uur",
        "vakantiegeld_open": vakantiegeld_open(delen, vandaag),
        "heeft_perioden": bool(perioden),
        "saldoregel": jaarsaldo(
            jaar,
            perioden,
            diensten,
            verloven,
            samenvattingen,
            vandaag,
            geboortedatum=geboortedatum,
            loonschaal=loonschaal,
        ).regel_voor(maand),
    }


def van_maand(diensten, jaar, maand):
    return sorted(
        (d for d in diensten if d["datum"].year == jaar and d["datum"].month == maand),
        key=lambda d: (d["datum"], d["start_minuten"]),
    )
