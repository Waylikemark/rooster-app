"""De groep Synchroniseren: interval, venster, melding buiten het venster, inloggen."""
from __future__ import annotations

import json
import pathlib
from datetime import date

import main
import opslag
from conftest import INGRESS, csrf_uit


def _post(client, pad, **data):
    token = csrf_uit(client.get("/instellingen", headers=INGRESS).get_data(as_text=True))
    return client.post(pad, data={"csrf_token": token, **data}, headers=INGRESS, follow_redirects=True)


def test_standaard_is_vier_uur_twee_maanden_en_vijf_weken():
    assert opslag.sync_uren() == 4 and opslag.venster() == (2, 5)
    van, tot = opslag.bereik(date(2026, 10, 12))
    assert van == date(2026, 8, 1) and tot == date(2026, 11, 16)


def test_interval_komt_alleen_uit_de_app_en_de_addon_optie_telt_niet_meer_mee():
    pathlib.Path(opslag.DATA_DIR, "options.json").write_text(json.dumps({"sync_uren": 6}))
    assert opslag.sync_uren() == 4
    opslag.zet_synchronisatie(3, 2, 5)
    assert opslag.sync_uren() == 3
    opslag.wis_synchronisatie()
    assert opslag.sync_uren() == 4


def test_instellingen_toont_de_nieuwe_groep_en_legacy_heeft_het_blok_niet_meer(client):
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "<summary>Synchroniseren</summary>" in html
    assert "Nu synchroniseren" in html and "Elke zoveel uur" in html
    legacy = html.split("<summary>Legacy</summary>")[1]
    assert "Nu vernieuwen" not in legacy and "Laatst gezien" not in html
    assert "Cao-loonschaal" in legacy
    assert "Agenda's opnieuw vullen" not in html.split("<summary>Geavanceerd</summary>")[1].split("<summary>Legacy</summary>")[0]


def test_opslaan_wijzigt_interval_en_venster_en_herstellen_zet_terug(client):
    antwoord = _post(client, "/instellingen/synchronisatie", uren="8", maanden="6", weken="12")
    assert "Opgeslagen" in antwoord.get_data(as_text=True)
    assert opslag.sync_uren() == 8 and opslag.venster() == (6, 12)
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert 'value="6"' in html and "Standaard herstellen" in html.split("Automatisch ophalen")[1]
    _post(client, "/instellingen/synchronisatie", herstel="1")
    assert opslag.venster() == (2, 5) and opslag.sync_uren() == 4


def test_ongeldige_waarden_worden_geweigerd(client):
    for data in ({"uren": "0", "maanden": "2", "weken": "5"}, {"uren": "4", "maanden": "13", "weken": "5"},
                 {"uren": "4", "maanden": "2", "weken": "27"}, {"uren": "x", "maanden": "2", "weken": "5"}):
        _post(client, "/instellingen/synchronisatie", **data)
    assert opslag.venster() == (2, 5) and opslag.sync_uren() == 4


def test_grens_nul_maanden_terug_begint_op_de_eerste_van_deze_maand():
    opslag.zet_synchronisatie(4, 0, 1)
    van, tot = opslag.bereik(date(2026, 10, 12))
    assert van == date(2026, 10, 1) and tot == date(2026, 10, 19)


def _weken_opgehaald(nep) -> set[str]:
    return {pad.split("/schedule/")[1].split("/fromData")[0] for soort, pad in nep.aanroepen if soort == "GET" and pad.endswith("/fromData")}


def test_de_sync_haalt_precies_het_ingestelde_venster_op():
    from synchronisatie import synchroniseer
    from test_synchronisatie import Nep

    opslag.schrijf_geheim("TM1", "wachtwoord1")
    dag = date(2026, 10, 12)
    standaard = Nep()
    synchroniseer(standaard, opslag, dag, pauze=0)
    opslag.zet_synchronisatie(4, 0, 1)
    klein = Nep()
    synchroniseer(klein, opslag, dag, pauze=0)
    opslag.zet_synchronisatie(4, 6, 10)
    groot = Nep()
    synchroniseer(groot, opslag, dag, pauze=0)
    s, k, g = _weken_opgehaald(standaard), _weken_opgehaald(klein), _weken_opgehaald(groot)
    assert "2026/41" in s and "2026/41" in k  # de huidige week zit er altijd in
    assert len(k) < len(s) < len(g)
    assert k < s < g
    assert "2026/15" in g and "2026/15" not in s  # eind maart/begin april: zes maanden terug


def test_maand_buiten_het_venster_krijgt_een_melding_en_binnen_niet(client, monkeypatch):
    monkeypatch.setattr(main, "vandaag", lambda: date(2026, 10, 12))
    binnen = client.get("/maand?maand=2026-10", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" not in binnen
    ver_weg = client.get("/maand?maand=2025-01", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" in ver_weg and "t/m 16 november 2026" in ver_weg
    rooster = client.get("/?maand=2027-06", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" in rooster
    opslag.zet_synchronisatie(4, 12, 26)
    assert "buiten wat de app ophaalt" not in client.get("/maand?maand=2026-01", headers=INGRESS).get_data(as_text=True)


def test_diensten_buiten_een_kleiner_venster_blijven_bewaard(client, monkeypatch):
    from test_ha_agenda import _dienst

    monkeypatch.setattr(main, "vandaag", lambda: date(2026, 10, 12))
    opslag.bewaar_diensten([_dienst(date(2026, 6, 3))])
    opslag.zet_synchronisatie(4, 0, 1)
    assert len(opslag.alle_diensten()) == 1
    html = client.get("/maand?maand=2026-06", headers=INGRESS).get_data(as_text=True)
    assert "buiten wat de app ophaalt" in html and "wijzigingen in het rooster komen hier niet binnen" in html


def test_inlogformulier_alleen_voor_losse_versie_of_bron_app(client, monkeypatch):
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "Gegevens voor MyManus" not in html and "configuratie van de add-on" in html
    opslag.schrijf_geheim("tm1", "geheim123")
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "Gegevens voor MyManus" in html
    pathlib.Path(opslag.DATA_DIR, "options.json").write_text(json.dumps({"gebruikersnaam": "TM9", "wachtwoord": "x"}))
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "Gegevens voor MyManus" not in html and "TM9" not in html
