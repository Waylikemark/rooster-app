"""iCloud-agenda tegen een nagebootste CalDAV-server.

Geen echte Apple-account, geen echt app-wachtwoord, geen echte namen.
"""
import os
from datetime import date

import pytest

import storage
from ics import ics_for_icloud, core_of_ics, shift_uid, uid_for_icloud
from conftest import INGRESS, csrf_from
from icloud import (
    IcloudClient,
    IcloudError,
    _events_from,
    _wanted_events,
    mirror_to_icloud,
    report_text,
    delete_previous_preview,
    preview_previous_calendar,
)
from manus import ManusError

EMAIL = "voorbeeld@icloud.com"
PASSWORD = "abcd-efgh-ijkl-mnop"
CALENDAR = "https://p01-caldav.icloud.com/123/calendars/gezin/"
OTHERS = "https://p01-caldav.icloud.com/123/calendars/werk/"
TODAY = date(2026, 10, 10)


def _shift(**changes):
    base = {
        "date": date(2026, 10, 10),
        "start_minutes": 9 * 60,
        "end_minutes": 18 * 60,
        "break_minutes": 45,
        "total_minutes": 495,
        "store": "Bouwmarkt Voorbeeld",
        "store_code": "BV01",
        "department": "Verkoop",
        "department_code": "07",
        "department_id": 3,
        "breaks": [],
        "unique_key": shift_uid(date(2026, 10, 10)),
    }
    base.update(changes)
    return base


def _leave():
    return {
        "first_day": date(2026, 11, 4),
        "last_day": date(2026, 11, 5),
        "code": "V",
        "description": "Vakantie",
        "unique_key": "verlof-2026-11-04-2026-11-05-v@rooster-app",
    }


def _set_icloud(**changes):
    record = {
        "email": EMAIL,
        "password": PASSWORD,
        "enabled": True,
        "calendar_url": CALENDAR,
        "calendar_name": "Gezin",
    }
    record.update(changes)
    storage.write_icloud(record)
    return storage.read_icloud()


class FakeCalendar:
    def __init__(self, extra=None):
        self.extra = list(extra or [])
        self.stored = {}
        self.written = []
        self.deleted = []
        self.counter = 0

    def events(self, calendar_url, first_day, last_day):
        own = [
            {"href": href, "etag": value["etag"], "ics": value["ics"]}
            for href, value in self.stored.items()
        ]
        return own + list(self.extra)

    def write(self, href, ics, etag, marker):
        self.written.append((href, ics, etag, marker))
        self.counter += 1
        self.stored[href] = {"etag": f'"e{self.counter}"', "ics": ics}

    def delete(self, href, etag, marker):
        self.deleted.append((href, etag, marker))
        self.stored.pop(href, None)
        self.extra = [event for event in self.extra if event["href"] != href]

    def haal(self, href):
        if href in self.stored:
            value = self.stored[href]
            return {"href": href, "etag": value["etag"], "ics": value["ics"]}
        for event in self.extra:
            if event["href"] == href:
                return event
        return None


def _ics_scriptable(
    when="20261012T090000",
    finish="20261012T170000",
    uid="scriptable-1@icloud.com",
    summary="17:00 - Bouwmarkt Voorbeeld",
    note=None,
    extra=None,
):
    if note is None:
        note = "\\n".join([
            "Locatie: Bouwmarkt Voorbeeld (BV01)",
            "Afdeling: 03 - Voorbeeld",
            "Werktijd: 6u15m",
            "Pauze: 0u45m",
            "",
            "[AUTO-ADDED]",
        ])
    lines = [
        "BEGIN:VCALENDAR",
        "BEGIN:VTIMEZONE",
        "TZID:Europe/Amsterdam",
        "BEGIN:DAYLIGHT",
        "DTSTART:19700329T020000",
        "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU",
        "END:DAYLIGHT",
        "END:VTIMEZONE",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTART;TZID=Europe/Amsterdam:{when}",
        f"DTEND;TZID=Europe/Amsterdam:{finish}",
        f"SUMMARY:{summary}",
        f"DESCRIPTION:{note}",
    ]
    if extra:
        lines.extend(extra)
    lines.extend(["END:VEVENT", "END:VCALENDAR"])
    return "\r\n".join(lines)


def _ics_family():
    return "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "UID:oma@icloud.com",
        "DTSTART;TZID=Europe/Amsterdam:20261012T150000",
        "DTEND;TZID=Europe/Amsterdam:20261012T180000",
        "SUMMARY:Verjaardag van oma",
        "DESCRIPTION:taart\\n\\n[AUTO-ADDED]",
        "END:VEVENT",
        "END:VCALENDAR",
    ])


def test_uit_stuurt_niets():
    _set_icloud(enabled=False)
    fake = FakeCalendar()
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["completed"] is False
    assert fake.written == []
    assert fake.deleted == []


def test_spiegel_is_een_keer_genoeg_en_laat_anderen_staan():
    storage.meta_set("leave_to_calendar", "1")
    conf = _set_icloud()
    old = ics_for_icloud(_shift(date=date(2026, 7, 31), unique_key="dienst-2026-07-31-540-1080-3@rooster-app"), None, conf["marker"])
    outside = {
        "href": "https://p01-caldav.icloud.com/123/calendars/gezin/buiten.ics",
        "etag": '"oud"',
        "ics": old[1],
    }
    foreign = {
        "href": "https://p01-caldav.icloud.com/123/calendars/gezin/familie.ics",
        "etag": '"fam"',
        "ics": _ics_family(),
    }
    scriptable = {
        "href": "https://p01-caldav.icloud.com/123/calendars/gezin/scriptable.ics",
        "etag": '"scr"',
        "ics": _ics_scriptable(),
    }
    gone_uid, gone_ics = ics_for_icloud(
        _shift(date=date(2026, 10, 11), unique_key="dienst-2026-10-11-540-1080-3@rooster-app"),
        None,
        conf["marker"],
    )
    gone = {
        "href": "https://p01-caldav.icloud.com/123/calendars/gezin/weg.ics",
        "etag": '"weg"',
        "ics": gone_ics,
    }
    storage.save_shifts([_shift()])
    storage.replace_leave_of_years([2026], [_leave()])
    fake = FakeCalendar(extra=[outside, foreign, gone, scriptable])
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["completed"] is True
    assert report["created"] == 2
    assert report["deleted"] == 1
    assert report["deleted"] == 1
    assert fake.deleted[0][0] == gone["href"]
    assert all(href != foreign["href"] for href, _etag, _marker in fake.deleted)
    assert all(href != outside["href"] for href, _etag, _marker in fake.deleted)
    assert all(href != scriptable["href"] for href, _etag, _marker in fake.deleted)
    bodies = [ics for _href, ics, etag, _marker in fake.written]
    assert all(etag is None for _href, _ics, etag, _marker in fake.written)
    cores = [core_of_ics(ics) for ics in bodies]
    assert any(core["summary"] == "18:00 - Bouwmarkt Voorbeeld" for core in cores)
    assert any("Afdeling: 07 - Verkoop" in core["description"] for core in cores)
    assert any("Werktijd: 8u15m" in core["description"] for core in cores)
    assert any("Pauze: 0u45m" in core["description"] for core in cores)
    assert any(core["description"].endswith("[AUTO-ADDED]") for core in cores)
    assert any(core["reminder"] == "-PT2H" for core in cores)
    assert all("LOCATION" not in ics and "\nURL:" not in ics for ics in bodies)
    assert any("DTSTART;TZID=Europe/Amsterdam:20261010T090000" in ics for ics in bodies)
    assert any(f"X-ROOSTER-APP:{conf['marker']}" in ics for ics in bodies)
    assert any("DTSTART;VALUE=DATE:20261104" in ics for ics in bodies)
    assert any("DTEND;VALUE=DATE:20261106" in ics for ics in bodies)
    assert all(uid_for_icloud("x", conf["marker"]).split("@", 1)[1] == conf["marker"] for _h, ics, _e, _k in fake.written)
    assert "2 nieuw" in storage.read_icloud_status()["report"]
    assert "al gelijk" not in storage.read_icloud_status()["report"]

    fake.written.clear()
    fake.deleted.clear()
    again = mirror_to_icloud(storage, TODAY, client=fake)
    assert again["created"] == 0
    assert again["updated"] == 0
    assert again["deleted"] == 0
    assert fake.written == []

    stored = storage.all_shifts()
    changed = dict(stored[0])
    changed["store"] = "Bouwmarkt Andere"
    storage.replace_week(date(2026, 10, 10), date(2026, 10, 10), [changed])
    updated = mirror_to_icloud(storage, TODAY, client=fake)
    assert updated["updated"] == 1
    assert updated["created"] == 0
    assert fake.written[-1][2].startswith('"e')
    assert "Bouwmarkt Andere" in fake.written[-1][1]


def test_verdwenen_dienst_in_het_venster_gaat_weg():
    conf = _set_icloud()
    storage.save_shifts([_shift()])
    fake = FakeCalendar()
    mirror_to_icloud(storage, TODAY, client=fake)
    storage.replace_week(date(2026, 10, 10), date(2026, 10, 10), [])
    fake.deleted.clear()
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["deleted"] == 1
    assert fake.deleted[0][2] == conf["marker"]


def test_wachtwoord_blijft_uit_de_fout_en_het_bestand_is_afgeschermd():
    class Opener:
        def __init__(self):
            self.calls = []

        def __call__(self, method, url, headers, body, timeout):
            self.calls.append(url)
            return 401, {}, f"echo {PASSWORD}".encode()

    opener = Opener()
    client = IcloudClient(EMAIL, PASSWORD, opener=opener)
    with pytest.raises(IcloudError) as found:
        client.calendar_listing()
    assert found.value.status == 401
    assert "weigerde" in str(found.value)
    assert PASSWORD not in str(found.value)
    assert opener.calls == ["https://caldav.icloud.com/"]

    old = os.umask(0)
    try:
        _set_icloud()
        mode = os.stat(storage.ICLOUD_PATH).st_mode & 0o777
    finally:
        os.umask(old)
    assert mode == 0o600
    first = storage.read_icloud()["marker"]
    storage.write_icloud({"email": "ander@icloud.com", "password": None})
    again = storage.read_icloud()
    assert again["marker"] == first
    assert again["password"] == PASSWORD
    assert again["calendar_url"] == ""


def test_doorverwijzing_blijft_bij_icloud_en_leest_gedeelde_agendas():
    class Opener:
        def __init__(self):
            self.urls = []

        def __call__(self, method, url, headers, body, timeout):
            self.urls.append(url)
            if url == "https://caldav.icloud.com/":
                return 301, {"Location": "https://p01-caldav.icloud.com/"}, b""
            if url == "https://p01-caldav.icloud.com/":
                return 207, {}, b"""<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:">
  <d:response>
    <d:href>/</d:href>
    <d:propstat>
      <d:prop>
        <d:current-user-principal><d:href>/123/principal/</d:href></d:current-user-principal>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>
</d:multistatus>"""
            if url.endswith("/principal/"):
                return 207, {}, b"""<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:response>
    <d:href>/123/principal/</d:href>
    <d:propstat>
      <d:prop>
        <c:calendar-home-set><d:href>/123/calendars/</d:href></c:calendar-home-set>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>
</d:multistatus>"""
            if url.endswith("/calendars/"):
                assert "If-Match" not in headers
                return 207, {}, """<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:response>
    <d:href>/123/calendars/</d:href>
    <d:propstat>
      <d:prop>
        <d:resourcetype><d:collection/></d:resourcetype>
        <d:displayname>home</d:displayname>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>
  <d:response>
    <d:href>/123/calendars/gezin/</d:href>
    <d:propstat>
      <d:prop>
        <d:resourcetype><d:collection/><c:calendar/></d:resourcetype>
        <d:displayname>Gezin</d:displayname>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>
  <d:response>
    <d:href>/123/calendars/inbox/</d:href>
    <d:propstat>
      <d:prop>
        <d:resourcetype><c:schedule-inbox/></d:resourcetype>
        <d:displayname>In</d:displayname>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>
</d:multistatus>""".encode()
            return 404, {}, b""

    opener = Opener()
    listing = IcloudClient(EMAIL, PASSWORD, opener=opener).calendar_listing()
    assert [calendar["name"] for calendar in listing] == ["Gezin"]
    assert listing[0]["url"] == "https://p01-caldav.icloud.com/123/calendars/gezin/"
    assert opener.urls[0] == "https://caldav.icloud.com/"
    assert all(url.startswith("https://") and "icloud.com" in url for url in opener.urls)


def test_doorverwijzing_naar_een_andere_site_stuurt_het_wachtwoord_niet():
    class Opener:
        def __init__(self):
            self.urls = []

        def __call__(self, method, url, headers, body, timeout):
            self.urls.append(url)
            return 301, {"Location": "https://evil.example/stel"}, b""

    opener = Opener()
    with pytest.raises(IcloudError) as found:
        IcloudClient(EMAIL, PASSWORD, opener=opener).calendar_listing()
    assert "niet bij iCloud" in str(found.value)
    assert opener.urls == ["https://caldav.icloud.com/"]
    assert PASSWORD not in str(found.value)


def test_put_met_verouderde_etag_zet_een_weggehaalde_afspraak_opnieuw():
    class Opener:
        def __init__(self):
            self.calls = []

        def __call__(self, method, url, headers, body, timeout):
            self.calls.append((method, headers.get("If-Match"), headers.get("If-None-Match")))
            if method == "PUT" and headers.get("If-Match"):
                return 404, {}, b""
            if method == "GET":
                return 404, {}, b""
            if method == "PUT" and headers.get("If-None-Match") == "*":
                return 201, {"ETag": '"terug"'}, b""
            return 500, {}, b""

    opener = Opener()
    client = IcloudClient(EMAIL, PASSWORD, opener=opener)
    href = "https://p01-caldav.icloud.com/123/calendars/gezin/dienst.ics"
    client.write(href, "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", '"weg"', "marker")
    assert opener.calls == [
        ("PUT", '"weg"', None),
        ("PUT", None, "*"),
    ]


def test_lege_agenda_zet_elke_dienst_een_keer_terug():
    conf = _set_icloud()
    rows = [
        _shift(unique_key="dienst-2026-10-10-540-1080-3@rooster-app"),
        _shift(unique_key=shift_uid(date(2026, 10, 10), "42")),
        _shift(
            date=date(2026, 10, 11),
            start_minutes=10 * 60,
            end_minutes=15 * 60,
            break_minutes=0,
            total_minutes=300,
            unique_key=shift_uid(date(2026, 10, 11), "7"),
        ),
    ]
    with storage.connection() as conn:
        for shift in rows:
            conn.execute(
                """
                INSERT INTO shifts (
                    date, start_minutes, end_minutes, break_minutes, total_minutes,
                    store, store_code, department, department_code, department_id, breaks_json, unique_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)
                """,
                (
                    shift["date"].isoformat(),
                    shift["start_minutes"],
                    shift["end_minutes"],
                    shift["break_minutes"],
                    shift["total_minutes"],
                    shift["store"],
                    shift["store_code"],
                    shift["department"],
                    shift["department_code"],
                    shift["department_id"],
                    shift["unique_key"],
                ),
            )
    with storage.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM shifts").fetchone()[0] == 3
    assert len(storage.all_shifts()) == 2
    fake = FakeCalendar()
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["completed"] is True
    assert report["error"] == ""
    assert report["created"] == 2
    assert report["updated"] == 0
    assert report["deleted"] == 0
    assert len(fake.written) == 2
    assert all(etag is None for _href, _ics, etag, _marker in fake.written)
    uids = {core_of_ics(ics)["uid"] for _href, ics, _etag, _marker in fake.written}
    assert uid_for_icloud(shift_uid(date(2026, 10, 10), "42"), conf["marker"]) in uids
    assert uid_for_icloud(shift_uid(date(2026, 10, 11), "7"), conf["marker"]) in uids
    assert uid_for_icloud("dienst-2026-10-10-540-1080-3@rooster-app", conf["marker"]) not in uids
    fake.written.clear()
    fake.deleted.clear()
    again = mirror_to_icloud(storage, TODAY, client=fake)
    assert again["created"] == 0
    assert again["updated"] == 0
    assert again["deleted"] == 0
    assert again["error"] == ""
    assert fake.written == []
    assert fake.deleted == []


def test_put_gebruikt_if_match_en_raakt_een_vreemde_afspraak_niet():
    class Opener:
        def __init__(self):
            self.calls = []

        def __call__(self, method, url, headers, body, timeout):
            self.calls.append((method, headers.get("If-Match"), headers.get("If-None-Match")))
            if method == "PUT" and headers.get("If-None-Match") == "*":
                return 412, {}, b""
            if method == "GET":
                return 200, {"ETag": '"van-een-ander"'}, b"""BEGIN:VCALENDAR
BEGIN:VEVENT
UID:van-oma@icloud.com
SUMMARY:Afspraak
DTSTART;TZID=Europe/Amsterdam:20261010T100000
DTEND;TZID=Europe/Amsterdam:20261010T110000
END:VEVENT
END:VCALENDAR
"""
            return 500, {}, b""

    opener = Opener()
    client = IcloudClient(EMAIL, PASSWORD, opener=opener)
    href = "https://p01-caldav.icloud.com/123/calendars/gezin/nieuw.ics"
    with pytest.raises(IcloudError) as found:
        client.write(href, "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", None, "marker")
    assert "blijft staan" in str(found.value)
    assert opener.calls[0][2] == "*"
    assert opener.calls[0][1] is None


def _wait_for_task():
    """De taak draait in een eigen thread. Zonder wachten lekt hij naar de volgende test."""
    import time

    import icloud_admin

    for _ in range(200):
        state = icloud_admin.task_state()
        if not state or state["status"] != "running":
            # Het slot gaat pas na de laatste statuswijziging open.
            if icloud_admin._sync_lock.acquire(timeout=5):
                icloud_admin._sync_lock.release()
            return state
        time.sleep(0.02)
    raise AssertionError("de taak werd niet klaar")


@pytest.fixture
def none_task():
    import icloud_admin

    icloud_admin._task = None
    yield
    _wait_for_task()
    icloud_admin._task = None


def _post(client, path, **fields):
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    return client.post(
        path, data={"csrf_token": csrf_from(html), **fields}, headers=INGRESS, follow_redirects=True,
    ).get_data(as_text=True)


def test_inloggen_en_instellen_tonen_het_wachtwoord_nooit(client, monkeypatch, none_task):
    import icloud_admin

    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "account.apple.com" in html
    assert "iCloud ontkoppelen" not in html

    class FakeClient:
        def __init__(self, email, password, opener=None, timeout=20):
            assert (email, password) == (EMAIL, PASSWORD)

        def calendar_listing(self):
            return [{"name": "Gezin", "label": "Gezin", "url": CALENDAR}]

    filled = []

    def fake_mirror(storage_arg, today, client=None, again=False, progress=None):
        filled.append(storage.read_icloud()["calendar_url"])
        return {"completed": True, "calendar_name": "Gezin", "error": ""}

    monkeypatch.setattr(icloud_admin, "IcloudClient", FakeClient)
    monkeypatch.setattr(icloud_admin, "mirror_to_icloud", fake_mirror)
    monkeypatch.setattr(icloud_admin, "report_text", lambda report: "Klaar")

    html = _post(client, "/settings/icloud/login", email=EMAIL, password=PASSWORD)
    assert "Gezin" in html and "stap 1 van 3" in html
    assert PASSWORD not in html
    assert storage.read_icloud()["password"] == PASSWORD
    assert storage.read_icloud()["enabled"] is False

    html = _post(client, "/settings/icloud/step", action="next", calendar="0")
    assert 'name="reminder_hours" type="number" min="0" max="48" value="2"' in html
    html = _post(client, "/settings/icloud/step", action="next", reminder_hours="3")
    assert "3 uur voor de dienst" in html
    html = _post(client, "/settings/icloud/step", action="next")
    assert PASSWORD not in html
    assert _wait_for_task()["status"] == "done"
    assert filled == [CALENDAR]
    assert storage.read_icloud()["enabled"] is True
    assert storage.reminder_hours() == 3


def test_een_geweigerd_wachtwoord_wordt_niet_bewaard(client, monkeypatch, none_task):
    import icloud_admin

    class Refuses:
        def __init__(self, *args, **kwargs):
            pass

        def calendar_listing(self):
            raise IcloudError("Apple weigerde het e-mailadres of het app-wachtwoord.", 401)

    monkeypatch.setattr(icloud_admin, "IcloudClient", Refuses)
    html = _post(client, "/settings/icloud/login", email=EMAIL, password=PASSWORD)
    assert "weigerde" in html
    assert PASSWORD not in html
    assert storage.read_icloud()["password"] == ""


def test_agendalink_en_scriptable_opruimen_zijn_weg(client):
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Scriptable" not in html
    assert "Agendalink" not in html
    for path in ("/settings/token", "/settings/address", "/calendar/secret.ics"):
        assert client.get(path, headers=INGRESS).status_code == 404


def test_sync_schrijft_daarna_de_agenda(monkeypatch):
    import main

    monkeypatch.setattr(
        main,
        "synchronize",
        lambda *args, **kwargs: {"weeks": 1, "periods": 0, "warnings": []},
    )
    seen = {}

    def fake(storage_arg, today, client=None):
        seen["today"] = today
        return {"completed": True, "created": 1, "updated": 0, "deleted": 0, "error": ""}

    monkeypatch.setattr(main, "mirror_to_icloud", fake)
    outcome, text = main.run_sync()
    assert outcome == "success"
    assert seen["today"] == main.now().date()
    assert "1 nieuw" in text
    assert "al gelijk" not in text


def test_herinnering_staat_standaard_op_twee_uur():
    assert storage.reminder_hours() == 2


def test_oude_opruiminstelling_blijft_niet_bewaard():
    """Een bestand van 1.3.0 kan de vlag nog hebben. De volgende keer
    opslaan haalt hem weg, anders blijft een dode schakelaar in /data.
    """
    import json

    with open(storage.ICLOUD_PATH, "w", encoding="utf-8") as file:
        json.dump({
            "email": EMAIL,
            "password": PASSWORD,
            "enabled": True,
            "calendar_url": CALENDAR,
            "calendar_name": "Gezin",
            "marker": "ab12cd34",
            "cleanup": True,
            "old_marker": "iets-anders",
        }, file)
    read_back = storage.read_icloud()
    assert "cleanup" not in read_back
    assert "old_marker" not in read_back
    assert read_back["marker"] == "ab12cd34"
    storage.write_icloud({"enabled": True})
    with open(storage.ICLOUD_PATH, encoding="utf-8") as file:
        raw = json.load(file)
    assert "cleanup" not in raw
    assert "old_marker" not in raw
    assert raw["marker"] == "ab12cd34"
    assert raw["password"] == PASSWORD


def test_herinnering_komt_in_de_afspraak():
    _uid, ics = ics_for_icloud(_shift(), None, "ab12", reminder_hours=3)
    core = core_of_ics(ics)
    assert core["summary"] == "18:00 - Bouwmarkt Voorbeeld"
    assert "Locatie: Bouwmarkt Voorbeeld (BV01)" in core["description"]
    assert core["description"].endswith("[AUTO-ADDED]")
    assert core["reminder"] == "-PT3H"
    assert "X-ROOSTER-APP:ab12" in ics
    assert "LOCATION" not in ics


def test_andere_herinnering_werkt_de_afspraak_bij():
    conf = _set_icloud()
    storage.save_shifts([_shift()])
    fake = FakeCalendar()
    mirror_to_icloud(storage, TODAY, client=fake)
    storage.set_reminder_hours(1)
    fake.written.clear()
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["updated"] == 1
    assert "TRIGGER:-PT1H" in fake.written[-1][1]
    assert conf["marker"] in fake.written[-1][1]


def test_kern_negeert_het_tijdstempel():
    _uid, ics = ics_for_icloud(_shift(), None, "ab12", now=__import__("datetime").datetime(2026, 10, 10, tzinfo=__import__("datetime").timezone.utc))
    others = ics.replace("DTSTAMP:20261010T000000Z", "DTSTAMP:20261011T010000Z")
    assert core_of_ics(ics)["summary"] == "18:00 - Bouwmarkt Voorbeeld"
    assert core_of_ics(ics)["start"] == core_of_ics(others)["start"]
    from ics import same_event
    assert same_event(core_of_ics(ics), core_of_ics(others))


def test_andere_tijdzone_schrijft_de_afspraak_niet_opnieuw():
    _set_icloud()
    storage.save_shifts([_shift()])
    fake = FakeCalendar()
    mirror_to_icloud(storage, TODAY, client=fake)
    href = fake.written[-1][0]
    fake.stored[href]["ics"] = fake.stored[href]["ics"].replace(
        "TZOFFSETFROM:+0100", "TZOFFSETFROM:+0059", 1
    )
    fake.written.clear()
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["updated"] == 0
    assert report["created"] == 0
    assert report["deleted"] == 0
    assert fake.written == []


def test_vorige_agenda_toont_hooguit_tweehonderd():
    conf = _set_icloud()
    extra = []
    for number in range(201):
        _uid, ics = ics_for_icloud(
            _shift(unique_key=shift_uid(date(2026, 10, 10), str(number))),
            None,
            conf["marker"],
        )
        extra.append({
            "href": f"{OTHERS}s{number:03d}.ics",
            "etag": f'"{number}"',
            "ics": ics,
        })
    extra.append({
        "href": OTHERS + "scriptable.ics",
        "etag": '"s"',
        "ics": _ics_scriptable(),
    })
    fake = FakeCalendar(extra=extra)
    storage.put_previous_calendar(OTHERS, "Werk")
    example = preview_previous_calendar(storage, TODAY, client=fake)
    assert example["total"] == 201
    assert len(example["events"]) == 200
    assert fake.deleted == []
    report = delete_previous_preview(storage, example["token"], client=fake)
    assert report["deleted"] == 200
    assert all(not href.endswith("scriptable.ics") for href, _etag, _marker in fake.deleted)


def test_verloren_bestand_neemt_het_kenmerk_uit_de_agenda_over():
    conf = _set_icloud()
    original = conf["marker"]
    storage.save_shifts([_shift()])
    fake = FakeCalendar()
    first = mirror_to_icloud(storage, TODAY, client=fake)
    assert first["created"] == 1
    os.remove(storage.ICLOUD_PATH)
    storage.write_icloud({
        "email": EMAIL,
        "password": PASSWORD,
        "enabled": True,
        "calendar_url": CALENDAR,
        "calendar_name": "Gezin",
    })
    assert storage.read_icloud()["marker"] != original
    fake.written.clear()
    fake.deleted.clear()
    again = mirror_to_icloud(storage, TODAY, client=fake)
    assert again["created"] == 0
    assert again["deleted"] == 0
    assert storage.read_icloud()["marker"] == original


def test_leeg_kenmerk_wordt_uit_de_agenda_gelezen():
    conf = _set_icloud()
    original = conf["marker"]
    storage.save_shifts([_shift()])
    fake = FakeCalendar()
    mirror_to_icloud(storage, TODAY, client=fake)
    raw = open(storage.ICLOUD_PATH, encoding="utf-8").read()
    import json
    data = json.loads(raw)
    data["marker"] = ""
    storage.write_file_0600(storage.ICLOUD_PATH, json.dumps(data))
    fake.written.clear()
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["created"] == 0
    assert report["deleted"] == 0
    assert storage.read_icloud()["marker"] == original


def test_meerdere_kenmerken_maken_geen_tweede_reeks():
    _set_icloud()
    storage.save_shifts([_shift()])
    _, one = ics_for_icloud(_shift(), None, "aaaa1111")
    _, two = ics_for_icloud(
        _shift(date=date(2026, 10, 11), unique_key=shift_uid(date(2026, 10, 11), "9")),
        None,
        "bbbb2222",
    )
    fake = FakeCalendar(extra=[
        {"href": CALENDAR + "a.ics", "etag": '"1"', "ics": one},
        {"href": CALENDAR + "b.ics", "etag": '"2"', "ics": two},
    ])
    raw = __import__("json").loads(open(storage.ICLOUD_PATH, encoding="utf-8").read())
    raw["marker"] = ""
    storage.write_file_0600(storage.ICLOUD_PATH, __import__("json").dumps(raw))
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["completed"] is False
    assert "tweede reeks" in report["error"]
    assert fake.written == []


def test_dubbele_afspraak_van_ons_gaat_weg_een_familieafspraak_blijft():
    conf = _set_icloud()
    new = _shift(unique_key=shift_uid(date(2026, 10, 10), "42"))
    old = _shift(unique_key="dienst-2026-10-10-540-1080-3@rooster-app")
    with storage.connection() as conn:
        for shift in (old, new):
            conn.execute(
                """
                INSERT INTO shifts (
                    date, start_minutes, end_minutes, break_minutes, total_minutes,
                    store, store_code, department, department_code, department_id, breaks_json, unique_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)
                """,
                (
                    shift["date"].isoformat(),
                    shift["start_minutes"],
                    shift["end_minutes"],
                    shift["break_minutes"],
                    shift["total_minutes"],
                    shift["store"],
                    shift["store_code"],
                    shift["department"],
                    shift["department_code"],
                    shift["department_id"],
                    shift["unique_key"],
                ),
            )
    assert storage.remove_duplicate_shifts() == 1
    assert [shift["unique_key"] for shift in storage.all_shifts()] == [new["unique_key"]]
    _uid_old, ics_old = ics_for_icloud(old, None, conf["marker"])
    _uid_new, ics_new = ics_for_icloud(new, None, conf["marker"])
    family = {
        "href": CALENDAR + "familie.ics",
        "etag": '"fam"',
        "ics": _ics_family(),
    }
    fake = FakeCalendar(extra=[
        {"href": CALENDAR + "oud.ics", "etag": '"oud"', "ics": ics_old},
        {"href": CALENDAR + "nieuw.ics", "etag": '"nieuw"', "ics": ics_new},
        family,
    ])
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["completed"] is True
    assert report["created"] == 0
    assert [href for href, _etag, _marker in fake.deleted] == [CALENDAR + "oud.ics"]
    assert all(href != family["href"] for href, _etag, _marker in fake.deleted)


def test_verschoven_tijd_werkt_de_afspraak_bij():
    _set_icloud()
    shift = _shift(unique_key=shift_uid(date(2026, 10, 10), "42"))
    storage.save_shifts([shift])
    fake = FakeCalendar()
    first = mirror_to_icloud(storage, TODAY, client=fake)
    assert first["created"] == 1
    later = dict(shift)
    later["start_minutes"] = 10 * 60
    later["end_minutes"] = 17 * 60
    storage.replace_week(date(2026, 10, 10), date(2026, 10, 10), [later])
    fake.written.clear()
    fake.deleted.clear()
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["updated"] == 1
    assert report["created"] == 0
    assert report["deleted"] == 0
    assert "20261010T100000" in fake.written[-1][1]


def test_authorization_wordt_opnieuw_gezet_naar_een_andere_icloud_host():
    import base64

    expected = "Basic " + base64.b64encode(f"{EMAIL}:{PASSWORD}".encode()).decode()
    seen = []

    def opener(method, url, headers, body, timeout):
        seen.append((url, headers.get("Authorization"), body))
        if url == "https://caldav.icloud.com/x":
            return 302, {"Location": "https://p01-caldav.icloud.com/x"}, b""
        return 204, {}, b""

    client = IcloudClient(EMAIL, PASSWORD, opener=opener)
    status, _response_headers, _raw, _end = client._req(
        "PROPFIND",
        "https://caldav.icloud.com/x",
        {"Authorization": "Basic fout", "Depth": "0"},
        b"<xml/>",
    )
    assert status == 204
    assert [auth for _url, auth, _body in seen] == [expected, expected]
    assert seen[1][0] == "https://p01-caldav.icloud.com/x"
    assert seen[1][2] == b"<xml/>"
    assert "Basic fout" not in [auth for _url, auth, _body in seen]


def test_opener_volgt_een_redirect_niet_zelf():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    from icloud import default_opener

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/eerste":
                self.send_response(302)
                self.send_header("Location", "/tweede")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"second")

        def log_message(self, fmt, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _response_headers, body = default_opener(
            "GET", f"http://127.0.0.1:{server.server_address[1]}/eerste", {}, None, 2
        )
    finally:
        server.shutdown()
    assert status == 302
    assert b"second" not in body


def test_vorige_agenda_verwijdert_alleen_eigen_afspraken():
    conf = _set_icloud()
    _uid, own = ics_for_icloud(_shift(), None, conf["marker"])
    fake = FakeCalendar(extra=[
        {"href": OTHERS + "eigen.ics", "etag": '"e"', "ics": own},
        {"href": OTHERS + "familie.ics", "etag": '"f"', "ics": _ics_family()},
        {"href": OTHERS + "scriptable.ics", "etag": '"s"', "ics": _ics_scriptable()},
    ])
    storage.put_previous_calendar(OTHERS, "Werk")
    example = __import__("icloud").preview_previous_calendar(storage, TODAY, client=fake)
    assert [line["title"] for line in example["events"]] == ["18:00 - Bouwmarkt Voorbeeld"]
    assert fake.deleted == []
    report = __import__("icloud").delete_previous_preview(storage, example["token"], client=fake)
    assert report["deleted"] == 1
    assert fake.deleted[0][0].endswith("eigen.ics")
    assert storage.read_previous_calendar() is None


def test_wisselen_vult_de_nieuwe_agenda_en_ruimt_de_oude_op(client, monkeypatch, none_task):
    import icloud_admin

    _set_icloud()
    calendars = [
        {"name": "Gezin", "label": "Gezin", "url": CALENDAR},
        {"name": "Werk", "label": "Werk", "url": OTHERS},
    ]

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def calendar_listing(self):
            return calendars

    wiped = []

    def fake_wipe(storage_arg, url, marker, progress=None):
        wiped.append(url)
        return {"found": 4, "deleted": 4, "errors": []}

    monkeypatch.setattr(icloud_admin, "IcloudClient", FakeClient)
    monkeypatch.setattr(icloud_admin, "mirror_to_icloud", lambda *a, **k: {"completed": True, "error": ""})
    monkeypatch.setattr(icloud_admin, "delete_own_events", fake_wipe)

    assert "Van agenda wisselen" in _post(client, "/settings/icloud/switch")
    html = _post(client, "/settings/icloud/step", action="next", calendar="0")
    assert "Dat is de agenda die je al gebruikt" in html
    _post(client, "/settings/icloud/step", action="next", calendar="1")
    _post(client, "/settings/icloud/step", action="next")
    state = _wait_for_task()
    assert state["status"] == "done"
    assert "4 afspraken zijn uit Gezin verwijderd" in state["message"]
    assert wiped == [CALENDAR]
    assert storage.read_icloud()["calendar_url"] == OTHERS


def test_wisselen_valt_terug_als_de_nieuwe_agenda_niet_vult(client, monkeypatch, none_task):
    import icloud_admin

    _set_icloud()
    wiped = []
    monkeypatch.setattr(icloud_admin, "mirror_to_icloud", lambda *a, **k: {"completed": False, "error": "Kapot."})
    monkeypatch.setattr(icloud_admin, "delete_own_events", lambda *a, **k: wiped.append(1))
    icloud_admin._start("switch", "Van agenda wisselen", icloud_admin._switch_job(CALENDAR, "Gezin", OTHERS, "Werk"))
    state = _wait_for_task()
    assert state["status"] == "error"
    assert "Je gebruikt nog Gezin" in state["message"]
    assert wiped == []
    assert storage.read_icloud()["calendar_url"] == CALENDAR


def test_ontkoppelen_wist_de_afspraken_en_haalt_het_wachtwoord_weg(client, monkeypatch, none_task):
    import icloud_admin

    conf = _set_icloud()
    monkeypatch.setattr(
        icloud_admin, "delete_own_events",
        lambda *a, **k: {"found": 2, "deleted": 2, "errors": []},
    )
    question = client.get("/settings/icloud/disconnect", headers=INGRESS).get_data(as_text=True)
    assert "iCloud ontkoppelen?" in question
    without = client.post("/settings/icloud/disconnect", data={}, headers=INGRESS)
    assert without.status_code == 400
    assert storage.read_icloud()["password"] == PASSWORD
    _post(client, "/settings/icloud/disconnect")
    state = _wait_for_task()
    assert state["status"] == "done"
    assert "ontkoppeld" in state["message"]
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert PASSWORD not in html
    assert EMAIL not in html
    saved = storage.read_icloud()
    assert saved["password"] == ""
    assert saved["email"] == ""
    assert saved["enabled"] is False
    assert saved["marker"] == conf["marker"]


def test_dienst_en_deeldagverlof_blijven_twee_afspraken():
    storage.meta_set("leave_to_calendar", "1")
    storage.save_shifts([_shift()])
    storage.replace_leave_of_years([2026], [{
        "first_day": date(2026, 10, 10),
        "last_day": date(2026, 10, 10),
        "code": "V",
        "description": "",
        "memo": "",
        "kind": "Vakantie",
        "partial": True,
        "from_minutes": 18 * 60,
        "to_minutes": 23 * 60 + 59,
        "requested": False,
        "unique_key": "verlof-id-42@rooster-app",
    }])
    _set_icloud()
    marker = storage.read_icloud()["marker"]
    wanted = _wanted_events(
        storage, marker, CALENDAR, date(2026, 10, 1), date(2026, 11, 15)
    )
    assert len(wanted) == 2
    shift = next(item["ics"] for item in wanted.values() if "DTSTART;TZID=Europe/Amsterdam:20261010T090000" in item["ics"])
    leave = next(item["ics"] for item in wanted.values() if "Vrij vanaf 18:00" in item["ics"])
    assert "BEGIN:VALARM" in shift
    assert "BEGIN:VALARM" not in leave
    assert "DTSTART;TZID=Europe/Amsterdam:20261010T180000" in leave


def test_geannuleerde_afspraak_wordt_opnieuw_gezet():
    """STATUS:CANCELLED toont de agenda-app niet. Dezelfde titel is dan niet 'al gelijk'."""
    from ics import same_event

    conf = _set_icloud()
    storage.save_shifts([_shift()])
    uid, ics = ics_for_icloud(_shift(), None, conf["marker"])
    cancelled = ics.replace("END:VEVENT", "STATUS:CANCELLED\r\nEND:VEVENT")
    assert same_event(core_of_ics(ics), core_of_ics(cancelled)) is False
    fake = FakeCalendar(extra=[{
        "href": CALENDAR + "weg.ics",
        "etag": '"weg"',
        "ics": cancelled,
    }])
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["created"] == 0
    assert report["updated"] == 1
    assert "STATUS:CANCELLED" not in fake.written[-1][1]
    assert uid in fake.written[-1][1]


def test_opnieuw_vullen_overschrijft_ook_een_gelijke_afspraak(client, monkeypatch, none_task):
    import icloud_admin
    import main

    _set_icloud(calendar_name="Diensten voorbeeld")
    seen = {}

    def fake(storage_arg, today, client=None, again=False, progress=None):
        seen.update(again=again, today=today)
        return {
            "completed": True, "calendar_name": "Diensten voorbeeld", "wanted": 2, "found": 2,
            "created": 0, "updated": 2, "deleted": 0, "error": "",
        }

    monkeypatch.setattr(icloud_admin, "mirror_to_icloud", fake)
    _post(client, "/settings/icloud/refill")
    state = _wait_for_task()
    assert state["status"] == "done"
    assert seen == {"again": True, "today": main.now().date()}
    assert "2 bijgewerkt" in state["message"]


def test_dode_agenda_url_schrijft_naar_de_agenda_met_dezelfde_naam():
    old = "https://p01-caldav.icloud.com/123/calendars/oud/"
    new = "https://p01-caldav.icloud.com/123/calendars/werken/"
    _set_icloud(calendar_url=old, calendar_name="Diensten voorbeeld")
    storage.save_shifts([_shift()])

    class Relocate:
        def __init__(self):
            self.written = []
            self.asked = []

        def calendar_info(self, url):
            self.asked.append(url)
            if url == old:
                raise IcloudError("removed", 404)
            return {"name": "Diensten voorbeeld", "url": url}

        def calendar_listing(self):
            return [
                {"name": "Thuis", "label": "Thuis", "url": CALENDAR},
                {"name": "Diensten voorbeeld", "label": "Diensten voorbeeld", "url": new},
            ]

        def events(self, url, first_day, last_day):
            assert url == new
            return []

        def write(self, href, ics, etag, marker):
            self.written.append(href)

    fake = Relocate()
    report = mirror_to_icloud(storage, TODAY, client=fake)
    assert report["completed"] is True
    assert report["created"] == 1
    assert fake.written[0].startswith(new)
    assert storage.read_icloud()["calendar_url"] == new
    assert "Agenda Diensten voorbeeld: 1 gewenst, 0 gevonden, 1 nieuw" in storage.read_icloud_status()["report"]


JOB = "https://p01-caldav.icloud.com/123/calendars/werken/"


def _xml_text(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class FakeCalDav:
    """CalDAV-opener. Leden zijn de waarheid; het rapport mag daar van afwijken.

    Zo blijft een weggegooide afspraak in een verouderd calendar-query staan
    terwijl PROPFIND hem niet meer noemt.
    """

    def __init__(self):
        self.members = {}
        self.fixed_report = None
        self.calls = []
        self.puts = []
        self.counter = 0
        self.name = "Diensten voorbeeld"

    def __call__(self, method, url, headers, body, timeout):
        depth = headers.get("Depth")
        body_ = body.decode("utf-8") if isinstance(body, bytes) else (body or "")
        self.calls.append((method, url, depth, body_))
        if method == "PROPFIND" and depth == "0":
            return 207, {}, self._info(url)
        if method == "PROPFIND" and depth == "1":
            return 207, {}, self._members_xml()
        if method == "REPORT":
            return 207, {}, self._query_report()
        if method == "GET":
            return self._get(url)
        if method == "PUT":
            self.puts.append((url, headers.get("If-Match"), headers.get("If-None-Match")))
            return self._put(url, headers, body_)
        if method == "DELETE":
            self.members.pop(url, None)
            return 204, {}, b""
        return 500, {}, b"onverwacht"

    def _path(self, url: str) -> str:
        from urllib.parse import urlparse

        return urlparse(url).path

    def _info(self, url: str) -> bytes:
        return f"""<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:response>
    <d:href>{self._path(url)}</d:href>
    <d:propstat>
      <d:prop>
        <d:displayname>{self.name}</d:displayname>
        <d:resourcetype><d:collection/><c:calendar/></d:resourcetype>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>
</d:multistatus>""".encode()

    def _members_xml(self) -> bytes:
        pieces = ["""<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:">
  <d:response>
    <d:href>/123/calendars/werken/</d:href>
    <d:propstat>
      <d:prop>
        <d:resourcetype><d:collection/></d:resourcetype>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>"""]
        for href, value in self.members.items():
            pieces.append(f"""
  <d:response>
    <d:href>{self._path(href)}</d:href>
    <d:propstat>
      <d:prop>
        <d:getetag>{_xml_text(value["etag"])}</d:getetag>
        <d:resourcetype/>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>""")
        pieces.append("\n</d:multistatus>")
        return "".join(pieces).encode()

    def _query_report(self) -> bytes:
        source = self.members if self.fixed_report is None else {
            item["href"]: item for item in self.fixed_report
        }
        pieces = ["""<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">"""]
        for href, value in source.items():
            if value.get("removed"):
                # Oude ICS én een 404. Alleen de 404 telt: de afspraak is weg.
                pieces.append(f"""
  <d:response>
    <d:href>{self._path(href)}</d:href>
    <d:status>HTTP/1.1 404 Not Found</d:status>
    <d:propstat>
      <d:prop>
        <d:getetag>{_xml_text(value["etag"])}</d:getetag>
        <c:calendar-data>{_xml_text(value["ics"])}</c:calendar-data>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>""")
                continue
            pieces.append(f"""
  <d:response>
    <d:href>{self._path(href)}</d:href>
    <d:propstat>
      <d:prop>
        <d:getetag>{_xml_text(value["etag"])}</d:getetag>
        <c:calendar-data>{_xml_text(value["ics"])}</c:calendar-data>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>""")
        pieces.append("\n</d:multistatus>")
        return "".join(pieces).encode()

    def _get(self, url):
        value = self.members.get(url)
        if value is None:
            return 404, {}, b""
        return 200, {"ETag": value["etag"]}, value["ics"].encode()

    def _put(self, url, headers, ics):
        if headers.get("If-None-Match") == "*" and url in self.members:
            return 412, {}, b""
        if headers.get("If-Match") and url not in self.members:
            return 404, {}, b""
        self.counter += 1
        self.members[url] = {"etag": f'"e{self.counter}"', "ics": ics}
        return 201, {"ETag": f'"e{self.counter}"'}, b""


def test_verwijderde_afspraken_komen_terug_ook_als_lokaal_staat_dat_ze_er_zijn():
    """De agenda-app gooide ze weg. Een oud rapport en een hash in /data zeggen van niet.

    De ledenlijst is leeg, dus ze worden opnieuw gezet. De balk noemt de tellingen.
    """
    import json
    import re

    import main

    conf = _set_icloud(calendar_url=JOB, calendar_name="Diensten voorbeeld")
    shifts = [
        _shift(),
        _shift(
            date=date(2026, 10, 11),
            start_minutes=12 * 60,
            end_minutes=18 * 60,
            break_minutes=30,
            total_minutes=330,
            unique_key=shift_uid(date(2026, 10, 11), "7"),
        ),
    ]
    storage.save_shifts(shifts)
    server = FakeCalDav()
    client = IcloudClient(EMAIL, PASSWORD, opener=server)
    first = mirror_to_icloud(storage, TODAY, client=client)
    assert first["created"] == 2
    assert first["calendar_name"] == "Diensten voorbeeld"
    assert all(href.startswith(JOB) for href in server.members)
    query_reports = [body_ for method, _url, _depth, body_ in server.calls if method == "REPORT"]
    assert query_reports
    assert "calendar-query" in query_reports[0]
    assert re.search(r'start="\d{8}T\d{6}Z"', query_reports[0])
    assert re.search(r'end="\d{8}T\d{6}Z"', query_reports[0])
    assert all(
        depth == "1"
        for method, _url, depth, _body in server.calls
        if method == "REPORT"
    )

    # Weggegooid in de agenda-app: de ledenlijst is leeg, het rapport niet.
    fixed = [
        {"href": href, "etag": value["etag"], "ics": value["ics"]}
        for href, value in server.members.items()
    ]
    family_href = JOB + "familie.ics"
    server.members = {
        family_href: {"etag": '"fam"', "ics": _ics_family()},
    }
    server.fixed_report = fixed + [{
        "href": family_href,
        "etag": '"fam"',
        "ics": _ics_family(),
    }]
    with open(storage.ICLOUD_PATH, encoding="utf-8") as file:
        local_ = json.load(file)
    local_["ctag"] = "oud-ctag"
    local_["sync_token"] = "https://p01-caldav.icloud.com/123/calendars/werken/sync/1"
    local_["last_hash"] = "niet-gebruiken"
    local_["hrefs"] = [item["href"] for item in fixed]
    with open(storage.ICLOUD_PATH, "w", encoding="utf-8") as file:
        json.dump(local_, file)
    server.calls.clear()
    server.puts.clear()

    again = mirror_to_icloud(storage, TODAY, client=client)
    assert again["completed"] is True
    assert again["wanted"] == 2
    assert again["found"] == 0
    assert again["created"] == 2
    assert again["deleted"] == 0
    assert family_href in server.members
    assert _ics_family() == server.members[family_href]["ics"]
    assert len(server.puts) == 2
    assert all(url.startswith(JOB) for url, _match, _none in server.puts)
    assert all(none == "*" and match is None for _url, match, none in server.puts)
    assert not any("sync-collection" in (body_ or "") or "niet-gebruiken" in (body_ or "") or "oud-ctag" in (body_ or "") for _m, _u, _d, body_ in server.calls)
    assert sum(1 for method, _u, _d, _l in server.calls if method == "REPORT") == 1
    text = report_text(again)
    assert "al gelijk" not in text
    assert text == "Agenda Diensten voorbeeld: 2 gewenst, 0 gevonden, 2 nieuw, 0 bijgewerkt, 0 verwijderd"
    assert storage.read_icloud()["marker"] == conf["marker"]
    # De hash in het bestand is geen bron. Hij mag blijven staan; hij stuurt niets aan.
    with open(storage.ICLOUD_PATH, encoding="utf-8") as file:
        still = json.load(file)
    assert still.get("last_hash") == "niet-gebruiken"
    assert "last_hash" not in storage.read_icloud()


def test_leeg_rapport_leest_eigen_bestanden_en_maakt_geen_tweede_reeks():
    conf = _set_icloud(calendar_url=JOB, calendar_name="Diensten voorbeeld")
    storage.save_shifts([_shift()])
    server = FakeCalDav()
    client = IcloudClient(EMAIL, PASSWORD, opener=server)
    mirror_to_icloud(storage, TODAY, client=client)
    assert len(server.members) == 1
    server.fixed_report = []
    server.calls.clear()
    report = mirror_to_icloud(storage, TODAY, client=client)
    assert report["created"] == 0
    assert report["updated"] == 0
    assert report["found"] == 1
    assert len(server.members) == 1
    assert conf["marker"] in next(iter(server.members))


def test_opnieuw_vullen_schrijft_ook_als_de_tekst_gelijk_is():
    _set_icloud(calendar_url=JOB, calendar_name="Diensten voorbeeld")
    storage.save_shifts([_shift()])
    server = FakeCalDav()
    client = IcloudClient(EMAIL, PASSWORD, opener=server)
    mirror_to_icloud(storage, TODAY, client=client)
    server.calls.clear()
    report = mirror_to_icloud(storage, TODAY, client=client, again=True)
    assert report["found"] == 1
    assert report["updated"] == 1
    assert report["created"] == 0
    puts = [url for method, url, _d, _l in server.calls if method == "PUT"]
    assert len(puts) == 1
    assert puts[0].startswith(JOB)
    assert report["wanted"] == 1


def test_tombstone_met_oude_ics_telt_niet_als_aanwezig():
    """Een 404 met de oude tekst er nog in is geen afspraak die er staat."""
    _uid, ics = ics_for_icloud(_shift(), None, "ab12cd34")
    href = "/123/calendars/werken/rooster-app-dienst.ics"
    raw = f"""<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:response>
    <d:href>{href}</d:href>
    <d:status>HTTP/1.1 404 Not Found</d:status>
    <d:propstat>
      <d:prop>
        <d:getetag>"oud"</d:getetag>
        <c:calendar-data>{_xml_text(ics)}</c:calendar-data>
      </d:prop>
      <d:status>HTTP/1.1 200 OK</d:status>
    </d:propstat>
  </d:response>
</d:multistatus>""".encode()
    assert _events_from(raw, JOB) == []


def test_ontdubbelde_diensten_vullen_een_lege_agenda():
    """Twee sleutels voor één kloktijd zijn één afspraak. Een lege agenda krijgt die.

    Het rapport heeft de tekst nog: een tombstone en een kopie in een andere
    agenda. Lokaal staat een href. Geen van die drie is 'staat er al'.
    Een dienst buiten het venster hoort niet in de telling.
    """
    import json

    conf = _set_icloud(calendar_url=JOB, calendar_name="Diensten voorbeeld")
    new = _shift(unique_key=shift_uid(date(2026, 10, 10), "42"))
    old = _shift(unique_key="dienst-2026-10-10-540-1080-3@rooster-app")
    outside = _shift(
        date=date(2024, 6, 1),
        unique_key=shift_uid(date(2024, 6, 1), "3"),
    )
    with storage.connection() as conn:
        for shift in (old, new, outside):
            conn.execute(
                """
                INSERT INTO shifts (
                    date, start_minutes, end_minutes, break_minutes, total_minutes,
                    store, store_code, department, department_code, department_id, breaks_json, unique_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)
                """,
                (
                    shift["date"].isoformat(),
                    shift["start_minutes"],
                    shift["end_minutes"],
                    shift["break_minutes"],
                    shift["total_minutes"],
                    shift["store"],
                    shift["store_code"],
                    shift["department"],
                    shift["department_code"],
                    shift["department_id"],
                    shift["unique_key"],
                ),
            )
    assert len(storage.shifts_between(date(2026, 8, 1), date(2026, 11, 14))) == 1
    _uid, ics = ics_for_icloud(new, None, conf["marker"])
    server = FakeCalDav()
    server.fixed_report = [
        {"href": JOB + "rooster-app-oud.ics", "etag": '"weg"', "ics": ics, "removed": True},
        {"href": OTHERS + "rooster-app-kopie.ics", "etag": '"kopie"', "ics": ics},
    ]
    with open(storage.ICLOUD_PATH, encoding="utf-8") as file:
        local_ = json.load(file)
    local_["hrefs"] = [JOB + "rooster-app-oud.ics"]
    local_["last_hash"] = "niet-gebruiken"
    with open(storage.ICLOUD_PATH, "w", encoding="utf-8") as file:
        json.dump(local_, file)
    client = IcloudClient(EMAIL, PASSWORD, opener=server)
    report = mirror_to_icloud(storage, TODAY, client=client)
    assert report["completed"] is True
    assert report["wanted"] == 1
    assert report["found"] == 0
    assert report["created"] == 1
    assert report["updated"] == 0
    assert report["deleted"] == 0
    assert len(server.puts) == 1
    url, match, none = server.puts[0]
    assert url.startswith(JOB)
    assert match is None and none == "*"
    assert "2024" not in url
    text = report_text(report)
    assert text == "Agenda Diensten voorbeeld: 1 gewenst, 0 gevonden, 1 nieuw, 0 bijgewerkt, 0 verwijderd"
    assert text in storage.read_icloud_status()["report"]

