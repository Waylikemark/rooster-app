"""One task in the background at a time, with its progress.

A sync, filling a calendar and clearing one can all take a while. They run here, so that
the page answers right away and every screen can show how far along the work is. The
browser asks for `public_state` while a task runs (static/app.js).
"""
from __future__ import annotations

import itertools
import logging
import threading

from i18n import t

log = logging.getLogger("rooster")

# Also held by work that does not show progress, such as the export.
lock = threading.Lock()

_guard = threading.Lock()
_ids = itertools.count(1)
_state: dict | None = None
_job = None
_next: tuple | None = None

class Aborted(Exception):
    """The task stopped on purpose. `actions` are the ways out for the user."""

    def __init__(self, message: str, actions: tuple[str, ...] = ("again",), detail: str = ""):
        super().__init__(message)
        self.message = message
        self.detail = detail
        self.actions = tuple(actions)


class Partly(Exception):
    """The task finished, but not everything worked. Carries what the user should know."""


def state() -> dict | None:
    with _guard:
        return dict(_state) if _state else None


def running() -> bool:
    current = state()
    return bool(current) and current["status"] == "running"


def _update(**change) -> None:
    with _guard:
        if _state is not None:
            _state.update(change)


def phase(title: str, start: int = 0, end: int = 100, unit: str = "") -> None:
    """Begin a new part of the task, which fills the bar from `start` to `end` percent.

    `unit` is the key of the text under the title, with {done} and {total}.
    """
    _update(title=title, detail="", percent=start, _start=start, _end=end, _unit=unit)


def progress(done: int, total: int) -> None:
    with _guard:
        if _state is None:
            return
        start, end, unit = _state["_start"], _state["_end"], _state["_unit"]
        share = min(1, done / total) if total else 0
        _state["percent"] = round(start + (end - start) * share)
        _state["detail"] = t(unit, done=done, total=total) if unit and done else ""


def start(kind: str, title: str, job, quiet: bool = False, queue: bool = False) -> bool:
    """Run `job` in a thread. False when another task is still running.

    With `queue` the job waits for the running task instead. Only the last one waits:
    these jobs bring the calendars up to date, and once is enough.

    A quiet task is one the user did not ask for. It only shows up when the user asks
    for the same thing while it runs; see `show`.
    """
    global _state, _job, _next
    with _guard:
        if _state and _state["status"] == "running":
            if queue:
                _next = (kind, title, job)
                _state["quiet"] = False
            return queue
        _state = {
            "id": next(_ids), "kind": kind, "title": title, "detail": "", "percent": 0,
            "status": "running", "message": "", "actions": (), "quiet": quiet,
            "_start": 0, "_end": 100, "_unit": "",
        }
        _job = job
    threading.Thread(target=_run, args=(job,), name=kind, daemon=True).start()
    return True


def _run(job) -> None:
    global _job, _next
    outcome = _outcome(job)
    with _guard:
        waiting, _next = _next, None
        if waiting is None:
            _state.update(outcome)
            return
        kind, title, job = waiting
        _state.update(kind=kind, title=title, detail="", percent=0, _start=0, _end=100, _unit="")
        _job = job
    _run(job)


def _outcome(job) -> dict:
    if not lock.acquire(timeout=120):
        return {"status": "error", "message": t("task.busy"), "detail": "", "actions": ("again",)}
    try:
        return {"status": "success", "percent": 100, "message": job() or "", "detail": ""}
    except Partly as partly:
        return {"status": "warning", "percent": 100, "message": str(partly), "detail": ""}
    except Aborted as error:
        return {"status": "error", "message": error.message, "detail": error.detail, "actions": error.actions}
    except Exception:
        log.exception("Task crashed")
        return {"status": "error", "message": t("task.crashed"), "detail": "", "actions": ("again",)}
    finally:
        lock.release()


def show(kind: str) -> bool:
    """Make a quiet task of this kind visible. False when it is not running."""
    with _guard:
        if _state and _state["status"] == "running" and _state["kind"] == kind:
            _state["quiet"] = False
            return True
    return False


def again() -> bool:
    current = state()
    if not current or current["status"] != "error" or _job is None:
        return False
    return start(current["kind"], current["title"], _job)


def dismiss() -> None:
    global _state
    with _guard:
        if _state and _state["status"] != "running":
            _state = None


def public_state() -> dict:
    """What the browser may know. A quiet task stays out of sight."""
    current = state()
    if not current or current["quiet"]:
        return {"status": "none"}
    shown = {key: current[key] for key in ("id", "kind", "title", "detail", "percent", "status", "message")}
    shown["actions"] = [{"name": name, "label": t(f"action.{name}")} for name in current["actions"]]
    return shown
