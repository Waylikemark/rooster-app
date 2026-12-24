"""Wekkerregels: matchen, de regel in de notitie en het formulier."""
from __future__ import annotations

from datetime import date

import pytest

import opslag
import wekker
from agenda import omschrijving_dienst
from conftest import INGRESS, csrf_uit

CODES = {1: ("99", "Gewerkt"), 2: ("77", "Teamoverleg")}
REGELS = [
    {"filiaal": "Sittard", "uurcode": "99", "begin": 9 * 60 + 45, "wekker": 8 * 60 + 10},
    {"filiaal": "3137", "uurcode": "99", "begin": 9 * 60 + 45, "wekker": 8 * 60 + 45},
]


def _dienst(dag=date(2026, 12, 28), winkel="Sittard", code="3176", uurcode=1, start=9 * 60 + 45):
    return {
        "datum": dag, "winkel": winkel, "winkel_code": code, "uurcode_id": uurcode,
        "start_minuten": start, "eind_minuten": start + 480, "uniek": f"d-{dag}-{start}-{winkel}",
    }


def test_sittard_en_roermond_krijgen_hun_eigen_wekker():
    assert wekker.wekkertijd(_dienst(), CODES, REGELS) == 8 * 60 + 10
    roermond = _dienst(winkel="Roermond", code="3137")
    assert wekker.wekkertijd(roermond, CODES, REGELS) == 8 * 60 + 45


def test_een_andere_uurcode_begintijd_of_filiaal_is_onbekend():
    assert wekker.wekkertijd(_dienst(uurcode=2), CODES, REGELS) is None
    assert wekker.wekkertijd(_dienst(start=10 * 60), CODES, REGELS) is None
    assert wekker.wekkertijd(_dienst(winkel="Eindhoven", code="9999"), CODES, REGELS) is None
    assert wekker.wekkertijd(_dienst(uurcode=None), CODES, REGELS) is None


def test_hoofdletters_en_extra_spaties_maken_niet_uit():
    regels = [{"filiaal": " sittard ", "uurcode": "99", "begin": 585, "wekker": 490}]
    assert wekker.wekkertijd(_dienst(winkel="SITTARD"), CODES, regels) == 490


def test_zonder_regels_verandert_er_niets():
    diensten = [_dienst()]
    assert wekker.met_wekkers(diensten, CODES, []) == diensten
    assert "Wekker" not in omschrijving_dienst(diensten[0])


def test_de_notitie_krijgt_de_wekkerregel_of_onbekend():
    uit = wekker.met_wekkers([_dienst(), _dienst(dag=date(2026, 12, 29), start=11 * 60)], CODES, REGELS)
    assert "Wekker: 08:10" in omschrijving_dienst(uit[0])
    assert "Wekker: onbekend" in omschrijving_dienst(uit[1])


def test_alleen_de_vroegste_dienst_van_de_dag_krijgt_een_wekker():
    laat = _dienst(start=13 * 60)
    vroeg = _dienst()
    uit = wekker.met_wekkers([laat, vroeg], CODES, REGELS)
    assert "wekker" not in uit[0]
    assert uit[1]["wekker"] == "08:10"


def test_een_dag_met_verlof_krijgt_geen_wekker():
    dag = date(2026, 12, 28)
    uit = wekker.met_wekkers([_dienst(dag=dag)], CODES, REGELS, {dag})
    assert "wekker" not in uit[0]


@pytest.mark.parametrize("rijen,deel", [
    ((["Sittard"], ["99"], ["09:45"], [""]), "half ingevuld"),
    ((["Sittard"], ["99"], ["negen uur"], ["08:10"]), "uu:mm"),
    ((["Sittard"], ["99"], ["09:45"], ["09:45"]), "vóór het begin"),
    ((["Sittard", "sittard"], ["99", "99"], ["09:45", "9:45"], ["08:10", "08:00"]), "staat er al"),
])
def test_het_formulier_weigert_foute_regels(rijen, deel):
    regels, fout = wekker.regels_uit_formulier(*rijen)
    assert regels == []
    assert deel in fout


def test_het_formulier_laat_lege_rijen_en_verwijderde_rijen_weg():
    regels, fout = wekker.regels_uit_formulier(
        ["Sittard", "Roermond", ""], ["99", "99", ""], ["09:45", "09:45", ""], ["8:10", "08:45", ""], weg=["1"],
    )
    assert fout == ""
    assert regels == [{"filiaal": "Sittard", "uurcode": "99", "begin": 585, "wekker": 490}]


def test_regels_bewaren_en_op_de_instellingenpagina_zien(client):
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    token = csrf_uit(html)
    antwoord = client.post(
        "/instellingen/wekkers",
        data={"csrf_token": token, "filiaal": ["Sittard", ""], "uurcode": ["99", ""],
              "begin": ["9:45", ""], "wekker": ["08:10", ""]},
        headers=INGRESS, follow_redirects=True,
    )
    assert "Wekkerregels opgeslagen" in antwoord.get_data(as_text=True)
    assert opslag.lees_wekkerregels() == [{"filiaal": "Sittard", "uurcode": "99", "begin": 585, "wekker": 490}]
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert 'value="Sittard"' in html and 'value="08:10"' in html


def test_een_foute_regel_wordt_niet_bewaard(client):
    token = csrf_uit(client.get("/instellingen", headers=INGRESS).get_data(as_text=True))
    client.post(
        "/instellingen/wekkers",
        data={"csrf_token": token, "filiaal": ["Sittard"], "uurcode": ["99"], "begin": ["09:45"], "wekker": ["10:00"]},
        headers=INGRESS,
    )
    assert opslag.lees_wekkerregels() == []


def test_de_agenda_krijgt_de_wekkerregel(client):
    import icloud

    opslag.zet_uurcodes([{"id": 1, "code": "99", "naam": "Gewerkt", "aanwezig": True}])
    opslag.bewaar_diensten([dict(
        _dienst(dag=date(2026, 12, 28)), pauze_minuten=30, totaal_minuten=450, afdeling="", afdeling_code="",
        afdeling_id=0, pauzes=[], uurcode_id=1,
    )])
    opslag.schrijf_wekkerregels(REGELS)
    gewenst = icloud._gewenste_afspraken(opslag, "kenmerk", "https://agenda.test/a/", date(2026, 12, 1), date(2026, 12, 31))
    notities = [a["kern"]["omschrijving"] for a in gewenst.values()]
    assert any("Wekker: 08:10" in n for n in notities)
    opslag.schrijf_wekkerregels([])
    gewenst = icloud._gewenste_afspraken(opslag, "kenmerk", "https://agenda.test/a/", date(2026, 12, 1), date(2026, 12, 31))
    assert not any("Wekker" in a["kern"]["omschrijving"] for a in gewenst.values())
