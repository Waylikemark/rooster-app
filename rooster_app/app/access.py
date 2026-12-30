"""What other users of Home Assistant may see.

Home Assistant shows the app in the sidebar of everyone (`panel_admin: false`), and this
module decides what they get. Administrators always see everything. For the others the
administrator chooses a level; until then they see nothing.

The Supervisor says who is asking with X-Remote-User-Id, and removes that header when a
browser sends it. Who is an administrator we ask Home Assistant.
"""
from __future__ import annotations

import logging
import os
import threading
import time

from flask import current_app, g, request

import storage
from ha_calendar import HaClient, HaError

log = logging.getLogger("rooster")

LEVELS = ("none", "schedule", "view", "all")
DEFAULT = "none"
ADMIN_GROUP = "system-admin"

# What each level may open. Everything else, also a page that is added later, is only for
# those who may change things.
_PAGES = {"none": (), "schedule": ("schedule",), "view": ("schedule", "balance", "leave")}
# Nobody gives themselves more.
_ADMIN = ("settings.access", "settings.save_access", "settings.save_access_colleagues")
_COLLEAGUES = ("photo", "settings.functions", "settings.save_functions")
# Needed by every page. /task tells them nothing; see main.task.
_ALWAYS = ("static", "task")

_KEEP = 300  # seconds that the list of administrators is good for
_RETRY = 30
_guard = threading.Lock()
_known: set[str] | None = None
_until = 0.0


def level() -> str:
    """The level for users who are not an administrator."""
    chosen = storage.meta_get("access")
    return chosen if chosen in LEVELS else DEFAULT


def _fetch_admins() -> set[str]:
    client = HaClient(timeout=5)
    try:
        return client.admins()
    finally:
        client.close()


def admins() -> set[str] | None:
    """The ids of the administrators. None when Home Assistant never told us."""
    global _known, _until
    with _guard:
        if time.monotonic() >= _until:
            try:
                _known = _fetch_admins()
                _until = time.monotonic() + _KEEP
            except HaError as error:
                # The previous list is better than locking everyone out.
                log.warning("Could not ask Home Assistant for the administrators: %s", error)
                _until = time.monotonic() + _RETRY
        return _known


def is_admin() -> bool:
    if "is_admin" not in g:
        g.is_admin = _is_admin()
    return g.is_admin


def _is_admin() -> bool:
    # The standalone app has one password, and without a Supervisor (development, the
    # smoke test) there are no users.
    if current_app.config["STANDALONE"] or not os.environ.get("SUPERVISOR_TOKEN"):
        return True
    user = request.headers.get("X-Remote-User-Id")
    if not user:
        return False
    known = admins()
    if known is None:
        # Recent versions of the Supervisor send the groups along. Only as a way out:
        # older ones do not remove this header when a browser makes it up.
        return ADMIN_GROUP in request.headers.get("X-Remote-User-Groups", "").split(",")
    return user in known


def can_manage() -> bool:
    """Whether this user may change things and see the settings."""
    return is_admin() or level() == "all"


def colleagues_shared() -> bool:
    """Whether others see the colleagues in the schedule. Off until an administrator says so."""
    return storage.meta_get("access_colleagues") == "1"


def sees_colleagues() -> bool:
    return is_admin() or (level() != "none" and colleagues_shared())


def pages() -> tuple[str, ...]:
    """The tabs for this user."""
    return (*_PAGES["view"], "settings") if can_manage() else _PAGES[level()]


def allowed(endpoint: str | None, method: str) -> bool:
    if endpoint in _ADMIN:
        return is_admin()
    if endpoint in _COLLEAGUES and not sees_colleagues():
        return False
    if endpoint == "photo":
        return True
    if endpoint is None or endpoint in _ALWAYS or can_manage():
        return True
    return method in ("GET", "HEAD") and endpoint in _PAGES[level()]
