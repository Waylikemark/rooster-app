"""Who works at the same time. All names are invented."""
from __future__ import annotations

from datetime import date, datetime

import pytest

import access
import clock
import storage
from conftest import INGRESS, page
from dates import date_to_excel
from manus import ManusError
from sync import colleagues_from, synchronize
from test_pages import _shift
from test_sync import Fake

MONDAY = date(2026, 10, 5)


def _one(name="Berg, Jan van den", day=MONDAY, start=585, end=1080, **changes):
    return {"name": name, "functionCode": "AS", "photo": "/9j/geheim", "employee": "id-1",
            "employeeFullName": f"{name} (12345)", "isPresence": True, "fromDate": date_to_excel(day),
            "startTime": start, "endTime": end, **changes}


def _answer(*colleagues):
    return [{"coworkers": list(colleagues), "employeeFullName": "Ik (1)", "fromDate": date_to_excel(MONDAY)}]


def test_the_name_function_and_times_are_kept():
    assert colleagues_from(_answer(_one())) == [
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
    old = {"date": past, "name": "Oud", "function": "", "start_minutes": 1, "end_minutes": 2}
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


def test_only_an_administrator_sees_them_when_a_day_is_tapped(client, monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 10, 7, 9, 0, tzinfo=clock.AMSTERDAM))
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    storage.save_shifts([_shift(MONDAY)])
    rows = colleagues_from(_answer(_one(), _one("Vrij, Dag", day=date(2026, 10, 6)), _one("Code, Andere", functionCode="XY")))
    storage.replace_colleagues(MONDAY, date(2026, 10, 11), rows)
    for path in ("/", "/?view=week"):
        html = page(client, path)
        assert "Jan van den Berg" in html and "09:45 – 18:00" in html
        assert "<small>Assistent Shop Manager</small>" in html and "<small>XY</small>" in html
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
