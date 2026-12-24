"""Haal rooster, periode en verlof op en bewaar ze lokaal.

Een sync loopt eens in de zoveel uur, plus als je zelf op Vernieuwen tikt.
Tussen de weken zit een korte pauze, zodat een handmatige keer niet als een
burst aankomt. Wat eerder is opgeslagen en nu buiten het venster valt, blijft
staan: daar is de lokale database voor.
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone

from ics import extract_department_code, shift_uid, leave_uid

log = logging.getLogger("rooster")
from dates import (
    date_to_excel,
    excel_to_date,
    iso_week_days,
    weeks_in_range,
)
import manus
from manus import ManusError
from time_balance import is_time_balance, is_leave
from leave import weeks_needed

# Een jaar zonder afgesloten periodes. Geen storing: de lijst is dan leeg.
_NONE_CLOSED_PERIODS = "ERR_NO_AGREED_PERIODS"


def synchronize(client, storage, today: date, *, break_: float = 0.15, weeks=None) -> dict:
    """Retourneert een kort verslag. Persoonsgegevens zitten er niet in."""
    username, password, source = storage.credentials()
    if not manus.TENANT:
        raise ManusError("Vul eerst je bedrijfsnaam (tenant) in bij de configuratie van de add-on.")
    if source == "none":
        raise ManusError("Vul eerst je MyManus-gebruikersnaam en wachtwoord in.")

    report = {"weeks": 0, "shifts": 0, "leaves": 0, "periods": 0, "warnings": []}
    _ensure_token(client, storage, username, password)

    me = _get_retry(client, "user/me", username, password, storage)
    own = None
    if not isinstance(me, dict) or not (me.get("employeeId") or me.get("id")):
        try:
            own = _get_retry(client, "user/own", username, password, storage)
        except ManusError as error:
            if error.status != 404:
                report["warnings"].append(str(error))
    who = identity_from(me if isinstance(me, dict) else {}, own)
    if not who["node_id"] or not who["employee_id"]:
        raise ManusError("MyManus gaf geen winkel of medewerker terug. Sync gestopt.")
    storage.meta_set("node_id", who["node_id"])
    storage.meta_set("employee_id", who["employee_id"])
    if who["store"]:
        storage.meta_set("store", who["store"])
    if who["job_title"]:
        storage.meta_set("job_title", who["job_title"])

    first_day, last_day = storage.sync_range(today)
    if weeks is None:
        weeks = weeks_in_range(first_day, last_day)

    # Een week voorbij het rooster dat MyManus al heeft, geeft geen 404 maar
    # een fout. Die hoort niet op het scherm: er is nog niets gepubliceerd.
    # Een fout tussen weken die wél binnenkwamen is iets anders, en die
    # reden willen we wel zien.
    failed: list[tuple[int, int, ManusError]] = []
    last_success: tuple[int, int] | None = None
    for year, week in weeks:
        path = (
            f"node/{who['node_id']}/employee/{who['employee_id']}"
            f"/schedule/{year}/{week}/fromData"
        )
        try:
            payload = _get_retry(client, path, username, password, storage)
        except ManusError as error:
            if error.status == 404:
                continue
            failed.append((year, week, error))
            continue
        monday, sunday = iso_week_days(year, week)
        shifts = shifts_from_schedule(payload, who["store"])
        storage.replace_week(monday, sunday, shifts)
        storage.replace_holidays(monday, sunday, holidays_from_schedule(payload))
        codes = hour_codes_from_schedule(payload)
        if codes:
            storage.put_hour_codes(codes)
        report["weeks"] += 1
        report["shifts"] += len(shifts)
        last_success = (year, week)
        if break_:
            time.sleep(break_)
    for year, week, error in failed:
        if last_success is not None and (year, week) > last_success:
            log.info(
                "Week %s van %s is nog niet gepubliceerd (%s).",
                week,
                year,
                error,
            )
            continue
        report["warnings"].append(
            f"Week {week} van {year} niet opgehaald: {error}"
        )

    try:
        coming = _get_retry(
            client,
            (
                f"node/{who['node_id']}/employee/{who['employee_id']}"
                f"/schedule/{date_to_excel(today)}/upcoming"
            ),
            username,
            password,
            storage,
        )
        extra = shifts_from_coming(coming, who["store"])
        storage.save_shifts(extra)
        report["shifts"] += len(extra)
    except ManusError as error:
        if error.status != 404:
            report["warnings"].append("Het komende rooster is niet opgehaald.")

    years = sorted({first_day.year, last_day.year, today.year})
    leaves = []
    succeeded_years = []
    base = f"node/{who['node_id']}/employee/{who['employee_id']}"
    for year in years:
        # Het verlofboek en de aanvragen zijn twee lijsten. Alleen een jaar
        # waarvan minstens één van de twee binnen is, vervangt wat er stond.
        booked = _leave_listing(
            client, f"{base}/vacation/{year}", username, password, storage,
            report, f"Verlof van {year} niet opgehaald.",
        )
        requested = _leave_listing(
            client, f"{base}/vacationrequest/{year}", username, password, storage,
            report, f"Verlofaanvragen van {year} zijn niet opgehaald.",
        )
        if booked is None and requested is None:
            continue
        succeeded_years.append(year)
        leaves.extend(merge_leave(booked, requested))
    # Alleen jaren die we echt terugkregen vervangen. Een mislukte aanroep
    # mag het verlof dat vorige keer wél binnen was niet wissen.
    if succeeded_years:
        storage.replace_leave_of_years(succeeded_years, leaves)
        report["leaves"] = len(leaves)

    try:
        status = _get_retry(
            client,
            f"node/{who['node_id']}/employee/{who['employee_id']}/vacation-status",
            username,
            password,
            storage,
        )
        balance = balance_from(status)
        if balance:
            storage.save_leave_balance(balance)
    except ManusError as error:
        if error.status == 404:
            # Deze werkgever levert geen verlofsaldo. Een oud saldo zou
            # blijven staan alsof het nog klopt.
            storage.clear_leave_balance()
        else:
            report["warnings"].append("Het verlofsaldo is niet opgehaald.")

    _fetch_leave_days(client, storage, base, today, username, password, report, break_)

    _fetch_closed_periods(
        client,
        storage,
        who,
        _period_years(first_day, last_day, today),
        username,
        password,
        report,
    )

    return report


def _period_years(first_day: date, last_day: date, today: date) -> list[int]:
    """Minstens dit jaar en vorig jaar, plus elk jaar dat het roosterbereik raakt.

    Twee maanden rooster terug is te kort voor een maand die al eerder
    dichtging. Die staat anders voor altijd op gepland.
    """
    return sorted({first_day.year, last_day.year, today.year, today.year - 1})


def _fetch_closed_periods(client, storage, who, years, username, password, report) -> None:
    """Bewaar elk afgesloten overzicht één keer, en de nieuwste elke sync.

    additionalinfo/agreedperiod-summary bestaat niet: die aanroep is altijd
    404 en leverde dus nooit een oudere maand. De ESS-module report-period-ess
    vraagt de periodes per jaar op en daarna één samenvatting per periode.
    Een afgesloten periode verandert niet meer. De nieuwste kan net dicht
    zijn, dus die halen we altijd opnieuw. Lukt dat niet, dan blijft
    lastagreedperiod-summary de terugval voor in elk geval de laatste maand.
    """
    employee = who["employee_id"]
    node = who["node_id"]
    known = _known_period_ids(storage)
    found: dict[int, dict] = {}

    for year in years:
        path = f"node/{node}/employee/{employee}/salary-period/{year}"
        try:
            payload = _get_retry(client, path, username, password, storage)
        except ManusError as error:
            if _empty_year_list(error):
                continue
            _warn(report, f"De afgesloten periodes van {year} zijn niet opgehaald.")
            continue
        for period in periods_from_list(payload):
            found[period["period_id"]] = period

    newest_id = _latest_period_id(
        client, employee, username, password, storage, report, found
    )
    closed_until = (found.get(newest_id) or {}).get("last_day") if newest_id is not None else None

    needed = {pid for pid in found if pid not in known}
    if closed_until is not None:
        storage.mark_upcoming_periods(closed_until)
        # Een komende periode die we nog niet kenden, halen we niet binnen:
        # alleen de eerstvolgende twee tellen (hieronder).
        needed = {pid for pid in needed if (found[pid].get("last_day") or date.min) <= closed_until}
    if newest_id is not None:
        needed.add(newest_id)
    if closed_until is not None:
        # Een periode die nu dicht is maar als verwachting is bewaard (of van
        # vóór 1.15.0 is, zonder vlag), nog één keer opnieuw: nu staat er het
        # echte overzicht. Daarna staat de vlag goed en blijft hij met rust.
        for summary in storage.all_summaries():
            last_day = summary.get("last_day")
            if summary.get("closed") is not True and last_day is not None and last_day <= closed_until:
                needed.add(int(summary["period_id"]))
        # De lopende en de volgende periode zijn een verwachting uit het
        # rooster. Die verandert met het rooster, dus elke sync opnieuw.
        open_periods = sorted(
            (p for p in found.values() if p.get("last_day") and p["last_day"] > closed_until),
            key=lambda p: (p["last_day"], p["period_id"]),
        )
        needed.update(p["period_id"] for p in open_periods[:OPEN_PERIOD_COUNT])

    fetched: set[int] = set()
    for pid in sorted(needed, key=lambda value: _sort_key(value, found))[:MAX_PERIODS_PER_SYNC]:
        path = f"additionalinfo/periodsummary/{employee}/{pid}"
        try:
            payload = _get_retry(client, path, username, password, storage)
        except ManusError as error:
            # Alleen de code "geen periodes" is stil. Een 404 op dit adres
            # is iets anders dan een lege jaarlijst en hoort in het verslag.
            if not _none_closed_periods(error):
                _warn(report, "Een periodeoverzicht is niet opgehaald.")
            continue
        fetched.update(_save_summaries(storage, payload, report, closed_until))

    if newest_id is not None and newest_id in fetched:
        return
    path = f"additionalinfo/lastagreedperiod-summary/{employee}"
    try:
        payload = _get_retry(client, path, username, password, storage)
    except ManusError as error:
        if not _none_closed_periods(error):
            _warn(report, "Een periodeoverzicht is niet opgehaald.")
        return
    _save_summaries(storage, payload, report, closed_until or _fallback_date(payload))


def _fallback_date(payload):
    """lastagreedperiod-summary is per definitie afgesloten."""
    one = summary_from(payload) if isinstance(payload, dict) else None
    return (one or {}).get("last_day")


def _sort_key(period_id: int, found: dict[int, dict]):
    period = found.get(period_id) or {}
    return (period.get("last_day") or date.min, period_id)


def _known_period_ids(storage) -> set[int]:
    ids = set()
    for summary in storage.all_summaries():
        period_id = summary.get("period_id")
        if period_id is None:
            continue
        ids.add(int(period_id))
    return ids


def _latest_period_id(client, employee, username, password, storage, report, found) -> int | None:
    """Id uit lastagreedperiod, anders de periode met de laatste einddatum.

    De jaarlijst staat waarschijnlijk nieuwste-eerst. Daar leunen we niet op,
    anders verversen we de verkeerde maand als de volgorde andersom is.
    """
    path = f"additionalinfo/lastagreedperiod/{employee}"
    try:
        payload = _get_retry(client, path, username, password, storage)
    except ManusError as error:
        if not _none_closed_periods(error):
            _warn(report, "De laatst afgesloten periode is niet opgehaald.")
        payload = None
    period = period_from(payload)
    if period is not None:
        found.setdefault(period["period_id"], period)
        return period["period_id"]
    newest = _latest_period(list(found.values()))
    if newest is None:
        return None
    return newest["period_id"]


def _warn(report: dict, text: str) -> None:
    report["warnings"].append(text)
    log.warning("%s", text)


def _none_closed_periods(error: ManusError) -> bool:
    """Alleen de herkenbare code is een leeg antwoord.

    Een 404 op een ander adres — een samenvatting, de laatste periode —
    is geen leeg jaar. Die hoort als waarschuwing in het sync-verslag.
    """
    if error.status == 401:
        return False
    content = getattr(error, "content", None)
    if not isinstance(content, dict):
        return False
    detail = content.get("detail")
    return isinstance(detail, dict) and detail.get("message") == _NONE_CLOSED_PERIODS


def _empty_year_list(error: ManusError) -> bool:
    """De lijst per jaar: 404 of de code 'geen periodes' is een leeg jaar."""
    if error.status == 401:
        return False
    if error.status == 404:
        return True
    return _none_closed_periods(error)


def _save_summaries(storage, payload, report, closed_until=None) -> set[int]:
    """Bewaar de samenvattingen. Een periode die eindigt op of voor de laatst
    afgesloten periode is afgesloten; een latere is een verwachting."""
    ids = set()
    for summary in summaries_from_response(payload):
        if summary.get("period_id") is None:
            continue
        last_day = summary.get("last_day")
        if closed_until is not None and last_day is not None:
            summary["closed"] = last_day <= closed_until
        storage.save_summary(summary)
        report["periods"] += 1
        ids.add(int(summary["period_id"]))
    return ids


def _ensure_token(client, storage, username: str, password: str) -> None:
    """Hergebruik het token tot het bijna afloopt.

    Elke sync opnieuw inloggen is onnodig: het token blijft een tot veertien
    dagen geldig, en een wachtwoord dat om de paar uur langs de server gaat
    is een grotere kans op een blokkade dan een verlopen sessie.
    """
    token = storage.meta_get("access_token")
    valid_until = storage.meta_get("token_valid_until")
    if token and valid_until:
        try:
            last_day = datetime.fromisoformat(valid_until)
        except ValueError:
            last_day = None
        if last_day is not None and last_day > datetime.now(timezone.utc) + timedelta(minutes=5):
            client.token = token
            return
    _save_token(storage, client.login(username, password))


def _save_token(storage, answer: dict) -> None:
    seconds = int(answer.get("expires_in") or 12 * 3600)
    # Een paar minuten speling, zodat we niet nét op het verloopmoment starten.
    last_day = datetime.now(timezone.utc) + timedelta(seconds=max(300, seconds - 300))
    storage.meta_set("access_token", answer["access_token"])
    storage.meta_set("token_valid_until", last_day.replace(microsecond=0).isoformat())


def _get_retry(client, path: str, username: str, password: str, storage=None):
    try:
        return client.get_json(path)
    except ManusError as error:
        if error.status != 401:
            raise
        # Een verlopen token is de normale gang van zaken, niet een storing.
        # Eén keer opnieuw inloggen en hetzelfde verzoek herhalen.
        answer = client.login(username, password)
        if storage is not None:
            _save_token(storage, answer)
        return client.get_json(path)


def identity_from(me: dict, own=None) -> dict:
    """Winkel en medewerker uit user/me, en anders uit user/own.

    Die id's horen niet vast in de code: ze verschillen per persoon en komen
    pas na het inloggen beschikbaar.
    """
    node = me.get("nodeId")
    employee = me.get("employeeId") or None
    store = me.get("nodeName") or ""
    job_title = me.get("funcName") or ""
    if not employee:
        source = own
        if isinstance(source, list) and source:
            source = source[0]
        if isinstance(source, dict):
            employee = source.get("employeeId") or source.get("id")
            node = node or source.get("nodeId")
            store = store or source.get("nodeName") or ""
    return {
        "node_id": node,
        "employee_id": employee,
        "store": store,
        "job_title": job_title,
    }


def _break_listing(entry: dict) -> list[tuple[int, int]]:
    breaks = []
    for break_ in entry.get("breaks") or []:
        if not isinstance(break_, dict):
            continue
        if break_.get("from") is None or break_.get("to") is None:
            continue
        breaks.append((int(break_["from"]), int(break_["to"])))
    return breaks


def _name_and_code(source: dict, name_key: str, code_key: str) -> tuple[str, str]:
    if not isinstance(source, dict):
        return "", ""
    return str(source.get(name_key) or ""), source.get(code_key)


def _department_of(entry: dict, departments: dict, department_id) -> tuple[str, str]:
    """Naam en code. Het weekrooster heeft ze op de afdeling, upcoming op de regel."""
    name, code = "", ""
    if department_id is not None and str(department_id) in departments:
        name, code = _name_and_code(departments[str(department_id)], "name", "code")
    if entry.get("departmentName"):
        name = entry.get("departmentName") or name
    if entry.get("departmentCode") not in (None, ""):
        code = entry.get("departmentCode")
    return name or "", code


def _store_of(entry: dict, stores: dict, fallback: str) -> tuple[str, str]:
    """Winkelnaam uit de node, plus de winkelcode voor de notitie."""
    name, code = fallback or "", ""
    node = entry.get("nodeId")
    if node and str(node) in stores:
        found, found_code = _name_and_code(stores[str(node)], "name", "code")
        name = found or name
        code = found_code
    if entry.get("nodeName"):
        name = entry.get("nodeName") or name
    if entry.get("nodeCode") not in (None, ""):
        code = entry.get("nodeCode")
    return name or "", "" if code is None else code


def _source_id(entry: dict) -> str | None:
    """Id van de roosterregel, als MyManus die meestuurt.

    Weekrooster en upcoming gebruiken niet dezelfde sleutel. Beide paden
    kijken hier, anders wordt dezelfde dienst twee keer gezet.
    """
    if not isinstance(entry, dict):
        return None
    for key in ("id", "entryId", "scheduleEntryId"):
        value = entry.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return None


def _shift_from_entry(
    date_: date,
    entry: dict,
    store: str,
    department: str,
    department_id,
    store_code: str = "",
    department_code: str = "",
    source_id: str | None = None,
    order: int = 1,
) -> dict | None:
    if entry.get("startTime") is None or entry.get("endTime") is None:
        return None
    start = int(entry["startTime"])
    end = int(entry["endTime"])
    total = entry.get("totalTime")
    if total is None:
        # Zonder totalTime is de dienst de kloktijd min de pauze, één keer.
        # Bij een nachtdienst (einde vóór het begin) hoort die pauze niet
        # nog een keer van het stuk na middernacht af.
        if end >= start:
            span = end - start
        else:
            span = (24 * 60 - start) + end
        break_ = int(entry.get("breakTime") or 0)
        total = max(0, span - break_)
    return {
        "date": date_,
        "start_minutes": start,
        "end_minutes": end,
        "break_minutes": int(entry.get("breakTime") or 0),
        "total_minutes": int(total),
        "store": entry.get("nodeName") or store or "",
        "store_code": str(store_code or ""),
        "department": entry.get("departmentName") or department or "",
        "department_code": extract_department_code(department_code),
        "department_id": int(department_id) if department_id not in (None, "") else None,
        "breaks": _break_listing(entry),
        "unique_key": shift_uid(date_, source_id, order),
        "hour_code_id": int(entry["hourCodeId"]) if str(entry.get("hourCodeId") or "").isdigit() else None,
        "present": None if entry.get("isPresence") is None else int(bool(entry.get("isPresence"))),
    }


def hour_codes_from_schedule(payload) -> list[dict]:
    """De codes met omschrijving uit MyManus, en of ze als aanwezigheid gelden."""
    if not isinstance(payload, dict):
        return []
    present = {int(x) for x in payload.get("presenceCodes") or [] if str(x).isdigit()}
    out = []
    for key, c in (payload.get("hourCodes") or {}).items():
        if isinstance(c, dict) and str(key).isdigit():
            out.append({
                "id": int(key), "code": str(c.get("code") or ""),
                "name": str(c.get("name") or ""), "present": int(key) in present,
            })
    return out


def holidays_from_schedule(payload) -> list[date]:
    """Dagen waarop MyManus een feestdag meegeeft. Een naam stuurt MyManus niet mee."""
    if not isinstance(payload, dict):
        return []
    out = []
    for day in payload.get("schedule") or []:
        if isinstance(day, dict) and day.get("holiday"):
            date_ = excel_to_date(day.get("date"))
            if date_ is not None:
                out.append(date_)
    return out


def shifts_from_schedule(payload, store_fallback: str = "") -> list[dict]:
    if not isinstance(payload, dict):
        return []
    departments = payload.get("departments") or {}
    stores = payload.get("nodes") or {}
    out = []
    for day in payload.get("schedule") or []:
        if not isinstance(day, dict):
            continue
        date_ = excel_to_date(day.get("date"))
        if date_ is None:
            continue
        out.extend(_shifts_on_day(
            date_, day.get("entries") or [], store_fallback, departments, stores
        ))
    return out


def shifts_from_coming(payload, store_fallback: str = "") -> list[dict]:
    if not isinstance(payload, dict):
        return []
    out = []
    for key, entries in payload.items():
        if not str(key).isdigit() or not isinstance(entries, list):
            continue
        date_ = excel_to_date(int(key))
        if date_ is None:
            continue
        out.extend(_shifts_on_day(date_, entries, store_fallback, {}, {}))
    return out


def _shifts_on_day(date_, entries, store_fallback, departments, stores) -> list[dict]:
    """Volgorde telt alleen de diensten zonder id, in de volgorde van de API."""
    out = []
    without_id = 0
    seen: dict[str, int] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("startTime") is None or entry.get("endTime") is None:
            continue
        source = _source_id(entry)
        if source:
            # Geeft MyManus twee regels op één dag hetzelfde id, dan krijgt de tweede
            # een eigen sleutel. Anders overschrijft hij de eerste.
            seen[source] = seen.get(source, 0) + 1
            if seen[source] > 1:
                source = f"{source}-{seen[source]}"
            order = 1
        else:
            without_id += 1
            order = without_id
        department_id = entry.get("departmentId")
        department, department_code = _department_of(entry, departments, department_id)
        store, store_code = _store_of(entry, stores, store_fallback)
        shift = _shift_from_entry(
            date_,
            entry,
            store,
            department,
            department_id,
            store_code,
            department_code,
            source,
            order,
        )
        if shift:
            out.append(shift)
    return out


# Per sync hooguit zoveel weken extra: de eerste keer duurt het zo hooguit een
# paar keer synchroniseren, en een sync blijft kort.
MAX_LEAVE_WEEKS = 25

# De lopende en de volgende periode worden elke sync opnieuw opgehaald.
OPEN_PERIOD_COUNT = 2
MAX_PERIODS_PER_SYNC = 20


def leave_days_from_schedule(payload) -> dict[str, int | None]:
    """{datum: minuten} van de dagen waarop het rooster verlof zegt.

    Op een verlofdag staan in het rooster de uren die je die dag had moeten
    werken; die gaan van het verlof af. Een dag waarop maar een deel verlof is,
    geeft None: daar is niet te zien welk deel van de uren verlof is.
    """
    out: dict[str, int | None] = {}
    days = payload.get("schedule") if isinstance(payload, dict) else None
    for day in days or []:
        if not isinstance(day, dict):
            continue
        date_ = excel_to_date(day.get("date"))
        leave = [v for v in (day.get("vacation") or []) if isinstance(v, dict)]
        if date_ is None or not leave:
            continue
        if any(v.get("isPartial") for v in leave):
            out[date_.isoformat()] = None
            continue
        total = 0
        for entry in day.get("entries") or []:
            minutes = _minutes_value(entry.get("totalTime")) if isinstance(entry, dict) else None
            total += minutes or 0
        out[date_.isoformat()] = int(total)
    return out


def _fetch_leave_days(client, storage, base, today, username, password, report, break_=0.15) -> None:
    """Haal het rooster van afgelopen verlofweken één keer op.

    MyManus zet geen uren bij een verlofregel, maar het rooster wel bij elke
    verlofdag. Een voorbije week verandert niet meer, dus hij wordt bewaard
    en niet opnieuw opgehaald.
    """
    balance = storage.read_leave_balance() or {}
    try:
        from_ = date.fromisoformat(balance.get("year_start") or "")
    except ValueError:
        from_ = date(today.year, 1, 1)
    saved = storage.read_leave_days()
    days, done = saved["days"], set(saved["done"])
    needed = [
        (year, week) for year, week in weeks_needed(storage.all_leave(), from_, today)
        if f"{year}-{week:02d}" not in done
    ][:MAX_LEAVE_WEEKS]
    if not needed:
        return
    changed = False
    for year, week in needed:
        path = f"{base}/schedule/{year}/{week}/fromData"
        try:
            payload = _get_retry(client, path, username, password, storage)
        except ManusError as error:
            if error.status == 404:
                continue
            _warn(report, "De uren van het opgenomen verlof zijn niet allemaal opgehaald.")
            break
        monday, sunday = iso_week_days(year, week)
        for key in [k for k in days if monday.isoformat() <= k <= sunday.isoformat()]:
            del days[key]
        days.update(leave_days_from_schedule(payload))
        done.add(f"{year}-{week:02d}")
        changed = True
        if break_:
            time.sleep(break_)
    if changed:
        storage.save_leave_days(days, list(done))


def _leave_listing(client, path, username, password, storage, report, notice):
    """De lijst, of None als de aanroep mislukte.

    404 is 'dit jaar is er niets', geen fout. Dan blijft de andere bron
    (verlofboek of aanvraag) wél meetellen.
    """
    try:
        return _get_retry(client, path, username, password, storage)
    except ManusError as error:
        if error.status != 404:
            report["warnings"].append(notice)
        return None


def merge_leave(booked, requested) -> list[dict]:
    """Verlofboek en aanvragen, één keer per MyManus-id.

    Het geboekte verlof wint van een aanvraag met hetzelfde id, behalve als
    alleen de aanvraag al goedgekeurd is en het boek nog 'aangevraagd' zegt.
    """
    chosen: dict[str, dict] = {}
    without_id = []
    for source in (booked, requested):
        if source is None:
            continue
        for leave in leave_from_list(source):
            key = leave.get("source_id")
            if not key:
                without_id.append(leave)
                continue
            current = chosen.get(key)
            if current is None or (current.get("requested") and not leave.get("requested")):
                chosen[key] = leave
    out = list(chosen.values()) + without_id
    out.sort(key=lambda leave: (leave["first_day"], leave["last_day"], leave.get("source_id") or ""))
    return out


def leave_from_list(payload) -> list[dict]:
    if isinstance(payload, dict):
        payload = (
            payload.get("entries")
            or payload.get("items")
            or payload.get("vacations")
            or payload.get("requests")
            or []
        )
    if not isinstance(payload, list):
        return []
    out = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        if _rejected(item):
            continue
        first_day = _leave_date(item, "fromDate", "fromDateTime")
        last_day = _leave_date(item, "toDate", "toDateTime") or first_day
        if first_day is None or last_day is None:
            continue
        if last_day < first_day:
            first_day, last_day = last_day, first_day
        code = item.get("abbr") or ""
        source_id = _leave_id(item)
        times = _leave_times(item)
        own = (item.get("description") or "").strip()
        if own == "Verlof (handmatige invoer)":
            own = ""
        out.append({
            "first_day": first_day,
            "last_day": last_day,
            "code": code,
            "description": own,
            "memo": (item.get("memo") or "").strip(),
            "kind": (item.get("hcodeDescription") or "").strip(),
            "partial": times is not None,
            "from_minutes": None if times is None else times[0],
            "to_minutes": None if times is None else times[1],
            "requested": _requested(item),
            "duration_minutes": _leave_minutes(item),
            "source_id": source_id,
            "unique_key": leave_uid(first_day, last_day, code, source_id),
        })
    return out


def _leave_minutes(item: dict):
    """Uren op dit verlof, in minuten, of None als MyManus ze niet stuurde.

    totalTime en hours zijn minuten, hetzelfde als bij een dienst en bij
    het verlofsaldo. Een los getal 6 is dan zes minuten, niet zes uur.
    """
    for key in ("totalTime", "hours", "duration", "minutes"):
        if key not in item or item[key] in (None, ""):
            continue
        minutes = _minutes_value(item[key])
        if minutes is None or minutes < 0:
            continue
        return minutes
    return None


def _leave_id(item: dict) -> str | None:
    value = item.get("id")
    if value in (None, ""):
        return None
    return str(value).strip()


def _rejected(item: dict) -> bool:
    note = item.get("rejectionNote")
    return note is not None and str(note).strip() != ""


def _requested(item: dict) -> bool:
    """processed false is nog in behandeling. Geen veld betekent geboekt."""
    if _rejected(item):
        return False
    processed = item.get("processed")
    if processed is False or processed == 0:
        return True
    if isinstance(processed, str) and processed.strip().lower() in ("false", "0", "nee"):
        return True
    return False


def _leave_date(item: dict, key: str, time_key: str):
    raw = item.get(key)
    day = excel_to_date(raw)
    if day is None and isinstance(raw, str) and len(raw) >= 10 and raw[4] == "-":
        try:
            day = date.fromisoformat(raw[:10])
        except ValueError:
            day = None
    if day is None:
        day = _date_from_text(item.get(time_key))
    return day


def _date_from_text(value) -> date | None:
    if not isinstance(value, str) or len(value) < 10 or value[4] != "-":
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _clock_from_text(value) -> int | None:
    if not isinstance(value, str) or "T" not in value:
        return None
    time_ = value.split("T", 1)[1]
    piece = time_[:8]
    delen = piece.split(":")
    if len(delen) < 2:
        return None
    try:
        hour = int(delen[0])
        minute = int(delen[1])
    except ValueError:
        return None
    total = hour * 60 + minute
    if total < 0 or total > 23 * 60 + 59:
        return None
    return total


def _minutes_field(item: dict, key: str) -> int | None:
    value = item.get(key)
    if value is None or value == "":
        return None
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return None
    if minutes < 0 or minutes > 23 * 60 + 59:
        return None
    return minutes


def _leave_times(item: dict) -> tuple[int, int] | None:
    """Kloktijden, of None als het een hele dag is.

    fromTime/toTime gaan voor de tijd in fromDateTime/toDateTime. Ontbreekt
    het begin, dan is het 00:00. Ontbreekt het eind, dan is het 23:59.
    00:00 tot 23:59 zonder expliciete tijd blijft een hele dag.
    """
    start = _minutes_field(item, "fromTime")
    end = _minutes_field(item, "toTime")
    start_dt = _clock_from_text(item.get("fromDateTime"))
    end_dt = _clock_from_text(item.get("toDateTime"))
    explicit = start is not None or end is not None
    deviating = (start_dt not in (None, 0)) or (end_dt not in (None, 23 * 60 + 59))
    if not explicit and not deviating:
        return None
    first_day = start if start is not None else (start_dt if start_dt is not None else 0)
    last_day = end if end is not None else (end_dt if end_dt is not None else 23 * 60 + 59)
    return first_day, last_day


_BALANCE_FIELDS = {
    "start": "start",
    "cutOff": "expiry",
    "holidayEntitlement": "entitlement",
    "used": "used",
    "corrections": "corrections",
    "end": "end",
}


def _amount(value, digits: int | None = None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return round(float(value), digits) if digits is not None else float(value)


def _balance_block(block) -> dict | None:
    """Eén saldoblok van MyManus: start, verval, recht, gebruikt, correcties, eind.

    Het veld heet hours, maar de waarde is minuten: 1800 is 30 uur, en het
    rooster doet hetzelfde met totalTime. Dagen staan er los naast.
    """
    if not isinstance(block, dict):
        return None
    out: dict = {}
    for source, name in _BALANCE_FIELDS.items():
        value = block.get(source)
        if isinstance(value, dict):
            out[name] = {
                "minutes": _amount(value.get("hours")),
                "days": _amount(value.get("days"), 2),
            }
    if not out:
        return None
    if isinstance(block.get("name"), str) and block["name"].strip():
        out["name"] = block["name"].strip()
    return out


def _accounts(current, finish) -> list[dict]:
    current = current if isinstance(current, dict) else {}
    finish = finish if isinstance(finish, dict) else {}

    def key(value):
        try:
            return (0, int(value))
        except (TypeError, ValueError):
            return (1, str(value))

    out = []
    for key_id in sorted(set(current) | set(finish), key=key):
        now, soon = _balance_block(current.get(key_id)), _balance_block(finish.get(key_id))
        if now is None and soon is None:
            continue
        name = (now or {}).get("name") or (soon or {}).get("name") or str(key_id)
        out.append({"id": str(key_id), "name": name, "current": now, "finish": soon})
    return out


def balance_from(payload) -> dict | None:
    """Het verlofsaldo van MyManus, zonder persoonsgegevens.

    nu_minuten en einde_minuten blijven bestaan voor het maandscherm.
    Alles wat MyManus erbij zet, gaat mee: de peildatum, het verlofjaar,
    of het in dagen is, en elke rekening apart.
    """
    if not isinstance(payload, dict):
        return None
    current = _balance_block(payload.get("currentSumBalance"))
    finish = _balance_block(payload.get("endSumBalance"))

    def end(block, key):
        value = ((block or {}).get(key) or {}).get("minutes")
        return value

    poll = excel_to_date(payload.get("calculatedTo"))
    start = excel_to_date(payload.get("vacationYearStart"))
    last_day = excel_to_date(payload.get("vacationYearEnd"))
    return {
        "now_minutes": end(current, "end"),
        "finish_minutes": end(finish, "end"),
        "accrual_minutes": end(finish, "entitlement"),
        "taken_minutes": end(finish, "used"),
        "reference_date": poll.isoformat() if poll else None,
        "year_start": start.isoformat() if start else None,
        "year_end": last_day.isoformat() if last_day else None,
        "in_days": bool(payload.get("inDays")),
        "not_calculated": bool(payload.get("notCalculated")),
        "current": current,
        "finish": finish,
        "accounts": _accounts(payload.get("currentBalances"), payload.get("endBalances")),
    }


def period_from(payload) -> dict | None:
    """Eén afgesloten periode uit de jaarlijst of uit lastagreedperiod."""
    if not isinstance(payload, dict) or payload.get("id") is None:
        return None
    try:
        period_id = int(payload["id"])
    except (TypeError, ValueError):
        return None
    year = payload.get("year")
    try:
        year = int(year) if year is not None else None
    except (TypeError, ValueError):
        year = None
    return {
        "period_id": period_id,
        "name": payload.get("name") or "",
        "first_day": excel_to_date(payload.get("fromDate")),
        "last_day": excel_to_date(payload.get("toDate")),
        "year": year,
    }


def periods_from_list(payload) -> list[dict]:
    if not isinstance(payload, list):
        return []
    out = []
    seen = set()
    for item in payload:
        period = period_from(item)
        if period is None or period["period_id"] in seen:
            continue
        seen.add(period["period_id"])
        out.append(period)
    return out


def _latest_period(periods: list[dict]) -> dict | None:
    if not periods:
        return None
    return max(
        periods,
        key=lambda period: (period.get("last_day") or date.min, period["period_id"]),
    )


def _minutes_value(value):
    """Een urenveld uit MyManus, in minuten.

    realizedHours en plusMinusGained zijn kale getallen. Een balans kan
    hetzelfde getal in een dict stoppen onder hours. Dat veld heet hours,
    maar de waarde is minuten, net als bij het verlofsaldo.
    """
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, dict):
        if "hours" in value:
            return _minutes_value(value.get("hours"))
        if "minutes" in value:
            return _minutes_value(value.get("minutes"))
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _is_time_balance(name: str) -> bool:
    return is_time_balance(name)


def _is_leave(name: str) -> bool:
    return is_leave(name)


def balance_from_list(balances) -> tuple[float | None, float | None]:
    """Begin- en eindsaldo uit balances[], in minuten.

    Staan er meerdere saldi in, dan alleen het plus/min-saldo. Eén saldo
    zonder herkenbare naam gebruiken we wel. Een lijst die alleen verlof
    is, niet: dat is een ander saldo. De ruwe lijst zelf bewaren we niet.
    """
    if not isinstance(balances, list):
        return None, None
    candidates = []
    for item in balances:
        if not isinstance(item, dict):
            continue
        begin = _minutes_value(item.get("beginBalance"))
        end = _minutes_value(item.get("endBalance"))
        if begin is None and end is None:
            continue
        name = str(item.get("name") or item.get("description") or "")
        candidates.append((name, begin, end))
    if not candidates:
        return None, None
    matching = [candidate for candidate in candidates if _is_time_balance(candidate[0])]
    if matching:
        chosen = matching[-1]
    elif len(candidates) == 1 and not _is_leave(candidates[0][0]):
        chosen = candidates[0]
    else:
        return None, None
    return chosen[1], chosen[2]


def weeks_from_listing(weeks) -> list[dict]:
    """De weken van een periode: weeknummer, uren en toeslag, in minuten."""
    out = []
    for week in weeks if isinstance(weeks, list) else []:
        if not isinstance(week, dict) or week.get("weekId") is None:
            continue
        out.append({
            "week": week.get("weekId"),
            "realized_minutes": _minutes_value(week.get("realization")) or 0,
            "compensation_minutes": _minutes_value(week.get("compensation")) or 0,
        })
    return out


def balances_from_list(balances) -> list[dict]:
    """Alle saldi van een periode, met de naam van MyManus, in minuten."""
    out = []
    for item in balances if isinstance(balances, list) else []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("description") or "").strip()
        begin = _minutes_value(item.get("beginBalance"))
        end = _minutes_value(item.get("endBalance"))
        if not name or (begin is None and end is None):
            continue
        out.append({"name": name, "begin_minutes": begin, "end_minutes": end})
    return out


def summary_from(payload) -> dict | None:
    if not isinstance(payload, dict) or "selectedPeriod" not in payload:
        return None
    chosen = payload.get("selectedPeriod") or {}
    if not isinstance(chosen, dict):
        return None
    begin, end = balance_from_list(payload.get("balances"))
    return {
        "weeks": weeks_from_listing(payload.get("weeks")),
        "balances": balances_from_list(payload.get("balances")),
        "period_id": chosen.get("id"),
        "name": chosen.get("name") or "",
        "first_day": excel_to_date(chosen.get("fromDate")),
        "last_day": excel_to_date(chosen.get("toDate")),
        "year": chosen.get("year"),
        "realized_minutes": payload.get("realizedHours") or 0,
        "compensation_minutes": payload.get("compensationGained") or 0,
        "time_balance_minutes": payload.get("plusMinusGained"),
        "leave_minutes": payload.get("vacationUsed") or 0,
        "surcharges": payload.get("allowances"),
        "manus_begin_minutes": begin,
        "manus_end_minutes": end,
    }


def summaries_from_response(payload) -> list[dict]:
    if isinstance(payload, list):
        return [s for item in payload if (s := summary_from(item))]
    one = summary_from(payload)
    if one:
        return [one]
    if isinstance(payload, dict):
        out = []
        for value in payload.values():
            found = summary_from(value)
            if found:
                out.append(found)
        return out
    return []
