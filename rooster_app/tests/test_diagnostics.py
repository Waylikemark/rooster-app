"""De exportknop onder Geavanceerd: alleen lezen, en zonder persoonlijke gegevens."""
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


def test_export_bevat_de_data_maar_geen_ids_namen_of_vrije_tekst(monkeypatch):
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


def test_export_haalt_alleen_op(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    fake = Fake()
    diagnostics.make_export(fake, storage, date(2026, 12, 19))
    assert fake.asked and all(isinstance(path, str) for path in fake.asked)


def test_knop_levert_een_download(client, monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    monkeypatch.setattr(main, "ManusClient", Fake)
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "MyManus-gegevens exporteren" in html.split("<summary>Geavanceerd</summary>")[1]
    answer = client.post("/settings/diagnostics", data={"csrf_token": csrf_from(html)}, headers=INGRESS)
    assert answer.status_code == 200
    assert "attachment" in answer.headers["Content-Disposition"]
    assert EMPLOYEE not in answer.get_data(as_text=True)


def test_zonder_inloggegevens_geen_download_maar_een_melding(client, monkeypatch):
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    answer = client.post("/settings/diagnostics", data={"csrf_token": csrf_from(html)}, headers=INGRESS, follow_redirects=True)
    assert "Vul eerst je MyManus-gebruikersnaam" in answer.get_data(as_text=True)


def test_verlofweken_kiest_recent_verlof_en_per_soort_de_laatste_twee():
    from datetime import date as d
    leaves = [
        {"first_day": d(2026, 11, 11), "kind": "Verlof opname"},
        {"first_day": d(2026, 9, 9), "kind": "Verlof opname"},
        {"first_day": d(2026, 7, 16), "kind": "Verlof opname"},
        {"first_day": d(2026, 6, 18), "kind": "Bijzonder verlof"},
        {"first_day": d(2026, 2, 6), "kind": "Verlof opname"},
        {"first_day": d(2027, 1, 16), "kind": "Verlof opname"},  # nog niet voorbij
    ]
    weeks = diagnostics.leave_weeks(leaves, d(2026, 12, 19))
    assert (2026, 25) in weeks and (2026, 46) in weeks and (2027, 2) not in weeks
    assert len(weeks) == len(set(weeks)) <= diagnostics.MAX_LEAVE_WEEKS
