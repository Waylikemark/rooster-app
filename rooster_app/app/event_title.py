"""De titel van een afspraak in de iCloud-agenda, uit een sjabloon met velden.

Een sjabloon is gewone tekst met velden tussen accolades, bijvoorbeeld
`Werken {filiaal}` of `{filiaal} {uurcode}`. Geen regels of voorwaarden.
"""

from __future__ import annotations

import re

from dates import minutes_to_clock

# (naam, uitleg). De volgorde is die van de knoppen op Instellingen.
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
    """Een foutmelding, of None als het sjabloon goed is."""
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
    """De waarde van elk veld voor deze dienst. Leeg als MyManus het niet geeft."""
    store = (shift.get("store") or "").strip()
    department = (shift.get("department") or "").strip()
    # Dezelfde regel als op het tabblad Rooster: "Afdeling" is geen afdeling.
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
    """Vul het sjabloon in. Een leeg veld neemt zijn scheidingsteken niet mee."""
    w = values(shift, codes)
    text = _FIELD.sub(lambda m: w.get(m.group(1).strip().lower(), ""), template)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?:\s*[-–—·|]\s*){2,}", " - ", text)
    return text.strip(_SEPARATOR) or "Dienst"
