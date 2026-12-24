"""Schrijf it schedule to one bestaande iCloud-calendar via CalDAV.

Alleen events met ours marker worden aangeraakt. De rest first_day one
gedeelde gezinsagenda blijft stay, ook events first_day one ouder script.
Die haal je zelf removed. Wissel je first_day calendar, dan kun je de own events
in de previous calendar first bekijken en daarna weghalen.

De calls zijn fixed: principal, calendar-home, de ledenlijst, one
query_report over it window, en PUT/DELETE met ETag. Daarom volstaat de
standaardbibliotheek. Een extra pakket met native bibliotheken past not
bij it Alpine-image.

Een calendar-query only is not genoeg. iCloud kan daarin still one
event teruggeven that in de Agenda-app al removed is. De ledenlijst
(PROPFIND, Depth 1) is wat there nú in de calendar connection_state. Een href that daar
not in zit, zetten we again. Een ctag or sync-token slaan we not on
en gebruiken we not om one ronde over to slaan: "niets changed" klopt
dan net not.
"""
from __future__ import annotations

import logging
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ics import ics_for_icloud, core_of_ics, same_event
from alarm import with_alarms

log = logging.getLogger("rooster")

BASE = "https://caldav.icloud.com/"
AMSTERDAM = ZoneInfo("Europe/Amsterdam")
_MAX_CLEANUP = 200


class IcloudError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class _NoneAutomaticRedirect(urllib.request.HTTPRedirectHandler):
    """urlopen volgt anders zelf, en stuurt Authorization naar de nieuwe host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def default_opener(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
    opener = urllib.request.build_opener(_NoneAutomaticRedirect)
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with opener.open(req, timeout=timeout) as answer:
            return answer.status, _response_headers(answer.headers), answer.read()
    except urllib.error.HTTPError as error:
        return error.code, _response_headers(error.headers), error.read()
    except urllib.error.URLError as error:
        raise IcloudError("De iCloud-agenda is niet bereikbaar. Probeer het later opnieuw.") from error


def _response_headers(headers) -> dict:
    if headers is None:
        return {}
    return {str(key): str(value) for key, value in headers.items()}


def _header(response_headers: dict, name: str) -> str | None:
    for key, value in response_headers.items():
        if key.lower() == name.lower():
            return value
    return None


def _icloud_url(url: str) -> bool:
    piece = urllib.parse.urlparse(url)
    host = (piece.hostname or "").lower()
    return piece.scheme == "https" and (host == "icloud.com" or host.endswith(".icloud.com"))


def _local_name(tag: str) -> str:
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def _text(element) -> str:
    return "".join(element.itertext()).strip()


def _kind(element, name: str):
    for kind in element:
        if _local_name(kind.tag) == name:
            return kind
    return None


def _kinds(element) -> set[str]:
    return {_local_name(kind.tag) for kind in element}


class IcloudClient:
    def __init__(self, email: str, password: str, opener=None, timeout: float = 20):
        self._email = email
        self._password = password
        self._opener = opener or default_opener
        self._timeout = timeout

    def _calendar_home(self) -> str:
        principal = self._attribute(BASE, "current-user-principal", depth="0", caldav=False)
        if not principal:
            raise IcloudError("Apple gaf geen account terug.")
        home = self._attribute(principal, "calendar-home-set", depth="0", caldav=True)
        if not home:
            raise IcloudError("Apple gaf geen agenda's terug.")
        return home

    def calendar_listing(self) -> list[dict]:
        """Agendanamen, inclusief agenda's die met dit account gedeeld zijn."""
        home = self._calendar_home()
        answers, end = self._propfind(home, _CALENDAR_QUERY, depth="1")
        return _calendar_names(answers, end)

    def create_calendar(self, name: str) -> dict:
        """Een nieuwe, lege agenda voor afspraken (CalDAV MKCALENDAR).

        Geeft naam en adres terug zoals Apple ze daarna zelf noemt.
        """
        import secrets
        from xml.sax.saxutils import escape

        name = (name or "").strip()
        if not name:
            raise IcloudError("Geef de nieuwe agenda een naam.")
        if any(a["name"].lower() == name.lower() for a in self.calendar_listing()):
            raise IcloudError(f"Er is al een agenda met de naam {name}.")
        home = self._calendar_home()
        url = urllib.parse.urljoin(home if home.endswith("/") else home + "/", secrets.token_hex(16).upper() + "/")
        question = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<c:mkcalendar xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:set><d:prop>'
            f"<d:displayname>{escape(name)}</d:displayname>"
            '<c:supported-calendar-component-set><c:comp name="VEVENT"/></c:supported-calendar-component-set>'
            "</d:prop></d:set></c:mkcalendar>"
        )
        self._require_icloud(url)
        status, _response_headers, _raw, _end = self._req(
            "MKCALENDAR",
            url,
            self._headers_with({"Content-Type": "application/xml; charset=utf-8"}),
            question.encode("utf-8"),
        )
        if status == 405 or status == 501:
            raise IcloudError(
                "Apple laat het aanmaken van een agenda hier niet toe. "
                "Maak de agenda in de Agenda-app en haal de lijst opnieuw op.",
                status,
            )
        self._require_ok(status, (201, 200))
        for calendar in self.calendar_listing():
            if _same_calendar(calendar["url"], url) or calendar["name"] == name:
                return {"name": calendar["name"], "url": calendar["url"]}
        raise IcloudError("De agenda is aangemaakt, maar staat nog niet in de lijst van Apple. Haal de lijst zo opnieuw op.")

    def calendar_info(self, calendar_url: str) -> dict:
        """Naam en adres van deze ene agenda. 404: de keuze bestaat niet meer."""
        self._require_icloud(calendar_url)
        answers, end = self._propfind(calendar_url, _CALENDAR_QUERY, depth="0")
        for answer in answers:
            kinds = set(answer["props"].get("resourcetype", "").split())
            if "calendar" not in kinds:
                continue
            url = urllib.parse.urljoin(end, answer["href"])
            if not url.endswith("/"):
                url += "/"
            return {"name": answer["props"].get("displayname") or "", "url": url}
        raise IcloudError("Die agenda is geen agenda meer.", 404)

    def events(self, calendar_url: str, first_day: date, last_day: date) -> list[dict]:
        """Afspraken in het venster die écht in deze agenda staan.

        Eerst de leden. Een calendar-query kan na verwijderen in de
        agenda-app nog de oude tekst teruggeven; zo'n href telt niet.
        Geeft het rapport niets, dan lezen we onze eigen bestanden uit de
        ledenlijst, anders lijkt de agenda leeg terwijl ze er nog staan.
        """
        self._require_icloud(calendar_url)
        members = self._members(calendar_url)
        start, finish = _range_utc(first_day, last_day)
        status, _resp_headers, raw, end = self._req(
            "REPORT",
            calendar_url,
            self._headers_with({
                "Depth": "1",
                "Content-Type": "application/xml; charset=utf-8",
                # Zonder dit kan een tussenlaag het vorige rapport teruggeven.
                "Cache-Control": "no-cache",
            }),
            _query_report(start, finish),
        )
        self._require_ok(status, (207, 200))
        # Relatieve hrefs horen bij de server die uiteindelijk antwoordde,
        # niet bij het adres van vóór een doorverwijzing.
        return _events_still_present(self, _events_from(raw, end), members)

    def _members(self, calendar_url: str) -> list[dict]:
        answers, end = self._propfind(calendar_url, _MEMBERS_QUERY, depth="1")
        out = []
        for answer in answers:
            # Een 404 in de ledenlijst is geen afspraak die er nog staat.
            if answer.get("removed"):
                continue
            kinds = set(answer["props"].get("resourcetype", "").split())
            # De agenda zelf staat ook in het antwoord. Dat is geen afspraak.
            if kinds & {"collection", "calendar", "schedule-inbox", "schedule-outbox"}:
                continue
            href = urllib.parse.urljoin(end, answer["href"])
            if not href or _norm_href(href) == _norm_href(calendar_url):
                continue
            if not _icloud_url(href):
                continue
            out.append({"href": href, "etag": answer["props"].get("getetag") or None})
        return out

    def haal(self, href: str) -> dict | None:
        self._require_icloud(href)
        status, response_headers, raw, _end = self._req("GET", href, self._headers_with({}), None)
        if status == 404:
            return None
        self._require_ok(status, (200,))
        return {"href": href, "etag": _header(response_headers, "ETag"), "ics": raw.decode("utf-8", errors="replace")}

    def write(self, href: str, ics: str, etag: str | None, marker: str) -> None:
        """Nieuwe afspraak met If-None-Match, bestaande met If-Match.

        Een 412 betekent dat de afspraak intussen veranderde. We kijken dan
        één keer of hij nog van ons is. Van iemand anders overschrijven we niet.
        """
        self._require_icloud(href)
        self._put(href, ics, etag, marker, again=True)

    def delete(self, href: str, etag: str | None, marker: str) -> None:
        if not etag:
            raise IcloudError("Een afspraak zonder ETag wordt niet verwijderd.")
        self._require_icloud(href)
        self._wipe(href, etag, marker, again=True)

    def _put(self, href: str, ics: str, etag: str | None, marker: str, again: bool) -> None:
        extra = {"Content-Type": "text/calendar; charset=utf-8"}
        if etag:
            extra["If-Match"] = etag
        else:
            extra["If-None-Match"] = "*"
        status, _resp_headers, _raw, _end = self._req(
            "PUT", href, self._headers_with(extra), ics.encode("utf-8")
        )
        if status in (200, 201, 204):
            return
        # If-Match op een afspraak die intussen uit de agenda is, is 404.
        # De lokale herinnering aan die ETag klopt dan niet. Opnieuw zetten
        # zonder ETag, dus met If-None-Match *.
        if status == 404 and etag and again:
            self._put(href, ics, None, marker, again=False)
            return
        if status != 412 or not again:
            self._require_ok(status, (200, 201, 204))
            return
        existing = self.haal(href)
        if existing is None:
            # GET 404: ook weg. Zelfde herstel, niet als fout laten staan.
            if etag:
                self._put(href, ics, None, marker, again=False)
                return
            raise IcloudError("De afspraak kon niet worden gezet.", 412)
        if not ours(existing["ics"], marker):
            raise IcloudError("Er staat al een andere afspraak op dit adres. Hij blijft staan.", 412)
        self._put(href, ics, existing.get("etag"), marker, again=False)

    def _wipe(self, href: str, etag: str, marker: str, again: bool) -> None:
        status, _resp_headers, _raw, _end = self._req(
            "DELETE", href, self._headers_with({"If-Match": etag}), None
        )
        if status in (200, 204, 404):
            return
        if status != 412 or not again:
            self._require_ok(status, (200, 204, 404))
            return
        existing = self.haal(href)
        if existing is None:
            return
        if not ours(existing["ics"], marker):
            raise IcloudError("Die afspraak is niet van deze app. Hij blijft staan.", 412)
        if not existing.get("etag"):
            raise IcloudError("De afspraak kon niet worden verwijderd.", 412)
        self._wipe(href, existing["etag"], marker, again=False)

    def _attribute(self, url: str, name: str, depth: str, caldav: bool) -> str | None:
        question = (_PROPFIND_CALDAV if caldav else _PROPFIND).format(name=name)
        answers, end = self._propfind(url, question, depth)
        for answer in answers:
            href = answer["props"].get(name)
            if href:
                return urllib.parse.urljoin(end, href)
        return None

    def _propfind(self, url: str, question: str, depth: str) -> tuple[list[dict], str]:
        self._require_icloud(url)
        status, _resp_headers, raw, end = self._req(
            "PROPFIND",
            url,
            self._headers_with({
                "Depth": depth,
                "Content-Type": "application/xml; charset=utf-8",
                "Cache-Control": "no-cache",
            }),
            question.encode("utf-8"),
        )
        self._require_ok(status, (207, 200))
        return _multistatus(raw), end

    def _base_authorization(self) -> str:
        import base64

        token = base64.b64encode(f"{self._email}:{self._password}".encode("utf-8")).decode("ascii")
        return f"Basic {token}"

    def _headers_with(self, extra: dict) -> dict:
        response_headers = {
            "Authorization": self._base_authorization(),
            "User-Agent": "Rooster-add-on",
        }
        response_headers.update(extra)
        return response_headers

    def _req(self, method: str, url: str, headers: dict, body: bytes | None, hops: int = 0):
        if hops > 5:
            raise IcloudError("Apple stuurde te veel doorverwijzingen.")
        self._require_icloud(url)
        # Niet de binnengekomen Authorization doorsturen. Die zetten we
        # hier opnieuw, en alleen omdat deze host nog van Apple is.
        to_send = {
            key: value
            for key, value in headers.items()
            if key.lower() != "authorization"
        }
        to_send["Authorization"] = self._base_authorization()
        status, response_headers, raw = self._opener(method, url, to_send, body, self._timeout)
        if status in (301, 302, 307, 308):
            target = _header(response_headers, "Location")
            if not target:
                raise IcloudError("Apple stuurde een doorverwijzing zonder adres.", status)
            without = {
                key: value
                for key, value in headers.items()
                if key.lower() != "authorization"
            }
            return self._req(
                method, urllib.parse.urljoin(url, target), without, body, hops + 1
            )
        if status == 401:
            raise IcloudError(
                "Apple weigerde het e-mailadres of het app-wachtwoord.",
                401,
            )
        return status, response_headers, raw, url

    def _require_icloud(self, url: str) -> None:
        if not _icloud_url(url):
            # Het app-wachtwoord gaat alleen naar Apple, ook niet via een redirect.
            raise IcloudError("Die agenda staat niet bij iCloud.")

    def _require_ok(self, status: int, expected: tuple[int, ...]) -> None:
        if status in expected:
            return
        if status == 401:
            raise IcloudError(
                "Apple weigerde het e-mailadres of het app-wachtwoord.",
                401,
            )
        if status == 403:
            raise IcloudError("Apple geeft geen toegang tot deze agenda.", 403)
        raise IcloudError(f"De iCloud-agenda antwoordde met een fout ({status}).", status)


_PROPFIND = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:">
  <d:prop><d:{name}/></d:prop>
</d:propfind>
"""

# calendar-home-set hoort bij CalDAV, niet bij DAV. Een DAV-naam levert niets op.
_PROPFIND_CALDAV = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:prop><c:{name}/></d:prop>
</d:propfind>
"""

_CALENDAR_QUERY = """<?xml version="1.0" encoding="utf-8"?>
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
_MEMBERS_QUERY = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:">
  <d:prop>
    <d:getetag/>
    <d:resourcetype/>
  </d:prop>
</d:propfind>
"""


def _query_report(start: str, finish: str) -> bytes:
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
        <c:time-range start="{start}" end="{finish}"/>
      </c:comp-filter>
    </c:comp-filter>
  </c:filter>
</c:calendar-query>
"""
    return xml.encode("utf-8")


def _range_utc(first_day: date, last_day: date) -> tuple[str, str]:
    start = datetime(first_day.year, first_day.month, first_day.day, tzinfo=AMSTERDAM).astimezone(timezone.utc)
    finish = datetime(last_day.year, last_day.month, last_day.day, tzinfo=AMSTERDAM) + timedelta(days=1)
    finish = finish.astimezone(timezone.utc)
    return start.strftime("%Y%m%dT%H%M%SZ"), finish.strftime("%Y%m%dT%H%M%SZ")


def _parse(raw: bytes):
    if not raw:
        raise IcloudError("Apple stuurde geen leesbaar antwoord.")
    try:
        return ElementTree.fromstring(raw)
    except ElementTree.ParseError as error:
        raise IcloudError("Apple stuurde geen leesbaar antwoord.") from error


def _multistatus(raw: bytes) -> list[dict]:
    root = _parse(raw)
    out = []
    for answer in root.iter():
        if _local_name(answer.tag) != "response":
            continue
        href_el = _kind(answer, "href")
        href = _text(href_el) if href_el is not None else ""
        # Een status direct op de response, zonder propstat, is een tombstone.
        # calendar-query kan de oude ICS er nog bij zetten nadat de Agenda-app
        # de afspraak weghaalde. Die telt niet als "staat er nog".
        status_direct = _kind(answer, "status")
        if status_direct is not None and "200" not in _text(status_direct):
            out.append({"href": href, "props": {}, "removed": True})
            continue
        props: dict[str, str] = {}
        for propstat in answer:
            if _local_name(propstat.tag) != "propstat":
                continue
            status_el = _kind(propstat, "status")
            if status_el is not None and "200" not in _text(status_el):
                continue
            prop = _kind(propstat, "prop")
            if prop is None:
                continue
            for field in prop:
                name = _local_name(field.tag)
                if name == "resourcetype":
                    props["resourcetype"] = " ".join(sorted(_kinds(field)))
                elif name in ("current-user-principal", "calendar-home-set"):
                    nested = _kind(field, "href")
                    if nested is not None:
                        props[name] = _text(nested)
                else:
                    props[name] = _text(field)
        out.append({"href": href, "props": props, "removed": False})
    return out


def _calendar_names(answers: list[dict], home: str) -> list[dict]:
    seen: dict[str, int] = {}
    out = []
    for answer in answers:
        kinds = set(answer["props"].get("resourcetype", "").split())
        if "calendar" not in kinds:
            continue
        if kinds & {"schedule-inbox", "schedule-outbox"}:
            continue
        url = urllib.parse.urljoin(home, answer["href"])
        if not _icloud_url(url):
            continue
        name = answer["props"].get("displayname") or _last_segment(url)
        seen[name] = seen.get(name, 0) + 1
        label = name if seen[name] == 1 else f"{name} ({seen[name]})"
        out.append({"name": name, "label": label, "url": url})
    out.sort(key=lambda calendar: calendar["label"].lower())
    return out


def _last_segment(url: str) -> str:
    path = urllib.parse.urlparse(url).path.rstrip("/")
    return path.rsplit("/", 1)[-1] or "Agenda"


def _events_from(raw: bytes, calendar_url: str) -> list[dict]:
    """Alleen een VEVENT die de server nog als bestaand antwoordt.

    Een 404 of een kalenderhuls zonder afspraak komt hier niet uit. De UID
    komt uit die ICS, niet uit een lokale lijst. Een href van een andere
    agenda valt er later uit, bij het vergelijken.
    """
    out = []
    for answer in _multistatus(raw):
        if answer.get("removed"):
            continue
        ics = answer["props"].get("calendar-data") or ""
        if "BEGIN:VEVENT" not in ics:
            continue
        href = urllib.parse.urljoin(calendar_url, answer["href"])
        if not _icloud_url(href):
            continue
        out.append({
            "href": href,
            "etag": answer["props"].get("getetag") or None,
            "ics": ics,
        })
    return out


def ours(ics: str, marker: str) -> bool:
    core = core_of_ics(ics)
    return (
        core["uid"].startswith("rooster-app-")
        and core["uid"].endswith(f"@{marker}")
        and core["marker"] == marker
    )


def our_shape(ics: str) -> bool:
    """Van deze app, ook als het kenmerk in het bestand weg is.

    UID-voorvoegsel en X-ROOSTER-APP horen bij elkaar. Een gezinsafspraak
    heeft geen van beide.
    """
    core = core_of_ics(ics)
    marker = core["marker"]
    return bool(marker) and (
        core["uid"].startswith("rooster-app-") and core["uid"].endswith(f"@{marker}")
    )


def _marker_from_ics(ics: str) -> str | None:
    if not our_shape(ics):
        return None
    return core_of_ics(ics)["marker"] or None


def _date_from_field(value: str) -> date | None:
    digits = "".join(symbol for symbol in value if symbol.isdigit())
    if len(digits) < 8:
        return None
    try:
        return date(int(digits[0:4]), int(digits[4:6]), int(digits[6:8]))
    except ValueError:
        return None


def _period_from_core(core: dict) -> tuple[date, date] | None:
    start = _date_from_field(core.get("start") or "")
    finish_field = core.get("finish") or ""
    finish = _date_from_field(finish_field)
    if start is None or finish is None:
        return None
    digits = "".join(symbol for symbol in finish_field if symbol.isdigit())
    # Een hele dag heeft een exclusieve DTEND. Middernacht is hetzelfde:
    # de afspraak hoort niet meer bij die volgende dag.
    if len(digits) == 8 or finish_field.endswith("T000000"):
        finish = finish - timedelta(days=1)
    if finish < start:
        finish = start
    return start, finish


def overlaps_window(ics: str, first_day: date, last_day: date) -> bool:
    period = _period_from_core(core_of_ics(ics))
    if period is None:
        return False
    begin, end = period
    return begin <= last_day and end >= first_day


def _norm_href(url: str) -> str:
    """Pad zonder slash op het eind, zodat een relatieve en een absolute href samenvallen."""
    return urllib.parse.unquote(urllib.parse.urlparse(url).path).rstrip("/")


def _looks_like_our_file(href: str) -> bool:
    """Bestandsnaam die deze app zelf gekozen heeft.

    Alleen die halen we op als het rapport ze mist. Een gezinsafspraak
    heeft een andere naam en blijft ongelezen.
    """
    name = _norm_href(href).rsplit("/", 1)[-1]
    return name.startswith("rooster-app-") and name.endswith(".ics")


def _events_still_present(client, query_report: list[dict], members: list[dict]) -> list[dict]:
    members_by_path = {_norm_href(member["href"]): member for member in members}
    out = []
    seen = set()
    spoken = 0
    for event in query_report:
        key = _norm_href(event["href"])
        if key not in members_by_path:
            spoken += 1
            continue
        out.append(event)
        seen.add(key)
    if spoken:
        log.info(
            "iCloud-rapport noemde %s afspraken die niet meer in de agenda staan",
            spoken,
        )
    # Een leeg of onvolledig rapport mag onze eigen bestanden niet verbergen.
    # Die staan dan nog in de ledenlijst; zonder ze te lezen zouden we ze
    # er een tweede keer naast zetten.
    for key, member in members_by_path.items():
        if key in seen or not _looks_like_our_file(member["href"]):
            continue
        fetched = client.haal(member["href"])
        if fetched is None:
            continue
        if not fetched.get("etag"):
            fetched["etag"] = member.get("etag")
        out.append(fetched)
    return out


def href_for(calendar_url: str, uid: str) -> str:
    base = calendar_url if calendar_url.endswith("/") else calendar_url + "/"
    return base + urllib.parse.quote(uid, safe="") + ".ics"


def mirror_to_icloud(storage, today: date, client=None, again: bool = False, progress=None) -> dict:
    """Maak de gekozen agenda gelijk aan het rooster in het sync-venster.

    Uit staat: er gaat niets naar Apple. Een fout hier mag het MyManus-rooster
    niet ongedaan maken; de melding komt op Instellingen te staan.

    opnieuw zet elke eigen afspraak nog een keer, ook als de tekst al
    gelijk lijkt. Nodig als het rapport een weggehaalde afspraak nog
    als aanwezig beschreef. Afspraken van anderen blijven staan.
    """
    conf = storage.read_icloud()
    if not conf["enabled"]:
        return {"completed": False}
    if not conf["email"] or not conf["password"]:
        return _failed(storage, "Vul je Apple-id en een app-wachtwoord in.")
    if not conf["calendar_url"]:
        return _failed(storage, "Kies eerst welke agenda je wilt gebruiken.")
    if client is None:
        client = IcloudClient(conf["email"], conf["password"])
    first_day, last_day = storage.sync_range(today)
    try:
        conf = _pin_calendar(storage, client, conf)
        return _mirror(storage, client, conf, first_day, last_day, conf["calendar_url"], again, progress)
    except IcloudError as error:
        log.info("iCloud-agenda mislukt (%s)", error.status or "network")
        return _failed(storage, str(error))


def _pin_calendar(storage, client, conf: dict) -> dict:
    """Schrijf naar de agenda die nu nog zo heet.

    Het adres in /data kan na een verhuizing bij Apple dood zijn. De naam
    die de server nu teruggeeft, is de naam in het verslag. Een ctag of
    een lokaal opgeslagen lijst afspraken speelt hier geen rol.
    """
    info_fn = getattr(client, "calendar_info", None)
    if info_fn is None:
        return conf
    url = conf["calendar_url"]
    try:
        info = info_fn(url)
    except IcloudError as error:
        if error.status not in (404, 403):
            raise
        info = _calendar_by_name(client, conf.get("calendar_name") or "")
        if info is None:
            raise IcloudError(
                "De gekozen agenda staat niet meer bij iCloud. "
                "Haal de agenda's opnieuw op en kies opnieuw."
            ) from error
    new_url = info.get("url") or url
    new_name = info.get("name") or conf.get("calendar_name") or ""
    if not _same_calendar(new_url, url) or (new_name and new_name != conf.get("calendar_name")):
        storage.write_icloud({"calendar_url": new_url, "calendar_name": new_name})
        log.info("iCloud-agenda %s gebruikt het huidige adres", new_name or "zonder naam")
    return {**conf, "calendar_url": new_url, "calendar_name": new_name}


def _calendar_by_name(client, name: str) -> dict | None:
    list_fn = getattr(client, "calendar_listing", None)
    if not name or list_fn is None:
        return None
    matches = [calendar for calendar in list_fn() if calendar.get("name") == name]
    if len(matches) != 1:
        return None
    return {"name": matches[0]["name"], "url": matches[0]["url"]}


def _same_calendar(links: str, right: str) -> bool:
    return links.rstrip("/") == right.rstrip("/")


def _href_in_calendar(href: str, calendar_url: str) -> bool:
    """Alleen afspraken op het gekozen adres. Een andere agenda telt niet mee."""
    path = _norm_href(href)
    base = _norm_href(calendar_url)
    return path == base or path.startswith(base + "/")


def _failed(storage, message: str) -> dict:
    storage.put_icloud_status(error=message)
    return {"completed": False, "error": message}


def _mirror(storage, client, conf: dict, first_day: date, last_day: date, calendar_url: str, again: bool = False, progress=None) -> dict:
    try:
        found = client.events(calendar_url, first_day, last_day)
    except IcloudError:
        raise
    # Eerst kijken wat er al staat. Een nieuw kenmerk uit een leeg bestand
    # zou anders een tweede reeks naast de bestaande diensten zetten.
    marker = _choose_marker(storage, conf, found)
    conf = {**conf, "marker": marker}
    # Nieuwe afspraken gaan naar het adres dat we net gecontroleerd hebben,
    # niet naar een standaardagenda en niet naar een url uit een vorige run.
    wanted = _wanted_events(storage, marker, calendar_url, first_day, last_day)
    # Alleen de lijst van deze run telt. Een ETag, href of hash in /data
    # zegt niets: de afspraak kan in de agenda-app zijn weggegooid.
    # Ontbreekt hij in de lijst, dan zetten we hem opnieuw met If-None-Match *.
    # Er is geen vroege return op "niets gewijzigd": een lege gewenste lijst
    # en een lege serverlijst zijn allebei een uitkomst, en de balk noemt ze.
    from_this_app = {}
    for event in found:
        if not ours(event["ics"], conf["marker"]):
            continue
        if not _href_in_calendar(event["href"], calendar_url):
            continue
        if not overlaps_window(event["ics"], first_day, last_day):
            continue
        uid = core_of_ics(event["ics"])["uid"]
        from_this_app[uid] = event

    created = updated = deleted = 0
    errors = []
    # Voor de voortgangsbalk: elke afspraak die we langs gaan is een stap.
    total = len(wanted) + sum(1 for uid in from_this_app if uid not in wanted)
    done = 0
    if progress:
        progress(0, total)
    for uid, new in wanted.items():
        existing = from_this_app.get(uid)
        if progress:
            progress(done, total)
        done += 1
        try:
            if existing is None:
                client.write(new["href"], new["ics"], None, conf["marker"])
                created += 1
            elif again or not same_event(new["core"], core_of_ics(existing["ics"])):
                # opnieuw overschrijft ook een afspraak die er gelijk uitziet.
                # Bestaat hij intussen niet meer, dan vangt schrijf de 404 op
                # en zet hem met If-None-Match *.
                client.write(existing["href"], new["ics"], existing.get("etag"), conf["marker"])
                updated += 1
        except IcloudError as error:
            if error.status == 401:
                raise
            errors.append(str(error))
    # Wat niet meer in de ontdubbelde lijst zit, halen we weg. Dat is ook
    # een tweede afspraak die 1.3.0 zelf schreef toen de sleutel veranderde.
    # Afspraken zonder ons kenmerk blijven staan.
    for uid, existing in from_this_app.items():
        if uid in wanted:
            continue
        if progress:
            progress(done, total)
        done += 1
        try:
            client.delete(existing["href"], existing.get("etag"), conf["marker"])
            deleted += 1
        except IcloudError as error:
            if error.status == 401:
                raise
            errors.append(str(error))

    if progress:
        progress(total, total)
    found_count = len(from_this_app)
    wanted_count = len(wanted)
    name = conf.get("calendar_name") or ""
    report = report_text({
        "calendar_name": name,
        "wanted": wanted_count,
        "found": found_count,
        "created": created,
        "updated": updated,
        "deleted": deleted,
    })
    if errors:
        report += " " + errors[0]
    now = datetime.now(AMSTERDAM).replace(microsecond=0).isoformat()
    storage.put_icloud_status(report=report, error=errors[0] if errors else "", latest=now)
    log.info(
        "iCloud-agenda %s: %s gewenst, %s gevonden, %s nieuw, %s bijgewerkt, %s verwijderd",
        name or "zonder naam",
        wanted_count,
        found_count,
        created,
        updated,
        deleted,
    )
    return {
        "completed": True,
        "calendar_name": name,
        "wanted": wanted_count,
        "found": found_count,
        "created": created,
        "updated": updated,
        "deleted": deleted,
        "error": errors[0] if errors else "",
    }


def report_text(report: dict) -> str:
    """Tellingen voor de balk en voor Instellingen. Geen 'al gelijk'.

    Gewenst is het rooster in het venster. Gevonden is wat er nu van ons
    in de gekozen agenda staat. Zo is een lege gewenste lijst te onderscheiden
    van een agenda die de diensten al had.
    """
    name = report.get("calendar_name") or ""
    header = f"Agenda {name}" if name else "Agenda"
    # Zonder punt. De balk en Instellingen zetten die zelf, anders wordt het '..'.
    return (
        f"{header}: {report.get('wanted', 0)} gewenst, "
        f"{report.get('found', 0)} gevonden, "
        f"{report.get('created', 0)} nieuw, "
        f"{report.get('updated', 0)} bijgewerkt, "
        f"{report.get('deleted', 0)} verwijderd"
    )


def _markers_in(events: list[dict]) -> set[str]:
    found = set()
    for event in events:
        marker = _marker_from_ics(event.get("ics") or "")
        if marker:
            found.add(marker)
    return found


def _choose_marker(storage, conf: dict, events: list[dict]) -> str:
    """Houd het lokale kenmerk, of neem het enige kenmerk uit de agenda over.

    Meerdere kenmerken en geen treffer lokaal: niet gokken, en niets nieuws
    zetten. Anders ontstaat er een tweede reeks diensten.
    """
    import secrets

    found = _markers_in(events)
    local_ = conf.get("marker") or ""
    if local_ and (local_ in found or not found):
        return local_
    if len(found) == 1:
        chosen = next(iter(found))
        storage.write_icloud({"marker": chosen})
        return chosen
    if not found:
        new = secrets.token_hex(8)
        storage.write_icloud({"marker": new})
        return new
    raise IcloudError(
        "In de agenda staan afspraken van meer dan één installatie. "
        "Er is niets nieuws gezet, zodat er geen tweede reeks ontstaat."
    )


def _days_with_leave(leave: list[dict]) -> set[date]:
    """Dagen met verlof de hele dag. Deeldagverlof telt niet: dan werk je wel."""
    out: set[date] = set()
    for row in leave:
        if row.get("partial") or row.get("requested"):
            continue
        day = row["first_day"]
        while day <= row["last_day"]:
            out.add(day)
            day += timedelta(days=1)
    return out


def _wanted_events(storage, marker: str, calendar_url: str, first_day: date, last_day: date) -> dict:
    """Ontdubbelde diensten en verlof in het venster.

    Zelfde rijen als het maandscherm: één rij per dag en kloktijd, ook als
    de oude sleutel en de sleutel met het MyManus-id allebei in de database
    staan. Het kenmerk zit in de UID die we schrijven; het haalt geen dienst
    uit deze lijst. Een dienst buiten het venster hoort hier niet in, een
    dienst erbinnen altijd wel.
    """
    out = {}
    template = storage.icloud_title()
    codes = {c["id"]: (c["code"], c["name"]) for c in storage.read_hour_codes()}
    shifts = storage.visible_shifts(storage.shifts_between(first_day, last_day))
    lines = storage.read_alarm_rules()
    if lines:
        shifts = with_alarms(shifts, codes, lines, _days_with_leave(storage.all_leave()))
    for shift in shifts:
        uid, ics = ics_for_icloud(
            shift, None, marker, reminder_hours=storage.reminder_hours(),
            title_template=template, hour_codes=codes,
        )
        out[uid] = {"href": href_for(calendar_url, uid), "ics": ics, "core": core_of_ics(ics)}
    for leave in (storage.all_leave() if storage.leave_to_calendar() else []):
        if leave["last_day"] < first_day or leave["first_day"] > last_day:
            continue
        uid, ics = ics_for_icloud(None, leave, marker, reminder_hours=storage.reminder_hours())
        out[uid] = {"href": href_for(calendar_url, uid), "ics": ics, "core": core_of_ics(ics)}
    return out


def delete_own_events(storage, calendar_url: str, marker: str, client=None, progress=None) -> dict:
    """Haal alle afspraken van deze installatie uit één agenda, in alle jaren.

    Alleen afspraken met ons eigen kenmerk. Afspraken van anderen, ook van
    een andere installatie van deze add-on, blijven staan. Een fout bij één
    afspraak stopt het wissen niet; ze worden geteld en teruggegeven.
    """
    conf = storage.read_icloud()
    if not marker:
        return {"found": 0, "deleted": 0, "errors": []}
    if client is None:
        client = IcloudClient(conf["email"], conf["password"])
    day = date.today()
    first_day = date(day.year - 5, 1, 1)
    last_day = date(day.year + 3, 12, 31)
    target = [
        a for a in client.events(calendar_url, first_day, last_day)
        if ours(a["ics"], marker) and _href_in_calendar(a["href"], calendar_url)
    ]
    total = len(target)
    deleted = 0
    errors: list[str] = []
    if progress:
        progress(0, total)
    for i, event in enumerate(target):
        try:
            client.delete(event["href"], event.get("etag"), marker)
            deleted += 1
        except IcloudError as error:
            if error.status == 401:
                raise
            errors.append(str(error))
        if progress:
            progress(i + 1, total)
    return {"found": total, "deleted": deleted, "errors": errors}


def preview_previous_calendar(storage, today: date | None = None, client=None) -> dict:
    """Eigen afspraken in de agenda die je net hebt losgelaten. Nog niets weg."""
    conf = storage.read_icloud()
    previous = storage.read_previous_calendar()
    if not previous:
        raise IcloudError("Er is geen vorige agenda. Er is niets verwijderd.")
    if not conf["email"] or not conf["password"]:
        raise IcloudError("Vul eerst het e-mailadres en het app-wachtwoord in.")
    if client is None:
        client = IcloudClient(conf["email"], conf["password"])
    day = today or date.today()
    first_day = date(day.year - 2, 1, 1)
    last_day = date(day.year + 1, 12, 31)
    found = client.events(previous["url"], first_day, last_day)
    lines = []
    for event in found:
        if not our_shape(event["ics"]):
            continue
        if not overlaps_window(event["ics"], first_day, last_day):
            continue
        lines.append(_line_from(event))
    total, chosen = _limit(lines)
    import secrets

    token = secrets.token_urlsafe(16)
    storage.set_previous_preview({
        "token": token,
        "calendar_url": previous["url"],
        "total": total,
        "events": chosen,
    })
    return {"token": token, "events": chosen, "total": total}


def delete_previous_preview(storage, token: str, client=None) -> dict:
    """Alleen afspraken van deze app, en alleen in de vorige agenda."""
    import secrets

    saved = storage.read_previous_preview()
    saved_token = str((saved or {}).get("token") or "")
    if (
        not saved
        or not token
        or len(token) != len(saved_token)
        or not secrets.compare_digest(saved_token, token)
    ):
        raise IcloudError("Bekijk eerst het voorbeeld. Er is niets verwijderd.")
    previous = storage.read_previous_calendar()
    if not previous or previous["url"] != saved.get("calendar_url"):
        raise IcloudError("De vorige agenda is veranderd. Bekijk het voorbeeld opnieuw.")
    conf = storage.read_icloud()
    if client is None:
        client = IcloudClient(conf["email"], conf["password"])
    deleted = skipped = 0
    for line in (saved.get("events") or [])[:_MAX_CLEANUP]:
        href = str(line.get("href") or "")
        if not href.startswith(previous["url"]):
            skipped += 1
            continue
        try:
            existing = client.haal(href)
            if existing is None or not our_shape(existing["ics"]):
                skipped += 1
                continue
            client.delete(href, existing.get("etag"), conf["marker"] or core_of_ics(existing["ics"])["marker"])
            deleted += 1
        except IcloudError as error:
            if error.status == 401:
                raise
            skipped += 1
    storage.set_previous_preview(None)
    total = int(saved.get("total") or 0)
    if total <= _MAX_CLEANUP and skipped == 0:
        storage.put_previous_calendar("", "")
    return {"deleted": deleted, "skipped": skipped, "total": total}


def _line_from(event: dict) -> dict:
    core = core_of_ics(event["ics"])
    period = _period_from_core(core)
    when = ""
    if period:
        begin, end = period
        when = begin.isoformat() if begin == end else f"{begin.isoformat()} – {end.isoformat()}"
    return {
        "href": event["href"],
        "title": core["summary"] or "Afspraak",
        "when": when,
    }


def _limit(lines: list[dict]) -> tuple[int, list[dict]]:
    lines.sort(key=lambda line: (line.get("when") or "", line.get("href") or ""))
    return len(lines), lines[:_MAX_CLEANUP]
