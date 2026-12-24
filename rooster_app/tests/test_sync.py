"""Sync against a simulated API. Nothing goes over the network.

The shapes follow the MyManus answers, with made-up ids, a made-up store and round
hours. None of this is a real person or payslip.
"""
import logging
from datetime import date, datetime, timedelta, timezone

import pytest

import storage
from dates import date_to_excel, excel_to_date
from manus import ReadOnlyError, ManusClient, ManusError, _once, _manus_url, follow_redirects
from sync import (
    _shift_from_entry,
    _no_closed_periods,
    _empty_year_list,
    shifts_from_upcoming,
    shifts_from_schedule,
    identity_from,
    synchronize,
    merge_leave,
    leave_from_list,
)


STORE = "Bouwmarkt Voorbeeld"
NODE = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
EMPLOYEE = "11111111-2222-3333-4444-555555555555"


def _iso(day: date) -> int:
    return date_to_excel(day)


class Fake:
    def __init__(self):
        self.calls = []
        self.token = None
        self.first_401 = False
        self.login_counters = 0

    def login(self, name, password):
        assert password
        self.login_counters += 1
        self.calls.append(("POST", "token"))
        self.token = "nep-token"
        return {"access_token": "nep-token", "expires_in": 86400}

    def get_json(self, path):
        self.calls.append(("GET", path))
        if self.first_401 and path == "user/me":
            self.first_401 = False
            raise ManusError("expired", 401)
        return self._answer(path)

    def _answer(self, path):
        if path == "user/me":
            return {
                "nodeId": NODE,
                "nodeName": STORE,
                "employeeId": EMPLOYEE,
                "funcName": "Verkoop",
            }
        if path == "user/own":
            return {"employeeId": EMPLOYEE, "nodeId": NODE, "nodeName": STORE}
        if "/schedule/" in path and path.endswith("/fromData"):
            return {
                "nodes": {NODE: {"id": NODE, "name": STORE, "code": "BV01"}},
                "departments": {"3": {"id": 3, "name": "Verkoop", "code": 7}},
                "schedule": [{
                    "date": _iso(date(2026, 10, 10)),
                    "entries": [{
                        "startTime": 9 * 60,
                        "endTime": 18 * 60,
                        "breakTime": 45,
                        "totalTime": 495,
                        "departmentId": 3,
                        "nodeId": NODE,
                        "notes": "",
                        "breaks": [{"from": 12 * 60, "to": 12 * 60 + 45, "duration": 45}],
                    }],
                    "vacation": [],
                }],
            }
        if path.endswith("/upcoming"):
            return {
                str(_iso(date(2026, 10, 13))): [{
                    "startTime": 13 * 60,
                    "endTime": 21 * 60,
                    "breakTime": 30,
                    "totalTime": 450,
                    "departmentId": 4,
                    "departmentName": "Magazijn",
                    "departmentCode": "12",
                    "nodeName": STORE,
                    "nodeCode": "BV01",
                    "breaks": [],
                }]
            }
        if "/vacation-status" in path:
            return {
                "currentSumBalance": {"end": {"hours": 1800}},
                "endSumBalance": {
                    "end": {"hours": 2400},
                    "holidayEntitlement": {"hours": 2400},
                    "used": {"hours": 0},
                },
            }
        if "/vacation/" in path:
            return [{
                "fromDate": _iso(date(2026, 11, 4)),
                "toDate": _iso(date(2026, 11, 5)),
                "abbr": "V",
                "hcodeDescription": "Vakantie",
                "description": "Verlof",
                "memo": "dit memo mag niet worden opgeslagen",
            }]
        if "lastagreedperiod-summary" in path:
            return _summary(
                9001, "september 2026", date(2026, 9, 1), date(2026, 9, 30), 4800, 300, 600
            )
        raise ManusError(f"onverwacht pad {path}", 404)


def _period(period_id, name, first_day, last_day) -> dict:
    return {
        "id": period_id,
        "fromDate": _iso(first_day),
        "toDate": _iso(last_day),
        "year": first_day.year,
        "name": name,
        "group": "month",
    }


def _summary(period_id, name, first_day, last_day, realized, compensation=0, time_balance=0) -> dict:
    """Same shape as periodsummary and lastagreedperiod-summary."""
    return {
        "selectedPeriod": {
            "id": period_id,
            "fromDate": _iso(first_day),
            "toDate": _iso(last_day),
            "year": first_day.year,
            "name": name,
        },
        "realizedHours": realized,
        "compensationGained": compensation,
        "plusMinusGained": time_balance,
        "vacationUsed": 0,
        "allowances": 0,
        "balances": [{"name": "made_up", "hours": 60}],
        "weeks": [{"week": 31, "realizedHours": 2400}],
    }


class FakePeriods(Fake):
    """Year lists and summaries per period, still without a network."""

    def __init__(
        self,
        listings=None,
        summaries=None,
        latest=None,
        list_error=None,
        summary_error=None,
        last_summary_error=None,
    ):
        super().__init__()
        self.listings = listings if listings is not None else {}
        self.summaries = summaries or {}
        self.latest = latest
        self.list_error = list_error
        self.summary_error = summary_error
        self.last_summary_error = last_summary_error

    def _answer(self, path):
        if "/salary-period/" in path:
            year = int(path.rstrip("/").rsplit("/", 1)[-1])
            if year in self.listings:
                value = self.listings[year]
                if isinstance(value, Exception):
                    raise value
                return value
            if self.list_error is not None:
                raise self.list_error
            raise ManusError(
                "geen periodes",
                400,
                {"detail": {"message": "ERR_NO_AGREED_PERIODS"}},
            )
        if "periodsummary/" in path:
            if self.summary_error is not None:
                raise self.summary_error
            period_id = int(path.rstrip("/").rsplit("/", 1)[-1])
            if period_id not in self.summaries:
                raise ManusError("geen overzicht", 404)
            return self.summaries[period_id]
        if "lastagreedperiod-summary" in path:
            if self.last_summary_error is not None:
                raise self.last_summary_error
            return super()._answer(path)
        if f"lastagreedperiod/{EMPLOYEE}" in path:
            if isinstance(self.latest, Exception):
                raise self.latest
            if self.latest is None:
                raise ManusError("geen laatste", 404)
            return self.latest
        return super()._answer(path)


def test_upcoming_without_a_code_keeps_a_known_code():
    """Upcoming often has no code. The one from the week schedule stays."""
    original = _shift_from_entry(
        date(2026, 10, 13),
        {"startTime": 13 * 60, "endTime": 21 * 60, "breakTime": 30, "totalTime": 450},
        STORE,
        "Magazijn",
        4,
        "BV01",
        "12",
    )
    storage.save_shifts([original])
    without = _shift_from_entry(
        date(2026, 10, 13),
        {"startTime": 13 * 60, "endTime": 21 * 60, "breakTime": 30, "totalTime": 450, "nodeName": STORE},
        STORE,
        "Magazijn",
        4,
    )
    storage.save_shifts([without])
    saved = storage.all_shifts()[0]
    assert saved["store_code"] == "BV01"
    assert saved["department_code"] == "12"
    assert saved["store"] == STORE


def test_the_sync_stores_shift_period_and_leave(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    fake = Fake()
    report = synchronize(fake, storage, date(2026, 10, 10), break_=0, weeks=[(2026, 41)])
    assert report["weeks"] == 1
    shifts = storage.all_shifts()
    dates = {d["date"] for d in shifts}
    assert date(2026, 10, 10) in dates
    assert date(2026, 10, 13) in dates
    saturday = next(d for d in shifts if d["date"] == date(2026, 10, 10))
    assert saturday["store"] == STORE
    assert saturday["store_code"] == "BV01"
    assert saturday["department"] == "Verkoop"
    assert saturday["department_code"] == "07"
    tuesday = next(d for d in shifts if d["date"] == date(2026, 10, 13))
    assert tuesday["department_code"] == "12"
    assert tuesday["store_code"] == "BV01"
    assert saturday["break_minutes"] == 45
    assert excel_to_date(date_to_excel(saturday["date"])) == date(2026, 10, 10)

    periods = storage.all_summaries()
    assert len(periods) == 1
    assert periods[0]["name"] == "september 2026"
    assert periods[0]["first_day"] == date(2026, 9, 1)
    assert periods[0]["last_day"] == date(2026, 9, 30)
    assert periods[0]["realized_minutes"] == 4800

    leaves = storage.all_leave()
    assert len(leaves) == 1
    assert leaves[0]["first_day"] == date(2026, 11, 4)
    assert leaves[0]["last_day"] == date(2026, 11, 5)
    assert "memo" not in leaves[0]["description"].lower()
    assert "opgeslagen" not in leaves[0]["description"]

    balance = storage.read_leave_balance()
    assert balance["now_minutes"] == 1800
    # The simplified fake has no lastagreedperiod. A 404 there is not an empty year; the
    # summary after it does come in.
    assert report["warnings"] == ["De laatst afgesloten periode is niet opgehaald."]
    # Not lastagreedperiod-summary: that path does exist and is the fallback.
    assert not any("/agreedperiod-summary" in path for _method, path in fake.calls)


def test_the_sync_only_uses_get_besides_signing_in(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    fake = Fake()
    synchronize(fake, storage, date(2026, 10, 10), break_=0, weeks=[(2026, 41)])
    posts = [path for method, path in fake.calls if method != "GET"]
    assert posts == ["token"]
    assert all(method in ("GET", "POST") for method, _path in fake.calls)
    assert not any(method in ("PUT", "PATCH", "DELETE") for method, _path in fake.calls)


def _put_row(shift: dict) -> None:
    with storage.connection() as conn:
        conn.execute(
            """
            INSERT INTO shifts (
                date, start_minutes, end_minutes, break_minutes, total_minutes,
                store, store_code, department, department_code, department_id, breaks_json, unique_key
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)
            """,
            (
                shift["date"].isoformat(),
                shift["start_minutes"],
                shift["end_minutes"],
                shift.get("break_minutes") or 0,
                shift["total_minutes"],
                shift.get("store") or "",
                shift.get("store_code") or "",
                shift.get("department") or "",
                shift.get("department_code") or "",
                shift.get("department_id"),
                shift["unique_key"],
            ),
        )


def _row_count() -> int:
    with storage.connection() as conn:
        return conn.execute("SELECT COUNT(*) FROM shifts").fetchone()[0]


def test_the_old_and_new_key_count_once_after_the_migration():
    day = date(2026, 10, 10)
    later = date(2026, 10, 11)
    common = dict(
        date=day,
        start_minutes=9 * 60,
        end_minutes=17 * 60,
        break_minutes=30,
        total_minutes=450,
        store=STORE,
        department="Verkoop",
        department_id=3,
    )
    # Key from before 1.3.0: date, times and department.
    _put_row({**common, "unique_key": "dienst-2026-10-10-540-1020-3@rooster-app"})
    _put_row({**common, "unique_key": "dienst-2026-10-10-id-42@rooster-app"})
    # Another shift, only under the old key, should stay.
    _put_row({
        "date": later,
        "start_minutes": 10 * 60,
        "end_minutes": 14 * 60,
        "break_minutes": 0,
        "total_minutes": 240,
        "store": STORE,
        "department": "Verkoop",
        "department_id": 3,
        "unique_key": "dienst-2026-10-11-600-840-3@rooster-app",
    })
    assert _row_count() == 3
    # The read path already counts the clock time once, even before the cleanup.
    assert len(storage.all_shifts()) == 2
    assert sum(d["total_minutes"] for d in storage.all_shifts()) == 450 + 240

    assert storage.remove_duplicate_shifts() == 1
    assert _row_count() == 2
    over = storage.all_shifts()
    assert [shift["unique_key"] for shift in over] == [
        "dienst-2026-10-10-id-42@rooster-app",
        "dienst-2026-10-11-600-840-3@rooster-app",
    ]
    assert sum(d["total_minutes"] for d in over) == 450 + 240


def test_an_old_week_stays_when_it_is_not_fetched_again(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    storage.save_shifts([{
        "date": date(2026, 6, 2),
        "start_minutes": 9 * 60,
        "end_minutes": 13 * 60,
        "break_minutes": 0,
        "total_minutes": 240,
        "store": STORE,
        "department": "Verkoop",
        "department_id": 3,
        "breaks": [],
        "unique_key": "dienst-2026-06-02-540-780-3@rooster-app",
    }])
    synchronize(Fake(), storage, date(2026, 10, 10), break_=0, weeks=[(2026, 41)])
    dates = {d["date"] for d in storage.all_shifts()}
    assert date(2026, 6, 2) in dates
    assert date(2026, 10, 10) in dates


def test_a_401_signs_in_again_once(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    fake = Fake()
    fake.first_401 = True
    synchronize(fake, storage, date(2026, 10, 10), break_=0, weeks=[(2026, 41)])
    assert fake.login_counters == 2
    assert storage.all_shifts()


def test_a_stored_token_is_reused(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    storage.meta_set("access_token", "al-geldig")
    storage.meta_set(
        "token_valid_until",
        (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
    )
    fake = Fake()
    synchronize(fake, storage, date(2026, 10, 10), break_=0, weeks=[(2026, 41)])
    assert fake.login_counters == 0
    assert fake.token == "al-geldig"


def test_the_employee_comes_from_user_own_when_me_lacks_it():
    who = identity_from(
        {"nodeId": NODE, "nodeName": STORE},
        {"employeeId": EMPLOYEE},
    )
    assert who["employee_id"] == EMPLOYEE
    assert who["node_id"] == NODE
    assert who["store"] == STORE


def test_schedule_date_10_october_stays_10_october():
    payload = Fake()._answer("node/x/employee/y/schedule/2026/41/fromData")
    shifts = shifts_from_schedule(payload, STORE)
    assert shifts[0]["date"] == date(2026, 10, 10)
    assert shifts[0]["breaks"] == [(12 * 60, 12 * 60 + 45)]


def test_the_client_writes_nothing_except_the_login():
    called = []

    def opener(method, url, headers, body, timeout):
        called.append((method, url))
        if "token" in url:
            return 200, b'{"access_token":"abc","expires_in":60}'
        return 200, b"{}"

    client = ManusClient(opener=opener)
    with pytest.raises(ReadOnlyError):
        client._request("PUT", "https://server.manus.plus/intergamma/api/node/1", {}, None)
    with pytest.raises(ReadOnlyError):
        client._request("POST", "https://server.manus.plus/intergamma/api/user/me", {}, b"{}")
    assert called == []

    client.login("example", "geen-echt-wachtwoord")
    assert called[0][0] == "POST"
    assert called[0][1].endswith("/intergamma/app/token")
    client.get_json("user/me")
    assert called[-1][0] == "GET"
    assert called[-1][1].endswith("/api/user/me")


def test_without_totaltime_the_break_is_taken_off_each_shift():
    day = _shift_from_entry(
        date(2026, 10, 6),
        {"startTime": 9 * 60, "endTime": 17 * 60, "breakTime": 30},
        "",
        "",
        1,
    )
    assert day["total_minutes"] == 8 * 60 - 30


def test_a_night_shift_takes_off_the_break_once():
    night = _shift_from_entry(
        date(2026, 10, 9),
        {"startTime": 22 * 60, "endTime": 6 * 60, "breakTime": 30},
        "",
        "",
        1,
    )
    # 22:00 to 06:00 is 8 hours. The break is taken off once, not per piece.
    assert night["total_minutes"] == 8 * 60 - 30


def _paths(fake, piece: str) -> list[str]:
    return [path for method, path in fake.calls if method == "GET" and piece in path]


def _sync(fake):
    return synchronize(fake, storage, date(2026, 10, 10), break_=0, weeks=[(2026, 41)])


def test_an_older_closed_month_is_fetched_once(monkeypatch, client):
    """August comes from the year list, not from the schedule.

    2025 has no closed periods. That is empty, not a warning. The second sync skips
    August and only fetches the newest one again.
    """
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    storage.save_shifts([{
        "date": date(2026, 8, 3),
        "start_minutes": 9 * 60,
        "end_minutes": 13 * 60,
        "break_minutes": 0,
        "total_minutes": 4 * 60,
        "store": STORE,
        "department": "Verkoop",
        "department_id": 3,
        "breaks": [],
        "unique_key": "dienst-2026-08-03-540-780-3@rooster-app",
    }])
    august = _period(8001, "augustus 2026", date(2026, 8, 1), date(2026, 8, 31))
    september = _period(9001, "september 2026", date(2026, 9, 1), date(2026, 9, 30))
    fake = FakePeriods(
        listings={2026: [september, august]},
        summaries={
            8001: _summary(8001, "augustus 2026", date(2026, 8, 1), date(2026, 8, 31), 80 * 60),
            9001: _summary(9001, "september 2026", date(2026, 9, 1), date(2026, 9, 30), 90 * 60),
        },
        latest=september,
    )
    report = _sync(fake)
    assert report["warnings"] == []
    assert report["periods"] == 2
    assert _paths(fake, "salary-period/2025")
    assert _paths(fake, "salary-period/2026")
    assert not _paths(fake, "salary-period/2024")
    assert _paths(fake, "periodsummary/") == [
        f"additionalinfo/periodsummary/{EMPLOYEE}/8001",
        f"additionalinfo/periodsummary/{EMPLOYEE}/9001",
    ]
    assert _paths(fake, f"lastagreedperiod/{EMPLOYEE}")
    assert not _paths(fake, "lastagreedperiod-summary")
    assert not _paths(fake, "/agreedperiod-summary")

    per_id = {row["period_id"]: row for row in storage.all_summaries()}
    assert per_id[8001]["first_day"] == date(2026, 8, 1)
    assert per_id[8001]["last_day"] == date(2026, 8, 31)
    assert per_id[8001]["realized_minutes"] == 80 * 60
    # The made-up hours field without a begin or end is not a balance of ours.
    assert per_id[8001]["manus_begin_minutes"] is None
    assert per_id[8001]["manus_end_minutes"] is None

    fake.calls.clear()
    again = _sync(fake)
    assert again["warnings"] == []
    assert again["periods"] == 1
    assert _paths(fake, "periodsummary/") == [f"additionalinfo/periodsummary/{EMPLOYEE}/9001"]
    assert not _paths(fake, "lastagreedperiod-summary")


def test_the_newest_period_follows_the_end_date(monkeypatch):
    """Without lastagreedperiod the latest end date wins, not the place in the list."""
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    # The highest id is on the older month, and that one comes first. Both are a trap.
    august = _period(9001, "augustus 2026", date(2026, 8, 1), date(2026, 8, 31))
    september = _period(8001, "september 2026", date(2026, 9, 1), date(2026, 9, 30))
    fake = FakePeriods(
        listings={2026: [august, september]},
        summaries={
            9001: _summary(9001, "augustus 2026", date(2026, 8, 1), date(2026, 8, 31), 80 * 60),
            8001: _summary(8001, "september 2026", date(2026, 9, 1), date(2026, 9, 30), 90 * 60),
        },
    )
    report = _sync(fake)
    assert report["warnings"] == ["De laatst afgesloten periode is niet opgehaald."]
    assert "ERR_" not in report["warnings"][0]
    assert {row["period_id"] for row in storage.all_summaries()} == {8001, 9001}
    fake.calls.clear()
    _sync(fake)
    assert _paths(fake, "periodsummary/") == [f"additionalinfo/periodsummary/{EMPLOYEE}/8001"]


def test_a_year_without_periods_through_404_gives_no_warning(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    september = _period(9001, "september 2026", date(2026, 9, 1), date(2026, 9, 30))
    fake = FakePeriods(
        listings={
            2025: ManusError("removed", 404),
            2026: [september],
        },
        summaries={
            9001: _summary(9001, "september 2026", date(2026, 9, 1), date(2026, 9, 30), 90 * 60),
        },
        latest=september,
    )
    report = _sync(fake)
    assert report["warnings"] == []
    assert len(storage.all_summaries()) == 1


def test_a_missing_overview_falls_back_to_the_last_summary(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    september = _period(9001, "september 2026", date(2026, 9, 1), date(2026, 9, 30))
    fake = FakePeriods(
        listings={2026: [september]},
        latest=september,
        summary_error=ManusError("removed", 404),
    )
    report = _sync(fake)
    assert report["warnings"] == ["Een periodeoverzicht is niet opgehaald."]
    assert "ERR_" not in report["warnings"][0]
    assert storage.all_summaries()[0]["realized_minutes"] == 4800
    assert _paths(fake, "lastagreedperiod-summary")


def test_a_failure_of_the_period_list_gives_a_warning(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    fake = FakePeriods(list_error=ManusError("storing", 500, {"detail": {"message": "ERR_KAPOT"}}))
    report = _sync(fake)
    assert any("2026" in text for text in report["warnings"])
    assert any("2025" in text for text in report["warnings"])
    assert not any("ERR_" in text for text in report["warnings"])
    assert storage.all_summaries()[0]["name"] == "september 2026"


def test_no_closed_periods_is_not_a_failure():
    assert not _no_closed_periods(ManusError("removed", 404))
    assert _empty_year_list(ManusError("removed", 404))
    assert _no_closed_periods(
        ManusError("empty", 400, {"detail": {"message": "ERR_NO_AGREED_PERIODS"}})
    )
    assert _empty_year_list(
        ManusError("empty", 400, {"detail": {"message": "ERR_NO_AGREED_PERIODS"}})
    )
    assert not _no_closed_periods(ManusError("storing", 500))
    assert not _empty_year_list(ManusError("storing", 500, {"detail": {"message": "ERR_KAPOT"}}))
    assert not _no_closed_periods(ManusError("session", 401))
    assert not _empty_year_list(ManusError("session", 401))


def test_an_error_answer_keeps_the_code_outside_the_message():
    def opener(method, url, headers, body, timeout):
        return 400, b'{"detail":{"message":"ERR_NO_AGREED_PERIODS"}}'

    client = ManusClient(opener=opener)
    client.token = "nep-token"
    with pytest.raises(ManusError) as found:
        client.get_json(f"node/{NODE}/employee/{EMPLOYEE}/salary-period/2025")
    assert found.value.status == 400
    assert found.value.content["detail"]["message"] == "ERR_NO_AGREED_PERIODS"
    assert "ERR_NO_AGREED_PERIODS" not in str(found.value)
    assert _no_closed_periods(found.value)


def test_a_login_error_does_not_mention_the_password():
    def opener(method, url, headers, body, timeout):
        return 400, b'{"error":"invalid_grant"}'

    client = ManusClient(opener=opener)
    with pytest.raises(ManusError) as found:
        client.login("example", "wachtwoord-dat-niet-in-de-fout-mag")
    assert "wachtwoord-dat-niet-in-de-fout-mag" not in str(found.value)


def test_the_code_no_periods_is_silent_but_another_404_is_not(monkeypatch, caplog):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    september = _period(9001, "september 2026", date(2026, 9, 1), date(2026, 9, 30))
    fake = FakePeriods(
        listings={2026: [september]},
        latest=september,
        summary_error=ManusError(
            "empty", 400, {"detail": {"message": "ERR_NO_AGREED_PERIODS"}}
        ),
        last_summary_error=ManusError("removed", 404, {"detail": {"message": "ERR_KAPOT"}}),
    )
    with caplog.at_level(logging.WARNING, logger="schedule"):
        report = _sync(fake)
    assert report["warnings"] == ["Een periodeoverzicht is niet opgehaald."]
    assert "ERR_" not in report["warnings"][0]
    assert "Een periodeoverzicht is niet opgehaald." in caplog.text


class FakeSameShift(Fake):
    """Week schedule and upcoming describe the same shift with another id."""

    def _answer(self, path):
        if "/schedule/" in path and path.endswith("/fromData"):
            return {
                "nodes": {NODE: {"name": STORE, "code": "BV01"}},
                "departments": {"3": {"name": "Verkoop", "code": "03"}},
                "schedule": [
                    {
                        "date": _iso(date(2026, 10, 10)),
                        "entries": [{
                            "id": "42",
                            "startTime": 9 * 60,
                            "endTime": 17 * 60,
                            "breakTime": 30,
                            "totalTime": 450,
                            "departmentId": 3,
                            "nodeId": NODE,
                        }],
                    },
                    {
                        "date": _iso(date(2026, 10, 11)),
                        "entries": [{
                            "id": "7",
                            "startTime": 10 * 60,
                            "endTime": 14 * 60,
                            "breakTime": 0,
                            "totalTime": 240,
                            "departmentId": 3,
                            "nodeId": NODE,
                        }],
                    },
                ],
            }
        if path.endswith("/upcoming"):
            return {
                str(_iso(date(2026, 10, 10))): [{
                    "scheduleEntryId": "99",
                    "startTime": 9 * 60,
                    "endTime": 17 * 60,
                    "breakTime": 30,
                    "totalTime": 450,
                    "departmentId": 3,
                }],
            }
        return super()._answer(path)


def test_week_and_upcoming_count_the_same_shift_once(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    synchronize(FakeSameShift(), storage, date(2026, 10, 10), break_=0, weeks=[(2026, 41)])
    shifts = storage.all_shifts()
    assert len(shifts) == 2
    saturday = next(shift for shift in shifts if shift["date"] == date(2026, 10, 10))
    sunday = next(shift for shift in shifts if shift["date"] == date(2026, 10, 11))
    assert saturday["unique_key"] == "dienst-2026-10-10-id-99@rooster-app"
    assert saturday["total_minutes"] == 450
    assert sunday["unique_key"] == "dienst-2026-10-11-id-7@rooster-app"
    minutes = sum(shift["total_minutes"] for shift in shifts)
    assert minutes == 450 + 240


def test_the_uid_stays_the_same_when_the_time_moves():
    day = date_to_excel(date(2026, 10, 10))

    def schedule(times):
        return {
            "nodes": {NODE: {"name": STORE, "code": "BV01"}},
            "departments": {"3": {"name": "Verkoop", "code": "03"}},
            "schedule": [{
                "date": day,
                "entries": [
                    {
                        "id": "42",
                        "startTime": times[0],
                        "endTime": times[1],
                        "breakTime": 0,
                        "totalTime": times[1] - times[0],
                        "departmentId": 3,
                        "nodeId": NODE,
                    },
                    {
                        "startTime": times[2],
                        "endTime": times[3],
                        "breakTime": 0,
                        "totalTime": times[3] - times[2],
                        "departmentId": 3,
                        "nodeId": NODE,
                    },
                    {
                        "entryId": "",
                        "startTime": times[4],
                        "endTime": times[5],
                        "breakTime": 0,
                        "totalTime": times[5] - times[4],
                        "departmentId": 3,
                        "nodeId": NODE,
                    },
                ],
            }],
        }

    # The later shift comes first. The order is the one of the API, not of the clock.
    early = (18 * 60, 21 * 60, 9 * 60, 12 * 60, 13 * 60, 16 * 60)
    later = (19 * 60, 22 * 60, 10 * 60, 13 * 60, 14 * 60, 17 * 60)
    one = shifts_from_schedule(schedule(early), STORE)
    two = shifts_from_schedule(schedule(later), STORE)
    assert [shift["unique_key"] for shift in one] == [shift["unique_key"] for shift in two]
    assert one[0]["unique_key"] == "dienst-2026-10-10-id-42@rooster-app"
    assert one[1]["unique_key"].endswith("nr-1@rooster-app")
    assert one[2]["unique_key"].endswith("nr-2@rooster-app")
    assert one[0]["start_minutes"] != two[0]["start_minutes"]

    coming = shifts_from_upcoming({
        str(day): [{
            "scheduleEntryId": "42",
            "startTime": 10 * 60,
            "endTime": 17 * 60,
            "breakTime": 0,
            "totalTime": 7 * 60,
            "departmentId": 3,
        }],
    }, STORE)
    assert coming[0]["unique_key"] == one[0]["unique_key"]


def test_a_redirect_does_not_send_the_token_to_another_host():
    calls = []

    def send(method, url, headers, body):
        calls.append((method, url, headers.get("Authorization"), body))
        if url.endswith("/token"):
            return 302, {"Location": "https://evil.example/vang"}, b""
        return 200, {}, b"ok"

    with pytest.raises(ManusError) as found:
        follow_redirects(
            send,
            "POST",
            "https://server.manus.plus/intergamma/app/token",
            {"Authorization": "Bearer geheim", "Accept": "application/json"},
            b"password=geheim",
            _manus_url,
            ManusError,
        )
    assert "bekende server" in str(found.value)
    assert calls == [(
        "POST",
        "https://server.manus.plus/intergamma/app/token",
        "Bearer geheim",
        b"password=geheim",
    )]


def test_a_redirect_to_the_same_host_sets_the_token_again():
    calls = []

    def send(method, url, headers, body):
        calls.append((method, url, dict(headers), body))
        if url.endswith("/a"):
            return 307, {"Location": "https://server.manus.plus/intergamma/api/b"}, b""
        return 200, {}, b"ok"

    status, _response_headers, raw = follow_redirects(
        send,
        "GET",
        "https://server.manus.plus/intergamma/api/a",
        {"Authorization": "Bearer geheim"},
        None,
        _manus_url,
        ManusError,
    )
    assert status == 200
    assert raw == b"ok"
    assert calls[1][2]["Authorization"] == "Bearer geheim"
    assert calls[0][2] is not calls[1][2]


def test_a_redirect_of_a_post_does_not_send_the_body():
    calls = []

    def send(method, url, headers, body):
        calls.append((method, url, headers.get("Authorization"), body))
        if url.endswith("/token"):
            return 302, {"Location": "https://server.manus.plus/intergamma/app/token2"}, b""
        return 200, {}, b"ok"

    follow_redirects(
        send,
        "POST",
        "https://server.manus.plus/intergamma/app/token",
        {"Authorization": "Bearer geheim"},
        b"password=geheim",
        _manus_url,
        ManusError,
    )
    assert calls[1][0] == "GET"
    assert calls[1][2] == "Bearer geheim"
    assert calls[1][3] is None


def test_the_manus_opener_does_not_follow_a_redirect_itself():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/eerste":
                self.send_response(302)
                self.send_header("Location", "/tweede")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"second")

        def log_message(self, fmt, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, _response_headers, body = _once(
            "GET", f"http://127.0.0.1:{server.server_address[1]}/eerste", {}, None, 2
        )
    finally:
        server.shutdown()
    assert status == 302
    assert b"second" not in body


def _free_from_18():
    return {
        "id": 42,
        "fromDate": _iso(date(2026, 10, 10)),
        "toDate": _iso(date(2026, 10, 10)),
        "fromTime": 18 * 60,
        "toTime": None,
        "fromDateTime": "2026-10-10T18:00:00",
        "toDateTime": "2026-10-10T23:59:00",
        "abbr": "V",
        "description": "Verlof (handmatige invoer)",
        "memo": "dentist",
        "hcodeDescription": "Vakantie",
        "processed": True,
    }


def test_partial_leave_keeps_the_clock_time_and_the_id():
    from ics import leave_title

    leave = leave_from_list([_free_from_18()])[0]
    assert leave["partial"] is True
    assert leave["from_minutes"] == 18 * 60
    assert leave["to_minutes"] == 23 * 60 + 59
    assert leave["description"] == ""
    assert leave["memo"] == "dentist"
    assert leave["kind"] == "Vakantie"
    assert leave["source_id"] == "42"
    assert leave["unique_key"] == "verlof-id-42@rooster-app"
    assert leave_title(leave) == "Vrij vanaf 18:00"


def test_leave_until_a_clock_time_and_a_range_with_two_times():
    from ics import leave_title

    until_twelve = leave_from_list([{
        "id": 1,
        "fromDate": _iso(date(2026, 10, 10)),
        "toDate": _iso(date(2026, 10, 10)),
        "fromTime": None,
        "toTime": 12 * 60,
        "fromDateTime": "2026-10-10T00:00:00",
        "toDateTime": "2026-10-10T12:00:00",
    }])[0]
    assert until_twelve["from_minutes"] == 0
    assert until_twelve["to_minutes"] == 12 * 60
    assert leave_title(until_twelve) == "Vrij tot 12:00"

    series = leave_from_list([{
        "id": 2,
        "fromDate": _iso(date(2026, 10, 10)),
        "toDate": _iso(date(2026, 10, 12)),
        "fromTime": 9 * 60,
        "toTime": 17 * 60,
    }])[0]
    assert series["first_day"] == date(2026, 10, 10)
    assert series["last_day"] == date(2026, 10, 12)
    assert leave_title(series) == "Vrij 09:00-17:00"


def test_a_whole_day_stays_a_whole_day_without_a_clock_time():
    leave = leave_from_list([{
        "fromDate": _iso(date(2026, 11, 4)),
        "toDate": _iso(date(2026, 11, 5)),
        "fromTime": None,
        "toTime": None,
        "fromDateTime": "2026-11-04T00:00:00",
        "toDateTime": "2026-11-05T23:59:00",
        "abbr": "V",
    }])[0]
    assert leave["partial"] is False
    assert leave["from_minutes"] is None
    assert leave["unique_key"].startswith("verlof-2026-11-04-")


def test_leave_hours_from_mymanus_stay_minutes_and_may_be_absent():
    """totalTime and hours are minutes, just like on a shift.

    Without such a field it stays empty, instead of accidentally reading a 6 as six
    minutes.
    """
    with_time = leave_from_list([{
        "id": 3,
        "fromDate": _iso(date(2026, 10, 5)),
        "toDate": _iso(date(2026, 10, 5)),
        "totalTime": 360,
        "processed": True,
    }])[0]
    assert with_time["duration_minutes"] == 360
    nested = leave_from_list([{
        "fromDate": _iso(date(2026, 10, 6)),
        "toDate": _iso(date(2026, 10, 6)),
        "hours": {"hours": 300},
    }])[0]
    assert nested["duration_minutes"] == 300
    # A negative total is not a number of hours. The next field may be used then.
    fallback = leave_from_list([{
        "fromDate": _iso(date(2026, 10, 7)),
        "toDate": _iso(date(2026, 10, 7)),
        "totalTime": -1,
        "duration": 120,
    }])[0]
    assert fallback["duration_minutes"] == 120
    without = leave_from_list([{
        "fromDate": _iso(date(2026, 10, 8)),
        "toDate": _iso(date(2026, 10, 8)),
    }])[0]
    assert without["duration_minutes"] is None
    storage.replace_leave_of_years([2026], [with_time])
    assert storage.all_leave()[0]["duration_minutes"] == 360


def test_an_open_request_gets_a_prefix_and_a_rejected_one_is_dropped():
    from ics import leave_title

    open_ = leave_from_list([{
        "id": 8,
        "fromDate": _iso(date(2026, 12, 1)),
        "toDate": _iso(date(2026, 12, 1)),
        "processed": False,
    }])[0]
    assert open_["requested"] is True
    assert leave_title(open_) == "(aangevraagd) Vrij"
    assert leave_from_list([{
        "id": 9,
        "fromDate": _iso(date(2026, 12, 2)),
        "toDate": _iso(date(2026, 12, 2)),
        "processed": False,
        "rejectionNote": "past niet",
    }]) == []


def test_the_leave_book_and_requests_are_deduplicated_by_id():
    booked = [{
        "id": 7,
        "fromDate": _iso(date(2026, 11, 4)),
        "toDate": _iso(date(2026, 11, 5)),
        "processed": True,
    }]
    requests = [
        {"id": 7, "fromDate": _iso(date(2026, 11, 4)), "toDate": _iso(date(2026, 11, 5)), "processed": False},
        {"id": 8, "fromDate": _iso(date(2026, 12, 1)), "toDate": _iso(date(2026, 12, 1)), "processed": True},
        {"id": 9, "fromDate": _iso(date(2026, 12, 2)), "toDate": _iso(date(2026, 12, 2)), "rejectionNote": "no"},
    ]
    out = merge_leave(booked, requests)
    ids = [leave["source_id"] for leave in out]
    assert ids == ["7", "8"]
    assert out[0]["requested"] is False


def test_the_sync_fetches_requests_and_ignores_the_rate_in_the_schedule(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    class WithRate(Fake):
        def _answer(self, path):
            if "/schedule/" in path and path.endswith("/fromData"):
                schedule = super()._answer(path)
                # A rate in the schedule is not a wage. It must not end up anywhere.
                schedule["contracts"] = [{
                    "id": 3,
                    "hourRate": 12.24,
                    "grossRate": 99.5,
                    "functionName": "Verkoop",
                    "fromDate": _iso(date(2026, 10, 10)),
                    "workingHours": 1800,
                }]
                return schedule
            if "/vacationrequest/" in path:
                return [_free_from_18()]
            return super()._answer(path)

    fake = WithRate()
    synchronize(fake, storage, date(2026, 10, 10), break_=0, weeks=[(2026, 41)])
    assert any("/vacationrequest/" in path for _method, path in fake.calls)
    part_day = next(
        leave for leave in storage.all_leave()
        if leave["unique_key"] == "verlof-id-42@rooster-app"
    )
    assert part_day["title"] == "Vrij vanaf 18:00"
    assert part_day["memo"] == "dentist"
    with storage.connection() as conn:
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        raw = " ".join(
            " ".join("" if value is None else str(value) for value in row)
            for table in ("shifts", "leave", "period_summary", "meta")
            for row in conn.execute(f"SELECT * FROM {table}")
        )
    assert "manus_contract" not in tables
    assert "12.24" not in raw
    assert "99.5" not in raw


class _WeekError(FakePeriods):
    """Week schedule with a chosen error, and otherwise a silent period list."""

    def __init__(self, errors):
        september = _period(9001, "september 2026", date(2026, 9, 1), date(2026, 9, 30))
        super().__init__(
            listings={2026: [september]},
            summaries={
                9001: _summary(9001, "september 2026", date(2026, 9, 1), date(2026, 9, 30), 90 * 60),
            },
            latest=september,
        )
        self.errors = errors

    def _answer(self, path):
        if "/schedule/" in path and path.endswith("/fromData"):
            delen = path.split("/")
            key = (int(delen[-3]), int(delen[-2]))
            if key in self.errors:
                raise self.errors[key]
        return super()._answer(path)


def _shift_on(day):
    return {
        "date": day,
        "start_minutes": 9 * 60,
        "end_minutes": 17 * 60,
        "break_minutes": 30,
        "total_minutes": 450,
        "store": STORE,
        "department": "Verkoop",
        "department_id": 3,
        "breaks": [],
        "unique_key": f"dienst-{day.isoformat()}@rooster-app",
    }


def test_a_week_beyond_the_published_schedule_is_silent(monkeypatch):
    """Week 46 is still in the window, but MyManus does not have it.

    An error other than a 404 must not show up in the message then. The days that were
    already there are not emptied.
    """
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    day = date(2026, 11, 10)
    storage.save_shifts([_shift_on(day)])
    fake = _WeekError({
        (2026, 46): ManusError("MyManus antwoordde met een fout (400).", 400),
    })
    report = synchronize(
        fake, storage, date(2026, 10, 10), break_=0, weeks=[(2026, 45), (2026, 46)],
    )
    assert report["weeks"] == 1
    assert report["warnings"] == []
    assert any(shift["date"] == day for shift in storage.all_shifts())


def test_a_week_error_between_published_weeks_mentions_the_reason(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    fake = _WeekError({
        (2026, 45): ManusError("MyManus antwoordde met een fout (500).", 500),
    })
    report = synchronize(
        fake,
        storage,
        date(2026, 10, 10),
        break_=0,
        weeks=[(2026, 44), (2026, 45), (2026, 46)],
    )
    assert report["weeks"] == 2
    assert report["warnings"] == [
        "Week 45 van 2026 niet opgehaald: MyManus antwoordde met een fout (500)."
    ]
    assert "ERR_" not in report["warnings"][0]


def test_the_only_week_failing_stays_a_warning(monkeypatch):
    """Without a single successful week it is not 'not published yet'."""
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    fake = _WeekError({
        (2026, 46): ManusError("MyManus is niet bereikbaar. Probeer het later opnieuw."),
    })
    report = synchronize(
        fake, storage, date(2026, 10, 10), break_=0, weeks=[(2026, 46)],
    )
    assert report["weeks"] == 0
    assert len(report["warnings"]) == 1
    assert "niet bereikbaar" in report["warnings"][0]


def test_a_404_on_a_week_stays_empty_without_a_message(monkeypatch):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    fake = _WeekError({(2026, 46): ManusError("MyManus kent dit adres niet.", 404)})
    report = synchronize(
        fake, storage, date(2026, 10, 10), break_=0, weeks=[(2026, 45), (2026, 46)],
    )
    assert report["weeks"] == 1
    assert report["warnings"] == []


def test_the_sync_fetches_the_week_of_past_leave_once(monkeypatch):
    """Hours per day of leave come from the schedule and are not fetched over and over."""
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))

    class WithLeave(Fake):
        def _answer(self, path):
            if "/schedule/2026/45/fromData" in path:
                day = date_to_excel(date(2026, 11, 4))
                return {"schedule": [{
                    "date": day, "illness": [], "holiday": [],
                    "vacation": [{"isPartial": False, "fromDate": day, "startTime": 0, "endTime": 1440}],
                    "entries": [{"hourCodeId": 1, "totalTime": 480.0, "isPresence": True}],
                }]}
            return super()._answer(path)

    fake = WithLeave()
    synchronize(fake, storage, date(2026, 12, 19), break_=0, weeks=[(2026, 41)])
    assert storage.read_leave_days() == {"days": {"2026-11-04": 480}, "done": ["2026-45"]}
    first = [p for _m, p in fake.calls if "/schedule/2026/45/" in p]
    assert len(first) == 1
    synchronize(fake, storage, date(2026, 12, 19), break_=0, weeks=[(2026, 41)])
    assert len([p for _m, p in fake.calls if "/schedule/2026/45/" in p]) == 1


def test_the_running_and_next_period_are_refreshed_every_sync_and_are_not_final(monkeypatch, client):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    august = _period(8001, "Periode 08-2026", date(2026, 8, 1), date(2026, 8, 31))
    september = _period(9001, "Periode 09-2026", date(2026, 9, 1), date(2026, 9, 30))
    october = _period(10001, "Periode 10-2026", date(2026, 10, 1), date(2026, 10, 31))
    november = _period(11001, "Periode 11-2026", date(2026, 11, 1), date(2026, 11, 30))
    december = _period(12001, "Periode 12-2026", date(2026, 12, 1), date(2026, 12, 31))
    fake = FakePeriods(
        listings={2026: [august, september, october, november, december]},
        summaries={
            8001: _summary(8001, "Periode 08-2026", date(2026, 8, 1), date(2026, 8, 31), 80 * 60),
            9001: _summary(9001, "Periode 09-2026", date(2026, 9, 1), date(2026, 9, 30), 90 * 60),
            10001: _summary(10001, "Periode 10-2026", date(2026, 10, 1), date(2026, 10, 31), 70 * 60),
            11001: _summary(11001, "Periode 11-2026", date(2026, 11, 1), date(2026, 11, 30), 5 * 60),
            12001: _summary(12001, "Periode 12-2026", date(2026, 12, 1), date(2026, 12, 31), 0),
        },
        latest=september,
    )
    _sync(fake)
    fetched = [p.rsplit("/", 1)[-1] for p in _paths(fake, "periodsummary/")]
    assert sorted(fetched) == ["10001", "11001", "8001", "9001"]   # December is the third open period: not yet
    flags = {s["period_id"]: s["closed"] for s in storage.all_summaries()}
    assert flags == {8001: True, 9001: True, 10001: False, 11001: False}
    assert [s["period_id"] for s in storage.closed_summaries()] == [8001, 9001]

    fake.calls.clear()
    _sync(fake)
    second = sorted(p.rsplit("/", 1)[-1] for p in _paths(fake, "periodsummary/"))
    assert second == ["10001", "11001", "9001"]     # August is closed and left alone


def test_a_period_from_before_the_flag_is_fetched_again_once(monkeypatch, client):
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    august = _period(8001, "Periode 08-2026", date(2026, 8, 1), date(2026, 8, 31))
    september = _period(9001, "Periode 09-2026", date(2026, 9, 1), date(2026, 9, 30))
    storage.save_summary({"period_id": 8001, "name": "old", "first_day": date(2026, 8, 1), "last_day": date(2026, 8, 31), "year": 2026})
    with storage.connection() as conn:
        conn.execute("UPDATE period_summary SET closed = NULL WHERE period_id = 8001")
    fake = FakePeriods(
        listings={2026: [august, september]},
        summaries={
            8001: _summary(8001, "Periode 08-2026", date(2026, 8, 1), date(2026, 8, 31), 80 * 60),
            9001: _summary(9001, "Periode 09-2026", date(2026, 9, 1), date(2026, 9, 30), 90 * 60),
        },
        latest=september,
    )
    _sync(fake)
    assert "8001" in [p.rsplit("/", 1)[-1] for p in _paths(fake, "periodsummary/")]
    assert {s["period_id"]: s["closed"] for s in storage.all_summaries()}[8001] is True
    fake.calls.clear()
    _sync(fake)
    assert "8001" not in [p.rsplit("/", 1)[-1] for p in _paths(fake, "periodsummary/")]
