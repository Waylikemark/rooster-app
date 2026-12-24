"""Alarm rules: matching, the line in the note and the form."""
from __future__ import annotations

from datetime import date

import pytest

import storage
import alarm
from ics import shift_description
from conftest import page, send, wait_for_task

CODES = {1: ("99", "Gewerkt"), 2: ("77", "Teamoverleg")}
RULES = [
    {"branch": "Sittard", "hour_codes": ["99"], "begin": 9 * 60 + 45, "alarm": 8 * 60 + 10},
    {"branch": "3137", "hour_codes": ["99"], "begin": 9 * 60 + 45, "alarm": 8 * 60 + 45},
]


def _shift(day=date(2026, 12, 28), store="Sittard", code="3176", hour_code=1, start=9 * 60 + 45):
    return {
        "date": day, "store": store, "store_code": code, "hour_code_id": hour_code,
        "start_minutes": start, "end_minutes": start + 480, "unique_key": f"d-{day}-{start}-{store}",
    }


def test_each_branch_gets_its_own_alarm():
    assert alarm.alarm_time(_shift(), CODES, RULES) == 8 * 60 + 10
    roermond = _shift(store="Roermond", code="3137")
    assert alarm.alarm_time(roermond, CODES, RULES) == 8 * 60 + 45


def test_another_hour_code_start_time_or_branch_is_unknown():
    assert alarm.alarm_time(_shift(hour_code=2), CODES, RULES) is None
    assert alarm.alarm_time(_shift(start=10 * 60), CODES, RULES) is None
    assert alarm.alarm_time(_shift(store="Eindhoven", code="9999"), CODES, RULES) is None
    assert alarm.alarm_time(_shift(hour_code=None), CODES, RULES) is None


def test_capitals_and_extra_spaces_do_not_matter():
    rules = [{"branch": " sittard ", "hour_codes": ["99"], "begin": 585, "alarm": 490}]
    assert alarm.alarm_time(_shift(store="SITTARD"), CODES, rules) == 490


def test_without_rules_nothing_changes():
    shifts = [_shift()]
    assert alarm.with_alarms(shifts, CODES, []) == shifts
    assert "Wekker" not in shift_description(shifts[0])


def test_the_note_gets_the_alarm_line_or_unknown():
    out = alarm.with_alarms([_shift(), _shift(day=date(2026, 12, 29), start=11 * 60)], CODES, RULES)
    assert "Wekker: 08:10" in shift_description(out[0])
    assert "Wekker: onbekend" in shift_description(out[1])


def test_only_the_earliest_shift_of_the_day_gets_an_alarm():
    late = _shift(start=13 * 60)
    early = _shift()
    out = alarm.with_alarms([late, early], CODES, RULES)
    assert "alarm" not in out[0]
    assert out[1]["alarm"] == "08:10"


def test_a_day_of_leave_gets_no_alarm():
    day = date(2026, 12, 28)
    out = alarm.with_alarms([_shift(day=day)], CODES, RULES, {day})
    assert "alarm" not in out[0]


def test_a_rule_with_several_hour_codes_matches_each_of_them():
    rules = [{"branch": "Sittard", "hour_codes": ["99", "77"], "begin": 585, "alarm": 490}]
    assert alarm.alarm_time(_shift(hour_code=1), CODES, rules) == 490
    assert alarm.alarm_time(_shift(hour_code=2), CODES, rules) == 490
    assert alarm.alarm_time(_shift(hour_code=3), {**CODES, 3: ("55", "Cursus")}, rules) is None


def test_rules_from_version_1_18_0_with_a_single_hour_code_are_read(client):
    storage.meta_set("alarm_rules", '[{"branch": "Sittard", "hour_code": "99", "begin": 585, "alarm": 490}]')
    assert storage.read_alarm_rules() == [{"branch": "Sittard", "hour_codes": ["99"], "begin": 585, "alarm": 490}]


def test_the_calendar_gets_the_alarm_line(client):
    import icloud

    storage.set_hour_codes([{"id": 1, "code": "99", "name": "Gewerkt", "present": True}])
    storage.save_shifts([dict(
        _shift(day=date(2026, 12, 28)), break_minutes=30, total_minutes=450, department="", department_code="",
        department_id=0, breaks=[], hour_code_id=1,
    )])
    storage.write_alarm_rules(RULES)
    wanted = icloud._wanted_events(storage, "marker", "https://agenda.test/a/", date(2026, 12, 1), date(2026, 12, 31))
    notes = [a["core"]["description"] for a in wanted.values()]
    assert any("Wekker: 08:10" in n for n in notes)
    storage.write_alarm_rules([])
    wanted = icloud._wanted_events(storage, "marker", "https://agenda.test/a/", date(2026, 12, 1), date(2026, 12, 31))
    assert not any("Wekker" in a["core"]["description"] for a in wanted.values())


@pytest.mark.parametrize("text,minutes", [
    ("09:45", 585), ("9:45", 585), ("9.45", 585), ("0945", 585), ("945", 585), ("00:00", 0), ("23:59", 1439),
])
def test_a_time_without_a_colon_is_read_too(text, minutes):
    assert alarm.clock_to_minutes(text) == minutes


@pytest.mark.parametrize("text", ["", "24:00", "09:60", "2460", "9", "nine", "09:455"])
def test_an_invalid_time_gives_nothing(text):
    assert alarm.clock_to_minutes(text) is None


# --- The form ------------------------------------------------------------------

SITTARD = {"branch": "Sittard", "hour_codes": ["99"], "begin": 585, "alarm": 490}


@pytest.mark.parametrize("branch,codes,begin,time,words", [
    ("", ["99"], "09:45", "08:10", "Kies een filiaal"),
    ("Sittard", [], "09:45", "08:10", "minstens één uurcode"),
    ("Sittard", ["77"], "kwart", "08:10", "beide tijden"),
    ("Sittard", ["77"], "09:45", "10:00", "voor het begin"),
    ("sittard", ["77", "99"], "09:45", "08:00", "uurcode 99"),
])
def test_the_form_refuses_a_wrong_rule(branch, codes, begin, time, words):
    rule, error = alarm.rule_from_form(branch, codes, begin, time, [SITTARD])
    assert rule is None and words in error


def test_the_same_hour_code_with_another_start_time_in_a_second_rule_is_allowed():
    rule, error = alarm.rule_from_form("Sittard", ["99"], "12:00", "10:30", [SITTARD])
    assert error == "" and rule == {"branch": "Sittard", "hour_codes": ["99"], "begin": 720, "alarm": 630}


def test_a_rule_can_be_added_changed_and_deleted(client):
    answer = send(client, "/settings/alarms", index="", branch="Sittard", hour_code=["99", "77"], begin="09:45", alarm="08:10")
    assert answer["ok"] and storage.read_alarm_rules() == [{**SITTARD, "hour_codes": ["99", "77"]}]
    send(client, "/settings/alarms", index="", branch="other", branch_other=" Roermond ", hour_code="99", begin="09:45", alarm="08:45")
    assert [rule["branch"] for rule in storage.read_alarm_rules()] == ["Sittard", "Roermond"]
    # The rule itself does not count as a double.
    send(client, "/settings/alarms", index="0", branch="Sittard", hour_code="99", begin="09:45", alarm="08:00")
    assert storage.read_alarm_rules()[0] == {**SITTARD, "alarm": 480}
    send(client, "/settings/alarms/delete", index="0")
    assert [rule["branch"] for rule in storage.read_alarm_rules()] == ["Roermond"]
    send(client, "/settings/alarms/delete", index="7")
    assert len(storage.read_alarm_rules()) == 1


def test_a_wrong_rule_is_not_saved_and_the_answer_says_why(client):
    answer = send(client, "/settings/alarms", index="", branch="Sittard", hour_code="99", begin="09:45", alarm="10:00")
    assert not answer["ok"] and "voor het begin" in answer["message"]
    assert storage.read_alarm_rules() == []


def _store_shift(store, code, day=date(2026, 12, 28)):
    storage.set_hour_codes([
        {"id": 1, "code": "99", "name": "Gewerkt", "present": True},
        {"id": 2, "code": "77", "name": "Overleg", "present": True},
    ])
    storage.save_shifts([dict(
        _shift(day=day, store=store, code=code), break_minutes=30, total_minutes=450, department="",
        department_code="", department_id=0, breaks=[], hour_code_id=1,
    )])


def test_the_form_offers_the_branches_and_hour_codes_of_the_schedule(client):
    _store_shift("Sittard", "3176")
    _store_shift("Roermond", "3137", day=date(2026, 12, 29))
    storage.write_alarm_rules([SITTARD])
    html = page(client, "/settings/alarms")
    assert '<option value="Sittard" selected>Sittard (3176)</option>' in html
    assert '<option value="Roermond">Roermond (3137)</option>' in html
    assert 'name="hour_code" value="99" checked' in html
    assert 'value="77"' not in html  # not in the schedule
    # iPhones only open their time picker for this type.
    assert '<input type="time" name="alarm" value="08:10" required>' in html


def test_a_branch_or_hour_code_that_is_no_longer_in_the_schedule_stays_chosen(client):
    _store_shift("Sittard", "3176")
    storage.write_alarm_rules([{"branch": "Eindhoven", "hour_codes": ["55"], "begin": 585, "alarm": 490}])
    html = page(client, "/settings/alarms")
    assert '<option value="Eindhoven" selected>Eindhoven</option>' in html
    assert 'name="hour_code" value="55" checked' in html


def test_a_new_rule_updates_the_calendars(client, monkeypatch):
    import calendar_admin

    monkeypatch.setattr(calendar_admin, "any_active", lambda: True)
    monkeypatch.setattr(calendar_admin, "fill_all", lambda **kwargs: (1, []))
    answer = send(client, "/settings/alarms", index="", branch="Sittard", hour_code="99", begin="09:45", alarm="08:10")
    assert answer["task"] and wait_for_task()["status"] == "success"
