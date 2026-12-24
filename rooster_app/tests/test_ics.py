"""ICS for the shared calendar: titles, stable UIDs and leave."""
from datetime import date, datetime, timezone

from ics import (
    MARKING,
    ics_for_icloud,
    core_of_ics,
    unfold_ics,
    shift_uid,
    uid_for_icloud,
    same_event,
)

NOW = datetime(2026, 10, 10, 8, 30, tzinfo=timezone.utc)
MARKER = "ab12cd34"


def _shift(**changes):
    base = dict(
        date=date(2026, 10, 10),
        start_minutes=9 * 60,
        end_minutes=18 * 60,
        break_minutes=45,
        total_minutes=495,
        store="Bouwmarkt Voorbeeld",
        store_code="BV01",
        department="Verkoop",
        department_code="7",
        department_id=3,
        breaks=[(12 * 60, 12 * 60 + 45)],
        unique_key=shift_uid(date(2026, 10, 10)),
    )
    base.update(changes)
    return base


def _ics(shift=None, leave=None, reminder_hours=2, now=None):
    _uid, ics = ics_for_icloud(shift, leave, MARKER, now=now, reminder_hours=reminder_hours)
    return ics


def test_the_title_is_the_end_time_and_the_note_has_the_fixed_format():
    # 10:00-17:00 with a 45 minute break is 6 hours 15 of work. The title only mentions
    # the end, like the events that were already there.
    shift = _shift(
        start_minutes=10 * 60,
        end_minutes=17 * 60,
        break_minutes=45,
        total_minutes=6 * 60 + 15,
    )
    ics = _ics(shift)
    core = core_of_ics(ics)
    assert core["summary"] == "17:00 - Bouwmarkt Voorbeeld"
    assert core["description"] == "\n".join([
        "Locatie: Bouwmarkt Voorbeeld (BV01)",
        "Afdeling: 07 - Verkoop",
        "Werktijd: 6u15m",
        "Pauze: 0u45m",
        "",
        MARKING,
    ])
    assert core["reminder"] == "-PT2H"
    assert core["marker"] == MARKER
    assert "DTSTART;TZID=Europe/Amsterdam:20261010T100000" in ics
    assert "DTEND;TZID=Europe/Amsterdam:20261010T170000" in ics
    assert "LOCATION" not in ics
    assert "\nURL:" not in ics


def test_without_a_reminder_there_is_no_valarm():
    ics = _ics(_shift(), reminder_hours=0)
    assert "VALARM" not in ics
    assert core_of_ics(ics)["reminder"] == ""


def test_the_uid_is_the_same_when_generated_twice():
    first = _ics(_shift(), now=NOW)
    second = _ics(_shift(), now=NOW)
    assert first == second
    assert "DTSTAMP:20261010T083000Z" in first
    assert uid_for_icloud(shift_uid(date(2026, 10, 10)), MARKER) in first


def test_the_uid_stays_when_only_the_time_moves():
    assert shift_uid(date(2026, 10, 10), "42") == "dienst-2026-10-10-id-42@rooster-app"
    assert shift_uid(date(2026, 10, 10), None, 1).endswith("nr-1@rooster-app")
    assert shift_uid(date(2026, 10, 10), None, 1) != shift_uid(date(2026, 10, 10), None, 2)


def test_the_core_reads_the_event_and_not_the_timezone():
    ics = _ics(_shift(), now=NOW)
    core = core_of_ics(ics)
    assert core["start"] == "20261010T090000"
    assert core["finish"] == "20261010T180000"
    assert "1970" not in core["start"]
    # The timezone comes before the event and has a DTSTART of its own.
    family = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VTIMEZONE",
        "DTSTART:19700329T020000",
        "RRULE:FREQ=YEARLY",
        "END:VTIMEZONE",
        "BEGIN:VEVENT",
        "SUMMARY:Verjaardag van oma",
        "DESCRIPTION:taart\\n\\n[AUTO-ADDED]",
        "DTSTART;TZID=Europe/Amsterdam:20261012T150000",
        "DTEND;TZID=Europe/Amsterdam:20261012T180000",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    assert core_of_ics(family)["start"] == "20261012T150000"
    assert "1970" not in core_of_ics(family)["start"]


def test_same_event_ignores_the_timezone():
    ics = _ics(_shift(), now=NOW)
    others = ics.replace("TZOFFSETFROM:+0100", "TZOFFSETFROM:+0059", 1)
    assert ics != others
    assert same_event(core_of_ics(ics), core_of_ics(others))


def test_leave_is_a_whole_day_up_to_and_including_the_last_day():
    ics = _ics(leave={
        "first_day": date(2026, 11, 4),
        "last_day": date(2026, 11, 5),
        "code": "V",
        "description": "naar oma",
        "memo": "hond uitlaten",
        "kind": "Vakantie",
        "unique_key": "verlof-id-42@rooster-app",
    })
    assert "DTSTART;VALUE=DATE:20261104" in ics
    assert "DTEND;VALUE=DATE:20261106" in ics
    assert "SUMMARY:Vrij" in ics
    assert "BEGIN:VALARM" not in ics
    assert "TRANSP:TRANSPARENT" in ics
    assert f"UID:rooster-app-verlof-id-42@{MARKER}" in ics
    core = core_of_ics(ics)
    assert core["description"].split("\n") == [
        "naar oma",
        "hond uitlaten",
        "Soort: Vakantie",
        "",
        MARKING,
    ]
    assert f"X-ROOSTER-APP:{MARKER}" in ics


def test_partial_leave_has_a_time_and_no_reminder():
    ics = _ics(leave={
        "first_day": date(2026, 10, 10),
        "last_day": date(2026, 10, 12),
        "code": "V",
        "description": "Verlof (handmatige invoer)",
        "memo": "",
        "kind": "Vakantie",
        "partial": True,
        "from_minutes": 18 * 60,
        "to_minutes": 12 * 60,
        "requested": True,
        "unique_key": "verlof-id-7@rooster-app",
    })
    assert "DTSTART;TZID=Europe/Amsterdam:20261010T180000" in ics
    assert "DTEND;TZID=Europe/Amsterdam:20261012T120000" in ics
    assert "SUMMARY:(aangevraagd) Vrij 18:00-12:00" in ics
    assert "BEGIN:VALARM" not in ics
    assert "VALUE=DATE" not in ics
    assert core_of_ics(ics)["description"].split("\n") == ["Soort: Vakantie", "", MARKING]


def test_commas_and_semicolons_are_escaped():
    ics = _ics(_shift(department="Verkoop, kassa; balie"))
    flat = "\n".join(unfold_ics(ics))
    assert "Verkoop\\, kassa\\; balie" in flat
    assert core_of_ics(ics)["description"].split("\n")[1] == "Afdeling: 07 - Verkoop, kassa; balie"


def test_a_night_shift_ends_the_next_day():
    ics = _ics(_shift(start_minutes=22 * 60, end_minutes=2 * 60))
    assert "DTEND;TZID=Europe/Amsterdam:20261011T020000" in ics
    assert core_of_ics(ics)["summary"].startswith("02:00 - ")


def test_an_end_at_2400_is_midnight_the_next_day():
    ics = _ics(_shift(start_minutes=16 * 60, end_minutes=24 * 60), now=NOW)
    assert "DTSTART;TZID=Europe/Amsterdam:20261010T160000" in ics
    assert "DTEND;TZID=Europe/Amsterdam:20261011T000000" in ics
    assert "DTSTAMP:20261010T083000Z" in ics


def test_the_title_field_uren_is_hh_mm():
    import event_title

    values = event_title.values({"start_minutes": 540, "end_minutes": 1020, "total_minutes": 450, "break_minutes": 30})
    assert values["uren"] == "7:30"
    assert event_title.values({"start_minutes": 0, "end_minutes": 60, "total_minutes": 5})["uren"] == "0:05"
