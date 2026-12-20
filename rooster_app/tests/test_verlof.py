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
    assert sept["uren"] == Decimal(89)
    okt = next(g for g in uit["groepen"] if g["naam"] == "Periode 10-2026")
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
    assert "Periode 09-2026" in html and "89,00 uur" in html
    assert "hele verlofjaar hetzelfde" in html


def _dag(datum, verlof=False, deel=False, minuten=()):
    return {
        "date": datum,
        "vacation": [{"hourCode": None, "isPartial": deel, "memo": None, "fromDate": datum, "startTime": 0, "endTime": 1440}] if verlof else [],
        "holiday": [], "illness": [],
        "entries": [{"hourCodeId": 1, "totalTime": m, "isPresence": True} for m in minuten],
    }


def test_rooster_geeft_de_uren_per_verlofdag():
    from synchronisatie import verlofdagen_uit_rooster
    from datums import datum_naar_excel
    nr = datum_naar_excel(date(2026, 11, 9))
    payload = {"schedule": [
        _dag(nr, minuten=(420,)),                       # gewone werkdag: geen verlof
        _dag(nr + 2, verlof=True, minuten=(480,)),
        _dag(nr + 3, verlof=True, minuten=(480,)),
        _dag(nr + 4, verlof=True, minuten=(75,)),
        _dag(nr + 5, verlof=True),                      # weekend zonder rooster: 0
        _dag(nr + 6, verlof=True, deel=True, minuten=(240,)),
    ]}
    uit = verlofdagen_uit_rooster(payload)
    assert uit == {"2026-11-11": 480, "2026-11-12": 480, "2026-11-13": 75, "2026-11-14": 0, "2026-11-15": None}
    assert sum(v for v in uit.values() if v) == 1035


def test_weken_nodig_slaat_lopende_en_toekomstige_weken_over():
    from verlof import weken_nodig
    verloven = [
        {"van": date(2026, 11, 11), "tot": date(2026, 11, 15)},
        {"van": date(2026, 12, 18), "tot": date(2026, 12, 23)},   # week 51 loopt nog, 52 is nog niet
    ]
    assert weken_nodig(verloven, date(2026, 1, 1), date(2026, 12, 21)) == [(2026, 51), (2026, 46)]
    assert weken_nodig(verloven, date(2026, 1, 1), date(2026, 12, 20)) == [(2026, 46)]


def test_verlofregel_krijgt_uren_en_dagen_uit_het_rooster():
    verloven = [
        {"van": date(2026, 11, 11), "tot": date(2026, 11, 15), "titel": "verlof", "soort": "Verlof opname", "aangevraagd": False, "uren_minuten": None},
        {"van": date(2026, 10, 3), "tot": date(2026, 10, 3), "titel": "v", "soort": "Verlof opname", "aangevraagd": False, "uren_minuten": None},
        {"van": date(2026, 12, 11), "tot": date(2026, 12, 11), "titel": "nieuw", "soort": "", "aangevraagd": False, "uren_minuten": None},
    ]
    data = {
        "dagen": {"2026-11-11": 480, "2026-11-12": 480, "2026-11-13": 75, "2026-11-14": 0, "2026-11-15": 0, "2026-10-03": 0},
        "klaar": ["2026-46", "2026-40"],
    }
    uit = weergave(saldo_uit(_antwoord()), verloven, date(2026, 12, 19), None, data)
    per_datum = {r["van"]: r for r in uit["eerder"]}
    nov = per_datum[date(2026, 11, 11)]
    assert nov["uren"] == Decimal("17.25") and [d["uren"] for d in nov["dagen"]] == [8, 8, Decimal("1.25")]
    assert per_datum[date(2026, 10, 3)]["uren"] == 0
    # De week van 11 december is niet opgehaald: geen getal in plaats van een verkeerd getal.
    assert uit["later"][0]["uren"] is None


def test_pagina_toont_uren_per_verlofregel_en_per_dag(client):
    opslag.bewaar_verlofsaldo(saldo_uit(_antwoord()))
    opslag.bewaar_verlofdagen(
        {"2026-11-11": 480, "2026-11-12": 480, "2026-11-13": 75}, ["2026-46"]
    )
    with opslag.verbinding() as conn:
        conn.execute(
            "INSERT INTO verlof (van, tot, code, omschrijving, uniek, gedeeltelijk, memo, soort, aangevraagd) "
            "VALUES ('2026-11-11', '2026-11-13', '01', 'verlof', 'v', 0, '', 'Verlof opname', 0)"
        )
        conn.execute(
            "INSERT INTO periodesamenvatting (periode_id, naam, van, tot, jaar, gerealiseerd_minuten, verlof_minuten) "
            "VALUES (494, 'Periode 11-2026', '2026-10-26', '2026-11-29', 2026, 11445, 1035)"
        )
    html = client.get("/verlof", headers=INGRESS).get_data(as_text=True)
    assert "17,25 uur" in html          # 8 + 8 + 1,25
    assert "<span class=\"dr\">1,25</span>" in html  # de dag zelf


def test_regel_over_twee_periodes_wordt_verdeeld_zodat_de_uren_optellen():
    verloven = [{"van": date(2026, 9, 24), "tot": date(2026, 9, 29), "titel": "v", "soort": "Verlof opname", "aangevraagd": False, "uren_minuten": None}]
    data = {"dagen": {"2026-09-24": 480, "2026-09-25": 480, "2026-09-28": 480, "2026-09-29": 480}, "klaar": ["2026-39", "2026-40"]}
    perioden = [
        _periode(492, "Periode 09-2026", date(2026, 8, 31), date(2026, 9, 27), 960),
        _periode(493, "Periode 10-2026", date(2026, 9, 28), date(2026, 10, 25), 960),
    ]
    uit = weergave(saldo_uit(_antwoord()), verloven, date(2026, 12, 19), perioden, data)
    sept = next(g for g in uit["groepen"] if g["naam"] == "Periode 09-2026")
    okt = next(g for g in uit["groepen"] if g["naam"] == "Periode 10-2026")
    assert sept["regels"][0]["uren"] == 16 and okt["regels"][0]["uren"] == 16
    assert sept["regels"][0]["tot"] == date(2026, 9, 27) and okt["regels"][0]["van"] == date(2026, 9, 28)
    assert sept["uren"] == sept["regels"][0]["uren"]


def test_verschil_tussen_regels_en_mymanus_wordt_gemeld_bijvoorbeeld_bijzonder_verlof():
    verloven = [{"van": date(2026, 6, 18), "tot": date(2026, 6, 18), "titel": "jubileum", "soort": "Bijzonder verlof", "aangevraagd": False, "uren_minuten": None}]
    data = {"dagen": {"2026-06-18": 570}, "klaar": ["2026-25"]}
    perioden = [_periode(489, "Periode 06-2026", date(2026, 5, 31), date(2026, 6, 27), 0)]
    uit = weergave(saldo_uit(_antwoord()), verloven, date(2026, 12, 19), perioden, data)
    groep = uit["groepen"][0]
    assert groep["uren"] == 0 and groep["regels"][0]["uren"] == Decimal("9.5")
    assert groep["verschil"] == Decimal("9.5")
