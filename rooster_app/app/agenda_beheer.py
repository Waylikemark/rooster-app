"""Instellingen voor alle agenda's, en de Home Assistant-agenda beheren.

De titel van een afspraak en de verlofkeuze gelden voor iCloud én voor
Home Assistant. Het werk dat lang kan duren draait in dezelfde
achtergrondtaak als bij iCloud, met dezelfde voortgangsbalk en hetzelfde slot.
"""
from __future__ import annotations

import logging

from flask import Blueprint, flash, redirect, render_template, request, url_for

import agenda_titel
import icloud_beheer
import opslag
from ha_agenda import (
    HaClient,
    HaFout,
    beschikbaar,
    spiegel_naar_ha,
    tekst_van_verslag as ha_tekst,
    verwijder_eigen_afspraken,
)
from icloud import spiegel_naar_icloud, tekst_van_verslag as icloud_tekst

log = logging.getLogger(__name__)
bp = Blueprint("agendas", __name__)


def context() -> dict:
    inst = opslag.lees_ha()
    status = opslag.lees_ha_status()
    return {
        "ha": {
            "beschikbaar": beschikbaar(),
            "aan": inst["aan"],
            "entity": inst["entity"],
            "agenda_naam": inst["agenda_naam"],
            "standaardnaam": opslag.ha_standaardnaam(),
            "laatste": status["laatste"],
            "verslag": status["verslag"],
            "fout": status["fout"],
        },
        "agendas_actief": icloud_beheer.staat() == "actief" or (beschikbaar() and inst["aan"]),
    }


def _terug():
    return redirect(url_for("instellingen"))


def _bezig() -> bool:
    return icloud_beheer._bezig()


# --- Werk op de achtergrond -----------------------------------------------------

def _bijwerken(opnieuw: bool = False):
    """Zet alle agenda's die aan staan gelijk aan het rooster."""
    def werk() -> str:
        delen: list[str] = []
        fouten: list[str] = []
        nu = icloud_beheer._nu
        if icloud_beheer.staat() == "actief":
            icloud_beheer._zet(fase="iCloud-agenda bijwerken", klaar=0, totaal=0)
            verslag = spiegel_naar_icloud(opslag, nu().date(), opnieuw=opnieuw, voortgang=icloud_beheer._voortgang)
            if verslag.get("gedaan"):
                delen.append(icloud_tekst(verslag) + ".")
                if verslag.get("fout"):
                    fouten.append(verslag["fout"])
            else:
                fouten.append(verslag.get("fout") or "De agenda bij Apple is niet bijgewerkt.")
        if beschikbaar() and opslag.lees_ha()["aan"]:
            icloud_beheer._zet(fase="Home Assistant-agenda bijwerken", klaar=0, totaal=0)
            verslag = spiegel_naar_ha(opslag, nu().date(), opnieuw=opnieuw, voortgang=icloud_beheer._voortgang)
            if verslag.get("gedaan"):
                delen.append(ha_tekst(verslag) + ".")
                if verslag.get("fout"):
                    fouten.append(verslag["fout"])
            else:
                fouten.append(verslag.get("fout") or "De Home Assistant-agenda is niet bijgewerkt.")
        if fouten:
            raise icloud_beheer._Afgebroken(" ".join(delen + fouten), ["opnieuw", "sluiten"])
        return " ".join(delen) or "Er staat geen agenda aan."
    return werk


def _werk_ha_kiezen(oud: str, keuze: str, naam: str):
    """Naar een andere Home Assistant-agenda. Eerst vullen, dan pas de oude opruimen."""
    def werk() -> str:
        nu = icloud_beheer._nu
        if keuze == "nieuw":
            opslag.schrijf_ha({"aan": True, "entity": "", "naam": naam, "agenda_naam": ""})
        else:
            opslag.schrijf_ha({"aan": True, "entity": keuze, "agenda_naam": ""})
        icloud_beheer._zet(fase="Nieuwe agenda vullen", klaar=0, totaal=0)
        verslag = spiegel_naar_ha(opslag, nu().date(), voortgang=icloud_beheer._voortgang)
        if not verslag.get("gedaan") or verslag.get("fout"):
            opslag.schrijf_ha({"entity": oud, "agenda_naam": ""})
            raise icloud_beheer._Afgebroken(
                "De nieuwe agenda kon niet worden gevuld"
                + (" en de oude blijft in gebruik" if oud else "") + ". " + (verslag.get("fout") or ""),
                ["opnieuw", "sluiten"])
        nieuw = opslag.lees_ha()
        if oud and oud != nieuw["entity"]:
            icloud_beheer._zet(fase="Oude afspraken verwijderen", klaar=0, totaal=0)
            try:
                resultaat = verwijder_eigen_afspraken(opslag, oud, voortgang=icloud_beheer._voortgang)
            except HaFout as fout:
                raise icloud_beheer._Afgebroken(
                    f"Je gebruikt nu {nieuw['agenda_naam']}, maar de afspraken in de vorige agenda zijn niet gewist. {fout}",
                    ["sluiten"]) from fout
            if resultaat["fouten"]:
                raise icloud_beheer._Afgebroken(
                    f"Je gebruikt nu {nieuw['agenda_naam']}, maar {len(resultaat['fouten'])} afspraken staan nog in de "
                    f"vorige agenda: {resultaat['fouten'][0]}", ["sluiten"])
            return f"Je rooster staat nu in {nieuw['agenda_naam']}. {resultaat['verwijderd']} afspraken zijn uit de vorige agenda gewist."
        return ha_tekst(verslag) + "."
    return werk


def _werk_ha_uitzetten(entity: str):
    def werk() -> str:
        verwijderd = 0
        if entity:
            icloud_beheer._zet(fase="Afspraken uit de agenda verwijderen")
            try:
                resultaat = verwijder_eigen_afspraken(opslag, entity, voortgang=icloud_beheer._voortgang)
            except HaFout as fout:
                raise icloud_beheer._Afgebroken(
                    f"Uitzetten is afgebroken: de afspraken konden niet worden gewist. {fout}",
                    ["opnieuw", "ha_zonder_wissen", "sluiten"]) from fout
            verwijderd = resultaat["verwijderd"]
            if resultaat["fouten"]:
                raise icloud_beheer._Afgebroken(
                    f"Uitzetten is afgebroken: {verwijderd} van {resultaat['gevonden']} afspraken zijn gewist, de rest niet. "
                    f"{resultaat['fouten'][0]}", ["opnieuw", "ha_zonder_wissen", "sluiten"])
        opslag.schrijf_ha({"aan": False})
        opslag.zet_ha_status()
        return f"De Home Assistant-agenda staat uit. {verwijderd} afspraken zijn gewist. De agenda zelf blijft in Home Assistant staan."
    return werk


# --- Gedeelde instellingen ------------------------------------------------------

def _na_wijziging(melding: str):
    if not context()["agendas_actief"]:
        flash(melding, "gelukt")
        return _terug()
    if _bezig():
        flash(melding + " De agenda's worden bij de volgende synchronisatie bijgewerkt.", "gelukt")
        return _terug()
    icloud_beheer._start("bijwerken", melding + " Agenda's bijwerken", _bijwerken())
    return _terug()


@bp.route("/instellingen/agendas/opslaan", methods=["POST"])
def opslaan():
    if request.form.get("herstel"):
        opslag.zet_icloud_titel(None)
        opslag.meta_set("verlof_naar_agenda", "1" if request.form.get("verlof") else "0")
        return _na_wijziging("De titel staat weer op de standaard.")
    tekst = (request.form.get("titel") or "").strip()
    fout = agenda_titel.controleer(tekst)
    if fout:
        flash(fout, "fout")
        return _terug()
    opslag.zet_icloud_titel(tekst)
    opslag.meta_set("verlof_naar_agenda", "1" if request.form.get("verlof") else "0")
    return _na_wijziging("Opgeslagen.")


@bp.route("/instellingen/agendas/opnieuw-vullen", methods=["POST"])
def opnieuw_vullen():
    if not context()["agendas_actief"] or _bezig():
        return _terug()
    icloud_beheer._start("bijwerken", "Agenda's opnieuw vullen", _bijwerken(opnieuw=True))
    return _terug()


# --- Home Assistant-agenda ------------------------------------------------------

@bp.route("/instellingen/agendas/ha/aanzetten", methods=["POST"])
def ha_aanzetten():
    if not beschikbaar() or _bezig():
        return _terug()
    opslag.schrijf_ha({"aan": True})
    icloud_beheer._start("activeren", "Home Assistant-agenda vullen", _bijwerken())
    return _terug()


@bp.route("/instellingen/agendas/ha/uitzetten", methods=["GET"])
def ha_uitzetten_vraag():
    if not opslag.lees_ha()["aan"]:
        return _terug()
    return render_template("ha_uitzetten.html", ha=context()["ha"])


@bp.route("/instellingen/agendas/ha/uitzetten", methods=["POST"])
def ha_uitzetten():
    if not opslag.lees_ha()["aan"] or _bezig():
        return _terug()
    icloud_beheer._start("uitzetten", "Home Assistant-agenda uitzetten", _werk_ha_uitzetten(opslag.lees_ha()["entity"]))
    return _terug()


@bp.route("/instellingen/agendas/ha/kiezen", methods=["GET"])
def ha_kiezen_vraag():
    if not beschikbaar():
        return _terug()
    try:
        lijst = [a for a in HaClient().agendas() if a["schrijfbaar"]]
    except HaFout as fout:
        flash(str(fout), "fout")
        return _terug()
    inst = opslag.lees_ha()
    return render_template(
        "ha_kiezen.html", agendas=lijst, huidige=inst["entity"],
        naam=inst["naam"] or opslag.ha_standaardnaam())


@bp.route("/instellingen/agendas/ha/kiezen", methods=["POST"])
def ha_kiezen():
    if not beschikbaar() or _bezig():
        return _terug()
    keuze = request.form.get("agenda") or ""
    naam = (request.form.get("nieuwe_naam") or "").strip()
    inst = opslag.lees_ha()
    if keuze == "nieuw":
        if not naam:
            flash("Geef de nieuwe agenda een naam.", "fout")
            return redirect(url_for("agendas.ha_kiezen_vraag"))
    elif not keuze.startswith("calendar."):
        flash("Kies een agenda uit de lijst, of maak een nieuwe.", "fout")
        return redirect(url_for("agendas.ha_kiezen_vraag"))
    elif keuze == inst["entity"] and inst["aan"]:
        flash("Dat is de agenda die je al gebruikt.", "fout")
        return redirect(url_for("agendas.ha_kiezen_vraag"))
    icloud_beheer._start("wisselen", "Andere Home Assistant-agenda", _werk_ha_kiezen(inst["entity"], keuze, naam))
    return _terug()
