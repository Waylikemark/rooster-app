"""Het plus/min-saldo uit MyManus: scherm, instellingen en randgevallen."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import opslag
from conftest import INGRESS
from plusmin import kies_plusmin, saldo_namen, weergave

PM = "REPORT_PERIOD.BALANCE_PLUS_MINUS"


def _rij(pid, naam, van, tot, begin, eind, gewonnen, afgesloten=True, weken=(), extra_saldi=()):
    saldi = [
        {"naam": "COMPENSATION", "begin_minuten": -15.0, "eind_minuten": -15.0},
        {"naam": "VACATION", "begin_minuten": 1.0, "eind_minuten": 2.0},
        {"naam": PM, "begin_minuten": begin, "eind_minuten": eind},
        *extra_saldi,
    ]
    return {
        "periode_id": pid, "naam": naam, "van": van, "tot": tot, "jaar": van.year,
        "gerealiseerd_minuten": 8000, "compensatie_minuten": 0, "plusmin_minuten": gewonnen,
        "verlof_minuten": 0, "afgesloten": afgesloten, "saldi": saldi,
        "weken": [{"week": w, "gerealiseerd_minuten": m, "compensatie_minuten": 0} for w, m in weken],
        "manus_begin_minuten": begin, "manus_eind_minuten": eind,
    }


def _jaar():
    """Naar het echte verloop: een uitbetaling in juni, de lopende periode december."""
    return [
        _rij(489, "Periode 05-2026", date(2026, 5, 4), date(2026, 5, 31), 9453.0, 10470.0, 1017.0),
        _rij(490, "Periode 06-2026", date(2026, 6, 1), date(2026, 6, 28), 10470.0, 7635.0, 165.0),
        _rij(494, "Periode 11-2026", date(2026, 10, 26), date(2026, 11, 29), 7365.0, 7965.0, 600.0),
        _rij(495, "Periode 12-2026", date(2026, 11, 30), date(2026, 12, 27), 7965.0, 8003.0, 38.0,
             afgesloten=False, weken=[(49, 2370), (50, 2220), (51, 2250), (52, 878), (53, 0)]),
    ]


def test_stand_verwachting_en_wat_er_buiten_de_plusmin_om_gebeurde():
    uit = weergave(_jaar(), date(2026, 12, 20))
    assert uit["stand"]["naam"] == "Periode 11-2026" and uit["stand"]["eind"] == Decimal("7965") / 60
    assert uit["verwacht"]["naam"] == "Periode 12-2026"
    assert uit["verwacht"]["eind"] == Decimal("8003") / 60
    assert abs(uit["verwacht"]["verschil"] - Decimal("38") / 60) < Decimal("0.0001")
    assert uit["verwacht"]["rooster_tot_week"] == 52
    juni = next(p for p in uit["geschiedenis"] if p["naam"] == "Periode 06-2026")
    assert juni["overig"] == Decimal(-3000) / 60 and juni["overig_label"] == "Opgenomen of uitbetaald"
    mei = next(p for p in uit["geschiedenis"] if p["naam"] == "Periode 05-2026")
    assert mei["overig"] is None
    assert [p["naam"] for p in uit["geschiedenis"]][0] == "Periode 11-2026"   # nieuwste eerst
    assert all(p["afgesloten"] for p in uit["geschiedenis"])


def test_positief_verschil_heet_correctie():
    rij = _rij(1, "Periode 01-2026", date(2026, 1, 1), date(2026, 1, 25), 100.0, 400.0, 100.0)
    uit = weergave([rij], date(2026, 2, 1))
    assert uit["geschiedenis"][0]["overig_label"] == "Correctie"


def test_zonder_plusmin_saldo_geen_scherm():
    rij = _rij(1, "x", date(2026, 1, 1), date(2026, 1, 25), 0.0, 0.0, 0.0)
    rij["saldi"] = [{"naam": "VACATION", "begin_minuten": 1.0, "eind_minuten": 2.0}]
    rij["manus_begin_minuten"] = rij["manus_eind_minuten"] = None
    assert weergave([rij], date(2026, 2, 1)) is None


def test_saldo_dat_opnieuw_op_nul_begint_wordt_gevolgd_zonder_instelling():
    december = _rij(1, "Periode 12-2026", date(2026, 11, 30), date(2026, 12, 27), 5000.0, 5400.0, 400.0)
    januari = _rij(2, "Periode 01-2027", date(2026, 12, 28), date(2027, 1, 31), 0.0, 120.0, 120.0)
    uit = weergave([december, januari], date(2027, 2, 5))
    assert uit["stand"]["begin"] == 0 and uit["stand"]["eind"] == Decimal(2)
    assert uit["geschiedenis"][0]["overig"] is None          # geen "opname" om het op nul zetten niet te verklaren
    assert uit["geschiedenis"][1]["eind"] == Decimal(5400) / 60


def test_andere_naam_bij_een_andere_werkgever_en_eigen_keuze():
    assert kies_plusmin(["COMPENSATION", PM]) == PM
    assert kies_plusmin(["Tijd voor tijd", "COMPENSATION"]) == "Tijd voor tijd"
    assert kies_plusmin(["Overuren", "COMPENSATION"]) == "Overuren"
    assert kies_plusmin(["SALDO_X", "COMPENSATION"]) is None
    assert kies_plusmin(["SALDO_X", "COMPENSATION"], gekozen="SALDO_X") == "SALDO_X"
    assert kies_plusmin(["EEN_ANDER_SALDO"]) == "EEN_ANDER_SALDO"
    assert saldo_namen(_jaar()) == ["COMPENSATION", PM]       # verlof hoort bij het tabblad Verlof


def test_andere_saldi_alleen_als_je_ze_aanzet():
    zonder = weergave(_jaar(), date(2026, 12, 20))
    assert zonder["andere"] == []
    met = weergave(_jaar(), date(2026, 12, 20), extra=["COMPENSATION"])
    assert met["andere"][0]["label"] == "Compensatie" and met["andere"][0]["uren"] == Decimal(-15) / 60


def test_rij_van_voor_de_nieuwe_versie_werkt_met_de_losse_kolommen():
    rij = _rij(1, "Periode 01-2026", date(2026, 1, 1), date(2026, 1, 25), 100.0, 400.0, 300.0)
    rij["saldi"] = []
    rij["afgesloten"] = None
    uit = weergave([rij], date(2026, 2, 1))
    assert uit["stand"]["eind"] == Decimal(400) / 60


def test_pagina_en_instelling(client):
    for rij in _jaar():
        opslag.bewaar_samenvatting(rij)
    html = client.get("/plusmin", headers=INGRESS).get_data(as_text=True)
    assert "Saldo per 29 november" in html and "+132:45" in html
    assert "Verwacht per 27 december" in html and "+133:23" in html
    assert "volgens je rooster tot en met week 52" in html
    assert "opgenomen of uitbetaald −50:00" in html
    assert client.get("/saldo", headers=INGRESS).status_code == 301
    # instelling: compensatie erbij
    opslag.meta_set("extra_saldi", '["COMPENSATION"]')
    html = client.get("/plusmin", headers=INGRESS).get_data(as_text=True)
    assert "Compensatie" in html and "−0:15 uur" in html
    instellingen = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "Plus/min-saldo" in instellingen and "REPORT_PERIOD.BALANCE_PLUS_MINUS" in instellingen


def test_pagina_zonder_gegevens_legt_uit_wat_er_aan_de_hand_is(client):
    html = client.get("/plusmin", headers=INGRESS).get_data(as_text=True)
    assert "geeft voor jou geen plus/min-saldo" in html


def test_komende_periodes_zonder_vlag_staan_niet_bij_de_afgesloten_periodes():
    """MyManus noemt de periodes van 2027 óók 'Periode 01-2026' t/m 'Periode 12-2026'."""
    rijen = _jaar()
    for rij in rijen:
        rij["afgesloten"] = None                      # bewaard door een versie van vóór de vlag
    toekomst = []
    for nummer in range(13):
        rij = _rij(600 + nummer, f"Periode {nummer + 1:02d}-2026", date(2027, 1, 1), date(2027, 1, 31), 6795.0, 6795.0, 0.0)
        rij["afgesloten"] = None
        toekomst.append(rij)
    uit = weergave(rijen + toekomst, date(2026, 12, 20))
    namen = [(p["naam"], p["tot"].year) for p in uit["geschiedenis"]]
    assert all(jaar == 2026 for _naam, jaar in namen) and len(namen) == 3
    assert uit["verwacht"]["naam"] == "Periode 12-2026" and uit["verwacht"]["tot"].year == 2026


def test_opstart_zet_een_periode_zonder_vlag_die_nog_loopt_op_verwachting(client):
    opslag.bewaar_samenvatting({"periode_id": 1, "naam": "oud", "van": date(2020, 1, 1), "tot": date(2020, 1, 31), "jaar": 2020})
    opslag.bewaar_samenvatting({"periode_id": 2, "naam": "komend", "van": date(2999, 1, 1), "tot": date(2999, 1, 31), "jaar": 2999})
    with opslag.verbinding() as conn:
        conn.execute("UPDATE periodesamenvatting SET afgesloten = NULL")
    opslag.init_db()
    vlaggen = {s["periode_id"]: s["afgesloten"] for s in opslag.alle_samenvattingen()}
    assert vlaggen == {1: None, 2: False}
