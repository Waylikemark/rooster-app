"""Managing iCloud: signing in, the setup flow, updating, switching calendars and
disconnecting.

Everything that can take long (filling, clearing) runs in the background, with a
progress bar in Settings. One task runs at a time, under the same lock as the regular
sync.
"""

from __future__ import annotations

import logging
import threading

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for

import storage
from ha_calendar import HaError
from icloud import (
    IcloudClient,
    IcloudError,
    mirror_to_icloud,
    report_text,
    delete_own_events,
)

log = logging.getLogger(__name__)
bp = Blueprint("icloud", __name__)

STEPS = {"setup": 3, "switch": 2}
ACTIONS = {
    "again": ("Opnieuw proberen", False),
    "dismiss": ("Sluiten", False),
    "disconnect_keep_events": ("Toch ontkoppelen zonder afspraken te wissen", True),
    "keep_old_events": ("Oude afspraken laten staan", True),
    "disable_ha_keep_events": ("Toch uitzetten zonder afspraken te wissen", True),
}

_sync_lock: threading.Lock | None = None
_now = None
_lock = threading.Lock()
_task: dict | None = None
_job = None


class _Aborted(Exception):
    def __init__(self, message: str, actions: list[str]):
        super().__init__(message)
        self.actions = actions


def setup(sync_lock: threading.Lock, now) -> None:
    """Connect the shared sync lock and the clock. Once, from main.py."""
    global _sync_lock, _now
    _sync_lock = sync_lock
    _now = now


# --- State ---------------------------------------------------------------------

def connection_state() -> str:
    """out: not signed in. setup: signed in, not finished yet. active: events go to a
    calendar.
    """
    conf = storage.read_icloud()
    if not conf["email"] or not conf["password"]:
        return "out"
    if conf["enabled"] and conf["calendar_url"]:
        return "active"
    return "setup"


def _new_concept(mode: str) -> dict:
    conf = storage.read_icloud()
    return {
        "mode": mode,
        "step": 1,
        "calendar_url": conf["calendar_url"] if mode == "setup" else "",
        "calendar_name": conf["calendar_name"] if mode == "setup" else "",
        "reminder": storage.reminder_hours(),
    }


def _concept() -> dict | None:
    concept = storage.read_icloud_concept()
    status_ = connection_state()
    if status_ == "setup" and (not concept or concept.get("mode") != "setup"):
        concept = _new_concept("setup")
        storage.set_icloud_concept(concept)
    if status_ != "setup" and concept and concept.get("mode") == "setup":
        concept = None
        storage.set_icloud_concept(None)
    return concept


def context(title: dict) -> dict:
    """What _icloud.html needs. `title` is the context for the title field."""
    conf = storage.read_icloud()
    status = storage.read_icloud_status()
    concept = _concept()
    return {
        "icloud_state": connection_state(),
        "icloud_task": task_state(),
        "icloud_info": {
            "email": conf["email"],
            "calendar_name": conf["calendar_name"],
            "latest": status["latest"],
            "report": status["report"],
            "error": status["error"],
        },
        "flow": concept,
        "flow_steps": STEPS.get((concept or {}).get("mode"), 0),
        "flow_calendars": storage.read_icloud_calendars(),
        "reminder_hours": storage.reminder_hours(),
        "leave_in_calendars": storage.leave_to_calendar(),
        **title,
    }


# --- Background task -------------------------------------------------------------

def task_state() -> dict | None:
    with _lock:
        return dict(_task) if _task else None


def _set_task(**change) -> None:
    with _lock:
        if _task is not None:
            _task.update(change)


def _progress(done: int, total: int) -> None:
    _set_task(done=done, total=total)


def _start(kind: str, title: str, job) -> bool:
    global _task, _job
    with _lock:
        if _task and _task["status"] == "running":
            return False
        _task = {
            "kind": kind, "title": title, "phase": "", "status": "running",
            "done": 0, "total": 0, "message": "", "actions": [],
        }
        _job = job
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    return True


def _run(job) -> None:
    if _sync_lock is None or not _sync_lock.acquire(timeout=120):
        _set_task(status="error", message="Er loopt al een synchronisatie. Probeer het zo opnieuw.", actions=["again", "dismiss"])
        return
    try:
        message = job()
        _set_task(status="done", message=message, done=1, total=1)
    except _Aborted as error:
        _set_task(status="error", message=str(error), actions=error.actions)
    except IcloudError as error:
        log.info("iCloud task failed (%s)", error.status or "network")
        _set_task(status="error", message=str(error), actions=["again", "dismiss"])
    except HaError as error:
        log.info("HA task failed (%s)", error.status or "network")
        _set_task(status="error", message=str(error), actions=["again", "dismiss"])
    except Exception:
        log.exception("iCloud task crashed")
        _set_task(status="error", message="Er ging iets mis. Er is niets verloren; probeer het opnieuw.", actions=["again", "dismiss"])
    finally:
        _sync_lock.release()


def _fill(again: bool = False) -> str:
    report = mirror_to_icloud(storage, _now().date(), again=again, progress=_progress)
    if not report.get("completed"):
        raise _Aborted(report.get("error") or "De agenda bij Apple is niet bijgewerkt.", ["again", "dismiss"])
    text = report_text(report) + "."
    return text + (" " + report["error"] if report.get("error") else "")


def _switch_job(old_url: str, old_name: str, new_url: str, new_name: str):
    def job() -> str:
        marker = storage.read_icloud()["marker"]
        storage.write_icloud({"calendar_url": new_url, "calendar_name": new_name, "enabled": True})
        _set_task(phase=f"Agenda {new_name} vullen")
        report = mirror_to_icloud(storage, _now().date(), progress=_progress)
        if not report.get("completed") or report.get("error"):
            # The new calendar was not filled properly. Back to the old one, which is
            # still fully intact.
            storage.write_icloud({"calendar_url": old_url, "calendar_name": old_name})
            raise _Aborted(
                f"Agenda {new_name} kon niet worden gevuld. Je gebruikt nog {old_name}. "
                + (report.get("error") or ""),
                ["again", "dismiss"],
            )
        _set_task(phase=f"Oude afspraken uit {old_name} verwijderen", done=0, total=0)
        storage.set_previous_calendar(old_url, old_name)
        result = delete_own_events(storage, old_url, marker, progress=_progress)
        if result["errors"]:
            raise _Aborted(
                f"Je gebruikt nu {new_name}, maar {len(result['errors'])} afspraken staan nog in {old_name}: "
                f"{result['errors'][0]}",
                ["again", "keep_old_events"],
            )
        storage.set_previous_calendar("", "")
        return (
            f"Je rooster staat nu in {new_name}. "
            f"{result['deleted']} afspraken zijn uit {old_name} verwijderd."
        )
    return job


def _disconnect_job(url: str, name: str, marker: str):
    def job() -> str:
        deleted = 0
        if url:
            _set_task(phase=f"Afspraken uit {name or 'de agenda'} verwijderen")
            try:
                result = delete_own_events(storage, url, marker, progress=_progress)
            except IcloudError as error:
                raise _Aborted(
                    f"Ontkoppelen is afgebroken: de afspraken konden niet worden gewist. {error}",
                    ["again", "disconnect_keep_events", "dismiss"],
                ) from error
            deleted = result["deleted"]
            if result["errors"]:
                raise _Aborted(
                    f"Ontkoppelen is afgebroken: {deleted} van {result['found']} afspraken zijn gewist, "
                    f"de rest niet. {result['errors'][0]}",
                    ["again", "disconnect_keep_events", "dismiss"],
                )
        storage.disconnect_icloud()
        return f"iCloud is ontkoppeld. {deleted} afspraken zijn gewist en het app-wachtwoord is verwijderd."
    return job


# --- Routes -------------------------------------------------------------------

def _back():
    return redirect(url_for("settings"))


def _running() -> bool:
    state = task_state()
    if state and state["status"] == "running":
        flash("Er loopt al een taak. Wacht tot die klaar is.", "error")
        return True
    return False


def _client(conf: dict | None = None) -> IcloudClient:
    conf = conf or storage.read_icloud()
    return IcloudClient(conf["email"], conf["password"])


@bp.route("/settings/icloud/progress")
def progress():
    state = task_state() or {"status": "none"}
    return jsonify({k: state.get(k) for k in ("status", "done", "total", "phase")})


@bp.route("/settings/icloud/login", methods=["POST"])
def login():
    email = (request.form.get("email") or "").strip()
    password = request.form.get("password") or ""
    if not email or not password:
        flash("Vul je Apple-id en een app-wachtwoord in.", "error")
        return _back()
    try:
        calendars = IcloudClient(email, password).list_calendars()
    except IcloudError as error:
        log.info("iCloud sign-in failed (%s)", error.status or "network")
        flash(str(error), "error")
        return _back()
    # We only store something after a successful check. enabled stays off until the last
    # step.
    storage.write_icloud({"email": email, "password": password, "enabled": False})
    storage.set_icloud_calendars(calendars)
    storage.set_icloud_concept(_new_concept("setup"))
    flash("Ingelogd. Loop de instellingen door en sla ze op.", "success")
    return _back()


def _store_step_values(concept: dict) -> str | None:
    """Take over the fields of the current step. Returns an error message or None."""
    step, mode = int(concept.get("step", 1)), concept.get("mode")
    if step == 2 and mode == "setup":
        try:
            hours = int(request.form.get("reminder_hours") or "")
        except ValueError:
            return "Vul een aantal uren in, 0 zet de herinnering uit."
        if not 0 <= hours <= 48:
            return "Kies tussen 0 en 48 uur."
        concept["reminder"] = hours
    return None


def _choose_calendar(concept: dict) -> str | None:
    """Step 1: put the chosen or new calendar in the draft."""
    choice = request.form.get("calendar") or ""
    if choice == "new":
        try:
            new = _client().create_calendar(request.form.get("new_calendar_name") or "")
            storage.set_icloud_calendars(_client().list_calendars())
        except IcloudError as error:
            return str(error)
    else:
        calendars = storage.read_icloud_calendars()
        try:
            new = calendars[int(choice)]
        except (ValueError, IndexError):
            return "Kies een agenda uit de lijst, of maak een nieuwe."
    if concept.get("mode") == "switch" and new["url"].rstrip("/") == storage.read_icloud()["calendar_url"].rstrip("/"):
        return "Dat is de agenda die je al gebruikt. Kies een andere."
    concept["calendar_url"], concept["calendar_name"] = new["url"], new["name"]
    return None


@bp.route("/settings/icloud/step", methods=["POST"])
def step():
    concept = _concept()
    if not concept:
        return _back()
    action = request.form.get("action") or "next"
    mode = concept["mode"]
    total = STEPS[mode]
    if action == "cancel" and mode == "switch":
        storage.set_icloud_concept(None)
        return _back()
    if action == "refresh":
        try:
            storage.set_icloud_calendars(_client().list_calendars())
            flash("De lijst met agenda's is vernieuwd.", "success")
        except IcloudError as error:
            flash(str(error), "error")
        return _back()
    if action == "back":
        _store_step_values(concept)  # an invalid value leaves the old one in place
        concept["step"] = max(1, concept["step"] - 1)
        storage.set_icloud_concept(concept)
        return _back()
    # next or finish
    error = _choose_calendar(concept) if concept["step"] == 1 else _store_step_values(concept)
    if error:
        flash(error, "error")
        storage.set_icloud_concept(concept)
        return _back()
    if concept["step"] < total:
        concept["step"] += 1
        storage.set_icloud_concept(concept)
        return _back()
    return _finish(concept)


def _finish(concept: dict):
    if _running():
        return _back()
    if concept["mode"] == "switch":
        conf = storage.read_icloud()
        storage.set_icloud_concept(None)
        _start("switch", "Van agenda wisselen", _switch_job(
            conf["calendar_url"], conf["calendar_name"], concept["calendar_url"], concept["calendar_name"]))
        return _back()
    storage.write_icloud({"calendar_url": concept["calendar_url"], "calendar_name": concept["calendar_name"], "enabled": True})
    storage.set_reminder_hours(int(concept["reminder"]))
    storage.set_icloud_concept(None)
    _start("activate", f"Agenda {concept['calendar_name']} vullen", _fill)
    return _back()


def _after_change(notice: str):
    """A setting was saved: update the existing events in the background."""
    if connection_state() != "active":
        flash(notice, "success")
        return _back()
    if _running():
        flash(notice + " De agenda wordt bij de volgende synchronisatie bijgewerkt.", "success")
        return _back()
    _start("update", notice + " Agenda bijwerken", _fill)
    return _back()


@bp.route("/settings/icloud/reminder", methods=["POST"])
def reminder():
    try:
        hours = int(request.form.get("reminder_hours") or "")
    except ValueError:
        hours = -1
    if not 0 <= hours <= 48:
        flash("Kies een aantal uren tussen 0 en 48. Met 0 staat de herinnering uit.", "error")
        return _back()
    storage.set_reminder_hours(hours)
    return _after_change("Herinnering opgeslagen.")


@bp.route("/settings/icloud/switch", methods=["POST"])
def switch():
    if connection_state() != "active":
        return _back()
    concept = _new_concept("switch")
    try:
        storage.set_icloud_calendars(_client().list_calendars())
    except IcloudError as error:
        flash(str(error), "error")
        return _back()
    storage.set_icloud_concept(concept)
    return _back()


@bp.route("/settings/icloud/refill", methods=["POST"])
def refill():
    if connection_state() != "active" or _running():
        return _back()
    _start("update", "Agenda opnieuw vullen", lambda: _fill(again=True))
    return _back()


@bp.route("/settings/icloud/disconnect", methods=["GET"])
def confirm_disconnect():
    if connection_state() == "out":
        return _back()
    conf = storage.read_icloud()
    return render_template("icloud_disconnect.html", conf=conf)


@bp.route("/settings/icloud/disconnect", methods=["POST"])
def disconnect():
    if connection_state() == "out":
        return _back()
    if _running():
        return _back()
    conf = storage.read_icloud()
    _start("disconnect", "iCloud ontkoppelen", _disconnect_job(conf["calendar_url"], conf["calendar_name"], conf["marker"]))
    return _back()


@bp.route("/settings/icloud/task/<action>", methods=["POST"])
def task_action(action: str):
    global _task
    if action not in ACTIONS:
        abort(404)
    state = task_state()
    if action == "again":
        if state and state["status"] == "error" and _job is not None:
            _start(state["kind"], state["title"], _job)
        return _back()
    if action == "disconnect_keep_events":
        storage.disconnect_icloud()
        flash("iCloud is ontkoppeld. De afspraken staan nog in je agenda. Het app-wachtwoord is verwijderd.", "success")
    if action == "disable_ha_keep_events":
        storage.write_ha({"enabled": False})
        flash("De Home Assistant-agenda staat uit. De afspraken staan nog in die agenda.", "success")
    if action == "keep_old_events":
        storage.set_previous_calendar("", "")
        flash("De oude afspraken blijven in de vorige agenda staan.", "success")
    with _lock:
        if _task and _task["status"] != "running":
            _task = None
    return _back()
