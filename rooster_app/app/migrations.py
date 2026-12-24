"""One-time move of an existing installation to the English names of 1.19.0.

Up to 1.18.x every table, column, setting and stored JSON key was Dutch. The
data itself does not change: only the names do. A copy of the database is
written next to it first, so a failed or unwanted update can be undone.

Every step checks for itself whether it still has work to do. That way an
interrupted start simply continues the next time.

File names in /data stay as they are. Removing toegang.json is the documented
way to reset a password, and a missing file makes the app ask for a new one, so
that file must never be out of place, not even for a moment.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3

log = logging.getLogger(__name__)

BACKUP_NAME = "rooster-before-1.19.db"

_TABLES = {
    "feestdagen": "holidays",
    "uurcodes": "hour_codes",
    "uurcode_keuze": "hour_code_choice",
    "diensten": "shifts",
    "verlof": "leave",
    "periodesamenvatting": "period_summary",
}

# Per table, with the new table name. A very old database may miss columns;
# init_db adds those afterwards, under their new name.
_COLUMNS = {
    "meta": {"sleutel": "key", "waarde": "value"},
    "holidays": {"datum": "date"},
    "hour_codes": {"naam": "name", "aanwezig": "present"},
    "hour_code_choice": {"tonen": "show"},
    "shifts": {
        "datum": "date",
        "start_minuten": "start_minutes",
        "eind_minuten": "end_minutes",
        "pauze_minuten": "break_minutes",
        "totaal_minuten": "total_minutes",
        "winkel": "store",
        "winkel_code": "store_code",
        "afdeling": "department",
        "afdeling_code": "department_code",
        "afdeling_id": "department_id",
        "pauzes_json": "breaks_json",
        "uniek": "unique_key",
        "uurcode_id": "hour_code_id",
        "aanwezig": "present",
    },
    "leave": {
        "van": "first_day",
        "tot": "last_day",
        "omschrijving": "description",
        "uniek": "unique_key",
        "van_minuten": "from_minutes",
        "tot_minuten": "to_minutes",
        "gedeeltelijk": "partial",
        "soort": "kind",
        "aangevraagd": "requested",
        "uren_minuten": "duration_minutes",
    },
    "period_summary": {
        "periode_id": "period_id",
        "naam": "name",
        "van": "first_day",
        "tot": "last_day",
        "jaar": "year",
        "gerealiseerd_minuten": "realized_minutes",
        "compensatie_minuten": "compensation_minutes",
        "plusmin_minuten": "time_balance_minutes",
        "verlof_minuten": "leave_minutes",
        "toeslagen": "surcharges",
        "manus_begin_minuten": "manus_begin_minutes",
        "manus_eind_minuten": "manus_end_minutes",
        "afgesloten": "closed",
        "weken": "weeks",
        "saldi": "balances",
        "opgehaald": "fetched",
    },
}

_SETTINGS = {
    "alarm_uren": "reminder_hours",
    "extra_saldi": "extra_balances",
    "functie": "job_title",
    "ha_aan": "ha_enabled",
    "ha_agenda_naam": "ha_calendar_name",
    "ha_fout": "ha_error",
    "ha_kenmerk": "ha_marker",
    "ha_laatste": "ha_last",
    "ha_naam": "ha_name",
    "ha_verslag": "ha_report",
    "icloud_agendas": "icloud_calendars",
    "icloud_fout": "icloud_error",
    "icloud_laatste": "icloud_last",
    "icloud_titel": "icloud_title",
    "icloud_verslag": "icloud_report",
    "icloud_vorige": "icloud_previous",
    "laatste_fout": "last_error",
    "laatste_gelukt": "last_success",
    "laatste_poging": "last_attempt",
    "laatste_samenvatting_fout": "last_summary_error",
    "plusmin_saldo": "time_balance_name",
    "sync_uren": "sync_hours",
    "token_geldig_tot": "token_valid_until",
    "uurcode_markeren": "mark_hour_codes",
    "venster_maanden_terug": "window_months_back",
    "venster_weken_vooruit": "window_weeks_ahead",
    "verlof_naar_agenda": "leave_to_calendar",
    "verlofdagen": "leave_days",
    "verlofsaldo": "leave_balance",
    "verlofsaldo_opgehaald": "leave_balance_fetched",
    "wekkerregels": "alarm_rules",
    "winkel": "store",
}

# Half-finished choices in the iCloud setup. Restarting that flow costs one tap.
_DROPPED_SETTINGS = ("icloud_concept", "icloud_vorige_voorbeeld")

_BALANCE_KEYS = {
    "nu_minuten": "now_minutes",
    "einde_minuten": "finish_minutes",
    "opbouw_minuten": "accrual_minutes",
    "opgenomen_minuten": "taken_minutes",
    "peildatum": "reference_date",
    "jaar_van": "year_start",
    "jaar_tot": "year_end",
    "in_dagen": "in_days",
    "niet_berekend": "not_calculated",
    "huidig": "current",
    "einde": "finish",
    "rekeningen": "accounts",
    "verval": "expiry",
    "recht": "entitlement",
    "gebruikt": "used",
    "correcties": "corrections",
    "eind": "end",
    "minuten": "minutes",
    "dagen": "days",
    "naam": "name",
}
_JSON_SETTINGS = {
    "leave_balance": _BALANCE_KEYS,
    "leave_days": {"dagen": "days", "klaar": "done"},
    "alarm_rules": {"filiaal": "branch", "uurcodes": "hour_codes", "uurcode": "hour_code", "wekker": "alarm"},
    "icloud_calendars": {"naam": "name"},
    "icloud_previous": {"naam": "name"},
}
_JSON_COLUMNS = {
    "weeks": {"gerealiseerd_minuten": "realized_minutes", "compensatie_minuten": "compensation_minutes"},
    "balances": {"naam": "name", "begin_minuten": "begin_minutes", "eind_minuten": "end_minutes"},
}
_FILES = {
    "geheim.json": {"gebruikersnaam": "username", "wachtwoord": "password"},
    "icloud.json": {
        "wachtwoord": "password",
        "aan": "enabled",
        "agenda_url": "calendar_url",
        "agenda_naam": "calendar_name",
        "kenmerk": "marker",
    },
}


def renamed(value, names: dict[str, str]):
    """The same JSON value with its keys renamed, at every depth."""
    if isinstance(value, dict):
        return {names.get(key, key): renamed(item, names) for key, item in value.items()}
    if isinstance(value, list):
        return [renamed(item, names) for item in value]
    return value


def _purge_payroll(conn: sqlite3.Connection) -> None:
    """Remove what the salary screens kept until 1.17.0, before the backup is made.

    That includes an hourly wage and a date of birth. A copy must not keep them alive.
    """
    conn.execute("DROP TABLE IF EXISTS manus_contract")
    conn.execute("DROP TABLE IF EXISTS contractperioden")
    if "sleutel" in _columns(conn, "meta"):
        conn.execute(
            "DELETE FROM meta WHERE sleutel IN "
            "('loonschaal', 'geboortedatum', 'perioden_gezaaid', 'wga_standaard_gezet', 'cao_2026_regels')"
        )


def migrate_database(path: str) -> bool:
    """Rename tables, columns and settings. True when something was changed."""
    if not os.path.exists(path):
        return False
    # Autocommit, so that BEGIN and COMMIT below really are one transaction:
    # sqlite3 does not open one by itself for ALTER TABLE.
    conn = sqlite3.connect(path, timeout=15, isolation_level=None)
    try:
        if "sleutel" not in _columns(conn, "meta") and not _tables(conn) & set(_TABLES):
            return False
        _purge_payroll(conn)
        _back_up(conn, path)
        conn.execute("BEGIN IMMEDIATE")
        try:
            _rename_everything(conn)
        except Exception:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()
    log.info("Database moved to the names of 1.19.0; the old one is kept as %s", BACKUP_NAME)
    return True


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _back_up(conn: sqlite3.Connection, path: str) -> None:
    target = os.path.join(os.path.dirname(path), BACKUP_NAME)
    if os.path.exists(target):
        # From an earlier, interrupted attempt. That one holds the untouched data.
        return
    copy = sqlite3.connect(target)
    try:
        conn.backup(copy)
    finally:
        copy.close()
    os.chmod(target, 0o600)


def _rename_everything(conn: sqlite3.Connection) -> None:
    existing = _tables(conn)
    for old, new in _TABLES.items():
        if old in existing and new not in existing:
            conn.execute(f"ALTER TABLE {old} RENAME TO {new}")
    conn.execute("DROP INDEX IF EXISTS diensten_datum")
    for table, names in _COLUMNS.items():
        present = _columns(conn, table)
        for old, new in names.items():
            if old in present and new not in present:
                conn.execute(f"ALTER TABLE {table} RENAME COLUMN {old} TO {new}")
    if "key" in _columns(conn, "meta"):
        for old, new in _SETTINGS.items():
            conn.execute("UPDATE OR REPLACE meta SET key = ? WHERE key = ?", (new, old))
        conn.executemany("DELETE FROM meta WHERE key = ?", [(key,) for key in _DROPPED_SETTINGS])
        for key, names in _JSON_SETTINGS.items():
            for (value,) in conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchall():
                conn.execute("UPDATE meta SET value = ? WHERE key = ?", (_renamed_json(value, names), key))
    present = _columns(conn, "period_summary")
    for column, names in _JSON_COLUMNS.items():
        if column in present:
            rows = conn.execute(f"SELECT period_id, {column} FROM period_summary WHERE {column} IS NOT NULL").fetchall()
            for period_id, value in rows:
                conn.execute(
                    f"UPDATE period_summary SET {column} = ? WHERE period_id = ?",
                    (_renamed_json(value, names), period_id),
                )


def _renamed_json(text: str, names: dict[str, str]) -> str:
    """Broken JSON stays as it is; the readers in storage.py already cope with it."""
    try:
        return json.dumps(renamed(json.loads(text), names), ensure_ascii=False)
    except (TypeError, ValueError):
        return text


def migrate_files(data_dir: str, write) -> None:
    """Rename the keys in the credential files. `write` keeps the file at mode 0600."""
    for name, names in _FILES.items():
        path = os.path.join(data_dir, name)
        try:
            with open(path, encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and set(data) & set(names):
            write(path, json.dumps(renamed(data, names)))
