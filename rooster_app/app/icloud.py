"""Schrijf het rooster naar een bestaande iCloud-agenda via CalDAV.

Alleen afspraken met ons kenmerk worden aangeraakt. De rest van een
gedeelde gezinsagenda blijft staan, ook afspraken van een ouder script.
Die haal je zelf weg. Wissel je van agenda, dan kun je de eigen afspraken
in de vorige agenda eerst bekijken en daarna weghalen.

De aanroepen zijn vast: principal, calendar-home, de ledenlijst, een
rapport over het venster, en PUT/DELETE met ETag. Daarom volstaat de
standaardbibliotheek. Een extra pakket met native bibliotheken past niet
bij het Alpine-image.

Een calendar-query alleen is niet genoeg. iCloud kan daarin nog een
afspraak teruggeven die in de Agenda-app al weg is. De ledenlijst
(PROPFIND, Depth 1) is wat er nú in de agenda staat. Een href die daar
niet in zit, zetten we opnieuw. Een ctag of sync-token slaan we niet op
en gebruiken we niet om een ronde over te slaan: "niets veranderd" klopt
dan net niet.
"""
from __future__ import annotations

import logging
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from agenda import ics_voor_icloud, kern_van_ics, zelfde_afspraak
from wekker import met_wekkers

log = logging.getLogger("rooster")

BASIS = "https://caldav.icloud.com/"
AMSTERDAM = ZoneInfo("Europe/Amsterdam")
_MAX_OPRUIMEN = 200


class IcloudFout(Exception):
    def __init__(self, bericht: str, status: int | None = None):
        super().__init__(bericht)
        self.status = status


class _GeenAutomatischeRedirect(urllib.request.HTTPRedirectHandler):
    """urlopen volgt anders zelf, en stuurt Authorization naar de nieuwe host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def standaard_opener(methode: str, url: str, headers: dict, body: bytes | None, timeout: float):
    opener = urllib.request.build_opener(_GeenAutomatischeRedirect)
    verzoek = urllib.request.Request(url, data=body, headers=headers, method=methode)
    try:
        with opener.open(verzoek, timeout=timeout) as antwoord:
            return antwoord.status, _koppen(antwoord.headers), antwoord.read()
    except urllib.error.HTTPError as fout:
        return fout.code, _koppen(fout.headers), fout.read()
    except urllib.error.URLError as fout:
        raise IcloudFout("De iCloud-agenda is niet bereikbaar. Probeer het later opnieuw.") from fout


def _koppen(headers) -> dict:
    if headers is None:
        return {}
    return {str(sleutel): str(waarde) for sleutel, waarde in headers.items()}


def _kop(koppen: dict, naam: str) -> str | None:
    for sleutel, waarde in koppen.items():
        if sleutel.lower() == naam.lower():
            return waarde
    return None


def _icloud_url(url: str) -> bool:
    stuk = urllib.parse.urlparse(url)
    host = (stuk.hostname or "").lower()
    return stuk.scheme == "https" and (host == "icloud.com" or host.endswith(".icloud.com"))


def _lokale_naam(tag: str) -> str:
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def _tekst(element) -> str:
    return "".join(element.itertext()).strip()


def _kind(element, naam: str):
    for kind in element:
        if _lokale_naam(kind.tag) == naam:
            return kind
    return None


def _soorten(element) -> set[str]:
    return {_lokale_naam(kind.tag) for kind in element}


class IcloudClient:
    def __init__(self, email: str, wachtwoord: str, opener=None, timeout: float = 20):
        self._email = email
        self._wachtwoord = wachtwoord
        self._opener = opener or standaard_opener
        self._timeout = timeout

    def _agenda_home(self) -> str:
        principal = self._eigenschap(BASIS, "current-user-principal", diepte="0", caldav=False)
        if not principal:
            raise IcloudFout("Apple gaf geen account terug.")
        home = self._eigenschap(principal, "calendar-home-set", diepte="0", caldav=True)
        if not home:
            raise IcloudFout("Apple gaf geen agenda's terug.")
        return home

    def agenda_lijst(self) -> list[dict]:
        """Agendanamen, inclusief agenda's die met dit account gedeeld zijn."""
        home = self._agenda_home()
        antwoorden, eind = self._propfind(home, _AGENDA_VRAAG, diepte="1")
        return _agenda_namen(antwoorden, eind)

    def maak_agenda(self, naam: str) -> dict:
        """Een nieuwe, lege agenda voor afspraken (CalDAV MKCALENDAR).

        Geeft naam en adres terug zoals Apple ze daarna zelf noemt.
        """
        import secrets
        from xml.sax.saxutils import escape

        naam = (naam or "").strip()
        if not naam:
            raise IcloudFout("Geef de nieuwe agenda een naam.")
        if any(a["naam"].lower() == naam.lower() for a in self.agenda_lijst()):
            raise IcloudFout(f"Er is al een agenda met de naam {naam}.")
        home = self._agenda_home()
        url = urllib.parse.urljoin(home if home.endswith("/") else home + "/", secrets.token_hex(16).upper() + "/")
        vraag = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<c:mkcalendar xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:set><d:prop>'
            f"<d:displayname>{escape(naam)}</d:displayname>"
            '<c:supported-calendar-component-set><c:comp name="VEVENT"/></c:supported-calendar-component-set>'
            "</d:prop></d:set></c:mkcalendar>"
        )
        self._eis_icloud(url)
        status, _koppen, _ruw, _eind = self._verzoek(
            "MKCALENDAR",
            url,
            self._koppen_met({"Content-Type": "application/xml; charset=utf-8"}),
            vraag.encode("utf-8"),
        )
        if status == 405 or status == 501:
            raise IcloudFout(
                "Apple laat het aanmaken van een agenda hier niet toe. "
                "Maak de agenda in de Agenda-app en haal de lijst opnieuw op.",
                status,
            )
        self._eis_ok(status, (201, 200))
        for agenda in self.agenda_lijst():
            if _zelfde_agenda(agenda["url"], url) or agenda["naam"] == naam:
                return {"naam": agenda["naam"], "url": agenda["url"]}
        raise IcloudFout("De agenda is aangemaakt, maar staat nog niet in de lijst van Apple. Haal de lijst zo opnieuw op.")

    def agenda_info(self, agenda_url: str) -> dict:
        """Naam en adres van deze ene agenda. 404: de keuze bestaat niet meer."""
        self._eis_icloud(agenda_url)
        antwoorden, eind = self._propfind(agenda_url, _AGENDA_VRAAG, diepte="0")
        for antwoord in antwoorden:
            soorten = set(antwoord["props"].get("resourcetype", "").split())
            if "calendar" not in soorten:
                continue
            url = urllib.parse.urljoin(eind, antwoord["href"])
            if not url.endswith("/"):
                url += "/"
            return {"naam": antwoord["props"].get("displayname") or "", "url": url}
        raise IcloudFout("Die agenda is geen agenda meer.", 404)

    def afspraken(self, agenda_url: str, van: date, tot: date) -> list[dict]:
        """Afspraken in het venster die écht in deze agenda staan.

        Eerst de leden. Een calendar-query kan na verwijderen in de
        agenda-app nog de oude tekst teruggeven; zo'n href telt niet.
        Geeft het rapport niets, dan lezen we onze eigen bestanden uit de
        ledenlijst, anders lijkt de agenda leeg terwijl ze er nog staan.
        """
        self._eis_icloud(agenda_url)
        leden = self._leden(agenda_url)
        start, einde = _bereik_utc(van, tot)
        status, _koppen_antwoord, ruw, eind = self._verzoek(
            "REPORT",
            agenda_url,
            self._koppen_met({
                "Depth": "1",
                "Content-Type": "application/xml; charset=utf-8",
                # Zonder dit kan een tussenlaag het vorige rapport teruggeven.
                "Cache-Control": "no-cache",
            }),
            _rapport(start, einde),
        )
        self._eis_ok(status, (207, 200))
        # Relatieve hrefs horen bij de server die uiteindelijk antwoordde,
        # niet bij het adres van vóór een doorverwijzing.
        return _afspraken_die_er_staan(self, _afspraken_uit(ruw, eind), leden)

    def _leden(self, agenda_url: str) -> list[dict]:
        antwoorden, eind = self._propfind(agenda_url, _LEDEN_VRAAG, diepte="1")
        uit = []
        for antwoord in antwoorden:
            # Een 404 in de ledenlijst is geen afspraak die er nog staat.
            if antwoord.get("weg"):
                continue
            soorten = set(antwoord["props"].get("resourcetype", "").split())
            # De agenda zelf staat ook in het antwoord. Dat is geen afspraak.
            if soorten & {"collection", "calendar", "schedule-inbox", "schedule-outbox"}:
                continue
            href = urllib.parse.urljoin(eind, antwoord["href"])
            if not href or _norm_href(href) == _norm_href(agenda_url):
                continue
            if not _icloud_url(href):
                continue
            uit.append({"href": href, "etag": antwoord["props"].get("getetag") or None})
        return uit

    def haal(self, href: str) -> dict | None:
        self._eis_icloud(href)
        status, koppen, ruw, _eind = self._verzoek("GET", href, self._koppen_met({}), None)
        if status == 404:
            return None
        self._eis_ok(status, (200,))
        return {"href": href, "etag": _kop(koppen, "ETag"), "ics": ruw.decode("utf-8", errors="replace")}

    def schrijf(self, href: str, ics: str, etag: str | None, kenmerk: str) -> None:
        """Nieuwe afspraak met If-None-Match, bestaande met If-Match.

        Een 412 betekent dat de afspraak intussen veranderde. We kijken dan
        één keer of hij nog van ons is. Van iemand anders overschrijven we niet.
        """
        self._eis_icloud(href)
        self._zet(href, ics, etag, kenmerk, opnieuw=True)

    def verwijder(self, href: str, etag: str | None, kenmerk: str) -> None:
        if not etag:
            raise IcloudFout("Een afspraak zonder ETag wordt niet verwijderd.")
        self._eis_icloud(href)
        self._wis(href, etag, kenmerk, opnieuw=True)

    def _zet(self, href: str, ics: str, etag: str | None, kenmerk: str, opnieuw: bool) -> None:
        extra = {"Content-Type": "text/calendar; charset=utf-8"}
        if etag:
            extra["If-Match"] = etag
        else:
            extra["If-None-Match"] = "*"
        status, _koppen_antwoord, _ruw, _eind = self._verzoek(
            "PUT", href, self._koppen_met(extra), ics.encode("utf-8")
        )
        if status in (200, 201, 204):
            return
        # If-Match op een afspraak die intussen uit de agenda is, is 404.
        # De lokale herinnering aan die ETag klopt dan niet. Opnieuw zetten
        # zonder ETag, dus met If-None-Match *.
        if status == 404 and etag and opnieuw:
            self._zet(href, ics, None, kenmerk, opnieuw=False)
            return
        if status != 412 or not opnieuw:
            self._eis_ok(status, (200, 201, 204))
            return
        bestaand = self.haal(href)
        if bestaand is None:
            # GET 404: ook weg. Zelfde herstel, niet als fout laten staan.
            if etag:
                self._zet(href, ics, None, kenmerk, opnieuw=False)
                return
            raise IcloudFout("De afspraak kon niet worden gezet.", 412)
        if not van_ons(bestaand["ics"], kenmerk):
            raise IcloudFout("Er staat al een andere afspraak op dit adres. Hij blijft staan.", 412)
        self._zet(href, ics, bestaand.get("etag"), kenmerk, opnieuw=False)

    def _wis(self, href: str, etag: str, kenmerk: str, opnieuw: bool) -> None:
        status, _koppen_antwoord, _ruw, _eind = self._verzoek(
            "DELETE", href, self._koppen_met({"If-Match": etag}), None
        )
        if status in (200, 204, 404):
            return
        if status != 412 or not opnieuw:
            self._eis_ok(status, (200, 204, 404))
            return
        bestaand = self.haal(href)
        if bestaand is None:
            return
        if not van_ons(bestaand["ics"], kenmerk):
            raise IcloudFout("Die afspraak is niet van deze app. Hij blijft staan.", 412)
        if not bestaand.get("etag"):
            raise IcloudFout("De afspraak kon niet worden verwijderd.", 412)
        self._wis(href, bestaand["etag"], kenmerk, opnieuw=False)

    def _eigenschap(self, url: str, naam: str, diepte: str, caldav: bool) -> str | None:
        vraag = (_PROPFIND_CALDAV if caldav else _PROPFIND).format(naam=naam)
        antwoorden, eind = self._propfind(url, vraag, diepte)
        for antwoord in antwoorden:
            href = antwoord["props"].get(naam)
            if href:
                return urllib.parse.urljoin(eind, href)
        return None

    def _propfind(self, url: str, vraag: str, diepte: str) -> tuple[list[dict], str]:
        self._eis_icloud(url)
        status, _koppen_antwoord, ruw, eind = self._verzoek(
            "PROPFIND",
            url,
            self._koppen_met({
                "Depth": diepte,
                "Content-Type": "application/xml; charset=utf-8",
                "Cache-Control": "no-cache",
            }),
            vraag.encode("utf-8"),
        )
        self._eis_ok(status, (207, 200))
        return _multistatus(ruw), eind

    def _basis_autorisatie(self) -> str:
        import base64

        token = base64.b64encode(f"{self._email}:{self._wachtwoord}".encode("utf-8")).decode("ascii")
        return f"Basic {token}"

    def _koppen_met(self, extra: dict) -> dict:
        koppen = {
            "Authorization": self._basis_autorisatie(),
            "User-Agent": "Rooster-add-on",
        }
        koppen.update(extra)
        return koppen

    def _verzoek(self, methode: str, url: str, headers: dict, body: bytes | None, sprongen: int = 0):
        if sprongen > 5:
            raise IcloudFout("Apple stuurde te veel doorverwijzingen.")
        self._eis_icloud(url)
        # Niet de binnengekomen Authorization doorsturen. Die zetten we
        # hier opnieuw, en alleen omdat deze host nog van Apple is.
        te_sturen = {
            sleutel: waarde
            for sleutel, waarde in headers.items()
            if sleutel.lower() != "authorization"
        }
        te_sturen["Authorization"] = self._basis_autorisatie()
        status, koppen, ruw = self._opener(methode, url, te_sturen, body, self._timeout)
        if status in (301, 302, 307, 308):
            doel = _kop(koppen, "Location")
            if not doel:
                raise IcloudFout("Apple stuurde een doorverwijzing zonder adres.", status)
            zonder = {
                sleutel: waarde
                for sleutel, waarde in headers.items()
                if sleutel.lower() != "authorization"
            }
            return self._verzoek(
                methode, urllib.parse.urljoin(url, doel), zonder, body, sprongen + 1
            )
        if status == 401:
            raise IcloudFout(
                "Apple weigerde het e-mailadres of het app-wachtwoord.",
                401,
            )
        return status, koppen, ruw, url

    def _eis_icloud(self, url: str) -> None:
        if not _icloud_url(url):
            # Het app-wachtwoord gaat alleen naar Apple, ook niet via een redirect.
            raise IcloudFout("Die agenda staat niet bij iCloud.")

    def _eis_ok(self, status: int, verwacht: tuple[int, ...]) -> None:
        if status in verwacht:
            return
        if status == 401:
            raise IcloudFout(
                "Apple weigerde het e-mailadres of het app-wachtwoord.",
                401,
            )
        if status == 403:
            raise IcloudFout("Apple geeft geen toegang tot deze agenda.", 403)
        raise IcloudFout(f"De iCloud-agenda antwoordde met een fout ({status}).", status)


_PROPFIND = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:">
  <d:prop><d:{naam}/></d:prop>
</d:propfind>
"""

# calendar-home-set hoort bij CalDAV, niet bij DAV. Een DAV-naam levert niets op.
_PROPFIND_CALDAV = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:prop><c:{naam}/></d:prop>
</d:propfind>
"""

_AGENDA_VRAAG = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:prop>
    <d:resourcetype/>
    <d:displayname/>
  </d:prop>
</d:propfind>
"""

# getetag hoort bij de leden, niet bij de agendanaam. Depth 1 op de agenda
# geeft elk .ics-bestand dat er nú staat. Een sync-token vragen we niet:
# die zou een ronde kunnen overslaan op een oude "niets veranderd".
_LEDEN_VRAAG = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:">
  <d:prop>
    <d:getetag/>
    <d:resourcetype/>
  </d:prop>
</d:propfind>
"""


def _rapport(start: str, einde: str) -> bytes:
    # time-range is exclusief aan het eind en hoort in UTC, met een Z.
    # Zonder die vorm of zonder Depth: 1 antwoordt iCloud uit een cache:
    # weggehaalde afspraken komen terug, of het rapport is leeg. Het
    # venster zelf is een kalenderdag in Amsterdam; de omzetting zit in
    # de aanroep.
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:prop>
    <d:getetag/>
    <c:calendar-data/>
  </d:prop>
  <c:filter>
    <c:comp-filter name="VCALENDAR">
      <c:comp-filter name="VEVENT">
        <c:time-range start="{start}" end="{einde}"/>
      </c:comp-filter>
    </c:comp-filter>
  </c:filter>
</c:calendar-query>
"""
    return xml.encode("utf-8")


def _bereik_utc(van: date, tot: date) -> tuple[str, str]:
    start = datetime(van.year, van.month, van.day, tzinfo=AMSTERDAM).astimezone(timezone.utc)
    einde = datetime(tot.year, tot.month, tot.day, tzinfo=AMSTERDAM) + timedelta(days=1)
    einde = einde.astimezone(timezone.utc)
    return start.strftime("%Y%m%dT%H%M%SZ"), einde.strftime("%Y%m%dT%H%M%SZ")


def _parse(ruw: bytes):
    if not ruw:
        raise IcloudFout("Apple stuurde geen leesbaar antwoord.")
    try:
        return ElementTree.fromstring(ruw)
    except ElementTree.ParseError as fout:
        raise IcloudFout("Apple stuurde geen leesbaar antwoord.") from fout


def _multistatus(ruw: bytes) -> list[dict]:
    wortel = _parse(ruw)
    uit = []
    for antwoord in wortel.iter():
        if _lokale_naam(antwoord.tag) != "response":
            continue
        href_el = _kind(antwoord, "href")
        href = _tekst(href_el) if href_el is not None else ""
        # Een status direct op de response, zonder propstat, is een tombstone.
        # calendar-query kan de oude ICS er nog bij zetten nadat de Agenda-app
        # de afspraak weghaalde. Die telt niet als "staat er nog".
        status_direct = _kind(antwoord, "status")
        if status_direct is not None and "200" not in _tekst(status_direct):
            uit.append({"href": href, "props": {}, "weg": True})
            continue
        props: dict[str, str] = {}
        for propstat in antwoord:
            if _lokale_naam(propstat.tag) != "propstat":
                continue
            status_el = _kind(propstat, "status")
            if status_el is not None and "200" not in _tekst(status_el):
                continue
            prop = _kind(propstat, "prop")
            if prop is None:
                continue
            for veld in prop:
                naam = _lokale_naam(veld.tag)
                if naam == "resourcetype":
                    props["resourcetype"] = " ".join(sorted(_soorten(veld)))
                elif naam in ("current-user-principal", "calendar-home-set"):
                    genest = _kind(veld, "href")
                    if genest is not None:
                        props[naam] = _tekst(genest)
                else:
                    props[naam] = _tekst(veld)
        uit.append({"href": href, "props": props, "weg": False})
    return uit


def _agenda_namen(antwoorden: list[dict], home: str) -> list[dict]:
    gezien: dict[str, int] = {}
    uit = []
    for antwoord in antwoorden:
        soorten = set(antwoord["props"].get("resourcetype", "").split())
        if "calendar" not in soorten:
            continue
        if soorten & {"schedule-inbox", "schedule-outbox"}:
            continue
        url = urllib.parse.urljoin(home, antwoord["href"])
        if not _icloud_url(url):
            continue
        naam = antwoord["props"].get("displayname") or _laatste_stuk(url)
        gezien[naam] = gezien.get(naam, 0) + 1
        label = naam if gezien[naam] == 1 else f"{naam} ({gezien[naam]})"
        uit.append({"naam": naam, "label": label, "url": url})
    uit.sort(key=lambda agenda: agenda["label"].lower())
    return uit


def _laatste_stuk(url: str) -> str:
    pad = urllib.parse.urlparse(url).path.rstrip("/")
    return pad.rsplit("/", 1)[-1] or "Agenda"


def _afspraken_uit(ruw: bytes, agenda_url: str) -> list[dict]:
    """Alleen een VEVENT die de server nog als bestaand antwoordt.

    Een 404 of een kalenderhuls zonder afspraak komt hier niet uit. De UID
    komt uit die ICS, niet uit een lokale lijst. Een href van een andere
    agenda valt er later uit, bij het vergelijken.
    """
    uit = []
    for antwoord in _multistatus(ruw):
        if antwoord.get("weg"):
            continue
        ics = antwoord["props"].get("calendar-data") or ""
        if "BEGIN:VEVENT" not in ics:
            continue
        href = urllib.parse.urljoin(agenda_url, antwoord["href"])
        if not _icloud_url(href):
            continue
        uit.append({
            "href": href,
            "etag": antwoord["props"].get("getetag") or None,
            "ics": ics,
        })
    return uit


def van_ons(ics: str, kenmerk: str) -> bool:
    kern = kern_van_ics(ics)
    return (
        kern["uid"].startswith("rooster-app-")
        and kern["uid"].endswith(f"@{kenmerk}")
        and kern["kenmerk"] == kenmerk
    )


def van_ons_vorm(ics: str) -> bool:
    """Van deze app, ook als het kenmerk in het bestand weg is.

    UID-voorvoegsel en X-ROOSTER-APP horen bij elkaar. Een gezinsafspraak
    heeft geen van beide.
    """
    kern = kern_van_ics(ics)
    kenmerk = kern["kenmerk"]
    return bool(kenmerk) and (
        kern["uid"].startswith("rooster-app-") and kern["uid"].endswith(f"@{kenmerk}")
    )


def _kenmerk_uit_ics(ics: str) -> str | None:
    if not van_ons_vorm(ics):
        return None
    return kern_van_ics(ics)["kenmerk"] or None


def _datum_uit_veld(waarde: str) -> date | None:
    cijfers = "".join(teken for teken in waarde if teken.isdigit())
    if len(cijfers) < 8:
        return None
    try:
        return date(int(cijfers[0:4]), int(cijfers[4:6]), int(cijfers[6:8]))
    except ValueError:
        return None


def _periode_uit_kern(kern: dict) -> tuple[date, date] | None:
    start = _datum_uit_veld(kern.get("start") or "")
    einde_veld = kern.get("einde") or ""
    einde = _datum_uit_veld(einde_veld)
    if start is None or einde is None:
        return None
    cijfers = "".join(teken for teken in einde_veld if teken.isdigit())
    # Een hele dag heeft een exclusieve DTEND. Middernacht is hetzelfde:
    # de afspraak hoort niet meer bij die volgende dag.
    if len(cijfers) == 8 or einde_veld.endswith("T000000"):
        einde = einde - timedelta(days=1)
    if einde < start:
        einde = start
    return start, einde


def overlapt_venster(ics: str, van: date, tot: date) -> bool:
    periode = _periode_uit_kern(kern_van_ics(ics))
    if periode is None:
        return False
    begin, eind = periode
    return begin <= tot and eind >= van


def _norm_href(url: str) -> str:
    """Pad zonder slash op het eind, zodat een relatieve en een absolute href samenvallen."""
    return urllib.parse.unquote(urllib.parse.urlparse(url).path).rstrip("/")


def _lijkt_op_ons_bestand(href: str) -> bool:
    """Bestandsnaam die deze app zelf gekozen heeft.

    Alleen die halen we op als het rapport ze mist. Een gezinsafspraak
    heeft een andere naam en blijft ongelezen.
    """
    naam = _norm_href(href).rsplit("/", 1)[-1]
    return naam.startswith("rooster-app-") and naam.endswith(".ics")


def _afspraken_die_er_staan(client, rapport: list[dict], leden: list[dict]) -> list[dict]:
    leden_per_pad = {_norm_href(lid["href"]): lid for lid in leden}
    uit = []
    gezien = set()
    spoken = 0
    for afspraak in rapport:
        sleutel = _norm_href(afspraak["href"])
        if sleutel not in leden_per_pad:
            spoken += 1
            continue
        uit.append(afspraak)
        gezien.add(sleutel)
    if spoken:
        log.info(
            "iCloud-rapport noemde %s afspraken die niet meer in de agenda staan",
            spoken,
        )
    # Een leeg of onvolledig rapport mag onze eigen bestanden niet verbergen.
    # Die staan dan nog in de ledenlijst; zonder ze te lezen zouden we ze
    # er een tweede keer naast zetten.
    for sleutel, lid in leden_per_pad.items():
        if sleutel in gezien or not _lijkt_op_ons_bestand(lid["href"]):
            continue
        opgehaald = client.haal(lid["href"])
        if opgehaald is None:
            continue
        if not opgehaald.get("etag"):
            opgehaald["etag"] = lid.get("etag")
        uit.append(opgehaald)
    return uit


def href_voor(agenda_url: str, uid: str) -> str:
    basis = agenda_url if agenda_url.endswith("/") else agenda_url + "/"
    return basis + urllib.parse.quote(uid, safe="") + ".ics"


def spiegel_naar_icloud(opslag, vandaag: date, client=None, opnieuw: bool = False, voortgang=None) -> dict:
    """Maak de gekozen agenda gelijk aan het rooster in het sync-venster.

    Uit staat: er gaat niets naar Apple. Een fout hier mag het MyManus-rooster
    niet ongedaan maken; de melding komt op Instellingen te staan.

    opnieuw zet elke eigen afspraak nog een keer, ook als de tekst al
    gelijk lijkt. Nodig als het rapport een weggehaalde afspraak nog
    als aanwezig beschreef. Afspraken van anderen blijven staan.
    """
    inst = opslag.lees_icloud()
    if not inst["aan"]:
        return {"gedaan": False}
    if not inst["email"] or not inst["wachtwoord"]:
        return _mislukt(opslag, "Vul je Apple-id en een app-wachtwoord in.")
    if not inst["agenda_url"]:
        return _mislukt(opslag, "Kies eerst welke agenda je wilt gebruiken.")
    if client is None:
        client = IcloudClient(inst["email"], inst["wachtwoord"])
    van, tot = opslag.bereik(vandaag)
    try:
        inst = _agenda_vastzetten(opslag, client, inst)
        return _spiegel(opslag, client, inst, van, tot, inst["agenda_url"], opnieuw, voortgang)
    except IcloudFout as fout:
        log.info("iCloud-agenda mislukt (%s)", fout.status or "netwerk")
        return _mislukt(opslag, str(fout))


def _agenda_vastzetten(opslag, client, inst: dict) -> dict:
    """Schrijf naar de agenda die nu nog zo heet.

    Het adres in /data kan na een verhuizing bij Apple dood zijn. De naam
    die de server nu teruggeeft, is de naam in het verslag. Een ctag of
    een lokaal opgeslagen lijst afspraken speelt hier geen rol.
    """
    info_fn = getattr(client, "agenda_info", None)
    if info_fn is None:
        return inst
    url = inst["agenda_url"]
    try:
        info = info_fn(url)
    except IcloudFout as fout:
        if fout.status not in (404, 403):
            raise
        info = _agenda_op_naam(client, inst.get("agenda_naam") or "")
        if info is None:
            raise IcloudFout(
                "De gekozen agenda staat niet meer bij iCloud. "
                "Haal de agenda's opnieuw op en kies opnieuw."
            ) from fout
    nieuw_url = info.get("url") or url
    nieuw_naam = info.get("naam") or inst.get("agenda_naam") or ""
    if not _zelfde_agenda(nieuw_url, url) or (nieuw_naam and nieuw_naam != inst.get("agenda_naam")):
        opslag.schrijf_icloud({"agenda_url": nieuw_url, "agenda_naam": nieuw_naam})
        log.info("iCloud-agenda %s gebruikt het huidige adres", nieuw_naam or "zonder naam")
    return {**inst, "agenda_url": nieuw_url, "agenda_naam": nieuw_naam}


def _agenda_op_naam(client, naam: str) -> dict | None:
    lijst_fn = getattr(client, "agenda_lijst", None)
    if not naam or lijst_fn is None:
        return None
    treffers = [agenda for agenda in lijst_fn() if agenda.get("naam") == naam]
    if len(treffers) != 1:
        return None
    return {"naam": treffers[0]["naam"], "url": treffers[0]["url"]}


def _zelfde_agenda(links: str, rechts: str) -> bool:
    return links.rstrip("/") == rechts.rstrip("/")


def _href_in_agenda(href: str, agenda_url: str) -> bool:
    """Alleen afspraken op het gekozen adres. Een andere agenda telt niet mee."""
    pad = _norm_href(href)
    basis = _norm_href(agenda_url)
    return pad == basis or pad.startswith(basis + "/")


def _mislukt(opslag, bericht: str) -> dict:
    opslag.zet_icloud_status(fout=bericht)
    return {"gedaan": False, "fout": bericht}


def _spiegel(opslag, client, inst: dict, van: date, tot: date, agenda_url: str, opnieuw: bool = False, voortgang=None) -> dict:
    try:
        gevonden = client.afspraken(agenda_url, van, tot)
    except IcloudFout:
        raise
    # Eerst kijken wat er al staat. Een nieuw kenmerk uit een leeg bestand
    # zou anders een tweede reeks naast de bestaande diensten zetten.
    kenmerk = _kenmerk_kiezen(opslag, inst, gevonden)
    inst = {**inst, "kenmerk": kenmerk}
    # Nieuwe afspraken gaan naar het adres dat we net gecontroleerd hebben,
    # niet naar een standaardagenda en niet naar een url uit een vorige run.
    gewenst = _gewenste_afspraken(opslag, kenmerk, agenda_url, van, tot)
    # Alleen de lijst van deze run telt. Een ETag, href of hash in /data
    # zegt niets: de afspraak kan in de agenda-app zijn weggegooid.
    # Ontbreekt hij in de lijst, dan zetten we hem opnieuw met If-None-Match *.
    # Er is geen vroege return op "niets gewijzigd": een lege gewenste lijst
    # en een lege serverlijst zijn allebei een uitkomst, en de balk noemt ze.
    van_deze_app = {}
    for afspraak in gevonden:
        if not van_ons(afspraak["ics"], inst["kenmerk"]):
            continue
        if not _href_in_agenda(afspraak["href"], agenda_url):
            continue
        if not overlapt_venster(afspraak["ics"], van, tot):
            continue
        uid = kern_van_ics(afspraak["ics"])["uid"]
        van_deze_app[uid] = afspraak

    aangemaakt = bijgewerkt = verwijderd = 0
    fouten = []
    # Voor de voortgangsbalk: elke afspraak die we langs gaan is een stap.
    totaal = len(gewenst) + sum(1 for uid in van_deze_app if uid not in gewenst)
    klaar = 0
    if voortgang:
        voortgang(0, totaal)
    for uid, nieuw in gewenst.items():
        bestaand = van_deze_app.get(uid)
        if voortgang:
            voortgang(klaar, totaal)
        klaar += 1
        try:
            if bestaand is None:
                client.schrijf(nieuw["href"], nieuw["ics"], None, inst["kenmerk"])
                aangemaakt += 1
            elif opnieuw or not zelfde_afspraak(nieuw["kern"], kern_van_ics(bestaand["ics"])):
                # opnieuw overschrijft ook een afspraak die er gelijk uitziet.
                # Bestaat hij intussen niet meer, dan vangt schrijf de 404 op
                # en zet hem met If-None-Match *.
                client.schrijf(bestaand["href"], nieuw["ics"], bestaand.get("etag"), inst["kenmerk"])
                bijgewerkt += 1
        except IcloudFout as fout:
            if fout.status == 401:
                raise
            fouten.append(str(fout))
    # Wat niet meer in de ontdubbelde lijst zit, halen we weg. Dat is ook
    # een tweede afspraak die 1.3.0 zelf schreef toen de sleutel veranderde.
    # Afspraken zonder ons kenmerk blijven staan.
    for uid, bestaand in van_deze_app.items():
        if uid in gewenst:
            continue
        if voortgang:
            voortgang(klaar, totaal)
        klaar += 1
        try:
            client.verwijder(bestaand["href"], bestaand.get("etag"), inst["kenmerk"])
            verwijderd += 1
        except IcloudFout as fout:
            if fout.status == 401:
                raise
            fouten.append(str(fout))

    if voortgang:
        voortgang(totaal, totaal)
    gevonden_aantal = len(van_deze_app)
    gewenst_aantal = len(gewenst)
    naam = inst.get("agenda_naam") or ""
    verslag = tekst_van_verslag({
        "agenda_naam": naam,
        "gewenst": gewenst_aantal,
        "gevonden": gevonden_aantal,
        "aangemaakt": aangemaakt,
        "bijgewerkt": bijgewerkt,
        "verwijderd": verwijderd,
    })
    if fouten:
        verslag += " " + fouten[0]
    nu = datetime.now(AMSTERDAM).replace(microsecond=0).isoformat()
    opslag.zet_icloud_status(verslag=verslag, fout=fouten[0] if fouten else "", laatste=nu)
    log.info(
        "iCloud-agenda %s: %s gewenst, %s gevonden, %s nieuw, %s bijgewerkt, %s verwijderd",
        naam or "zonder naam",
        gewenst_aantal,
        gevonden_aantal,
        aangemaakt,
        bijgewerkt,
        verwijderd,
    )
    return {
        "gedaan": True,
        "agenda_naam": naam,
        "gewenst": gewenst_aantal,
        "gevonden": gevonden_aantal,
        "aangemaakt": aangemaakt,
        "bijgewerkt": bijgewerkt,
        "verwijderd": verwijderd,
        "fout": fouten[0] if fouten else "",
    }


def tekst_van_verslag(verslag: dict) -> str:
    """Tellingen voor de balk en voor Instellingen. Geen 'al gelijk'.

    Gewenst is het rooster in het venster. Gevonden is wat er nu van ons
    in de gekozen agenda staat. Zo is een lege gewenste lijst te onderscheiden
    van een agenda die de diensten al had.
    """
    naam = verslag.get("agenda_naam") or ""
    kop = f"Agenda {naam}" if naam else "Agenda"
    # Zonder punt. De balk en Instellingen zetten die zelf, anders wordt het '..'.
    return (
        f"{kop}: {verslag.get('gewenst', 0)} gewenst, "
        f"{verslag.get('gevonden', 0)} gevonden, "
        f"{verslag.get('aangemaakt', 0)} nieuw, "
        f"{verslag.get('bijgewerkt', 0)} bijgewerkt, "
        f"{verslag.get('verwijderd', 0)} verwijderd"
    )


def _kenmerken_in(afspraken: list[dict]) -> set[str]:
    gevonden = set()
    for afspraak in afspraken:
        kenmerk = _kenmerk_uit_ics(afspraak.get("ics") or "")
        if kenmerk:
            gevonden.add(kenmerk)
    return gevonden


def _kenmerk_kiezen(opslag, inst: dict, afspraken: list[dict]) -> str:
    """Houd het lokale kenmerk, of neem het enige kenmerk uit de agenda over.

    Meerdere kenmerken en geen treffer lokaal: niet gokken, en niets nieuws
    zetten. Anders ontstaat er een tweede reeks diensten.
    """
    import secrets

    gevonden = _kenmerken_in(afspraken)
    lokaal = inst.get("kenmerk") or ""
    if lokaal and (lokaal in gevonden or not gevonden):
        return lokaal
    if len(gevonden) == 1:
        gekozen = next(iter(gevonden))
        opslag.schrijf_icloud({"kenmerk": gekozen})
        return gekozen
    if not gevonden:
        nieuw = secrets.token_hex(8)
        opslag.schrijf_icloud({"kenmerk": nieuw})
        return nieuw
    raise IcloudFout(
        "In de agenda staan afspraken van meer dan één installatie. "
        "Er is niets nieuws gezet, zodat er geen tweede reeks ontstaat."
    )


def _dagen_met_verlof(verlof: list[dict]) -> set[date]:
    """Dagen met verlof de hele dag. Deeldagverlof telt niet: dan werk je wel."""
    uit: set[date] = set()
    for rij in verlof:
        if rij.get("gedeeltelijk") or rij.get("aangevraagd"):
            continue
        dag = rij["van"]
        while dag <= rij["tot"]:
            uit.add(dag)
            dag += timedelta(days=1)
    return uit


def _gewenste_afspraken(opslag, kenmerk: str, agenda_url: str, van: date, tot: date) -> dict:
    """Ontdubbelde diensten en verlof in het venster.

    Zelfde rijen als het maandscherm: één rij per dag en kloktijd, ook als
    de oude sleutel en de sleutel met het MyManus-id allebei in de database
    staan. Het kenmerk zit in de UID die we schrijven; het haalt geen dienst
    uit deze lijst. Een dienst buiten het venster hoort hier niet in, een
    dienst erbinnen altijd wel.
    """
    uit = {}
    sjabloon = opslag.icloud_titel()
    codes = {c["id"]: (c["code"], c["naam"]) for c in opslag.lees_uurcodes()}
    diensten = opslag.zichtbare_diensten(opslag.diensten_tussen(van, tot))
    regels = opslag.lees_wekkerregels()
    if regels:
        diensten = met_wekkers(diensten, codes, regels, _dagen_met_verlof(opslag.alle_verlof()))
    for dienst in diensten:
        uid, ics = ics_voor_icloud(
            dienst, None, kenmerk, alarm_uren=opslag.alarm_uren(),
            titel_sjabloon=sjabloon, uurcodes=codes,
        )
        uit[uid] = {"href": href_voor(agenda_url, uid), "ics": ics, "kern": kern_van_ics(ics)}
    for verlof in (opslag.alle_verlof() if opslag.verlof_naar_agenda() else []):
        if verlof["tot"] < van or verlof["van"] > tot:
            continue
        uid, ics = ics_voor_icloud(None, verlof, kenmerk, alarm_uren=opslag.alarm_uren())
        uit[uid] = {"href": href_voor(agenda_url, uid), "ics": ics, "kern": kern_van_ics(ics)}
    return uit


def verwijder_eigen_afspraken(opslag, agenda_url: str, kenmerk: str, client=None, voortgang=None) -> dict:
    """Haal alle afspraken van deze installatie uit één agenda, in alle jaren.

    Alleen afspraken met ons eigen kenmerk. Afspraken van anderen, ook van
    een andere installatie van deze add-on, blijven staan. Een fout bij één
    afspraak stopt het wissen niet; ze worden geteld en teruggegeven.
    """
    inst = opslag.lees_icloud()
    if not kenmerk:
        return {"gevonden": 0, "verwijderd": 0, "fouten": []}
    if client is None:
        client = IcloudClient(inst["email"], inst["wachtwoord"])
    dag = date.today()
    van = date(dag.year - 5, 1, 1)
    tot = date(dag.year + 3, 12, 31)
    doel = [
        a for a in client.afspraken(agenda_url, van, tot)
        if van_ons(a["ics"], kenmerk) and _href_in_agenda(a["href"], agenda_url)
    ]
    totaal = len(doel)
    verwijderd = 0
    fouten: list[str] = []
    if voortgang:
        voortgang(0, totaal)
    for i, afspraak in enumerate(doel):
        try:
            client.verwijder(afspraak["href"], afspraak.get("etag"), kenmerk)
            verwijderd += 1
        except IcloudFout as fout:
            if fout.status == 401:
                raise
            fouten.append(str(fout))
        if voortgang:
            voortgang(i + 1, totaal)
    return {"gevonden": totaal, "verwijderd": verwijderd, "fouten": fouten}


def voorbeeld_vorige_agenda(opslag, vandaag: date | None = None, client=None) -> dict:
    """Eigen afspraken in de agenda die je net hebt losgelaten. Nog niets weg."""
    inst = opslag.lees_icloud()
    vorige = opslag.lees_vorige_agenda()
    if not vorige:
        raise IcloudFout("Er is geen vorige agenda. Er is niets verwijderd.")
    if not inst["email"] or not inst["wachtwoord"]:
        raise IcloudFout("Vul eerst het e-mailadres en het app-wachtwoord in.")
    if client is None:
        client = IcloudClient(inst["email"], inst["wachtwoord"])
    dag = vandaag or date.today()
    van = date(dag.year - 2, 1, 1)
    tot = date(dag.year + 1, 12, 31)
    gevonden = client.afspraken(vorige["url"], van, tot)
    regels = []
    for afspraak in gevonden:
        if not van_ons_vorm(afspraak["ics"]):
            continue
        if not overlapt_venster(afspraak["ics"], van, tot):
            continue
        regels.append(_regel_uit(afspraak))
    totaal, gekozen = _beperk(regels)
    import secrets

    token = secrets.token_urlsafe(16)
    opslag.zet_vorige_voorbeeld({
        "token": token,
        "agenda_url": vorige["url"],
        "totaal": totaal,
        "afspraken": gekozen,
    })
    return {"token": token, "afspraken": gekozen, "totaal": totaal}


def verwijder_vorige_voorbeeld(opslag, token: str, client=None) -> dict:
    """Alleen afspraken van deze app, en alleen in de vorige agenda."""
    import secrets

    bewaard = opslag.lees_vorige_voorbeeld()
    bewaard_token = str((bewaard or {}).get("token") or "")
    if (
        not bewaard
        or not token
        or len(token) != len(bewaard_token)
        or not secrets.compare_digest(bewaard_token, token)
    ):
        raise IcloudFout("Bekijk eerst het voorbeeld. Er is niets verwijderd.")
    vorige = opslag.lees_vorige_agenda()
    if not vorige or vorige["url"] != bewaard.get("agenda_url"):
        raise IcloudFout("De vorige agenda is veranderd. Bekijk het voorbeeld opnieuw.")
    inst = opslag.lees_icloud()
    if client is None:
        client = IcloudClient(inst["email"], inst["wachtwoord"])
    verwijderd = overgeslagen = 0
    for regel in (bewaard.get("afspraken") or [])[:_MAX_OPRUIMEN]:
        href = str(regel.get("href") or "")
        if not href.startswith(vorige["url"]):
            overgeslagen += 1
            continue
        try:
            bestaand = client.haal(href)
            if bestaand is None or not van_ons_vorm(bestaand["ics"]):
                overgeslagen += 1
                continue
            client.verwijder(href, bestaand.get("etag"), inst["kenmerk"] or kern_van_ics(bestaand["ics"])["kenmerk"])
            verwijderd += 1
        except IcloudFout as fout:
            if fout.status == 401:
                raise
            overgeslagen += 1
    opslag.zet_vorige_voorbeeld(None)
    totaal = int(bewaard.get("totaal") or 0)
    if totaal <= _MAX_OPRUIMEN and overgeslagen == 0:
        opslag.zet_vorige_agenda("", "")
    return {"verwijderd": verwijderd, "overgeslagen": overgeslagen, "totaal": totaal}


def _regel_uit(afspraak: dict) -> dict:
    kern = kern_van_ics(afspraak["ics"])
    periode = _periode_uit_kern(kern)
    wanneer = ""
    if periode:
        begin, eind = periode
        wanneer = begin.isoformat() if begin == eind else f"{begin.isoformat()} – {eind.isoformat()}"
    return {
        "href": afspraak["href"],
        "titel": kern["samenvatting"] or "Afspraak",
        "wanneer": wanneer,
    }


def _beperk(regels: list[dict]) -> tuple[int, list[dict]]:
    regels.sort(key=lambda regel: (regel.get("wanneer") or "", regel.get("href") or ""))
    return len(regels), regels[:_MAX_OPRUIMEN]
