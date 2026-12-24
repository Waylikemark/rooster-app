"""The sync settings: interval, window, notice outside the window, signing in."""
from __future__ import annotations

import json
import pathlib
from datetime import date

import main
import storage
from conftest import INGRESS, csrf_from


def _post(client, path, **data):
    token = csrf_from(client.get("/settings", headers=INGRESS).get_data(as_text=True))
    return client.post(path, data={"csrf_token": token, **data}, headers=INGRESS, follow_redirects=True)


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


def test_settings_shows_the_sync_group_and_no_legacy(client):
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "<summary>Synchroniseren</summary>" in html
    assert "Nu synchroniseren" in html and "Elke zoveel uur" in html
    assert "<summary>Legacy</summary>" not in html
    assert "Nu vernieuwen" not in html and "Laatst gezien" not in html
    assert "Cao-loonschaal" not in html and "Contractperiode" not in html
    assert "Agenda's opnieuw vullen" not in html.split("<summary>Geavanceerd</summary>")[1]


def test_saving_changes_interval_and_window_and_reset_puts_them_back(client):
    answer = _post(client, "/settings/sync", hours="8", months="6", weeks="12")
    assert "Opgeslagen" in answer.get_data(as_text=True)
    assert storage.sync_hours() == 8 and storage.window() == (6, 12)
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert 'value="6"' in html and "Standaard herstellen" in html.split("Automatisch ophalen")[1]
    _post(client, "/settings/sync", reset="1")
    assert storage.window() == (2, 5) and storage.sync_hours() == 4


def test_invalid_values_are_refused(client):
    for data in ({"hours": "0", "months": "2", "weeks": "5"}, {"hours": "4", "months": "13", "weeks": "5"},
                 {"hours": "4", "months": "2", "weeks": "27"}, {"hours": "x", "months": "2", "weeks": "5"}):
        _post(client, "/settings/sync", **data)
    assert storage.window() == (2, 5) and storage.sync_hours() == 4


def test_zero_months_back_starts_on_the_first_of_this_month():
    storage.set_sync(4, 0, 1)
    first_day, last_day = storage.sync_range(date(2026, 10, 12))
    assert first_day == date(2026, 10, 1) and last_day == date(2026, 10, 19)


def _weeks_fetched(fake) -> set[str]:
    return {path.split("/schedule/")[1].split("/fromData")[0] for kind, path in fake.calls if kind == "GET" and path.endswith("/fromData")}


def test_the_sync_fetches_exactly_the_configured_window():
    from sync import synchronize
    from test_sync import Fake

    storage.write_secret("TM1", "wachtwoord1")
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


def test_a_month_outside_the_window_gets_a_notice_and_inside_not(client, monkeypatch):
    monkeypatch.setattr(main, "today", lambda: date(2026, 10, 12))
    inside = client.get("/?month=2026-10", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" not in inside
    far_away = client.get("/?month=2025-01", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" in far_away and "t/m 16 november 2026" in far_away
    schedule = client.get("/?month=2027-06", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" in schedule
    storage.set_sync(4, 12, 26)
    assert "buiten wat de app ophaalt" not in client.get("/?month=2026-01", headers=INGRESS).get_data(as_text=True)


def test_shifts_outside_a_smaller_window_are_kept(client, monkeypatch):
    from test_ha_calendar import _shift

    monkeypatch.setattr(main, "today", lambda: date(2026, 10, 12))
    storage.save_shifts([_shift(date(2026, 6, 3))])
    storage.set_sync(4, 0, 1)
    assert len(storage.all_shifts()) == 1
    html = client.get("/?month=2026-06", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" in html and "wijzigingen in het rooster komen hier niet binnen" in html


def test_the_login_form_is_only_for_standalone_or_source_app(client, monkeypatch):
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Gegevens voor MyManus" not in html and "configuratie van de add-on" in html
    storage.write_secret("tm1", "geheim123")
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Gegevens voor MyManus" in html
    pathlib.Path(storage.DATA_DIR, "options.json").write_text(json.dumps({"gebruikersnaam": "TM9", "wachtwoord": "x"}))
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Gegevens voor MyManus" not in html and "TM9" not in html
