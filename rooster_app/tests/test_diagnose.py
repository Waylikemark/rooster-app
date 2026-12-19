"""De exportknop onder Geavanceerd: alleen lezen, en zonder persoonlijke gegevens."""
from __future__ import annotations

import json
from datetime import date

import diagnose
import main
import opslag
from conftest import INGRESS, csrf_uit

MEDEWERKER = "30685f05-aaaa-bbbb-cccc-0123456789ab"
FILIAAL = "91dc2c60-aaaa-bbbb-cccc-0123456789ab"


class Nep:
    def __init__(self):
        self.token = None
        self.gevraagd = []

    def login(self, naam, wachtwoord):
        self.token = "tok"
        return {"access_token": "tok", "expires_in": 3600}

    def get_json(self, pad):
        self.gevraagd.append(pad)
        if pad == "user/me":
            return {"employeeId": MEDEWERKER, "nodeId": FILIAAL, "nodeName": "Plaats", "funcName": "X"}
        if "fromData" in pad:
            return {"contractHours": 1920.0, "contracts": [{"employeeId": MEDEWERKER, "registerId": "50054685", "workingHours": 1920.0}]}
        if pad.endswith("vacation-status"):
            return {"currentSumBalance": {"end": {"hours": 4800}}, "firstName": "Piet", "employeeName": "Achternaam, Piet"}
        if "/vacation/2026" in pad:
            return [{"fromDate": 46000, "toDate": 46001, "memo": "naar de dokter", "registerId": "123", "abbr": "VL"}]
        if "salary-period/2026" in pad:
            return [{"id": n, "name": f"Periode {n}", "year": 2026, "fromDate": 46000 + n * 30, "toDate": 46029 + n * 30}
                    for n in range(1, 8)]
        if "periodsummary" in pad:
            return {"plusMinusGained": 120, "owner": MEDEWERKER, "selectedPeriod": {"id": 7}}
        from manus import ManusFout
        raise ManusFout("nee", 404)


def test_export_bevat_de_data_maar_geen_ids_namen_of_vrije_tekst(monkeypatch):
    monkeypatch.setattr(opslag, "inloggegevens", lambda: ("voorbeeld", "geheim", "app"))
    nep = Nep()
    tekst = diagnose.maak_export(nep, opslag, date(2026, 12, 19))
    data = json.loads(tekst)["myManus"]
    assert data["vacation-status"]["data"]["currentSumBalance"]["end"]["hours"] == 4800
    assert data["vacation/2026"]["data"][0]["memo"] == "<weggehaald>"
    assert data["vacation/2026"]["data"][0]["abbr"] == "VL"
    assert data["vacation/2027"]["status"] == 404
    for verboden in (MEDEWERKER, FILIAAL, "Piet", "Achternaam", "geheim", "naar de dokter", "tok"):
        assert verboden not in tekst
    samenvattingen = [naam for naam in data if naam.startswith("periodsummary")]
    assert len(samenvattingen) >= 4
    weken = [naam for naam in data if naam.endswith("fromData")]
    assert len(weken) == 2 and data[weken[0]]["data"]["contractHours"] == 1920.0
    assert data[weken[0]]["data"]["contracts"][0]["workingHours"] == 1920.0
    assert "50054685" not in tekst and "profiel" in json.loads(tekst)


def test_export_haalt_alleen_op(monkeypatch):
    monkeypatch.setattr(opslag, "inloggegevens", lambda: ("voorbeeld", "geheim", "app"))
    nep = Nep()
    diagnose.maak_export(nep, opslag, date(2026, 12, 19))
    assert nep.gevraagd and all(isinstance(pad, str) for pad in nep.gevraagd)


def test_knop_levert_een_download(client, monkeypatch):
    monkeypatch.setattr(opslag, "inloggegevens", lambda: ("voorbeeld", "geheim", "app"))
    monkeypatch.setattr(main, "ManusClient", Nep)
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "MyManus-gegevens exporteren" in html.split("<summary>Geavanceerd</summary>")[1]
    antwoord = client.post("/instellingen/diagnose", data={"csrf_token": csrf_uit(html)}, headers=INGRESS)
    assert antwoord.status_code == 200
    assert "attachment" in antwoord.headers["Content-Disposition"]
    assert MEDEWERKER not in antwoord.get_data(as_text=True)


def test_zonder_inloggegevens_geen_download_maar_een_melding(client, monkeypatch):
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    antwoord = client.post("/instellingen/diagnose", data={"csrf_token": csrf_uit(html)}, headers=INGRESS, follow_redirects=True)
    assert "Vul eerst je MyManus-gebruikersnaam" in antwoord.get_data(as_text=True)


def test_verlofweken_kiest_recent_verlof_en_per_soort_de_laatste_twee():
    from datetime import date as d
    verloven = [
        {"van": d(2026, 11, 11), "soort": "Verlof opname"},
        {"van": d(2026, 9, 9), "soort": "Verlof opname"},
        {"van": d(2026, 7, 16), "soort": "Verlof opname"},
        {"van": d(2026, 6, 18), "soort": "Bijzonder verlof"},
        {"van": d(2026, 2, 6), "soort": "Verlof opname"},
        {"van": d(2027, 1, 16), "soort": "Verlof opname"},  # nog niet voorbij
    ]
    weken = diagnose.verlofweken(verloven, d(2026, 12, 19))
    assert (2026, 25) in weken and (2026, 46) in weken and (2027, 2) not in weken
    assert len(weken) == len(set(weken)) <= diagnose.MAX_VERLOFWEKEN
