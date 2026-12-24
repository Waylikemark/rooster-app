"""Rooster: MyManus in the sidebar of Home Assistant.

The pages talk to the local database. MyManus is called from the background sync and
from the sync button, not on every page view. The iCloud calendar is only contacted when
the user asks for it in Settings, and after every successful sync when it is enabled.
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
import time
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from flask import Flask, Response, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import event_title
import calendar_admin
import diagnostics
import icloud_admin
import storage
import schedule_page
from ics import shift_title
from dates import month_name, WEEKDAYS
from ha_calendar import available as ha_available, mirror_to_ha, report_text as ha_report_text
from icloud import mirror_to_icloud, report_text
from manus import ManusClient, ManusError
from sync import synchronize
from time_balance import view as time_balance_view
import time_balance as time_balance_module
import alarm as alarm_module
from leave import view as leave_view

VERSION = "1.19.0"
AMSTERDAM = ZoneInfo("Europe/Amsterdam")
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

_SYNC = threading.Lock()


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
app.config["TEMPLATES_AUTO_RELOAD"] = os.environ.get("TEMPLATES_AUTO_RELOAD") == "1"

storage.init_db()


def now() -> datetime:
    return datetime.now(AMSTERDAM)


def today() -> date:
    return now().date()


def csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def _hours(value, symbol: bool = False) -> str:
    """Hours (a decimal number) as hh:mm, the way MyManus shows them."""
    if value is None:
        return "—"
    minutes = int((Decimal(str(value)) * 60).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    text = f"{abs(minutes) // 60}:{abs(minutes) % 60:02d}"
    if minutes < 0:
        return "−" + text
    if symbol and minutes > 0:
        return "+" + text
    return text


def _hh_mm(value) -> str:
    """Hours as hh:mm, the way MyManus shows them. Half minutes are dropped, just like
    there: 9.375 hours is 9:22.
    """
    minutes = int(Decimal(str(value or 0)) * 60)
    return f"{minutes // 60}:{minutes % 60:02d}"


def _clock_minutes(minutes, symbol: bool = False) -> str:
    """Minutes as hh:mm, the way MyManus shows them. Half minutes are dropped."""
    value = int(abs(Decimal(str(minutes or 0))))
    text = f"{value // 60}:{value % 60:02d}"
    if not symbol or value == 0:
        return text
    return ("+" if Decimal(str(minutes)) > 0 else "−") + text


def _number(value) -> str:
    """Remove decimals but keep the zeros of the whole number.

    50 must not become 5: rstrip on the whole text also eats the zero of 50.
    """
    text = format(Decimal(value), "f")
    if "." in text:
        whole, fraction = text.split(".", 1)
        fraction = fraction.rstrip("0")
        text = whole if not fraction else f"{whole}.{fraction}"
    return text.replace(".", ",")


def _ago(iso: str | None) -> str:
    if not iso:
        return "nog niet"
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    if then.tzinfo is None:
        then = then.replace(tzinfo=AMSTERDAM)
    minutes = int((now() - then).total_seconds() // 60)
    if minutes < 1:
        return "zojuist"
    if minutes < 60:
        return f"{minutes} min geleden" if minutes != 1 else "1 minuut geleden"
    hours = minutes // 60
    if hours < 48:
        return f"{hours} uur geleden" if hours != 1 else "1 uur geleden"
    days = hours // 24
    return f"{days} dagen geleden" if days != 1 else "1 dag geleden"


@app.context_processor
def template_globals():
    # Only during a request. There is no request yet while starting.
    try:
        ingress = via_ingress()
    except RuntimeError:
        ingress = False
    return {"via_ingress": ingress}


app.jinja_env.globals["csrf_token"] = csrf_token
app.jinja_env.globals["version"] = VERSION
app.jinja_env.globals["standalone"] = STANDALONE
app.jinja_env.globals["month_name"] = month_name
app.jinja_env.filters["ago"] = lambda iso: _ago(iso)
app.jinja_env.filters["hours"] = lambda value: _hours(value)
app.jinja_env.filters["signed_hours"] = lambda value: _hours(value, symbol=True)
app.jinja_env.filters["number"] = _number
app.jinja_env.filters["hh_mm"] = _hh_mm
app.jinja_env.filters["clock"] = _clock_minutes
app.jinja_env.filters["clock_symbol"] = lambda minutes: _clock_minutes(minutes, symbol=True)
app.jinja_env.filters["short"] = lambda day: f"{WEEKDAYS[day.weekday()][:2]} {day.day} {month_name(day.year, day.month).split()[0][:3]}"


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


def _back(default: str) -> str:
    referer = request.referrer or ""
    if referer:
        piece = urlsplit(referer)
        own = urlsplit(request.host_url)
        if piece.netloc == own.netloc and piece.path.startswith("/"):
            return piece.path + (f"?{piece.query}" if piece.query else "")
    return default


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
    over = last + WAIT_TIME - now()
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
    if via_ingress():
        return None
    abort(403)


@app.route("/login", methods=["GET", "POST"])
def login():
    if not STANDALONE:
        abort(404)
    first_time = not _password_hash()
    if request.method == "POST":
        wait = _still_waiting()
        password = request.form.get("password", "")
        if first_time:
            if len(password) < PASSWORD_MIN_LENGTH:
                flash(f"Kies een wachtwoord van minstens {PASSWORD_MIN_LENGTH} tekens.", "error")
            elif password != request.form.get("again", ""):
                flash("De twee wachtwoorden zijn niet hetzelfde.", "error")
            else:
                storage.write_file_0600(ACCESS_PATH, json.dumps({"hash": generate_password_hash(password)}))
                session["access"] = _marker(_password_hash())
                session.permanent = True
                flash("Je wachtwoord staat. Vanaf nu log je hiermee in.", "success")
                return redirect(url_for("schedule"))
        elif wait:
            flash(f"Te veel mislukte pogingen. Probeer het over {wait} minuten opnieuw.", "error")
        elif check_password_hash(_password_hash(), password):
            FAILED.pop(request.remote_addr or "", None)
            session["access"] = _marker(_password_hash())
            # Without the tick you are signed out as soon as you close the browser.
            session.permanent = request.form.get("remember") == "yes"
            return redirect(url_for("schedule"))
        else:
            attempts, _ = FAILED.get(request.remote_addr or "", (0, None))
            FAILED[request.remote_addr or ""] = (attempts + 1, now())
            flash("Dat wachtwoord klopt niet.", "error")
        return redirect(url_for("login"))
    return render_template("login.html", first_time=first_time, minimum=PASSWORD_MIN_LENGTH)


@app.route("/logout", methods=["POST"])
def logout():
    session.pop("access", None)
    flash("Je bent uitgelogd.", "success")
    return redirect(url_for("login"))


@app.before_request
def check_csrf():
    if request.method != "POST":
        return None
    if not _csrf_ok():
        abort(400, "Deze opdracht kwam niet van de app zelf.")
    return None


@app.errorhandler(403)
def no_access(_error):
    return render_template("no_access.html"), 403


@app.route("/")
def schedule():
    try:
        context = schedule_page.build_context(
            request.args,
            today(),
            now(),
            _ago(storage.meta_get("last_success")),
        )
    except schedule_page.InvalidRequest as error:
        abort(400, str(error))
    anchor = context["anchor"]
    context["window_notice"] = _window_notice(anchor.year, anchor.month)
    return render_template("schedule.html", **context)


def _window_notice(year: int, month: int) -> str:
    """A month completely outside the fetched window: what is shown is from earlier, or
    there is nothing.
    """
    first_day, last_day = storage.sync_range(today())
    first = date(year, month, 1)
    latest = (date(year + (month == 12), month % 12 + 1, 1)) - timedelta(days=1)
    if latest >= first_day and first <= last_day:
        return ""
    return (
        f"Deze maand valt buiten wat de app ophaalt ({_date_text(first_day)} t/m {_date_text(last_day)}). "
        "Je ziet alleen wat eerder is opgehaald, en wijzigingen in het rooster komen hier niet binnen. "
        "Het venster stel je in bij Instellingen, onder Synchroniseren."
    )


@app.route("/balance")
def time_balance():
    state = time_balance_view(
        storage.all_summaries(),
        today(),
        storage.meta_get("time_balance_name") or "",
        _extra_balances(),
    )
    return render_template("balance.html", p=state)


def _extra_balances() -> list[str]:
    try:
        listing = json.loads(storage.meta_get("extra_balances") or "[]")
    except ValueError:
        return []
    return [name for name in listing if isinstance(name, str)]


@app.route("/settings/balances", methods=["POST"])
def save_balances():
    names = time_balance_module.balance_names(storage.all_summaries())
    chosen = request.form.get("time_balance") or ""
    storage.meta_set("time_balance_name", chosen if chosen in names else None)
    extra = [name for name in request.form.getlist("extra") if name in names and name != chosen]
    storage.meta_set("extra_balances", json.dumps(extra, ensure_ascii=False) if extra else None)
    flash("Saldi opgeslagen.", "success")
    return redirect(url_for("settings"))


def _balance_choice() -> dict:
    summaries = storage.all_summaries()
    names = time_balance_module.balance_names(summaries)
    chosen = storage.meta_get("time_balance_name") or ""
    automatic = time_balance_module.choose_time_balance(names)
    active = time_balance_module.choose_time_balance(names, chosen)
    extra = set(_extra_balances())
    return {
        "names": [
            {"name": n, "label": time_balance_module.label(n), "extra": n in extra, "time_balance": n == active}
            for n in names
        ],
        "chosen": chosen if chosen in names else "",
        "automatic": time_balance_module.label(automatic) if automatic else "",
    }


@app.route("/leave")
def leave():
    state = leave_view(storage.read_leave_balance(), storage.all_leave(), today(), storage.all_summaries(), storage.read_leave_days())
    return render_template(
        "leave.html",
        state=state,
        updated=_ago(storage.meta_get("leave_balance_fetched")),
    )


icloud_admin.setup(_SYNC, now)
app.register_blueprint(icloud_admin.bp)
app.register_blueprint(calendar_admin.bp)


@app.route("/settings", methods=["GET"])
def settings():
    context = _settings_context()
    context.update(icloud_admin.context({}))
    context.update(calendar_admin.context())
    return render_template("settings.html", **context)


def _settings_context():
    name, _password, source = storage.credentials()
    return {
        "source": source,
        "username": name if source == "app" else "",
        "addon_name": name if source == "addon" else "",
        "last_sync": _ago(storage.meta_get("last_success")),
        "last_attempt": _ago(storage.meta_get("last_attempt")),
        "last_error": storage.meta_get("last_error") or "",
        "store": storage.meta_get("store") or "",
        "job_title": storage.meta_get("job_title") or "",
        "sync_hours": storage.sync_hours(),
        "window_months": storage.window()[0],
        "window_weeks": storage.window()[1],
        "window_max_months": storage.MAX_MONTHS_BACK,
        "window_max_weeks": storage.MAX_WEEKS_AHEAD,
        "window_text": _window_text(),
        "sync_is_default": _sync_is_default(),
        "login_form": STANDALONE or source == "app",
        "balance_choice": _balance_choice(),
        "alarm": _alarm_context(),
        "hour_codes": storage.read_hour_codes(),
        "mark_hour_codes": storage.mark_hour_codes(),
        "title_template": storage.icloud_title() or "",
        "title_default": "{eindtijd} - {filiaal}",
        "title_fields": event_title.FIELDS,
        "title_example": _title_example(),
    }


def _window_text() -> str:
    first_day, last_day = storage.sync_range(today())
    return f"Nu van {_date_text(first_day)} tot {_date_text(last_day)}."


def _date_text(day: date) -> str:
    return f"{day.day} {month_name(day.year, day.month).split()[0].lower()} {day.year}"


def _sync_is_default() -> bool:
    return all(storage.meta_get(s) in (None, "") for s in ("sync_hours", "window_months_back", "window_weeks_ahead"))


def _title_example() -> tuple[str, bool, dict]:
    """The title of the next shift, whether that is a real shift, and its fields (for
    the live preview).
    """
    day = today()
    shifts = storage.visible_shifts(storage.shifts_between(day, day + timedelta(days=90)))
    real = bool(shifts)
    shift = shifts[0] if shifts else {
        "date": day, "start_minutes": 540, "end_minutes": 1050, "store": "Sittard",
        "department": "Verkoop", "break_minutes": 30, "total_minutes": 450, "hour_code_id": None,
    }
    codes = {c["id"]: (c["code"], c["name"]) for c in storage.read_hour_codes()}
    values = event_title.values(shift, codes)
    template = storage.icloud_title()
    if not template:
        return shift_title(int(shift["end_minutes"]), shift.get("store") or ""), real, values
    return event_title.make_title(template, shift, codes), real, values


@app.route("/settings/credentials", methods=["POST"])
def save_credentials():
    _name, _password, source = storage.credentials()
    if source == "addon":
        flash("De inloggegevens staan in de add-onconfiguratie. Wijzig ze daar.", "error")
        return redirect(url_for("settings"))
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password")
    if not username:
        flash("Vul een gebruikersnaam in.", "error")
        return redirect(url_for("settings"))
    # Empty field: keep the existing password. Otherwise the name cannot be changed
    # without typing the password again.
    if password == "":
        password = None
        if not storage.read_secret().get("password"):
            flash("Vul ook het wachtwoord in. De app bewaart het lokaal, versleuteld is het niet.", "error")
            return redirect(url_for("settings"))
    storage.write_secret(username, password)
    # A new password must not continue with the old token.
    storage.meta_set("access_token", None)
    storage.meta_set("token_valid_until", None)
    flash("Inloggegevens opgeslagen. Tik op Vernieuwen om ze te proberen.", "success")
    return redirect(url_for("settings"))


@app.route("/settings/alarms", methods=["POST"])
def save_alarms():
    otherwise = request.form.getlist("branch_other")
    branches = [
        (otherwise[n] if n < len(otherwise) and otherwise[n].strip() else choice)
        for n, choice in enumerate(request.form.getlist("branch"))
    ]
    rules, error = alarm_module.rules_from_form(
        branches, [request.form.getlist(f"hour_code_{n}") for n in range(len(branches))],
        request.form.getlist("begin"), request.form.getlist("alarm"),
        request.form.getlist("removed"),
    )
    if error:
        flash(error, "error")
        return redirect(url_for("settings"))
    storage.write_alarm_rules(rules)
    flash("Wekkerregels opgeslagen. Tik op Nu synchroniseren om ze meteen in je agenda te zetten.", "success")
    return redirect(url_for("settings"))


def _alarm_context() -> dict:
    """The rules, and for every rule the hour codes to choose from."""
    codes = [c for c in storage.read_hour_codes() if c["show"]]
    known = {c["code"] for c in codes}
    rows = []
    for rule in storage.read_alarm_rules() + [None]:
        chosen = set(rule["hour_codes"]) if rule else set()
        choices = [{"code": c["code"], "name": c["name"], "enabled": c["code"] in chosen} for c in codes]
        # A code that no longer belongs to the visible shifts stays, so that it does not
        # disappear silently.
        choices += [{"code": code, "name": "niet meer zichtbaar", "enabled": True} for code in sorted(chosen - known)]
        rows.append({
            "branch": rule["branch"] if rule else "",
            "begin": alarm_module.minutes_to_clock(rule["begin"]) if rule else "",
            "alarm": alarm_module.minutes_to_clock(rule["alarm"]) if rule else "",
            "choices": choices,
            "new": rule is None,
        })
    branches = storage.branches_in_schedule()
    known = {f["value"].casefold() for f in branches}
    for row in rows:
        # A branch from an existing rule that is not (or no longer) in the schedule can
        # still be chosen.
        row["branches"] = branches + (
            [{"value": row["branch"], "text": row["branch"]}]
            if row["branch"] and row["branch"].casefold() not in known else []
        )
    return {"rows": rows}


@app.route("/settings/schedule", methods=["POST"])
def save_schedule_settings():
    storage.meta_set("mark_hour_codes", "1" if request.form.get("mark") else "0")
    flash("Opgeslagen.", "success")
    return redirect(url_for("settings"))


@app.route("/settings/sync", methods=["POST"])
def save_sync_settings():
    if request.form.get("reset"):
        storage.clear_sync()
        flash("Het interval en het venster staan weer op de standaard.", "success")
        return redirect(url_for("settings"))
    try:
        hours = int(request.form.get("hours") or "")
        months = int(request.form.get("months") or "")
        weeks = int(request.form.get("weeks") or "")
    except ValueError:
        flash("Vul bij alle drie de velden een geheel getal in.", "error")
        return redirect(url_for("settings"))
    if not 1 <= hours <= 168:
        flash("Kies een interval tussen 1 en 168 uur.", "error")
    elif not 0 <= months <= storage.MAX_MONTHS_BACK:
        flash(f"Kies tussen 0 en {storage.MAX_MONTHS_BACK} maanden terug.", "error")
    elif not 1 <= weeks <= storage.MAX_WEEKS_AHEAD:
        flash(f"Kies tussen 1 en {storage.MAX_WEEKS_AHEAD} weken vooruit.", "error")
    else:
        storage.set_sync(hours, months, weeks)
        flash("Opgeslagen. Een groter venster wordt bij de volgende synchronisatie opgehaald. Tik op Nu synchroniseren om het meteen te doen.", "success")
    return redirect(url_for("settings"))


@app.route("/settings/hour_codes", methods=["POST"])
def save_hour_codes():
    all_ = [int(x) for x in request.form.getlist("all") if x.isdigit()]
    enabled = {int(x) for x in request.form.getlist("show") if x.isdigit()}
    storage.set_hour_code_choices({i: i in enabled for i in all_})
    flash("Uurcodes opgeslagen.", "success")
    return redirect(url_for("settings"))


@app.route("/settings/hour_codes/reset", methods=["POST"])
def reset_hour_codes():
    storage.clear_hour_code_choices()
    flash("Uurcodes staan weer op de standaard van MyManus.", "success")
    return redirect(url_for("settings"))


@app.route("/sync", methods=["POST"])
def refresh():
    outcome, message = run_sync()
    if outcome == "running":
        flash("Er loopt al een synchronisatie.", "error")
    elif outcome == "error":
        flash(message, "error")
    else:
        flash(message, "success")
    return redirect(_back(url_for("schedule")))


@app.route("/settings/diagnostics", methods=["POST"])
def export_diagnostics():
    """Download what MyManus returns, without ids and names."""
    if not _SYNC.acquire(blocking=False):
        flash("Er loopt al een synchronisatie. Probeer het zo opnieuw.", "error")
        return redirect(url_for("settings"))
    try:
        text = diagnostics.make_export(ManusClient(), storage, now().date())
    except ManusError as error:
        flash(str(error), "error")
        return redirect(url_for("settings"))
    except Exception:
        log.exception("Diagnostics export crashed")
        flash("De export is mislukt. Kijk in het add-onlog voor de technische melding.", "error")
        return redirect(url_for("settings"))
    finally:
        _SYNC.release()
    return Response(
        text,
        mimetype="text/plain; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="rooster-diagnose.txt"', "Cache-Control": "no-store"},
    )


def run_sync() -> tuple[str, str]:
    if not _SYNC.acquire(blocking=False):
        return "running", ""
    try:
        moment = now()
        storage.meta_set("last_attempt", moment.replace(microsecond=0).isoformat())
        report = synchronize(ManusClient(), storage, moment.date())
        if report["warnings"]:
            storage.meta_set("last_error", " ".join(report["warnings"]))
        else:
            storage.meta_set("last_error", "")
        storage.meta_set("last_success", moment.replace(microsecond=0).isoformat())
        text = (
            f"Rooster bijgewerkt: {report['weeks']} weken opgehaald, "
            f"{report['periods']} periodeoverzicht bewaard."
        )
        if report["warnings"]:
            text += " " + report["warnings"][0]
        text += _icloud_after_sync(moment.date())
        text += _ha_after_sync(moment.date())
        log.info("Sync done, %s weeks", report["weeks"])
        return "success", text
    except ManusError as error:
        storage.meta_set("last_error", str(error))
        log.info("Sync failed: %s", error)
        return "error", str(error)
    except Exception:
        log.exception("Sync crashed")
        storage.meta_set("last_error", "Synchroniseren is mislukt.")
        return "error", "Synchroniseren is mislukt. Kijk in het add-onlog voor de technische melding."
    finally:
        _SYNC.release()


def _icloud_after_sync(today: date) -> str:
    """After a successful MyManus sync. An error here leaves the schedule in place."""
    try:
        report = mirror_to_icloud(storage, today)
    except Exception:
        log.exception("iCloud calendar crashed")
        storage.set_icloud_status(error="De agenda bij Apple is niet bijgewerkt.")
        return " De agenda bij Apple is niet bijgewerkt."
    if not report.get("completed"):
        error = report.get("error") or ""
        return f" {error}" if error else ""
    text = " " + report_text(report) + "."
    if report.get("error"):
        text += " " + report["error"]
    return text


def _ha_after_sync(today: date) -> str:
    """After a successful MyManus sync. An error here leaves the schedule in place."""
    try:
        report = mirror_to_ha(storage, today)
    except Exception:
        log.exception("Home Assistant calendar crashed")
        storage.set_ha_status(error="De Home Assistant-agenda is niet bijgewerkt.")
        return " De Home Assistant-agenda is niet bijgewerkt."
    if not report.get("completed"):
        error = report.get("error") or ""
        return f" {error}" if error else ""
    text = " " + ha_report_text(report) + "."
    if report.get("error"):
        text += " " + report["error"]
    return text


def _sync_due() -> bool:
    _name, _password, source = storage.credentials()
    if source == "none":
        return False
    latest = storage.meta_get("last_attempt")
    if not latest:
        return True
    try:
        then = datetime.fromisoformat(latest)
    except ValueError:
        return True
    if then.tzinfo is None:
        then = then.replace(tzinfo=AMSTERDAM)
    return now() - then >= timedelta(hours=storage.sync_hours())


def _ha_first_fill() -> None:
    """After the update to 1.12.0 the Home Assistant calendar is enabled but not filled
    yet.

    We do not wait for the next MyManus sync (up to sync_hours later): the schedule is
    already in the database. A failed attempt is retried with the regular sync.
    """
    conf = storage.read_ha()
    if not conf["enabled"] or not ha_available() or storage.meta_get("ha_last") or storage.meta_get("ha_error"):
        return
    if not _SYNC.acquire(blocking=False):
        return
    try:
        log.info("Filling the Home Assistant calendar for the first time")
        _ha_after_sync(now().date())
    finally:
        _SYNC.release()


def background_loop() -> None:
    # Not right at the start: Home Assistant is still busy then, and a failed first
    # attempt must not turn into a storm of restarts.
    time.sleep(20)
    try:
        _ha_first_fill()
    except Exception:
        log.exception("First fill of the Home Assistant calendar was skipped")
    while True:
        try:
            if _sync_due():
                run_sync()
        except Exception:
            log.exception("Background sync was skipped")
        time.sleep(60)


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
        threading.Thread(target=background_loop, name="sync", daemon=True).start()
    from waitress import serve

    log.info("Rooster listens on port %s", port)
    serve(app, host="0.0.0.0", port=port, threads=4)
