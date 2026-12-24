"""Verlof volledig uit MyManus: parser, opslag, scherm en Maand-kaart."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import main
import storage
from conftest import INGRESS
from sync import balance_from
from leave import view


def _block(start, expiry, entitlement, used, corr, end, name=None):
    def field(minutes):
        return {"hours": minutes, "days": round(minutes / 480, 1)}
    block = {
        "start": field(start), "cutOff": field(expiry), "holidayEntitlement": field(entitlement),
        "used": field(used), "corrections": field(corr), "end": field(end),
    }
    if name:
        block["name"] = name
    return block


def _answer(**extra):
    """Gevormd naar het echte antwoord (zonder persoonsgegevens)."""
    answer = {
        "employeeId": "x", "registerId": "y", "employeeName": "Achternaam, Piet",
        "vacationYearStart": 46021, "vacationYearEnd": 46385, "calculatedTo": 46353,
        "inDays": False, "notCalculated": False,
        "currentSumBalance": _block(11779.5, 0, 10380, 10785, 0, 11374.5),
        "endSumBalance": _block(11779.5, 0, 11532, 10785, 0, 12526.5),
        "currentBalances": {
            "64": _block(1140.5, 0, 6920, 10785, 0, -2724.5, "Vakantie normaal"),
            "2000": _block(10639, 0, 3460, 0, 0, 14099, "Bovenwettelijke vakantie"),
        },
        "endBalances": {
            "64": _block(1140.5, 0, 7688, 10785, 2084.5, 128, "Vakantie normaal"),
            "2000": _block(10639, 0, 3844, 0, -2084.5, 12398.5, "Bovenwettelijke vakantie"),
        },
    }
    answer.update(extra)
    return answer


def test_parser_houdt_alles_wat_mymanus_geeft_en_geen_persoonsgegevens():
    balance = balance_from(_answer())
    assert balance["now_minutes"] == 11374.5 and balance["finish_minutes"] == 12526.5
    assert balance["reference_date"] == "2026-11-29"
    assert balance["year_start"] == "2026-01-01" and balance["year_end"] == "2026-12-31"
    assert balance["in_days"] is False
    assert [r["name"] for r in balance["accounts"]] == ["Vakantie normaal", "Bovenwettelijke vakantie"]
    assert balance["current"]["end"]["days"] == 23.7
    text = str(balance)
    for private in ("Achternaam", "registerId", "employeeId"):
        assert private not in text


def test_parser_kan_tegen_een_leeg_of_klein_antwoord():
    assert balance_from(None) is None
    small = balance_from({"currentSumBalance": {"end": {"hours": 1800}}})
    assert small["now_minutes"] == 1800 and small["finish_minutes"] is None
    assert small["accounts"] == [] and small["reference_date"] is None


def test_opslag_bewaart_en_wist_het_saldo():
    storage.save_leave_balance(balance_from(_answer()))
    assert storage.read_leave_balance()["reference_date"] == "2026-11-29"
    assert storage.meta_get("leave_balance_fetched")
    storage.clear_leave_balance()
    assert storage.read_leave_balance() is None


def test_weergave_laat_rekeningen_en_verlof_na_de_stand_los_zien():
    leaves = [
        {"first_day": date(2026, 11, 11), "last_day": date(2026, 11, 13), "title": "leave", "kind": "Verlof opname", "requested": False, "duration_minutes": None},
        {"first_day": date(2026, 12, 20), "last_day": date(2026, 12, 21), "title": "planned", "kind": "", "requested": False, "duration_minutes": 960},
        {"first_day": date(2025, 11, 11), "last_day": date(2025, 11, 11), "title": "vorig jaar", "kind": "", "requested": False, "duration_minutes": None},
    ]
    out = view(balance_from(_answer()), leaves, date(2026, 12, 19))
    assert [r["title"] for r in out["earlier"]] == ["leave"]
    assert [r["title"] for r in out["later"]] == ["planned"]
    assert out["later"][0]["hours"] == Decimal(16) and out["earlier"][0]["hours"] is None
    assert len(out["accounts"]) == 2
    balance_row = next(r for r in out["rows"] if r["key"] == "end")
    assert round(balance_row["now"]["hours"], 2) == Decimal("189.58")


def test_weergave_zonder_saldo_is_none_en_eenheid_dagen_wordt_gevolgd():
    assert view(None, [], date(2026, 12, 19)) is None
    days = view(balance_from(_answer(inDays=True)), [], date(2026, 12, 19))
    assert days["in_days"] and days["unit"] == "days"


def test_een_rekening_alleen_wordt_niet_dubbel_getoond():
    answer = _answer(currentBalances={"64": _block(0, 0, 100, 0, 0, 100, "Vakantie")}, endBalances={})
    assert view(balance_from(answer), [], date(2026, 12, 19))["accounts"] == []


def test_verlofpagina_met_en_zonder_saldo(client):
    empty = client.get("/leave", headers=INGRESS).get_data(as_text=True)
    assert "geen verlofsaldo van MyManus" in empty
    storage.save_leave_balance(balance_from(_answer()))
    html = client.get("/leave", headers=INGRESS).get_data(as_text=True)
    assert "189:35" in html and "Saldo per 29 november" in html
    assert "Bovenwettelijke vakantie" in html and "De app rekent hier niets zelf" in html
    assert "Achternaam" not in html and "verlofopbouw" not in html.lower()


def test_verlof_na_de_stand_krijgt_een_eigen_kaart_met_de_datum_in_de_titel(client):
    storage.save_leave_balance(balance_from(_answer()))
    with storage.connection() as conn:
        conn.execute(
            "INSERT INTO leave (first_day, last_day, code, description, unique_key, partial, memo, kind, requested) "
            "VALUES ('2026-12-28', '2026-12-29', '01', 'Kerst', 'k', 0, '', 'Verlof opname', 0)"
        )
    html = client.get("/leave", headers=INGRESS).get_data(as_text=True)
    assert "<h2>Verlof na 29 november</h2>" in html
    assert 'in de kaart "Verlof na 29 november"' in html


def test_dagen_op_de_pagina(client):
    storage.save_leave_balance(balance_from(_answer(inDays=True)))
    html = client.get("/leave", headers=INGRESS).get_data(as_text=True)
    assert "23,7" in html and "dagen" in html


def test_404_bij_de_sync_wist_het_oude_saldo(monkeypatch):
    from manus import ManusError
    from sync import synchronize
    from test_sync import Fake
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    storage.save_leave_balance(balance_from(_answer()))

    class WithoutBalance(Fake):
        def get_json(self, path):
            if "vacation-status" in path:
                raise ManusError("no", 404)
            return super().get_json(path)

    synchronize(WithoutBalance(), storage, date(2026, 10, 10), break_=0, weeks=[(2026, 41)])
    assert storage.read_leave_balance() is None


def _period(id_, name, first_day, last_day, minutes):
    return {"period_id": id_, "name": name, "first_day": first_day, "last_day": last_day, "leave_minutes": minutes}


def test_opgenomen_verlof_staat_per_periode_met_de_uren_van_mymanus():
    balance = balance_from(_answer())
    leaves = [
        {"first_day": date(2026, 9, 9), "last_day": date(2026, 9, 28), "title": "Vakantie", "kind": "Verlof opname", "requested": False, "duration_minutes": None},
        {"first_day": date(2026, 6, 18), "last_day": date(2026, 6, 18), "title": "jubilee", "kind": "Bijzonder verlof", "requested": False, "duration_minutes": None},
        {"first_day": date(2026, 2, 1), "last_day": date(2026, 2, 1), "title": "separate", "kind": "", "requested": False, "duration_minutes": None},
    ]
    periods = [
        _period(492, "Periode 09-2026", date(2026, 8, 30), date(2026, 9, 26), 5340),
        _period(493, "Periode 10-2026", date(2026, 9, 27), date(2026, 10, 24), 0),
        _period(489, "Periode 06-2026", date(2026, 5, 31), date(2026, 6, 27), 0),
        _period(495, "Periode 12-2026", date(2026, 11, 30), date(2026, 12, 27), 0),  # loopt nog: telt niet mee
    ]
    out = view(balance, leaves, date(2026, 12, 19), periods)
    names = [g["name"] for g in out["groups"]]
    assert names == ["Periode 10-2026", "Periode 09-2026", "Periode 06-2026"]
    sept = next(g for g in out["groups"] if g["name"] == "Periode 09-2026")
    assert sept["hours"] == Decimal(89)
    okt = next(g for g in out["groups"] if g["name"] == "Periode 10-2026")
    assert [r["title"] for r in out["without_period"]] == ["separate"]


def test_gelijke_rijen_worden_een_keer_getoond():
    out = view(balance_from(_answer()), [], date(2026, 12, 19))
    row = {r["key"]: r for r in out["rows"]}
    assert row["start"]["same"] and row["used"]["same"]
    assert not row["entitlement"]["same"] and not row["end"]["same"]


def test_pagina_toont_uren_per_periode(client):
    storage.save_leave_balance(balance_from(_answer()))
    with storage.connection() as conn:
        conn.execute(
            "INSERT INTO leave (first_day, last_day, code, description, unique_key, partial, memo, kind, requested) "
            "VALUES ('2026-09-09', '2026-09-28', '01', 'Vakantie', 'v', 0, '', 'Verlof opname', 0)"
        )
        conn.execute(
            "INSERT INTO period_summary (period_id, name, first_day, last_day, year, realized_minutes, leave_minutes) "
            "VALUES (492, 'Periode 09-2026', '2026-08-30', '2026-09-26', 2026, 8100, 5340)"
        )
    html = client.get("/leave", headers=INGRESS).get_data(as_text=True)
    assert "Periode 09-2026" in html and "89:00 uur" in html
    assert "hele verlofjaar hetzelfde" in html


def _day(date_, leave=False, part=False, minutes=()):
    return {
        "date": date_,
        "vacation": [{"hourCode": None, "isPartial": part, "memo": None, "fromDate": date_, "startTime": 0, "endTime": 1440}] if leave else [],
        "holiday": [], "illness": [],
        "entries": [{"hourCodeId": 1, "totalTime": m, "isPresence": True} for m in minutes],
    }


def test_rooster_geeft_de_uren_per_verlofdag():
    from sync import leave_days_from_schedule
    from dates import date_to_excel
    nr = date_to_excel(date(2026, 11, 9))
    payload = {"schedule": [
        _day(nr, minutes=(420,)),                       # gewone werkdag: geen verlof
        _day(nr + 2, leave=True, minutes=(480,)),
        _day(nr + 3, leave=True, minutes=(480,)),
        _day(nr + 4, leave=True, minutes=(75,)),
        _day(nr + 5, leave=True),                      # weekend zonder rooster: 0
        _day(nr + 6, leave=True, part=True, minutes=(240,)),
    ]}
    out = leave_days_from_schedule(payload)
    assert out == {"2026-11-11": 480, "2026-11-12": 480, "2026-11-13": 75, "2026-11-14": 0, "2026-11-15": None}
    assert sum(v for v in out.values() if v) == 1035


def test_weken_nodig_slaat_lopende_en_toekomstige_weken_over():
    from leave import weeks_needed
    leaves = [
        {"first_day": date(2026, 11, 11), "last_day": date(2026, 11, 15)},
        {"first_day": date(2026, 12, 18), "last_day": date(2026, 12, 23)},   # week 51 loopt nog, 52 is nog niet
    ]
    assert weeks_needed(leaves, date(2026, 1, 1), date(2026, 12, 21)) == [(2026, 51), (2026, 46)]
    assert weeks_needed(leaves, date(2026, 1, 1), date(2026, 12, 20)) == [(2026, 46)]


def test_verlofregel_krijgt_uren_en_dagen_uit_het_rooster():
    leaves = [
        {"first_day": date(2026, 11, 11), "last_day": date(2026, 11, 15), "title": "leave", "kind": "Verlof opname", "requested": False, "duration_minutes": None},
        {"first_day": date(2026, 10, 3), "last_day": date(2026, 10, 3), "title": "v", "kind": "Verlof opname", "requested": False, "duration_minutes": None},
        {"first_day": date(2026, 12, 11), "last_day": date(2026, 12, 11), "title": "new", "kind": "", "requested": False, "duration_minutes": None},
    ]
    data = {
        "days": {"2026-11-11": 480, "2026-11-12": 480, "2026-11-13": 75, "2026-11-14": 0, "2026-11-15": 0, "2026-10-03": 0},
        "done": ["2026-46", "2026-40"],
    }
    out = view(balance_from(_answer()), leaves, date(2026, 12, 19), None, data)
    per_date = {r["first_day"]: r for r in out["earlier"]}
    nov = per_date[date(2026, 11, 11)]
    assert nov["hours"] == Decimal("17.25") and [d["hours"] for d in nov["days"]] == [8, 8, Decimal("1.25")]
    assert per_date[date(2026, 10, 3)]["hours"] == 0
    # De week van 11 december is niet opgehaald: geen getal in plaats van een verkeerd getal.
    assert out["later"][0]["hours"] is None


def test_pagina_toont_uren_per_verlofregel_en_per_dag(client):
    storage.save_leave_balance(balance_from(_answer()))
    storage.save_leave_days(
        {"2026-11-11": 480, "2026-11-12": 480, "2026-11-13": 75}, ["2026-46"]
    )
    with storage.connection() as conn:
        conn.execute(
            "INSERT INTO leave (first_day, last_day, code, description, unique_key, partial, memo, kind, requested) "
            "VALUES ('2026-11-11', '2026-11-13', '01', 'verlof', 'v', 0, '', 'Verlof opname', 0)"
        )
        conn.execute(
            "INSERT INTO period_summary (period_id, name, first_day, last_day, year, realized_minutes, leave_minutes) "
            "VALUES (494, 'Periode 11-2026', '2026-10-26', '2026-11-29', 2026, 11445, 1035)"
        )
    html = client.get("/leave", headers=INGRESS).get_data(as_text=True)
    assert "17:15 uur" in html          # 8 + 8 + 1:15
    assert "<span class=\"dr\">1:15</span>" in html  # de dag zelf


def test_regel_over_twee_periodes_wordt_verdeeld_zodat_de_uren_optellen():
    leaves = [{"first_day": date(2026, 9, 24), "last_day": date(2026, 9, 29), "title": "v", "kind": "Verlof opname", "requested": False, "duration_minutes": None}]
    data = {"days": {"2026-09-24": 480, "2026-09-25": 480, "2026-09-28": 480, "2026-09-29": 480}, "done": ["2026-39", "2026-40"]}
    periods = [
        _period(492, "Periode 09-2026", date(2026, 8, 31), date(2026, 9, 27), 960),
        _period(493, "Periode 10-2026", date(2026, 9, 28), date(2026, 10, 25), 960),
    ]
    out = view(balance_from(_answer()), leaves, date(2026, 12, 19), periods, data)
    sept = next(g for g in out["groups"] if g["name"] == "Periode 09-2026")
    okt = next(g for g in out["groups"] if g["name"] == "Periode 10-2026")
    assert sept["lines"][0]["hours"] == 16 and okt["lines"][0]["hours"] == 16
    assert sept["lines"][0]["last_day"] == date(2026, 9, 27) and okt["lines"][0]["first_day"] == date(2026, 9, 28)
    assert sept["hours"] == sept["lines"][0]["hours"]


def test_verschil_tussen_regels_en_mymanus_wordt_gemeld_bijvoorbeeld_bijzonder_verlof():
    leaves = [{"first_day": date(2026, 6, 18), "last_day": date(2026, 6, 18), "title": "jubilee", "kind": "Bijzonder verlof", "requested": False, "duration_minutes": None}]
    data = {"days": {"2026-06-18": 570}, "done": ["2026-25"]}
    periods = [_period(489, "Periode 06-2026", date(2026, 5, 31), date(2026, 6, 27), 0)]
    out = view(balance_from(_answer()), leaves, date(2026, 12, 19), periods, data)
    group_ = out["groups"][0]
    assert group_["hours"] == 0 and group_["lines"][0]["hours"] == Decimal("9.5")
    assert group_["difference"] == Decimal("9.5")
