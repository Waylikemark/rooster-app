"""iCloud beheren: inloggen, de instelflow, bijwerken, van agenda wisselen en ontkoppelen.

Alles wat lang kan duren (vullen, wissen) draait op de achtergrond, met een
voortgangsbalk op Instellingen. Er loopt er één tegelijk, onder hetzelfde slot
als de gewone synchronisatie.
"""

from __future__ import annotations

import logging
import threading
from datetime import date

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for

import agenda_titel
import opslag
from icloud import (
    IcloudClient,
    IcloudFout,
    spiegel_naar_icloud,
    tekst_van_verslag,
    verwijder_eigen_afspraken,
)

log = logging.getLogger(__name__)
bp = Blueprint("icloud", __name__)

STAPPEN = {"instellen": 5, "wisselen": 2}
ACTIES = {
    "opnieuw": ("Opnieuw proberen", False),
    "sluiten": ("Sluiten", False),
    "ontkoppel_zonder_wissen": ("Toch ontkoppelen zonder afspraken te wissen", True),
    "oude_laten_staan": ("Oude afspraken laten staan", True),
}

_sync_lock: threading.Lock | None = None
_nu = None
_slot = threading.Lock()
_taak: dict | None = None
_werk = None


class _Afgebroken(Exception):
    def __init__(self, bericht: str, acties: list[str]):
        super().__init__(bericht)
        self.acties = acties


def instellen(sync_lock: threading.Lock, nu) -> None:
    """Koppel de gedeelde sync-lock en de klok. Eenmalig, vanuit main.py."""
    global _sync_lock, _nu
    _sync_lock = sync_lock
    _nu = nu


# --- Toestand ---------------------------------------------------------------

def staat() -> str:
    """uit: niet ingelogd. instellen: ingelogd, nog niet afgerond. actief: afspraken gaan naar een agenda."""
    inst = opslag.lees_icloud()
    if not inst["email"] or not inst["wachtwoord"]:
        return "uit"
    if inst["aan"] and inst["agenda_url"]:
        return "actief"
    return "instellen"


def _nieuw_concept(modus: str) -> dict:
    inst = opslag.lees_icloud()
    return {
        "modus": modus,
        "stap": 1,
        "agenda_url": inst["agenda_url"] if modus == "instellen" else "",
        "agenda_naam": inst["agenda_naam"] if modus == "instellen" else "",
        "alarm": opslag.alarm_uren(),
        "titel": opslag.icloud_titel() or "",
        "verlof": opslag.verlof_naar_agenda(),
    }


def _concept() -> dict | None:
    concept = opslag.lees_icloud_concept()
    toestand = staat()
    if toestand == "instellen" and (not concept or concept.get("modus") != "instellen"):
        concept = _nieuw_concept("instellen")
        opslag.zet_icloud_concept(concept)
    if toestand != "instellen" and concept and concept.get("modus") == "instellen":
        concept = None
        opslag.zet_icloud_concept(None)
    return concept


def context(titel: dict) -> dict:
    """Wat _icloud.html nodig heeft. `titel` is de context voor het titelveld."""
    inst = opslag.lees_icloud()
    status = opslag.lees_icloud_status()
    concept = _concept()
    return {
        "icloud_staat": staat(),
        "icloud_taak": taak_stand(),
        "icloud_info": {
            "email": inst["email"],
            "agenda_naam": inst["agenda_naam"],
            "laatste": status["laatste"],
            "verslag": status["verslag"],
            "fout": status["fout"],
        },
        "flow": concept,
        "flow_stappen": STAPPEN.get((concept or {}).get("modus"), 0),
        "flow_agendas": opslag.lees_icloud_agendas(),
        "alarm_uren": opslag.alarm_uren(),
        "verlof_agenda": opslag.verlof_naar_agenda(),
        **titel,
    }


# --- Achtergrondtaak ----------------------------------------------------------

def taak_stand() -> dict | None:
    with _slot:
        return dict(_taak) if _taak else None


def _zet(**wijziging) -> None:
    with _slot:
        if _taak is not None:
            _taak.update(wijziging)


def _voortgang(klaar: int, totaal: int) -> None:
    _zet(klaar=klaar, totaal=totaal)


def _start(soort: str, titel: str, werk) -> bool:
    global _taak, _werk
    with _slot:
        if _taak and _taak["status"] == "bezig":
            return False
        _taak = {
            "soort": soort, "titel": titel, "fase": "", "status": "bezig",
            "klaar": 0, "totaal": 0, "bericht": "", "acties": [],
        }
        _werk = werk
    threading.Thread(target=_draai, args=(werk,), daemon=True).start()
    return True


def _draai(werk) -> None:
    if _sync_lock is None or not _sync_lock.acquire(timeout=120):
        _zet(status="fout", bericht="Er loopt al een synchronisatie. Probeer het zo opnieuw.", acties=["opnieuw", "sluiten"])
        return
    try:
        bericht = werk()
        _zet(status="klaar", bericht=bericht, klaar=1, totaal=1)
    except _Afgebroken as fout:
        _zet(status="fout", bericht=str(fout), acties=fout.acties)
    except IcloudFout as fout:
        log.info("iCloud-taak mislukt (%s)", fout.status or "netwerk")
        _zet(status="fout", bericht=str(fout), acties=["opnieuw", "sluiten"])
    except Exception:
        log.exception("iCloud-taak liep vast")
        _zet(status="fout", bericht="Er ging iets mis. Er is niets verloren; probeer het opnieuw.", acties=["opnieuw", "sluiten"])
    finally:
        _sync_lock.release()


def _vullen(opnieuw: bool = False) -> str:
    verslag = spiegel_naar_icloud(opslag, _nu().date(), opnieuw=opnieuw, voortgang=_voortgang)
    if not verslag.get("gedaan"):
        raise _Afgebroken(verslag.get("fout") or "De agenda bij Apple is niet bijgewerkt.", ["opnieuw", "sluiten"])
    tekst = tekst_van_verslag(verslag) + "."
    return tekst + (" " + verslag["fout"] if verslag.get("fout") else "")


def _werk_wisselen(oud_url: str, oud_naam: str, nieuw_url: str, nieuw_naam: str):
    def werk() -> str:
        kenmerk = opslag.lees_icloud()["kenmerk"]
        opslag.schrijf_icloud({"agenda_url": nieuw_url, "agenda_naam": nieuw_naam, "aan": True})
        _zet(fase=f"Agenda {nieuw_naam} vullen")
        verslag = spiegel_naar_icloud(opslag, _nu().date(), voortgang=_voortgang)
        if not verslag.get("gedaan") or verslag.get("fout"):
            # De nieuwe agenda is niet goed gevuld. Terug naar de oude, die is nog helemaal intact.
            opslag.schrijf_icloud({"agenda_url": oud_url, "agenda_naam": oud_naam})
            raise _Afgebroken(
                f"Agenda {nieuw_naam} kon niet worden gevuld. Je gebruikt nog {oud_naam}. "
                + (verslag.get("fout") or ""),
                ["opnieuw", "sluiten"],
            )
        _zet(fase=f"Oude afspraken uit {oud_naam} verwijderen", klaar=0, totaal=0)
        opslag.zet_vorige_agenda(oud_url, oud_naam)
        resultaat = verwijder_eigen_afspraken(opslag, oud_url, kenmerk, voortgang=_voortgang)
        if resultaat["fouten"]:
            raise _Afgebroken(
                f"Je gebruikt nu {nieuw_naam}, maar {len(resultaat['fouten'])} afspraken staan nog in {oud_naam}: "
                f"{resultaat['fouten'][0]}",
                ["opnieuw", "oude_laten_staan"],
            )
        opslag.zet_vorige_agenda("", "")
        return (
            f"Je rooster staat nu in {nieuw_naam}. "
            f"{resultaat['verwijderd']} afspraken zijn uit {oud_naam} verwijderd."
        )
    return werk


def _werk_ontkoppelen(url: str, naam: str, kenmerk: str):
    def werk() -> str:
        verwijderd = 0
        if url:
            _zet(fase=f"Afspraken uit {naam or 'de agenda'} verwijderen")
            try:
                resultaat = verwijder_eigen_afspraken(opslag, url, kenmerk, voortgang=_voortgang)
            except IcloudFout as fout:
                raise _Afgebroken(
                    f"Ontkoppelen is afgebroken: de afspraken konden niet worden gewist. {fout}",
                    ["opnieuw", "ontkoppel_zonder_wissen", "sluiten"],
                ) from fout
            verwijderd = resultaat["verwijderd"]
            if resultaat["fouten"]:
                raise _Afgebroken(
                    f"Ontkoppelen is afgebroken: {verwijderd} van {resultaat['gevonden']} afspraken zijn gewist, "
                    f"de rest niet. {resultaat['fouten'][0]}",
                    ["opnieuw", "ontkoppel_zonder_wissen", "sluiten"],
                )
        opslag.ontkoppel_icloud()
        return f"iCloud is ontkoppeld. {verwijderd} afspraken zijn gewist en het app-wachtwoord is verwijderd."
    return werk


# --- Routes -------------------------------------------------------------------

def _terug():
    return redirect(url_for("instellingen"))


def _bezig() -> bool:
    stand = taak_stand()
    if stand and stand["status"] == "bezig":
        flash("Er loopt al een taak. Wacht tot die klaar is.", "fout")
        return True
    return False


def _client(inst: dict | None = None) -> IcloudClient:
    inst = inst or opslag.lees_icloud()
    return IcloudClient(inst["email"], inst["wachtwoord"])


@bp.route("/instellingen/icloud/voortgang")
def voortgang():
    stand = taak_stand() or {"status": "geen"}
    return jsonify({k: stand.get(k) for k in ("status", "klaar", "totaal", "fase")})


@bp.route("/instellingen/icloud/inloggen", methods=["POST"])
def inloggen():
    email = (request.form.get("email") or "").strip()
    wachtwoord = request.form.get("wachtwoord") or ""
    if not email or not wachtwoord:
        flash("Vul je Apple-id en een app-wachtwoord in.", "fout")
        return _terug()
    try:
        agendas = IcloudClient(email, wachtwoord).agenda_lijst()
    except IcloudFout as fout:
        log.info("iCloud inloggen mislukt (%s)", fout.status or "netwerk")
        flash(str(fout), "fout")
        return _terug()
    # Pas na een geslaagde controle bewaren we iets. aan blijft uit tot de laatste stap.
    opslag.schrijf_icloud({"email": email, "wachtwoord": wachtwoord, "aan": False})
    opslag.zet_icloud_agendas(agendas)
    opslag.zet_icloud_concept(_nieuw_concept("instellen"))
    flash("Ingelogd. Loop de instellingen door en sla ze op.", "gelukt")
    return _terug()


def _bewaar_stapwaarden(concept: dict) -> str | None:
    """Neem de velden van de huidige stap over. Geeft een foutmelding of None."""
    stap, modus = int(concept.get("stap", 1)), concept.get("modus")
    if stap == 2 and modus == "instellen":
        try:
            uren = int(request.form.get("alarm_uren") or "")
        except ValueError:
            return "Vul een aantal uren in, 0 zet de herinnering uit."
        if not 0 <= uren <= 48:
            return "Kies tussen 0 en 48 uur."
        concept["alarm"] = uren
    elif stap == 3 and modus == "instellen":
        tekst = (request.form.get("titel") or "").strip()
        fout = agenda_titel.controleer(tekst)
        if fout:
            return fout
        concept["titel"] = tekst
    elif stap == 4 and modus == "instellen":
        concept["verlof"] = bool(request.form.get("verlof"))
    return None


def _kies_agenda(concept: dict) -> str | None:
    """Stap 1: de gekozen of nieuwe agenda in het concept zetten."""
    keuze = request.form.get("agenda") or ""
    if keuze == "nieuw":
        try:
            nieuwe = _client().maak_agenda(request.form.get("nieuwe_naam") or "")
            opslag.zet_icloud_agendas(_client().agenda_lijst())
        except IcloudFout as fout:
            return str(fout)
    else:
        agendas = opslag.lees_icloud_agendas()
        try:
            nieuwe = agendas[int(keuze)]
        except (ValueError, IndexError):
            return "Kies een agenda uit de lijst, of maak een nieuwe."
    if concept.get("modus") == "wisselen" and nieuwe["url"].rstrip("/") == opslag.lees_icloud()["agenda_url"].rstrip("/"):
        return "Dat is de agenda die je al gebruikt. Kies een andere."
    concept["agenda_url"], concept["agenda_naam"] = nieuwe["url"], nieuwe["naam"]
    return None


@bp.route("/instellingen/icloud/stap", methods=["POST"])
def stap():
    concept = _concept()
    if not concept:
        return _terug()
    actie = request.form.get("actie") or "volgende"
    modus = concept["modus"]
    totaal = STAPPEN[modus]
    if actie == "annuleren" and modus == "wisselen":
        opslag.zet_icloud_concept(None)
        return _terug()
    if actie == "vernieuwen":
        try:
            opslag.zet_icloud_agendas(_client().agenda_lijst())
            flash("De lijst met agenda's is vernieuwd.", "gelukt")
        except IcloudFout as fout:
            flash(str(fout), "fout")
        return _terug()
    if actie == "terug":
        _bewaar_stapwaarden(concept)  # een ongeldige waarde laat de oude staan
        concept["stap"] = max(1, concept["stap"] - 1)
        opslag.zet_icloud_concept(concept)
        return _terug()
    # volgende of klaar
    fout = _kies_agenda(concept) if concept["stap"] == 1 else _bewaar_stapwaarden(concept)
    if fout:
        flash(fout, "fout")
        opslag.zet_icloud_concept(concept)
        return _terug()
    if concept["stap"] < totaal:
        concept["stap"] += 1
        opslag.zet_icloud_concept(concept)
        return _terug()
    return _afronden(concept)


def _afronden(concept: dict):
    if _bezig():
        return _terug()
    if concept["modus"] == "wisselen":
        inst = opslag.lees_icloud()
        opslag.zet_icloud_concept(None)
        _start("wisselen", "Van agenda wisselen", _werk_wisselen(
            inst["agenda_url"], inst["agenda_naam"], concept["agenda_url"], concept["agenda_naam"]))
        return _terug()
    opslag.schrijf_icloud({"agenda_url": concept["agenda_url"], "agenda_naam": concept["agenda_naam"], "aan": True})
    opslag.zet_alarm_uren(int(concept["alarm"]))
    opslag.zet_icloud_titel(concept["titel"] or None)
    opslag.meta_set("verlof_naar_agenda", "1" if concept["verlof"] else "0")
    opslag.zet_icloud_concept(None)
    _start("activeren", f"Agenda {concept['agenda_naam']} vullen", _vullen)
    return _terug()


def _na_wijziging(melding: str):
    """Instelling is bewaard: werk de bestaande afspraken bij op de achtergrond."""
    if staat() != "actief":
        flash(melding, "gelukt")
        return _terug()
    if _bezig():
        flash(melding + " De agenda wordt bij de volgende synchronisatie bijgewerkt.", "gelukt")
        return _terug()
    _start("bijwerken", melding + " Agenda bijwerken", _vullen)
    return _terug()


@bp.route("/instellingen/icloud/herinnering", methods=["POST"])
def herinnering():
    try:
        uren = int(request.form.get("alarm_uren") or "")
    except ValueError:
        uren = -1
    if not 0 <= uren <= 48:
        flash("Kies een aantal uren tussen 0 en 48. Met 0 staat de herinnering uit.", "fout")
        return _terug()
    opslag.zet_alarm_uren(uren)
    return _na_wijziging("Herinnering opgeslagen.")


@bp.route("/instellingen/icloud/titel", methods=["POST"])
def titel():
    if request.form.get("herstel"):
        opslag.zet_icloud_titel(None)
        return _na_wijziging("De titel staat weer op de standaard.")
    tekst = (request.form.get("titel") or "").strip()
    fout = agenda_titel.controleer(tekst)
    if fout:
        flash(fout, "fout")
        return _terug()
    opslag.zet_icloud_titel(tekst)
    return _na_wijziging("Titel opgeslagen.")


@bp.route("/instellingen/icloud/verlof", methods=["POST"])
def verlof():
    opslag.meta_set("verlof_naar_agenda", "1" if request.form.get("verlof") else "0")
    return _na_wijziging("Opgeslagen.")


@bp.route("/instellingen/icloud/wisselen", methods=["POST"])
def wisselen():
    if staat() != "actief":
        return _terug()
    concept = _nieuw_concept("wisselen")
    try:
        opslag.zet_icloud_agendas(_client().agenda_lijst())
    except IcloudFout as fout:
        flash(str(fout), "fout")
        return _terug()
    opslag.zet_icloud_concept(concept)
    return _terug()


@bp.route("/instellingen/icloud/opnieuw-vullen", methods=["POST"])
def opnieuw_vullen():
    if staat() != "actief" or _bezig():
        return _terug()
    _start("bijwerken", "Agenda opnieuw vullen", lambda: _vullen(opnieuw=True))
    return _terug()


@bp.route("/instellingen/icloud/ontkoppelen", methods=["GET"])
def ontkoppelen_vraag():
    if staat() == "uit":
        return _terug()
    inst = opslag.lees_icloud()
    return render_template("icloud_ontkoppelen.html", inst=inst)


@bp.route("/instellingen/icloud/ontkoppelen", methods=["POST"])
def ontkoppelen():
    if staat() == "uit":
        return _terug()
    if _bezig():
        return _terug()
    inst = opslag.lees_icloud()
    _start("ontkoppelen", "iCloud ontkoppelen", _werk_ontkoppelen(inst["agenda_url"], inst["agenda_naam"], inst["kenmerk"]))
    return _terug()


@bp.route("/instellingen/icloud/taak/<actie>", methods=["POST"])
def taak_actie(actie: str):
    global _taak
    if actie not in ACTIES:
        abort(404)
    stand = taak_stand()
    if actie == "opnieuw":
        if stand and stand["status"] == "fout" and _werk is not None:
            _start(stand["soort"], stand["titel"], _werk)
        return _terug()
    if actie == "ontkoppel_zonder_wissen":
        opslag.ontkoppel_icloud()
        flash("iCloud is ontkoppeld. De afspraken staan nog in je agenda. Het app-wachtwoord is verwijderd.", "gelukt")
    if actie == "oude_laten_staan":
        opslag.zet_vorige_agenda("", "")
        flash("De oude afspraken blijven in de vorige agenda staan.", "gelukt")
    with _slot:
        if _taak and _taak["status"] != "bezig":
            _taak = None
    return _terug()
