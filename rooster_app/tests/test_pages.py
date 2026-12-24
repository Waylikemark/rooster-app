"""Pages and ingress."""
import pathlib
from datetime import date, datetime
from decimal import Decimal

import pytest

import clock
import schedule_page
import storage
from conftest import INGRESS, page, send, wait_for_task


ROOT = pathlib.Path(__file__).resolve().parents[2]


def _at(monkeypatch, *moment):
    monkeypatch.setattr(clock, "now", lambda: datetime(*moment, tzinfo=clock.AMSTERDAM))


def _shift(day, start=9 * 60, end=17 * 60, store="Sittard", **changes):
    return {
        "date": day, "start_minutes": start, "end_minutes": end, "break_minutes": 30, "total_minutes": end - start - 30,
        "store": store, "store_code": "3176", "department": "Afdeling", "department_id": 3, "breaks": [(720, 750)],
        "unique_key": f"dienst-{day}-{start}", **changes,
    }


def _leave(first, last=None, **changes):
    return {"first_day": first, "last_day": last or first, "unique_key": f"verlof-{first}", "kind": "Vakantie", **changes}


def _context(monkeypatch, *moment, **args):
    _at(monkeypatch, *moment)
    return schedule_page.build_context(args, clock.now())


def _cells(context) -> dict:
    return {day["date"].day: day for week in context["weeks"] for day in week if day}


# --- Month ----------------------------------------------------------------------

def test_the_app_opens_on_this_month_and_goes_to_the_months_around_it(client, monkeypatch):
    _at(monkeypatch, 2026, 12, 24, 10, 42)
    storage.save_shifts([_shift(date(2026, 12, 1))])
    html = page(client, "/")
    assert ">December <span" in html.replace("\n", "")
    assert 'href="/?month=2026-11" aria-label="Vorige maand"' in html
    assert 'href="/?month=2027-01" aria-label="Volgende maand"' in html
    assert 'aria-current="page">Maand</a>' in html
    assert ">Vandaag</a>" not in html
    # Another month: the way to its week, and back to today.
    html = page(client, "/?month=2026-09")
    assert "view=week&amp;date=2026-09-01" in html and ">Vandaag</a>" in html


def test_a_day_knows_its_branch_hour_code_and_holiday(monkeypatch):
    storage.meta_set("store", "Sittard")
    storage.set_hour_codes([
        {"id": 1, "code": "99", "name": "Gewerkt", "present": True},
        {"id": 2, "code": "77", "name": "Overleg", "present": False},
    ])
    storage.set_hour_code_choices({2: True})
    storage.save_shifts([
        _shift(date(2026, 12, 1), hour_code_id=1),
        _shift(date(2026, 12, 2), store="Roermond", hour_code_id=2),
        _shift(date(2026, 12, 26), hour_code_id=1),
    ])
    storage.replace_holidays(date(2026, 12, 25), date(2026, 12, 26), [date(2026, 12, 25), date(2026, 12, 26)])
    context = _context(monkeypatch, 2026, 12, 24, 10, 42)
    cells = _cells(context)
    assert (cells[1]["own"], cells[1]["marked"], cells[1]["past"]) == (True, False, True)
    assert (cells[2]["own"], cells[2]["marked"], cells[2]["shifts"][0]["code"]) == (False, True, "77 Overleg")
    assert cells[24]["today"] and cells[24]["kind"] == ""
    assert cells[25]["kind"] == "holiday" and cells[26]["kind"] == "shift" and cells[26]["holiday"]
    # "Afdeling" is what MyManus says without a real department.
    assert cells[1]["shifts"][0]["department"] == ""
    assert context["legend"] == ["own", "other", "code", "holiday"]
    storage.meta_set("mark_hour_codes", "0")
    assert "code" not in _context(monkeypatch, 2026, 12, 24, 10, 42)["legend"]


def test_leave_of_several_days_is_one_strip_that_goes_on_in_the_next_week(monkeypatch):
    storage.replace_leave_of_years([2026], [
        _leave(date(2026, 12, 11), date(2026, 12, 15)), _leave(date(2026, 12, 16), requested=True),
    ])
    cells = _cells(_context(monkeypatch, 2026, 12, 24, 10, 42))
    ends = {n: (cells[n]["kind"], cells[n]["first"], cells[n]["last"]) for n in range(11, 17)}
    assert ends == {
        11: ("leave", True, False), 12: ("leave", False, False), 13: ("leave", False, True),
        14: ("leave", True, False), 15: ("leave", False, True), 16: ("requested", True, True),
    }


def test_leave_hides_the_cancelled_shift_and_a_request_does_not(client, monkeypatch):
    _at(monkeypatch, 2026, 10, 1, 8, 0)
    storage.save_shifts([_shift(date(2026, 10, 11)), _shift(date(2026, 10, 12))])
    storage.replace_leave_of_years([2026], [
        _leave(date(2026, 10, 11)), _leave(date(2026, 10, 12), requested=True),
    ])
    cells = _cells(schedule_page.build_context({}, clock.now()))
    assert cells[11]["kind"] == "leave" and cells[11]["shifts"] == []
    assert cells[12]["kind"] == "shift" and cells[12]["leave"] == "Verlof aangevraagd"
    assert "Verlof aangevraagd" in page(client, "/")


@pytest.mark.parametrize("from_,to,shown,text", [
    (12 * 60, 1439, ("09:00", "12:00"), "Vrij vanaf 12:00"),
    (0, 12 * 60, ("12:00", "17:00"), "Vrij tot 12:00"),
    (17 * 60, 1439, ("09:00", "17:00"), "Vrij vanaf 17:00"),
])
def test_partial_leave_shortens_the_shift_and_says_so(monkeypatch, from_, to, shown, text):
    storage.save_shifts([_shift(date(2026, 10, 11))])
    storage.replace_leave_of_years([2026], [_leave(date(2026, 10, 11), partial=True, from_minutes=from_, to_minutes=to)])
    day = _cells(_context(monkeypatch, 2026, 10, 1, 8, 0))[11]
    assert (day["shifts"][0]["start"], day["shifts"][0]["end"]) == shown
    assert day["leave"] == text and day["partial"]


# --- Week -------------------------------------------------------------------------

def test_the_week_goes_across_new_year_and_lists_the_week_after(client, monkeypatch):
    storage.save_shifts([_shift(date(2026, 12, 31)), _shift(date(2027, 1, 1), 780, 1260), _shift(date(2027, 1, 4))])
    storage.replace_holidays(date(2027, 1, 1), date(2027, 1, 1), [date(2027, 1, 1)])
    context = _context(monkeypatch, 2027, 1, 1, 10, 0, view="week")
    assert (context["title"], context["subtitle"]) == ("Week 53", "28 dec – 3 jan")
    assert [len(day["shifts"]) for day in context["days"]] == [0, 0, 0, 1, 1, 0, 0]
    assert [day["date"] for day in context["listing"]] == [date(2027, 1, 4)]
    html = page(client, "/?view=week")
    assert 'aria-current="page">Week</a>' in html
    assert "view=week&amp;date=2026-12-21" in html and "view=week&amp;date=2027-01-04" in html


def test_the_hours_above_the_week_grow_with_an_early_or_night_shift(monkeypatch):
    storage.save_shifts([_shift(date(2026, 12, 28))])
    axis = _context(monkeypatch, 2026, 12, 28, 6, 0, view="week")["axis"]
    assert axis["hours"] == [8, 10, 12, 14, 16, 18, 20, 22]
    storage.save_shifts([_shift(date(2026, 12, 29), 5 * 60, 9 * 60), _shift(date(2026, 12, 30), 22 * 60, 6 * 60, total_minutes=450)])
    context = _context(monkeypatch, 2026, 12, 28, 6, 0, view="week")
    assert context["axis"]["hours"][0] == 4 and context["axis"]["hours"][-1] == 6
    bars = [day["shifts"][0] for day in context["days"][:3]]
    assert bars[1]["left"] < bars[0]["left"] < bars[2]["left"]
    assert round(bars[2]["left"] + bars[2]["width"]) == 100


# --- Next shift and lists -------------------------------------------------------------

@pytest.mark.parametrize("moment,today,distance", [
    ((2026, 12, 28, 7, 30), True, "over 1 uur"),
    ((2026, 12, 28, 8, 20), True, "over 40 min"),
    ((2026, 12, 28, 11, 0), True, "nog 6 uur"),
    ((2026, 12, 27, 23, 0), False, "morgen"),
    ((2026, 12, 24, 10, 42), False, "over 4 dagen"),
])
def test_the_next_shift_says_how_long_it_takes(monkeypatch, moment, today, distance):
    storage.save_shifts([_shift(date(2026, 12, 28)), _shift(date(2026, 12, 30), 750, 1260)])
    following = _context(monkeypatch, *moment)["next_shift"]
    assert following["card"]["date"] == date(2026, 12, 28)
    assert (following["today"], following["distance"], following["after"]) == (today, distance, "daarna woensdag 12:30")


def test_after_the_shift_the_next_one_counts_and_a_night_shift_lasts_until_the_morning(monkeypatch):
    storage.save_shifts([_shift(date(2026, 12, 28), 22 * 60, 6 * 60), _shift(date(2027, 1, 20))])
    following = _context(monkeypatch, 2026, 12, 29, 4, 0)["next_shift"]
    assert (following["distance"], following["after"]) == ("nog 2 uur", "daarna 20 jan 09:00")
    following = _context(monkeypatch, 2026, 12, 29, 6, 0)["next_shift"]
    assert following["card"]["date"] == date(2027, 1, 20) and following["after"] == ""


def test_the_list_shows_the_alarm_and_asks_to_choose_without_a_rule(client, monkeypatch):
    storage.set_hour_codes([{"id": 1, "code": "99", "name": "Gewerkt", "present": True}])
    storage.save_shifts([_shift(date(2026, 12, 28), hour_code_id=1), _shift(date(2026, 12, 29), 600, hour_code_id=1)])
    assert [day["alarm"] for day in _context(monkeypatch, 2026, 12, 24, 10, 42)["listing"]] == [None, None]
    storage.write_alarm_rules([{"branch": "Sittard", "hour_codes": ["99"], "begin": 540, "alarm": 445}])
    assert [day["alarm"] for day in _context(monkeypatch, 2026, 12, 24, 10, 42)["listing"]] == ["07:25", "kies zelf"]
    html = page(client, "/")
    assert "07:25" in html and "kies zelf" in html
    # An alarm of yesterday helps nobody.
    assert _cells(_context(monkeypatch, 2026, 12, 29, 10, 0))[28]["alarm"] is None


def test_every_day_that_can_be_tapped_has_a_sheet(client, monkeypatch):
    import re

    _at(monkeypatch, 2026, 12, 24, 10, 42)
    storage.save_shifts([_shift(date(2026, 12, 28)), _shift(date(2027, 1, 4)), _shift(date(2027, 2, 9))])
    storage.replace_leave_of_years([2026], [_leave(date(2026, 12, 11))])
    for path in ("/", "/?view=week", "/?month=2026-11", "/?month=2027-02"):
        html = page(client, path)
        wanted = set(re.findall(r'data-sheet="([^"]+)"', html))
        assert wanted and wanted <= set(re.findall(r'<dialog id="([^"]+)"', html))


def test_without_a_login_the_page_says_what_to_do(client):
    assert "Log in met je gegevens van MyManus" in page(client, "/")


def test_the_calendar_refuses_an_invalid_view_or_date(client):
    for query in ("view=jaar", "view=day", "view=week&date=2026-02-30", "month=0001-01", "view=week&date=0001-01-01"):
        assert client.get("/?" + query, headers=INGRESS).status_code == 400


def test_without_ingress_there_is_no_dashboard(client):
    answer = client.get("/")
    assert answer.status_code == 403
    assert "zijbalk" in answer.get_data(as_text=True)


def test_a_forged_header_from_outside_the_network_does_not_get_in(client):
    answer = client.get(
        "/",
        headers={"X-Ingress-Path": "/api/hassio_ingress/abc"},
        environ_base={"REMOTE_ADDR": "8.8.8.8"},
    )
    assert answer.status_code == 403


def test_the_ingress_prefix_is_in_the_links(client):
    answer = client.get("/", headers={"X-Ingress-Path": "/api/hassio_ingress/abc"})
    html = answer.get_data(as_text=True)
    assert answer.status_code == 200
    assert 'href="/api/hassio_ingress/abc/settings"' in html


def test_the_calendar_feed_does_not_exist(client):
    # Without the sidebar the gatekeeper stays closed. With the sidebar there is no
    # route.
    assert client.get("/calendar/secret.ics").status_code == 403
    answer = client.get("/calendar/secret.ics", headers=INGRESS)
    assert answer.status_code == 404
    assert b"BEGIN:VCALENDAR" not in answer.data


def test_a_post_without_csrf_is_refused(client):
    answer = client.post("/sync", data={}, headers=INGRESS)
    assert answer.status_code == 400


def test_the_version_in_config_and_code_is_the_same():
    import main

    text = (ROOT / "rooster_app" / "config.yaml").read_text(encoding="utf-8")
    assert f'version: "{main.VERSION}"' in text


def test_ingress_stays_on_the_default_port_without_an_open_port():
    """8099 is the default ingress port. Do not repeat it in config.yaml, the add-on
    linter rejects that. The app must listen on it. The smoke test maps 8099 only to
    be able to reach the sidebar.
    """
    config = (ROOT / "rooster_app" / "config.yaml").read_text(encoding="utf-8")
    without_comments = "\n".join(line.split("#", 1)[0] for line in config.splitlines())
    assert "ingress: true" in without_comments
    assert "ingress_port" not in without_comments
    assert "ports:" not in without_comments
    assert "ports_description" not in without_comments
    script = (ROOT / "rooster_app" / "rootfs" / "usr" / "bin" / "rooster-app").read_text(encoding="utf-8")
    assert 'export PORT="8099"' in script
    app = (ROOT / "rooster_app" / "app" / "main.py").read_text(encoding="utf-8")
    assert 'os.environ.get("PORT", "8099")' in app
    smoke = (ROOT / ".github" / "workflows" / "build.yaml").read_text(encoding="utf-8")
    assert "8099:8099" in smoke
    assert "localhost:8099" in smoke
    assert "X-Ingress-Path" in smoke
    assert "kale poort" not in smoke
    assert "calendar_feed" not in smoke


def test_ingress_only_from_the_proxy_address():
    from main import DEFAULT_INGRESS, sender_allowed, networks_from

    assert DEFAULT_INGRESS == "172.30.32.2"
    networks = networks_from(DEFAULT_INGRESS)
    assert sender_allowed("172.30.32.2", networks)
    assert not sender_allowed("172.30.32.1", networks)
    assert not sender_allowed("172.30.32.3", networks)
    assert not sender_allowed("172.30.33.2", networks)
    source = (ROOT / "rooster_app" / "app" / "main.py").read_text(encoding="utf-8")
    assert 'DEFAULT_INGRESS = "172.30.32.2"' in source
    assert 'ip_network("172.30.32.0/23")' not in source


def test_the_secret_file_is_0600_from_the_start():
    import os

    old = os.umask(0)
    try:
        storage.write_secret("example", "niet-echt", "voorbeeld")
        mode = os.stat(storage.SECRET_PATH).st_mode & 0o777
    finally:
        os.umask(old)
    assert mode == 0o600


def test_the_addon_options_hold_no_login():
    config = (ROOT / "rooster_app" / "config.yaml").read_text(encoding="utf-8")
    assert not any(word in config for word in ("tenant", "gebruikersnaam", "wachtwoord", "password?"))


# --- Settings and tasks -----------------------------------------------------------------

def test_every_page_opens_in_both_languages(client, monkeypatch):
    _at(monkeypatch, 2026, 12, 24, 10, 42)
    paths = ["/", "/?view=week", "/balance", "/leave", "/settings"] + [
        f"/settings/{name}" for name in ("icloud", "ha", "events", "alarms", "fetch", "hour_codes", "balances", "export", "account")]
    for language, word in (("nl", "Instellingen"), ("en", "Settings")):
        client.set_cookie("rooster_lang", language)
        for path in paths:
            html = page(client, path)
            assert f'<html lang="{language}"' in html and word in html, path


def test_a_sync_without_credentials_stops_with_a_message_and_stays_on_the_page(client):
    assert send(client, "/sync")["task"]
    assert wait_for_task()["status"] == "error"
    shown = client.get("/task", headers=INGRESS).get_json()
    assert shown["message"] == "Log eerst in bij MyManus."
    assert shown["actions"] == [{"name": "again", "label": "Opnieuw"}]
    # It stays until the user closes it, also on another page.
    assert "Log eerst in bij MyManus." in page(client, "/leave")
    send(client, "/task/dismiss")
    assert client.get("/task", headers=INGRESS).get_json() == {"status": "none"}


def test_without_javascript_a_form_goes_back_to_its_page(client):
    from conftest import csrf_from

    token = csrf_from(page(client, "/settings"))
    answer = client.post("/settings/balances", data={"csrf_token": token}, headers=INGRESS)
    assert answer.status_code == 302 and answer.headers["Location"].endswith("/settings/balances")
    assert "Opgeslagen" in client.get("/settings/balances", headers=INGRESS).get_data(as_text=True)


def test_hour_codes_can_be_hidden_and_put_back(client):
    storage.set_hour_codes([
        {"id": 1, "code": "99", "name": "Gewerkt", "present": True},
        {"id": 2, "code": "12", "name": "Opname", "present": False},
    ])
    send(client, "/settings/hour_codes", all=["1", "2"], show=["2"])
    assert storage.hour_code_choices() == {1: False, 2: True}
    send(client, "/settings/hour_codes", reset="1")
    assert storage.hour_code_choices() == {}
    send(client, "/settings/hour_codes/mark")
    assert storage.mark_hour_codes() is False


def test_the_assets_have_the_version_in_their_address(client):
    import main

    html = page(client, "/")
    for name in ("app.css", "app.js", "theme.js"):
        assert f"/static/{name}?v={main.VERSION}" in html
        assert client.get(f"/static/{name}", headers=INGRESS).status_code == 200


def test_the_page_scrolls_beside_the_tabs_and_not_behind_them(client):
    html = page(client, "/")
    tabs, pane, main_ = html.index('<nav class="tabs"'), html.index('<div class="page">'), html.index("<main")
    assert '<body class="framed"' in html and tabs < html.index("</nav>") < pane < main_
    css = client.get("/static/app.css", headers=INGRESS).get_data(as_text=True)
    assert "position: fixed" not in css.split(".tabs {")[1].split("}")[0]


def test_the_edges_are_measured_again_after_the_answer_of_home_assistant(client):
    script = client.get("/static/theme.js", headers=INGRESS).get_data(as_text=True)
    assert script.index('"home-assistant/properties"') < script.rindex("fill();")


def test_the_chosen_view_follows_the_card_of_the_theme(client):
    css = client.get("/static/app.css", headers=INGRESS).get_data(as_text=True)
    assert css.count("--raised:") == 1 and "--raised: color-mix(in srgb, var(--text) var(--raised-share), var(--card))" in css


def test_hours_look_like_mymanus():
    import formats

    assert formats.hours(Decimal(7718) / 60) == "128:38"
    assert formats.hours(Decimal(-15) / 60, sign=True) == "−0:15"
    assert formats.hours(Decimal(38) / 60, sign=True) == "+0:38"
    assert formats.hours(0, sign=True) == "0:00" and formats.hours(None) == "–"
    assert formats.number("50") == "50" and formats.number("23.70") == "23,7"


@pytest.mark.parametrize("iso,text", [
    (None, "nog niet"), ("kapot", "nog niet"), ("2026-12-24T09:05:00+01:00", "om 09:05"),
    ("2026-12-23T23:59:00+01:00", "gisteren om 23:59"), ("2026-12-25T01:00:00+01:00", "morgen om 01:00"),
    ("2026-12-01T09:05:00", "op 1 dec om 09:05"), ("2026-12-24T08:05:00+00:00", "om 09:05"),
])
def test_moments_are_short(iso, text):
    import formats

    assert formats.moment(iso, datetime(2026, 12, 24, 10, 42, tzinfo=clock.AMSTERDAM)) == text
