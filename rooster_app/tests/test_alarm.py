"""Wekkerregels: matchen, de regel in de notitie en het formulier."""
from __future__ import annotations

from datetime import date

import pytest

import storage
import alarm
from ics import shift_description
from conftest import INGRESS, csrf_from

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


def test_sittard_en_roermond_krijgen_hun_eigen_wekker():
    assert alarm.alarm_time(_shift(), CODES, RULES) == 8 * 60 + 10
    roermond = _shift(store="Roermond", code="3137")
    assert alarm.alarm_time(roermond, CODES, RULES) == 8 * 60 + 45


def test_een_andere_uurcode_begintijd_of_filiaal_is_onbekend():
    assert alarm.alarm_time(_shift(hour_code=2), CODES, RULES) is None
    assert alarm.alarm_time(_shift(start=10 * 60), CODES, RULES) is None
    assert alarm.alarm_time(_shift(store="Eindhoven", code="9999"), CODES, RULES) is None
    assert alarm.alarm_time(_shift(hour_code=None), CODES, RULES) is None


def test_hoofdletters_en_extra_spaties_maken_niet_uit():
    rules = [{"branch": " sittard ", "hour_codes": ["99"], "begin": 585, "alarm": 490}]
    assert alarm.alarm_time(_shift(store="SITTARD"), CODES, rules) == 490


def test_zonder_regels_verandert_er_niets():
    shifts = [_shift()]
    assert alarm.with_alarms(shifts, CODES, []) == shifts
    assert "Wekker" not in shift_description(shifts[0])


def test_de_notitie_krijgt_de_wekkerregel_of_onbekend():
    out = alarm.with_alarms([_shift(), _shift(day=date(2026, 12, 29), start=11 * 60)], CODES, RULES)
    assert "Wekker: 08:10" in shift_description(out[0])
    assert "Wekker: onbekend" in shift_description(out[1])


def test_alleen_de_vroegste_dienst_van_de_dag_krijgt_een_wekker():
    late = _shift(start=13 * 60)
    early = _shift()
    out = alarm.with_alarms([late, early], CODES, RULES)
    assert "alarm" not in out[0]
    assert out[1]["alarm"] == "08:10"


def test_een_dag_met_verlof_krijgt_geen_wekker():
    day = date(2026, 12, 28)
    out = alarm.with_alarms([_shift(day=day)], CODES, RULES, {day})
    assert "alarm" not in out[0]


@pytest.mark.parametrize("rows,part", [
    ((["Sittard"], [["99"]], ["09:45"], [""]), "half ingevuld"),
    ((["Sittard"], [[]], ["09:45"], ["08:10"]), "minstens één uurcode"),
    ((["Sittard"], [["99"]], ["negen uur"], ["08:10"]), "uu:mm"),
    ((["Sittard"], [["99"]], ["09:45"], ["09:45"]), "vóór het begin"),
    ((["Sittard", "sittard"], [["99", "77"], ["77"]], ["09:45", "9:45"], ["08:10", "08:00"]), "uurcode 77 staat al"),
])
def test_het_formulier_weigert_foute_regels(rows, part):
    rules, error = alarm.rules_from_form(*rows)
    assert rules == []
    assert part in error


def test_het_formulier_laat_lege_rijen_en_verwijderde_rijen_weg():
    rules, error = alarm.rules_from_form(
        ["Sittard", "Roermond", ""], [["99"], ["99"], []], ["09:45", "09:45", ""], ["8:10", "08:45", ""], removed=["1"],
    )
    assert error == ""
    assert rules == [{"branch": "Sittard", "hour_codes": ["99"], "begin": 585, "alarm": 490}]


def test_een_regel_met_meerdere_uurcodes_past_bij_elk_van_die_codes():
    rules = [{"branch": "Sittard", "hour_codes": ["99", "77"], "begin": 585, "alarm": 490}]
    assert alarm.alarm_time(_shift(hour_code=1), CODES, rules) == 490
    assert alarm.alarm_time(_shift(hour_code=2), CODES, rules) == 490
    assert alarm.alarm_time(_shift(hour_code=3), {**CODES, 3: ("55", "Cursus")}, rules) is None


def test_dezelfde_uurcode_met_een_andere_begintijd_in_een_tweede_regel_mag():
    rules, error = alarm.rules_from_form(
        ["Sittard", "Sittard"], [["99"], ["99"]], ["09:45", "12:00"], ["08:10", "10:30"],
    )
    assert error == "" and len(rules) == 2


def test_regels_uit_versie_1_18_0_met_een_enkele_uurcode_worden_gelezen(client):
    storage.meta_set("alarm_rules", '[{"branch": "Sittard", "hour_code": "99", "begin": 585, "alarm": 490}]')
    assert storage.read_alarm_rules() == [{"branch": "Sittard", "hour_codes": ["99"], "begin": 585, "alarm": 490}]


def test_regels_bewaren_en_op_de_instellingenpagina_zien(client):
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    token = csrf_from(html)
    answer = client.post(
        "/settings/alarms",
        data={"csrf_token": token, "branch": ["Sittard", ""], "hour_code_0": ["99", "77"], "hour_code_1": [],
              "begin": ["9:45", ""], "alarm": ["08:10", ""]},
        headers=INGRESS, follow_redirects=True,
    )
    assert "Wekkerregels opgeslagen" in answer.get_data(as_text=True)
    assert storage.read_alarm_rules() == [{"branch": "Sittard", "hour_codes": ["99", "77"], "begin": 585, "alarm": 490}]
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert 'value="Sittard"' in html and 'value="08:10"' in html


def test_een_foute_regel_wordt_niet_bewaard(client):
    token = csrf_from(client.get("/settings", headers=INGRESS).get_data(as_text=True))
    client.post(
        "/settings/alarms",
        data={"csrf_token": token, "branch": ["Sittard"], "hour_code_0": ["99"], "begin": ["09:45"], "alarm": ["10:00"]},
        headers=INGRESS,
    )
    assert storage.read_alarm_rules() == []


def test_de_agenda_krijgt_de_wekkerregel(client):
    import icloud

    storage.put_hour_codes([{"id": 1, "code": "99", "name": "Gewerkt", "present": True}])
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


def test_de_instellingenpagina_biedt_de_uurcodes_als_keuzelijst(client):
    storage.put_hour_codes([
        {"id": 1, "code": "99", "name": "Gewerkt", "present": True},
        {"id": 2, "code": "77", "name": "Overleg", "present": True},
    ])
    storage.write_alarm_rules([{"branch": "Sittard", "hour_codes": ["99"], "begin": 585, "alarm": 490}])
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert 'type="checkbox" name="uurcode_0" value="99" checked' in html
    assert 'type="checkbox" name="uurcode_0" value="77" >' in html or 'name="uurcode_0" value="77" ' in html
    assert 'name="uurcode_1" value="99"' in html  # de lege rij onderaan


def _store_shift(store, code, day=date(2026, 12, 28)):
    storage.put_hour_codes([{"id": 1, "code": "99", "name": "Gewerkt", "present": True}])
    storage.save_shifts([dict(
        _shift(day=day, store=store, code=code), break_minutes=30, total_minutes=450, department="",
        department_code="", department_id=0, breaks=[], hour_code_id=1,
    )])


def test_het_filiaal_kies_je_uit_de_filialen_van_je_rooster(client):
    _store_shift("Sittard", "3176")
    _store_shift("Roermond", "3137", day=date(2026, 12, 29))
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert '<select name="branch">' in html
    assert '<option value="Sittard" >Sittard (3176)</option>' in html
    assert '<option value="Roermond" >Roermond (3137)</option>' in html


def test_een_bewaard_filiaal_staat_geselecteerd_ook_als_het_niet_in_je_rooster_staat(client):
    storage.put_hour_codes([{"id": 1, "code": "99", "name": "Gewerkt", "present": True}])
    storage.write_alarm_rules([{"branch": "Eindhoven", "hour_codes": ["99"], "begin": 585, "alarm": 490}])
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert '<option value="Eindhoven" selected>Eindhoven</option>' in html


def test_een_ingetypt_filiaal_gaat_voor_de_keuzelijst(client):
    token = csrf_from(client.get("/settings", headers=INGRESS).get_data(as_text=True))
    client.post(
        "/settings/alarms",
        data={"csrf_token": token, "branch": ["", ""], "branch_other": ["Roermond", ""],
              "hour_code_0": ["99"], "hour_code_1": [], "begin": ["09:45", ""], "alarm": ["08:45", ""]},
        headers=INGRESS,
    )
    assert storage.read_alarm_rules() == [{"branch": "Roermond", "hour_codes": ["99"], "begin": 585, "alarm": 525}]


@pytest.mark.parametrize("text,minutes", [
    ("09:45", 585), ("9:45", 585), ("9.45", 585), ("0945", 585), ("945", 585), ("00:00", 0), ("23:59", 1439),
])
def test_een_tijd_zonder_dubbele_punt_wordt_ook_gelezen(text, minutes):
    assert alarm.clock_to_minutes(text) == minutes


@pytest.mark.parametrize("text", ["", "24:00", "09:60", "2460", "9", "nine", "09:455"])
def test_een_ongeldige_tijd_geeft_niets(text):
    assert alarm.clock_to_minutes(text) is None


def test_de_tijdvelden_openen_de_tijdkiezer_van_de_telefoon(client):
    storage.write_alarm_rules([{"branch": "Sittard", "hour_codes": ["99"], "begin": 585, "alarm": 490}])
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert '<input type="time" name="begin" value="09:45" step="60">' in html
    assert '<input type="time" name="alarm" value="08:10" step="60">' in html
    assert 'inputmode="numeric"' not in html[html.index("Wekkerregels"):html.index("Home Assistant-agenda</summary>")]
