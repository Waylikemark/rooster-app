"""Schrijf het rooster naar een agenda van Home Assistant zelf.

De add-on praat met Home Assistant via de Supervisor: REST op
http://supervisor/core/api en een websocket op ws://supervisor/core/websocket,
beide met SUPERVISOR_TOKEN. Daarvoor staat `homeassistant_api: true` in
config.yaml.

Afspraken lezen, en een agenda aanmaken, kan met REST. Afspraken zetten,
wijzigen en wissen kan alleen met de websocket-opdrachten die ook de
agenda in Home Assistant zelf gebruikt (calendar/event/create, update en
delete). Home Assistant kiest zelf het uid van een afspraak. Een eigen
afspraak herkennen we daarom aan een regel onderaan de beschrijving:
[rooster-app:<uid>]. Afspraken zonder die regel blijven met rust.

Een agenda aanmaken doet de add-on met de Lokale agenda (local_calendar)
van Home Assistant. Lukt dat niet, dan kies je een bestaande agenda
waarin Home Assistant afspraken mag schrijven.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from agenda import ics_voor_icloud, kern_van_ics, MARKERING
from datums import bereik_rond

log = logging.getLogger("rooster")

REST_BASIS = "http://supervisor/core/api"
WS_URL = "ws://supervisor/core/websocket"
AMSTERDAM = ZoneInfo("Europe/Amsterdam")
_MARKERING_REGEL = re.compile(r"\[rooster-app:([^\]\s]+)\]")
# Bits van supported_features van een agenda-entiteit in Home Assistant.
FEATURE_AANMAKEN, FEATURE_VERWIJDEREN, FEATURE_WIJZIGEN = 1, 2, 4


class HaFout(Exception):
    def __init__(self, bericht: str, status: int | None = None):
        super().__init__(bericht)
        self.status = status


def beschikbaar() -> bool:
    """Alleen als add-on: de Supervisor geeft die het token mee."""
    return bool(os.environ.get("SUPERVISOR_TOKEN"))


def standaard_opener(methode: str, url: str, headers: dict, body: bytes | None, timeout: float):
    verzoek = urllib.request.Request(url, data=body, headers=headers, method=methode)
    try:
        with urllib.request.urlopen(verzoek, timeout=timeout) as antwoord:
            return antwoord.status, antwoord.read()
    except urllib.error.HTTPError as fout:
        return fout.code, fout.read()
    except urllib.error.URLError as fout:
        raise HaFout("Home Assistant is niet bereikbaar. Probeer het later opnieuw.") from fout


def standaard_websocket(url: str, timeout: float):
    try:
        import websocket  # websocket-client
    except ImportError as fout:
        raise HaFout("Het onderdeel websocket-client ontbreekt. Bouw de add-on opnieuw.") from fout
    try:
        return websocket.create_connection(url, timeout=timeout)
    except Exception as fout:
        raise HaFout("Home Assistant is niet bereikbaar. Probeer het later opnieuw.") from fout


class HaClient:
    def __init__(self, token: str | None = None, opener=None, websocket=None, timeout: float = 20):
        self._token = token or os.environ.get("SUPERVISOR_TOKEN", "")
        self._opener = opener or standaard_opener
        self._maak_ws = websocket or standaard_websocket
        self._timeout = timeout
        self._ws = None
        self._id = 0

    # --- REST -----------------------------------------------------------

    def _rest(self, methode: str, pad: str, body=None):
        if not self._token:
            raise HaFout("Home Assistant geeft de add-on geen toegang. Werk de add-on bij en start hem opnieuw.")
        koppen = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
        data = json.dumps(body).encode("utf-8") if body is not None else None
        status, ruw = self._opener(methode, REST_BASIS + pad, koppen, data, self._timeout)
        if status in (401, 403):
            raise HaFout(
                "Home Assistant weigert de toegang. Werk de add-on bij, accepteer de extra toestemming "
                "en start hem opnieuw.", status)
        if status >= 400:
            raise HaFout(f"Home Assistant gaf een fout terug ({status}).", status)
        if not ruw:
            return None
        try:
            return json.loads(ruw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as fout:
            raise HaFout("Home Assistant gaf een antwoord dat niet te lezen is.") from fout

    def agendas(self) -> list[dict]:
        """Alle agenda's, met of er afspraken in gezet, gewijzigd en gewist mogen worden."""
        staten = self._rest("GET", "/states") or []
        uit = []
        for staat in staten:
            entity = str(staat.get("entity_id") or "")
            if not entity.startswith("calendar."):
                continue
            attr = staat.get("attributes") or {}
            try:
                functies = int(attr.get("supported_features") or 0)
            except (TypeError, ValueError):
                functies = 0
            schrijfbaar = bool(functies & FEATURE_AANMAKEN and functies & FEATURE_VERWIJDEREN and functies & FEATURE_WIJZIGEN)
            uit.append({
                "entity": entity,
                "naam": str(attr.get("friendly_name") or entity),
                "schrijfbaar": schrijfbaar,
            })
        uit.sort(key=lambda a: a["naam"].lower())
        return uit

    def afspraken(self, entity: str, van: date, tot: date) -> list[dict]:
        """Afspraken van van t/m tot, zoals Home Assistant ze teruggeeft."""
        begin = datetime(van.year, van.month, van.day, tzinfo=AMSTERDAM)
        einde = datetime(tot.year, tot.month, tot.day, tzinfo=AMSTERDAM) + timedelta(days=1)
        query = urllib.parse.urlencode({"start": begin.isoformat(), "end": einde.isoformat()})
        ruw = self._rest("GET", f"/calendars/{urllib.parse.quote(entity, safe='.')}?{query}") or []
        return [afspraak for afspraak in (_uit_ha(item) for item in ruw) if afspraak]

    def maak_agenda(self, naam: str) -> dict:
        """Een nieuwe Lokale agenda. Geeft {entity, naam}."""
        naam = (naam or "").strip()
        if not naam:
            raise HaFout("Geef de agenda een naam.")
        voor = {a["entity"] for a in self.agendas()}
        flow = self._rest("POST", "/config/config_entries/flow", {"handler": "local_calendar", "show_advanced_options": False})
        stappen = 0
        while isinstance(flow, dict) and flow.get("type") == "form" and stappen < 3:
            stappen += 1
            velden = {
                (veld.get("name") if isinstance(veld, dict) else None)
                for veld in (flow.get("data_schema") or [])
            }
            invoer = {"calendar_name": naam} if "calendar_name" in velden else {}
            flow = self._rest("POST", f"/config/config_entries/flow/{flow.get('flow_id')}", invoer)
        if not isinstance(flow, dict) or flow.get("type") != "create_entry":
            raise HaFout(
                "Home Assistant maakte de agenda niet aan. Maak zelf een Lokale agenda onder Instellingen, "
                "Apparaten en diensten, en kies die hier.")
        # De entiteit verschijnt een moment later.
        for _ in range(10):
            nieuw = [a for a in self.agendas() if a["entity"] not in voor]
            if nieuw:
                gelijk = [a for a in nieuw if a["naam"].strip().lower() == naam.lower()]
                return (gelijk or nieuw)[0]
            time.sleep(0.5)
        raise HaFout("De agenda is gemaakt, maar Home Assistant toont hem nog niet. Vernieuw de lijst en kies hem.")

    # --- Websocket ------------------------------------------------------

    def _verbind(self):
        if self._ws is not None:
            return self._ws
        if not self._token:
            raise HaFout("Home Assistant geeft de add-on geen toegang. Werk de add-on bij en start hem opnieuw.")
        ws = self._maak_ws(WS_URL, self._timeout)
        try:
            eerste = json.loads(ws.recv())
            if eerste.get("type") != "auth_required":
                raise HaFout("Home Assistant begon de verbinding anders dan verwacht.")
            ws.send(json.dumps({"type": "auth", "access_token": self._token}))
            antwoord = json.loads(ws.recv())
        except HaFout:
            ws.close()
            raise
        except Exception as fout:
            try:
                ws.close()
            except Exception:
                pass
            raise HaFout("De verbinding met Home Assistant is afgebroken.") from fout
        if antwoord.get("type") != "auth_ok":
            ws.close()
            raise HaFout(
                "Home Assistant weigert de toegang. Werk de add-on bij, accepteer de extra toestemming "
                "en start hem opnieuw.", 401)
        self._ws = ws
        return ws

    def _opdracht(self, soort: str, **velden) -> dict:
        ws = self._verbind()
        self._id += 1
        nummer = self._id
        try:
            ws.send(json.dumps({"id": nummer, "type": soort, **velden}))
            while True:
                antwoord = json.loads(ws.recv())
                if antwoord.get("id") == nummer and antwoord.get("type") == "result":
                    break
        except Exception as fout:
            self.sluit()
            raise HaFout("De verbinding met Home Assistant is afgebroken.") from fout
        if not antwoord.get("success"):
            fout = antwoord.get("error") or {}
            raise HaFout(f"Home Assistant weigerde dit: {fout.get('message') or 'onbekende fout'}.")
        return antwoord

    def maak_afspraak(self, entity: str, afspraak: dict) -> None:
        self._opdracht("calendar/event/create", entity_id=entity, event=_naar_ha(afspraak))

    def wijzig_afspraak(self, entity: str, uid: str, afspraak: dict) -> None:
        self._opdracht("calendar/event/update", entity_id=entity, uid=uid, event=_naar_ha(afspraak))

    def verwijder_afspraak(self, entity: str, uid: str) -> None:
        self._opdracht("calendar/event/delete", entity_id=entity, uid=uid)

    def hernoem_agenda(self, entity: str, naam: str) -> None:
        """Geef de agenda een andere naam in Home Assistant (de naam van de entiteit)."""
        self._opdracht("config/entity_registry/update", entity_id=entity, name=naam)

    def sluit(self) -> None:
        ws, self._ws = self._ws, None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass


# --- Vertalen tussen onze afspraak en die van Home Assistant -------------------

def _naar_ha(afspraak: dict) -> dict:
    """Velden voor een websocket-opdracht. Datum zonder tijd is een hele dag (einde exclusief)."""
    def waarde(moment):
        return moment.isoformat() if isinstance(moment, (date, datetime)) else str(moment)
    return {
        "summary": afspraak["titel"],
        "description": afspraak["beschrijving"],
        "dtstart": waarde(afspraak["start"]),
        "dtend": waarde(afspraak["einde"]),
    }


def _moment_uit_ics(tekst: str):
    """20261219T080000 wordt een Amsterdamse tijd, 20261219 een datum."""
    tekst = (tekst or "").strip()
    if "T" in tekst:
        return datetime.strptime(tekst[:15], "%Y%m%dT%H%M%S").replace(tzinfo=AMSTERDAM)
    return datetime.strptime(tekst[:8], "%Y%m%d").date()


def _moment_uit_ha(waarde):
    if isinstance(waarde, dict):
        waarde = waarde.get("dateTime") or waarde.get("date")
    if not waarde:
        return None
    waarde = str(waarde)
    try:
        if "T" in waarde or " " in waarde:
            moment = datetime.fromisoformat(waarde.replace("Z", "+00:00"))
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=AMSTERDAM)
            return moment.astimezone(AMSTERDAM)
        return date.fromisoformat(waarde[:10])
    except ValueError:
        return None


def _uit_ha(item: dict) -> dict | None:
    start, einde = _moment_uit_ha(item.get("start")), _moment_uit_ha(item.get("end"))
    if start is None or einde is None:
        return None
    beschrijving = str(item.get("description") or "")
    kenmerk = _MARKERING_REGEL.search(beschrijving)
    return {
        "ha_uid": str(item.get("uid") or ""),
        "titel": str(item.get("summary") or ""),
        "beschrijving": beschrijving,
        "start": start,
        "einde": einde,
        "onze_uid": kenmerk.group(1) if kenmerk else "",
        "herhaald": bool(item.get("recurrence_id") or item.get("rrule")),
    }


def zelfde(gewenst: dict, bestaand: dict) -> bool:
    """Titel, beschrijving en tijd. Witruimte aan de randen telt niet mee."""
    return (
        gewenst["titel"].strip() == bestaand["titel"].strip()
        and gewenst["beschrijving"].strip() == bestaand["beschrijving"].strip()
        and gewenst["start"] == bestaand["start"]
        and gewenst["einde"] == bestaand["einde"]
    )


def _gewenste_afspraken(opslag, kenmerk: str, van: date, tot: date) -> dict:
    """Dezelfde diensten en dezelfde verlofkeuze als bij iCloud, met de titel uit het sjabloon."""
    uit = {}
    sjabloon = opslag.icloud_titel()
    codes = {c["id"]: (c["code"], c["naam"]) for c in opslag.lees_uurcodes()}

    def toevoegen(uid: str, ics: str) -> None:
        kern = kern_van_ics(ics)
        beschrijving = kern["omschrijving"].replace(MARKERING, "").rstrip()
        beschrijving = f"{beschrijving}\n\n[rooster-app:{uid}]".lstrip("\n")
        uit[uid] = {
            "titel": kern["samenvatting"],
            "beschrijving": beschrijving,
            "start": _moment_uit_ics(kern["start"]),
            "einde": _moment_uit_ics(kern["einde"]),
        }

    for dienst in opslag.zichtbare_diensten(opslag.diensten_tussen(van, tot)):
        uid, ics = ics_voor_icloud(dienst, None, kenmerk, alarm_uren=0, titel_sjabloon=sjabloon, uurcodes=codes)
        toevoegen(uid, ics)
    for verlof in (opslag.alle_verlof() if opslag.verlof_naar_agenda() else []):
        if verlof["tot"] < van or verlof["van"] > tot:
            continue
        uid, ics = ics_voor_icloud(None, verlof, kenmerk, alarm_uren=0)
        toevoegen(uid, ics)
    return uit


# --- Synchroniseren -----------------------------------------------------------

def agenda_vastzetten(opslag, client) -> dict:
    """De agenda waarin we schrijven. Is er nog geen, dan zoeken we er een of maken we hem.

    Eerst een schrijfbare agenda met precies de gewenste naam, zodat een agenda die
    al bestaat niet dubbel wordt gemaakt. Anders een nieuwe Lokale agenda.
    """
    inst = opslag.lees_ha()
    agendas = client.agendas()
    if inst["entity"]:
        bekend = next((a for a in agendas if a["entity"] == inst["entity"]), None)
        if bekend is not None:
            if not bekend["schrijfbaar"]:
                raise HaFout(f"In de agenda {bekend['naam']} kan Home Assistant geen afspraken zetten.")
            opslag.schrijf_ha({"agenda_naam": bekend["naam"]})
            return bekend
        # De agenda is in Home Assistant verwijderd: er komt een nieuwe.
        opslag.schrijf_ha({"entity": "", "agenda_naam": ""})
        inst = opslag.lees_ha()
    naam = inst["naam"] or opslag.ha_standaardnaam()
    bestaand = next((a for a in agendas if a["schrijfbaar"] and a["naam"].strip().lower() == naam.lower()), None)
    gekozen = bestaand or client.maak_agenda(naam)
    opslag.schrijf_ha({"entity": gekozen["entity"], "agenda_naam": gekozen["naam"]})
    return gekozen


def spiegel_naar_ha(opslag, vandaag: date, client=None, opnieuw: bool = False, voortgang=None) -> dict:
    """Maak de HA-agenda gelijk aan het rooster in het sync-venster. Uit of geen add-on: niets."""
    inst = opslag.lees_ha()
    if not inst["aan"]:
        return {"gedaan": False}
    if client is None:
        if not beschikbaar():
            return {"gedaan": False}
        client = HaClient()
    van, tot = bereik_rond(vandaag)
    try:
        opslag.schrijf_ha({})  # zorgt voor een kenmerk
        agenda = agenda_vastzetten(opslag, client)
        return _spiegel(opslag, client, agenda, opslag.lees_ha()["kenmerk"], van, tot, opnieuw, voortgang)
    except HaFout as fout:
        log.info("HA-agenda mislukt (%s)", fout.status or "netwerk")
        opslag.zet_ha_status(fout=str(fout))
        return {"gedaan": False, "fout": str(fout)}
    finally:
        client.sluit()


def _spiegel(opslag, client, agenda: dict, kenmerk: str, van: date, tot: date, opnieuw: bool, voortgang) -> dict:
    entity = agenda["entity"]
    gewenst = _gewenste_afspraken(opslag, kenmerk, van, tot)
    voorvoegsel_kenmerk = f"@{kenmerk}"
    # Eén afspraak per uid van ons. Een tweede (na een mislukte ronde) gaat weg.
    eigen: dict[str, dict] = {}
    dubbel: list[dict] = []
    for afspraak in client.afspraken(entity, van, tot):
        if not afspraak["onze_uid"].endswith(voorvoegsel_kenmerk) or afspraak["herhaald"] or not afspraak["ha_uid"]:
            continue
        if afspraak["onze_uid"] in eigen:
            dubbel.append(afspraak)
        else:
            eigen[afspraak["onze_uid"]] = afspraak

    aangemaakt = bijgewerkt = verwijderd = 0
    fouten: list[str] = []
    totaal = len(gewenst) + sum(1 for uid in eigen if uid not in gewenst) + len(dubbel)
    klaar = 0
    if voortgang:
        voortgang(0, totaal)

    def stap():
        nonlocal klaar
        klaar += 1
        if voortgang:
            voortgang(klaar, totaal)

    for uid, nieuw in gewenst.items():
        bestaand = eigen.get(uid)
        try:
            if bestaand is None:
                client.maak_afspraak(entity, nieuw)
                aangemaakt += 1
            elif opnieuw or not zelfde(nieuw, bestaand):
                client.wijzig_afspraak(entity, bestaand["ha_uid"], nieuw)
                bijgewerkt += 1
        except HaFout as fout:
            if fout.status in (401, 403):
                raise
            fouten.append(str(fout))
        stap()
    for uid, bestaand in eigen.items():
        if uid in gewenst:
            continue
        try:
            client.verwijder_afspraak(entity, bestaand["ha_uid"])
            verwijderd += 1
        except HaFout as fout:
            if fout.status in (401, 403):
                raise
            fouten.append(str(fout))
        stap()
    for bestaand in dubbel:
        try:
            client.verwijder_afspraak(entity, bestaand["ha_uid"])
            verwijderd += 1
        except HaFout as fout:
            fouten.append(str(fout))
        stap()
    if voortgang:
        voortgang(totaal, totaal)

    verslag = tekst_van_verslag({
        "agenda_naam": agenda["naam"], "gewenst": len(gewenst), "gevonden": len(eigen),
        "aangemaakt": aangemaakt, "bijgewerkt": bijgewerkt, "verwijderd": verwijderd,
    })
    if fouten:
        verslag += " " + fouten[0]
    nu = datetime.now(AMSTERDAM).replace(microsecond=0).isoformat()
    opslag.zet_ha_status(verslag=verslag, fout=fouten[0] if fouten else "", laatste=nu)
    log.info(
        "HA-agenda %s: %s gewenst, %s gevonden, %s nieuw, %s bijgewerkt, %s verwijderd",
        agenda["naam"], len(gewenst), len(eigen), aangemaakt, bijgewerkt, verwijderd)
    return {
        "gedaan": True, "agenda_naam": agenda["naam"], "gewenst": len(gewenst), "gevonden": len(eigen),
        "aangemaakt": aangemaakt, "bijgewerkt": bijgewerkt, "verwijderd": verwijderd,
        "fout": fouten[0] if fouten else "",
    }


def tekst_van_verslag(verslag: dict) -> str:
    naam = verslag.get("agenda_naam") or ""
    kop = f"Home Assistant-agenda {naam}" if naam else "Home Assistant-agenda"
    return (
        f"{kop}: {verslag.get('gewenst', 0)} gewenst, {verslag.get('gevonden', 0)} gevonden, "
        f"{verslag.get('aangemaakt', 0)} nieuw, {verslag.get('bijgewerkt', 0)} bijgewerkt, "
        f"{verslag.get('verwijderd', 0)} verwijderd"
    )


def verwijder_eigen_afspraken(opslag, entity: str, client=None, voortgang=None) -> dict:
    """Haal alle afspraken van deze installatie uit één agenda, vijf jaar terug tot drie jaar vooruit."""
    client = client or HaClient()
    kenmerk = opslag.lees_ha()["kenmerk"]
    vandaag = datetime.now(AMSTERDAM).date()
    gevonden: dict[str, dict] = {}
    try:
        for jaar in range(vandaag.year - 5, vandaag.year + 4):
            for afspraak in client.afspraken(entity, date(jaar, 1, 1), date(jaar, 12, 31)):
                if kenmerk and afspraak["onze_uid"].endswith(f"@{kenmerk}") and afspraak["ha_uid"]:
                    gevonden[afspraak["ha_uid"]] = afspraak
        verwijderd = 0
        fouten: list[str] = []
        totaal = len(gevonden)
        if voortgang:
            voortgang(0, totaal)
        for nummer, ha_uid in enumerate(gevonden, start=1):
            try:
                client.verwijder_afspraak(entity, ha_uid)
                verwijderd += 1
            except HaFout as fout:
                if fout.status in (401, 403):
                    raise
                fouten.append(str(fout))
            if voortgang:
                voortgang(nummer, totaal)
        return {"gevonden": len(gevonden), "verwijderd": verwijderd, "fouten": fouten}
    finally:
        client.sluit()
