"""SQLite in /data, zodat een periode die MyManus niet meer teruggeeft blijft staan.

Een afgesloten periode verandert niet meer, dus die halen we één keer op.
De nieuwste nog een keer: die kan net dicht zijn gegaan. Een opnieuw
opgehaalde week vervangt wél die week: een gewijzigde dienst hoort te
verschuiven, geen tweede afspraak te worden.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, timezone

import migrations


DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "data"))
DB_PATH = os.path.join(DATA_DIR, "rooster.db")
SECRET_PATH = os.path.join(DATA_DIR, "geheim.json")
ICLOUD_PATH = os.path.join(DATA_DIR, "icloud.json")

# The add-on options keep their Dutch keys: Home Assistant drops options it does
# not find in config.yaml, so renaming them would empty everyone's login.
OPTION_USERNAME = "gebruikersnaam"
OPTION_PASSWORD = "wachtwoord"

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
        # Een bestaande installatie heeft de deeltijd-kolommen nog niet.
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
        # Codes horen bij de notitie van de agenda. Een bestaande database
        # heeft de kolommen nog niet; de namen blijven bruikbaar zonder code.
        shift_columns = {row[1] for row in conn.execute("PRAGMA table_info(shifts)")}
        if "store_code" not in shift_columns:
            conn.execute("ALTER TABLE shifts ADD COLUMN store_code TEXT")
        if "department_code" not in shift_columns:
            conn.execute("ALTER TABLE shifts ADD COLUMN department_code TEXT")
        # Uurcode en isPresence uit MyManus. Leeg bij oudere rijen.
        if "hour_code_id" not in shift_columns:
            conn.execute("ALTER TABLE shifts ADD COLUMN hour_code_id INTEGER")
        if "present" not in shift_columns:
            conn.execute("ALTER TABLE shifts ADD COLUMN present INTEGER")
        # Begin- en eindsaldo uit MyManus, los van onze telling. Een
        # installatie van vóór 1.5.0 heeft de kolommen nog niet.
        period_columns = {row[1] for row in conn.execute("PRAGMA table_info(period_summary)")}
        if "manus_begin_minutes" not in period_columns:
            conn.execute("ALTER TABLE period_summary ADD COLUMN manus_begin_minutes REAL")
        if "manus_end_minutes" not in period_columns:
            conn.execute("ALTER TABLE period_summary ADD COLUMN manus_end_minutes REAL")
        for column, kind in (("closed", "INTEGER"), ("weeks", "TEXT"), ("balances", "TEXT"), ("fetched", "TEXT")):
            if column not in period_columns:
                conn.execute(f"ALTER TABLE period_summary ADD COLUMN {column} {kind}")
        # Een periode van vóór 1.15.0 heeft geen vlag. Eindigt hij nog niet, dan
        # is het een verwachting (de lopende of een komende periode), geen
        # afgesloten overzicht.
        conn.execute(
            "UPDATE period_summary SET closed = 0 WHERE closed IS NULL AND last_day > ?",
            (date.today().isoformat(),),
        )
        # Elke start, niet eenmalig: een sync van vóór deze versie kan de
        # dubbele rijen al hebben gezet, en een latere start moet ze ook
        # weghalen als ze tussendoor terugkomen.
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
    """De week die net is opgehaald is de hele verzameling voor die dagen.

    Wissen op datum, niet op sleutel. De sleutel van vóór 1.3.0 zit de
    tijden in de UID; daarna het id uit MyManus. Op sleutel bijwerken liet
    de oude rij staan, en die telde nog een keer mee.
    """
    with connection() as conn:
        conn.execute("DELETE FROM shifts WHERE date >= ? AND date <= ?", (first_day.isoformat(), last_day.isoformat()))
        _write_shifts(conn, shifts)
        _clear_duplicate_times(conn, first_day.isoformat(), last_day.isoformat())


def save_shifts(shifts: list[dict]) -> None:
    """Zet diensten erbij of werk ze bij, zonder andere dagen te wissen.

    Bedoeld voor de upcoming-lijst, die maar een paar dagen dekt en de rest
    van de geschiedenis met rust moet laten. Dezelfde kloktijd op dezelfde
    dag vervangt wel de rij die er al stond, ook als upcoming een ander id
    gebruikt dan het weekrooster. Anders telt die dienst twee keer.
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
    """Upcoming heeft vaak geen winkel- of afdelingscode. Die van de week blijft."""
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


def remove_duplicate_shifts() -> int:
    """Haal rijen weg die dezelfde dag en dezelfde kloktijd zijn.

    Aanroepen bij het starten. Een database van vóór de reparatie heeft de
    oude en de nieuwe sleutel allebei, en het maandscherm telde ze samen.
    """
    with connection() as conn:
        return _clear_duplicate_times(conn)


def _key_rank(unique_key: str, row_id: int) -> tuple:
    """Het id uit MyManus blijft stabiel als de tijd schuift. Dat wint.

    De oude sleutel heeft de tijden in de naam. Die rij is het restant.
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
    """Leespad. De uren kloppen ook als de opruiming nog niet gedraaid heeft."""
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
    """Verlof van deze jaren vervangen, andere jaren laten staan.

    Een verlofjaren-antwoord is de volledige lijst van dat jaar. Wat er niet
    meer in staat, is ingetrokken en hoort ook uit de agenda.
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
            "weeks": _json_listing(row["weeks"]),
            "balances": _json_listing(row["balances"]),
            "fetched": row["fetched"],
        })
    return out


def _json_listing(raw) -> list:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def mark_upcoming_periods(closed_until: date) -> None:
    """Een periode zonder vlag die na de laatst afgesloten periode eindigt, is een verwachting."""
    with connection() as conn:
        conn.execute(
            "UPDATE period_summary SET closed = 0 WHERE closed IS NULL AND last_day > ?",
            (closed_until.isoformat(),),
        )


def closed_summaries() -> list[dict]:
    """Alleen periodes die MyManus heeft afgesloten.

    Een lopende of komende periode is een verwachting uit het rooster en geen
    definitief overzicht. Een rij van vóór 1.15.0 heeft nog geen vlag en telt
    als afgesloten tot de sync haar opnieuw ophaalt.
    """
    return [s for s in all_summaries() if s.get("closed") is not False]


def save_leave_balance(balance: dict) -> None:
    """Het saldo van MyManus als één geheel, met het moment van ophalen."""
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
    """De uren per verlofdag uit het rooster: {"dagen": {datum: minuten}, "klaar": [week]}."""
    try:
        data = json.loads(meta_get("leave_days") or "")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        data = {}
    return {"days": dict(data.get("days") or {}), "done": list(data.get("done") or [])}


def save_leave_days(days: dict, done: list[str]) -> None:
    meta_set("leave_days", json.dumps({"days": days, "done": sorted(set(done))}, ensure_ascii=False))


def clear_leave_days() -> None:
    meta_set("leave_days", None)


def read_options() -> dict:
    path = os.path.join(DATA_DIR, "options.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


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
    """Schrijf een geheim bestand dat vanaf het aanmaken mode 0600 heeft.

    open() gevolgd door chmod laat het bestand heel even leesbaar voor
    anderen. os.open zet de mode bij het aanmaken. Een bestand dat er al
    stond houdt anders zijn oude mode; fchmod corrigeert die vóór de inhoud.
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


def write_secret(username: str, password: str | None) -> None:
    """Wachtwoord None laat het bestaande staan. Een leeg wachtwoord wist het.

    Het bestand staat in /data en niet in de repository. De add-onopties
    winnen als die zijn ingevuld; dit is de route zonder herstart. Een
    Home Assistant-backup neemt /data mee, dus ook dit bestand.
    """
    existing = read_secret()
    if password is None:
        password = existing.get("password") or ""
    content = {"username": username, "password": password}
    write_file_0600(SECRET_PATH, json.dumps(content))


def credentials() -> tuple[str, str, str]:
    """(gebruikersnaam, wachtwoord, bron) waarbij bron addon, app of geen is.

    Zijn de add-onopties ingevuld, dan gelden die. Anders wat op de
    instellingenpagina is opgeslagen. Een half ingevuld paar telt niet:
    inloggen met alleen een gebruikersnaam heeft geen zin.
    """
    options = read_options()
    name = str(options.get(OPTION_USERNAME) or "").strip()
    password = str(options.get(OPTION_PASSWORD) or "")
    if name and password:
        return name, password, "addon"
    secret = read_secret()
    name = str(secret.get("username") or "").strip()
    password = str(secret.get("password") or "")
    if name and password:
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
    """Uren tussen twee automatische keren ophalen. Instelling in de app, standaard 4."""
    return _whole(meta_get("sync_hours"), DEFAULT_SYNC_HOURS, 1, 168)


def window() -> tuple[int, int]:
    """(maanden terug, weken vooruit) dat bij het ophalen en in de agenda's meetelt."""
    return (
        _whole(meta_get("window_months_back"), DEFAULT_MONTHS_BACK, 0, MAX_MONTHS_BACK),
        _whole(meta_get("window_weeks_ahead"), DEFAULT_WEEKS_AHEAD, 1, MAX_WEEKS_AHEAD),
    )


def sync_range(today: date) -> tuple[date, date]:
    """Het venster als datums, met de instellingen van deze installatie."""
    from dates import range_around

    months, weeks = window()
    return range_around(today, months, weeks)


def put_sync(hours: int, months: int, weeks: int) -> None:
    meta_set("sync_hours", str(int(hours)))
    meta_set("window_months_back", str(int(months)))
    meta_set("window_weeks_ahead", str(int(weeks)))


def clear_sync() -> None:
    """Terug naar de standaard: 4 uur, 2 maanden terug en 5 weken vooruit."""
    for key in ("sync_hours", "window_months_back", "window_weeks_ahead"):
        meta_set(key, None)


def read_alarm_rules() -> list[dict]:
    """De wekkerregels (filiaal, uurcode, begintijd, wekker). Leeg als je er geen hebt gezet."""
    try:
        listing = json.loads(meta_get("alarm_rules") or "[]")
    except ValueError:
        return []
    out = []
    for rule in listing if isinstance(listing, list) else []:
        try:
            codes = rule.get("hour_codes")
            if codes is None:  # regels uit 1.18.0 hadden precies één uurcode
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
    """De filialen waar je diensten hebt (naam en code), voor de keuzelijst bij een wekkerregel."""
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
    """Uren voor de dienst dat de herinnering afgaat. Standaard twee."""
    raw = meta_get("reminder_hours")
    if raw is None or raw == "":
        return 2
    try:
        hours = int(raw)
    except ValueError:
        return 2
    return min(48, max(0, hours))


def icloud_title() -> str | None:
    """Het sjabloon voor de titel van een dienst in de agenda. Leeg: de oude titel."""
    return (meta_get("icloud_title") or "").strip() or None


def put_icloud_title(template: str | None) -> None:
    meta_set("icloud_title", (template or "").strip())


def set_reminder_hours(hours: int) -> None:
    meta_set("reminder_hours", str(int(hours)))


def read_icloud() -> dict:
    """iCloud-instellingen uit /data. Zonder bestand is alles uit.

    Href, ETag, ctag, sync-token en een hash van de laatst geschreven
    afspraken worden niet gelezen. Of een afspraak bestaat, zegt alleen de
    agenda bij Apple op het moment van de sync.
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
    """Bewaar de iCloud-instellingen, mode 0600, nooit in de repository.

    wachtwoord None laat het bestaande staan. Het kenmerk wordt één keer
    gekozen: de UID's in de gedeelde agenda hangen daarvan af. Een ander
    e-mailadres hoort bij een ander account, dus de gekozen agenda vervalt.
    """
    import secrets

    existing = read_icloud()
    password = change.get("password", None)
    if password is None:
        password = existing["password"]
    email = str(change.get("email", existing["email"]) or "").strip()
    marker = existing["marker"] or secrets.token_hex(8)
    if "marker" in change and str(change.get("marker") or "").strip():
        # Een leeg bestand mag het kenmerk uit de agenda overnemen. Anders
        # zet de volgende sync een tweede reeks naast de bestaande diensten.
        marker = str(change["marker"]).strip()
    # Een ander Apple-id hoort bij een ander account. Alleen als deze
    # aanroep zelf geen agenda meegeeft, vervalt de vorige keuze. Anders
    # raakt de eerste keer opslaan — e-mail en agenda samen — de agenda kwijt.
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
        meta_set("icloud_previous_preview", None)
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


def put_icloud_calendars(calendars: list[dict]) -> None:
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


def put_icloud_status(report: str | None = None, error: str | None = None, latest: str | None = None) -> None:
    if latest is not None:
        meta_set("icloud_last", latest)
    if report is not None:
        meta_set("icloud_report", report)
    if error is not None:
        meta_set("icloud_error", error)


def read_icloud_status() -> dict:
    return {
        "latest": meta_get("icloud_last") or "",
        "report": meta_get("icloud_report") or "",
        "error": meta_get("icloud_error") or "",
    }


def disconnect_icloud() -> None:
    """Apple-id, app-wachtwoord en iCloud-instellingen weg. Het kenmerk blijft, anders ontstaan dubbelen."""
    existing = read_icloud()
    content = {
        "email": "",
        "password": "",
        "enabled": False,
        "calendar_url": "",
        "calendar_name": "",
        "marker": existing["marker"],
    }
    meta_set("icloud_previous_preview", None)
    meta_set("icloud_calendars", None)
    meta_set("icloud_previous", None)
    meta_set("icloud_concept", None)
    # De iCloud-instellingen beginnen bij een nieuwe koppeling weer op de standaard.
    # De uurcodes laten we staan: die gelden ook voor het tabblad Rooster. De titel
    # en de verlofkeuze ook: die gelden voor alle agenda's, ook die van Home Assistant.
    for key in ("reminder_hours", "icloud_last", "icloud_report", "icloud_error"):
        meta_set(key, None)
    write_file_0600(ICLOUD_PATH, json.dumps(content))


def read_icloud_concept() -> dict | None:
    """Wat je tijdens het instellen of wisselen van agenda al hebt gekozen. Nog niet in gebruik."""
    raw = meta_get("icloud_concept")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def put_icloud_concept(concept: dict | None) -> None:
    meta_set("icloud_concept", json.dumps(concept) if concept else None)


def put_previous_calendar(url: str, name: str) -> None:
    if not url:
        meta_set("icloud_previous", None)
        meta_set("icloud_previous_preview", None)
        return
    meta_set("icloud_previous", json.dumps({"url": url, "name": name}))
    meta_set("icloud_previous_preview", None)


def read_previous_calendar() -> dict | None:
    raw = meta_get("icloud_previous")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not data.get("url"):
        return None
    return {"url": str(data["url"]), "name": str(data.get("name") or "")}


def set_previous_preview(example: dict | None) -> None:
    if example is None:
        meta_set("icloud_previous_preview", None)
        return
    meta_set("icloud_previous_preview", json.dumps(example))


def read_previous_preview() -> dict | None:
    raw = meta_get("icloud_previous_preview")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def now_iso(now: datetime) -> str:
    return now.replace(microsecond=0).isoformat()


# --- Uurcodes -------------------------------------------------------------

def put_hour_codes(codes: list[dict]) -> None:
    """De lijst uit MyManus. Eerdere codes die er niet meer in staan blijven."""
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
    """Alle codes, met of de dienst standaard getoond wordt, de eigen keuze en of je ze gebruikt."""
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


def put_hour_code_choices(choices: dict[int, bool]) -> None:
    """Bewaar alleen wat afwijkt van de standaard uit MyManus."""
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
    """Standaard niet: verlof staat wel in de kalender van de app, niet in de iCloud-agenda."""
    return (meta_get("leave_to_calendar") or "0") == "1"


# --- Home Assistant-agenda -------------------------------------------------

def ha_default_name() -> str:
    """Werk plus de bedrijfsnaam uit het MyManus-adres, bijvoorbeeld "Werk Odido"."""
    company = str(read_options().get("tenant", "") or "").strip().strip("/")
    if not company:
        return "Werk"
    return f"Werk {company[:1].upper()}{company[1:]}"


def read_ha() -> dict:
    """Instellingen van de Home Assistant-agenda. Standaard aan."""
    return {
        "enabled": (meta_get("ha_enabled") or "1") == "1",
        "entity": (meta_get("ha_entity") or "").strip(),
        "name": (meta_get("ha_name") or "").strip(),
        "calendar_name": (meta_get("ha_calendar_name") or "").strip(),
        "marker": (meta_get("ha_marker") or "").strip(),
    }


def write_ha(change: dict) -> None:
    """Bewaar de keuzes. Het kenmerk wordt één keer gekozen, zoals bij iCloud."""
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


def put_ha_status(report: str = "", error: str = "", latest: str | None = None) -> None:
    meta_set("ha_report", report or None)
    meta_set("ha_error", error or None)
    if latest:
        meta_set("ha_last", latest)


def read_ha_status() -> dict:
    return {
        "latest": meta_get("ha_last") or "",
        "report": meta_get("ha_report") or "",
        "error": meta_get("ha_error") or "",
    }


def mark_hour_codes() -> bool:
    return (meta_get("mark_hour_codes") or "1") != "0"


def visible_shifts(shifts: list[dict]) -> list[dict]:
    """Verberg diensten waarvan de uurcode niet als aanwezig geldt, tenzij je ze zelf aanzet.

    Alleen de code beslist. De standaard komt uit de lijst `presenceCodes` van
    MyManus, met jouw eigen keuze erboven. Een dienst zonder code, of met een
    code die niet in de lijst staat, blijft zichtbaar.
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
            # Een code die MyManus niet (meer) noemt blijft zichtbaar.
            show = default.get(cid, True)
        if show:
            out.append(d)
    return out


def deviating_hour_codes() -> set[int]:
    """Codes die MyManus niet als aanwezigheid ziet. Getoond krijgen ze een markering."""
    with connection() as conn:
        return {r["id"] for r in conn.execute("SELECT id FROM hour_codes WHERE present = 0")}


# --- Feestdagen -----------------------------------------------------------

def replace_holidays(first_day: date, last_day: date, dates: list[date]) -> None:
    """De feestdagen van deze opgehaalde week zijn de hele verzameling voor die dagen."""
    with connection() as conn:
        conn.execute("DELETE FROM holidays WHERE date >= ? AND date <= ?", (first_day.isoformat(), last_day.isoformat()))
        for d in dates:
            conn.execute("INSERT OR IGNORE INTO holidays (date) VALUES (?)", (d.isoformat(),))


def all_holidays() -> set[date]:
    with connection() as conn:
        return {date.fromisoformat(r["date"]) for r in conn.execute("SELECT date FROM holidays")}
