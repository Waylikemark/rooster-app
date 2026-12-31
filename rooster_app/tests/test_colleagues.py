"""Who works at the same time. All names are invented."""
from __future__ import annotations

import base64
from datetime import date, datetime

import pytest

import access
import clock
import storage
from conftest import INGRESS, page, send
from dates import date_to_excel
from manus import ManusError
from sync import MAX_PHOTO, colleagues_from, photos_from, synchronize
from test_pages import _shift
from test_sync import Fake

MONDAY = date(2026, 10, 5)
JPEG = b"\xff\xd8\xff\xe0 picture"
PHOTO = base64.b64encode(JPEG).decode()


def _one(name="Berg, Jan van den", day=MONDAY, start=585, end=1080, **changes):
    return {"name": name, "functionCode": "AS", "photo": PHOTO, "employee": "id-1",
            "employeeFullName": f"{name} (12345)", "isPresence": True, "fromDate": date_to_excel(day),
            "startTime": start, "endTime": end, **changes}


def _answer(*colleagues):
    return [{"coworkers": list(colleagues), "employeeFullName": "Ik (1)", "fromDate": date_to_excel(MONDAY)}]


def test_the_name_function_and_times_are_kept():
    row = colleagues_from(_answer(_one()))[0]
    assert "id-1" not in row.pop("person")
    assert [row] == [
        {"date": MONDAY, "name": "Jan van den Berg", "function": "AS", "start_minutes": 585, "end_minutes": 1080}]
    assert colleagues_from(_answer(_one("Cher")))[0]["name"] == "Cher"


def test_absence_and_unreadable_lines_are_left_out():
    assert colleagues_from(_answer(
        _one(isPresence=False), _one(isPresence=None), _one(name=""), _one(startTime=None), None)) == []
    for payload in (None, {}, [None], [{"coworkers": None}]):
        assert colleagues_from(payload) == []


def test_a_colleague_at_two_shifts_counts_once():
    assert len(colleagues_from(_answer(_one()) + _answer(_one()))) == 1


class WithColleagues(Fake):
    error: ManusError | None = None

    def get_json(self, path):
        if "/coworkers/" in path:
            self.calls.append(("GET", path))
            if self.error:
                raise self.error
            return _answer(_one())
        return super().get_json(path)


def _sync(fake, today=date(2026, 10, 7), weeks=((2026, 40), (2026, 41))):
    storage.write_secret("tm1", "x", "tenant")
    # Whatever the fake schedule holds, there is a shift in this week.
    storage.save_shifts([_shift(MONDAY)])
    original, storage.replace_week = storage.replace_week, lambda *args: None
    try:
        return synchronize(fake, storage, today, break_=0, weeks=list(weeks))
    finally:
        storage.replace_week = original


def _asked(fake):
    return [int(path.split("/")[-2]) for _m, path in fake.calls if "/coworkers/" in path]


def test_the_past_is_fetched_once_and_stays():
    past = date(2026, 9, 21)
    storage.save_shifts([_shift(past), _shift(date(2026, 9, 28))])
    weeks = ((2026, 39), (2026, 40), (2026, 41), (2026, 50))
    fake = WithColleagues()
    _sync(fake, weeks=weeks)
    # Every week with a shift, not week 50.
    assert _asked(fake) == [date_to_excel(day) for day in (past, date(2026, 9, 28), MONDAY)]
    old = {"date": past, "person": "x", "name": "Oud", "function": "", "start_minutes": 1, "end_minutes": 2}
    storage.replace_colleagues(past, past, [old])
    fake = WithColleagues()
    _sync(fake, weeks=weeks)
    # Last week can still change; the one before that is not asked again.
    assert _asked(fake) == [date_to_excel(day) for day in (date(2026, 9, 28), MONDAY)]
    assert past in storage.all_colleagues()


@pytest.mark.parametrize("status,warned", [(404, False), (403, False), (500, True)])
def test_a_failure_leaves_the_schedule_and_the_old_list_alone(status, warned):
    _sync(WithColleagues())
    fake = WithColleagues()
    fake.error = ManusError("nee", status)
    storage.save_shifts([_shift(date(2026, 9, 21))])
    report = _sync(fake, weeks=((2026, 39), (2026, 41)))
    assert report["warnings"].count("Je collega's zijn niet opgehaald.") == int(warned)
    assert MONDAY in storage.all_colleagues()
    # A past week that failed is tried again.
    again = WithColleagues()
    _sync(again, weeks=((2026, 39), (2026, 41)))
    assert len(_asked(again)) == 2


def test_others_do_not_see_them_by_default(client, monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 10, 7, 9, 0, tzinfo=clock.AMSTERDAM))
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    storage.save_shifts([_shift(MONDAY)])
    rows = colleagues_from(_answer(_one(), _one("Vrij, Dag", day=date(2026, 10, 6)), _one("Code, Andere", functionCode="XY")))
    storage.replace_colleagues(MONDAY, date(2026, 10, 11), rows)
    storage.set_function_names({"AS": "Assistent"})
    for path in ("/", "/?view=week"):
        html = page(client, path)
        assert "Jan van den Berg" in html and "09:45 – 18:00" in html
        assert "<small>Assistent</small>" in html and "<small>XY</small>" in html
        assert "Dag Vrij" not in html  # the user does not work that day
    for level in access.LEVELS:
        storage.meta_set("access", level)
        html = client.get("/", headers={**INGRESS, "X-Remote-User-Id": "other"}).get_data(as_text=True)
        assert "Jan van den Berg" not in html, level


def test_they_do_not_go_to_the_calendars():
    import icloud

    storage.save_shifts([_shift(MONDAY)])
    storage.replace_colleagues(MONDAY, MONDAY, colleagues_from(_answer(_one())))
    events = icloud._wanted_events(storage, "m", "https://a.test/", MONDAY, MONDAY)
    assert events and "Berg" not in str(events)


def test_a_photo_is_replaced_and_only_for_an_administrator(client, monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 10, 7, 9, 0, tzinfo=clock.AMSTERDAM))
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    _sync(WithColleagues())
    first = storage.all_colleagues()[MONDAY][0]
    address = f"/photo/{first['person']}"
    assert f"{address}?v={first['photo']}" in page(client, "/")
    answer = client.get(address, headers=INGRESS)
    assert answer.data == JPEG and answer.mimetype == "image/jpeg"
    assert answer.headers["X-Content-Type-Options"] == "nosniff"
    assert "private" in answer.headers["Cache-Control"]
    storage.meta_set("access", "all")
    assert client.get(address, headers={**INGRESS, "X-Remote-User-Id": "other"}).status_code == 403
    # Another photo gets another address, also at the shifts of before.
    storage.save_photos({first["person"]: JPEG + b"new"})
    assert storage.all_colleagues()[MONDAY][0]["photo"] not in (None, first["photo"])
    storage.save_photos({first["person"]: None})
    assert client.get(address, headers=INGRESS).status_code == 404
    assert "<img" not in page(client, "/")


def test_an_administrator_can_show_them_to_others(client, monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 10, 7, 9, 0, tzinfo=clock.AMSTERDAM))
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    _sync(WithColleagues())
    address = f"/photo/{storage.all_colleagues()[MONDAY][0]['person']}"
    other = {**INGRESS, "X-Remote-User-Id": "other"}
    assert "access/colleagues" not in page(client, "/settings/access")  # they see nothing at all
    storage.meta_set("access", "all")
    send(client, "/settings/access/colleagues", colleagues="on")
    assert "met collega's" in page(client, "/settings").replace("&#39;", "'")
    for level in access.LEVELS:
        storage.meta_set("access", level)
        sees = level != "none"
        assert ("Jan van den Berg" in client.get("/", headers=other).get_data(as_text=True)) == sees, level
        assert client.get(address, headers=other).status_code == (200 if sees else 403), level
        # The names of the functions are a setting: only with everything.
        status = client.get("/settings/functions", headers=other).status_code
        assert status == (200 if level == "all" else 403), level
    storage.meta_set("access", "all")
    with client.session_transaction() as session:
        token = session["csrf_token"]
    answer = client.post("/settings/access/colleagues", data={"csrf_token": token}, headers=other)
    assert answer.status_code == 403 and access.colleagues_shared()
    send(client, "/settings/access/colleagues")
    assert not access.colleagues_shared()


def test_only_pictures_are_kept_as_a_photo():
    def kept(photo):
        return list(photos_from(_answer(_one(photo=photo))).values())

    assert kept(PHOTO) == [JPEG]
    html = base64.b64encode(b"<script>alert(1)</script>").decode()
    for wrong in (None, "", "geen base64!", html, PHOTO + "A" * (MAX_PHOTO * 4 // 3 + 4)):
        assert kept(wrong) == [None], str(wrong)[:20]


def test_two_colleagues_with_the_same_name_are_two_persons():
    rows = colleagues_from(_answer(_one(), _one(employee="id-2")))
    assert len({row["person"] for row in rows}) == 2


def test_the_name_of_a_function_is_a_setting(client):
    assert "Functies" not in page(client, "/settings")
    storage.replace_colleagues(MONDAY, MONDAY, colleagues_from(_answer(_one(), _one("B", functionCode="XY"))))
    assert "0 van 2 met een naam" in page(client, "/settings")
    storage.set_function_names({"OLD": "Oud"})
    send(client, "/settings/functions", code=["AS", "XY"], name=["  Assistent  manager ", ""])
    assert storage.function_names() == {"OLD": "Oud", "AS": "Assistent manager"}
    assert 'value="Assistent manager"' in page(client, "/settings/functions")
    send(client, "/settings/functions", code=["AS", "XY"], name=["", ""])
    assert storage.function_names() == {"OLD": "Oud"}
