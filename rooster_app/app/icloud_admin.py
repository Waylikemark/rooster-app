"""Managing iCloud: signing in, choosing a calendar, switching and disconnecting.

Everything that can take long (filling, clearing) runs as a background task; see tasks.py.
"""
from __future__ import annotations

import logging

from flask import Blueprint, render_template, request, url_for

import clock
import storage
import tasks
from i18n import t, tn
from icloud import IcloudClient, IcloudError, delete_own_events, mirror_to_icloud
from responses import refused, saved

log = logging.getLogger("rooster")
bp = Blueprint("icloud", __name__)

MAX_REMINDER = 48
REMINDERS = (1, 2, 3, 4, 6, 8, 12, 24, 48)


# --- State ---------------------------------------------------------------------

def connection_state() -> str:
    """out: not signed in. setup: signed in, no calendar yet. active: events go to a calendar."""
    conf = storage.read_icloud()
    if not conf["email"] or not conf["password"]:
        return "out"
    return "active" if conf["enabled"] and conf["calendar_url"] else "setup"


def _page():
    return url_for("icloud.page")


def _client() -> IcloudClient:
    conf = storage.read_icloud()
    return IcloudClient(conf["email"], conf["password"])


# --- Background work -------------------------------------------------------------

def fill(start: int = 0, end: int = 100, again: bool = False) -> dict:
    """Make the iCloud calendar match the schedule, as one phase of a task."""
    tasks.phase(t("task.icloud"), start, end, "task.events")
    return mirror_to_icloud(storage, clock.today(), again=again, progress=tasks.progress)


def _fill_job():
    report = fill()
    if not report.get("completed"):
        raise tasks.Aborted(report.get("error") or t("icloud.error.not_updated"))
    if report.get("error"):
        raise tasks.Partly(report["error"])
    return t("icloud.filled", name=storage.read_icloud()["calendar_name"])


def _switch_job(old_url: str, old_name: str, new_url: str, new_name: str):
    def job() -> str:
        marker = storage.read_icloud()["marker"]
        storage.write_icloud({"calendar_url": new_url, "calendar_name": new_name, "enabled": True})
        report = fill(0, 70)
        if not report.get("completed") or report.get("error"):
            # The new calendar was not filled properly. Back to the old one, which is
            # still fully intact.
            storage.write_icloud({"calendar_url": old_url, "calendar_name": old_name})
            raise tasks.Aborted(
                t("icloud.error.switch", new=new_name, old=old_name) + " " + (report.get("error") or ""))
        tasks.phase(t("task.clear", name=old_name), 70, 100, "task.events")
        storage.set_previous_calendar(old_url, old_name)
        result = delete_own_events(storage, old_url, marker, progress=tasks.progress)
        if result["errors"]:
            raise tasks.Aborted(
                t("icloud.error.old_events", new=new_name, old=old_name, count=len(result["errors"]))
                + " " + result["errors"][0],
                ("again", "keep_old_events"))
        storage.set_previous_calendar("", "")
        return t("icloud.switched", name=new_name)
    return job


def _disconnect_job(url: str, name: str, marker: str):
    def job() -> str:
        if url:
            tasks.phase(t("task.clear", name=name), 0, 100, "task.events")
            actions = ("again", "disconnect_keep_events")
            try:
                result = delete_own_events(storage, url, marker, progress=tasks.progress)
            except IcloudError as error:
                raise tasks.Aborted(t("icloud.error.disconnect") + " " + str(error), actions) from error
            if result["errors"]:
                raise tasks.Aborted(t("icloud.error.disconnect") + " " + result["errors"][0], actions)
        storage.disconnect_icloud()
        return t("icloud.disconnected")
    return job


def after_change(page: str, message: str):
    """A setting was saved: update the existing events in the background."""
    if connection_state() != "active":
        return saved(page, message)
    tasks.start("calendars", t("task.icloud"), _fill_job, queue=True)
    return saved(page, task=True)


# --- Routes -------------------------------------------------------------------

@bp.route("/settings/icloud")
def page():
    conf = storage.read_icloud()
    status = storage.read_icloud_status()
    return render_template(
        "settings_icloud.html",
        state=connection_state(),
        email=conf["email"],
        calendar_name=conf["calendar_name"],
        calendar_url=conf["calendar_url"],
        calendars=storage.read_icloud_calendars(),
        latest=status["latest"], report=status["report"], error=status["error"],
        reminder_hours=storage.reminder_hours(),
        reminders=[(0, t("icloud.reminder_off"))] + [
            (hours, tn("icloud.reminder_hours", hours)) for hours in sorted({*REMINDERS, storage.reminder_hours()} - {0})
        ],
    )


@bp.route("/settings/icloud/login", methods=["POST"])
def login():
    email = (request.form.get("email") or "").strip()
    password = request.form.get("password") or ""
    if not email or not password:
        return refused(_page(), t("icloud.error.credentials_missing"))
    try:
        calendars = IcloudClient(email, password).list_calendars()
    except IcloudError as error:
        log.info("iCloud sign-in failed (%s)", error.status or "network")
        return refused(_page(), str(error))
    # We only store something after a successful check. enabled stays off until a
    # calendar is chosen.
    storage.write_icloud({"email": email, "password": password, "enabled": False})
    storage.set_icloud_calendars(calendars)
    return saved(_page())


@bp.route("/settings/icloud/calendars", methods=["POST"])
def refresh_calendars():
    try:
        storage.set_icloud_calendars(_client().list_calendars())
    except IcloudError as error:
        return refused(_page(), str(error))
    return saved(_page(), t("icloud.list_refreshed"))


@bp.route("/settings/icloud/calendar", methods=["POST"])
def choose_calendar():
    """Pick the calendar, or make a new one, and fill it. Also used for switching."""
    if connection_state() == "out":
        return saved(_page())
    if tasks.running():
        return refused(_page(), t("task.busy"))
    choice = request.form.get("calendar") or ""
    if choice == "new":
        try:
            chosen = _client().create_calendar(request.form.get("new_calendar_name") or "")
            storage.set_icloud_calendars(_client().list_calendars())
        except IcloudError as error:
            return refused(_page(), str(error))
    else:
        chosen = next((c for c in storage.read_icloud_calendars() if c["url"] == choice), None)
        if chosen is None:
            return refused(_page(), t("icloud.error.choose"))
    conf = storage.read_icloud()
    if connection_state() == "active":
        if chosen["url"].rstrip("/") == conf["calendar_url"].rstrip("/"):
            return saved(_page())
        tasks.start("calendars", t("task.icloud"), _switch_job(
            conf["calendar_url"], conf["calendar_name"], chosen["url"], chosen["name"]))
    else:
        storage.write_icloud({"calendar_url": chosen["url"], "calendar_name": chosen["name"], "enabled": True})
        tasks.start("calendars", t("task.icloud"), _fill_job)
    return saved(_page(), task=True)


@bp.route("/settings/icloud/reminder", methods=["POST"])
def reminder():
    try:
        hours = int(request.form.get("reminder_hours") or "")
    except ValueError:
        hours = -1
    if not 0 <= hours <= MAX_REMINDER:
        return refused(_page(), t("icloud.error.reminder", max=MAX_REMINDER))
    storage.set_reminder_hours(hours)
    return after_change(_page(), t("saved"))


@bp.route("/settings/icloud/disconnect", methods=["POST"])
def disconnect():
    if connection_state() == "out":
        return saved(_page())
    conf = storage.read_icloud()
    job = _disconnect_job(conf["calendar_url"], conf["calendar_name"], conf["marker"])
    if not tasks.start("calendars", t("task.disconnect"), job):
        return refused(_page(), t("task.busy"))
    return saved(_page(), task=True)
