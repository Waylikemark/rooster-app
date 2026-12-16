"""De titel van een afspraak in de iCloud-agenda, uit een sjabloon met velden.

Een sjabloon is gewone tekst met velden tussen accolades, bijvoorbeeld
`Werken {filiaal}` of `{filiaal} {uurcode}`. Geen regels of voorwaarden.
"""

from __future__ import annotations

import re

from datums import minuten_naar_klok

# (naam, uitleg). De volgorde is die van de knoppen op Instellingen.
VELDEN = [
    ("begintijd", "Begintijd van de dienst"),
    ("eindtijd", "Eindtijd van de dienst"),
    ("filiaal", "Filiaal"),
    ("afdeling", "Afdeling, leeg als er geen echte is"),
    ("uurcode", "Uurcode, bijvoorbeeld 99"),
    ("uurcodenaam", "Naam van de uurcode, bijvoorbeeld Gewerkt"),
    ("uren", "Aantal uren, bijvoorbeeld 7,5"),
    ("pauze", "Pauze in minuten"),
]
NAMEN = {naam for naam, _ in VELDEN}
MAX_LENGTE = 100
VOORBEELD = "Werken {filiaal}"

_VELD = re.compile(r"\{([^{}]*)\}")
_SCHEIDING = "-–—·|:,/ "


def controleer(sjabloon: str) -> str | None:
    """Een foutmelding, of None als het sjabloon goed is."""
    tekst = (sjabloon or "").strip()
    if not tekst:
        return "Vul een titel in, of herstel de standaard."
    if len(tekst) > MAX_LENGTE:
        return f"De titel mag niet langer zijn dan {MAX_LENGTE} tekens."
    for veld in _VELD.findall(tekst):
        if veld.strip().lower() not in NAMEN:
            gekozen = ", ".join("{" + n + "}" for n in sorted(NAMEN))
            return f"Onbekend veld {{{veld}}}. Kies uit: {gekozen}."
    if "{" in _VELD.sub("", tekst) or "}" in _VELD.sub("", tekst):
        return "Gebruik accolades alleen om een veld om heen."
    return None


def _uren(minuten) -> str:
    uren = (int(minuten or 0)) / 60
    return f"{uren:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def waarden(dienst: dict, codes: dict | None = None) -> dict[str, str]:
    """De waarde van elk veld voor deze dienst. Leeg als MyManus het niet geeft."""
    winkel = (dienst.get("winkel") or "").strip()
    afdeling = (dienst.get("afdeling") or "").strip()
    # Dezelfde regel als op het tabblad Rooster: "Afdeling" is geen afdeling.
    if afdeling.rstrip(": ").lower() in ("afdeling", winkel.lower()):
        afdeling = ""
    code, naam = (codes or {}).get(dienst.get("uurcode_id"), ("", ""))
    return {
        "begintijd": minuten_naar_klok(int(dienst["start_minuten"])),
        "eindtijd": minuten_naar_klok(int(dienst["eind_minuten"])),
        "filiaal": winkel,
        "afdeling": afdeling,
        "uurcode": code or "",
        "uurcodenaam": naam or "",
        "uren": _uren(dienst.get("totaal_minuten")),
        "pauze": str(int(dienst.get("pauze_minuten") or 0)),
    }


def maak_titel(sjabloon: str, dienst: dict, codes: dict | None = None) -> str:
    """Vul het sjabloon in. Een leeg veld neemt zijn scheidingsteken niet mee."""
    w = waarden(dienst, codes)
    tekst = _VELD.sub(lambda m: w.get(m.group(1).strip().lower(), ""), sjabloon)
    tekst = re.sub(r"\s+", " ", tekst)
    tekst = re.sub(r"(?:\s*[-–—·|]\s*){2,}", " - ", tekst)
    return tekst.strip(_SCHEIDING) or "Dienst"
