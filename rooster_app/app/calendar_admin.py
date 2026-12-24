"""What applies to every calendar, and the calendar of Home Assistant itself.

The event title and the leave choice apply to both iCloud and Home Assistant.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from flask import Blueprint, jsonify, render_template, request, url_for

import clock
import event_title
import ha_calendar
import icloud_admin
import storage
import tasks
from i18n import t
from ics import shift_title
from responses import refused, saved

log = logging.getLogger("rooster")
bp = Blueprint("calendars", __name__)


def any_active() -> bool:
    return icloud_admin.connection_state() == "active" or (ha_calendar.available() and storage.read_ha()["enabled"])


# --- Background work -------------------------------------------------------------

def fill_all(start: int = 0, again: bool = False) -> tuple[int, list[str]]:
    """Make every enabled calendar match the schedule. Returns (number done, errors).

    The calendars share the part of the bar from `start` percent to the end.
    """
    jobs = []
    if icloud_admin.connection_state() == "active":
        jobs.append((icloud_admin.fill, "icloud.error.not_updated", storage.set_icloud_status))
    if ha_calendar.available() and storage.read_ha()["enabled"]:
        jobs.append((_fill_ha, "ha.error.not_updated", storage.set_ha_status))
    done, errors = 0, []
    for index, (fill, failed, set_status) in enumerate(jobs):
        step = (100 - start) / len(jobs)
        try:
            report = fill(round(start + index * step), round(start + (index + 1) * step), again)
        except Exception:
            # The other calendar still gets its turn, and the schedule itself is fine.
            log.exception("Calendar crashed")
            set_status(error=t(failed))
            errors.append(t(failed))
            continue
        if report.get("completed"):
            done += 1
        if report.get("error"):
            errors.append(report["error"])
        elif not report.get("completed"):
            errors.append(t(failed))
    return done, errors


def _fill_ha(start: int, end: int, again: bool = False) -> dict:
    tasks.phase(t("task.ha"), start, end, "task.events")
    return ha_calendar.mirror_to_ha(storage, clock.today(), again=again, progress=tasks.progress)


def _fill_job(message: str, again: bool = False):
    def job() -> str:
        done, errors = fill_all(again=again)
        if errors and not done:
            raise tasks.Aborted(" ".join(errors))
        if errors:
            raise tasks.Partly(" ".join(errors))
        return message
    return job


def ha_job() -> str:
    """Only the calendar of Home Assistant."""
    report = _fill_ha(0, 100)
    if not report.get("completed"):
        raise tasks.Aborted(report.get("error") or t("ha.error.not_updated"))
    if report.get("error"):
        raise tasks.Partly(report["error"])
    return t("ha.enabled")


def _disable_ha_job(entity: str):
    def job() -> str:
        if entity:
            tasks.phase(t("task.clear", name=storage.read_ha()["calendar_name"] or entity), 0, 100, "task.events")
            actions = ("again", "disable_ha_keep_events")
            try:
                result = ha_calendar.delete_own_events(storage, entity, progress=tasks.progress)
            except ha_calendar.HaError as error:
                raise tasks.Aborted(t("ha.error.disable") + " " + str(error), actions) from error
            if result["errors"]:
                raise tasks.Aborted(t("ha.error.disable") + " " + result["errors"][0], actions)
        storage.write_ha({"enabled": False})
        storage.set_ha_status()
        return t("ha.disabled")
    return job


def after_change(page: str, message: str = ""):
    """A setting that changes the events was saved: update them in the background."""
    if not any_active():
        return saved(page, message or t("saved"))
    tasks.start("calendars", t("task.calendars"), _fill_job(t("calendars.updated")), queue=True)
    return saved(page, task=True)


# --- Events: title and leave --------------------------------------------------------

def _example(day: date, template: str | None = None) -> tuple[str, bool]:
    """The title of the next shift, and whether that is a real shift.

    Without a template the saved one counts.
    """
    shifts = storage.visible_shifts(storage.shifts_between(day, day + timedelta(days=90)))
    shift = shifts[0] if shifts else {
        "date": day, "start_minutes": 540, "end_minutes": 1050, "store": "Utrecht",
        "department": "Verkoop", "break_minutes": 30, "total_minutes": 480, "hour_code_id": None,
    }
    template = template or storage.icloud_title()
    if not template:
        return shift_title(int(shift["end_minutes"]), shift.get("store") or ""), bool(shifts)
    codes = {c["id"]: (c["code"], c["name"]) for c in storage.read_hour_codes()}
    return event_title.make_title(template, shift, codes), bool(shifts)


def example_title() -> str:
    return _example(clock.today())[0]


def _events_page():
    return url_for("calendars.events")


@bp.route("/settings/events")
def events():
    title, real = _example(clock.today())
    return render_template(
        "settings_events.html",
        template=storage.icloud_title() or event_title.DEFAULT,
        is_default=not storage.icloud_title(),
        fields=event_title.FIELDS,
        max_length=event_title.MAX_LENGTH,
        example=title, example_is_real=real,
        leave_in_calendars=storage.leave_to_calendar(),
        any_active=any_active(),
    )


@bp.route("/settings/events", methods=["POST"])
def save_events():
    if request.form.get("reset"):
        storage.set_icloud_title(None)
        return after_change(_events_page())
    text = (request.form.get("title") or "").strip()
    error = event_title.check(text)
    if error:
        return refused(_events_page(), error)
    storage.set_icloud_title(None if text == event_title.DEFAULT else text)
    storage.meta_set("leave_to_calendar", "1" if request.form.get("leave") else "0")
    return after_change(_events_page())


@bp.route("/settings/events/preview")
def preview():
    """The title of the next shift with the text that is being typed."""
    text = request.args.get("title") or ""
    error = event_title.check(text)
    return jsonify(ok=not error, text=error or _example(clock.today(), text)[0])


@bp.route("/settings/events/refill", methods=["POST"])
def refill():
    if not any_active():
        return saved(_events_page())
    if not tasks.start("calendars", t("task.calendars"), _fill_job(t("calendars.refilled"), again=True)):
        return refused(_events_page(), t("task.busy"))
    return saved(_events_page(), task=True)


# --- Home Assistant calendar -----------------------------------------------------

def _ha_page():
    return url_for("calendars.ha")


@bp.route("/settings/ha")
def ha():
    conf, status = storage.read_ha(), storage.read_ha_status()
    return render_template(
        "settings_ha.html",
        available=ha_calendar.available(),
        enabled=conf["enabled"],
        exists=bool(conf["entity"]),
        name=conf["calendar_name"] or conf["name"] or storage.ha_default_name(),
        latest=status["latest"], report=status["report"], error=status["error"],
    )


@bp.route("/settings/ha/enable", methods=["POST"])
def enable_ha():
    if not ha_calendar.available():
        return saved(_ha_page())
    if tasks.running():
        return refused(_ha_page(), t("task.busy"))
    storage.write_ha({"enabled": True})
    tasks.start("calendars", t("task.ha"), ha_job)
    return saved(_ha_page(), task=True)


@bp.route("/settings/ha/disable", methods=["POST"])
def disable_ha():
    conf = storage.read_ha()
    if not conf["enabled"]:
        return saved(_ha_page())
    if not tasks.start("calendars", t("task.ha"), _disable_ha_job(conf["entity"])):
        return refused(_ha_page(), t("task.busy"))
    return saved(_ha_page(), task=True)


@bp.route("/settings/ha/name", methods=["POST"])
def rename_ha():
    name = (request.form.get("name") or "").strip()
    if not name:
        return refused(_ha_page(), t("ha.error.name"))
    conf = storage.read_ha()
    if not conf["entity"]:
        # No calendar yet: the name is used as soon as it is created.
        storage.write_ha({"name": name})
        return saved(_ha_page(), t("saved"))
    if not ha_calendar.available():
        return saved(_ha_page())
    try:
        ha_calendar.HaClient().rename_calendar(conf["entity"], name)
    except ha_calendar.HaError as error:
        return refused(_ha_page(), str(error))
    storage.write_ha({"name": name, "calendar_name": name})
    return saved(_ha_page(), t("saved"))
