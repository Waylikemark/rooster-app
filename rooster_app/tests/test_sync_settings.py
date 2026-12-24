"""De groep Synchroniseren: interval, venster, melding buiten het venster, inloggen."""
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


def test_standaard_is_vier_uur_twee_maanden_en_vijf_weken():
    assert storage.sync_hours() == 4 and storage.window() == (2, 5)
    first_day, last_day = storage.sync_range(date(2026, 10, 12))
    assert first_day == date(2026, 8, 1) and last_day == date(2026, 11, 16)


def test_interval_komt_alleen_uit_de_app_en_de_addon_optie_telt_niet_meer_mee():
    pathlib.Path(storage.DATA_DIR, "options.json").write_text(json.dumps({"sync_hours": 6}))
    assert storage.sync_hours() == 4
    storage.put_sync(3, 2, 5)
    assert storage.sync_hours() == 3
    storage.clear_sync()
    assert storage.sync_hours() == 4


def test_instellingen_toont_de_nieuwe_groep_en_er_is_geen_legacy_meer(client):
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "<summary>Synchroniseren</summary>" in html
    assert "Nu synchroniseren" in html and "Elke zoveel uur" in html
    assert "<summary>Legacy</summary>" not in html
    assert "Nu vernieuwen" not in html and "Laatst gezien" not in html
    assert "Cao-loonschaal" not in html and "Contractperiode" not in html
    assert "Agenda's opnieuw vullen" not in html.split("<summary>Geavanceerd</summary>")[1]


def test_opslaan_wijzigt_interval_en_venster_en_herstellen_zet_terug(client):
    answer = _post(client, "/settings/sync", hours="8", months="6", weeks="12")
    assert "Opgeslagen" in answer.get_data(as_text=True)
    assert storage.sync_hours() == 8 and storage.window() == (6, 12)
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert 'value="6"' in html and "Standaard herstellen" in html.split("Automatisch ophalen")[1]
    _post(client, "/settings/sync", reset="1")
    assert storage.window() == (2, 5) and storage.sync_hours() == 4


def test_ongeldige_waarden_worden_geweigerd(client):
    for data in ({"hours": "0", "months": "2", "weeks": "5"}, {"hours": "4", "months": "13", "weeks": "5"},
                 {"hours": "4", "months": "2", "weeks": "27"}, {"hours": "x", "months": "2", "weeks": "5"}):
        _post(client, "/settings/sync", **data)
    assert storage.window() == (2, 5) and storage.sync_hours() == 4


def test_grens_nul_maanden_terug_begint_op_de_eerste_van_deze_maand():
    storage.put_sync(4, 0, 1)
    first_day, last_day = storage.sync_range(date(2026, 10, 12))
    assert first_day == date(2026, 10, 1) and last_day == date(2026, 10, 19)


def _weeks_fetched(fake) -> set[str]:
    return {path.split("/schedule/")[1].split("/fromData")[0] for kind, path in fake.calls if kind == "GET" and path.endswith("/fromData")}


def test_de_sync_haalt_precies_het_ingestelde_venster_op():
    from sync import synchronize
    from test_sync import Fake

    storage.write_secret("TM1", "wachtwoord1")
    day = date(2026, 10, 12)
    default = Fake()
    synchronize(default, storage, day, break_=0)
    storage.put_sync(4, 0, 1)
    small = Fake()
    synchronize(small, storage, day, break_=0)
    storage.put_sync(4, 6, 10)
    large = Fake()
    synchronize(large, storage, day, break_=0)
    s, k, g = _weeks_fetched(default), _weeks_fetched(small), _weeks_fetched(large)
    assert "2026/41" in s and "2026/41" in k  # de huidige week zit er altijd in
    assert len(k) < len(s) < len(g)
    assert k < s < g
    assert "2026/15" in g and "2026/15" not in s  # eind maart/begin april: zes maanden terug


def test_maand_buiten_het_venster_krijgt_een_melding_en_binnen_niet(client, monkeypatch):
    monkeypatch.setattr(main, "today", lambda: date(2026, 10, 12))
    inside = client.get("/?month=2026-10", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" not in inside
    far_away = client.get("/?month=2025-01", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" in far_away and "t/m 16 november 2026" in far_away
    schedule = client.get("/?month=2027-06", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" in schedule
    storage.put_sync(4, 12, 26)
    assert "buiten wat de app ophaalt" not in client.get("/?month=2026-01", headers=INGRESS).get_data(as_text=True)


def test_diensten_buiten_een_kleiner_venster_blijven_bewaard(client, monkeypatch):
    from test_ha_calendar import _shift

    monkeypatch.setattr(main, "today", lambda: date(2026, 10, 12))
    storage.save_shifts([_shift(date(2026, 6, 3))])
    storage.put_sync(4, 0, 1)
    assert len(storage.all_shifts()) == 1
    html = client.get("/?month=2026-06", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" in html and "wijzigingen in het rooster komen hier niet binnen" in html


def test_inlogformulier_alleen_voor_losse_versie_of_bron_app(client, monkeypatch):
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Gegevens voor MyManus" not in html and "configuratie van de add-on" in html
    storage.write_secret("tm1", "geheim123")
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Gegevens voor MyManus" in html
    pathlib.Path(storage.DATA_DIR, "options.json").write_text(json.dumps({"gebruikersnaam": "TM9", "wachtwoord": "x"}))
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Gegevens voor MyManus" not in html and "TM9" not in html
