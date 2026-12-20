"""De Home Assistant-agenda, tegen een nagebootste Home Assistant (REST en websocket)."""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import ha_agenda
import opslag
from agenda import uid_dienst
from conftest import INGRESS, csrf_uit
from ha_agenda import HaClient, HaFout, spiegel_naar_ha, verwijder_eigen_afspraken

VANDAAG = date(2026, 10, 12)
AMS = ZoneInfo("Europe/Amsterdam")


class NepHa:
    """Een Home Assistant met agenda's, een config flow voor Lokale agenda en een websocket."""

    def __init__(self, agendas=None, toegang=True):
        self.agendas = agendas if agendas is not None else {}  # entity -> {"naam", "functies", "events": {uid: dict}}
        self.toegang = toegang
        self.teller = 0
        self.flows = {}
        self.opdrachten = []

    # REST
    def opener(self, methode, url, headers, body, timeout):
        if not self.toegang:
            return 401, b""
        pad = urlparse(url).path.replace("/core/api", "", 1)
        if methode == "GET" and pad == "/states":
            return 200, json.dumps([
                {"entity_id": e, "attributes": {"friendly_name": a["naam"], "supported_features": a["functies"]}}
                for e, a in self.agendas.items()
            ] + [{"entity_id": "light.keuken", "attributes": {}}]).encode()
        if methode == "GET" and pad.startswith("/calendars/"):
            entity = pad.split("/calendars/", 1)[1]
            query = parse_qs(urlparse(url).query)
            begin = datetime.fromisoformat(query["start"][0])
            einde = datetime.fromisoformat(query["end"][0])
            uit = []
            for uid, e in self.agendas[entity]["events"].items():
                start = e["dtstart"]
                s = datetime.fromisoformat(start) if "T" in start else datetime.fromisoformat(start).replace(tzinfo=AMS)
                if begin <= s < einde:
                    d = lambda w: {"dateTime": w} if "T" in w else {"date": w}
                    uit.append({"uid": uid, "summary": e["summary"], "description": e.get("description", ""),
                                "start": d(e["dtstart"]), "end": d(e["dtend"])})
            return 200, json.dumps(uit).encode()
        if methode == "POST" and pad == "/config/config_entries/flow":
            self.teller += 1
            fid = f"flow{self.teller}"
            self.flows[fid] = True
            return 200, json.dumps({"type": "form", "flow_id": fid, "step_id": "user",
                                    "data_schema": [{"name": "calendar_name", "type": "string"}]}).encode()
        if methode == "POST" and pad.startswith("/config/config_entries/flow/"):
            invoer = json.loads(body)
            naam = invoer["calendar_name"]
            entity = "calendar." + re.sub(r"\W+", "_", naam.lower())
            self.agendas[entity] = {"naam": naam, "functies": 7, "events": {}}
            return 200, json.dumps({"type": "create_entry"}).encode()
        return 404, b""

    # Websocket
    def websocket(self, url, timeout):
        return _Ws(self)

    def uitvoeren(self, opdracht):
        self.opdrachten.append(opdracht)
        soort, entity = opdracht["type"], opdracht["entity_id"]
        events = self.agendas[entity]["events"]
        if soort == "calendar/event/create":
            self.teller += 1
            events[f"ha-{self.teller}"] = dict(opdracht["event"])
        elif soort == "calendar/event/update":
            events[opdracht["uid"]] = dict(opdracht["event"])
        elif soort == "calendar/event/delete":
            del events[opdracht["uid"]]
        return {"id": opdracht["id"], "type": "result", "success": True, "result": None}

    def eigen(self, entity):
        return {u: e for u, e in self.agendas[entity]["events"].items() if "[rooster-app:" in e.get("description", "")}


class _Ws:
    def __init__(self, ha):
        self.ha, self.wachtrij, self.open = ha, ['{"type": "auth_required"}'], True

    def recv(self):
        return self.wachtrij.pop(0)

    def send(self, tekst):
        bericht = json.loads(tekst)
        if bericht["type"] == "auth":
            self.wachtrij.append(json.dumps({"type": "auth_ok" if self.ha.toegang else "auth_invalid"}))
        else:
            self.wachtrij.append(json.dumps(self.ha.uitvoeren(bericht)))

    def close(self):
        self.open = False


def _client(ha):
    return HaClient(token="geheim", opener=ha.opener, websocket=ha.websocket)


def _dienst(dag=date(2026, 10, 14), **wijzigingen):
    basis = {
        "datum": dag, "start_minuten": 9 * 60, "eind_minuten": 18 * 60, "pauze_minuten": 45,
        "totaal_minuten": 495, "winkel": "Sittard", "winkel_code": "S1", "afdeling": "Verkoop",
        "afdeling_code": "07", "afdeling_id": 3, "pauzes": [], "uniek": uid_dienst(dag),
    }
    basis.update(wijzigingen)
    return basis


def _verlof():
    return {"van": date(2026, 10, 20), "tot": date(2026, 10, 21), "code": "V", "omschrijving": "Vakantie",
            "uniek": "verlof-2026-10-20-2026-10-21-v@rooster-app"}


def _agenda(naam="Werk", functies=7, events=None):
    return {"naam": naam, "functies": functies, "events": events or {}}


def test_nieuwe_agenda_krijgt_werk_plus_bedrijfsnaam():
    import pathlib
    pathlib.Path(opslag.DATA_DIR, "options.json").write_text(json.dumps({"tenant": "odido"}))
    assert opslag.ha_standaardnaam() == "Werk Odido"
    ha = NepHa()
    opslag.bewaar_diensten([_dienst()])
    verslag = spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert verslag["gedaan"] and verslag["aangemaakt"] == 1
    assert opslag.lees_ha()["entity"] == "calendar.werk_odido"
    assert ha.agendas["calendar.werk_odido"]["naam"] == "Werk Odido"
    (event,) = ha.agendas["calendar.werk_odido"]["events"].values()
    assert event["dtstart"] == "2026-10-14T09:00:00+02:00" and event["dtend"] == "2026-10-14T18:00:00+02:00"
    assert event["summary"] == "18:00 - Sittard"
    assert "Uurcode" not in event["description"] and event["description"].rstrip().endswith("]")


def test_zonder_bedrijfsnaam_is_de_naam_werk():
    assert opslag.ha_standaardnaam() == "Werk"


def test_een_bestaande_agenda_met_die_naam_wordt_gebruikt_en_niet_dubbel_gemaakt():
    ha = NepHa({"calendar.werk": _agenda("Werk")})
    opslag.bewaar_diensten([_dienst()])
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert list(ha.agendas) == ["calendar.werk"]
    assert len(ha.eigen("calendar.werk")) == 1


def test_tweede_ronde_doet_niets_en_een_wijziging_werkt_bij_en_verwijdert():
    ha = NepHa({"calendar.werk": _agenda("Werk")})
    opslag.bewaar_diensten([_dienst(), _dienst(date(2026, 10, 15))])
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    n = len(ha.opdrachten)
    verslag = spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert (verslag["aangemaakt"], verslag["bijgewerkt"], verslag["verwijderd"]) == (0, 0, 0)
    assert len(ha.opdrachten) == n
    opslag.zet_icloud_titel("Werken {filiaal}")
    verslag = spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert verslag["bijgewerkt"] == 2
    assert {e["summary"] for e in ha.eigen("calendar.werk").values()} == {"Werken Sittard"}
    opslag.bewaar_diensten([_dienst()])
    with opslag.verbinding() as conn:
        conn.execute("DELETE FROM diensten WHERE datum = '2026-10-15'")
    verslag = spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert verslag["verwijderd"] == 1 and len(ha.eigen("calendar.werk")) == 1


def test_eigen_afspraken_van_de_gebruiker_blijven_staan():
    eigen = {"x1": {"summary": "Tandarts", "description": "", "dtstart": "2026-10-14T10:00:00+02:00", "dtend": "2026-10-14T11:00:00+02:00"}}
    ha = NepHa({"calendar.werk": _agenda("Werk", events=eigen)})
    opslag.bewaar_diensten([_dienst()])
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    opslag.bewaar_diensten([])
    with opslag.verbinding() as conn:
        conn.execute("DELETE FROM diensten")
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert list(ha.agendas["calendar.werk"]["events"]) == ["x1"]


def test_verlof_gaat_alleen_mee_als_dat_aanstaat_en_is_een_hele_dag():
    ha = NepHa({"calendar.werk": _agenda("Werk")})
    opslag.vervang_verlof_van_jaren([2026], [_verlof()])
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert ha.eigen("calendar.werk") == {}
    opslag.meta_set("verlof_naar_agenda", "1")
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    (event,) = ha.eigen("calendar.werk").values()
    assert event["dtstart"] == "2026-10-20" and event["dtend"] == "2026-10-22"
    opslag.meta_set("verlof_naar_agenda", "0")
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert ha.eigen("calendar.werk") == {}


def test_uurcodefilter_geldt_ook_voor_de_ha_agenda():
    opslag.bewaar_diensten([_dienst(uurcode_id=7), _dienst(date(2026, 10, 15))])
    with opslag.verbinding() as conn:
        conn.execute("INSERT INTO uurcodes (id, code, naam, aanwezig) VALUES (7, 'PM', 'Opname min', 0)")
    ha = NepHa({"calendar.werk": _agenda("Werk")})
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert len(ha.eigen("calendar.werk")) == 1


def test_uit_stuurt_niets_en_zonder_addon_ook_niet(monkeypatch):
    ha = NepHa()
    opslag.schrijf_ha({"aan": False})
    assert spiegel_naar_ha(opslag, VANDAAG, client=_client(ha)) == {"gedaan": False}
    opslag.schrijf_ha({"aan": True})
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    assert spiegel_naar_ha(opslag, VANDAAG) == {"gedaan": False}


def test_geen_toegang_geeft_een_duidelijke_melding_en_geen_crash():
    ha = NepHa(toegang=False)
    verslag = spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert verslag["gedaan"] is False and "toestemming" in verslag["fout"]
    assert "toestemming" in opslag.lees_ha_status()["fout"]


def test_agenda_zonder_schrijfrechten_wordt_geweigerd():
    ha = NepHa({"calendar.feestdagen": _agenda("Feestdagen", functies=0)})
    opslag.schrijf_ha({"entity": "calendar.feestdagen"})
    verslag = spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert verslag["gedaan"] is False and "geen afspraken" in verslag["fout"]


def test_een_dubbele_eigen_afspraak_gaat_weg():
    ha = NepHa({"calendar.werk": _agenda("Werk")})
    opslag.bewaar_diensten([_dienst()])
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    (uid, event), = ha.eigen("calendar.werk").items()
    ha.agendas["calendar.werk"]["events"]["kopie"] = dict(event)
    verslag = spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert verslag["verwijderd"] == 1 and len(ha.eigen("calendar.werk")) == 1


def test_uitzetten_wist_alleen_eigen_afspraken():
    eigen = {"x1": {"summary": "Tandarts", "description": "", "dtstart": "2026-10-14T10:00:00+02:00", "dtend": "2026-10-14T11:00:00+02:00"}}
    ha = NepHa({"calendar.werk": _agenda("Werk", events=eigen)})
    opslag.bewaar_diensten([_dienst()])
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    resultaat = verwijder_eigen_afspraken(opslag, "calendar.werk", client=_client(ha))
    assert resultaat["verwijderd"] == 1 and not resultaat["fouten"]
    assert list(ha.agendas["calendar.werk"]["events"]) == ["x1"]


# --- Pagina's -----------------------------------------------------------------

def test_instellingen_toont_de_nieuwe_indeling_zonder_addon(client, monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    for kop in ("Rooster", "Agenda's", "iCloud", "Home Assistant-agenda", "Geavanceerd"):
        assert f"<summary>{kop}</summary>" in html
    assert "<summary>Legacy</summary>" not in html
    assert "werkt alleen in de add-on" in html
    assert "Verlof ook in de agenda's zetten" in html
    assert "iCloud-agenda zetten" not in html


def test_titel_en_verlof_opslaan_geldt_voor_beide_agendas(client, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "Home Assistant-agenda" in html and "Aanzetten" not in html  # standaard aan
    token = csrf_uit(html)
    antwoord = client.post("/instellingen/agendas/opslaan",
                           data={"csrf_token": token, "titel": "Werken {filiaal}", "verlof": "on"},
                           headers=INGRESS, follow_redirects=True)
    assert antwoord.status_code == 200
    assert opslag.icloud_titel() == "Werken {filiaal}" and opslag.verlof_naar_agenda() is True
    fout = client.post("/instellingen/agendas/opslaan", data={"csrf_token": token, "titel": "{bestaatniet}"},
                       headers=INGRESS, follow_redirects=True)
    assert "Onbekend veld" in fout.get_data(as_text=True)


def test_ontkoppelen_van_icloud_laat_titel_en_verlof_staan():
    opslag.zet_icloud_titel("Werken {filiaal}")
    opslag.meta_set("verlof_naar_agenda", "1")
    opslag.ontkoppel_icloud()
    assert opslag.icloud_titel() == "Werken {filiaal}" and opslag.verlof_naar_agenda() is True


def test_uitzetten_vraagt_eerst_om_bevestiging(client, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    html = client.get("/instellingen/agendas/ha/uitzetten", headers=INGRESS).get_data(as_text=True)
    assert "Home Assistant-agenda uitzetten?" in html and "Annuleren" in html
    assert opslag.lees_ha()["aan"] is True


# --- Taken op de achtergrond ------------------------------------------------------

def _wacht():
    import time

    import icloud_beheer

    for _ in range(200):
        stand = icloud_beheer.taak_stand()
        if stand is None or stand["status"] != "bezig":
            return stand
        time.sleep(0.05)
    raise AssertionError("taak klaar")


def _nep_in_app(monkeypatch, ha):
    import icloud_beheer

    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    monkeypatch.setattr(ha_agenda, "standaard_opener", ha.opener)
    monkeypatch.setattr(ha_agenda, "standaard_websocket", ha.websocket)
    icloud_beheer._taak = None


def _post(client, pad, **data):
    token = csrf_uit(client.get("/instellingen", headers=INGRESS).get_data(as_text=True))
    return client.post(pad, data={"csrf_token": token, **data}, headers=INGRESS, follow_redirects=True)


def test_agenda_hernoemen_past_de_naam_in_home_assistant_aan(client, monkeypatch):
    ha = NepHa({"calendar.werk": _agenda("Werk")})
    _nep_in_app(monkeypatch, ha)
    opslag.schrijf_ha({"entity": "calendar.werk", "agenda_naam": "Werk"})
    html = client.get("/instellingen/agendas/ha/naam", headers=INGRESS).get_data(as_text=True)
    assert 'value="Werk"' in html and "De afspraken blijven staan" in html
    _post(client, "/instellingen/agendas/ha/naam", naam="Mijn werk")
    assert ha.opdrachten[-1]["type"] == "config/entity_registry/update"
    assert ha.opdrachten[-1]["name"] == "Mijn werk" and ha.opdrachten[-1]["entity_id"] == "calendar.werk"
    assert opslag.lees_ha()["agenda_naam"] == "Mijn werk" and opslag.lees_ha()["entity"] == "calendar.werk"


def test_naam_kiezen_voor_de_agenda_er_is_wordt_gebruikt_bij_het_maken(client, monkeypatch):
    ha = NepHa()
    _nep_in_app(monkeypatch, ha)
    _post(client, "/instellingen/agendas/ha/naam", naam="Mijn werk")
    assert opslag.lees_ha()["naam"] == "Mijn werk" and ha.agendas == {}
    opslag.bewaar_diensten([_dienst()])
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert ha.agendas["calendar.mijn_werk"]["naam"] == "Mijn werk"


def test_lege_naam_wordt_geweigerd(client, monkeypatch):
    ha = NepHa({"calendar.werk": _agenda("Werk")})
    _nep_in_app(monkeypatch, ha)
    opslag.schrijf_ha({"entity": "calendar.werk"})
    html = _post(client, "/instellingen/agendas/ha/naam", naam="  ").get_data(as_text=True)
    assert "Geef de agenda een naam" in html and ha.opdrachten == []


def test_uitzetten_wist_afspraken_en_aanzetten_vult_ze_weer(client, monkeypatch):
    ha = NepHa({"calendar.werk": _agenda("Werk")})
    _nep_in_app(monkeypatch, ha)
    opslag.bewaar_diensten([_dienst()])
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    assert len(ha.eigen("calendar.werk")) == 1
    _post(client, "/instellingen/agendas/ha/uitzetten")
    assert _wacht()["status"] == "klaar"
    assert opslag.lees_ha()["aan"] is False and ha.eigen("calendar.werk") == {}
    import icloud_beheer
    icloud_beheer._taak = None
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "Aanzetten en agenda vullen" in html
    _post(client, "/instellingen/agendas/ha/aanzetten")
    assert _wacht()["status"] == "klaar"
    assert opslag.lees_ha()["aan"] is True and len(ha.eigen("calendar.werk")) == 1


def test_titel_wijzigen_werkt_de_ha_agenda_bij_via_de_taak(client, monkeypatch):
    ha = NepHa({"calendar.werk": _agenda("Werk")})
    _nep_in_app(monkeypatch, ha)
    opslag.bewaar_diensten([_dienst()])
    spiegel_naar_ha(opslag, VANDAAG, client=_client(ha))
    _post(client, "/instellingen/agendas/opslaan", titel="{begintijd}-{eindtijd} {filiaal}")
    assert _wacht()["status"] == "klaar"
    assert {e["summary"] for e in ha.eigen("calendar.werk").values()} == {"09:00-18:00 Sittard"}


def test_uitzetten_zonder_toegang_geeft_de_keuze_toch_uitzetten(client, monkeypatch):
    ha = NepHa({"calendar.werk": _agenda("Werk")})
    _nep_in_app(monkeypatch, ha)
    opslag.schrijf_ha({"entity": "calendar.werk"})
    ha.toegang = False
    _post(client, "/instellingen/agendas/ha/uitzetten")
    stand = _wacht()
    assert stand["status"] == "fout" and "ha_zonder_wissen" in stand["acties"]
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "Toch uitzetten zonder afspraken te wissen" in html
    _post(client, "/instellingen/icloud/taak/ha_zonder_wissen")
    assert opslag.lees_ha()["aan"] is False


def test_icloud_flow_heeft_drie_stappen_zonder_titel_en_verlof(client, monkeypatch):
    import icloud_beheer

    class Nep:
        def __init__(self, *a, **k):
            pass

        def agenda_lijst(self):
            return [{"url": "https://caldav.icloud.com/1/", "naam": "Gezin", "label": "Gezin"}]

    monkeypatch.setattr(icloud_beheer, "IcloudClient", Nep)
    _post(client, "/instellingen/icloud/inloggen", email="a@b.nl", wachtwoord="pw")
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "stap 1 van 3" in html
    _post(client, "/instellingen/icloud/stap", agenda="0", actie="volgende")
    html = _post(client, "/instellingen/icloud/stap", alarm_uren="3", actie="volgende").get_data(as_text=True)
    assert "stap 3 van 3" in html and "Titel" not in html.split("stap 3 van 3")[1].split("</section>")[0]
    assert opslag.alarm_uren() == 2  # pas bij opslaan bewaard


def test_eerste_keer_na_de_update_vult_de_agenda_zonder_myManus(monkeypatch):
    import main

    ha = NepHa({"calendar.werk": _agenda("Werk")})
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    monkeypatch.setattr(ha_agenda, "standaard_opener", ha.opener)
    monkeypatch.setattr(ha_agenda, "standaard_websocket", ha.websocket)
    monkeypatch.setattr(main, "nu", lambda: datetime(2026, 10, 12, 8, 0, tzinfo=AMS))
    opslag.bewaar_diensten([_dienst()])
    main._ha_eerste_keer()
    assert len(ha.eigen("calendar.werk")) == 1
    n = len(ha.opdrachten)
    main._ha_eerste_keer()  # tweede keer: al gedaan
    assert len(ha.opdrachten) == n


def test_laatste_keer_staat_als_geleden_en_niet_als_iso(client, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    opslag.zet_ha_status(verslag="Klaar", laatste="2026-12-19T13:04:29+01:00")
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "T13:04:29" not in html and "geleden" in html
    assert "Laatste keer: nog niet" not in html.split("Home Assistant-agenda</summary>")[1]
