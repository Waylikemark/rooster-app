"""Verlof volledig uit MyManus: parser, opslag, scherm en Maand-kaart."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import main
import opslag
from conftest import INGRESS
from overzicht import bouw_maand
from synchronisatie import saldo_uit
from verlof import weergave


def _blok(start, verval, recht, gebruikt, corr, eind, naam=None):
    def veld(minuten):
        return {"hours": minuten, "days": round(minuten / 480, 1)}
    blok = {
        "start": veld(start), "cutOff": veld(verval), "holidayEntitlement": veld(recht),
        "used": veld(gebruikt), "corrections": veld(corr), "end": veld(eind),
    }
    if naam:
        blok["name"] = naam
    return blok


def _antwoord(**extra):
    """Gevormd naar het echte antwoord (zonder persoonsgegevens)."""
    antwoord = {
        "employeeId": "x", "registerId": "y", "employeeName": "Achternaam, Piet",
        "vacationYearStart": 46021, "vacationYearEnd": 46385, "calculatedTo": 46353,
        "inDays": False, "notCalculated": False,
        "currentSumBalance": _blok(11779.5, 0, 10380, 10785, 0, 11374.5),
        "endSumBalance": _blok(11779.5, 0, 11532, 10785, 0, 12526.5),
        "currentBalances": {
            "64": _blok(1140.5, 0, 6920, 10785, 0, -2724.5, "Vakantie normaal"),
            "2000": _blok(10639, 0, 3460, 0, 0, 14099, "Bovenwettelijke vakantie"),
        },
        "endBalances": {
            "64": _blok(1140.5, 0, 7688, 10785, 2084.5, 128, "Vakantie normaal"),
            "2000": _blok(10639, 0, 3844, 0, -2084.5, 12398.5, "Bovenwettelijke vakantie"),
        },
    }
    antwoord.update(extra)
    return antwoord


def test_parser_houdt_alles_wat_mymanus_geeft_en_geen_persoonsgegevens():
    saldo = saldo_uit(_antwoord())
    assert saldo["nu_minuten"] == 11374.5 and saldo["einde_minuten"] == 12526.5
    assert saldo["peildatum"] == "2026-11-29"
    assert saldo["jaar_van"] == "2026-01-01" and saldo["jaar_tot"] == "2026-12-31"
    assert saldo["in_dagen"] is False
    assert [r["naam"] for r in saldo["rekeningen"]] == ["Vakantie normaal", "Bovenwettelijke vakantie"]
    assert saldo["huidig"]["eind"]["dagen"] == 23.7
    tekst = str(saldo)
    for prive in ("Achternaam", "registerId", "employeeId"):
        assert prive not in tekst


def test_parser_kan_tegen_een_leeg_of_klein_antwoord():
    assert saldo_uit(None) is None
    klein = saldo_uit({"currentSumBalance": {"end": {"hours": 1800}}})
    assert klein["nu_minuten"] == 1800 and klein["einde_minuten"] is None
    assert klein["rekeningen"] == [] and klein["peildatum"] is None


def test_opslag_bewaart_en_wist_het_saldo():
    opslag.bewaar_verlofsaldo(saldo_uit(_antwoord()))
    assert opslag.lees_verlofsaldo()["peildatum"] == "2026-11-29"
    assert opslag.meta_get("verlofsaldo_opgehaald")
    opslag.wis_verlofsaldo()
    assert opslag.lees_verlofsaldo() is None


def test_weergave_laat_rekeningen_en_verlof_na_de_stand_los_zien():
    verloven = [
        {"van": date(2026, 11, 11), "tot": date(2026, 11, 13), "titel": "verlof", "soort": "Verlof opname", "aangevraagd": False, "uren_minuten": None},
        {"van": date(2026, 12, 20), "tot": date(2026, 12, 21), "titel": "ingepland", "soort": "", "aangevraagd": False, "uren_minuten": 960},
        {"van": date(2025, 11, 11), "tot": date(2025, 11, 11), "titel": "vorig jaar", "soort": "", "aangevraagd": False, "uren_minuten": None},
    ]
    uit = weergave(saldo_uit(_antwoord()), verloven, date(2026, 12, 19))
    assert [r["titel"] for r in uit["eerder"]] == ["verlof"]
    assert [r["titel"] for r in uit["later"]] == ["ingepland"]
    assert uit["later"][0]["uren"] == Decimal(16) and uit["eerder"][0]["uren"] is None
    assert len(uit["rekeningen"]) == 2
    saldo_rij = next(r for r in uit["rijen"] if r["sleutel"] == "eind")
    assert round(saldo_rij["nu"]["uren"], 2) == Decimal("189.58")


def test_weergave_zonder_saldo_is_none_en_eenheid_dagen_wordt_gevolgd():
    assert weergave(None, [], date(2026, 12, 19)) is None
    dagen = weergave(saldo_uit(_antwoord(inDays=True)), [], date(2026, 12, 19))
    assert dagen["in_dagen"] and dagen["eenheid"] == "dagen"


def test_een_rekening_alleen_wordt_niet_dubbel_getoond():
    antwoord = _antwoord(currentBalances={"64": _blok(0, 0, 100, 0, 0, 100, "Vakantie")}, endBalances={})
    assert weergave(saldo_uit(antwoord), [], date(2026, 12, 19))["rekeningen"] == []


def test_verlofpagina_met_en_zonder_saldo(client):
    leeg = client.get("/verlof", headers=INGRESS).get_data(as_text=True)
    assert "geen verlofsaldo van MyManus" in leeg
    opslag.bewaar_verlofsaldo(saldo_uit(_antwoord()))
    html = client.get("/verlof", headers=INGRESS).get_data(as_text=True)
    assert "189,58" in html and "Saldo per 29 november" in html
    assert "Bovenwettelijke vakantie" in html and "De app rekent hier niets zelf" in html
    assert "Achternaam" not in html and "verlofopbouw" not in html.lower()


def test_verlof_na_de_stand_krijgt_een_eigen_kaart_met_de_datum_in_de_titel(client):
    opslag.bewaar_verlofsaldo(saldo_uit(_antwoord()))
    with opslag.verbinding() as conn:
        conn.execute(
            "INSERT INTO verlof (van, tot, code, omschrijving, uniek, gedeeltelijk, memo, soort, aangevraagd) "
            "VALUES ('2026-12-28', '2026-12-29', '01', 'Kerst', 'k', 0, '', 'Verlof opname', 0)"
        )
    html = client.get("/verlof", headers=INGRESS).get_data(as_text=True)
    assert "<h2>Verlof na 29 november</h2>" in html
    assert 'in de kaart "Verlof na 29 november"' in html


def test_dagen_op_de_pagina(client):
    opslag.bewaar_verlofsaldo(saldo_uit(_antwoord(inDays=True)))
    html = client.get("/verlof", headers=INGRESS).get_data(as_text=True)
    assert "23,7" in html and "dagen" in html


def test_maandkaart_toont_het_saldo_met_datum():
    opslag.bewaar_verlofsaldo(saldo_uit(_antwoord()))
    scherm = bouw_maand(2026, 12, [], [], [], [], opslag.lees_verlofsaldo(), date(2026, 12, 19), 12 * 60)
    assert scherm["verlof_peil"] == date(2026, 11, 29) and scherm["verlof_eenheid"] == "uur"
    assert round(scherm["verlof_nu"], 2) == Decimal("189.58")
    opslag.bewaar_verlofsaldo(saldo_uit(_antwoord(inDays=True)))
    dagen = bouw_maand(2026, 12, [], [], [], [], opslag.lees_verlofsaldo(), date(2026, 12, 19), 12 * 60)
    assert dagen["verlof_eenheid"] == "dagen" and dagen["verlof_nu"] == Decimal("23.7")


def test_404_bij_de_sync_wist_het_oude_saldo(monkeypatch):
    from manus import ManusFout
    from synchronisatie import synchroniseer
    from test_synchronisatie import Nep
    monkeypatch.setattr(opslag, "inloggegevens", lambda: ("voorbeeld", "geheim", "app"))
    opslag.bewaar_verlofsaldo(saldo_uit(_antwoord()))

    class ZonderSaldo(Nep):
        def get_json(self, pad):
            if "vacation-status" in pad:
                raise ManusFout("nee", 404)
            return super().get_json(pad)

    synchroniseer(ZonderSaldo(), opslag, date(2026, 10, 10), pauze=0, weken=[(2026, 41)])
    assert opslag.lees_verlofsaldo() is None


def _periode(id_, naam, van, tot, minuten):
    return {"periode_id": id_, "naam": naam, "van": van, "tot": tot, "verlof_minuten": minuten}


def test_opgenomen_verlof_staat_per_periode_met_de_uren_van_mymanus():
    saldo = saldo_uit(_antwoord())
    verloven = [
        {"van": date(2026, 9, 9), "tot": date(2026, 9, 28), "titel": "Vakantie", "soort": "Verlof opname", "aangevraagd": False, "uren_minuten": None},
        {"van": date(2026, 6, 18), "tot": date(2026, 6, 18), "titel": "jubileum", "soort": "Bijzonder verlof", "aangevraagd": False, "uren_minuten": None},
        {"van": date(2026, 2, 1), "tot": date(2026, 2, 1), "titel": "los", "soort": "", "aangevraagd": False, "uren_minuten": None},
    ]
    perioden = [
        _periode(492, "Periode 09-2026", date(2026, 8, 30), date(2026, 9, 26), 5340),
        _periode(493, "Periode 10-2026", date(2026, 9, 27), date(2026, 10, 24), 0),
        _periode(489, "Periode 06-2026", date(2026, 5, 31), date(2026, 6, 27), 0),
        _periode(495, "Periode 12-2026", date(2026, 11, 30), date(2026, 12, 27), 0),  # loopt nog: telt niet mee
    ]
    uit = weergave(saldo, verloven, date(2026, 12, 19), perioden)
    namen = [g["naam"] for g in uit["groepen"]]
    assert namen == ["Periode 10-2026", "Periode 09-2026", "Periode 06-2026"]
    sept = next(g for g in uit["groepen"] if g["naam"] == "Periode 09-2026")
    assert sept["uren"] == Decimal(89) and sept["regels"][0]["loopt_door"] is True
    okt = next(g for g in uit["groepen"] if g["naam"] == "Periode 10-2026")
    assert okt["regels"][0]["begon_eerder"] is True
    assert [r["titel"] for r in uit["zonder_periode"]] == ["los"]


def test_gelijke_rijen_worden_een_keer_getoond():
    uit = weergave(saldo_uit(_antwoord()), [], date(2026, 12, 19))
    rij = {r["sleutel"]: r for r in uit["rijen"]}
    assert rij["start"]["gelijk"] and rij["gebruikt"]["gelijk"]
    assert not rij["recht"]["gelijk"] and not rij["eind"]["gelijk"]


def test_pagina_toont_uren_per_periode(client):
    opslag.bewaar_verlofsaldo(saldo_uit(_antwoord()))
    with opslag.verbinding() as conn:
        conn.execute(
            "INSERT INTO verlof (van, tot, code, omschrijving, uniek, gedeeltelijk, memo, soort, aangevraagd) "
            "VALUES ('2026-09-09', '2026-09-28', '01', 'Vakantie', 'v', 0, '', 'Verlof opname', 0)"
        )
        conn.execute(
            "INSERT INTO periodesamenvatting (periode_id, naam, van, tot, jaar, gerealiseerd_minuten, verlof_minuten) "
            "VALUES (492, 'Periode 09-2026', '2026-08-30', '2026-09-26', 2026, 8100, 5340)"
        )
    html = client.get("/verlof", headers=INGRESS).get_data(as_text=True)
    assert "Periode 09-2026" in html and "89,00 uur" in html and "loopt door in de volgende" in html
    assert "hele verlofjaar hetzelfde" in html
