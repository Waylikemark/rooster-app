"""A sync from start to finish: MyManus first, then the calendars.

Runs as a background task (tasks.py), both for the button and for the regular sync.
"""
from __future__ import annotations

import logging
import time
from datetime import timedelta

import calendar_admin
import clock
import formats
import ha_calendar
import storage
import tasks
from i18n import t
from manus import ManusClient, ManusError
from sync import synchronize

log = logging.getLogger("rooster")

# How the bar is divided. Fetching the weeks takes the most time.
_WEEKS, _BALANCES, _WITHOUT_CALENDARS = 50, 65, 100


def start(quiet: bool = False, queue: bool = False) -> bool:
    return tasks.start("sync", t("task.schedule"), run, quiet=quiet, queue=queue)


def _progress(until: int):
    weeks_until = round(until * _WEEKS / _BALANCES)

    def report(part: str, done: int, total: int) -> None:
        if done == 0:
            if part == "weeks":
                tasks.phase(t("task.schedule"), 0, weeks_until, "task.weeks")
            else:
                tasks.phase(t("task.balances"), weeks_until, until)
        tasks.progress(done, total)

    return report


def run() -> str:
    """The job. Errors of MyManus stop it; an error in a calendar leaves the schedule in place."""
    moment = clock.now()
    storage.meta_set("last_attempt", moment.replace(microsecond=0).isoformat())
    until = _BALANCES if calendar_admin.any_active() else _WITHOUT_CALENDARS
    try:
        report = synchronize(ManusClient(), storage, moment.date(), progress=_progress(until))
    except ManusError as error:
        log.info("Sync failed: %s", error)
        raise _stopped(str(error)) from error
    except Exception as error:
        log.exception("Sync crashed")
        raise _stopped(t("sync.error.crashed")) from error
    storage.meta_set("last_error", " ".join(report["warnings"]))
    storage.meta_set("last_success", moment.replace(microsecond=0).isoformat())
    log.info("Sync done, %s weeks", report["weeks"])
    _done, errors = calendar_admin.fill_all(until)
    errors = [*report["warnings"], *errors]
    if errors:
        raise tasks.Partly(" ".join(errors))
    return t("sync.done")


def _stopped(message: str) -> tasks.Aborted:
    storage.meta_set("last_error", message)
    latest = storage.meta_get("last_success")
    detail = t("sync.latest", moment=formats.moment(latest, clock.now())) if latest else ""
    return tasks.Aborted(message, detail=detail)


# --- The regular sync ----------------------------------------------------------------

def _due() -> bool:
    if storage.credentials()[2] == "none":
        return False
    now = clock.now()
    latest = formats.parse(storage.meta_get("last_attempt"), now)
    return latest is None or now - latest >= timedelta(hours=storage.sync_hours())


def _first_ha_fill() -> None:
    """The Home Assistant calendar is on by default, but empty until the first fill.

    We do not wait for the next MyManus sync (up to sync_hours later): the schedule is
    already in the database. A failed attempt is retried with the regular sync.
    """
    conf = storage.read_ha()
    if not conf["enabled"] or not ha_calendar.available():
        return
    if storage.meta_get("ha_last") or storage.meta_get("ha_error"):
        return
    log.info("Filling the Home Assistant calendar for the first time")
    tasks.start("calendars", t("task.ha"), calendar_admin.ha_job, quiet=True)


def background_loop() -> None:
    # Not right at the start: Home Assistant is still busy then, and a failed first
    # attempt must not turn into a storm of restarts.
    time.sleep(20)
    try:
        _first_ha_fill()
    except Exception:
        log.exception("First fill of the Home Assistant calendar was skipped")
    while True:
        try:
            if _due():
                start(quiet=True)
        except Exception:
            log.exception("Background sync was skipped")
        time.sleep(60)
