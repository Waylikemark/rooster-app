"""Wekkerregels: welke wekkertijd hoort bij welke dienst.

Een regel zegt: een dienst op dit filiaal, met een van deze uurcodes en deze
begintijd, krijgt een wekker op deze tijd. Past een dienst bij geen enkele regel, dan
staat er "onbekend" en kiest de gebruiker zelf. De app zet alleen een regel
in de notitie van de afspraak ("Wekker: 08:10"). Het zetten van de wekker zelf
doet de iPhone, met een opdracht in de app Opdrachten.

De regels zijn gewone tekst, geen persoonlijke gegevens, en staan in de
instellingen. Er zijn geen standaardregels: elke werkgever en elk filiaal is anders.
"""
from __future__ import annotations

import re
from datetime import date

UNKNOWN = "onbekend"
_CLOCK = re.compile(r"^\s*(\d{1,2})[:.]?(\d{2})\s*$")


def clock_to_minutes(text) -> int | None:
    """"9:45", "09:45", "9.45" en "0945" worden 585. Alles wat geen klokkentijd is geeft None."""
    found = _CLOCK.match(str(text or ""))
    if not found:
        return None
    hour, minute = int(found.group(1)), int(found.group(2))
    if hour > 23 or minute > 59:
        return None
    return hour * 60 + minute


def minutes_to_clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _key(text) -> str:
    return " ".join(str(text or "").split()).casefold()


def rules_from_form(branches, hour_codes_per_row, start_times, alarm_times, removed=()) -> tuple[list[dict], str]:
    """Regels uit de rijen van het formulier. Geeft (regels, foutmelding).

    `uurcodes_per_rij` is per rij een lijst met de aangevinkte uurcodes. Een
    volledig lege rij of een rij met het vinkje "verwijderen" valt weg. Een
    half ingevulde rij, een tijd die geen tijd is, een wekker op of na het
    begin van de dienst en een dubbele regel (zelfde filiaal en begintijd met
    een uurcode die al in een andere regel staat) zijn fouten. Bij een fout
    wordt er niets opgeslagen.
    """
    rules: list[dict] = []
    seen: set[tuple[str, str, int]] = set()
    deleted = set(map(str, removed))
    rows = list(zip(branches, hour_codes_per_row, start_times, alarm_times))
    for number, (branch, codes, begin, alarm) in enumerate(rows):
        if str(number) in deleted:
            continue
        branch = " ".join(str(branch or "").split())
        codes = list(dict.fromkeys(" ".join(str(c).split()) for c in codes if str(c).strip()))
        begin, alarm = str(begin or "").strip(), str(alarm or "").strip()
        if not (branch or codes or begin or alarm):
            continue
        if not (branch and codes and begin and alarm):
            return [], f"Rij {number + 1} is half ingevuld. Vul filiaal, minstens één uurcode, begintijd en wekker in, of laat de hele rij leeg."
        begin_min, alarm_min = clock_to_minutes(begin), clock_to_minutes(alarm)
        if begin_min is None or alarm_min is None:
            return [], f"Rij {number + 1}: vul de tijden in als uu:mm, bijvoorbeeld 09:45."
        if alarm_min >= begin_min:
            return [], f"Rij {number + 1}: de wekker moet vóór het begin van de dienst gaan."
        for code in codes:
            key = (_key(branch), _key(code), begin_min)
            if key in seen:
                return [], f"Rij {number + 1}: uurcode {code} staat al in een andere regel met hetzelfde filiaal en dezelfde begintijd."
            seen.add(key)
        rules.append({"branch": branch, "hour_codes": codes, "begin": begin_min, "alarm": alarm_min})
    return rules, ""


def alarm_time(shift: dict, codes: dict, rules: list[dict]) -> int | None:
    """De wekker in minuten, of None als geen enkele regel bij de dienst past.

    Het filiaal mag de naam zijn ("Sittard") of de code ("3176"). De uurcode is
    de korte code ("99"), niet de naam.
    """
    branches = {_key(shift.get("store")), _key(shift.get("store_code"))} - {""}
    code, _name = codes.get(shift.get("hour_code_id"), ("", ""))
    code = _key(code)
    for rule in rules:
        if (
            _key(rule.get("branch")) in branches
            and code in {_key(c) for c in rule.get("hour_codes", [])}
            and int(rule.get("begin", -1)) == int(shift.get("start_minutes", -2))
        ):
            return int(rule["alarm"])
    return None


def with_alarms(shifts: list[dict], codes: dict, rules: list[dict], free_days: set[date] = frozenset()) -> list[dict]:
    """Zet bij de eerste dienst van elke dag de wekkertekst, bij de rest niets.

    Zonder regels verandert er niets: de notities blijven zoals ze waren.
    Een dag met verlof de hele dag krijgt geen wekker. Een dag met twee
    diensten krijgt er een, bij de vroegste.
    """
    if not rules:
        return list(shifts)
    earliest: dict[date, dict] = {}
    for shift in shifts:
        day = shift["date"]
        if day in free_days:
            continue
        current = earliest.get(day)
        if current is None or int(shift["start_minutes"]) < int(current["start_minutes"]):
            earliest[day] = shift
    out = []
    for shift in shifts:
        if earliest.get(shift["date"]) is shift:
            time_ = alarm_time(shift, codes, rules)
            out.append(dict(shift, alarm=UNKNOWN if time_ is None else minutes_to_clock(time_)))
        else:
            out.append(shift)
    return out
