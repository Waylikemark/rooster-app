"""Moving an installation from before 1.19.0 to the English names, without losing anything."""
import json
import os
import sqlite3
import stat

import pytest

import migrations
import storage

OLD_SCHEMA = """
CREATE TABLE meta (sleutel TEXT PRIMARY KEY, waarde TEXT);
CREATE TABLE feestdagen (datum TEXT PRIMARY KEY);
CREATE TABLE uurcodes (id INTEGER PRIMARY KEY, code TEXT, naam TEXT, aanwezig INTEGER NOT NULL DEFAULT 1);
CREATE TABLE uurcode_keuze (id INTEGER PRIMARY KEY, tonen INTEGER NOT NULL);
CREATE TABLE diensten (
    id INTEGER PRIMARY KEY, datum TEXT NOT NULL, start_minuten INTEGER NOT NULL,
    eind_minuten INTEGER NOT NULL, pauze_minuten INTEGER NOT NULL, totaal_minuten INTEGER NOT NULL,
    winkel TEXT, winkel_code TEXT, afdeling TEXT, afdeling_code TEXT, afdeling_id INTEGER,
    pauzes_json TEXT, uniek TEXT NOT NULL UNIQUE, uurcode_id INTEGER, aanwezig INTEGER
);
CREATE INDEX diensten_datum ON diensten (datum);
CREATE TABLE verlof (
    id INTEGER PRIMARY KEY, van TEXT NOT NULL, tot TEXT NOT NULL, code TEXT, omschrijving TEXT,
    uniek TEXT NOT NULL UNIQUE, van_minuten INTEGER, tot_minuten INTEGER,
    gedeeltelijk INTEGER NOT NULL DEFAULT 0, memo TEXT, soort TEXT,
    aangevraagd INTEGER NOT NULL DEFAULT 0, uren_minuten REAL
);
CREATE TABLE periodesamenvatting (
    periode_id INTEGER PRIMARY KEY, naam TEXT, van TEXT, tot TEXT, jaar INTEGER,
    gerealiseerd_minuten REAL, compensatie_minuten REAL, plusmin_minuten REAL, verlof_minuten REAL,
    toeslagen REAL, manus_begin_minuten REAL, manus_eind_minuten REAL, afgesloten INTEGER,
    weken TEXT, saldi TEXT, opgehaald TEXT
);
INSERT INTO meta VALUES
    ('sync_uren', '6'), ('alarm_uren', '3'), ('ha_kenmerk', 'ha-marker'), ('winkel', 'Voorbeeld'),
    ('icloud_concept', '{"modus": "instellen"}'), ('geboortedatum', '2000-01-01'),
    ('wekkerregels', '[{"filiaal": "Voorbeeld", "uurcodes": ["99"], "begin": 585, "wekker": 490}]'),
    ('verlofdagen', '{"dagen": {"2026-10-12": 456}, "klaar": ["2026-42"]}'),
    ('verlofsaldo', '{"nu_minuten": 60, "huidig": {"eind": {"minuten": 60, "dagen": 0.1}}, "rekeningen": []}');
INSERT INTO feestdagen VALUES ('2026-12-25');
INSERT INTO uurcodes VALUES (1, '99', 'Gewerkt', 1), (2, '77', 'Overleg', 0);
INSERT INTO uurcode_keuze VALUES (2, 1);
INSERT INTO diensten VALUES (1, '2026-12-28', 585, 1080, 30, 465, 'Voorbeeld', '0001', 'Afdeling', '01', 1,
    '[[720, 750]]', 'dienst-2026-12-28-id-7@rooster-app', 1, 1);
INSERT INTO verlof VALUES (1, '2026-12-30', '2026-12-31', '01', '', 'verlof-id-3@rooster-app',
    NULL, NULL, 0, '', 'Verlof opname', 1, 912);
INSERT INTO periodesamenvatting VALUES (9, 'Periode 11', '2026-11-02', '2026-11-29', 2026,
    7718, 0, 300, 0, NULL, 6000, 6300, 1, '[{"week": 45, "gerealiseerd_minuten": 1900, "compensatie_minuten": 0}]',
    '[{"naam": "PLUS", "begin_minuten": 6000, "eind_minuten": 6300}]', '2026-12-01T00:00:00+00:00');
CREATE TABLE contractperioden (id INTEGER PRIMARY KEY, uurloon REAL);
"""


@pytest.fixture
def old_installation(tmp_path, monkeypatch):
    path = tmp_path / "rooster.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(OLD_SCHEMA)
    (tmp_path / "geheim.json").write_text('{"gebruikersnaam": "piet", "wachtwoord": "geheim"}')
    (tmp_path / "icloud.json").write_text(json.dumps({
        "email": "a@example.com", "wachtwoord": "app-pw", "aan": True,
        "agenda_url": "https://p01-caldav.icloud.com/1/", "agenda_naam": "Werk", "kenmerk": "abcd",
    }))
    (tmp_path / "toegang.json").write_text('{"hash": "x"}')
    monkeypatch.setattr(storage, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "DB_PATH", str(path))
    monkeypatch.setattr(storage, "SECRET_PATH", str(tmp_path / "geheim.json"))
    monkeypatch.setattr(storage, "ICLOUD_PATH", str(tmp_path / "icloud.json"))
    return tmp_path


def _check_everything():
    shift = storage.all_shifts()[0]
    assert (shift["store"], shift["start_minutes"], shift["breaks"]) == ("Voorbeeld", 585, [(720, 750)])
    # The key is part of the UID in the calendars. Another key means duplicate events.
    assert shift["unique_key"] == "dienst-2026-12-28-id-7@rooster-app"
    leave = storage.all_leave()[0]
    assert (leave["kind"], leave["requested"], leave["duration_minutes"]) == ("Verlof opname", True, 912)
    summary = storage.all_summaries()[0]
    assert summary["closed"] is True and summary["manus_end_minutes"] == 6300
    assert summary["weeks"][0]["realized_minutes"] == 1900
    assert summary["balances"] == [{"name": "PLUS", "begin_minutes": 6000, "end_minutes": 6300}]
    assert storage.sync_hours() == 6 and storage.reminder_hours() == 3
    assert storage.read_ha()["marker"] == "ha-marker"
    assert storage.read_alarm_rules() == [{"branch": "Voorbeeld", "hour_codes": ["99"], "begin": 585, "alarm": 490}]
    assert storage.read_leave_days() == {"days": {"2026-10-12": 456}, "done": ["2026-42"]}
    assert storage.read_leave_balance()["current"]["end"] == {"minutes": 60, "days": 0.1}
    assert storage.hour_code_choices() == {2: True}
    assert storage.read_secret() == {"username": "piet", "password": "geheim"}
    icloud = storage.read_icloud()
    assert (icloud["password"], icloud["enabled"], icloud["marker"]) == ("app-pw", True, "abcd")


def test_everything_is_still_there_after_the_move(old_installation):
    storage.init_db()
    _check_everything()
    with sqlite3.connect(storage.DB_PATH) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        keys = {row[0] for row in conn.execute("SELECT key FROM meta")}
    assert not tables & {"diensten", "verlof", "feestdagen", "uurcodes", "uurcode_keuze", "periodesamenvatting"}
    assert "icloud_concept" not in keys


def test_a_second_start_changes_nothing(old_installation):
    storage.init_db()
    assert migrations.migrate_database(storage.DB_PATH) is False
    storage.init_db()
    _check_everything()


def test_the_old_database_is_kept_without_salary_data_and_is_private(old_installation):
    storage.init_db()
    backup = old_installation / migrations.BACKUP_NAME
    assert stat.S_IMODE(os.stat(backup).st_mode) == 0o600
    with sqlite3.connect(backup) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert conn.execute("SELECT count(*) FROM diensten").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM meta WHERE sleutel = 'geboortedatum'").fetchone()[0] == 0
    assert "contractperioden" not in tables


def test_a_failure_halfway_leaves_the_old_database_untouched(old_installation, monkeypatch):
    monkeypatch.setitem(migrations._COLUMNS["period_summary"], "naam", "not a valid name")
    with pytest.raises(sqlite3.Error):
        storage.init_db()
    with sqlite3.connect(storage.DB_PATH) as conn:
        assert conn.execute("SELECT winkel FROM diensten").fetchone()[0] == "Voorbeeld"
    monkeypatch.undo()


def test_the_next_start_continues_after_a_failure(old_installation, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setitem(migrations._COLUMNS["period_summary"], "naam", "not a valid name")
        with pytest.raises(sqlite3.Error):
            storage.init_db()
    storage.init_db()
    _check_everything()


def test_the_password_files_stay_private_and_toegang_json_is_not_touched(old_installation):
    storage.init_db()
    for name in ("geheim.json", "icloud.json"):
        assert stat.S_IMODE(os.stat(old_installation / name).st_mode) == 0o600
    assert (old_installation / "toegang.json").read_text() == '{"hash": "x"}'


def test_a_database_without_the_newer_columns_gets_them(tmp_path, monkeypatch):
    path = tmp_path / "rooster.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            "CREATE TABLE meta (sleutel TEXT PRIMARY KEY, waarde TEXT);"
            "CREATE TABLE diensten (id INTEGER PRIMARY KEY, datum TEXT NOT NULL, start_minuten INTEGER NOT NULL,"
            " eind_minuten INTEGER NOT NULL, pauze_minuten INTEGER NOT NULL, totaal_minuten INTEGER NOT NULL,"
            " winkel TEXT, afdeling TEXT, afdeling_id INTEGER, pauzes_json TEXT, uniek TEXT NOT NULL UNIQUE);"
            "INSERT INTO diensten VALUES (1, '2026-01-05', 540, 1020, 30, 450, 'Voorbeeld', '', 1, '[]', 'x');"
        )
    monkeypatch.setattr(storage, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "DB_PATH", str(path))
    storage.init_db()
    assert storage.all_shifts()[0]["store_code"] == ""
