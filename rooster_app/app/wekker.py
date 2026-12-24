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

ONBEKEND = "onbekend"
_KLOK = re.compile(r"^\s*(\d{1,2})[:.]?(\d{2})\s*$")


def klok_naar_minuten(tekst) -> int | None:
    """"9:45", "09:45", "9.45" en "0945" worden 585. Alles wat geen klokkentijd is geeft None."""
    gevonden = _KLOK.match(str(tekst or ""))
    if not gevonden:
        return None
    uur, minuut = int(gevonden.group(1)), int(gevonden.group(2))
    if uur > 23 or minuut > 59:
        return None
    return uur * 60 + minuut


def minuten_naar_klok(minuten: int) -> str:
    return f"{minuten // 60:02d}:{minuten % 60:02d}"


def _sleutel(tekst) -> str:
    return " ".join(str(tekst or "").split()).casefold()


def regels_uit_formulier(filialen, uurcodes_per_rij, begintijden, wekkertijden, weg=()) -> tuple[list[dict], str]:
    """Regels uit de rijen van het formulier. Geeft (regels, foutmelding).

    `uurcodes_per_rij` is per rij een lijst met de aangevinkte uurcodes. Een
    volledig lege rij of een rij met het vinkje "verwijderen" valt weg. Een
    half ingevulde rij, een tijd die geen tijd is, een wekker op of na het
    begin van de dienst en een dubbele regel (zelfde filiaal en begintijd met
    een uurcode die al in een andere regel staat) zijn fouten. Bij een fout
    wordt er niets opgeslagen.
    """
    regels: list[dict] = []
    gezien: set[tuple[str, str, int]] = set()
    verwijderd = set(map(str, weg))
    rijen = list(zip(filialen, uurcodes_per_rij, begintijden, wekkertijden))
    for nummer, (filiaal, codes, begin, wekker) in enumerate(rijen):
        if str(nummer) in verwijderd:
            continue
        filiaal = " ".join(str(filiaal or "").split())
        codes = list(dict.fromkeys(" ".join(str(c).split()) for c in codes if str(c).strip()))
        begin, wekker = str(begin or "").strip(), str(wekker or "").strip()
        if not (filiaal or codes or begin or wekker):
            continue
        if not (filiaal and codes and begin and wekker):
            return [], f"Rij {nummer + 1} is half ingevuld. Vul filiaal, minstens één uurcode, begintijd en wekker in, of laat de hele rij leeg."
        begin_min, wekker_min = klok_naar_minuten(begin), klok_naar_minuten(wekker)
        if begin_min is None or wekker_min is None:
            return [], f"Rij {nummer + 1}: vul de tijden in als uu:mm, bijvoorbeeld 09:45."
        if wekker_min >= begin_min:
            return [], f"Rij {nummer + 1}: de wekker moet vóór het begin van de dienst gaan."
        for code in codes:
            sleutel = (_sleutel(filiaal), _sleutel(code), begin_min)
            if sleutel in gezien:
                return [], f"Rij {nummer + 1}: uurcode {code} staat al in een andere regel met hetzelfde filiaal en dezelfde begintijd."
            gezien.add(sleutel)
        regels.append({"filiaal": filiaal, "uurcodes": codes, "begin": begin_min, "wekker": wekker_min})
    return regels, ""


def wekkertijd(dienst: dict, codes: dict, regels: list[dict]) -> int | None:
    """De wekker in minuten, of None als geen enkele regel bij de dienst past.

    Het filiaal mag de naam zijn ("Sittard") of de code ("3176"). De uurcode is
    de korte code ("99"), niet de naam.
    """
    filialen = {_sleutel(dienst.get("winkel")), _sleutel(dienst.get("winkel_code"))} - {""}
    code, _naam = codes.get(dienst.get("uurcode_id"), ("", ""))
    code = _sleutel(code)
    for regel in regels:
        if (
            _sleutel(regel.get("filiaal")) in filialen
            and code in {_sleutel(c) for c in regel.get("uurcodes", [])}
            and int(regel.get("begin", -1)) == int(dienst.get("start_minuten", -2))
        ):
            return int(regel["wekker"])
    return None


def met_wekkers(diensten: list[dict], codes: dict, regels: list[dict], vrije_dagen: set[date] = frozenset()) -> list[dict]:
    """Zet bij de eerste dienst van elke dag de wekkertekst, bij de rest niets.

    Zonder regels verandert er niets: de notities blijven zoals ze waren.
    Een dag met verlof de hele dag krijgt geen wekker. Een dag met twee
    diensten krijgt er een, bij de vroegste.
    """
    if not regels:
        return list(diensten)
    vroegste: dict[date, dict] = {}
    for dienst in diensten:
        dag = dienst["datum"]
        if dag in vrije_dagen:
            continue
        huidig = vroegste.get(dag)
        if huidig is None or int(dienst["start_minuten"]) < int(huidig["start_minuten"]):
            vroegste[dag] = dienst
    uit = []
    for dienst in diensten:
        if vroegste.get(dienst["datum"]) is dienst:
            tijd = wekkertijd(dienst, codes, regels)
            uit.append(dict(dienst, wekker=ONBEKEND if tijd is None else minuten_naar_klok(tijd)))
        else:
            uit.append(dienst)
    return uit
