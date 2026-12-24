"""The title of an event in the calendars, from a template with fields.

A template is plain text with fields in braces, such as `Werken {filiaal}` or `{filiaal}
{uurcode}`. There are no rules or conditions. The field names are Dutch because the user
types them.
"""
from __future__ import annotations

import re

from dates import minutes_to_clock
from i18n import t

# In the order of the buttons in Settings.
FIELDS = ("begintijd", "eindtijd", "filiaal", "afdeling", "uurcode", "uurcodenaam", "uren", "pauze")
DEFAULT = "{eindtijd} - {filiaal}"
MAX_LENGTH = 100

_FIELD = re.compile(r"\{([^{}]*)\}")
_SEPARATOR = "-–—·|:,/ "


def check(template: str) -> str | None:
    """An error message, or None when the template is fine."""
    text = (template or "").strip()
    if not text:
        return t("events.error.empty")
    if len(text) > MAX_LENGTH:
        return t("events.error.long", max=MAX_LENGTH)
    for field in _FIELD.findall(text):
        if field.strip().lower() not in FIELDS:
            return t("events.error.unknown", field="{" + field + "}")
    if "{" in _FIELD.sub("", text) or "}" in _FIELD.sub("", text):
        return t("events.error.braces")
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
