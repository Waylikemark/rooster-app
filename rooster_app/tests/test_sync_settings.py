"""The sync settings: interval, window, notice outside the window, signing in."""
from __future__ import annotations

import json
import pathlib
from datetime import date, datetime

import pytest

import clock
import storage
import sync_job
import tasks
from conftest import INGRESS, page, send, wait_for_task
from manus import ManusError


def test_the_default_is_four_hours_two_months_and_five_weeks():
    assert storage.sync_hours() == 4 and storage.window() == (2, 5)
    first_day, last_day = storage.sync_range(date(2026, 10, 12))
    assert first_day == date(2026, 8, 1) and last_day == date(2026, 11, 16)


def test_the_interval_only_comes_from_the_app_and_not_from_the_addon_option():
    pathlib.Path(storage.DATA_DIR, "options.json").write_text(json.dumps({"sync_hours": 6}))
    assert storage.sync_hours() == 4
    storage.set_sync(3, 2, 5)
    assert storage.sync_hours() == 3
    storage.clear_sync()
    assert storage.sync_hours() == 4


def test_zero_months_back_starts_on_the_first_of_this_month():
    storage.set_sync(4, 0, 1)
    first_day, last_day = storage.sync_range(date(2026, 10, 12))
    assert first_day == date(2026, 10, 1) and last_day == date(2026, 10, 19)


def _weeks_fetched(fake) -> set[str]:
    return {path.split("/schedule/")[1].split("/fromData")[0] for kind, path in fake.calls if kind == "GET" and path.endswith("/fromData")}


def test_the_sync_fetches_exactly_the_configured_window():
    from sync import synchronize
    from test_sync import Fake

    storage.write_secret("TM1", "wachtwoord1", "voorbeeld")
    day = date(2026, 10, 12)
    default = Fake()
    synchronize(default, storage, day, break_=0)
    storage.set_sync(4, 0, 1)
    small = Fake()
    synchronize(small, storage, day, break_=0)
    storage.set_sync(4, 6, 10)
    large = Fake()
    synchronize(large, storage, day, break_=0)
    s, k, g = _weeks_fetched(default), _weeks_fetched(small), _weeks_fetched(large)
    assert "2026/41" in s and "2026/41" in k  # the current week is always in it
    assert len(k) < len(s) < len(g)
    assert k < s < g
    assert "2026/15" in g and "2026/15" not in s  # end of March, start of April: six months back


# --- The pages -----------------------------------------------------------------------

@pytest.fixture
def october(monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 10, 12, 10, 0, tzinfo=clock.AMSTERDAM))


@pytest.fixture
def synced(monkeypatch):
    """A sync that only counts how often it ran."""
    runs = []

    def fake(client, store, today, progress=None):
        runs.append(today)
        progress("weeks", 0, 2)
        progress("weeks", 2, 2)
        progress("balances", 0, 4)
        return {"weeks": 2, "warnings": []}

    monkeypatch.setattr(sync_job, "synchronize", fake)
    return runs


def test_saving_changes_interval_and_window_and_reset_puts_them_back(client, october, synced):
    storage.write_secret("TM1", "wachtwoord1", "voorbeeld")
    assert send(client, "/settings/fetch", hours="8", months="6", weeks="12")["task"]
    wait_for_task()
    assert storage.sync_hours() == 8 and storage.window() == (6, 12) and len(synced) == 1
    html = page(client, "/settings/fetch")
    assert '<option value="8" selected>Elke 8 uur</option>' in html and "Standaard herstellen" in html
    assert "1 april 2026 tot en met 4 januari 2027" in html
    # Only another interval: nothing new to fetch.
    assert not send(client, "/settings/fetch", hours="6", months="6", weeks="12")["task"]
    assert len(synced) == 1
    send(client, "/settings/fetch", reset="1")
    assert storage.window() == (2, 5) and storage.sync_hours() == 4


def test_invalid_values_are_refused(client):
    for data in ({"hours": "0", "months": "2", "weeks": "5"}, {"hours": "4", "months": "13", "weeks": "5"},
                 {"hours": "4", "months": "2", "weeks": "27"}, {"hours": "x", "months": "2", "weeks": "5"}):
        assert not send(client, "/settings/fetch", **data)["ok"]
    assert storage.window() == (2, 5) and storage.sync_hours() == 4


def test_a_month_outside_the_window_gets_a_notice_and_inside_not(client, october):
    storage.write_secret("TM1", "wachtwoord1", "voorbeeld")
    notice = "wordt niet bijgewerkt"
    assert notice not in page(client, "/?month=2026-10")
    far_away = page(client, "/?month=2025-01")
    assert notice in far_away and "1 augustus 2026 tot en met 16 november 2026" in far_away
    assert notice in page(client, "/?month=2027-06")
    storage.set_sync(4, 12, 26)
    assert notice not in page(client, "/?month=2026-01")


def test_shifts_outside_a_smaller_window_are_kept(client, october):
    from test_ha_calendar import _shift

    storage.write_secret("TM1", "wachtwoord1", "voorbeeld")
    storage.save_shifts([_shift(date(2026, 6, 3))])
    storage.set_sync(4, 0, 1)
    assert len(storage.all_shifts()) == 1
    assert "day-2026-06-03" in page(client, "/?month=2026-06")


ACCOUNT = "/settings/account"
LOGIN = {"company": "voorbeeld", "username": "tm1", "password": "geheim123"}


@pytest.fixture
def manus_login(monkeypatch):
    """MyManus that only knows the password geheim123. Returns the addresses it was asked at."""
    import manus

    asked = []

    def opener(method, url, headers, body, timeout):
        asked.append((method, url))
        if b"password=geheim123" in body:
            return 200, b'{"access_token": "abc"}'
        return 400, b'{"error": "invalid_grant"}'

    monkeypatch.setattr(manus, "default_opener", opener)
    return asked


def test_the_first_screen_asks_for_the_login_and_then_shows_the_schedule(client, synced, manus_login):
    assert f'action="{ACCOUNT}"' in page(client, "/")
    assert send(client, ACCOUNT, **LOGIN)["task"]
    assert wait_for_task()["status"] == "success" and len(synced) == 1
    assert manus_login == [("POST", "https://server.manus.plus/voorbeeld/app/token")]
    assert storage.credentials() == ("tm1", "geheim123", "app") and storage.company() == "voorbeeld"
    assert f'action="{ACCOUNT}"' not in page(client, "/")


def test_an_older_schedule_stays_visible_without_a_login(client):
    # What an update from before 2.1.0 looks like: no company name in the file.
    pathlib.Path(storage.SECRET_PATH).write_text(json.dumps({"username": "tm1", "password": "geheim123"}))
    storage.replace_week(date(2026, 10, 12), date(2026, 10, 18), [])
    from test_pages import _shift

    storage.save_shifts([_shift(date(2026, 10, 12))])
    html = page(client, "/?month=2026-10")
    assert "day-2026-10-12" in html and f'href="{ACCOUNT}"' in html and "niet ingelogd bij MyManus" in html
    assert storage.credentials()[2] == "none"
    html = page(client, ACCOUNT)
    assert 'value="tm1"' in html and "geheim123" not in html


def test_a_refused_login_is_not_saved(client, synced, manus_login):
    send(client, ACCOUNT, **LOGIN)
    wait_for_task()
    answer = send(client, ACCOUNT, **{**LOGIN, "password": "fout"})
    assert not answer["ok"] and "weigert" in answer["message"]
    assert storage.credentials() == ("tm1", "geheim123", "app") and len(synced) == 1


@pytest.mark.parametrize("field", ["company", "username", "password"])
def test_every_field_of_the_login_is_needed(client, manus_login, field):
    assert not send(client, ACCOUNT, **{**LOGIN, field: ""})["ok"]
    assert manus_login == [] and storage.credentials()[2] == "none"


def test_an_outage_of_mymanus_is_not_called_a_wrong_password(client, monkeypatch):
    import manus

    monkeypatch.setattr(manus, "default_opener", lambda *args: (503, b"<html>"))
    assert send(client, ACCOUNT, **LOGIN)["message"] == "MyManus gaf een fout (503)."


def test_an_empty_password_keeps_the_old_one_and_a_new_login_drops_the_token(client, synced, manus_login):
    send(client, ACCOUNT, **LOGIN)
    wait_for_task()
    storage.meta_set("access_token", "old")
    assert send(client, ACCOUNT, company="ander", username="tm2", password="")["task"]
    wait_for_task()
    assert storage.credentials() == ("tm2", "geheim123", "app") and storage.company() == "ander"
    assert not storage.meta_get("access_token") and len(synced) == 2


@pytest.mark.parametrize("text,name", [
    ("voorbeeld", "voorbeeld"), (" Voorbeeld ", "Voorbeeld"), ("ess.manus.plus/voorbeeld", "voorbeeld"),
    ("https://ess.manus.plus/voorbeeld/login?x=1", "voorbeeld"), ("https://ess.manus.plus/", ""),
    ("../ander", ""), ("a b", ""), ("https://example.com/voorbeeld", ""), ("", ""),
])
def test_the_company_name_may_be_a_whole_address(text, name):
    from manus import company_from

    assert company_from(text) == name


# --- The sync as a task ---------------------------------------------------------------------

def test_a_sync_ends_with_the_calendars(client, monkeypatch, synced):
    import icloud_admin

    monkeypatch.setattr(icloud_admin, "connection_state", lambda: "active")
    monkeypatch.setattr(icloud_admin, "mirror_to_icloud", lambda *a, **k: {"completed": True, "error": ""})
    assert send(client, "/sync")["task"]
    state = wait_for_task()
    assert (state["status"], state["message"], state["percent"]) == ("success", "Alles is bijgewerkt", 100)
    monkeypatch.setattr(icloud_admin, "mirror_to_icloud", lambda *a, **k: {"completed": False, "error": "Apple weigert dit."})
    send(client, "/sync")
    state = wait_for_task()
    # The schedule is fine; only the calendar is not.
    assert (state["status"], state["message"]) == ("warning", "Apple weigert dit.")
    assert storage.meta_get("last_success") and storage.meta_get("last_error") == ""


def test_a_failed_sync_says_how_old_the_schedule_is(october, monkeypatch):
    def refuse(*args, **kwargs):
        raise ManusError("MyManus is niet bereikbaar.")

    monkeypatch.setattr(sync_job, "synchronize", refuse)
    storage.meta_set("last_success", "2026-10-12T09:05:00+02:00")
    sync_job.start()
    state = wait_for_task()
    assert (state["status"], state["message"], state["detail"]) == (
        "error", "MyManus is niet bereikbaar.", "Laatst bijgewerkt om 09:05.")
    assert storage.meta_get("last_success") == "2026-10-12T09:05:00+02:00"


def test_a_quiet_sync_only_shows_up_when_the_user_asks_for_it(client, monkeypatch):
    import threading

    let_go = threading.Event()
    monkeypatch.setattr(sync_job, "synchronize", lambda *a, **k: let_go.wait(5) and {"weeks": 1, "warnings": []})
    sync_job.start(quiet=True)
    try:
        assert client.get("/task", headers=INGRESS).get_json() == {"status": "none"}
        assert send(client, "/sync")["task"]
        assert client.get("/task", headers=INGRESS).get_json()["status"] == "running"
    finally:
        let_go.set()
    assert wait_for_task()["status"] == "success"


def test_a_change_during_a_task_waits_for_its_turn_and_runs_once():
    import threading

    let_go, ran = threading.Event(), []
    tasks.start("calendars", "One", lambda: let_go.wait(5) and "")
    assert not tasks.start("calendars", "Refused", lambda: ran.append("refused"))
    for name in ("first", "last"):
        assert tasks.start("calendars", name, lambda name=name: ran.append(name), queue=True)
    let_go.set()
    assert wait_for_task()["title"] == "last" and ran == ["last"]


def test_the_regular_sync_waits_for_the_interval(october):
    assert not sync_job._due()  # no login
    storage.write_secret("TM1", "wachtwoord1", "voorbeeld")
    assert sync_job._due()
    storage.meta_set("last_attempt", "2026-10-12T07:00:00+02:00")
    assert not sync_job._due()
    storage.set_sync(3, 2, 5)
    assert sync_job._due()
