"""The Home Assistant calendar, against a simulated Home Assistant (REST and websocket)."""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import ha_calendar
import storage
from ics import shift_uid
from conftest import INGRESS, csrf_from
from ha_calendar import HaClient, HaError, mirror_to_ha, delete_own_events

TODAY = date(2026, 10, 12)
AMS = ZoneInfo("Europe/Amsterdam")


class FakeHa:
    """A Home Assistant with calendars, a config flow for the Local calendar and a
    websocket.
    """

    def __init__(self, calendars=None, access=True):
        self.calendars = calendars if calendars is not None else {}  # entity -> {"name", "features", "events": {uid: dict}}
        self.access = access
        self.counter = 0
        self.flows = {}
        self.commands = []

    # REST
    def opener(self, method, url, headers, body, timeout):
        if not self.access:
            return 401, b""
        path = urlparse(url).path.replace("/core/api", "", 1)
        if method == "GET" and path == "/states":
            return 200, json.dumps([
                {"entity_id": e, "attributes": {"friendly_name": a["name"], "supported_features": a["job_titles"]}}
                for e, a in self.calendars.items()
            ] + [{"entity_id": "light.keuken", "attributes": {}}]).encode()
        if method == "GET" and path.startswith("/calendars/"):
            entity = path.split("/calendars/", 1)[1]
            query = parse_qs(urlparse(url).query)
            begin = datetime.fromisoformat(query["start"][0])
            finish = datetime.fromisoformat(query["end"][0])
            out = []
            for uid, e in self.calendars[entity]["events"].items():
                start = e["dtstart"]
                s = datetime.fromisoformat(start) if "T" in start else datetime.fromisoformat(start).replace(tzinfo=AMS)
                if begin <= s < finish:
                    d = lambda w: {"dateTime": w} if "T" in w else {"date": w}
                    out.append({"uid": uid, "summary": e["summary"], "description": e.get("description", ""),
                                "start": d(e["dtstart"]), "end": d(e["dtend"])})
            return 200, json.dumps(out).encode()
        if method == "POST" and path == "/config/config_entries/flow":
            self.counter += 1
            fid = f"flow{self.counter}"
            self.flows[fid] = True
            return 200, json.dumps({"type": "form", "flow_id": fid, "step_id": "user",
                                    "data_schema": [{"name": "calendar_name", "type": "string"}]}).encode()
        if method == "POST" and path.startswith("/config/config_entries/flow/"):
            user_input = json.loads(body)
            name = user_input["calendar_name"]
            entity = "calendar." + re.sub(r"\W+", "_", name.lower())
            self.calendars[entity] = {"name": name, "job_titles": 7, "events": {}}
            return 200, json.dumps({"type": "create_entry"}).encode()
        return 404, b""

    # Websocket
    def websocket(self, url, timeout):
        return _Ws(self)

    def run(self, command):
        self.commands.append(command)
        kind, entity = command["type"], command["entity_id"]
        events = self.calendars[entity]["events"]
        if kind == "calendar/event/create":
            self.counter += 1
            events[f"ha-{self.counter}"] = dict(command["event"])
        elif kind == "calendar/event/update":
            events[command["uid"]] = dict(command["event"])
        elif kind == "calendar/event/delete":
            del events[command["uid"]]
        return {"id": command["id"], "type": "result", "success": True, "result": None}

    def own(self, entity):
        return {u: e for u, e in self.calendars[entity]["events"].items() if "[rooster-app:" in e.get("description", "")}


class _Ws:
    def __init__(self, ha):
        self.ha, self.queue, self.open = ha, ['{"type": "auth_required"}'], True

    def recv(self):
        return self.queue.pop(0)

    def send(self, text):
        message = json.loads(text)
        if message["type"] == "auth":
            self.queue.append(json.dumps({"type": "auth_ok" if self.ha.access else "auth_invalid"}))
        else:
            self.queue.append(json.dumps(self.ha.run(message)))

    def close(self):
        self.open = False


def _client(ha):
    return HaClient(token="secret", opener=ha.opener, websocket=ha.websocket)


def _shift(day=date(2026, 10, 14), **changes):
    base = {
        "date": day, "start_minutes": 9 * 60, "end_minutes": 18 * 60, "break_minutes": 45,
        "total_minutes": 495, "store": "Sittard", "store_code": "S1", "department": "Verkoop",
        "department_code": "07", "department_id": 3, "breaks": [], "unique_key": shift_uid(day),
    }
    base.update(changes)
    return base


def _leave():
    return {"first_day": date(2026, 10, 20), "last_day": date(2026, 10, 21), "code": "V", "description": "Vakantie",
            "unique_key": "verlof-2026-10-20-2026-10-21-v@rooster-app"}


def _calendar(name="Werk", job_titles=7, events=None):
    return {"name": name, "job_titles": job_titles, "events": events or {}}


def test_a_new_calendar_is_called_werk_plus_the_company_name():
    import pathlib
    pathlib.Path(storage.DATA_DIR, "options.json").write_text(json.dumps({"tenant": "odido"}))
    assert storage.ha_default_name() == "Werk Odido"
    ha = FakeHa()
    storage.save_shifts([_shift()])
    report = mirror_to_ha(storage, TODAY, client=_client(ha))
    assert report["completed"] and report["created"] == 1
    assert storage.read_ha()["entity"] == "calendar.werk_odido"
    assert ha.calendars["calendar.werk_odido"]["name"] == "Werk Odido"
    (event,) = ha.calendars["calendar.werk_odido"]["events"].values()
    assert event["dtstart"] == "2026-10-14T09:00:00+02:00" and event["dtend"] == "2026-10-14T18:00:00+02:00"
    assert event["summary"] == "18:00 - Sittard"
    assert "Uurcode" not in event["description"] and event["description"].rstrip().endswith("]")


def test_without_a_company_name_it_is_called_werk():
    assert storage.ha_default_name() == "Werk"


def test_an_existing_calendar_with_that_name_is_used_and_not_duplicated():
    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    storage.save_shifts([_shift()])
    mirror_to_ha(storage, TODAY, client=_client(ha))
    assert list(ha.calendars) == ["calendar.werk"]
    assert len(ha.own("calendar.werk")) == 1


def test_a_second_round_does_nothing_and_a_change_updates_and_deletes():
    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    storage.save_shifts([_shift(), _shift(date(2026, 10, 15))])
    mirror_to_ha(storage, TODAY, client=_client(ha))
    n = len(ha.commands)
    report = mirror_to_ha(storage, TODAY, client=_client(ha))
    assert (report["created"], report["updated"], report["deleted"]) == (0, 0, 0)
    assert len(ha.commands) == n
    storage.set_icloud_title("Werken {filiaal}")
    report = mirror_to_ha(storage, TODAY, client=_client(ha))
    assert report["updated"] == 2
    assert {e["summary"] for e in ha.own("calendar.werk").values()} == {"Werken Sittard"}
    storage.save_shifts([_shift()])
    with storage.connection() as conn:
        conn.execute("DELETE FROM shifts WHERE date = '2026-10-15'")
    report = mirror_to_ha(storage, TODAY, client=_client(ha))
    assert report["deleted"] == 1 and len(ha.own("calendar.werk")) == 1


def test_the_users_own_events_stay():
    own = {"x1": {"summary": "Tandarts", "description": "", "dtstart": "2026-10-14T10:00:00+02:00", "dtend": "2026-10-14T11:00:00+02:00"}}
    ha = FakeHa({"calendar.werk": _calendar("Werk", events=own)})
    storage.save_shifts([_shift()])
    mirror_to_ha(storage, TODAY, client=_client(ha))
    storage.save_shifts([])
    with storage.connection() as conn:
        conn.execute("DELETE FROM shifts")
    mirror_to_ha(storage, TODAY, client=_client(ha))
    assert list(ha.calendars["calendar.werk"]["events"]) == ["x1"]


def test_leave_only_goes_along_when_enabled_and_is_a_whole_day():
    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    storage.replace_leave_of_years([2026], [_leave()])
    mirror_to_ha(storage, TODAY, client=_client(ha))
    assert ha.own("calendar.werk") == {}
    storage.meta_set("leave_to_calendar", "1")
    mirror_to_ha(storage, TODAY, client=_client(ha))
    (event,) = ha.own("calendar.werk").values()
    assert event["dtstart"] == "2026-10-20" and event["dtend"] == "2026-10-22"
    storage.meta_set("leave_to_calendar", "0")
    mirror_to_ha(storage, TODAY, client=_client(ha))
    assert ha.own("calendar.werk") == {}


def test_the_hour_code_filter_also_applies_to_the_ha_calendar():
    storage.save_shifts([_shift(hour_code_id=7), _shift(date(2026, 10, 15))])
    with storage.connection() as conn:
        conn.execute("INSERT INTO hour_codes (id, code, name, present) VALUES (7, 'PM', 'Opname min', 0)")
    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    mirror_to_ha(storage, TODAY, client=_client(ha))
    assert len(ha.own("calendar.werk")) == 1


def test_disabled_sends_nothing_and_neither_does_a_missing_addon(monkeypatch):
    ha = FakeHa()
    storage.write_ha({"enabled": False})
    assert mirror_to_ha(storage, TODAY, client=_client(ha)) == {"completed": False}
    storage.write_ha({"enabled": True})
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    assert mirror_to_ha(storage, TODAY) == {"completed": False}


def test_no_access_gives_a_clear_message_and_no_crash():
    ha = FakeHa(access=False)
    report = mirror_to_ha(storage, TODAY, client=_client(ha))
    assert report["completed"] is False and "toestemming" in report["error"]
    assert "toestemming" in storage.read_ha_status()["error"]


def test_a_calendar_without_write_access_is_refused():
    ha = FakeHa({"calendar.feestdagen": _calendar("Feestdagen", job_titles=0)})
    storage.write_ha({"entity": "calendar.feestdagen"})
    report = mirror_to_ha(storage, TODAY, client=_client(ha))
    assert report["completed"] is False and "geen afspraken" in report["error"]


def test_a_duplicate_event_of_ours_is_removed():
    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    storage.save_shifts([_shift()])
    mirror_to_ha(storage, TODAY, client=_client(ha))
    (uid, event), = ha.own("calendar.werk").items()
    ha.calendars["calendar.werk"]["events"]["copy"] = dict(event)
    report = mirror_to_ha(storage, TODAY, client=_client(ha))
    assert report["deleted"] == 1 and len(ha.own("calendar.werk")) == 1


def test_disabling_only_removes_our_own_events():
    own = {"x1": {"summary": "Tandarts", "description": "", "dtstart": "2026-10-14T10:00:00+02:00", "dtend": "2026-10-14T11:00:00+02:00"}}
    ha = FakeHa({"calendar.werk": _calendar("Werk", events=own)})
    storage.save_shifts([_shift()])
    mirror_to_ha(storage, TODAY, client=_client(ha))
    result = delete_own_events(storage, "calendar.werk", client=_client(ha))
    assert result["deleted"] == 1 and not result["errors"]
    assert list(ha.calendars["calendar.werk"]["events"]) == ["x1"]


# --- Pages --------------------------------------------------------------------

def test_settings_shows_the_layout_without_an_addon(client, monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    for header in ("Rooster", "Agenda's", "iCloud", "Home Assistant-agenda", "Geavanceerd"):
        assert f"<summary>{header}</summary>" in html
    assert "<summary>Legacy</summary>" not in html
    assert "werkt alleen in de add-on" in html
    assert "Verlof ook in de agenda's zetten" in html
    assert "iCloud-agenda zetten" not in html


def test_saving_title_and_leave_applies_to_both_calendars(client, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Home Assistant-agenda" in html and "Aanzetten" not in html  # on by default
    token = csrf_from(html)
    answer = client.post("/settings/calendars/save",
                           data={"csrf_token": token, "title": "Werken {filiaal}", "leave": "on"},
                           headers=INGRESS, follow_redirects=True)
    assert answer.status_code == 200
    assert storage.icloud_title() == "Werken {filiaal}" and storage.leave_to_calendar() is True
    error = client.post("/settings/calendars/save", data={"csrf_token": token, "title": "{bestaatniet}"},
                       headers=INGRESS, follow_redirects=True)
    assert "Onbekend veld" in error.get_data(as_text=True)


def test_disconnecting_icloud_keeps_title_and_leave():
    storage.set_icloud_title("Werken {filiaal}")
    storage.meta_set("leave_to_calendar", "1")
    storage.disconnect_icloud()
    assert storage.icloud_title() == "Werken {filiaal}" and storage.leave_to_calendar() is True


def test_disabling_asks_for_confirmation_first(client, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    html = client.get("/settings/calendars/ha/disable", headers=INGRESS).get_data(as_text=True)
    assert "Home Assistant-agenda uitzetten?" in html and "Annuleren" in html
    assert storage.read_ha()["enabled"] is True


# --- Background tasks -------------------------------------------------------------

def _wait():
    import time

    import icloud_admin

    for _ in range(200):
        state = icloud_admin.task_state()
        if state is None or state["status"] != "running":
            return state
        time.sleep(0.05)
    raise AssertionError("taak klaar")


def _fake_in_app(monkeypatch, ha):
    import icloud_admin

    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    monkeypatch.setattr(ha_calendar, "default_opener", ha.opener)
    monkeypatch.setattr(ha_calendar, "default_websocket", ha.websocket)
    icloud_admin._task = None


def _post(client, path, **data):
    token = csrf_from(client.get("/settings", headers=INGRESS).get_data(as_text=True))
    return client.post(path, data={"csrf_token": token, **data}, headers=INGRESS, follow_redirects=True)


def test_renaming_the_calendar_changes_the_name_in_home_assistant(client, monkeypatch):
    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    _fake_in_app(monkeypatch, ha)
    storage.write_ha({"entity": "calendar.werk", "calendar_name": "Werk"})
    html = client.get("/settings/calendars/ha/name", headers=INGRESS).get_data(as_text=True)
    assert 'value="Werk"' in html and "De afspraken blijven staan" in html
    _post(client, "/settings/calendars/ha/name", name="Mijn werk")
    assert ha.commands[-1]["type"] == "config/entity_registry/update"
    assert ha.commands[-1]["name"] == "Mijn werk" and ha.commands[-1]["entity_id"] == "calendar.werk"
    assert storage.read_ha()["calendar_name"] == "Mijn werk" and storage.read_ha()["entity"] == "calendar.werk"


def test_a_name_chosen_before_the_calendar_exists_is_used_when_creating_it(client, monkeypatch):
    ha = FakeHa()
    _fake_in_app(monkeypatch, ha)
    _post(client, "/settings/calendars/ha/name", name="Mijn werk")
    assert storage.read_ha()["name"] == "Mijn werk" and ha.calendars == {}
    storage.save_shifts([_shift()])
    mirror_to_ha(storage, TODAY, client=_client(ha))
    assert ha.calendars["calendar.mijn_werk"]["name"] == "Mijn werk"


def test_an_empty_name_is_refused(client, monkeypatch):
    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    _fake_in_app(monkeypatch, ha)
    storage.write_ha({"entity": "calendar.werk"})
    html = _post(client, "/settings/calendars/ha/name", name="  ").get_data(as_text=True)
    assert "Geef de agenda een naam" in html and ha.commands == []


def test_disabling_clears_the_events_and_enabling_fills_them_again(client, monkeypatch):
    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    _fake_in_app(monkeypatch, ha)
    storage.save_shifts([_shift()])
    mirror_to_ha(storage, TODAY, client=_client(ha))
    assert len(ha.own("calendar.werk")) == 1
    _post(client, "/settings/calendars/ha/disable")
    assert _wait()["status"] == "done"
    assert storage.read_ha()["enabled"] is False and ha.own("calendar.werk") == {}
    import icloud_admin
    icloud_admin._task = None
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Aanzetten en agenda vullen" in html
    _post(client, "/settings/calendars/ha/enable")
    assert _wait()["status"] == "done"
    assert storage.read_ha()["enabled"] is True and len(ha.own("calendar.werk")) == 1


def test_changing_the_title_updates_the_ha_calendar_through_the_task(client, monkeypatch):
    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    _fake_in_app(monkeypatch, ha)
    storage.save_shifts([_shift()])
    mirror_to_ha(storage, TODAY, client=_client(ha))
    _post(client, "/settings/calendars/save", title="{begintijd}-{eindtijd} {filiaal}")
    assert _wait()["status"] == "done"
    assert {e["summary"] for e in ha.own("calendar.werk").values()} == {"09:00-18:00 Sittard"}


def test_disabling_without_access_offers_to_disable_anyway(client, monkeypatch):
    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    _fake_in_app(monkeypatch, ha)
    storage.write_ha({"entity": "calendar.werk"})
    ha.access = False
    _post(client, "/settings/calendars/ha/disable")
    state = _wait()
    assert state["status"] == "error" and "disable_ha_keep_events" in state["actions"]
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Toch uitzetten zonder afspraken te wissen" in html
    _post(client, "/settings/icloud/task/disable_ha_keep_events")
    assert storage.read_ha()["enabled"] is False


def test_the_icloud_flow_has_three_steps_without_title_and_leave(client, monkeypatch):
    import icloud_admin

    class Fake:
        def __init__(self, *a, **k):
            pass

        def list_calendars(self):
            return [{"url": "https://caldav.icloud.com/1/", "name": "Gezin", "label": "Gezin"}]

    monkeypatch.setattr(icloud_admin, "IcloudClient", Fake)
    _post(client, "/settings/icloud/login", email="a@b.nl", password="pw")
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "stap 1 van 3" in html
    _post(client, "/settings/icloud/step", calendar="0", action="next")
    html = _post(client, "/settings/icloud/step", reminder_hours="3", action="next").get_data(as_text=True)
    assert "stap 3 van 3" in html and "Titel" not in html.split("stap 3 van 3")[1].split("</section>")[0]
    assert storage.reminder_hours() == 2  # only stored on save


def test_the_first_start_after_the_update_fills_the_calendar_without_mymanus(monkeypatch):
    import main

    ha = FakeHa({"calendar.werk": _calendar("Werk")})
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    monkeypatch.setattr(ha_calendar, "default_opener", ha.opener)
    monkeypatch.setattr(ha_calendar, "default_websocket", ha.websocket)
    monkeypatch.setattr(main, "now", lambda: datetime(2026, 10, 12, 8, 0, tzinfo=AMS))
    storage.save_shifts([_shift()])
    main._ha_first_fill()
    assert len(ha.own("calendar.werk")) == 1
    n = len(ha.commands)
    main._ha_first_fill()  # second time: already done
    assert len(ha.commands) == n


def test_the_last_time_is_shown_as_ago_and_not_as_iso(client, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    storage.set_ha_status(report="Klaar", latest="2026-12-19T13:04:29+01:00")
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "T13:04:29" not in html and "geleden" in html
    assert "Laatste keer: nog niet" not in html.split("Home Assistant-agenda</summary>")[1]
