"""The title of an event in the calendars, from a template with fields.

A template is plain text with fields in braces, such as `Werken {filiaal}` or `{filiaal}
{uurcode}`. There are no rules or conditions. The field names are Dutch because the user
types them.
"""

from __future__ import annotations

import re

from dates import minutes_to_clock

# (name, explanation), in the order of the buttons in Settings.
FIELDS = [
    ("begintijd", "Begintijd van de dienst"),
    ("eindtijd", "Eindtijd van de dienst"),
    ("filiaal", "Filiaal"),
    ("afdeling", "Afdeling, leeg als er geen echte is"),
    ("uurcode", "Uurcode, bijvoorbeeld 99"),
    ("uurcodenaam", "Naam van de uurcode, bijvoorbeeld Gewerkt"),
    ("uren", "Aantal uren, bijvoorbeeld 7:30"),
    ("pauze", "Pauze in minuten"),
]
NAMES = {name for name, _ in FIELDS}
MAX_LENGTH = 100
EXAMPLE = "Werken {filiaal}"

_FIELD = re.compile(r"\{([^{}]*)\}")
_SEPARATOR = "-–—·|:,/ "


def check(template: str) -> str | None:
    """An error message, or None when the template is fine."""
    text = (template or "").strip()
    if not text:
        return "Vul een titel in, of herstel de standaard."
    if len(text) > MAX_LENGTH:
        return f"De titel mag niet langer zijn dan {MAX_LENGTH} tekens."
    for field in _FIELD.findall(text):
        if field.strip().lower() not in NAMES:
            chosen = ", ".join("{" + n + "}" for n in sorted(NAMES))
            return f"Onbekend veld {{{field}}}. Kies uit: {chosen}."
    if "{" in _FIELD.sub("", text) or "}" in _FIELD.sub("", text):
        return "Gebruik accolades alleen om een veld om heen."
    return None


def _hours(minutes) -> str:
    total = max(0, int(minutes or 0))
    return f"{total // 60}:{total % 60:02d}"


def values(shift: dict, codes: dict | None = None) -> dict[str, str]:
    """The value of every field for this shift. Empty when MyManus does not give it."""
    store = (shift.get("store") or "").strip()
    department = (shift.get("department") or "").strip()
    # Same rule as on the schedule page: "Afdeling" is not a real department.
    if department.rstrip(": ").lower() in ("afdeling", store.lower()):
        department = ""
    code, name = (codes or {}).get(shift.get("hour_code_id"), ("", ""))
    return {
        "begintijd": minutes_to_clock(int(shift["start_minutes"])),
        "eindtijd": minutes_to_clock(int(shift["end_minutes"])),
        "filiaal": store,
        "afdeling": department,
        "uurcode": code or "",
        "uurcodenaam": name or "",
        "uren": _hours(shift.get("total_minutes")),
        "pauze": str(int(shift.get("break_minutes") or 0)),
    }


def make_title(template: str, shift: dict, codes: dict | None = None) -> str:
    """Fill in the template. An empty field does not leave its separator behind."""
    w = values(shift, codes)
    text = _FIELD.sub(lambda m: w.get(m.group(1).strip().lower(), ""), template)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?:\s*[-–—·|]\s*){2,}", " - ", text)
    return text.strip(_SEPARATOR) or "Dienst"
