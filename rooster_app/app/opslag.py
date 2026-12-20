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

from decimal import Decimal, InvalidOperation

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "data"))
DB_PATH = os.path.join(DATA_DIR, "rooster.db")
GEHEIM_PATH = os.path.join(DATA_DIR, "geheim.json")
ICLOUD_PATH = os.path.join(DATA_DIR, "icloud.json")

os.makedirs(DATA_DIR, exist_ok=True)


def verbinding() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with verbinding() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                sleutel TEXT PRIMARY KEY,
                waarde TEXT
            );
            CREATE TABLE IF NOT EXISTS feestdagen (
                datum TEXT PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS uurcodes (
                id INTEGER PRIMARY KEY,
                code TEXT,
                naam TEXT,
                aanwezig INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS uurcode_keuze (
                id INTEGER PRIMARY KEY,
                tonen INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS diensten (
                id INTEGER PRIMARY KEY,
                datum TEXT NOT NULL,
                start_minuten INTEGER NOT NULL,
                eind_minuten INTEGER NOT NULL,
                pauze_minuten INTEGER NOT NULL,
                totaal_minuten INTEGER NOT NULL,
                winkel TEXT,
                winkel_code TEXT,
                afdeling TEXT,
                afdeling_code TEXT,
                afdeling_id INTEGER,
                pauzes_json TEXT,
                uniek TEXT NOT NULL UNIQUE
            );
            CREATE INDEX IF NOT EXISTS diensten_datum ON diensten (datum);
            CREATE TABLE IF NOT EXISTS verlof (
                id INTEGER PRIMARY KEY,
                van TEXT NOT NULL,
                tot TEXT NOT NULL,
                code TEXT,
                omschrijving TEXT,
                uniek TEXT NOT NULL UNIQUE,
                van_minuten INTEGER,
                tot_minuten INTEGER,
                gedeeltelijk INTEGER NOT NULL DEFAULT 0,
                memo TEXT,
                soort TEXT,
                aangevraagd INTEGER NOT NULL DEFAULT 0,
                uren_minuten REAL
            );
            CREATE TABLE IF NOT EXISTS periodesamenvatting (
                periode_id INTEGER PRIMARY KEY,
                naam TEXT,
                van TEXT,
                tot TEXT,
                jaar INTEGER,
                gerealiseerd_minuten REAL,
                compensatie_minuten REAL,
                plusmin_minuten REAL,
                verlof_minuten REAL,
                toeslagen REAL,
                manus_begin_minuten REAL,
                manus_eind_minuten REAL,
                afgesloten INTEGER,
                weken TEXT,
                saldi TEXT,
                opgehaald TEXT
            );
            CREATE TABLE IF NOT EXISTS contractperioden (
                id INTEGER PRIMARY KEY,
                volgorde INTEGER NOT NULL,
                naam TEXT,
                geldig_vanaf TEXT,
                geldig_tot TEXT,
                uren_per_week TEXT,
                uurloon TEXT,
                all_in INTEGER,
                flex_verlof_percentage TEXT,
                vakantiegeld_percentage TEXT,
                vakantiegeld_maandelijks INTEGER,
                pensioen_percentage TEXT,
                jaarfranchise TEXT,
                fulltime_uren_per_week TEXT,
                wga_percentage TEXT,
                avond_vanaf TEXT,
                avond_percentage TEXT,
                zondag_percentage TEXT,
                zaterdag_percentage TEXT,
                vast_maandloon INTEGER NOT NULL DEFAULT 0,
                nacht_tot TEXT,
                nacht_percentage TEXT,
                zaterdag_vanaf TEXT,
                feestdag_percentage TEXT,
                overwerk INTEGER NOT NULL DEFAULT 1,
                overwerk_daguren TEXT,
                overwerk_weekuren TEXT,
                overwerk_weken INTEGER NOT NULL DEFAULT 4,
                overwerk_eerste_uren TEXT,
                overwerk_eerste_percentage TEXT,
                overwerk_daarna_percentage TEXT,
                toeslag_in_tijd INTEGER,
                extra_uren_in_tijd INTEGER
            );
            """
        )
        # Het tarief uit het rooster is geen uurloon. Een eerdere proef
        # bewaarde het; die tabel hoort weg.
        conn.execute("DROP TABLE IF EXISTS manus_contract")
        # Een bestaande installatie heeft de deeltijd-kolommen nog niet.
        verlof_kolommen = {rij[1] for rij in conn.execute("PRAGMA table_info(verlof)")}
        extra_verlof = (
            ("van_minuten", "INTEGER"),
            ("tot_minuten", "INTEGER"),
            ("gedeeltelijk", "INTEGER NOT NULL DEFAULT 0"),
            ("memo", "TEXT"),
            ("soort", "TEXT"),
            ("aangevraagd", "INTEGER NOT NULL DEFAULT 0"),
            ("uren_minuten", "REAL"),
        )
        for naam, soort in extra_verlof:
            if naam not in verlof_kolommen:
                conn.execute(f"ALTER TABLE verlof ADD COLUMN {naam} {soort}")
        kolommen = {rij[1] for rij in conn.execute("PRAGMA table_info(contractperioden)")}
        if "vast_maandloon" not in kolommen:
            conn.execute(
                "ALTER TABLE contractperioden ADD COLUMN vast_maandloon INTEGER NOT NULL DEFAULT 0"
            )
        # Versie 1.0 bewaarde of een periode een maand later uitbetaalde.
        # Het scherm rekent nu per gewerkte maand, dus die kolom heeft geen
        # betekenis meer.
        if "achteraf" in kolommen:
            conn.execute("ALTER TABLE contractperioden DROP COLUMN achteraf")
        # Een bestaande installatie heeft de cao-kolommen nog niet. De
        # standaard vult ze; de eenmalige update hieronder zet alleen de
        # oude meegeleverde 18:00/9,23 om, niet een zelf gekozen regel.
        extra = (
            ("nacht_tot", "TEXT"),
            ("nacht_percentage", "TEXT"),
            ("zaterdag_vanaf", "TEXT"),
            ("feestdag_percentage", "TEXT"),
            ("overwerk", "INTEGER NOT NULL DEFAULT 1"),
            ("overwerk_daguren", "TEXT"),
            ("overwerk_weekuren", "TEXT"),
            ("overwerk_weken", "INTEGER NOT NULL DEFAULT 4"),
            ("overwerk_eerste_uren", "TEXT"),
            ("overwerk_eerste_percentage", "TEXT"),
            ("overwerk_daarna_percentage", "TEXT"),
            ("extra_uren_in_tijd", "INTEGER"),
        )
        aanwezig = {rij[1] for rij in conn.execute("PRAGMA table_info(contractperioden)")}
        for naam, soort in extra:
            if naam not in aanwezig:
                conn.execute(f"ALTER TABLE contractperioden ADD COLUMN {naam} {soort}")
        # Vóór 1.8.1 telde de toeslag altijd als geld. Bij Karwei gaat hij
        # sinds het vaste maandloon (1 oktober 2026) als tijd naar het saldo,
        # en daarvoor werd hij uitbetaald. Een bestaande periode volgt daarom
        # eenmalig het vaste maandloon; daarna geldt het vinkje.
        if "toeslag_in_tijd" not in aanwezig:
            conn.execute("ALTER TABLE contractperioden ADD COLUMN toeslag_in_tijd INTEGER")
            conn.execute("UPDATE contractperioden SET toeslag_in_tijd = vast_maandloon")
        vlag = conn.execute(
            "SELECT waarde FROM meta WHERE sleutel = ?", ("cao_2026_regels",)
        ).fetchone()
        if vlag is None:
            conn.execute(
                """
                UPDATE contractperioden
                SET flex_verlof_percentage = '9.2308'
                WHERE flex_verlof_percentage IN ('9.23', '9.230', '9.2300')
                """
            )
            conn.execute(
                """
                UPDATE contractperioden
                SET avond_vanaf = '21:00',
                    zaterdag_percentage = '50',
                    nacht_tot = COALESCE(nacht_tot, '06:00'),
                    nacht_percentage = COALESCE(nacht_percentage, '50'),
                    zaterdag_vanaf = COALESCE(zaterdag_vanaf, '18:00'),
                    feestdag_percentage = COALESCE(feestdag_percentage, '100')
                WHERE avond_vanaf IN ('18:00', '18:00:00')
                  AND COALESCE(zaterdag_percentage, '0') IN ('0', '0.0', '0.00', '')
                  AND zondag_percentage IN ('50', '50.0', '50.00')
                """
            )
            conn.execute(
                "INSERT INTO meta (sleutel, waarde) VALUES ('cao_2026_regels', 'ja')"
            )
        # Codes horen bij de notitie van de agenda. Een bestaande database
        # heeft de kolommen nog niet; de namen blijven bruikbaar zonder code.
        dienst_kolommen = {rij[1] for rij in conn.execute("PRAGMA table_info(diensten)")}
        if "winkel_code" not in dienst_kolommen:
            conn.execute("ALTER TABLE diensten ADD COLUMN winkel_code TEXT")
        if "afdeling_code" not in dienst_kolommen:
            conn.execute("ALTER TABLE diensten ADD COLUMN afdeling_code TEXT")
        # Uurcode en isPresence uit MyManus. Leeg bij oudere rijen.
        if "uurcode_id" not in dienst_kolommen:
            conn.execute("ALTER TABLE diensten ADD COLUMN uurcode_id INTEGER")
        if "aanwezig" not in dienst_kolommen:
            conn.execute("ALTER TABLE diensten ADD COLUMN aanwezig INTEGER")
        # Begin- en eindsaldo uit MyManus, los van onze telling. Een
        # installatie van vóór 1.5.0 heeft de kolommen nog niet.
        periode_kolommen = {rij[1] for rij in conn.execute("PRAGMA table_info(periodesamenvatting)")}
        if "manus_begin_minuten" not in periode_kolommen:
            conn.execute("ALTER TABLE periodesamenvatting ADD COLUMN manus_begin_minuten REAL")
        if "manus_eind_minuten" not in periode_kolommen:
            conn.execute("ALTER TABLE periodesamenvatting ADD COLUMN manus_eind_minuten REAL")
        for kolom, soort in (("afgesloten", "INTEGER"), ("weken", "TEXT"), ("saldi", "TEXT"), ("opgehaald", "TEXT")):
            if kolom not in periode_kolommen:
                conn.execute(f"ALTER TABLE periodesamenvatting ADD COLUMN {kolom} {soort}")
        # Een periode van vóór 1.15.0 heeft geen vlag. Eindigt hij nog niet, dan
        # is het een verwachting (de lopende of een komende periode), geen
        # afgesloten overzicht.
        conn.execute(
            "UPDATE periodesamenvatting SET afgesloten = 0 WHERE afgesloten IS NULL AND tot > ?",
            (date.today().isoformat(),),
        )
        # Elke start, niet eenmalig: een sync van vóór deze versie kan de
        # dubbele rijen al hebben gezet, en een latere start moet ze ook
        # weghalen als ze tussendoor terugkomen.
        _wis_dubbele_klok(conn)


def meta_get(sleutel: str, standaard: str | None = None) -> str | None:
    with verbinding() as conn:
        rij = conn.execute("SELECT waarde FROM meta WHERE sleutel = ?", (sleutel,)).fetchone()
    if rij is None:
        return standaard
    return rij["waarde"]


def meta_set(sleutel: str, waarde: str | None) -> None:
    with verbinding() as conn:
        if waarde is None:
            conn.execute("DELETE FROM meta WHERE sleutel = ?", (sleutel,))
        else:
            conn.execute(
                "INSERT INTO meta (sleutel, waarde) VALUES (?, ?) "
                "ON CONFLICT(sleutel) DO UPDATE SET waarde = excluded.waarde",
                (sleutel, waarde),
            )


def _datum(tekst: str | None) -> date | None:
    if not tekst:
        return None
    return date.fromisoformat(tekst)


def _pauzes(tekst: str | None) -> list[tuple[int, int]]:
    if not tekst:
        return []
    ruw = json.loads(tekst)
    return [(int(van), int(tot)) for van, tot in ruw]


def vervang_week(van: date, tot: date, diensten: list[dict]) -> None:
    """De week die net is opgehaald is de hele verzameling voor die dagen.

    Wissen op datum, niet op sleutel. De sleutel van vóór 1.3.0 zit de
    tijden in de UID; daarna het id uit MyManus. Op sleutel bijwerken liet
    de oude rij staan, en die telde nog een keer mee.
    """
    with verbinding() as conn:
        conn.execute("DELETE FROM diensten WHERE datum >= ? AND datum <= ?", (van.isoformat(), tot.isoformat()))
        _schrijf_diensten(conn, diensten)
        _wis_dubbele_klok(conn, van.isoformat(), tot.isoformat())


def bewaar_diensten(diensten: list[dict]) -> None:
    """Zet diensten erbij of werk ze bij, zonder andere dagen te wissen.

    Bedoeld voor de upcoming-lijst, die maar een paar dagen dekt en de rest
    van de geschiedenis met rust moet laten. Dezelfde kloktijd op dezelfde
    dag vervangt wel de rij die er al stond, ook als upcoming een ander id
    gebruikt dan het weekrooster. Anders telt die dienst twee keer.
    """
    if not diensten:
        return
    with verbinding() as conn:
        klaar = []
        for dienst in diensten:
            klaar.append(_neem_codes_over(conn, dienst))
            conn.execute(
                """
                DELETE FROM diensten
                WHERE datum = ? AND start_minuten = ? AND eind_minuten = ? AND uniek != ?
                """,
                (
                    dienst["datum"].isoformat(),
                    int(dienst["start_minuten"]),
                    int(dienst["eind_minuten"]),
                    dienst["uniek"],
                ),
            )
        _schrijf_diensten(conn, klaar)
        datums = sorted({dienst["datum"].isoformat() for dienst in klaar})
        _wis_dubbele_klok(conn, datums[0], datums[-1])


def _neem_codes_over(conn: sqlite3.Connection, dienst: dict) -> dict:
    """Upcoming heeft vaak geen winkel- of afdelingscode. Die van de week blijft."""
    rij = conn.execute(
        """
        SELECT winkel_code, afdeling_code, uurcode_id, aanwezig FROM diensten
        WHERE datum = ? AND start_minuten = ? AND eind_minuten = ? AND uniek != ?
        """,
        (
            dienst["datum"].isoformat(),
            int(dienst["start_minuten"]),
            int(dienst["eind_minuten"]),
            dienst["uniek"],
        ),
    ).fetchone()
    if rij is None:
        return dienst
    bijgewerkt = dict(dienst)
    if not bijgewerkt.get("winkel_code") and rij["winkel_code"]:
        bijgewerkt["winkel_code"] = rij["winkel_code"]
    if not bijgewerkt.get("afdeling_code") and rij["afdeling_code"]:
        bijgewerkt["afdeling_code"] = rij["afdeling_code"]
    if bijgewerkt.get("uurcode_id") is None:
        bijgewerkt["uurcode_id"] = rij["uurcode_id"]
    if bijgewerkt.get("aanwezig") is None:
        bijgewerkt["aanwezig"] = rij["aanwezig"]
    return bijgewerkt


def ruim_dubbele_diensten() -> int:
    """Haal rijen weg die dezelfde dag en dezelfde kloktijd zijn.

    Aanroepen bij het starten. Een database van vóór de reparatie heeft de
    oude en de nieuwe sleutel allebei, en het maandscherm telde ze samen.
    """
    with verbinding() as conn:
        return _wis_dubbele_klok(conn)


def _rang_van_sleutel(uniek: str, rij_id: int) -> tuple:
    """Het id uit MyManus blijft stabiel als de tijd schuift. Dat wint.

    De oude sleutel heeft de tijden in de naam. Die rij is het restant.
    """
    tekst = uniek or ""
    if "-id-" in tekst:
        soort = 2
    elif "-nr-" in tekst:
        soort = 1
    else:
        soort = 0
    return (soort, rij_id)


def _wis_dubbele_klok(conn: sqlite3.Connection, van: str | None = None, tot: str | None = None) -> int:
    query = "SELECT id, datum, start_minuten, eind_minuten, uniek FROM diensten"
    params: list[str] = []
    if van is not None and tot is not None:
        query += " WHERE datum >= ? AND datum <= ?"
        params = [van, tot]
    rijen = list(conn.execute(query, params))
    groepen: dict[tuple, list] = {}
    for rij in rijen:
        sleutel = (rij["datum"], rij["start_minuten"], rij["eind_minuten"])
        groepen.setdefault(sleutel, []).append(rij)
    weg = []
    for groep in groepen.values():
        if len(groep) < 2:
            continue
        winnaar = max(groep, key=lambda rij: _rang_van_sleutel(rij["uniek"], rij["id"]))
        for rij in groep:
            if rij["id"] != winnaar["id"]:
                weg.append(rij["id"])
    for rij_id in weg:
        conn.execute("DELETE FROM diensten WHERE id = ?", (rij_id,))
    return len(weg)


def _schrijf_diensten(conn: sqlite3.Connection, diensten: list[dict]) -> None:
    for dienst in diensten:
        pauzes = dienst.get("pauzes") or []
        conn.execute(
            """
            INSERT INTO diensten (
                datum, start_minuten, eind_minuten, pauze_minuten, totaal_minuten,
                winkel, winkel_code, afdeling, afdeling_code, afdeling_id, pauzes_json, uniek, uurcode_id, aanwezig
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(uniek) DO UPDATE SET
                datum = excluded.datum,
                start_minuten = excluded.start_minuten,
                eind_minuten = excluded.eind_minuten,
                pauze_minuten = excluded.pauze_minuten,
                totaal_minuten = excluded.totaal_minuten,
                winkel = excluded.winkel,
                winkel_code = CASE
                    WHEN excluded.winkel_code != '' THEN excluded.winkel_code
                    ELSE diensten.winkel_code
                END,
                afdeling = excluded.afdeling,
                afdeling_code = CASE
                    WHEN excluded.afdeling_code != '' THEN excluded.afdeling_code
                    ELSE diensten.afdeling_code
                END,
                afdeling_id = excluded.afdeling_id,
                pauzes_json = excluded.pauzes_json,
                uurcode_id = COALESCE(excluded.uurcode_id, diensten.uurcode_id),
                aanwezig = COALESCE(excluded.aanwezig, diensten.aanwezig)
            """,
            (
                dienst["datum"].isoformat(),
                int(dienst["start_minuten"]),
                int(dienst["eind_minuten"]),
                int(dienst.get("pauze_minuten") or 0),
                int(dienst.get("totaal_minuten") or 0),
                dienst.get("winkel") or "",
                dienst.get("winkel_code") or "",
                dienst.get("afdeling") or "",
                dienst.get("afdeling_code") or "",
                dienst.get("afdeling_id"),
                json.dumps(pauzes),
                dienst["uniek"],
                dienst.get("uurcode_id"),
                dienst.get("aanwezig"),
            ),
        )


def alle_diensten() -> list[dict]:
    with verbinding() as conn:
        rijen = conn.execute("SELECT * FROM diensten ORDER BY datum, start_minuten, id").fetchall()
    return [_dienst_dict(rij) for rij in _zonder_dubbele_klok(rijen)]


def diensten_tussen(van: date, tot: date) -> list[dict]:
    with verbinding() as conn:
        rijen = conn.execute(
            "SELECT * FROM diensten WHERE datum >= ? AND datum <= ? ORDER BY datum, start_minuten, id",
            (van.isoformat(), tot.isoformat()),
        ).fetchall()
    return [_dienst_dict(rij) for rij in _zonder_dubbele_klok(rijen)]


def _zonder_dubbele_klok(rijen: list) -> list:
    """Leespad. De uren kloppen ook als de opruiming nog niet gedraaid heeft."""
    gekozen = {}
    for rij in rijen:
        sleutel = (rij["datum"], rij["start_minuten"], rij["eind_minuten"])
        huidig = gekozen.get(sleutel)
        if huidig is None or _rang_van_sleutel(rij["uniek"], rij["id"]) >= _rang_van_sleutel(
            huidig["uniek"], huidig["id"]
        ):
            gekozen[sleutel] = rij
    return sorted(gekozen.values(), key=lambda rij: (rij["datum"], rij["start_minuten"], rij["id"]))


def _dienst_dict(rij: sqlite3.Row) -> dict:
    return {
        "datum": date.fromisoformat(rij["datum"]),
        "start_minuten": rij["start_minuten"],
        "eind_minuten": rij["eind_minuten"],
        "pauze_minuten": rij["pauze_minuten"],
        "totaal_minuten": rij["totaal_minuten"],
        "winkel": rij["winkel"] or "",
        "winkel_code": rij["winkel_code"] or "",
        "afdeling": rij["afdeling"] or "",
        "afdeling_code": rij["afdeling_code"] or "",
        "afdeling_id": rij["afdeling_id"],
        "pauzes": _pauzes(rij["pauzes_json"]),
        "uniek": rij["uniek"],
        "uurcode_id": rij["uurcode_id"],
        "aanwezig": rij["aanwezig"],
    }


def vervang_verlof_van_jaren(jaren: list[int], verloven: list[dict]) -> None:
    """Verlof van deze jaren vervangen, andere jaren laten staan.

    Een verlofjaren-antwoord is de volledige lijst van dat jaar. Wat er niet
    meer in staat, is ingetrokken en hoort ook uit de agenda.
    """
    with verbinding() as conn:
        for jaar in jaren:
            conn.execute(
                "DELETE FROM verlof WHERE van >= ? AND van <= ?",
                (f"{jaar:04d}-01-01", f"{jaar:04d}-12-31"),
            )
        for verlof in verloven:
            conn.execute(
                """
                INSERT INTO verlof (
                    van, tot, code, omschrijving, uniek,
                    van_minuten, tot_minuten, gedeeltelijk, memo, soort, aangevraagd,
                    uren_minuten
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(uniek) DO UPDATE SET
                    van = excluded.van,
                    tot = excluded.tot,
                    code = excluded.code,
                    omschrijving = excluded.omschrijving,
                    van_minuten = excluded.van_minuten,
                    tot_minuten = excluded.tot_minuten,
                    gedeeltelijk = excluded.gedeeltelijk,
                    memo = excluded.memo,
                    soort = excluded.soort,
                    aangevraagd = excluded.aangevraagd,
                    uren_minuten = excluded.uren_minuten
                """,
                (
                    verlof["van"].isoformat(),
                    verlof["tot"].isoformat(),
                    verlof.get("code") or "",
                    verlof.get("omschrijving") or "",
                    verlof["uniek"],
                    verlof.get("van_minuten"),
                    verlof.get("tot_minuten"),
                    1 if verlof.get("gedeeltelijk") else 0,
                    verlof.get("memo") or "",
                    verlof.get("soort") or "",
                    1 if verlof.get("aangevraagd") else 0,
                    verlof.get("uren_minuten"),
                ),
            )


def _verlof_dict(rij: sqlite3.Row) -> dict:
    from agenda import titel_verlof

    verlof = {
        "van": date.fromisoformat(rij["van"]),
        "tot": date.fromisoformat(rij["tot"]),
        "code": rij["code"] or "",
        "omschrijving": rij["omschrijving"] or "",
        "uniek": rij["uniek"],
        "van_minuten": rij["van_minuten"],
        "tot_minuten": rij["tot_minuten"],
        "gedeeltelijk": bool(rij["gedeeltelijk"]),
        "memo": rij["memo"] or "",
        "soort": rij["soort"] or "",
        "aangevraagd": bool(rij["aangevraagd"]),
        "uren_minuten": rij["uren_minuten"],
    }
    verlof["titel"] = titel_verlof(verlof)
    return verlof


def alle_verlof() -> list[dict]:
    with verbinding() as conn:
        rijen = conn.execute("SELECT * FROM verlof ORDER BY van").fetchall()
    return [_verlof_dict(rij) for rij in rijen]


def bewaar_samenvatting(samenvatting: dict) -> None:
    plusmin = samenvatting.get("plusmin_minuten")
    with verbinding() as conn:
        conn.execute(
            """
            INSERT INTO periodesamenvatting (
                periode_id, naam, van, tot, jaar, gerealiseerd_minuten,
                compensatie_minuten, plusmin_minuten, verlof_minuten, toeslagen,
                manus_begin_minuten, manus_eind_minuten,
                afgesloten, weken, saldi, opgehaald
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(periode_id) DO UPDATE SET
                naam = excluded.naam,
                van = excluded.van,
                tot = excluded.tot,
                jaar = excluded.jaar,
                gerealiseerd_minuten = excluded.gerealiseerd_minuten,
                compensatie_minuten = excluded.compensatie_minuten,
                plusmin_minuten = excluded.plusmin_minuten,
                verlof_minuten = excluded.verlof_minuten,
                toeslagen = excluded.toeslagen,
                manus_begin_minuten = excluded.manus_begin_minuten,
                manus_eind_minuten = excluded.manus_eind_minuten,
                afgesloten = excluded.afgesloten,
                weken = excluded.weken,
                saldi = excluded.saldi,
                opgehaald = excluded.opgehaald
            """,
            (
                int(samenvatting["periode_id"]),
                samenvatting.get("naam") or "",
                samenvatting["van"].isoformat() if samenvatting.get("van") else None,
                samenvatting["tot"].isoformat() if samenvatting.get("tot") else None,
                samenvatting.get("jaar"),
                samenvatting.get("gerealiseerd_minuten") or 0,
                samenvatting.get("compensatie_minuten") or 0,
                plusmin,
                samenvatting.get("verlof_minuten") or 0,
                samenvatting.get("toeslagen"),
                samenvatting.get("manus_begin_minuten"),
                samenvatting.get("manus_eind_minuten"),
                None if samenvatting.get("afgesloten") is None else int(bool(samenvatting["afgesloten"])),
                json.dumps(samenvatting.get("weken") or [], ensure_ascii=False),
                json.dumps(samenvatting.get("saldi") or [], ensure_ascii=False),
                datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            ),
        )


def alle_samenvattingen() -> list[dict]:
    with verbinding() as conn:
        rijen = conn.execute("SELECT * FROM periodesamenvatting ORDER BY van").fetchall()
    uit = []
    for rij in rijen:
        uit.append({
            "periode_id": rij["periode_id"],
            "naam": rij["naam"] or "",
            "van": _datum(rij["van"]),
            "tot": _datum(rij["tot"]),
            "jaar": rij["jaar"],
            "gerealiseerd_minuten": rij["gerealiseerd_minuten"] or 0,
            "compensatie_minuten": rij["compensatie_minuten"] or 0,
            "plusmin_minuten": rij["plusmin_minuten"],
            "verlof_minuten": rij["verlof_minuten"] or 0,
            "toeslagen": rij["toeslagen"],
            "manus_begin_minuten": rij["manus_begin_minuten"],
            "manus_eind_minuten": rij["manus_eind_minuten"],
            "afgesloten": None if rij["afgesloten"] is None else bool(rij["afgesloten"]),
            "weken": _json_lijst(rij["weken"]),
            "saldi": _json_lijst(rij["saldi"]),
            "opgehaald": rij["opgehaald"],
        })
    return uit


def _json_lijst(ruw) -> list:
    try:
        waarde = json.loads(ruw or "[]")
    except ValueError:
        return []
    return waarde if isinstance(waarde, list) else []


def markeer_komende_periodes(afgesloten_tot: date) -> None:
    """Een periode zonder vlag die na de laatst afgesloten periode eindigt, is een verwachting."""
    with verbinding() as conn:
        conn.execute(
            "UPDATE periodesamenvatting SET afgesloten = 0 WHERE afgesloten IS NULL AND tot > ?",
            (afgesloten_tot.isoformat(),),
        )


def afgesloten_samenvattingen() -> list[dict]:
    """Alleen periodes die MyManus heeft afgesloten.

    Een lopende of komende periode is een verwachting uit het rooster en geen
    definitief overzicht. Een rij van vóór 1.15.0 heeft nog geen vlag en telt
    als afgesloten tot de sync haar opnieuw ophaalt.
    """
    return [s for s in alle_samenvattingen() if s.get("afgesloten") is not False]


def bewaar_verlofsaldo(saldo: dict) -> None:
    """Het saldo van MyManus als één geheel, met het moment van ophalen."""
    meta_set("verlofsaldo", json.dumps(saldo, ensure_ascii=False))
    meta_set("verlofsaldo_opgehaald", datetime.now(timezone.utc).replace(microsecond=0).isoformat())


def lees_verlofsaldo() -> dict | None:
    ruw = meta_get("verlofsaldo")
    if not ruw:
        return None
    try:
        saldo = json.loads(ruw)
    except ValueError:
        return None
    return saldo if isinstance(saldo, dict) else None


def wis_verlofsaldo() -> None:
    meta_set("verlofsaldo", None)
    meta_set("verlofsaldo_opgehaald", None)


def lees_verlofdagen() -> dict:
    """De uren per verlofdag uit het rooster: {"dagen": {datum: minuten}, "klaar": [week]}."""
    try:
        data = json.loads(meta_get("verlofdagen") or "")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        data = {}
    return {"dagen": dict(data.get("dagen") or {}), "klaar": list(data.get("klaar") or [])}


def bewaar_verlofdagen(dagen: dict, klaar: list[str]) -> None:
    meta_set("verlofdagen", json.dumps({"dagen": dagen, "klaar": sorted(set(klaar))}, ensure_ascii=False))


def wis_verlofdagen() -> None:
    meta_set("verlofdagen", None)


def perioden_dicts() -> list[dict]:
    with verbinding() as conn:
        rijen = conn.execute("SELECT * FROM contractperioden ORDER BY volgorde, geldig_vanaf").fetchall()
    return [_periode_dict(rij) for rij in rijen]


def _periode_dict(rij: sqlite3.Row) -> dict:
    return {
        "id": rij["id"],
        "naam": rij["naam"] or "",
        "geldig_vanaf": rij["geldig_vanaf"] or "",
        "geldig_tot": rij["geldig_tot"] or "",
        "uren_per_week": rij["uren_per_week"] or "",
        "uurloon": rij["uurloon"] or "",
        "all_in": bool(rij["all_in"]),
        "flex_verlof_percentage": rij["flex_verlof_percentage"] or "",
        "vakantiegeld_percentage": rij["vakantiegeld_percentage"] or "",
        "vakantiegeld_maandelijks": bool(rij["vakantiegeld_maandelijks"]),
        "pensioen_percentage": rij["pensioen_percentage"] or "",
        "jaarfranchise": rij["jaarfranchise"] or "",
        "fulltime_uren_per_week": rij["fulltime_uren_per_week"] or "",
        "wga_percentage": rij["wga_percentage"] or "",
        "avond_vanaf": rij["avond_vanaf"] or "21:00",
        "avond_percentage": rij["avond_percentage"] or "",
        "zondag_percentage": rij["zondag_percentage"] or "",
        "zaterdag_percentage": rij["zaterdag_percentage"] or "",
        "vast_maandloon": bool(rij["vast_maandloon"]) if "vast_maandloon" in rij.keys() else False,
        "toeslag_in_tijd": bool(rij["toeslag_in_tijd"]) if "toeslag_in_tijd" in rij.keys() else False,
        "extra_uren_in_tijd": bool(rij["extra_uren_in_tijd"]) if "extra_uren_in_tijd" in rij.keys() else False,
        "nacht_tot": (rij["nacht_tot"] if "nacht_tot" in rij.keys() else None) or "06:00",
        "nacht_percentage": (rij["nacht_percentage"] if "nacht_percentage" in rij.keys() else None) or "50",
        "zaterdag_vanaf": (rij["zaterdag_vanaf"] if "zaterdag_vanaf" in rij.keys() else None) or "18:00",
        "feestdag_percentage": (rij["feestdag_percentage"] if "feestdag_percentage" in rij.keys() else None) or "100",
        "overwerk": bool(rij["overwerk"]) if "overwerk" in rij.keys() and rij["overwerk"] is not None else True,
        "overwerk_daguren": (rij["overwerk_daguren"] if "overwerk_daguren" in rij.keys() else None) or "9",
        "overwerk_weekuren": (rij["overwerk_weekuren"] if "overwerk_weekuren" in rij.keys() else None) or "40",
        "overwerk_weken": str(rij["overwerk_weken"]) if "overwerk_weken" in rij.keys() and rij["overwerk_weken"] is not None else "4",
        "overwerk_eerste_uren": (rij["overwerk_eerste_uren"] if "overwerk_eerste_uren" in rij.keys() else None) or "2",
        "overwerk_eerste_percentage": (
            rij["overwerk_eerste_percentage"] if "overwerk_eerste_percentage" in rij.keys() else None
        ) or "125",
        "overwerk_daarna_percentage": (
            rij["overwerk_daarna_percentage"] if "overwerk_daarna_percentage" in rij.keys() else None
        ) or "150",
    }


def vervang_perioden(perioden: list[dict]) -> None:
    with verbinding() as conn:
        conn.execute("DELETE FROM contractperioden")
        for volgorde, periode in enumerate(perioden):
            conn.execute(
                """
                INSERT INTO contractperioden (
                    volgorde, naam, geldig_vanaf, geldig_tot, uren_per_week, uurloon,
                    all_in, flex_verlof_percentage, vakantiegeld_percentage,
                    vakantiegeld_maandelijks, pensioen_percentage,
                    jaarfranchise, fulltime_uren_per_week, wga_percentage,
                    avond_vanaf, avond_percentage, zondag_percentage, zaterdag_percentage,
                    vast_maandloon, nacht_tot, nacht_percentage, zaterdag_vanaf,
                    feestdag_percentage, overwerk, overwerk_daguren, overwerk_weekuren,
                    overwerk_weken, overwerk_eerste_uren, overwerk_eerste_percentage,
                    overwerk_daarna_percentage, toeslag_in_tijd, extra_uren_in_tijd
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    volgorde,
                    periode.get("naam") or "",
                    periode.get("geldig_vanaf") or "",
                    periode.get("geldig_tot") or "",
                    _tekst(periode.get("uren_per_week")),
                    _tekst(periode.get("uurloon")),
                    1 if periode.get("all_in") else 0,
                    _tekst(periode.get("flex_verlof_percentage")),
                    _tekst(periode.get("vakantiegeld_percentage")),
                    1 if periode.get("vakantiegeld_maandelijks") else 0,
                    _tekst(periode.get("pensioen_percentage")),
                    _tekst(periode.get("jaarfranchise")),
                    _tekst(periode.get("fulltime_uren_per_week")),
                    _tekst(periode.get("wga_percentage")),
                    periode.get("avond_vanaf") or "21:00",
                    _tekst(periode.get("avond_percentage")),
                    _tekst(periode.get("zondag_percentage")),
                    _tekst(periode.get("zaterdag_percentage")),
                    1 if periode.get("vast_maandloon") else 0,
                    periode.get("nacht_tot") or "06:00",
                    _tekst(periode.get("nacht_percentage") if periode.get("nacht_percentage") not in (None, "") else "50"),
                    periode.get("zaterdag_vanaf") or "18:00",
                    _tekst(periode.get("feestdag_percentage") if periode.get("feestdag_percentage") not in (None, "") else "100"),
                    1 if periode.get("overwerk", True) else 0,
                    _tekst(periode.get("overwerk_daguren") or "9"),
                    _tekst(periode.get("overwerk_weekuren") or "40"),
                    int(periode.get("overwerk_weken") or 4),
                    _tekst(periode.get("overwerk_eerste_uren") or "2"),
                    _tekst(periode.get("overwerk_eerste_percentage") or "125"),
                    _tekst(periode.get("overwerk_daarna_percentage") or "150"),
                    1 if periode.get("toeslag_in_tijd") else 0,
                    1 if periode.get("extra_uren_in_tijd") else 0,
                ),
            )


def _wga_ongevuld(waarde) -> bool:
    """0 en leeg waren de oude standaard: de premie stond nog niet aan."""
    if waarde is None:
        return True
    tekst = str(waarde).strip().replace(",", ".")
    if not tekst:
        return True
    try:
        return Decimal(tekst) == 0
    except Exception:
        return False


def vul_wga_standaard() -> None:
    """Eenmalig de oude 0 vullen met 0,808%.

    Een bestaande installatie heeft die 0 al opgeslagen, omdat dat 'nog
    niet ingevuld' betekende. Zonder deze stap blijft de premie van de
    strook af. Wie het percentage daarna zelf op 0 zet, houdt dat: de
    vlag staat dan al.
    """
    if meta_get("wga_standaard_gezet") == "ja":
        return
    from salaris import STANDAARD_WGA_PERCENTAGE

    standaard = format(STANDAARD_WGA_PERCENTAGE, "f")
    with verbinding() as conn:
        rijen = conn.execute("SELECT id, wga_percentage FROM contractperioden").fetchall()
        for rij in rijen:
            if _wga_ongevuld(rij["wga_percentage"]):
                conn.execute(
                    "UPDATE contractperioden SET wga_percentage = ? WHERE id = ?",
                    (standaard, rij["id"]),
                )
    meta_set("wga_standaard_gezet", "ja")


def zorg_voor_standen() -> None:
    """Alleen de allereerste keer. Een leegschoongemaakte lijst blijft leeg."""
    from salaris import standaard_periode_dicts

    if meta_get("perioden_gezaaid") != "ja":
        if not perioden_dicts():
            vervang_perioden(standaard_periode_dicts())
        meta_set("perioden_gezaaid", "ja")
    vul_wga_standaard()


def _tekst(waarde) -> str:
    if waarde is None:
        return ""
    if isinstance(waarde, Decimal):
        return format(waarde, "f")
    return str(waarde)


def lees_opties() -> dict:
    pad = os.path.join(DATA_DIR, "options.json")
    if not os.path.exists(pad):
        return {}
    try:
        with open(pad, encoding="utf-8") as bestand:
            data = json.load(bestand)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def lees_geheim() -> dict:
    if not os.path.exists(GEHEIM_PATH):
        return {}
    try:
        with open(GEHEIM_PATH, encoding="utf-8") as bestand:
            data = json.load(bestand)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def schrijf_bestand_0600(pad: str, tekst: str) -> None:
    """Schrijf een geheim bestand dat vanaf het aanmaken modus 0600 heeft.

    open() gevolgd door chmod laat het bestand heel even leesbaar voor
    anderen. os.open zet de modus bij het aanmaken. Een bestand dat er al
    stond houdt anders zijn oude modus; fchmod corrigeert die vóór de inhoud.
    """
    fd = os.open(pad, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as bestand:
            bestand.write(tekst)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def schrijf_geheim(gebruikersnaam: str, wachtwoord: str | None) -> None:
    """Wachtwoord None laat het bestaande staan. Een leeg wachtwoord wist het.

    Het bestand staat in /data en niet in de repository. De add-onopties
    winnen als die zijn ingevuld; dit is de route zonder herstart. Een
    Home Assistant-backup neemt /data mee, dus ook dit bestand.
    """
    bestaand = lees_geheim()
    if wachtwoord is None:
        wachtwoord = bestaand.get("wachtwoord") or ""
    inhoud = {"gebruikersnaam": gebruikersnaam, "wachtwoord": wachtwoord}
    schrijf_bestand_0600(GEHEIM_PATH, json.dumps(inhoud))


def inloggegevens() -> tuple[str, str, str]:
    """(gebruikersnaam, wachtwoord, bron) waarbij bron addon, app of geen is.

    Zijn de add-onopties ingevuld, dan gelden die. Anders wat op de
    instellingenpagina is opgeslagen. Een half ingevuld paar telt niet:
    inloggen met alleen een gebruikersnaam heeft geen zin.
    """
    opties = lees_opties()
    naam = str(opties.get("gebruikersnaam") or "").strip()
    wachtwoord = str(opties.get("wachtwoord") or "")
    if naam and wachtwoord:
        return naam, wachtwoord, "addon"
    geheim = lees_geheim()
    naam = str(geheim.get("gebruikersnaam") or "").strip()
    wachtwoord = str(geheim.get("wachtwoord") or "")
    if naam and wachtwoord:
        return naam, wachtwoord, "app"
    return "", "", "geen"


STANDAARD_SYNC_UREN = 4
STANDAARD_MAANDEN_TERUG = 2
STANDAARD_WEKEN_VOORUIT = 5
MAX_MAANDEN_TERUG = 12
MAX_WEKEN_VOORUIT = 26


def _geheel(ruw, standaard: int, laag: int, hoog: int) -> int:
    try:
        waarde = int(ruw)
    except (TypeError, ValueError):
        return standaard
    return min(hoog, max(laag, waarde))


def sync_uren() -> int:
    """Uren tussen twee automatische keren ophalen. Instelling in de app, standaard 4."""
    return _geheel(meta_get("sync_uren"), STANDAARD_SYNC_UREN, 1, 168)


def venster() -> tuple[int, int]:
    """(maanden terug, weken vooruit) dat bij het ophalen en in de agenda's meetelt."""
    return (
        _geheel(meta_get("venster_maanden_terug"), STANDAARD_MAANDEN_TERUG, 0, MAX_MAANDEN_TERUG),
        _geheel(meta_get("venster_weken_vooruit"), STANDAARD_WEKEN_VOORUIT, 1, MAX_WEKEN_VOORUIT),
    )


def bereik(vandaag: date) -> tuple[date, date]:
    """Het venster als datums, met de instellingen van deze installatie."""
    from datums import bereik_rond

    maanden, weken = venster()
    return bereik_rond(vandaag, maanden, weken)


def zet_synchronisatie(uren: int, maanden: int, weken: int) -> None:
    meta_set("sync_uren", str(int(uren)))
    meta_set("venster_maanden_terug", str(int(maanden)))
    meta_set("venster_weken_vooruit", str(int(weken)))


def wis_synchronisatie() -> None:
    """Terug naar de standaard: 4 uur, 2 maanden terug en 5 weken vooruit."""
    for sleutel in ("sync_uren", "venster_maanden_terug", "venster_weken_vooruit"):
        meta_set(sleutel, None)


def alarm_uren() -> int:
    """Uren voor de dienst dat de herinnering afgaat. Standaard twee."""
    ruw = meta_get("alarm_uren")
    if ruw is None or ruw == "":
        return 2
    try:
        uren = int(ruw)
    except ValueError:
        return 2
    return min(48, max(0, uren))


def icloud_titel() -> str | None:
    """Het sjabloon voor de titel van een dienst in de agenda. Leeg: de oude titel."""
    return (meta_get("icloud_titel") or "").strip() or None


def zet_icloud_titel(sjabloon: str | None) -> None:
    meta_set("icloud_titel", (sjabloon or "").strip())


def zet_alarm_uren(uren: int) -> None:
    meta_set("alarm_uren", str(int(uren)))


def lees_icloud() -> dict:
    """iCloud-instellingen uit /data. Zonder bestand is alles uit.

    Href, ETag, ctag, sync-token en een hash van de laatst geschreven
    afspraken worden niet gelezen. Of een afspraak bestaat, zegt alleen de
    agenda bij Apple op het moment van de sync.
    """
    ruw = _lees_json(ICLOUD_PATH)
    return {
        "email": str(ruw.get("email") or "").strip(),
        "wachtwoord": str(ruw.get("wachtwoord") or ""),
        "aan": bool(ruw.get("aan")),
        "agenda_url": str(ruw.get("agenda_url") or ""),
        "agenda_naam": str(ruw.get("agenda_naam") or ""),
        "kenmerk": str(ruw.get("kenmerk") or ""),
    }


def schrijf_icloud(wijziging: dict) -> None:
    """Bewaar de iCloud-instellingen, modus 0600, nooit in de repository.

    wachtwoord None laat het bestaande staan. Het kenmerk wordt één keer
    gekozen: de UID's in de gedeelde agenda hangen daarvan af. Een ander
    e-mailadres hoort bij een ander account, dus de gekozen agenda vervalt.
    """
    import secrets

    bestaand = lees_icloud()
    wachtwoord = wijziging.get("wachtwoord", None)
    if wachtwoord is None:
        wachtwoord = bestaand["wachtwoord"]
    email = str(wijziging.get("email", bestaand["email"]) or "").strip()
    kenmerk = bestaand["kenmerk"] or secrets.token_hex(8)
    if "kenmerk" in wijziging and str(wijziging.get("kenmerk") or "").strip():
        # Een leeg bestand mag het kenmerk uit de agenda overnemen. Anders
        # zet de volgende sync een tweede reeks naast de bestaande diensten.
        kenmerk = str(wijziging["kenmerk"]).strip()
    # Een ander Apple-id hoort bij een ander account. Alleen als deze
    # aanroep zelf geen agenda meegeeft, vervalt de vorige keuze. Anders
    # raakt de eerste keer opslaan — e-mail en agenda samen — de agenda kwijt.
    if email != bestaand["email"] and "agenda_url" not in wijziging:
        agenda_url = ""
        agenda_naam = ""
    else:
        agenda_url = str(wijziging.get("agenda_url", bestaand["agenda_url"]) or "")
        agenda_naam = str(wijziging.get("agenda_naam", bestaand["agenda_naam"]) or "")
    inhoud = {
        "email": email,
        "wachtwoord": wachtwoord or "",
        "aan": bool(wijziging.get("aan", bestaand["aan"])),
        "agenda_url": agenda_url,
        "agenda_naam": agenda_naam,
        "kenmerk": kenmerk,
    }
    if inhoud["email"] != bestaand["email"]:
        meta_set("icloud_vorige", None)
        meta_set("icloud_vorige_voorbeeld", None)
    schrijf_bestand_0600(ICLOUD_PATH, json.dumps(inhoud))


def _lees_json(pad: str) -> dict:
    if not os.path.exists(pad):
        return {}
    try:
        with open(pad, encoding="utf-8") as bestand:
            data = json.load(bestand)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def zet_icloud_agendas(agendas: list[dict]) -> None:
    meta_set("icloud_agendas", json.dumps(agendas))


def lees_icloud_agendas() -> list[dict]:
    ruw = meta_get("icloud_agendas")
    if not ruw:
        return []
    try:
        data = json.loads(ruw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    uit = []
    for item in data:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "")
        naam = str(item.get("naam") or "")
        if url and naam:
            uit.append({"url": url, "naam": naam, "label": str(item.get("label") or naam)})
    return uit


def zet_icloud_status(verslag: str | None = None, fout: str | None = None, laatste: str | None = None) -> None:
    if laatste is not None:
        meta_set("icloud_laatste", laatste)
    if verslag is not None:
        meta_set("icloud_verslag", verslag)
    if fout is not None:
        meta_set("icloud_fout", fout)


def lees_icloud_status() -> dict:
    return {
        "laatste": meta_get("icloud_laatste") or "",
        "verslag": meta_get("icloud_verslag") or "",
        "fout": meta_get("icloud_fout") or "",
    }


def ontkoppel_icloud() -> None:
    """Apple-id, app-wachtwoord en iCloud-instellingen weg. Het kenmerk blijft, anders ontstaan dubbelen."""
    bestaand = lees_icloud()
    inhoud = {
        "email": "",
        "wachtwoord": "",
        "aan": False,
        "agenda_url": "",
        "agenda_naam": "",
        "kenmerk": bestaand["kenmerk"],
    }
    meta_set("icloud_vorige_voorbeeld", None)
    meta_set("icloud_agendas", None)
    meta_set("icloud_vorige", None)
    meta_set("icloud_concept", None)
    # De iCloud-instellingen beginnen bij een nieuwe koppeling weer op de standaard.
    # De uurcodes laten we staan: die gelden ook voor het tabblad Rooster. De titel
    # en de verlofkeuze ook: die gelden voor alle agenda's, ook die van Home Assistant.
    for sleutel in ("alarm_uren", "icloud_laatste", "icloud_verslag", "icloud_fout"):
        meta_set(sleutel, None)
    schrijf_bestand_0600(ICLOUD_PATH, json.dumps(inhoud))


def lees_icloud_concept() -> dict | None:
    """Wat je tijdens het instellen of wisselen van agenda al hebt gekozen. Nog niet in gebruik."""
    ruw = meta_get("icloud_concept")
    if not ruw:
        return None
    try:
        data = json.loads(ruw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def zet_icloud_concept(concept: dict | None) -> None:
    meta_set("icloud_concept", json.dumps(concept) if concept else None)


def zet_vorige_agenda(url: str, naam: str) -> None:
    if not url:
        meta_set("icloud_vorige", None)
        meta_set("icloud_vorige_voorbeeld", None)
        return
    meta_set("icloud_vorige", json.dumps({"url": url, "naam": naam}))
    meta_set("icloud_vorige_voorbeeld", None)


def lees_vorige_agenda() -> dict | None:
    ruw = meta_get("icloud_vorige")
    if not ruw:
        return None
    try:
        data = json.loads(ruw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not data.get("url"):
        return None
    return {"url": str(data["url"]), "naam": str(data.get("naam") or "")}


def zet_vorige_voorbeeld(voorbeeld: dict | None) -> None:
    if voorbeeld is None:
        meta_set("icloud_vorige_voorbeeld", None)
        return
    meta_set("icloud_vorige_voorbeeld", json.dumps(voorbeeld))


def lees_vorige_voorbeeld() -> dict | None:
    ruw = meta_get("icloud_vorige_voorbeeld")
    if not ruw:
        return None
    try:
        data = json.loads(ruw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def nu_iso(nu: datetime) -> str:
    return nu.replace(microsecond=0).isoformat()


# --- Uurcodes -------------------------------------------------------------

def zet_uurcodes(codes: list[dict]) -> None:
    """De lijst uit MyManus. Eerdere codes die er niet meer in staan blijven."""
    with verbinding() as conn:
        for c in codes:
            conn.execute(
                "INSERT OR REPLACE INTO uurcodes (id, code, naam, aanwezig) VALUES (?, ?, ?, ?)",
                (int(c["id"]), c.get("code") or "", c.get("naam") or "", 1 if c.get("aanwezig") else 0),
            )


def uurcode_keuzes() -> dict[int, bool]:
    with verbinding() as conn:
        return {r["id"]: bool(r["tonen"]) for r in conn.execute("SELECT id, tonen FROM uurcode_keuze")}


def lees_uurcodes() -> list[dict]:
    """Alle codes, met of de dienst standaard getoond wordt, de eigen keuze en of je ze gebruikt."""
    with verbinding() as conn:
        rijen = conn.execute("SELECT id, code, naam, aanwezig FROM uurcodes ORDER BY code, id").fetchall()
        gebruikt = {r[0] for r in conn.execute("SELECT DISTINCT uurcode_id FROM diensten WHERE uurcode_id IS NOT NULL")}
    keuzes = uurcode_keuzes()
    uit = []
    for r in rijen:
        standaard = bool(r["aanwezig"])
        tonen = keuzes.get(r["id"], standaard)
        uit.append({
            "id": r["id"], "code": r["code"], "naam": r["naam"],
            "standaard": standaard, "tonen": tonen, "gebruikt": r["id"] in gebruikt,
        })
    return uit


def zet_uurcode_keuzes(keuzes: dict[int, bool]) -> None:
    """Bewaar alleen wat afwijkt van de standaard uit MyManus."""
    with verbinding() as conn:
        standaard = {r["id"]: bool(r["aanwezig"]) for r in conn.execute("SELECT id, aanwezig FROM uurcodes")}
        for code_id, tonen in keuzes.items():
            if code_id in standaard and standaard[code_id] != tonen:
                conn.execute("INSERT OR REPLACE INTO uurcode_keuze (id, tonen) VALUES (?, ?)", (code_id, 1 if tonen else 0))
            else:
                conn.execute("DELETE FROM uurcode_keuze WHERE id = ?", (code_id,))


def wis_uurcode_keuzes() -> None:
    with verbinding() as conn:
        conn.execute("DELETE FROM uurcode_keuze")


def verlof_naar_agenda() -> bool:
    """Standaard niet: verlof staat wel in de kalender van de app, niet in de iCloud-agenda."""
    return (meta_get("verlof_naar_agenda") or "0") == "1"


# --- Home Assistant-agenda -------------------------------------------------

def ha_standaardnaam() -> str:
    """Werk plus de bedrijfsnaam uit het MyManus-adres, bijvoorbeeld "Werk Odido"."""
    bedrijf = str(lees_opties().get("tenant", "") or "").strip().strip("/")
    if not bedrijf:
        return "Werk"
    return f"Werk {bedrijf[:1].upper()}{bedrijf[1:]}"


def lees_ha() -> dict:
    """Instellingen van de Home Assistant-agenda. Standaard aan."""
    return {
        "aan": (meta_get("ha_aan") or "1") == "1",
        "entity": (meta_get("ha_entity") or "").strip(),
        "naam": (meta_get("ha_naam") or "").strip(),
        "agenda_naam": (meta_get("ha_agenda_naam") or "").strip(),
        "kenmerk": (meta_get("ha_kenmerk") or "").strip(),
    }


def schrijf_ha(wijziging: dict) -> None:
    """Bewaar de keuzes. Het kenmerk wordt één keer gekozen, zoals bij iCloud."""
    import secrets

    if "aan" in wijziging:
        meta_set("ha_aan", "1" if wijziging["aan"] else "0")
    if "entity" in wijziging:
        meta_set("ha_entity", str(wijziging["entity"] or "").strip() or None)
    if "naam" in wijziging:
        meta_set("ha_naam", str(wijziging["naam"] or "").strip() or None)
    if "agenda_naam" in wijziging:
        meta_set("ha_agenda_naam", str(wijziging["agenda_naam"] or "").strip() or None)
    if "kenmerk" in wijziging and str(wijziging["kenmerk"] or "").strip():
        meta_set("ha_kenmerk", str(wijziging["kenmerk"]).strip())
    elif not (meta_get("ha_kenmerk") or "").strip():
        meta_set("ha_kenmerk", secrets.token_hex(8))


def zet_ha_status(verslag: str = "", fout: str = "", laatste: str | None = None) -> None:
    meta_set("ha_verslag", verslag or None)
    meta_set("ha_fout", fout or None)
    if laatste:
        meta_set("ha_laatste", laatste)


def lees_ha_status() -> dict:
    return {
        "laatste": meta_get("ha_laatste") or "",
        "verslag": meta_get("ha_verslag") or "",
        "fout": meta_get("ha_fout") or "",
    }


def uurcode_markeren() -> bool:
    return (meta_get("uurcode_markeren") or "1") != "0"


def zichtbare_diensten(diensten: list[dict]) -> list[dict]:
    """Verberg diensten waarvan de uurcode niet als aanwezig geldt, tenzij je ze zelf aanzet.

    Alleen de code beslist. De standaard komt uit de lijst `presenceCodes` van
    MyManus, met jouw eigen keuze erboven. Een dienst zonder code, of met een
    code die niet in de lijst staat, blijft zichtbaar.
    """
    keuzes = uurcode_keuzes()
    with verbinding() as conn:
        standaard = {r["id"]: bool(r["aanwezig"]) for r in conn.execute("SELECT id, aanwezig FROM uurcodes")}
    uit = []
    for d in diensten:
        cid = d.get("uurcode_id")
        if cid is None:
            tonen = True
        elif cid in keuzes:
            tonen = keuzes[cid]
        else:
            # Een code die MyManus niet (meer) noemt blijft zichtbaar.
            tonen = standaard.get(cid, True)
        if tonen:
            uit.append(d)
    return uit


def afwijkende_uurcodes() -> set[int]:
    """Codes die MyManus niet als aanwezigheid ziet. Getoond krijgen ze een markering."""
    with verbinding() as conn:
        return {r["id"] for r in conn.execute("SELECT id FROM uurcodes WHERE aanwezig = 0")}


# --- Feestdagen -----------------------------------------------------------

def vervang_feestdagen(van: date, tot: date, datums: list[date]) -> None:
    """De feestdagen van deze opgehaalde week zijn de hele verzameling voor die dagen."""
    with verbinding() as conn:
        conn.execute("DELETE FROM feestdagen WHERE datum >= ? AND datum <= ?", (van.isoformat(), tot.isoformat()))
        for d in datums:
            conn.execute("INSERT OR IGNORE INTO feestdagen (datum) VALUES (?)", (d.isoformat(),))


def alle_feestdagen() -> set[date]:
    with verbinding() as conn:
        return {date.fromisoformat(r["datum"]) for r in conn.execute("SELECT datum FROM feestdagen")}
