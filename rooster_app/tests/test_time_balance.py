"""The plus/minus balance from MyManus: screen, settings and edge cases."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import storage
from conftest import INGRESS
from time_balance import choose_time_balance, balance_names, view

PM = "REPORT_PERIOD.BALANCE_PLUS_MINUS"


def _row(pid, name, first_day, last_day, begin, end, winning, closed=True, weeks=(), extra_balances=()):
    balances = [
        {"name": "COMPENSATION", "begin_minutes": -15.0, "end_minutes": -15.0},
        {"name": "VACATION", "begin_minutes": 1.0, "end_minutes": 2.0},
        {"name": PM, "begin_minutes": begin, "end_minutes": end},
        *extra_balances,
    ]
    return {
        "period_id": pid, "name": name, "first_day": first_day, "last_day": last_day, "year": first_day.year,
        "realized_minutes": 8000, "compensation_minutes": 0, "time_balance_minutes": winning,
        "leave_minutes": 0, "closed": closed, "balances": balances,
        "weeks": [{"week": w, "realized_minutes": m, "compensation_minutes": 0} for w, m in weeks],
        "manus_begin_minutes": begin, "manus_end_minutes": end,
    }


def _year():
    """After the real pattern: a payout in June, December as the running period."""
    return [
        _row(489, "Periode 05-2026", date(2026, 5, 4), date(2026, 5, 31), 9453.0, 10470.0, 1017.0),
        _row(490, "Periode 06-2026", date(2026, 6, 1), date(2026, 6, 28), 10470.0, 7635.0, 165.0),
        _row(494, "Periode 11-2026", date(2026, 10, 26), date(2026, 11, 29), 7365.0, 7965.0, 600.0),
        _row(495, "Periode 12-2026", date(2026, 11, 30), date(2026, 12, 27), 7965.0, 8003.0, 38.0,
             closed=False, weeks=[(49, 2370), (50, 2220), (51, 2250), (52, 878), (53, 0)]),
    ]


def test_state_forecast_and_what_happened_outside_the_time_balance():
    out = view(_year(), date(2026, 12, 20))
    assert out["state"]["name"] == "Periode 11-2026" and out["state"]["end"] == Decimal("7965") / 60
    assert out["expected"]["name"] == "Periode 12-2026"
    assert out["expected"]["end"] == Decimal("8003") / 60
    assert abs(out["expected"]["difference"] - Decimal("38") / 60) < Decimal("0.0001")
    assert out["expected"]["schedule_until_week"] == 52
    june = next(p for p in out["history"] if p["name"] == "Periode 06-2026")
    assert june["other"] == Decimal(-3000) / 60 and june["other_label"] == "Opgenomen of uitbetaald"
    may = next(p for p in out["history"] if p["name"] == "Periode 05-2026")
    assert may["other"] is None
    assert [p["name"] for p in out["history"]][0] == "Periode 11-2026"   # newest first
    assert all(p["closed"] for p in out["history"])


def test_a_positive_difference_is_called_a_correction():
    row = _row(1, "Periode 01-2026", date(2026, 1, 1), date(2026, 1, 25), 100.0, 400.0, 100.0)
    out = view([row], date(2026, 2, 1))
    assert out["history"][0]["other_label"] == "Correctie"


def test_without_a_time_balance_there_is_no_screen():
    row = _row(1, "x", date(2026, 1, 1), date(2026, 1, 25), 0.0, 0.0, 0.0)
    row["balances"] = [{"name": "VACATION", "begin_minutes": 1.0, "end_minutes": 2.0}]
    row["manus_begin_minutes"] = row["manus_end_minutes"] = None
    assert view([row], date(2026, 2, 1)) is None


def test_a_balance_that_starts_at_zero_again_is_followed_without_a_setting():
    december = _row(1, "Periode 12-2026", date(2026, 11, 30), date(2026, 12, 27), 5000.0, 5400.0, 400.0)
    january = _row(2, "Periode 01-2027", date(2026, 12, 28), date(2027, 1, 31), 0.0, 120.0, 120.0)
    out = view([december, january], date(2027, 2, 5))
    assert out["state"]["begin"] == 0 and out["state"]["end"] == Decimal(2)
    assert out["history"][0]["other"] is None          # no "opname" to explain starting at zero
    assert out["history"][1]["end"] == Decimal(5400) / 60


def test_another_name_at_another_employer_and_the_users_choice():
    assert choose_time_balance(["COMPENSATION", PM]) == PM
    assert choose_time_balance(["Tijd voor tijd", "COMPENSATION"]) == "Tijd voor tijd"
    assert choose_time_balance(["Overuren", "COMPENSATION"]) == "Overuren"
    assert choose_time_balance(["BALANCE_X", "COMPENSATION"]) is None
    assert choose_time_balance(["BALANCE_X", "COMPENSATION"], chosen="BALANCE_X") == "BALANCE_X"
    assert choose_time_balance(["ONE_OTHER_BALANCE"]) == "ONE_OTHER_BALANCE"
    assert balance_names(_year()) == ["COMPENSATION", PM]       # leave belongs on the leave page


def test_other_balances_only_when_enabled():
    without = view(_year(), date(2026, 12, 20))
    assert without["others"] == []
    met = view(_year(), date(2026, 12, 20), extra=["COMPENSATION"])
    assert met["others"][0]["label"] == "Compensatie" and met["others"][0]["hours"] == Decimal(-15) / 60


def test_a_row_from_before_the_new_version_works_with_the_separate_columns():
    row = _row(1, "Periode 01-2026", date(2026, 1, 1), date(2026, 1, 25), 100.0, 400.0, 300.0)
    row["balances"] = []
    row["closed"] = None
    out = view([row], date(2026, 2, 1))
    assert out["state"]["end"] == Decimal(400) / 60


def test_page_and_setting(client, monkeypatch):
    import clock

    monkeypatch.setattr(clock, "today", lambda: date(2026, 12, 20))
    for row in _year():
        storage.save_summary(row)
    html = client.get("/balance", headers=INGRESS).get_data(as_text=True)
    assert "Saldo op 29 november" in html and "+132:45" in html
    assert "Verwacht op 27 december" in html and "+133:23" in html
    assert "<dt>Opgenomen of uitbetaald</dt><dd>−50:00</dd>" in html
    # setting: add compensation
    storage.meta_set("extra_balances", '["COMPENSATION"]')
    html = client.get("/balance", headers=INGRESS).get_data(as_text=True)
    assert "Compensatie" in html and "−0:15" in html
    settings = client.get("/settings/balances", headers=INGRESS).get_data(as_text=True)
    assert "Automatisch (Plus/min)" in settings and 'value="COMPENSATION" checked' in settings


def test_the_page_without_data_explains_why(client):
    html = client.get("/balance", headers=INGRESS).get_data(as_text=True)
    assert "Geen plus/min-saldo" in html


def test_coming_periods_without_a_flag_are_not_listed_as_closed():
    """MyManus calls the periods of 2027 'Periode 01-2026' to 'Periode 12-2026' as well."""
    rows = _year()
    for row in rows:
        row["closed"] = None                      # stored by a version from before the flag
    future = []
    for number in range(13):
        row = _row(600 + number, f"Periode {number + 1:02d}-2026", date(2027, 1, 1), date(2027, 1, 31), 6795.0, 6795.0, 0.0)
        row["closed"] = None
        future.append(row)
    out = view(rows + future, date(2026, 12, 20))
    names = [(p["name"], p["last_day"].year) for p in out["history"]]
    assert all(year == 2026 for _name, year in names) and len(names) == 3
    assert out["expected"]["name"] == "Periode 12-2026" and out["expected"]["last_day"].year == 2026


def test_starting_marks_a_running_period_without_a_flag_as_a_forecast(client):
    storage.save_summary({"period_id": 1, "name": "old", "first_day": date(2020, 1, 1), "last_day": date(2020, 1, 31), "year": 2020})
    storage.save_summary({"period_id": 2, "name": "coming", "first_day": date(2999, 1, 1), "last_day": date(2999, 1, 31), "year": 2999})
    with storage.connection() as conn:
        conn.execute("UPDATE period_summary SET closed = NULL")
    storage.init_db()
    flags = {s["period_id"]: s["closed"] for s in storage.all_summaries()}
    assert flags == {1: None, 2: False}


def test_the_chart_shows_the_closed_periods_and_the_expected_balance():
    closed = view(_year(), date(2026, 12, 20))["chart"]
    assert [p["expected"] for p in closed["points"]] == [False, False, False, True]
    assert closed["points"][0]["x"] == 0 and closed["points"][-1]["x"] == 100
    assert {0, 100} <= {p["y"] for p in closed["points"]}
    assert closed["points"][-1]["month"]


def test_two_points_are_not_a_chart():
    from time_balance import chart

    point = {"last_day": date(2026, 1, 1), "end": Decimal(1)}
    assert chart([point], {**point, "last_day": date(2026, 2, 1)}) is None


def test_a_nearly_flat_line_stays_flat_and_zero_is_drawn_when_it_is_crossed():
    from time_balance import chart

    def line(*values):
        return chart([{"last_day": date(2026, n + 1, 1), "end": Decimal(str(v))} for n, v in enumerate(values)], None)

    assert all(40 < p["y"] < 60 for p in line(10, "10.5", 10)["points"])
    assert line(10, 20, 30)["zero"] is None
    assert line(-10, 0, 10)["zero"] == 50
