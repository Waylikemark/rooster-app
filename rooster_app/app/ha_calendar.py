"""Write the schedule to a calendar of Home Assistant itself.

The add-on talks to Home Assistant through the Supervisor: REST at
http://supervisor/core/api and a websocket at ws://supervisor/core/websocket, both with
SUPERVISOR_TOKEN. That is what `homeassistant_api: true` in config.yaml is for.

Reading events and creating a calendar work over REST. Creating, changing and deleting
events only works with the websocket commands that the calendar panel in Home Assistant
uses too (calendar/event/create, update and delete). Home Assistant picks the uid of an
event itself, so we recognise our own events by a line at the end of the description:
[rooster-app:<uid>]. Events without that line are left alone.

The add-on creates a calendar with the Local calendar integration (local_calendar). If
that fails, the user picks an existing calendar that Home Assistant can write to.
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

from ics import ics_for_icloud, core_of_ics, MARKING

log = logging.getLogger("rooster")

REST_BASE = "http://supervisor/core/api"
WS_URL = "ws://supervisor/core/websocket"
AMSTERDAM = ZoneInfo("Europe/Amsterdam")
_MARKING_LINE = re.compile(r"\[rooster-app:([^\]\s]+)\]")
# Bits of supported_features of a calendar entity in Home Assistant.
FEATURE_CREATE, FEATURE_DELETE, FEATURE_UPDATE = 1, 2, 4


class HaError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def available() -> bool:
    """Only as an add-on: the Supervisor hands out the token."""
    return bool(os.environ.get("SUPERVISOR_TOKEN"))


def default_opener(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except urllib.error.URLError as error:
        raise HaError("Home Assistant is niet bereikbaar. Probeer het later opnieuw.") from error


def default_websocket(url: str, timeout: float):
    try:
        import websocket  # websocket-client
    except ImportError as error:
        raise HaError("Het onderdeel websocket-client ontbreekt. Bouw de add-on opnieuw.") from error
    try:
        return websocket.create_connection(url, timeout=timeout)
    except Exception as error:
        raise HaError("Home Assistant is niet bereikbaar. Probeer het later opnieuw.") from error


class HaClient:
    def __init__(self, token: str | None = None, opener=None, websocket=None, timeout: float = 20):
        self._token = token or os.environ.get("SUPERVISOR_TOKEN", "")
        self._opener = opener or default_opener
        self._make_ws = websocket or default_websocket
        self._timeout = timeout
        self._ws = None
        self._id = 0

    # --- REST -----------------------------------------------------------

    def _rest(self, method: str, path: str, body=None):
        if not self._token:
            raise HaError("Home Assistant geeft de add-on geen toegang. Werk de add-on bij en start hem opnieuw.")
        response_headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
        data = json.dumps(body).encode("utf-8") if body is not None else None
        status, raw = self._opener(method, REST_BASE + path, response_headers, data, self._timeout)
        if status in (401, 403):
            raise HaError(
                "Home Assistant weigert de toegang. Werk de add-on bij, accepteer de extra toestemming "
                "en start hem opnieuw.", status)
        if status >= 400:
            raise HaError(f"Home Assistant gaf een fout terug ({status}).", status)
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise HaError("Home Assistant gaf een antwoord dat niet te lezen is.") from error

    def calendars(self) -> list[dict]:
        """All calendars, and whether events can be created, changed and deleted in
        them.
        """
        states = self._rest("GET", "/states") or []
        out = []
        for connection_state in states:
            entity = str(connection_state.get("entity_id") or "")
            if not entity.startswith("calendar."):
                continue
            attr = connection_state.get("attributes") or {}
            try:
                job_titles = int(attr.get("supported_features") or 0)
            except (TypeError, ValueError):
                job_titles = 0
            writable = bool(job_titles & FEATURE_CREATE and job_titles & FEATURE_DELETE and job_titles & FEATURE_UPDATE)
            out.append({
                "entity": entity,
                "name": str(attr.get("friendly_name") or entity),
                "writable": writable,
            })
        out.sort(key=lambda a: a["name"].lower())
        return out

    def events(self, entity: str, first_day: date, last_day: date) -> list[dict]:
        """Events from first_day up to and including last_day, as Home Assistant returns
        them.
        """
        begin = datetime(first_day.year, first_day.month, first_day.day, tzinfo=AMSTERDAM)
        finish = datetime(last_day.year, last_day.month, last_day.day, tzinfo=AMSTERDAM) + timedelta(days=1)
        query = urllib.parse.urlencode({"start": begin.isoformat(), "end": finish.isoformat()})
        raw = self._rest("GET", f"/calendars/{urllib.parse.quote(entity, safe='.')}?{query}") or []
        return [event for event in (_from_ha(item) for item in raw) if event]

    def create_calendar(self, name: str) -> dict:
        """A new Local calendar. Returns {entity, name}."""
        name = (name or "").strip()
        if not name:
            raise HaError("Geef de agenda een naam.")
        for_ = {a["entity"] for a in self.calendars()}
        flow = self._rest("POST", "/config/config_entries/flow", {"handler": "local_calendar", "show_advanced_options": False})
        steps = 0
        while isinstance(flow, dict) and flow.get("type") == "form" and steps < 3:
            steps += 1
            fields = {
                (field.get("name") if isinstance(field, dict) else None)
                for field in (flow.get("data_schema") or [])
            }
            user_input = {"calendar_name": name} if "calendar_name" in fields else {}
            flow = self._rest("POST", f"/config/config_entries/flow/{flow.get('flow_id')}", user_input)
        if not isinstance(flow, dict) or flow.get("type") != "create_entry":
            raise HaError(
                "Home Assistant maakte de agenda niet aan. Maak zelf een Lokale agenda onder Instellingen, "
                "Apparaten en diensten, en kies die hier.")
        # The entity shows up a moment later.
        for _ in range(10):
            new = [a for a in self.calendars() if a["entity"] not in for_]
            if new:
                same = [a for a in new if a["name"].strip().lower() == name.lower()]
                return (same or new)[0]
            time.sleep(0.5)
        raise HaError("De agenda is gemaakt, maar Home Assistant toont hem nog niet. Vernieuw de lijst en kies hem.")

    # --- Websocket ------------------------------------------------------

    def _connect(self):
        if self._ws is not None:
            return self._ws
        if not self._token:
            raise HaError("Home Assistant geeft de add-on geen toegang. Werk de add-on bij en start hem opnieuw.")
        ws = self._make_ws(WS_URL, self._timeout)
        try:
            first = json.loads(ws.recv())
            if first.get("type") != "auth_required":
                raise HaError("Home Assistant begon de verbinding anders dan verwacht.")
            ws.send(json.dumps({"type": "auth", "access_token": self._token}))
            answer = json.loads(ws.recv())
        except HaError:
            ws.close()
            raise
        except Exception as error:
            try:
                ws.close()
            except Exception:
                pass
            raise HaError("De verbinding met Home Assistant is afgebroken.") from error
        if answer.get("type") != "auth_ok":
            ws.close()
            raise HaError(
                "Home Assistant weigert de toegang. Werk de add-on bij, accepteer de extra toestemming "
                "en start hem opnieuw.", 401)
        self._ws = ws
        return ws

    def _command(self, kind: str, **fields) -> dict:
        ws = self._connect()
        self._id += 1
        number = self._id
        try:
            ws.send(json.dumps({"id": number, "type": kind, **fields}))
            while True:
                answer = json.loads(ws.recv())
                if answer.get("id") == number and answer.get("type") == "result":
                    break
        except Exception as error:
            self.close()
            raise HaError("De verbinding met Home Assistant is afgebroken.") from error
        if not answer.get("success"):
            error = answer.get("error") or {}
            raise HaError(f"Home Assistant weigerde dit: {error.get('message') or 'onbekende fout'}.")
        return answer

    def create_event(self, entity: str, event: dict) -> None:
        self._command("calendar/event/create", entity_id=entity, event=_to_ha(event))

    def update_event(self, entity: str, uid: str, event: dict) -> None:
        self._command("calendar/event/update", entity_id=entity, uid=uid, event=_to_ha(event))

    def delete_event(self, entity: str, uid: str) -> None:
        self._command("calendar/event/delete", entity_id=entity, uid=uid)

    def rename_calendar(self, entity: str, name: str) -> None:
        """Give the calendar another name in Home Assistant (the name of the entity)."""
        self._command("config/entity_registry/update", entity_id=entity, name=name)

    def close(self) -> None:
        ws, self._ws = self._ws, None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass


# --- Translating between our event and the one in Home Assistant ----------------

def _to_ha(event: dict) -> dict:
    """Fields for a websocket command. A date without a time is a whole day (end
    exclusive).
    """
    def value(moment):
        return moment.isoformat() if isinstance(moment, (date, datetime)) else str(moment)
    return {
        "summary": event["title"],
        "description": event["details"],
        "dtstart": value(event["start"]),
        "dtend": value(event["finish"]),
    }


def _moment_from_ics(text: str):
    """20261219T080000 becomes a time in Amsterdam, 20261219 a date."""
    text = (text or "").strip()
    if "T" in text:
        return datetime.strptime(text[:15], "%Y%m%dT%H%M%S").replace(tzinfo=AMSTERDAM)
    return datetime.strptime(text[:8], "%Y%m%d").date()


def _moment_from_ha(value):
    if isinstance(value, dict):
        value = value.get("dateTime") or value.get("date")
    if not value:
        return None
    value = str(value)
    try:
        if "T" in value or " " in value:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=AMSTERDAM)
            return moment.astimezone(AMSTERDAM)
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _from_ha(item: dict) -> dict | None:
    start, finish = _moment_from_ha(item.get("start")), _moment_from_ha(item.get("end"))
    if start is None or finish is None:
        return None
    details = str(item.get("description") or "")
    marker = _MARKING_LINE.search(details)
    return {
        "ha_uid": str(item.get("uid") or ""),
        "title": str(item.get("summary") or ""),
        "details": details,
        "start": start,
        "finish": finish,
        "our_uid": marker.group(1) if marker else "",
        "recurring": bool(item.get("recurrence_id") or item.get("rrule")),
    }


def same(wanted: dict, existing: dict) -> bool:
    """Title, description and time. Whitespace at the edges does not count."""
    return (
        wanted["title"].strip() == existing["title"].strip()
        and wanted["details"].strip() == existing["details"].strip()
        and wanted["start"] == existing["start"]
        and wanted["finish"] == existing["finish"]
    )


def _wanted_events(storage, marker: str, first_day: date, last_day: date) -> dict:
    """The same shifts and leave choice as iCloud, with the title from the template."""
    out = {}
    template = storage.icloud_title()
    codes = {c["id"]: (c["code"], c["name"]) for c in storage.read_hour_codes()}

    def add(uid: str, ics: str) -> None:
        core = core_of_ics(ics)
        details = core["description"].replace(MARKING, "").rstrip()
        details = f"{details}\n\n[rooster-app:{uid}]".lstrip("\n")
        out[uid] = {
            "title": core["summary"],
            "details": details,
            "start": _moment_from_ics(core["start"]),
            "finish": _moment_from_ics(core["finish"]),
        }

    for shift in storage.visible_shifts(storage.shifts_between(first_day, last_day)):
        uid, ics = ics_for_icloud(shift, None, marker, reminder_hours=0, title_template=template, hour_codes=codes)
        add(uid, ics)
    for leave in (storage.all_leave() if storage.leave_to_calendar() else []):
        if leave["last_day"] < first_day or leave["first_day"] > last_day:
            continue
        uid, ics = ics_for_icloud(None, leave, marker, reminder_hours=0)
        add(uid, ics)
    return out


# --- Sync ----------------------------------------------------------------------

def pin_calendar(storage, client) -> dict:
    """The calendar we write to. When there is none yet, find one or create it.

    First look for a writable calendar with exactly the wanted name, so that an existing
    calendar is not duplicated. Otherwise create a new Local calendar.
    """
    conf = storage.read_ha()
    calendars = client.calendars()
    if conf["entity"]:
        known = next((a for a in calendars if a["entity"] == conf["entity"]), None)
        if known is not None:
            if not known["writable"]:
                raise HaError(f"In de agenda {known['name']} kan Home Assistant geen afspraken zetten.")
            storage.write_ha({"calendar_name": known["name"]})
            return known
        # The calendar was removed in Home Assistant: create a new one.
        storage.write_ha({"entity": "", "calendar_name": ""})
        conf = storage.read_ha()
    name = conf["name"] or storage.ha_default_name()
    existing = next((a for a in calendars if a["writable"] and a["name"].strip().lower() == name.lower()), None)
    chosen = existing or client.create_calendar(name)
    storage.write_ha({"entity": chosen["entity"], "calendar_name": chosen["name"]})
    return chosen


def mirror_to_ha(storage, today: date, client=None, again: bool = False, progress=None) -> dict:
    """Make the HA calendar match the schedule in the sync window. Disabled or not an
    add-on: do nothing.
    """
    conf = storage.read_ha()
    if not conf["enabled"]:
        return {"completed": False}
    if client is None:
        if not available():
            return {"completed": False}
        client = HaClient()
    first_day, last_day = storage.sync_range(today)
    try:
        storage.write_ha({})  # makes sure there is a marker
        calendar = pin_calendar(storage, client)
        return _mirror(storage, client, calendar, storage.read_ha()["marker"], first_day, last_day, again, progress)
    except HaError as error:
        log.info("HA calendar failed (%s)", error.status or "network")
        storage.set_ha_status(error=str(error))
        return {"completed": False, "error": str(error)}
    finally:
        client.close()


def _mirror(storage, client, calendar: dict, marker: str, first_day: date, last_day: date, again: bool, progress) -> dict:
    entity = calendar["entity"]
    wanted = _wanted_events(storage, marker, first_day, last_day)
    marker_prefix = f"@{marker}"
    # One event per uid of ours. A second one (after a failed round) is removed.
    own: dict[str, dict] = {}
    double: list[dict] = []
    for event in client.events(entity, first_day, last_day):
        if not event["our_uid"].endswith(marker_prefix) or event["recurring"] or not event["ha_uid"]:
            continue
        if event["our_uid"] in own:
            double.append(event)
        else:
            own[event["our_uid"]] = event

    created = updated = deleted = 0
    errors: list[str] = []
    total = len(wanted) + sum(1 for uid in own if uid not in wanted) + len(double)
    done = 0
    if progress:
        progress(0, total)

    def step():
        nonlocal done
        done += 1
        if progress:
            progress(done, total)

    for uid, new in wanted.items():
        existing = own.get(uid)
        try:
            if existing is None:
                client.create_event(entity, new)
                created += 1
            elif again or not same(new, existing):
                client.update_event(entity, existing["ha_uid"], new)
                updated += 1
        except HaError as error:
            if error.status in (401, 403):
                raise
            errors.append(str(error))
        step()
    for uid, existing in own.items():
        if uid in wanted:
            continue
        try:
            client.delete_event(entity, existing["ha_uid"])
            deleted += 1
        except HaError as error:
            if error.status in (401, 403):
                raise
            errors.append(str(error))
        step()
    for existing in double:
        try:
            client.delete_event(entity, existing["ha_uid"])
            deleted += 1
        except HaError as error:
            errors.append(str(error))
        step()
    if progress:
        progress(total, total)

    report = report_text({
        "calendar_name": calendar["name"], "wanted": len(wanted), "found": len(own),
        "created": created, "updated": updated, "deleted": deleted,
    })
    if errors:
        report += " " + errors[0]
    now = datetime.now(AMSTERDAM).replace(microsecond=0).isoformat()
    storage.set_ha_status(report=report, error=errors[0] if errors else "", latest=now)
    log.info(
        "HA calendar %s: %s wanted, %s found, %s new, %s updated, %s deleted",
        calendar["name"], len(wanted), len(own), created, updated, deleted)
    return {
        "completed": True, "calendar_name": calendar["name"], "wanted": len(wanted), "found": len(own),
        "created": created, "updated": updated, "deleted": deleted,
        "error": errors[0] if errors else "",
    }


def report_text(report: dict) -> str:
    name = report.get("calendar_name") or ""
    header = f"Home Assistant-agenda {name}" if name else "Home Assistant-agenda"
    return (
        f"{header}: {report.get('wanted', 0)} gewenst, {report.get('found', 0)} gevonden, "
        f"{report.get('created', 0)} nieuw, {report.get('updated', 0)} bijgewerkt, "
        f"{report.get('deleted', 0)} verwijderd"
    )


def delete_own_events(storage, entity: str, client=None, progress=None) -> dict:
    """Remove every event of this installation from one calendar, from five years back
    to three years ahead.
    """
    client = client or HaClient()
    marker = storage.read_ha()["marker"]
    today = datetime.now(AMSTERDAM).date()
    found: dict[str, dict] = {}
    try:
        for year in range(today.year - 5, today.year + 4):
            for event in client.events(entity, date(year, 1, 1), date(year, 12, 31)):
                if marker and event["our_uid"].endswith(f"@{marker}") and event["ha_uid"]:
                    found[event["ha_uid"]] = event
        deleted = 0
        errors: list[str] = []
        total = len(found)
        if progress:
            progress(0, total)
        for number, ha_uid in enumerate(found, start=1):
            try:
                client.delete_event(entity, ha_uid)
                deleted += 1
            except HaError as error:
                if error.status in (401, 403):
                    raise
                errors.append(str(error))
            if progress:
                progress(number, total)
        return {"found": len(found), "deleted": deleted, "errors": errors}
    finally:
        client.close()
