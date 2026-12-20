"""Haal rooster, periode en verlof op en bewaar ze lokaal.

Een sync loopt eens in de zoveel uur, plus als je zelf op Vernieuwen tikt.
Tussen de weken zit een korte pauze, zodat een handmatige keer niet als een
burst aankomt. Wat eerder is opgeslagen en nu buiten het venster valt, blijft
staan: daar is de lokale database voor.
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone

from agenda import afdelingscode, uid_dienst, uid_verlof

log = logging.getLogger("rooster")
from datums import (
    datum_naar_excel,
    excel_naar_datum,
    iso_week_dagen,
    weken_in_bereik,
)
import manus
from manus import ManusFout
from plusmin import lijkt_plusmin, lijkt_verlof
from verlof import weken_nodig

# Een jaar zonder afgesloten periodes. Geen storing: de lijst is dan leeg.
_GEEN_AFGESLOTEN_PERIODES = "ERR_NO_AGREED_PERIODS"


def synchroniseer(client, opslag, vandaag: date, *, pauze: float = 0.15, weken=None) -> dict:
    """Retourneert een kort verslag. Persoonsgegevens zitten er niet in."""
    gebruikersnaam, wachtwoord, bron = opslag.inloggegevens()
    if not manus.TENANT:
        raise ManusFout("Vul eerst je bedrijfsnaam (tenant) in bij de configuratie van de add-on.")
    if bron == "geen":
        raise ManusFout("Vul eerst je MyManus-gebruikersnaam en wachtwoord in.")

    verslag = {"weken": 0, "diensten": 0, "verloven": 0, "periodes": 0, "waarschuwingen": []}
    _zorg_voor_token(client, opslag, gebruikersnaam, wachtwoord)

    me = _get_opnieuw(client, "user/me", gebruikersnaam, wachtwoord, opslag)
    own = None
    if not isinstance(me, dict) or not (me.get("employeeId") or me.get("id")):
        try:
            own = _get_opnieuw(client, "user/own", gebruikersnaam, wachtwoord, opslag)
        except ManusFout as fout:
            if fout.status != 404:
                verslag["waarschuwingen"].append(str(fout))
    wie = identiteit_uit(me if isinstance(me, dict) else {}, own)
    if not wie["node_id"] or not wie["employee_id"]:
        raise ManusFout("MyManus gaf geen winkel of medewerker terug. Sync gestopt.")
    opslag.meta_set("node_id", wie["node_id"])
    opslag.meta_set("employee_id", wie["employee_id"])
    if wie["winkel"]:
        opslag.meta_set("winkel", wie["winkel"])
    if wie["functie"]:
        opslag.meta_set("functie", wie["functie"])

    van, tot = opslag.bereik(vandaag)
    if weken is None:
        weken = weken_in_bereik(van, tot)

    # Een week voorbij het rooster dat MyManus al heeft, geeft geen 404 maar
    # een fout. Die hoort niet op het scherm: er is nog niets gepubliceerd.
    # Een fout tussen weken die wél binnenkwamen is iets anders, en die
    # reden willen we wel zien.
    mislukt: list[tuple[int, int, ManusFout]] = []
    laatste_gelukt: tuple[int, int] | None = None
    for jaar, week in weken:
        pad = (
            f"node/{wie['node_id']}/employee/{wie['employee_id']}"
            f"/schedule/{jaar}/{week}/fromData"
        )
        try:
            payload = _get_opnieuw(client, pad, gebruikersnaam, wachtwoord, opslag)
        except ManusFout as fout:
            if fout.status == 404:
                continue
            mislukt.append((jaar, week, fout))
            continue
        maandag, zondag = iso_week_dagen(jaar, week)
        diensten = diensten_uit_rooster(payload, wie["winkel"])
        opslag.vervang_week(maandag, zondag, diensten)
        opslag.vervang_feestdagen(maandag, zondag, feestdagen_uit_rooster(payload))
        codes = uurcodes_uit_rooster(payload)
        if codes:
            opslag.zet_uurcodes(codes)
        verslag["weken"] += 1
        verslag["diensten"] += len(diensten)
        laatste_gelukt = (jaar, week)
        if pauze:
            time.sleep(pauze)
    for jaar, week, fout in mislukt:
        if laatste_gelukt is not None and (jaar, week) > laatste_gelukt:
            log.info(
                "Week %s van %s is nog niet gepubliceerd (%s).",
                week,
                jaar,
                fout,
            )
            continue
        verslag["waarschuwingen"].append(
            f"Week {week} van {jaar} niet opgehaald: {fout}"
        )

    try:
        komend = _get_opnieuw(
            client,
            (
                f"node/{wie['node_id']}/employee/{wie['employee_id']}"
                f"/schedule/{datum_naar_excel(vandaag)}/upcoming"
            ),
            gebruikersnaam,
            wachtwoord,
            opslag,
        )
        extra = diensten_uit_komend(komend, wie["winkel"])
        opslag.bewaar_diensten(extra)
        verslag["diensten"] += len(extra)
    except ManusFout as fout:
        if fout.status != 404:
            verslag["waarschuwingen"].append("Het komende rooster is niet opgehaald.")

    jaren = sorted({van.year, tot.year, vandaag.year})
    verloven = []
    gelukt_jaren = []
    basis = f"node/{wie['node_id']}/employee/{wie['employee_id']}"
    for jaar in jaren:
        # Het verlofboek en de aanvragen zijn twee lijsten. Alleen een jaar
        # waarvan minstens één van de twee binnen is, vervangt wat er stond.
        geboekt = _verlof_lijst(
            client, f"{basis}/vacation/{jaar}", gebruikersnaam, wachtwoord, opslag,
            verslag, f"Verlof van {jaar} niet opgehaald.",
        )
        aangevraagd = _verlof_lijst(
            client, f"{basis}/vacationrequest/{jaar}", gebruikersnaam, wachtwoord, opslag,
            verslag, f"Verlofaanvragen van {jaar} zijn niet opgehaald.",
        )
        if geboekt is None and aangevraagd is None:
            continue
        gelukt_jaren.append(jaar)
        verloven.extend(verlof_samenvoegen(geboekt, aangevraagd))
    # Alleen jaren die we echt terugkregen vervangen. Een mislukte aanroep
    # mag het verlof dat vorige keer wél binnen was niet wissen.
    if gelukt_jaren:
        opslag.vervang_verlof_van_jaren(gelukt_jaren, verloven)
        verslag["verloven"] = len(verloven)

    try:
        status = _get_opnieuw(
            client,
            f"node/{wie['node_id']}/employee/{wie['employee_id']}/vacation-status",
            gebruikersnaam,
            wachtwoord,
            opslag,
        )
        saldo = saldo_uit(status)
        if saldo:
            opslag.bewaar_verlofsaldo(saldo)
    except ManusFout as fout:
        if fout.status == 404:
            # Deze werkgever levert geen verlofsaldo. Een oud saldo zou
            # blijven staan alsof het nog klopt.
            opslag.wis_verlofsaldo()
        else:
            verslag["waarschuwingen"].append("Het verlofsaldo is niet opgehaald.")

    _haal_verlofdagen(client, opslag, basis, vandaag, gebruikersnaam, wachtwoord, verslag, pauze)

    _haal_afgesloten_periodes(
        client,
        opslag,
        wie,
        _periode_jaren(van, tot, vandaag),
        gebruikersnaam,
        wachtwoord,
        verslag,
    )

    return verslag


def _periode_jaren(van: date, tot: date, vandaag: date) -> list[int]:
    """Minstens dit jaar en vorig jaar, plus elk jaar dat het roosterbereik raakt.

    Twee maanden rooster terug is te kort voor een maand die al eerder
    dichtging. Die staat anders voor altijd op gepland.
    """
    return sorted({van.year, tot.year, vandaag.year, vandaag.year - 1})


def _haal_afgesloten_periodes(client, opslag, wie, jaren, gebruikersnaam, wachtwoord, verslag) -> None:
    """Bewaar elk afgesloten overzicht één keer, en de nieuwste elke sync.

    additionalinfo/agreedperiod-summary bestaat niet: die aanroep is altijd
    404 en leverde dus nooit een oudere maand. De ESS-module report-period-ess
    vraagt de periodes per jaar op en daarna één samenvatting per periode.
    Een afgesloten periode verandert niet meer. De nieuwste kan net dicht
    zijn, dus die halen we altijd opnieuw. Lukt dat niet, dan blijft
    lastagreedperiod-summary de terugval voor in elk geval de laatste maand.
    """
    medewerker = wie["employee_id"]
    node = wie["node_id"]
    bekend = _bekende_periode_ids(opslag)
    gevonden: dict[int, dict] = {}

    for jaar in jaren:
        pad = f"node/{node}/employee/{medewerker}/salary-period/{jaar}"
        try:
            payload = _get_opnieuw(client, pad, gebruikersnaam, wachtwoord, opslag)
        except ManusFout as fout:
            if _lege_jaarlijst(fout):
                continue
            _waarschuw(verslag, f"De afgesloten periodes van {jaar} zijn niet opgehaald.")
            continue
        for periode in periodes_uit_lijst(payload):
            gevonden[periode["periode_id"]] = periode

    nieuwste_id = _nieuwste_periode_id(
        client, medewerker, gebruikersnaam, wachtwoord, opslag, verslag, gevonden
    )
    afgesloten_tot = (gevonden.get(nieuwste_id) or {}).get("tot") if nieuwste_id is not None else None

    nodig = {pid for pid in gevonden if pid not in bekend}
    if afgesloten_tot is not None:
        opslag.markeer_komende_periodes(afgesloten_tot)
        # Een komende periode die we nog niet kenden, halen we niet binnen:
        # alleen de eerstvolgende twee tellen (hieronder).
        nodig = {pid for pid in nodig if (gevonden[pid].get("tot") or date.min) <= afgesloten_tot}
    if nieuwste_id is not None:
        nodig.add(nieuwste_id)
    if afgesloten_tot is not None:
        # Een periode die nu dicht is maar als verwachting is bewaard (of van
        # vóór 1.15.0 is, zonder vlag), nog één keer opnieuw: nu staat er het
        # echte overzicht. Daarna staat de vlag goed en blijft hij met rust.
        for samenvatting in opslag.alle_samenvattingen():
            tot = samenvatting.get("tot")
            if samenvatting.get("afgesloten") is not True and tot is not None and tot <= afgesloten_tot:
                nodig.add(int(samenvatting["periode_id"]))
        # De lopende en de volgende periode zijn een verwachting uit het
        # rooster. Die verandert met het rooster, dus elke sync opnieuw.
        open_periodes = sorted(
            (p for p in gevonden.values() if p.get("tot") and p["tot"] > afgesloten_tot),
            key=lambda p: (p["tot"], p["periode_id"]),
        )
        nodig.update(p["periode_id"] for p in open_periodes[:AANTAL_OPEN_PERIODES])

    opgehaald: set[int] = set()
    for pid in sorted(nodig, key=lambda waarde: _sorteersleutel(waarde, gevonden))[:MAX_PERIODES_PER_SYNC]:
        pad = f"additionalinfo/periodsummary/{medewerker}/{pid}"
        try:
            payload = _get_opnieuw(client, pad, gebruikersnaam, wachtwoord, opslag)
        except ManusFout as fout:
            # Alleen de code "geen periodes" is stil. Een 404 op dit adres
            # is iets anders dan een lege jaarlijst en hoort in het verslag.
            if not _geen_afgesloten_periodes(fout):
                _waarschuw(verslag, "Een periodeoverzicht is niet opgehaald.")
            continue
        opgehaald.update(_bewaar_samenvattingen(opslag, payload, verslag, afgesloten_tot))

    if nieuwste_id is not None and nieuwste_id in opgehaald:
        return
    pad = f"additionalinfo/lastagreedperiod-summary/{medewerker}"
    try:
        payload = _get_opnieuw(client, pad, gebruikersnaam, wachtwoord, opslag)
    except ManusFout as fout:
        if not _geen_afgesloten_periodes(fout):
            _waarschuw(verslag, "Een periodeoverzicht is niet opgehaald.")
        return
    _bewaar_samenvattingen(opslag, payload, verslag, afgesloten_tot or _datum_van_terugval(payload))


def _datum_van_terugval(payload):
    """lastagreedperiod-summary is per definitie afgesloten."""
    een = samenvatting_uit(payload) if isinstance(payload, dict) else None
    return (een or {}).get("tot")


def _sorteersleutel(periode_id: int, gevonden: dict[int, dict]):
    periode = gevonden.get(periode_id) or {}
    return (periode.get("tot") or date.min, periode_id)


def _bekende_periode_ids(opslag) -> set[int]:
    ids = set()
    for samenvatting in opslag.alle_samenvattingen():
        periode_id = samenvatting.get("periode_id")
        if periode_id is None:
            continue
        ids.add(int(periode_id))
    return ids


def _nieuwste_periode_id(client, medewerker, gebruikersnaam, wachtwoord, opslag, verslag, gevonden) -> int | None:
    """Id uit lastagreedperiod, anders de periode met de laatste einddatum.

    De jaarlijst staat waarschijnlijk nieuwste-eerst. Daar leunen we niet op,
    anders verversen we de verkeerde maand als de volgorde andersom is.
    """
    pad = f"additionalinfo/lastagreedperiod/{medewerker}"
    try:
        payload = _get_opnieuw(client, pad, gebruikersnaam, wachtwoord, opslag)
    except ManusFout as fout:
        if not _geen_afgesloten_periodes(fout):
            _waarschuw(verslag, "De laatst afgesloten periode is niet opgehaald.")
        payload = None
    periode = periode_uit(payload)
    if periode is not None:
        gevonden.setdefault(periode["periode_id"], periode)
        return periode["periode_id"]
    nieuwste = _nieuwste_periode(list(gevonden.values()))
    if nieuwste is None:
        return None
    return nieuwste["periode_id"]


def _waarschuw(verslag: dict, tekst: str) -> None:
    verslag["waarschuwingen"].append(tekst)
    log.warning("%s", tekst)


def _geen_afgesloten_periodes(fout: ManusFout) -> bool:
    """Alleen de herkenbare code is een leeg antwoord.

    Een 404 op een ander adres — een samenvatting, de laatste periode —
    is geen leeg jaar. Die hoort als waarschuwing in het sync-verslag.
    """
    if fout.status == 401:
        return False
    inhoud = getattr(fout, "inhoud", None)
    if not isinstance(inhoud, dict):
        return False
    detail = inhoud.get("detail")
    return isinstance(detail, dict) and detail.get("message") == _GEEN_AFGESLOTEN_PERIODES


def _lege_jaarlijst(fout: ManusFout) -> bool:
    """De lijst per jaar: 404 of de code 'geen periodes' is een leeg jaar."""
    if fout.status == 401:
        return False
    if fout.status == 404:
        return True
    return _geen_afgesloten_periodes(fout)


def _bewaar_samenvattingen(opslag, payload, verslag, afgesloten_tot=None) -> set[int]:
    """Bewaar de samenvattingen. Een periode die eindigt op of voor de laatst
    afgesloten periode is afgesloten; een latere is een verwachting."""
    ids = set()
    for samenvatting in samenvattingen_uit_antwoord(payload):
        if samenvatting.get("periode_id") is None:
            continue
        tot = samenvatting.get("tot")
        if afgesloten_tot is not None and tot is not None:
            samenvatting["afgesloten"] = tot <= afgesloten_tot
        opslag.bewaar_samenvatting(samenvatting)
        verslag["periodes"] += 1
        ids.add(int(samenvatting["periode_id"]))
    return ids


def _zorg_voor_token(client, opslag, gebruikersnaam: str, wachtwoord: str) -> None:
    """Hergebruik het token tot het bijna afloopt.

    Elke sync opnieuw inloggen is onnodig: het token blijft een tot veertien
    dagen geldig, en een wachtwoord dat om de paar uur langs de server gaat
    is een grotere kans op een blokkade dan een verlopen sessie.
    """
    token = opslag.meta_get("access_token")
    geldig_tot = opslag.meta_get("token_geldig_tot")
    if token and geldig_tot:
        try:
            tot = datetime.fromisoformat(geldig_tot)
        except ValueError:
            tot = None
        if tot is not None and tot > datetime.now(timezone.utc) + timedelta(minutes=5):
            client.token = token
            return
    _bewaar_token(opslag, client.login(gebruikersnaam, wachtwoord))


def _bewaar_token(opslag, antwoord: dict) -> None:
    seconden = int(antwoord.get("expires_in") or 12 * 3600)
    # Een paar minuten speling, zodat we niet nét op het verloopmoment starten.
    tot = datetime.now(timezone.utc) + timedelta(seconds=max(300, seconden - 300))
    opslag.meta_set("access_token", antwoord["access_token"])
    opslag.meta_set("token_geldig_tot", tot.replace(microsecond=0).isoformat())


def _get_opnieuw(client, pad: str, gebruikersnaam: str, wachtwoord: str, opslag=None):
    try:
        return client.get_json(pad)
    except ManusFout as fout:
        if fout.status != 401:
            raise
        # Een verlopen token is de normale gang van zaken, niet een storing.
        # Eén keer opnieuw inloggen en hetzelfde verzoek herhalen.
        antwoord = client.login(gebruikersnaam, wachtwoord)
        if opslag is not None:
            _bewaar_token(opslag, antwoord)
        return client.get_json(pad)


def identiteit_uit(me: dict, own=None) -> dict:
    """Winkel en medewerker uit user/me, en anders uit user/own.

    Die id's horen niet vast in de code: ze verschillen per persoon en komen
    pas na het inloggen beschikbaar.
    """
    node = me.get("nodeId")
    medewerker = me.get("employeeId") or None
    winkel = me.get("nodeName") or ""
    functie = me.get("funcName") or ""
    if not medewerker:
        bron = own
        if isinstance(bron, list) and bron:
            bron = bron[0]
        if isinstance(bron, dict):
            medewerker = bron.get("employeeId") or bron.get("id")
            node = node or bron.get("nodeId")
            winkel = winkel or bron.get("nodeName") or ""
    return {
        "node_id": node,
        "employee_id": medewerker,
        "winkel": winkel,
        "functie": functie,
    }


def _pauze_lijst(entry: dict) -> list[tuple[int, int]]:
    pauzes = []
    for pauze in entry.get("breaks") or []:
        if not isinstance(pauze, dict):
            continue
        if pauze.get("from") is None or pauze.get("to") is None:
            continue
        pauzes.append((int(pauze["from"]), int(pauze["to"])))
    return pauzes


def _naam_en_code(bron: dict, naam_sleutel: str, code_sleutel: str) -> tuple[str, str]:
    if not isinstance(bron, dict):
        return "", ""
    return str(bron.get(naam_sleutel) or ""), bron.get(code_sleutel)


def _afdeling_van(entry: dict, afdelingen: dict, afdeling_id) -> tuple[str, str]:
    """Naam en code. Het weekrooster heeft ze op de afdeling, upcoming op de regel."""
    naam, code = "", ""
    if afdeling_id is not None and str(afdeling_id) in afdelingen:
        naam, code = _naam_en_code(afdelingen[str(afdeling_id)], "name", "code")
    if entry.get("departmentName"):
        naam = entry.get("departmentName") or naam
    if entry.get("departmentCode") not in (None, ""):
        code = entry.get("departmentCode")
    return naam or "", code


def _winkel_van(entry: dict, winkels: dict, fallback: str) -> tuple[str, str]:
    """Winkelnaam uit de node, plus de winkelcode voor de notitie."""
    naam, code = fallback or "", ""
    node = entry.get("nodeId")
    if node and str(node) in winkels:
        gevonden, gevonden_code = _naam_en_code(winkels[str(node)], "name", "code")
        naam = gevonden or naam
        code = gevonden_code
    if entry.get("nodeName"):
        naam = entry.get("nodeName") or naam
    if entry.get("nodeCode") not in (None, ""):
        code = entry.get("nodeCode")
    return naam or "", "" if code is None else code


def _bron_id(entry: dict) -> str | None:
    """Id van de roosterregel, als MyManus die meestuurt.

    Weekrooster en upcoming gebruiken niet dezelfde sleutel. Beide paden
    kijken hier, anders wordt dezelfde dienst twee keer gezet.
    """
    if not isinstance(entry, dict):
        return None
    for sleutel in ("id", "entryId", "scheduleEntryId"):
        waarde = entry.get(sleutel)
        if waarde not in (None, ""):
            return str(waarde).strip()
    return None


def _dienst_uit_entry(
    datum: date,
    entry: dict,
    winkel: str,
    afdeling: str,
    afdeling_id,
    winkel_code: str = "",
    afdeling_code: str = "",
    bron_id: str | None = None,
    volgorde: int = 1,
) -> dict | None:
    if entry.get("startTime") is None or entry.get("endTime") is None:
        return None
    start = int(entry["startTime"])
    eind = int(entry["endTime"])
    totaal = entry.get("totalTime")
    if totaal is None:
        # Zonder totalTime is de dienst de kloktijd min de pauze, één keer.
        # Bij een nachtdienst (einde vóór het begin) hoort die pauze niet
        # nog een keer van het stuk na middernacht af.
        if eind >= start:
            span = eind - start
        else:
            span = (24 * 60 - start) + eind
        pauze = int(entry.get("breakTime") or 0)
        totaal = max(0, span - pauze)
    return {
        "datum": datum,
        "start_minuten": start,
        "eind_minuten": eind,
        "pauze_minuten": int(entry.get("breakTime") or 0),
        "totaal_minuten": int(totaal),
        "winkel": entry.get("nodeName") or winkel or "",
        "winkel_code": str(winkel_code or ""),
        "afdeling": entry.get("departmentName") or afdeling or "",
        "afdeling_code": afdelingscode(afdeling_code),
        "afdeling_id": int(afdeling_id) if afdeling_id not in (None, "") else None,
        "pauzes": _pauze_lijst(entry),
        "uniek": uid_dienst(datum, bron_id, volgorde),
        "uurcode_id": int(entry["hourCodeId"]) if str(entry.get("hourCodeId") or "").isdigit() else None,
        "aanwezig": None if entry.get("isPresence") is None else int(bool(entry.get("isPresence"))),
    }


def uurcodes_uit_rooster(payload) -> list[dict]:
    """De codes met omschrijving uit MyManus, en of ze als aanwezigheid gelden."""
    if not isinstance(payload, dict):
        return []
    aanwezig = {int(x) for x in payload.get("presenceCodes") or [] if str(x).isdigit()}
    uit = []
    for sleutel, c in (payload.get("hourCodes") or {}).items():
        if isinstance(c, dict) and str(sleutel).isdigit():
            uit.append({
                "id": int(sleutel), "code": str(c.get("code") or ""),
                "naam": str(c.get("name") or ""), "aanwezig": int(sleutel) in aanwezig,
            })
    return uit


def feestdagen_uit_rooster(payload) -> list[date]:
    """Dagen waarop MyManus een feestdag meegeeft. Een naam stuurt MyManus niet mee."""
    if not isinstance(payload, dict):
        return []
    uit = []
    for dag in payload.get("schedule") or []:
        if isinstance(dag, dict) and dag.get("holiday"):
            datum = excel_naar_datum(dag.get("date"))
            if datum is not None:
                uit.append(datum)
    return uit


def diensten_uit_rooster(payload, winkel_fallback: str = "") -> list[dict]:
    if not isinstance(payload, dict):
        return []
    afdelingen = payload.get("departments") or {}
    winkels = payload.get("nodes") or {}
    uit = []
    for dag in payload.get("schedule") or []:
        if not isinstance(dag, dict):
            continue
        datum = excel_naar_datum(dag.get("date"))
        if datum is None:
            continue
        uit.extend(_diensten_op_dag(
            datum, dag.get("entries") or [], winkel_fallback, afdelingen, winkels
        ))
    return uit


def diensten_uit_komend(payload, winkel_fallback: str = "") -> list[dict]:
    if not isinstance(payload, dict):
        return []
    uit = []
    for sleutel, entries in payload.items():
        if not str(sleutel).isdigit() or not isinstance(entries, list):
            continue
        datum = excel_naar_datum(int(sleutel))
        if datum is None:
            continue
        uit.extend(_diensten_op_dag(datum, entries, winkel_fallback, {}, {}))
    return uit


def _diensten_op_dag(datum, entries, winkel_fallback, afdelingen, winkels) -> list[dict]:
    """Volgorde telt alleen de diensten zonder id, in de volgorde van de API."""
    uit = []
    zonder_id = 0
    gezien: dict[str, int] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("startTime") is None or entry.get("endTime") is None:
            continue
        bron = _bron_id(entry)
        if bron:
            # Geeft MyManus twee regels op één dag hetzelfde id, dan krijgt de tweede
            # een eigen sleutel. Anders overschrijft hij de eerste.
            gezien[bron] = gezien.get(bron, 0) + 1
            if gezien[bron] > 1:
                bron = f"{bron}-{gezien[bron]}"
            volgorde = 1
        else:
            zonder_id += 1
            volgorde = zonder_id
        afdeling_id = entry.get("departmentId")
        afdeling, afdeling_code = _afdeling_van(entry, afdelingen, afdeling_id)
        winkel, winkel_code = _winkel_van(entry, winkels, winkel_fallback)
        dienst = _dienst_uit_entry(
            datum,
            entry,
            winkel,
            afdeling,
            afdeling_id,
            winkel_code,
            afdeling_code,
            bron,
            volgorde,
        )
        if dienst:
            uit.append(dienst)
    return uit


# Per sync hooguit zoveel weken extra: de eerste keer duurt het zo hooguit een
# paar keer synchroniseren, en een sync blijft kort.
MAX_VERLOFWEKEN = 25

# De lopende en de volgende periode worden elke sync opnieuw opgehaald.
AANTAL_OPEN_PERIODES = 2
MAX_PERIODES_PER_SYNC = 20


def verlofdagen_uit_rooster(payload) -> dict[str, int | None]:
    """{datum: minuten} van de dagen waarop het rooster verlof zegt.

    Op een verlofdag staan in het rooster de uren die je die dag had moeten
    werken; die gaan van het verlof af. Een dag waarop maar een deel verlof is,
    geeft None: daar is niet te zien welk deel van de uren verlof is.
    """
    uit: dict[str, int | None] = {}
    dagen = payload.get("schedule") if isinstance(payload, dict) else None
    for dag in dagen or []:
        if not isinstance(dag, dict):
            continue
        datum = excel_naar_datum(dag.get("date"))
        verlof = [v for v in (dag.get("vacation") or []) if isinstance(v, dict)]
        if datum is None or not verlof:
            continue
        if any(v.get("isPartial") for v in verlof):
            uit[datum.isoformat()] = None
            continue
        totaal = 0
        for entry in dag.get("entries") or []:
            minuten = _minuten_getal(entry.get("totalTime")) if isinstance(entry, dict) else None
            totaal += minuten or 0
        uit[datum.isoformat()] = int(totaal)
    return uit


def _haal_verlofdagen(client, opslag, basis, vandaag, gebruikersnaam, wachtwoord, verslag, pauze=0.15) -> None:
    """Haal het rooster van afgelopen verlofweken één keer op.

    MyManus zet geen uren bij een verlofregel, maar het rooster wel bij elke
    verlofdag. Een voorbije week verandert niet meer, dus hij wordt bewaard
    en niet opnieuw opgehaald.
    """
    saldo = opslag.lees_verlofsaldo() or {}
    try:
        vanaf = date.fromisoformat(saldo.get("jaar_van") or "")
    except ValueError:
        vanaf = date(vandaag.year, 1, 1)
    bewaard = opslag.lees_verlofdagen()
    dagen, klaar = bewaard["dagen"], set(bewaard["klaar"])
    nodig = [
        (jaar, week) for jaar, week in weken_nodig(opslag.alle_verlof(), vanaf, vandaag)
        if f"{jaar}-{week:02d}" not in klaar
    ][:MAX_VERLOFWEKEN]
    if not nodig:
        return
    veranderd = False
    for jaar, week in nodig:
        pad = f"{basis}/schedule/{jaar}/{week}/fromData"
        try:
            payload = _get_opnieuw(client, pad, gebruikersnaam, wachtwoord, opslag)
        except ManusFout as fout:
            if fout.status == 404:
                continue
            _waarschuw(verslag, "De uren van het opgenomen verlof zijn niet allemaal opgehaald.")
            break
        maandag, zondag = iso_week_dagen(jaar, week)
        for sleutel in [k for k in dagen if maandag.isoformat() <= k <= zondag.isoformat()]:
            del dagen[sleutel]
        dagen.update(verlofdagen_uit_rooster(payload))
        klaar.add(f"{jaar}-{week:02d}")
        veranderd = True
        if pauze:
            time.sleep(pauze)
    if veranderd:
        opslag.bewaar_verlofdagen(dagen, list(klaar))


def _verlof_lijst(client, pad, gebruikersnaam, wachtwoord, opslag, verslag, melding):
    """De lijst, of None als de aanroep mislukte.

    404 is 'dit jaar is er niets', geen fout. Dan blijft de andere bron
    (verlofboek of aanvraag) wél meetellen.
    """
    try:
        return _get_opnieuw(client, pad, gebruikersnaam, wachtwoord, opslag)
    except ManusFout as fout:
        if fout.status != 404:
            verslag["waarschuwingen"].append(melding)
        return None


def verlof_samenvoegen(geboekt, aangevraagd) -> list[dict]:
    """Verlofboek en aanvragen, één keer per MyManus-id.

    Het geboekte verlof wint van een aanvraag met hetzelfde id, behalve als
    alleen de aanvraag al goedgekeurd is en het boek nog 'aangevraagd' zegt.
    """
    gekozen: dict[str, dict] = {}
    zonder_id = []
    for bron in (geboekt, aangevraagd):
        if bron is None:
            continue
        for verlof in verlof_uit_lijst(bron):
            sleutel = verlof.get("bron_id")
            if not sleutel:
                zonder_id.append(verlof)
                continue
            huidig = gekozen.get(sleutel)
            if huidig is None or (huidig.get("aangevraagd") and not verlof.get("aangevraagd")):
                gekozen[sleutel] = verlof
    uit = list(gekozen.values()) + zonder_id
    uit.sort(key=lambda verlof: (verlof["van"], verlof["tot"], verlof.get("bron_id") or ""))
    return uit


def verlof_uit_lijst(payload) -> list[dict]:
    if isinstance(payload, dict):
        payload = (
            payload.get("entries")
            or payload.get("items")
            or payload.get("vacations")
            or payload.get("requests")
            or []
        )
    if not isinstance(payload, list):
        return []
    uit = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        if _afgewezen(item):
            continue
        van = _verlof_datum(item, "fromDate", "fromDateTime")
        tot = _verlof_datum(item, "toDate", "toDateTime") or van
        if van is None or tot is None:
            continue
        if tot < van:
            van, tot = tot, van
        code = item.get("abbr") or ""
        bron_id = _verlof_id(item)
        tijden = _verlof_tijden(item)
        eigen = (item.get("description") or "").strip()
        if eigen == "Verlof (handmatige invoer)":
            eigen = ""
        uit.append({
            "van": van,
            "tot": tot,
            "code": code,
            "omschrijving": eigen,
            "memo": (item.get("memo") or "").strip(),
            "soort": (item.get("hcodeDescription") or "").strip(),
            "gedeeltelijk": tijden is not None,
            "van_minuten": None if tijden is None else tijden[0],
            "tot_minuten": None if tijden is None else tijden[1],
            "aangevraagd": _aangevraagd(item),
            "uren_minuten": _verlof_minuten(item),
            "bron_id": bron_id,
            "uniek": uid_verlof(van, tot, code, bron_id),
        })
    return uit


def _verlof_minuten(item: dict):
    """Uren op dit verlof, in minuten, of None als MyManus ze niet stuurde.

    totalTime en hours zijn minuten, hetzelfde als bij een dienst en bij
    het verlofsaldo. Een los getal 6 is dan zes minuten, niet zes uur.
    """
    for sleutel in ("totalTime", "hours", "duration", "minutes"):
        if sleutel not in item or item[sleutel] in (None, ""):
            continue
        minuten = _minuten_getal(item[sleutel])
        if minuten is None or minuten < 0:
            continue
        return minuten
    return None


def _verlof_id(item: dict) -> str | None:
    waarde = item.get("id")
    if waarde in (None, ""):
        return None
    return str(waarde).strip()


def _afgewezen(item: dict) -> bool:
    notitie = item.get("rejectionNote")
    return notitie is not None and str(notitie).strip() != ""


def _aangevraagd(item: dict) -> bool:
    """processed false is nog in behandeling. Geen veld betekent geboekt."""
    if _afgewezen(item):
        return False
    verwerkt = item.get("processed")
    if verwerkt is False or verwerkt == 0:
        return True
    if isinstance(verwerkt, str) and verwerkt.strip().lower() in ("false", "0", "nee"):
        return True
    return False


def _verlof_datum(item: dict, sleutel: str, tijd_sleutel: str):
    ruw = item.get(sleutel)
    dag = excel_naar_datum(ruw)
    if dag is None and isinstance(ruw, str) and len(ruw) >= 10 and ruw[4] == "-":
        try:
            dag = date.fromisoformat(ruw[:10])
        except ValueError:
            dag = None
    if dag is None:
        dag = _datum_uit_tekst(item.get(tijd_sleutel))
    return dag


def _datum_uit_tekst(waarde) -> date | None:
    if not isinstance(waarde, str) or len(waarde) < 10 or waarde[4] != "-":
        return None
    try:
        return date.fromisoformat(waarde[:10])
    except ValueError:
        return None


def _klok_uit_tekst(waarde) -> int | None:
    if not isinstance(waarde, str) or "T" not in waarde:
        return None
    tijd = waarde.split("T", 1)[1]
    stuk = tijd[:8]
    delen = stuk.split(":")
    if len(delen) < 2:
        return None
    try:
        uur = int(delen[0])
        minuut = int(delen[1])
    except ValueError:
        return None
    totaal = uur * 60 + minuut
    if totaal < 0 or totaal > 23 * 60 + 59:
        return None
    return totaal


def _minuten_veld(item: dict, sleutel: str) -> int | None:
    waarde = item.get(sleutel)
    if waarde is None or waarde == "":
        return None
    try:
        minuten = int(waarde)
    except (TypeError, ValueError):
        return None
    if minuten < 0 or minuten > 23 * 60 + 59:
        return None
    return minuten


def _verlof_tijden(item: dict) -> tuple[int, int] | None:
    """Kloktijden, of None als het een hele dag is.

    fromTime/toTime gaan voor de tijd in fromDateTime/toDateTime. Ontbreekt
    het begin, dan is het 00:00. Ontbreekt het eind, dan is het 23:59.
    00:00 tot 23:59 zonder expliciete tijd blijft een hele dag.
    """
    start = _minuten_veld(item, "fromTime")
    eind = _minuten_veld(item, "toTime")
    start_dt = _klok_uit_tekst(item.get("fromDateTime"))
    eind_dt = _klok_uit_tekst(item.get("toDateTime"))
    expliciet = start is not None or eind is not None
    afwijkend = (start_dt not in (None, 0)) or (eind_dt not in (None, 23 * 60 + 59))
    if not expliciet and not afwijkend:
        return None
    van = start if start is not None else (start_dt if start_dt is not None else 0)
    tot = eind if eind is not None else (eind_dt if eind_dt is not None else 23 * 60 + 59)
    return van, tot


_SALDOVELDEN = {
    "start": "start",
    "cutOff": "verval",
    "holidayEntitlement": "recht",
    "used": "gebruikt",
    "corrections": "correcties",
    "end": "eind",
}


def _getal(waarde, cijfers: int | None = None):
    if isinstance(waarde, bool) or not isinstance(waarde, (int, float)):
        return None
    return round(float(waarde), cijfers) if cijfers is not None else float(waarde)


def _saldoblok(blok) -> dict | None:
    """Eén saldoblok van MyManus: start, verval, recht, gebruikt, correcties, eind.

    Het veld heet hours, maar de waarde is minuten: 1800 is 30 uur, en het
    rooster doet hetzelfde met totalTime. Dagen staan er los naast.
    """
    if not isinstance(blok, dict):
        return None
    uit: dict = {}
    for bron, naam in _SALDOVELDEN.items():
        waarde = blok.get(bron)
        if isinstance(waarde, dict):
            uit[naam] = {
                "minuten": _getal(waarde.get("hours")),
                "dagen": _getal(waarde.get("days"), 2),
            }
    if not uit:
        return None
    if isinstance(blok.get("name"), str) and blok["name"].strip():
        uit["naam"] = blok["name"].strip()
    return uit


def _rekeningen(huidig, einde) -> list[dict]:
    huidig = huidig if isinstance(huidig, dict) else {}
    einde = einde if isinstance(einde, dict) else {}

    def sleutel(waarde):
        try:
            return (0, int(waarde))
        except (TypeError, ValueError):
            return (1, str(waarde))

    uit = []
    for sleutel_id in sorted(set(huidig) | set(einde), key=sleutel):
        nu, straks = _saldoblok(huidig.get(sleutel_id)), _saldoblok(einde.get(sleutel_id))
        if nu is None and straks is None:
            continue
        naam = (nu or {}).get("naam") or (straks or {}).get("naam") or str(sleutel_id)
        uit.append({"id": str(sleutel_id), "naam": naam, "huidig": nu, "einde": straks})
    return uit


def saldo_uit(payload) -> dict | None:
    """Het verlofsaldo van MyManus, zonder persoonsgegevens.

    nu_minuten en einde_minuten blijven bestaan voor het maandscherm.
    Alles wat MyManus erbij zet, gaat mee: de peildatum, het verlofjaar,
    of het in dagen is, en elke rekening apart.
    """
    if not isinstance(payload, dict):
        return None
    huidig = _saldoblok(payload.get("currentSumBalance"))
    einde = _saldoblok(payload.get("endSumBalance"))

    def eind(blok, sleutel):
        waarde = ((blok or {}).get(sleutel) or {}).get("minuten")
        return waarde

    peil = excel_naar_datum(payload.get("calculatedTo"))
    start = excel_naar_datum(payload.get("vacationYearStart"))
    tot = excel_naar_datum(payload.get("vacationYearEnd"))
    return {
        "nu_minuten": eind(huidig, "eind"),
        "einde_minuten": eind(einde, "eind"),
        "opbouw_minuten": eind(einde, "recht"),
        "opgenomen_minuten": eind(einde, "gebruikt"),
        "peildatum": peil.isoformat() if peil else None,
        "jaar_van": start.isoformat() if start else None,
        "jaar_tot": tot.isoformat() if tot else None,
        "in_dagen": bool(payload.get("inDays")),
        "niet_berekend": bool(payload.get("notCalculated")),
        "huidig": huidig,
        "einde": einde,
        "rekeningen": _rekeningen(payload.get("currentBalances"), payload.get("endBalances")),
    }


def periode_uit(payload) -> dict | None:
    """Eén afgesloten periode uit de jaarlijst of uit lastagreedperiod."""
    if not isinstance(payload, dict) or payload.get("id") is None:
        return None
    try:
        periode_id = int(payload["id"])
    except (TypeError, ValueError):
        return None
    jaar = payload.get("year")
    try:
        jaar = int(jaar) if jaar is not None else None
    except (TypeError, ValueError):
        jaar = None
    return {
        "periode_id": periode_id,
        "naam": payload.get("name") or "",
        "van": excel_naar_datum(payload.get("fromDate")),
        "tot": excel_naar_datum(payload.get("toDate")),
        "jaar": jaar,
    }


def periodes_uit_lijst(payload) -> list[dict]:
    if not isinstance(payload, list):
        return []
    uit = []
    gezien = set()
    for item in payload:
        periode = periode_uit(item)
        if periode is None or periode["periode_id"] in gezien:
            continue
        gezien.add(periode["periode_id"])
        uit.append(periode)
    return uit


def _nieuwste_periode(periodes: list[dict]) -> dict | None:
    if not periodes:
        return None
    return max(
        periodes,
        key=lambda periode: (periode.get("tot") or date.min, periode["periode_id"]),
    )


def _minuten_getal(waarde):
    """Een urenveld uit MyManus, in minuten.

    realizedHours en plusMinusGained zijn kale getallen. Een balans kan
    hetzelfde getal in een dict stoppen onder hours. Dat veld heet hours,
    maar de waarde is minuten, net als bij het verlofsaldo.
    """
    if waarde is None or waarde == "":
        return None
    if isinstance(waarde, bool):
        return None
    if isinstance(waarde, dict):
        if "hours" in waarde:
            return _minuten_getal(waarde.get("hours"))
        if "minutes" in waarde:
            return _minuten_getal(waarde.get("minutes"))
        return None
    try:
        return float(waarde)
    except (TypeError, ValueError):
        return None


def _lijkt_plusmin(naam: str) -> bool:
    return lijkt_plusmin(naam)


def _lijkt_verlof(naam: str) -> bool:
    return lijkt_verlof(naam)


def balans_uit_lijst(balances) -> tuple[float | None, float | None]:
    """Begin- en eindsaldo uit balances[], in minuten.

    Staan er meerdere saldi in, dan alleen het plus/min-saldo. Eén saldo
    zonder herkenbare naam gebruiken we wel. Een lijst die alleen verlof
    is, niet: dat is een ander saldo. De ruwe lijst zelf bewaren we niet.
    """
    if not isinstance(balances, list):
        return None, None
    kandidaten = []
    for item in balances:
        if not isinstance(item, dict):
            continue
        begin = _minuten_getal(item.get("beginBalance"))
        eind = _minuten_getal(item.get("endBalance"))
        if begin is None and eind is None:
            continue
        naam = str(item.get("name") or item.get("description") or "")
        kandidaten.append((naam, begin, eind))
    if not kandidaten:
        return None, None
    passende = [kandidaat for kandidaat in kandidaten if _lijkt_plusmin(kandidaat[0])]
    if passende:
        gekozen = passende[-1]
    elif len(kandidaten) == 1 and not _lijkt_verlof(kandidaten[0][0]):
        gekozen = kandidaten[0]
    else:
        return None, None
    return gekozen[1], gekozen[2]


def weken_uit_lijst(weeks) -> list[dict]:
    """De weken van een periode: weeknummer, uren en toeslag, in minuten."""
    uit = []
    for week in weeks if isinstance(weeks, list) else []:
        if not isinstance(week, dict) or week.get("weekId") is None:
            continue
        uit.append({
            "week": week.get("weekId"),
            "gerealiseerd_minuten": _minuten_getal(week.get("realization")) or 0,
            "compensatie_minuten": _minuten_getal(week.get("compensation")) or 0,
        })
    return uit


def saldi_uit_lijst(balances) -> list[dict]:
    """Alle saldi van een periode, met de naam van MyManus, in minuten."""
    uit = []
    for item in balances if isinstance(balances, list) else []:
        if not isinstance(item, dict):
            continue
        naam = str(item.get("name") or item.get("description") or "").strip()
        begin = _minuten_getal(item.get("beginBalance"))
        eind = _minuten_getal(item.get("endBalance"))
        if not naam or (begin is None and eind is None):
            continue
        uit.append({"naam": naam, "begin_minuten": begin, "eind_minuten": eind})
    return uit


def samenvatting_uit(payload) -> dict | None:
    if not isinstance(payload, dict) or "selectedPeriod" not in payload:
        return None
    gekozen = payload.get("selectedPeriod") or {}
    if not isinstance(gekozen, dict):
        return None
    begin, eind = balans_uit_lijst(payload.get("balances"))
    return {
        "weken": weken_uit_lijst(payload.get("weeks")),
        "saldi": saldi_uit_lijst(payload.get("balances")),
        "periode_id": gekozen.get("id"),
        "naam": gekozen.get("name") or "",
        "van": excel_naar_datum(gekozen.get("fromDate")),
        "tot": excel_naar_datum(gekozen.get("toDate")),
        "jaar": gekozen.get("year"),
        "gerealiseerd_minuten": payload.get("realizedHours") or 0,
        "compensatie_minuten": payload.get("compensationGained") or 0,
        "plusmin_minuten": payload.get("plusMinusGained"),
        "verlof_minuten": payload.get("vacationUsed") or 0,
        "toeslagen": payload.get("allowances"),
        "manus_begin_minuten": begin,
        "manus_eind_minuten": eind,
    }


def samenvattingen_uit_antwoord(payload) -> list[dict]:
    if isinstance(payload, list):
        return [s for item in payload if (s := samenvatting_uit(item))]
    een = samenvatting_uit(payload)
    if een:
        return [een]
    if isinstance(payload, dict):
        uit = []
        for waarde in payload.values():
            gevonden = samenvatting_uit(waarde)
            if gevonden:
                uit.append(gevonden)
        return uit
    return []
