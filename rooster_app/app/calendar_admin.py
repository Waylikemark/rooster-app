"""Instellingen voor alle agenda's, en de Home Assistant-agenda beheren.

De titel van een afspraak en de verlofkeuze gelden voor iCloud én voor
Home Assistant. Het werk dat lang kan duren draait in dezelfde
achtergrondtaak als bij iCloud, met dezelfde voortgangsbalk en hetzelfde slot.
"""
from __future__ import annotations

import logging

from flask import Blueprint, flash, redirect, render_template, request, url_for

import event_title
import icloud_admin
import storage
from ha_calendar import (
    HaClient,
    HaError,
    available,
    mirror_to_ha,
    report_text as ha_text,
    delete_own_events,
)
from icloud import mirror_to_icloud, report_text as icloud_text

log = logging.getLogger(__name__)
bp = Blueprint("calendars", __name__)


def context() -> dict:
    conf = storage.read_ha()
    status = storage.read_ha_status()
    return {
        "ha": {
            "available": available(),
            "enabled": conf["enabled"],
            "entity": conf["entity"],
            "calendar_name": conf["calendar_name"],
            "default_name": storage.ha_default_name(),
            "name": conf["name"],
            "latest": status["latest"],
            "report": status["report"],
            "error": status["error"],
        },
        "calendars_active": icloud_admin.connection_state() == "active" or (available() and conf["enabled"]),
    }


def _back():
    return redirect(url_for("settings"))


def _running() -> bool:
    return icloud_admin._running()


# --- Werk op de achtergrond -----------------------------------------------------

def _update(again: bool = False):
    """Zet alle agenda's die aan staan gelijk aan het rooster."""
    def job() -> str:
        delen: list[str] = []
        errors: list[str] = []
        now = icloud_admin._now
        if icloud_admin.connection_state() == "active":
            icloud_admin._put(phase="iCloud-agenda bijwerken", done=0, total=0)
            report = mirror_to_icloud(storage, now().date(), again=again, progress=icloud_admin._progress)
            if report.get("completed"):
                delen.append(icloud_text(report) + ".")
                if report.get("error"):
                    errors.append(report["error"])
            else:
                errors.append(report.get("error") or "De agenda bij Apple is niet bijgewerkt.")
        if available() and storage.read_ha()["enabled"]:
            icloud_admin._put(phase="Home Assistant-agenda bijwerken", done=0, total=0)
            report = mirror_to_ha(storage, now().date(), again=again, progress=icloud_admin._progress)
            if report.get("completed"):
                delen.append(ha_text(report) + ".")
                if report.get("error"):
                    errors.append(report["error"])
            else:
                errors.append(report.get("error") or "De Home Assistant-agenda is niet bijgewerkt.")
        if errors:
            raise icloud_admin._Aborted(" ".join(delen + errors), ["again", "dismiss"])
        return " ".join(delen) or "Er staat geen agenda aan."
    return job


def _disable_ha_job(entity: str):
    def job() -> str:
        deleted = 0
        if entity:
            icloud_admin._put(phase="Afspraken uit de agenda verwijderen")
            try:
                result = delete_own_events(storage, entity, progress=icloud_admin._progress)
            except HaError as error:
                raise icloud_admin._Aborted(
                    f"Uitzetten is afgebroken: de afspraken konden niet worden gewist. {error}",
                    ["again", "disable_ha_keep_events", "dismiss"]) from error
            deleted = result["deleted"]
            if result["errors"]:
                raise icloud_admin._Aborted(
                    f"Uitzetten is afgebroken: {deleted} van {result['found']} afspraken zijn gewist, de rest niet. "
                    f"{result['errors'][0]}", ["again", "disable_ha_keep_events", "dismiss"])
        storage.write_ha({"enabled": False})
        storage.put_ha_status()
        return f"De Home Assistant-agenda staat uit. {deleted} afspraken zijn gewist. De agenda zelf blijft in Home Assistant staan."
    return job


# --- Gedeelde instellingen ------------------------------------------------------

def _after_change(notice: str):
    if not context()["calendars_active"]:
        flash(notice, "success")
        return _back()
    if _running():
        flash(notice + " De agenda's worden bij de volgende synchronisatie bijgewerkt.", "success")
        return _back()
    icloud_admin._start("update", notice + " Agenda's bijwerken", _update())
    return _back()


@bp.route("/settings/calendars/save", methods=["POST"])
def save():
    if request.form.get("reset"):
        storage.put_icloud_title(None)
        storage.meta_set("leave_to_calendar", "1" if request.form.get("leave") else "0")
        return _after_change("De titel staat weer op de standaard.")
    text = (request.form.get("title") or "").strip()
    error = event_title.check(text)
    if error:
        flash(error, "error")
        return _back()
    storage.put_icloud_title(text)
    storage.meta_set("leave_to_calendar", "1" if request.form.get("leave") else "0")
    return _after_change("Opgeslagen.")


@bp.route("/settings/calendars/refill", methods=["POST"])
def refill():
    if not context()["calendars_active"] or _running():
        return _back()
    icloud_admin._start("update", "Agenda's opnieuw vullen", _update(again=True))
    return _back()


# --- Home Assistant-agenda ------------------------------------------------------

@bp.route("/settings/calendars/ha/enable", methods=["POST"])
def enable_ha():
    if not available() or _running():
        return _back()
    storage.write_ha({"enabled": True})
    icloud_admin._start("activate", "Home Assistant-agenda vullen", _update())
    return _back()


@bp.route("/settings/calendars/ha/disable", methods=["GET"])
def confirm_disable_ha():
    if not storage.read_ha()["enabled"]:
        return _back()
    return render_template("ha_disable.html", ha=context()["ha"])


@bp.route("/settings/calendars/ha/disable", methods=["POST"])
def disable_ha():
    if not storage.read_ha()["enabled"] or _running():
        return _back()
    icloud_admin._start("disable", "Home Assistant-agenda uitzetten", _disable_ha_job(storage.read_ha()["entity"]))
    return _back()


@bp.route("/settings/calendars/ha/name", methods=["GET"])
def edit_ha_name():
    conf = storage.read_ha()
    return render_template(
        "ha_name.html", name=conf["calendar_name"] or conf["name"] or storage.ha_default_name(),
        exists=bool(conf["entity"]), default=storage.ha_default_name())


@bp.route("/settings/calendars/ha/name", methods=["POST"])
def ha_name():
    name = (request.form.get("name") or "").strip()
    if request.form.get("default"):
        name = storage.ha_default_name()
    if not name:
        flash("Geef de agenda een naam.", "error")
        return redirect(url_for("calendars.edit_ha_name"))
    conf = storage.read_ha()
    if not conf["entity"]:
        # Nog geen agenda: de naam wordt gebruikt zodra hij wordt gemaakt.
        storage.write_ha({"name": name})
        flash(f"Opgeslagen. De agenda heet {name} zodra hij wordt gemaakt.", "success")
        return _back()
    if not available():
        return _back()
    try:
        HaClient().rename_calendar(conf["entity"], name)
    except HaError as error:
        flash(str(error), "error")
        return redirect(url_for("calendars.edit_ha_name"))
    storage.write_ha({"name": name, "calendar_name": name})
    flash(f"De agenda heet nu {name}.", "success")
    return _back()
