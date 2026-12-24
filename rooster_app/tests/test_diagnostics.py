"""The export button under Advanced: read-only, and without personal data."""
from __future__ import annotations

import json
from datetime import date

import diagnostics
import main
import storage
from conftest import INGRESS, csrf_from

EMPLOYEE = "30685f05-aaaa-bbbb-cccc-0123456789ab"
BRANCH = "91dc2c60-aaaa-bbbb-cccc-0123456789ab"


class Fake:
    def __init__(self):
        self.token = None
        self.asked = []

    def login(self, name, password):
        self.token = "tok"
        return {"access_token": "tok", "expires_in": 3600}

    def get_json(self, path):
        self.asked.append(path)
        if path == "user/me":
            return {"employeeId": EMPLOYEE, "nodeId": BRANCH, "nodeName": "Plaats", "funcName": "X"}
        if "fromData" in path:
            return {"contractHours": 1920.0, "contracts": [{"employeeId": EMPLOYEE, "registerId": "50054685", "workingHours": 1920.0}]}
        if path.endswith("vacation-status"):
            return {"currentSumBalance": {"end": {"hours": 4800}}, "firstName": "Piet", "employeeName": "Achternaam, Piet"}
        if "/vacation/2026" in path:
            return [{"fromDate": 46000, "toDate": 46001, "memo": "naar de dokter", "registerId": "123", "abbr": "VL"}]
        if "salary-period/2026" in path:
            return [{"id": n, "name": f"Periode {n}", "year": 2026, "fromDate": 46000 + n * 30, "toDate": 46029 + n * 30}
                    for n in range(1, 8)]
        if "periodsummary" in path:
            return {"plusMinusGained": 120, "owner": EMPLOYEE, "selectedPeriod": {"id": 7}}
        from manus import ManusError
        raise ManusError("no", 404)


def test_export_has_the_data_but_no_ids_names_or_free_text(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    fake = Fake()
    text = diagnostics.make_export(fake, storage, date(2026, 12, 19))
    data = json.loads(text)["myManus"]
    assert data["vacation-status"]["data"]["currentSumBalance"]["end"]["hours"] == 4800
    assert data["vacation/2026"]["data"][0]["memo"] == "<weggehaald>"
    assert data["vacation/2026"]["data"][0]["abbr"] == "VL"
    assert data["vacation/2027"]["status"] == 404
    for forbidden in (EMPLOYEE, BRANCH, "Piet", "Achternaam", "secret", "naar de dokter", "tok"):
        assert forbidden not in text
    summaries = [name for name in data if name.startswith("periodsummary")]
    assert len(summaries) >= 4
    weeks = [name for name in data if name.endswith("fromData")]
    assert len(weeks) == 2 and data[weeks[0]]["data"]["contractHours"] == 1920.0
    assert data[weeks[0]]["data"]["contracts"][0]["workingHours"] == 1920.0
    assert "50054685" not in text and "profile" in json.loads(text)


def test_export_only_reads(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    fake = Fake()
    diagnostics.make_export(fake, storage, date(2026, 12, 19))
    assert fake.asked and all(isinstance(path, str) for path in fake.asked)


def test_the_button_gives_a_download(client, monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    monkeypatch.setattr(main, "ManusClient", Fake)
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "MyManus-gegevens exporteren" in html.split("<summary>Geavanceerd</summary>")[1]
    answer = client.post("/settings/diagnostics", data={"csrf_token": csrf_from(html)}, headers=INGRESS)
    assert answer.status_code == 200
    assert "attachment" in answer.headers["Content-Disposition"]
    assert EMPLOYEE not in answer.get_data(as_text=True)


def test_without_credentials_a_message_instead_of_a_download(client, monkeypatch):
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    answer = client.post("/settings/diagnostics", data={"csrf_token": csrf_from(html)}, headers=INGRESS, follow_redirects=True)
    assert "Vul eerst je MyManus-gebruikersnaam" in answer.get_data(as_text=True)


def test_leave_weeks_picks_recent_leave_and_the_last_two_of_each_kind():
    from datetime import date as d
    leaves = [
        {"first_day": d(2026, 11, 11), "kind": "Verlof opname"},
        {"first_day": d(2026, 9, 9), "kind": "Verlof opname"},
        {"first_day": d(2026, 7, 16), "kind": "Verlof opname"},
        {"first_day": d(2026, 6, 18), "kind": "Bijzonder verlof"},
        {"first_day": d(2026, 2, 6), "kind": "Verlof opname"},
        {"first_day": d(2027, 1, 16), "kind": "Verlof opname"},  # not over yet
    ]
    weeks = diagnostics.leave_weeks(leaves, d(2026, 12, 19))
    assert (2026, 25) in weeks and (2026, 46) in weeks and (2027, 2) not in weeks
    assert len(weeks) == len(set(weeks)) <= diagnostics.MAX_LEAVE_WEEKS
