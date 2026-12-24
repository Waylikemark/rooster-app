"""ICS voor de gedeelde iCloud-agenda.

De UID hangt af van de datum en het id uit MyManus, of van de volgorde op
die dag. Een verschoven tijd is dezelfde afspraak. Anders vult de agenda
zich met een verwijderde en een nieuwe dienst.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from event_title import make_title
from dates import minutes_to_clock

# Dezelfde slotregel als de afspraken die er al stonden. Eigen afspraken
# herkennen we aan de UID en aan X-ROOSTER-APP, niet aan deze tekst.
MARKING = "[AUTO-ADDED]"


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


def _fold(line: str) -> str:
    """Regels langer dan 75 tekens vouwen, zoals RFC 5545 vraagt."""
    pieces = []
    while len(line.encode("utf-8")) > 75:
        # Op tekens knippen is hier genoeg: de velden zijn kort en ASCII-zwaar.
        cut = line[:70]
        pieces.append(cut)
        line = " " + line[70:]
    pieces.append(line)
    return "\r\n".join(pieces)


def shift_uid(date_: date, source_id: str | None = None, order: int = 1) -> str:
    """Zelfde dienst blijft dezelfde UID als alleen de tijd schuift.

    Het id uit MyManus hoort bij de regel, niet bij het tijdstip. Zonder id
    is de volgorde op die dag de tweede keus: de eerste dienst van de dag
    blijft de eerste, ook als hij een uur opschuift.
    """
    if source_id:
        part = f"id-{source_id}"
    else:
        part = f"nr-{int(order)}"
    return f"dienst-{date_.isoformat()}-{part}@rooster-app"


# 23:59 is het einde van de dag als MyManus geen toTime meestuurt.
END_OF_DAY = 23 * 60 + 59
_GENERIC_LEAVE = "Verlof (handmatige invoer)"


def leave_uid(first_day: date, last_day: date, code: str, source_id: str | None = None) -> str:
    """Zelfde verlof blijft dezelfde UID als alleen de tijd of de tekst schuift.

    Het id uit MyManus hoort bij de aanvraag. Zonder id blijft de oude
    sleutel van begin, eind en code, zodat een heel-dag-verlof zonder id
    nog steeds dezelfde afspraak is.
    """
    if source_id:
        return f"verlof-id-{source_id}@rooster-app"
    return f"verlof-{first_day.isoformat()}-{last_day.isoformat()}-{(code or 'v').lower()}@rooster-app"


def leave_title(leave: dict) -> str:
    """Vrij, of vrij vanaf/tot/van-tot als het maar een deel van de dag is."""
    if leave.get("partial"):
        start = leave.get("from_minutes")
        end = leave.get("to_minutes")
        start_whole = start in (None, 0)
        end_whole = end in (None, END_OF_DAY)
        if start_whole and end_whole:
            core = "Vrij"
        elif start_whole:
            core = f"Vrij tot {minutes_to_clock(int(end))}"
        elif end_whole:
            core = f"Vrij vanaf {minutes_to_clock(int(start))}"
        else:
            core = f"Vrij {minutes_to_clock(int(start))}-{minutes_to_clock(int(end))}"
    else:
        core = "Vrij"
    if leave.get("requested"):
        return f"(aangevraagd) {core}"
    return core


def leave_description(leave: dict) -> str:
    """Eigen tekst, dan de memo, dan de soort. Onderaan de markering.

    'Verlof (handmatige invoer)' is de standaardzin van MyManus, geen tekst
    die de gebruiker zelf heeft geschreven.
    """
    lines = []
    own = (leave.get("description") or "").strip()
    if own and own != _GENERIC_LEAVE:
        lines.append(own)
    memo = (leave.get("memo") or "").strip()
    if memo:
        lines.append(memo)
    kind = (leave.get("kind") or "").strip()
    if kind:
        lines.append(f"Soort: {kind}")
    lines.append("")
    lines.append(MARKING)
    return "\n".join(lines)


def uid_for_icloud(base_uid: str, marker: str) -> str:
    """UID voor de gedeelde agenda, herkenbaar als van deze installatie.

    Het kale dienst-id is in een gezinsagenda niet genoeg: alleen een UID
    met dit voorvoegsel én het kenmerk van deze add-on mag worden gewijzigd
    of verwijderd.
    """
    core = (base_uid or "afspraak").split("@", 1)[0]
    return f"rooster-app-{core}@{marker}"


def shift_title(end: int, store: str) -> str:
    """Eindtijd en winkelnaam, zoals de afspraken die er al stonden.

    De begintijd staat niet in de titel. Wie de agenda openslaat ziet
    wanneer de dienst afloopt, niet wanneer hij begint.
    """
    name = store.strip() if store else "Dienst"
    return f"{minutes_to_clock(end)} - {name}"


def extract_department_code(value) -> str:
    """Code uit MyManus, met een voorloopnul als het één cijfer is.

    De notitie schrijft `03 - Voorbeeld`. Een losse 3 uit het rooster wordt
    zo dezelfde tekst. Een code die al twee tekens heeft blijft staan.
    """
    if value is None:
        return ""
    text = str(value).strip()
    if text.isdigit() and len(text) == 1:
        return text.zfill(2)
    return text


def _duration(minutes: int) -> str:
    """Netto of pauze als `6u15m`. Uren zonder voorloopnul, minuten met."""
    total = max(0, int(minutes))
    hours, rest = divmod(total, 60)
    return f"{hours}u{rest:02d}m"


def shift_description(shift: dict, hour_codes: dict | None = None) -> str:
    """De notitie, in dezelfde volgorde als de afspraken die er al stonden.

    Geen locatieveld en geen URL: die horen niet in die afspraken.
    De laatste regel is de markering, ook bij onze eigen afspraken.
    """
    store = (shift.get("store") or "").strip()
    store_code = (shift.get("store_code") or "").strip()
    if store and store_code:
        location = f"Locatie: {store} ({store_code})"
    elif store:
        location = f"Locatie: {store}"
    elif store_code:
        location = f"Locatie: ({store_code})"
    else:
        location = "Locatie:"
    code = extract_department_code(shift.get("department_code"))
    department = (shift.get("department") or "").strip()
    if code and department:
        department_line = f"Afdeling: {code} - {department}"
    elif code:
        department_line = f"Afdeling: {code}"
    elif department:
        department_line = f"Afdeling: {department}"
    else:
        department_line = "Afdeling:"
    lines = [
        location,
        department_line,
        f"Werktijd: {_duration(shift.get('total_minutes') or 0)}",
        f"Pauze: {_duration(shift.get('break_minutes') or 0)}",
    ]
    hour_code_number, hour_code_name = (hour_codes or {}).get(shift.get("hour_code_id"), ("", ""))
    hour_code_text = " ".join(part for part in ((hour_code_number or "").strip(), (hour_code_name or "").strip()) if part)
    if hour_code_text:
        lines.append(f"Uurcode: {hour_code_text}")
    # De wekkertekst komt uit wekker.met_wekkers. Zonder wekkerregels ontbreekt hij.
    if shift.get("alarm"):
        lines.append(f"Wekker: {shift['alarm']}")
    return "\n".join(lines + ["", MARKING])


def _reminder(hours: int) -> list[str]:
    """Eén herinnering voor de dienst begint. 0 uur betekent geen alarm."""
    if hours <= 0:
        return []
    return [
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        "DESCRIPTION:Herinnering",
        f"TRIGGER:-PT{int(hours)}H",
        "END:VALARM",
    ]


def _timezone() -> str:
    # Een vaste VTIMEZONE, zodat de iPhone de tijden als Amsterdam leest en
    # niet als zwevende kloktijden die bij een reis verschuiven.
    return "\r\n".join([
        "BEGIN:VTIMEZONE",
        "TZID:Europe/Amsterdam",
        "BEGIN:DAYLIGHT",
        "DTSTART:19700329T020000",
        "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU",
        "TZOFFSETFROM:+0100",
        "TZOFFSETTO:+0200",
        "TZNAME:CEST",
        "END:DAYLIGHT",
        "BEGIN:STANDARD",
        "DTSTART:19701025T030000",
        "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU",
        "TZOFFSETFROM:+0200",
        "TZOFFSETTO:+0100",
        "TZNAME:CET",
        "END:STANDARD",
        "END:VTIMEZONE",
    ])


def _stamp(day: date, minutes: int) -> str:
    return f"{day.strftime('%Y%m%d')}T{minutes_to_clock(minutes).replace(':', '')}00"


def _end_of(date_: date, start: int, end: int) -> tuple[date, int]:
    """DTEND hoort op een kloktijd. 24:00 (1440) is 00:00 de volgende dag."""
    if end >= 24 * 60:
        days, rest = divmod(int(end), 24 * 60)
        return date_ + timedelta(days=days), rest
    if end < start:
        return date_ + timedelta(days=1), end
    return date_, end


def _dtstamp(now: datetime | None) -> str:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    else:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y%m%dT%H%M%SZ")


def ics_for_icloud(
    shift: dict | None,
    leave: dict | None,
    marker: str,
    now: datetime | None = None,
    reminder_hours: int = 2,
    title_template: str | None = None,
    hour_codes: dict | None = None,
) -> tuple[str, str]:
    """Eén VEVENT in een VCALENDAR, met de titel en de notitie voor de agenda.

    De VTIMEZONE zit erbij omdat een losse PUT anders zwevende kloktijden
    wordt. Het kenmerk staat in de UID én in X-ROOSTER-APP: allebei moeten
    kloppen voor we een bestaande afspraak aanraken.
    """
    if shift is not None:
        base = shift.get("unique_key") or shift_uid(
            shift["date"],
            shift.get("source_id") or None,
            int(shift.get("order") or 1),
        )
        uid = uid_for_icloud(base, marker)
        start = int(shift["start_minutes"])
        end = int(shift["end_minutes"])
        end_date, end_clock = _end_of(shift["date"], start, end)
        if title_template:
            title = make_title(title_template, shift, hour_codes)
        else:
            title = shift_title(end, shift.get("store") or "")
        text = shift_description(shift, hour_codes)
        block = [
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{_dtstamp(now)}",
            f"DTSTART;TZID=Europe/Amsterdam:{_stamp(shift['date'], start)}",
            f"DTEND;TZID=Europe/Amsterdam:{_stamp(end_date, end_clock)}",
            f"SUMMARY:{_escape(title)}",
            f"DESCRIPTION:{_escape(text)}",
            f"X-ROOSTER-APP:{marker}",
        ]
        block.extend(_reminder(reminder_hours))
        block.append("END:VEVENT")
    elif leave is not None:
        base = leave.get("unique_key") or leave_uid(
            leave["first_day"],
            leave["last_day"],
            leave.get("code") or "",
            leave.get("source_id"),
        )
        uid = uid_for_icloud(base, marker)
        title = leave_title(leave)
        text = leave_description(leave)
        # Een deeltijdverlof heeft een kloktijd. Een hele dag blijft een
        # datum zonder tijd, en krijgt geen herinnering: het is geen dienst.
        if leave.get("partial"):
            start = int(leave.get("from_minutes") or 0)
            end = int(leave["to_minutes"]) if leave.get("to_minutes") is not None else END_OF_DAY
            begin = [
                f"DTSTART;TZID=Europe/Amsterdam:{_stamp(leave['first_day'], start)}",
                f"DTEND;TZID=Europe/Amsterdam:{_stamp(leave['last_day'], end)}",
            ]
        else:
            finish = leave["last_day"] + timedelta(days=1)
            begin = [
                f"DTSTART;VALUE=DATE:{leave['first_day'].strftime('%Y%m%d')}",
                f"DTEND;VALUE=DATE:{finish.strftime('%Y%m%d')}",
            ]
        block = [
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{_dtstamp(now)}",
            *begin,
            f"SUMMARY:{_escape(title)}",
            f"DESCRIPTION:{_escape(text)}",
            "TRANSP:TRANSPARENT",
            f"X-ROOSTER-APP:{marker}",
            "END:VEVENT",
        ]
    else:
        raise ValueError("geen dienst of verlof")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Rooster App//NL",
        "CALSCALE:GREGORIAN",
        _timezone(),
    ]
    lines.extend(_fold(line) for line in block)
    lines.append("END:VCALENDAR")
    return uid, "\r\n".join(lines) + "\r\n"


def unfold_ics(ics: str) -> list[str]:
    text = ics.replace("\r\n", "\n").replace("\r", "\n")
    lines = []
    for line in text.split("\n"):
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        elif line:
            lines.append(line)
    return lines


def _ics_unescape(text: str) -> str:
    out = []
    index = 0
    while index < len(text):
        if text[index] == "\\" and index + 1 < len(text):
            symbol = text[index + 1]
            if symbol in ("n", "N"):
                out.append("\n")
            else:
                out.append(symbol)
            index += 2
            continue
        out.append(text[index])
        index += 1
    return "".join(out)


def core_of_ics(ics: str) -> dict:
    """Velden van de VEVENT. De VTIMEZONE telt niet mee.

    Die staat vóór de afspraak en heeft zelf een DTSTART en een RRULE.
    Wie de eerste de beste regel pakt, ziet 1970 en een reeks, en het
    venster of het voorbeeld klopt niet meer. Apple mag de tijdzone
    herschrijven zonder dat wij de afspraak opnieuw zetten.
    """
    fields: dict[str, str] = {}
    reminder = ""
    stack: list[str] = []
    for line in unfold_ics(ics):
        upper = line.upper()
        if upper.startswith("BEGIN:"):
            stack.append(upper.split(":", 1)[1].strip())
            continue
        if upper.startswith("END:"):
            if stack:
                stack.pop()
            continue
        if "VEVENT" not in stack or ":" not in line:
            continue
        name, value = line.split(":", 1)
        key = name.split(";", 1)[0].upper()
        # De herinnering zit in de afspraak. Zijn tekst is geen notitie.
        if stack[-1] == "VALARM":
            if key == "TRIGGER" and not reminder:
                reminder = value
            continue
        if stack[-1] != "VEVENT":
            continue
        fields.setdefault(key, value)
    return {
        "uid": fields.get("UID", ""),
        "summary": _ics_unescape(fields.get("SUMMARY", "")),
        "description": _ics_unescape(fields.get("DESCRIPTION", "")),
        "url": _ics_unescape(fields.get("URL", "")),
        "start": fields.get("DTSTART", ""),
        "finish": fields.get("DTEND", ""),
        "marker": fields.get("X-ROOSTER-APP", ""),
        "transparent": fields.get("TRANSP", ""),
        "status": fields.get("STATUS", ""),
        "reminder": reminder,
    }


def same_event(wanted: dict, existing: dict) -> bool:
    """Alleen de afspraak zelf. Een andere VTIMEZONE is geen wijziging.

    STATUS:CANCELLED is een verwijdering die de agenda-app verbergt. Dezelfde
    titel en tijd betekenen dan niet dat de afspraak er nog staat.
    """
    if (existing.get("status") or "").upper() == "CANCELLED":
        return False
    for key in ("summary", "description", "start", "finish", "reminder"):
        if wanted.get(key, "") != existing.get(key, ""):
            return False
    return True

