"""SQLite in /data, so that a period MyManus no longer returns stays available.

A closed period does not change any more, so we fetch it once. The newest one again: it
may just have been closed. A week that is fetched again does replace that week: a
changed shift should move, not become a second event.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import date, datetime, timezone

import migrations


DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "data"))
DB_PATH = os.path.join(DATA_DIR, "rooster.db")
SECRET_PATH = os.path.join(DATA_DIR, "geheim.json")
ICLOUD_PATH = os.path.join(DATA_DIR, "icloud.json")

os.makedirs(DATA_DIR, exist_ok=True)


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    migrations.migrate_database(DB_PATH)
    migrations.migrate_files(DATA_DIR, write_file_0600)
    with connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT
            );
            CREATE TABLE IF NOT EXISTS holidays (
                date TEXT PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS colleagues (
                date TEXT,
                person TEXT,
                name TEXT,
                function TEXT,
                start_minutes INTEGER,
                end_minutes INTEGER
            );
            CREATE TABLE IF NOT EXISTS photos (
                person TEXT PRIMARY KEY,
                version TEXT,
                image BLOB
            );
            CREATE TABLE IF NOT EXISTS hour_codes (
                id INTEGER PRIMARY KEY,
                code TEXT,
                name TEXT,
                present INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS hour_code_choice (
                id INTEGER PRIMARY KEY,
                show INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS shifts (
                id INTEGER PRIMARY KEY,
                date TEXT NOT NULL,
                start_minutes INTEGER NOT NULL,
                end_minutes INTEGER NOT NULL,
                break_minutes INTEGER NOT NULL,
                total_minutes INTEGER NOT NULL,
                store TEXT,
                store_code TEXT,
                department TEXT,
                department_code TEXT,
                department_id INTEGER,
                breaks_json TEXT,
                unique_key TEXT NOT NULL UNIQUE
            );
            CREATE INDEX IF NOT EXISTS shifts_date ON shifts (date);
            CREATE TABLE IF NOT EXISTS leave (
                id INTEGER PRIMARY KEY,
                first_day TEXT NOT NULL,
                last_day TEXT NOT NULL,
                code TEXT,
                description TEXT,
                unique_key TEXT NOT NULL UNIQUE,
                from_minutes INTEGER,
                to_minutes INTEGER,
                partial INTEGER NOT NULL DEFAULT 0,
                memo TEXT,
                kind TEXT,
                requested INTEGER NOT NULL DEFAULT 0,
                duration_minutes REAL
            );
            CREATE TABLE IF NOT EXISTS period_summary (
                period_id INTEGER PRIMARY KEY,
                name TEXT,
                first_day TEXT,
                last_day TEXT,
                year INTEGER,
                realized_minutes REAL,
                compensation_minutes REAL,
                time_balance_minutes REAL,
                leave_minutes REAL,
                surcharges REAL,
                manus_begin_minutes REAL,
                manus_end_minutes REAL,
                closed INTEGER,
                weeks TEXT,
                balances TEXT,
                fetched TEXT
            );
            """
        )
        # An existing installation does not have the partial-leave columns yet.
        leave_columns = {row[1] for row in conn.execute("PRAGMA table_info(leave)")}
        extra_leave = (
            ("from_minutes", "INTEGER"),
            ("to_minutes", "INTEGER"),
            ("partial", "INTEGER NOT NULL DEFAULT 0"),
            ("memo", "TEXT"),
            ("kind", "TEXT"),
            ("requested", "INTEGER NOT NULL DEFAULT 0"),
            ("duration_minutes", "REAL"),
        )
        for name, kind in extra_leave:
            if name not in leave_columns:
                conn.execute(f"ALTER TABLE leave ADD COLUMN {name} {kind}")
        # Codes belong to the note in the calendar. An existing database does not have
        # the columns yet; the names stay usable without a code.
        shift_columns = {row[1] for row in conn.execute("PRAGMA table_info(shifts)")}
        if "store_code" not in shift_columns:
            conn.execute("ALTER TABLE shifts ADD COLUMN store_code TEXT")
        if "department_code" not in shift_columns:
            conn.execute("ALTER TABLE shifts ADD COLUMN department_code TEXT")
        # Hour code and isPresence from MyManus. Empty for older rows.
        if "hour_code_id" not in shift_columns:
            conn.execute("ALTER TABLE shifts ADD COLUMN hour_code_id INTEGER")
        if "present" not in shift_columns:
            conn.execute("ALTER TABLE shifts ADD COLUMN present INTEGER")
        # Opening and closing balance from MyManus. An installation from before 1.5.0
        # does not have the columns yet.
        period_columns = {row[1] for row in conn.execute("PRAGMA table_info(period_summary)")}
        if "manus_begin_minutes" not in period_columns:
            conn.execute("ALTER TABLE period_summary ADD COLUMN manus_begin_minutes REAL")
        if "manus_end_minutes" not in period_columns:
            conn.execute("ALTER TABLE period_summary ADD COLUMN manus_end_minutes REAL")
        for column, kind in (("closed", "INTEGER"), ("weeks", "TEXT"), ("balances", "TEXT"), ("fetched", "TEXT")):
            if column not in period_columns:
                conn.execute(f"ALTER TABLE period_summary ADD COLUMN {column} {kind}")
        # A period from before 1.15.0 has no flag. If it has not ended yet, it is a
        # forecast (the running or a coming period) and not a closed overview.
        conn.execute(
            "UPDATE period_summary SET closed = 0 WHERE closed IS NULL AND last_day > ?",
            (date.today().isoformat(),),
        )
        # Texts from before 2.0.0, written for the old screens.
        conn.execute("DELETE FROM meta WHERE key IN ('icloud_report', 'ha_report')")
        # On every start, not once: a sync from before this version may have written the
        # duplicate rows, and a later start must remove them too if they come back.
        _clear_duplicate_times(conn)


def meta_get(key: str, default: str | None = None) -> str | None:
    with connection() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    return row["value"]


def meta_set(key: str, value: str | None) -> None:
    with connection() as conn:
        if value is None:
            conn.execute("DELETE FROM meta WHERE key = ?", (key,))
        else:
            conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )


def _date(text: str | None) -> date | None:
    if not text:
        return None
    return date.fromisoformat(text)


def _breaks(text: str | None) -> list[tuple[int, int]]:
    if not text:
        return []
    raw = json.loads(text)
    return [(int(start), int(end)) for start, end in raw]


def replace_week(first_day: date, last_day: date, shifts: list[dict]) -> None:
    """The week that was just fetched is the complete set for those days.

    Delete by date, not by key. The key from before 1.3.0 had the times in the UID;
    after that it is the id from MyManus. Updating by key left the old row in place, and
    that one was counted again.
    """
    with connection() as conn:
        conn.execute("DELETE FROM shifts WHERE date >= ? AND date <= ?", (first_day.isoformat(), last_day.isoformat()))
        _write_shifts(conn, shifts)
        _clear_duplicate_times(conn, first_day.isoformat(), last_day.isoformat())


def save_shifts(shifts: list[dict]) -> None:
    """Add shifts or update them, without clearing other days.

    Meant for the upcoming list, which only covers a few days and must leave the rest of
    the history alone. The same clock time on the same day does replace the row that was
    there, even when upcoming uses another id than the week schedule. Otherwise that
    shift counts twice.
    """
    if not shifts:
        return
    with connection() as conn:
        done = []
        for shift in shifts:
            done.append(_adopt_codes(conn, shift))
            conn.execute(
                """
                DELETE FROM shifts
                WHERE date = ? AND start_minutes = ? AND end_minutes = ? AND unique_key != ?
                """,
                (
                    shift["date"].isoformat(),
                    int(shift["start_minutes"]),
                    int(shift["end_minutes"]),
                    shift["unique_key"],
                ),
            )
        _write_shifts(conn, done)
        dates = sorted({shift["date"].isoformat() for shift in done})
        _clear_duplicate_times(conn, dates[0], dates[-1])


def _adopt_codes(conn: sqlite3.Connection, shift: dict) -> dict:
    """Upcoming often has no store or department code. The one from the week stays."""
    row = conn.execute(
        """
        SELECT store_code, department_code, hour_code_id, present FROM shifts
        WHERE date = ? AND start_minutes = ? AND end_minutes = ? AND unique_key != ?
        """,
        (
            shift["date"].isoformat(),
            int(shift["start_minutes"]),
            int(shift["end_minutes"]),
            shift["unique_key"],
        ),
    ).fetchone()
    if row is None:
        return shift
    updated = dict(shift)
    if not updated.get("store_code") and row["store_code"]:
        updated["store_code"] = row["store_code"]
    if not updated.get("department_code") and row["department_code"]:
        updated["department_code"] = row["department_code"]
    if updated.get("hour_code_id") is None:
        updated["hour_code_id"] = row["hour_code_id"]
    if updated.get("present") is None:
        updated["present"] = row["present"]
    return updated


def _key_rank(unique_key: str, row_id: int) -> tuple:
    """The id from MyManus stays the same when the time moves. That one wins.

    The old key has the times in its name. That row is the leftover.
    """
    text = unique_key or ""
    if "-id-" in text:
        kind = 2
    elif "-nr-" in text:
        kind = 1
    else:
        kind = 0
    return (kind, row_id)


def _clear_duplicate_times(conn: sqlite3.Connection, first_day: str | None = None, last_day: str | None = None) -> int:
    query = "SELECT id, date, start_minutes, end_minutes, unique_key FROM shifts"
    params: list[str] = []
    if first_day is not None and last_day is not None:
        query += " WHERE date >= ? AND date <= ?"
        params = [first_day, last_day]
    rows = list(conn.execute(query, params))
    groups: dict[tuple, list] = {}
    for row in rows:
        key = (row["date"], row["start_minutes"], row["end_minutes"])
        groups.setdefault(key, []).append(row)
    removed = []
    for group_ in groups.values():
        if len(group_) < 2:
            continue
        winner = max(group_, key=lambda row: _key_rank(row["unique_key"], row["id"]))
        for row in group_:
            if row["id"] != winner["id"]:
                removed.append(row["id"])
    for row_id in removed:
        conn.execute("DELETE FROM shifts WHERE id = ?", (row_id,))
    return len(removed)


def _write_shifts(conn: sqlite3.Connection, shifts: list[dict]) -> None:
    for shift in shifts:
        breaks = shift.get("breaks") or []
        conn.execute(
            """
            INSERT INTO shifts (
                date, start_minutes, end_minutes, break_minutes, total_minutes,
                store, store_code, department, department_code, department_id, breaks_json, unique_key, hour_code_id, present
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(unique_key) DO UPDATE SET
                date = excluded.date,
                start_minutes = excluded.start_minutes,
                end_minutes = excluded.end_minutes,
                break_minutes = excluded.break_minutes,
                total_minutes = excluded.total_minutes,
                store = excluded.store,
                store_code = CASE
                    WHEN excluded.store_code != '' THEN excluded.store_code
                    ELSE shifts.store_code
                END,
                department = excluded.department,
                department_code = CASE
                    WHEN excluded.department_code != '' THEN excluded.department_code
                    ELSE shifts.department_code
                END,
                department_id = excluded.department_id,
                breaks_json = excluded.breaks_json,
                hour_code_id = COALESCE(excluded.hour_code_id, shifts.hour_code_id),
                present = COALESCE(excluded.present, shifts.present)
            """,
            (
                shift["date"].isoformat(),
                int(shift["start_minutes"]),
                int(shift["end_minutes"]),
                int(shift.get("break_minutes") or 0),
                int(shift.get("total_minutes") or 0),
                shift.get("store") or "",
                shift.get("store_code") or "",
                shift.get("department") or "",
                shift.get("department_code") or "",
                shift.get("department_id"),
                json.dumps(breaks),
                shift["unique_key"],
                shift.get("hour_code_id"),
                shift.get("present"),
            ),
        )


def all_shifts() -> list[dict]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM shifts ORDER BY date, start_minutes, id").fetchall()
    return [_shift_dict(row) for row in _without_duplicate_times(rows)]


def shifts_between(first_day: date, last_day: date) -> list[dict]:
    with connection() as conn:
        rows = conn.execute(
            "SELECT * FROM shifts WHERE date >= ? AND date <= ? ORDER BY date, start_minutes, id",
            (first_day.isoformat(), last_day.isoformat()),
        ).fetchall()
    return [_shift_dict(row) for row in _without_duplicate_times(rows)]


def _without_duplicate_times(rows: list) -> list:
    """Read path. The hours are right even when the cleanup has not run yet."""
    chosen = {}
    for row in rows:
        key = (row["date"], row["start_minutes"], row["end_minutes"])
        current = chosen.get(key)
        if current is None or _key_rank(row["unique_key"], row["id"]) >= _key_rank(
            current["unique_key"], current["id"]
        ):
            chosen[key] = row
    return sorted(chosen.values(), key=lambda row: (row["date"], row["start_minutes"], row["id"]))


def _shift_dict(row: sqlite3.Row) -> dict:
    return {
        "date": date.fromisoformat(row["date"]),
        "start_minutes": row["start_minutes"],
        "end_minutes": row["end_minutes"],
        "break_minutes": row["break_minutes"],
        "total_minutes": row["total_minutes"],
        "store": row["store"] or "",
        "store_code": row["store_code"] or "",
        "department": row["department"] or "",
        "department_code": row["department_code"] or "",
        "department_id": row["department_id"],
        "breaks": _breaks(row["breaks_json"]),
        "unique_key": row["unique_key"],
        "hour_code_id": row["hour_code_id"],
        "present": row["present"],
    }


def replace_leave_of_years(years: list[int], leaves: list[dict]) -> None:
    """Replace the leave of these years and keep other years.

    The answer for a leave year is the complete list of that year. What is no longer in
    it was withdrawn, and should leave the calendar too.
    """
    with connection() as conn:
        for year in years:
            conn.execute(
                "DELETE FROM leave WHERE first_day >= ? AND first_day <= ?",
                (f"{year:04d}-01-01", f"{year:04d}-12-31"),
            )
        for leave in leaves:
            conn.execute(
                """
                INSERT INTO leave (
                    first_day, last_day, code, description, unique_key,
                    from_minutes, to_minutes, partial, memo, kind, requested,
                    duration_minutes
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(unique_key) DO UPDATE SET
                    first_day = excluded.first_day,
                    last_day = excluded.last_day,
                    code = excluded.code,
                    description = excluded.description,
                    from_minutes = excluded.from_minutes,
                    to_minutes = excluded.to_minutes,
                    partial = excluded.partial,
                    memo = excluded.memo,
                    kind = excluded.kind,
                    requested = excluded.requested,
                    duration_minutes = excluded.duration_minutes
                """,
                (
                    leave["first_day"].isoformat(),
                    leave["last_day"].isoformat(),
                    leave.get("code") or "",
                    leave.get("description") or "",
                    leave["unique_key"],
                    leave.get("from_minutes"),
                    leave.get("to_minutes"),
                    1 if leave.get("partial") else 0,
                    leave.get("memo") or "",
                    leave.get("kind") or "",
                    1 if leave.get("requested") else 0,
                    leave.get("duration_minutes"),
                ),
            )


def _leave_dict(row: sqlite3.Row) -> dict:
    from ics import leave_title

    leave = {
        "first_day": date.fromisoformat(row["first_day"]),
        "last_day": date.fromisoformat(row["last_day"]),
        "code": row["code"] or "",
        "description": row["description"] or "",
        "unique_key": row["unique_key"],
        "from_minutes": row["from_minutes"],
        "to_minutes": row["to_minutes"],
        "partial": bool(row["partial"]),
        "memo": row["memo"] or "",
        "kind": row["kind"] or "",
        "requested": bool(row["requested"]),
        "duration_minutes": row["duration_minutes"],
    }
    leave["title"] = leave_title(leave)
    return leave


def all_leave() -> list[dict]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM leave ORDER BY first_day").fetchall()
    return [_leave_dict(row) for row in rows]


def save_summary(summary: dict) -> None:
    time_balance = summary.get("time_balance_minutes")
    with connection() as conn:
        conn.execute(
            """
            INSERT INTO period_summary (
                period_id, name, first_day, last_day, year, realized_minutes,
                compensation_minutes, time_balance_minutes, leave_minutes, surcharges,
                manus_begin_minutes, manus_end_minutes,
                closed, weeks, balances, fetched
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(period_id) DO UPDATE SET
                name = excluded.name,
                first_day = excluded.first_day,
                last_day = excluded.last_day,
                year = excluded.year,
                realized_minutes = excluded.realized_minutes,
                compensation_minutes = excluded.compensation_minutes,
                time_balance_minutes = excluded.time_balance_minutes,
                leave_minutes = excluded.leave_minutes,
                surcharges = excluded.surcharges,
                manus_begin_minutes = excluded.manus_begin_minutes,
                manus_end_minutes = excluded.manus_end_minutes,
                closed = excluded.closed,
                weeks = excluded.weeks,
                balances = excluded.balances,
                fetched = excluded.fetched
            """,
            (
                int(summary["period_id"]),
                summary.get("name") or "",
                summary["first_day"].isoformat() if summary.get("first_day") else None,
                summary["last_day"].isoformat() if summary.get("last_day") else None,
                summary.get("year"),
                summary.get("realized_minutes") or 0,
                summary.get("compensation_minutes") or 0,
                time_balance,
                summary.get("leave_minutes") or 0,
                summary.get("surcharges"),
                summary.get("manus_begin_minutes"),
                summary.get("manus_end_minutes"),
                None if summary.get("closed") is None else int(bool(summary["closed"])),
                json.dumps(summary.get("weeks") or [], ensure_ascii=False),
                json.dumps(summary.get("balances") or [], ensure_ascii=False),
                datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            ),
        )


def all_summaries() -> list[dict]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM period_summary ORDER BY first_day").fetchall()
    out = []
    for row in rows:
        out.append({
            "period_id": row["period_id"],
            "name": row["name"] or "",
            "first_day": _date(row["first_day"]),
            "last_day": _date(row["last_day"]),
            "year": row["year"],
            "realized_minutes": row["realized_minutes"] or 0,
            "compensation_minutes": row["compensation_minutes"] or 0,
            "time_balance_minutes": row["time_balance_minutes"],
            "leave_minutes": row["leave_minutes"] or 0,
            "surcharges": row["surcharges"],
            "manus_begin_minutes": row["manus_begin_minutes"],
            "manus_end_minutes": row["manus_end_minutes"],
            "closed": None if row["closed"] is None else bool(row["closed"]),
            "weeks": _json_list(row["weeks"]),
            "balances": _json_list(row["balances"]),
            "fetched": row["fetched"],
        })
    return out


def _json_list(raw) -> list:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def mark_upcoming_periods(closed_until: date) -> None:
    """A period without a flag that ends after the last closed period is a forecast."""
    with connection() as conn:
        conn.execute(
            "UPDATE period_summary SET closed = 0 WHERE closed IS NULL AND last_day > ?",
            (closed_until.isoformat(),),
        )


def save_leave_balance(balance: dict) -> None:
    """The MyManus balance as a whole, with the moment it was fetched."""
    meta_set("leave_balance", json.dumps(balance, ensure_ascii=False))
    meta_set("leave_balance_fetched", datetime.now(timezone.utc).replace(microsecond=0).isoformat())


def read_leave_balance() -> dict | None:
    raw = meta_get("leave_balance")
    if not raw:
        return None
    try:
        balance = json.loads(raw)
    except ValueError:
        return None
    return balance if isinstance(balance, dict) else None


def clear_leave_balance() -> None:
    meta_set("leave_balance", None)
    meta_set("leave_balance_fetched", None)


def read_leave_days() -> dict:
    """The hours per day of leave from the schedule: {"days": {date: minutes}, "done":
    [week]}.
    """
    try:
        data = json.loads(meta_get("leave_days") or "")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        data = {}
    return {"days": dict(data.get("days") or {}), "done": list(data.get("done") or [])}


def save_leave_days(days: dict, done: list[str]) -> None:
    meta_set("leave_days", json.dumps({"days": days, "done": sorted(set(done))}, ensure_ascii=False))


def read_secret() -> dict:
    if not os.path.exists(SECRET_PATH):
        return {}
    try:
        with open(SECRET_PATH, encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def write_file_0600(path: str, text: str) -> None:
    """Write a secret file that has mode 0600 from the moment it is created.

    open() followed by chmod leaves the file readable for others for a moment. os.open
    sets the mode on creation. A file that already existed would keep its old mode;
    fchmod corrects that before the content is written.
    """
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(text)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def write_secret(username: str, password: str | None, company: str) -> None:
    """The login for MyManus. Password None keeps the existing one.

    The file is in /data and not in the repository. A Home Assistant backup includes
    /data, so also this file.
    """
    if password is None:
        password = read_secret().get("password") or ""
    content = {"company": company, "username": username, "password": password}
    write_file_0600(SECRET_PATH, json.dumps(content))


def company() -> str:
    """The company name in the address of MyManus."""
    return str(read_secret().get("company") or "").strip()


def credentials() -> tuple[str, str, str]:
    """(username, password, source), where source is app or none.

    Incomplete does not count. A file from before 2.1.0 has no company name: that was in
    the add-on options, and Home Assistant removed it from there.
    """
    secret = read_secret()
    name = str(secret.get("username") or "").strip()
    password = str(secret.get("password") or "")
    if name and password and company():
        return name, password, "app"
    return "", "", "none"


DEFAULT_SYNC_HOURS = 4
DEFAULT_MONTHS_BACK = 2
DEFAULT_WEEKS_AHEAD = 5
MAX_MONTHS_BACK = 12
MAX_WEEKS_AHEAD = 26


def _whole(raw, default: int, low: int, high: int) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return min(high, max(low, value))


def sync_hours() -> int:
    """Hours between two automatic syncs. A setting in the app, 4 by default."""
    return _whole(meta_get("sync_hours"), DEFAULT_SYNC_HOURS, 1, 168)


def window() -> tuple[int, int]:
    """(months back, weeks ahead) that count when fetching and in the calendars."""
    return (
        _whole(meta_get("window_months_back"), DEFAULT_MONTHS_BACK, 0, MAX_MONTHS_BACK),
        _whole(meta_get("window_weeks_ahead"), DEFAULT_WEEKS_AHEAD, 1, MAX_WEEKS_AHEAD),
    )


def sync_range(today: date) -> tuple[date, date]:
    """The window as dates, with the settings of this installation."""
    from dates import range_around

    months, weeks = window()
    return range_around(today, months, weeks)


def set_sync(hours: int, months: int, weeks: int) -> None:
    meta_set("sync_hours", str(int(hours)))
    meta_set("window_months_back", str(int(months)))
    meta_set("window_weeks_ahead", str(int(weeks)))


def clear_sync() -> None:
    """Back to the default: 4 hours, 2 months back and 5 weeks ahead."""
    for key in ("sync_hours", "window_months_back", "window_weeks_ahead"):
        meta_set(key, None)


def read_alarm_rules() -> list[dict]:
    """The alarm rules (branch, hour codes, start time, alarm). Empty when none are set."""
    try:
        listing = json.loads(meta_get("alarm_rules") or "[]")
    except ValueError:
        return []
    out = []
    for rule in listing if isinstance(listing, list) else []:
        try:
            codes = rule.get("hour_codes")
            if codes is None:  # rules from 1.18.0 had exactly one hour code
                codes = [rule["hour_code"]]
            codes = [str(c) for c in codes]
            if not codes:
                continue
            out.append({
                "branch": str(rule["branch"]), "hour_codes": codes,
                "begin": int(rule["begin"]), "alarm": int(rule["alarm"]),
            })
        except (KeyError, TypeError, ValueError):
            continue
    return out


def branches_in_schedule() -> list[dict]:
    """The branches where you have shifts (name and code), for the list in an alarm
    rule.
    """
    with connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT store, store_code FROM shifts "
            "WHERE (store IS NOT NULL AND store <> '') OR (store_code IS NOT NULL AND store_code <> '') "
            "ORDER BY store, store_code"
        ).fetchall()
    out, seen = [], set()
    for name, code in rows:
        name, code = (name or "").strip(), str(code or "").strip()
        value = name or code
        if value.casefold() in seen:
            continue
        seen.add(value.casefold())
        out.append({"value": value, "text": f"{name} ({code})" if name and code else value})
    return out


def write_alarm_rules(rules: list[dict]) -> None:
    meta_set("alarm_rules", json.dumps(rules, ensure_ascii=False) if rules else None)


def reminder_hours() -> int:
    """Hours before the shift that the reminder goes off. Two by default."""
    raw = meta_get("reminder_hours")
    if raw is None or raw == "":
        return 2
    try:
        hours = int(raw)
    except ValueError:
        return 2
    return min(48, max(0, hours))


def icloud_title() -> str | None:
    """The template for the title of a shift in the calendar. Empty: the old title."""
    return (meta_get("icloud_title") or "").strip() or None


def set_icloud_title(template: str | None) -> None:
    meta_set("icloud_title", (template or "").strip())


def set_reminder_hours(hours: int) -> None:
    meta_set("reminder_hours", str(int(hours)))


def read_icloud() -> dict:
    """iCloud settings from /data. Without a file everything is off.

    Href, ETag, ctag, sync-token and a hash of the last written events are not read.
    Whether an event exists is only decided by the calendar at Apple at the moment of
    the sync.
    """
    raw = _read_json(ICLOUD_PATH)
    return {
        "email": str(raw.get("email") or "").strip(),
        "password": str(raw.get("password") or ""),
        "enabled": bool(raw.get("enabled")),
        "calendar_url": str(raw.get("calendar_url") or ""),
        "calendar_name": str(raw.get("calendar_name") or ""),
        "marker": str(raw.get("marker") or ""),
    }


def write_icloud(change: dict) -> None:
    """Save the iCloud settings, mode 0600, never in the repository.

    Password None keeps the existing one. The marker is chosen once: the UIDs in the
    shared calendar depend on it. Another e-mail address belongs to another account, so
    the chosen calendar is dropped.
    """
    import secrets

    existing = read_icloud()
    password = change.get("password", None)
    if password is None:
        password = existing["password"]
    email = str(change.get("email", existing["email"]) or "").strip()
    marker = existing["marker"] or secrets.token_hex(8)
    if "marker" in change and str(change.get("marker") or "").strip():
        # An empty file may adopt the marker from the calendar. Otherwise the next sync
        # adds a second series next to the existing shifts.
        marker = str(change["marker"]).strip()
    # Another Apple ID belongs to another account. The previous choice is only dropped
    # when this call does not provide a calendar itself. Otherwise the first save, with
    # e-mail and calendar together, would lose the calendar.
    if email != existing["email"] and "calendar_url" not in change:
        calendar_url = ""
        calendar_name = ""
    else:
        calendar_url = str(change.get("calendar_url", existing["calendar_url"]) or "")
        calendar_name = str(change.get("calendar_name", existing["calendar_name"]) or "")
    content = {
        "email": email,
        "password": password or "",
        "enabled": bool(change.get("enabled", existing["enabled"])),
        "calendar_url": calendar_url,
        "calendar_name": calendar_name,
        "marker": marker,
    }
    if content["email"] != existing["email"]:
        meta_set("icloud_previous", None)
    write_file_0600(ICLOUD_PATH, json.dumps(content))


def _read_json(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def set_icloud_calendars(calendars: list[dict]) -> None:
    meta_set("icloud_calendars", json.dumps(calendars))


def read_icloud_calendars() -> list[dict]:
    raw = meta_get("icloud_calendars")
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "")
        name = str(item.get("name") or "")
        if url and name:
            out.append({"url": url, "name": name, "label": str(item.get("label") or name)})
    return out


def set_icloud_status(report: str | None = None, error: str | None = None, latest: str | None = None) -> None:
    if latest is not None:
        meta_set("icloud_last", latest)
    if report is not None:
        meta_set("icloud_result", report)
    if error is not None:
        meta_set("icloud_error", error)


def read_icloud_status() -> dict:
    return {
        "latest": meta_get("icloud_last") or "",
        "report": meta_get("icloud_result") or "",
        "error": meta_get("icloud_error") or "",
    }


def disconnect_icloud() -> None:
    """Remove the Apple ID, app password and iCloud settings. The marker stays,
    otherwise duplicates appear.
    """
    existing = read_icloud()
    content = {
        "email": "",
        "password": "",
        "enabled": False,
        "calendar_url": "",
        "calendar_name": "",
        "marker": existing["marker"],
    }
    meta_set("icloud_calendars", None)
    meta_set("icloud_previous", None)
    # A new connection starts with the default iCloud settings. The hour codes stay:
    # they also apply to the schedule page. So do the title and the leave choice: they
    # apply to every calendar, including the one in Home Assistant.
    for key in ("reminder_hours", "icloud_last", "icloud_result", "icloud_error"):
        meta_set(key, None)
    write_file_0600(ICLOUD_PATH, json.dumps(content))


def set_previous_calendar(url: str, name: str) -> None:
    if not url:
        meta_set("icloud_previous", None)
        return
    meta_set("icloud_previous", json.dumps({"url": url, "name": name}))


# --- Hour codes -----------------------------------------------------------

def set_hour_codes(codes: list[dict]) -> None:
    """The list from MyManus. Earlier codes that are no longer in it stay."""
    with connection() as conn:
        for c in codes:
            conn.execute(
                "INSERT OR REPLACE INTO hour_codes (id, code, name, present) VALUES (?, ?, ?, ?)",
                (int(c["id"]), c.get("code") or "", c.get("name") or "", 1 if c.get("present") else 0),
            )


def hour_code_choices() -> dict[int, bool]:
    with connection() as conn:
        return {r["id"]: bool(r["show"]) for r in conn.execute("SELECT id, show FROM hour_code_choice")}


def read_hour_codes() -> list[dict]:
    """All codes, with whether the shift is shown by default, the user's own choice and
    whether it is used.
    """
    with connection() as conn:
        rows = conn.execute("SELECT id, code, name, present FROM hour_codes ORDER BY code, id").fetchall()
        used = {r[0] for r in conn.execute("SELECT DISTINCT hour_code_id FROM shifts WHERE hour_code_id IS NOT NULL")}
    choices = hour_code_choices()
    out = []
    for r in rows:
        default = bool(r["present"])
        show = choices.get(r["id"], default)
        out.append({
            "id": r["id"], "code": r["code"], "name": r["name"],
            "default": default, "show": show, "used": r["id"] in used,
        })
    return out


def set_hour_code_choices(choices: dict[int, bool]) -> None:
    """Only store what differs from the MyManus default."""
    with connection() as conn:
        default = {r["id"]: bool(r["present"]) for r in conn.execute("SELECT id, present FROM hour_codes")}
        for code_id, show in choices.items():
            if code_id in default and default[code_id] != show:
                conn.execute("INSERT OR REPLACE INTO hour_code_choice (id, show) VALUES (?, ?)", (code_id, 1 if show else 0))
            else:
                conn.execute("DELETE FROM hour_code_choice WHERE id = ?", (code_id,))


def clear_hour_code_choices() -> None:
    with connection() as conn:
        conn.execute("DELETE FROM hour_code_choice")


def leave_to_calendar() -> bool:
    """Off by default: leave is in the calendar of the app, not in the iCloud calendar."""
    return (meta_get("leave_to_calendar") or "0") == "1"


# --- Home Assistant calendar ----------------------------------------------

def ha_default_name() -> str:
    """"Werk" plus the company name from the MyManus address, for example "Werk
    Voorbeeld".
    """
    name = company()
    return f"Werk {name[:1].upper()}{name[1:]}" if name else "Werk"


def read_ha() -> dict:
    """Settings of the Home Assistant calendar. On by default."""
    return {
        "enabled": (meta_get("ha_enabled") or "1") == "1",
        "entity": (meta_get("ha_entity") or "").strip(),
        "name": (meta_get("ha_name") or "").strip(),
        "calendar_name": (meta_get("ha_calendar_name") or "").strip(),
        "marker": (meta_get("ha_marker") or "").strip(),
    }


def write_ha(change: dict) -> None:
    """Save the choices. The marker is chosen once, like for iCloud."""
    import secrets

    if "enabled" in change:
        meta_set("ha_enabled", "1" if change["enabled"] else "0")
    if "entity" in change:
        meta_set("ha_entity", str(change["entity"] or "").strip() or None)
    if "name" in change:
        meta_set("ha_name", str(change["name"] or "").strip() or None)
    if "calendar_name" in change:
        meta_set("ha_calendar_name", str(change["calendar_name"] or "").strip() or None)
    if "marker" in change and str(change["marker"] or "").strip():
        meta_set("ha_marker", str(change["marker"]).strip())
    elif not (meta_get("ha_marker") or "").strip():
        meta_set("ha_marker", secrets.token_hex(8))


def set_ha_status(report: str = "", error: str = "", latest: str | None = None) -> None:
    meta_set("ha_result", report or None)
    meta_set("ha_error", error or None)
    if latest:
        meta_set("ha_last", latest)


def read_ha_status() -> dict:
    return {
        "latest": meta_get("ha_last") or "",
        "report": meta_get("ha_result") or "",
        "error": meta_get("ha_error") or "",
    }


def mark_hour_codes() -> bool:
    return (meta_get("mark_hour_codes") or "1") != "0"


def visible_shifts(shifts: list[dict]) -> list[dict]:
    """Hide shifts whose hour code does not count as present, unless the user turned
    them on.

    Only the code decides. The default comes from the list `presenceCodes` of MyManus,
    with the user's own choice on top. A shift without a code, or with a code that is
    not in the list, stays visible.
    """
    choices = hour_code_choices()
    with connection() as conn:
        default = {r["id"]: bool(r["present"]) for r in conn.execute("SELECT id, present FROM hour_codes")}
    out = []
    for d in shifts:
        cid = d.get("hour_code_id")
        if cid is None:
            show = True
        elif cid in choices:
            show = choices[cid]
        else:
            # A code that MyManus does not mention (any more) stays visible.
            show = default.get(cid, True)
        if show:
            out.append(d)
    return out


def deviating_hour_codes() -> set[int]:
    """Codes that MyManus does not see as presence. When shown they get a mark."""
    with connection() as conn:
        return {r["id"] for r in conn.execute("SELECT id FROM hour_codes WHERE present = 0")}


# --- Holidays -------------------------------------------------------------

def replace_holidays(first_day: date, last_day: date, dates: list[date]) -> None:
    """The holidays of this fetched week are the complete set for those days."""
    with connection() as conn:
        conn.execute("DELETE FROM holidays WHERE date >= ? AND date <= ?", (first_day.isoformat(), last_day.isoformat()))
        for d in dates:
            conn.execute("INSERT OR IGNORE INTO holidays (date) VALUES (?)", (d.isoformat(),))


def replace_colleagues(first_day: date, last_day: date, rows: list[dict]) -> None:
    """Who works with the user in this fetched week."""
    with connection() as conn:
        conn.execute("DELETE FROM colleagues WHERE date >= ? AND date <= ?", (first_day.isoformat(), last_day.isoformat()))
        conn.executemany(
            "INSERT INTO colleagues (date, person, name, function, start_minutes, end_minutes) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (r["date"].isoformat(), r["person"], r["name"], r["function"], r["start_minutes"], r["end_minutes"])
                for r in rows
            ],
        )


def all_colleagues() -> dict[date, list[dict]]:
    out: dict[date, list[dict]] = {}
    with connection() as conn:
        for r in conn.execute(
            "SELECT colleagues.*, photos.version AS photo FROM colleagues LEFT JOIN photos USING (person) "
            "ORDER BY date, start_minutes, end_minutes, name"
        ):
            out.setdefault(date.fromisoformat(r["date"]), []).append({
                key: r[key] for key in ("person", "photo", "name", "function", "start_minutes", "end_minutes")})
    return out


def save_photos(photos: dict[str, bytes | None]) -> None:
    """The latest photo per colleague. None: MyManus has none (any more)."""
    with connection() as conn:
        for person, image in photos.items():
            if image is None:
                conn.execute("DELETE FROM photos WHERE person = ?", (person,))
            else:
                conn.execute(
                    "INSERT OR REPLACE INTO photos (person, version, image) VALUES (?, ?, ?)",
                    (person, hashlib.sha256(image).hexdigest()[:12], image),
                )
        conn.execute("DELETE FROM photos WHERE person NOT IN (SELECT person FROM colleagues)")


def read_photo(person: str) -> bytes | None:
    with connection() as conn:
        row = conn.execute("SELECT image FROM photos WHERE person = ?", (person,)).fetchone()
    return row["image"] if row else None


def function_names() -> dict[str, str]:
    """What the user calls the function codes of colleagues: {"XY": "Name"}."""
    try:
        names = json.loads(meta_get("function_names") or "{}")
    except ValueError:
        return {}
    return names if isinstance(names, dict) else {}


def function_codes() -> list[str]:
    """Every function code in the stored schedules."""
    with connection() as conn:
        return [r[0] for r in conn.execute(
            "SELECT DISTINCT function FROM colleagues WHERE function <> '' ORDER BY function")]


def set_function_names(names: dict[str, str]) -> None:
    meta_set("function_names", json.dumps(names, ensure_ascii=False) if names else None)


def all_holidays() -> set[date]:
    with connection() as conn:
        return {date.fromisoformat(r["date"]) for r in conn.execute("SELECT date FROM holidays")}
