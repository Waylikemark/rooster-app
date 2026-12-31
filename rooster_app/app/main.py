"""Rooster: MyManus in the sidebar of Home Assistant.

The pages talk to the local database. MyManus is called from the background sync and
from the sync button, not on every page view. The calendars are contacted when the user
asks for it in Settings, and after every successful sync when they are enabled.

This module has the door (ingress, login, CSRF) and the pages about the schedule. The
settings are in settings_pages.py, icloud_admin.py and calendar_admin.py.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import threading
from datetime import datetime, timedelta

from flask import Flask, Response, abort, flash, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import access
import calendar_admin
import clock
import formats
import i18n
import icloud_admin
import leave as leave_module
import schedule_page
import settings_pages
import storage
import sync as sync_module
import sync_job
import tasks
import time_balance
from i18n import t, tn
from icons import icon
from responses import refused, saved

VERSION = "2.3.0"
log = logging.getLogger("rooster")

# Only the ingress proxy of the Supervisor, not the whole docker network 172.30.32.0/23.
# Another address in that network does not prove that the request came from the sidebar.
# Tests and the smoke test set INGRESS_NETWORK to their own source; in Home Assistant
# this default stays.
DEFAULT_INGRESS = "172.30.32.2"


def networks_from(text: str) -> list:
    out = []
    for piece in text.split(","):
        piece = piece.strip()
        if not piece:
            continue
        try:
            out.append(ipaddress.ip_network(piece))
        except ValueError:
            log.warning("INGRESS_NETWORK skips '%s'", piece)
    return out


def switch(name: str) -> bool:
    """On or off from the environment. An unknown value stops the app: a typo must not
    silently switch off the login.
    """
    value = os.environ.get(name, "").strip().lower()
    if value in {"1", "ja", "true", "yes", "on", "aan"}:
        return True
    if value in {"", "0", "nee", "false", "no", "off", "uit"}:
        return False
    raise SystemExit(f"{name}={os.environ.get(name)!r} begrijp ik niet. Gebruik 1 (aan) of 0 (uit).")


# Standalone container (docker compose) instead of the add-on. There is no sidebar that
# already asked for a login, so the app asks for its own password.
STANDALONE = switch("STANDALONE")

INGRESS_NETWORKS = networks_from(os.environ.get("INGRESS_NETWORK", DEFAULT_INGRESS))
if not INGRESS_NETWORKS:
    INGRESS_NETWORKS = networks_from(DEFAULT_INGRESS)
# Docker hands out its own networks in 172.16.0.0/12, and 172.30.32.2 can easily be one
# of them. Without Home Assistant an ingress header is therefore never genuine; it would
# bypass the password.
if STANDALONE:
    INGRESS_NETWORKS = []


def sender_allowed(sender: str, networks=None) -> bool:
    chosen = INGRESS_NETWORKS if networks is None else networks
    try:
        ip = ipaddress.ip_address(sender)
    except ValueError:
        return False
    return any(ip in network for network in chosen)


def _secret_key() -> str:
    fixed = os.environ.get("SECRET_KEY")
    if fixed:
        return fixed
    path = os.path.join(storage.DATA_DIR, "secret_key")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as file:
            key = file.read().strip()
        if key:
            return key
    key = secrets.token_hex(32)
    storage.write_file_0600(path, key)
    return key


class IngressMiddleware:
    """Ingress serves the app under a path that differs per installation.

    Without SCRIPT_NAME the links point to the root of Home Assistant instead of to this
    add-on.
    """

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = environ.get("HTTP_X_INGRESS_PATH")
        # Without Home Assistant a header sent along would make every link point to a
        # made-up path.
        if path and not STANDALONE:
            environ["SCRIPT_NAME"] = path.rstrip("/")
        return self.wsgi_app(environ, start_response)


app = Flask(__name__)
app.secret_key = _secret_key()
app.wsgi_app = IngressMiddleware(app.wsgi_app)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Another app can run on the same machine on another port. A browser does not separate
# cookies by port; with the default name "session" two apps would sign each other out.
app.config["SESSION_COOKIE_NAME"] = "rooster_app_session"
app.config["SESSION_COOKIE_SECURE"] = switch("SESSION_COOKIE_SECURE")
app.config["STANDALONE"] = STANDALONE
# The address of a static file has the version in it, so it can stay in the cache.
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = timedelta(days=30)
app.config["TEMPLATES_AUTO_RELOAD"] = os.environ.get("TEMPLATES_AUTO_RELOAD") == "1"

storage.init_db()


def csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def _may_manage() -> bool:
    return logged_in() if STANDALONE else via_ingress() and access.can_manage()


def _task_state() -> dict:
    """Progress and errors are for those who can do something about them."""
    return tasks.public_state() if _may_manage() else {"status": "none"}


@app.context_processor
def template_globals() -> dict:
    return {
        "language": i18n.language(),
        "task": _task_state(),
        "may_manage": _may_manage(),
        "tabs": access.pages() if _may_manage() or via_ingress() else (),
        "ingress": via_ingress(),
        # A new version must not be drawn with the old style sheet from the cache.
        "asset": lambda name: url_for("static", filename=name, v=VERSION),
    }


app.jinja_env.globals.update(
    csrf_token=csrf_token, version=VERSION, standalone=STANDALONE, t=t, tn=tn, icon=icon, formats=formats)
app.jinja_env.filters.update(
    hours=formats.hours, signed=lambda value: formats.hours(value, sign=True), number=formats.number,
    moment=lambda iso: formats.moment(iso, clock.now()))


def via_ingress() -> bool:
    if not request.environ.get("HTTP_X_INGRESS_PATH"):
        return False
    return sender_allowed(request.remote_addr or "")


def _csrf_ok() -> bool:
    expected = session.get("csrf_token") or ""
    received = request.form.get("csrf_token") or ""
    if not expected or len(expected) != len(received):
        return False
    return secrets.compare_digest(expected, received)


ACCESS_PATH = os.path.join(storage.DATA_DIR, "toegang.json")
PASSWORD_MIN_LENGTH = 8
MAX_ATTEMPTS = 5
WAIT_TIME = timedelta(minutes=15)
# Per sender (attempts, last time). In memory: after a restart this may be gone.
FAILED: dict[str, tuple[int, datetime]] = {}
OPEN_PAGES = {"login", "static"}


def _password_hash() -> str:
    try:
        with open(ACCESS_PATH, encoding="utf-8") as file:
            return str(json.load(file).get("hash") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def _marker(password_hash: str) -> str:
    # A session belongs to one password. After a new password (or a removed
    # toegang.json) every other device is signed out. The hash itself is not in the
    # cookie: that is signed, not encrypted.
    return hmac.new(str(app.secret_key).encode(), password_hash.encode(), hashlib.sha256).hexdigest()[:32]


def logged_in() -> bool:
    current = _password_hash()
    return bool(current) and secrets.compare_digest(session.get("access") or "", _marker(current))


def _still_waiting() -> int:
    attempts, last = FAILED.get(request.remote_addr or "", (0, None))
    if attempts < MAX_ATTEMPTS or last is None:
        return 0
    over = last + WAIT_TIME - clock.now()
    if over <= timedelta(0):
        FAILED.pop(request.remote_addr or "", None)
        return 0
    return int(over.total_seconds() // 60) + 1


@app.before_request
def gatekeeper():
    if STANDALONE:
        if request.endpoint in OPEN_PAGES or logged_in():
            return None
        return redirect(url_for("login"))
    # Everything goes through the sidebar, where Home Assistant already asked for a
    # login. Without that proxy the request does not come from the user.
    if not via_ingress():
        abort(403)
    if access.allowed(request.endpoint, request.method):
        return None
    i18n.choose_language()
    home = request.endpoint != "schedule" and "schedule" in access.pages()
    return render_template("message.html", title=t("access.denied"), text=t("access.denied_text"), home=home), 403


@app.before_request
def prepare():
    if request.endpoint != "static":
        i18n.choose_language()


@app.before_request
def check_csrf():
    if request.method == "POST" and not _csrf_ok():
        abort(400, t("error.csrf"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if not STANDALONE:
        abort(404)
    first_time = not _password_hash()
    if request.method == "GET":
        return render_template("login.html", first_time=first_time, minimum=PASSWORD_MIN_LENGTH)
    error = _choose_password() if first_time else _sign_in()
    if error:
        flash(error, "error")
        return redirect(url_for("login"))
    return redirect(url_for("schedule"))


def _choose_password() -> str:
    password = request.form.get("password", "")
    if len(password) < PASSWORD_MIN_LENGTH:
        return t("login.error.length", minimum=PASSWORD_MIN_LENGTH)
    if password != request.form.get("again", ""):
        return t("login.error.different")
    storage.write_file_0600(ACCESS_PATH, json.dumps({"hash": generate_password_hash(password)}))
    session["access"] = _marker(_password_hash())
    session.permanent = True
    flash(t("login.done"), "success")
    return ""


def _sign_in() -> str:
    sender = request.remote_addr or ""
    wait = _still_waiting()
    if wait:
        return t("login.error.wait", minutes=wait)
    if not check_password_hash(_password_hash(), request.form.get("password", "")):
        attempts, _ = FAILED.get(sender, (0, None))
        FAILED[sender] = (attempts + 1, clock.now())
        return t("login.error.wrong")
    FAILED.pop(sender, None)
    session["access"] = _marker(_password_hash())
    # Without the tick you are signed out as soon as you close the browser.
    session.permanent = request.form.get("remember") == "yes"
    return ""


@app.route("/logout", methods=["POST"])
def logout():
    session.pop("access", None)
    flash(t("login.logged_out"), "success")
    return redirect(url_for("login"))


@app.errorhandler(403)
def no_access(_error):
    return render_template("message.html", title=t("no_access.title"), text=t("no_access.text")), 403


@app.errorhandler(400)
@app.errorhandler(404)
def wrong_address(error):
    text = t("error.csrf") if request.method == "POST" else t("error.address")
    return render_template("message.html", title=text, text="", home=True), error.code


# --- Pages ---------------------------------------------------------------------

@app.route("/")
def schedule():
    try:
        context = schedule_page.build_context(
            request.args, clock.now(), with_colleagues=access.sees_colleagues())
    except schedule_page.InvalidRequest:
        abort(400)
    return render_template("schedule.html", **context)


@app.route("/photo/<person>")
def photo(person: str):
    image = storage.read_photo(person)
    kind = sync_module.photo_type(image or b"")
    if kind is None:
        abort(404)
    answer = Response(image, mimetype=kind)
    # The address has the version of the photo in it.
    answer.headers["Cache-Control"] = "private, max-age=2592000"
    answer.headers["X-Content-Type-Options"] = "nosniff"
    return answer


@app.route("/balance")
def balance():
    state = time_balance.view(
        storage.all_summaries(),
        clock.today(),
        storage.meta_get("time_balance_name") or "",
        settings_pages.extra_balances(),
    )
    return render_template("balance.html", state=state, today=clock.today())


@app.route("/leave")
def leave():
    state = leave_module.view(
        storage.read_leave_balance(), storage.all_leave(), clock.today(),
        storage.all_summaries(), storage.read_leave_days())
    return render_template("leave.html", state=state)


app.register_blueprint(settings_pages.bp)
app.register_blueprint(icloud_admin.bp)
app.register_blueprint(calendar_admin.bp)


# --- Tasks ---------------------------------------------------------------------

@app.route("/sync", methods=["POST"])
def sync():
    page = url_for("settings.overview")
    # A regular sync may be running already: then show that one.
    if sync_job.start() or tasks.show("sync"):
        return saved(page, task=True)
    return refused(page, t("task.busy"))


@app.route("/task")
def task():
    answer = jsonify(_task_state())
    answer.headers["Cache-Control"] = "no-store"
    return answer


@app.route("/task/<action>", methods=["POST"])
def task_action(action: str):
    page = url_for("settings.overview")
    if action == "dismiss":
        tasks.dismiss()
        return saved(page)
    current = tasks.state()
    # Only what the task itself offers: these choices leave events behind.
    if not current or action not in current["actions"]:
        return refused(page, t("error.page"))
    if action == "again":
        return saved(page, task=True) if tasks.again() else refused(page, t("task.busy"))
    if action == "disconnect_keep_events":
        storage.disconnect_icloud()
    elif action == "keep_old_events":
        storage.set_previous_calendar("", "")
    elif action == "disable_ha_keep_events":
        storage.write_ha({"enabled": False})
        storage.set_ha_status()
    tasks.dismiss()
    return saved(page, t("saved"))


def _configure_logging() -> None:
    level_ = os.environ.get("LOG_LEVEL", "info").upper()
    if level_ == "NOTICE":
        level_ = "INFO"
    if level_ == "FATAL":
        level_ = "CRITICAL"
    if level_ == "TRACE":
        level_ = "DEBUG"
    logging.basicConfig(level=getattr(logging, level_, logging.INFO), format="%(levelname)s %(message)s")


if __name__ == "__main__":
    _configure_logging()
    # 0.0.0.0 because the Supervisor reaches the container over the docker network, not
    # over localhost inside the container.
    port = int(os.environ.get("PORT", "8099"))
    if os.environ.get("ROOSTER_NO_BACKGROUND") != "1":
        threading.Thread(target=sync_job.background_loop, name="sync", daemon=True).start()
    from waitress import serve

    log.info("Rooster listens on port %s", port)
    serve(app, host="0.0.0.0", port=port, threads=4)
