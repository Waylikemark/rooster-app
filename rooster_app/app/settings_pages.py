"""Settings: the overview, and a page of its own for every subject.

The calendars have their own modules: icloud_admin.py and calendar_admin.py.
"""
from __future__ import annotations

import json
import logging
from datetime import timedelta

from flask import Blueprint, Response, flash, redirect, render_template, request, url_for

import access as access_module
import alarm
import calendar_admin
import clock
import diagnostics
import formats
import ha_calendar
import icloud_admin
import schedule_page
import storage
import sync_job
import tasks
import time_balance
from dates import minutes_to_clock
from i18n import t, tn
from manus import ManusClient, ManusError, company_from
from responses import refused, saved

log = logging.getLogger("rooster")
bp = Blueprint("settings", __name__)


# --- Overview ------------------------------------------------------------------

@bp.route("/settings")
def overview():
    now = clock.now()
    latest = formats.parse(storage.meta_get("last_success"), now)
    attempt = formats.parse(storage.meta_get("last_attempt"), now)
    source = storage.credentials()[2]
    following = None
    if attempt and source != "none":
        following = max(now, attempt + timedelta(hours=storage.sync_hours()))
    return render_template(
        "settings.html",
        latest=latest.isoformat() if latest else None,
        following=following.isoformat() if following else None,
        last_error=storage.meta_get("last_error") or "",
        calendars=_calendar_rows(),
        schedule=_schedule_rows(),
        username=storage.read_secret().get("username") or "",
        others=_others_text() if ha_calendar.available() and access_module.is_admin() else "",
    )


def _others_text() -> str:
    level = access_module.level()
    text = t(f"access.{level}")
    return f"{text}, {t('access.with_colleagues')}" if level != "none" and access_module.colleagues_shared() else text


def _row(endpoint: str, icon: str, title: str, value: str, error: str = "") -> dict:
    return {"url": url_for(endpoint), "icon": icon, "title": title, "value": error or value, "error": bool(error)}


def _calendar_rows() -> list[dict]:
    state = icloud_admin.connection_state()
    value = {
        "out": t("settings.not_set"),
        "setup": t("settings.setup_calendar"),
        "active": t("settings.calendar", name=storage.read_icloud()["calendar_name"]),
    }[state]
    error = storage.read_icloud_status()["error"] if state == "active" else ""
    rows = [_row("icloud.page", "apple-icloud", "iCloud", value, error)]
    if ha_calendar.available():
        conf = storage.read_ha()
        name = conf["calendar_name"] or conf["name"] or storage.ha_default_name()
        value = t("settings.calendar", name=name) if conf["enabled"] else t("settings.off")
        error = storage.read_ha_status()["error"] if conf["enabled"] else ""
        rows.append(_row("calendars.ha", "home-variant", t("ha.title"), value, error))
    leave = t("settings.with_leave" if storage.leave_to_calendar() else "settings.without_leave")
    title = t("settings.events_value", title=calendar_admin.example_title())
    rows.append(_row("calendars.events", "format-title", t("settings.events"), f"{title}, {leave}"))
    rules = len(storage.read_alarm_rules())
    rows.append(_row("settings.alarms", "alarm", t("settings.alarms"),
                     tn("settings.rules", rules) if rules else t("settings.no_rules")))
    return rows


def _schedule_rows() -> list[dict]:
    months, weeks = storage.window()
    fetched = ", ".join([tn("fetch.every", storage.sync_hours()), _months_text(months).lower(),
                         tn("fetch.ahead", weeks)])
    codes = sum(1 for code in storage.read_hour_codes() if code["used"] and code["show"])
    marked = "settings.hour_codes_marked" if storage.mark_hour_codes() else "settings.hour_codes_value"
    return [
        _row("settings.fetch", "update", t("settings.fetch"), fetched),
        _row("settings.hour_codes", "tag-multiple", t("settings.hour_codes"), t(marked, count=codes)),
        *_function_row(),
        _row("settings.balances", "scale-balance", t("settings.balances"), _balance_text()),
        _row("settings.export", "download", t("settings.export"), t("settings.export_value")),
    ]


# --- Alarms ------------------------------------------------------------------------

@bp.route("/settings/alarms")
def alarms():
    own = (storage.meta_get("store") or "").strip().casefold()
    codes = [{"code": c["code"], "name": c["name"]} for c in storage.read_hour_codes() if c["show"] and c["used"]]
    branches = storage.branches_in_schedule()
    names = {item["value"].casefold() for item in branches}
    rules = [
        {
            **rule,
            "index": index,
            "own": rule["branch"].casefold() == own,
            "begin": minutes_to_clock(rule["begin"]),
            "alarm": minutes_to_clock(rule["alarm"]),
            "listed": rule["branch"].casefold() in names,
            # A code that is no longer in the schedule stays, so that it does not
            # disappear silently.
            "codes": codes + [
                {"code": code, "name": ""} for code in rule["hour_codes"] if code not in {c["code"] for c in codes}
            ],
        }
        for index, rule in enumerate(storage.read_alarm_rules())
    ]
    new = {"index": "", "branch": "", "begin": "", "alarm": "", "hour_codes": [], "listed": True, "codes": codes}
    return render_template("settings_alarms.html", rules=rules, new=new, branches=branches)


@bp.route("/settings/alarms", methods=["POST"])
def save_alarm():
    page = url_for("settings.alarms")
    rules = storage.read_alarm_rules()
    index = _index(rules)
    branch = request.form.get("branch") or ""
    if branch == "other":
        branch = request.form.get("branch_other") or ""
    others = [rule for number, rule in enumerate(rules) if number != index]
    rule, error = alarm.rule_from_form(
        branch, request.form.getlist("hour_code"), request.form.get("begin"), request.form.get("alarm"), others)
    if error:
        return refused(page, error)
    if index is None:
        rules.append(rule)
    else:
        rules[index] = rule
    storage.write_alarm_rules(rules)
    return calendar_admin.after_change(page)


@bp.route("/settings/alarms/delete", methods=["POST"])
def delete_alarm():
    page = url_for("settings.alarms")
    rules = storage.read_alarm_rules()
    index = _index(rules)
    if index is None:
        return saved(page)
    del rules[index]
    storage.write_alarm_rules(rules)
    return calendar_admin.after_change(page, t("alarms.deleted"))


def _index(rules: list[dict]) -> int | None:
    text = request.form.get("index") or ""
    return int(text) if text.isdigit() and int(text) < len(rules) else None


# --- Fetching --------------------------------------------------------------------

INTERVALS = (1, 2, 3, 4, 6, 8, 12, 24)


def _months_text(count: int) -> str:
    return tn("fetch.back", count) if count else t("fetch.back_none")


@bp.route("/settings/fetch")
def fetch():
    hours = storage.sync_hours()
    months, weeks = storage.window()
    return render_template(
        "settings_fetch.html",
        hours=[(n, tn("fetch.every", n)) for n in sorted({*INTERVALS, hours})], hour=hours,
        months=[(n, _months_text(n)) for n in range(storage.MAX_MONTHS_BACK + 1)], month=months,
        weeks=[(n, tn("fetch.ahead", n)) for n in range(1, storage.MAX_WEEKS_AHEAD + 1)], week=weeks,
        range_text=schedule_page.range_text(clock.today()),
        is_default=(hours, months, weeks) == (
            storage.DEFAULT_SYNC_HOURS, storage.DEFAULT_MONTHS_BACK, storage.DEFAULT_WEEKS_AHEAD),
    )


@bp.route("/settings/fetch", methods=["POST"])
def save_fetch():
    page = url_for("settings.fetch")
    before = storage.window()
    if request.form.get("reset"):
        storage.clear_sync()
    else:
        try:
            hours, months, weeks = (int(request.form.get(name) or "") for name in ("hours", "months", "weeks"))
        except ValueError:
            return refused(page, t("fetch.error"))
        if not (1 <= hours <= 168 and 0 <= months <= storage.MAX_MONTHS_BACK and 1 <= weeks <= storage.MAX_WEEKS_AHEAD):
            return refused(page, t("fetch.error"))
        storage.set_sync(hours, months, weeks)
    if storage.window() == before or storage.credentials()[2] == "none":
        return saved(page, t("saved"))
    # Another period: fetch it now, not only at the next regular sync.
    sync_job.start(queue=True)
    return saved(page, task=True)


# --- Hour codes -------------------------------------------------------------------

@bp.route("/settings/hour_codes")
def hour_codes():
    codes = storage.read_hour_codes()
    return render_template(
        "settings_hour_codes.html",
        used=[c for c in codes if c["used"]],
        unused=[c for c in codes if not c["used"]],
        mark=storage.mark_hour_codes(),
        is_default=all(c["show"] == c["default"] for c in codes),
    )


@bp.route("/settings/hour_codes", methods=["POST"])
def save_hour_codes():
    page = url_for("settings.hour_codes")
    if request.form.get("reset"):
        storage.clear_hour_code_choices()
        return calendar_admin.after_change(page)
    every = [int(x) for x in request.form.getlist("all") if x.isdigit()]
    enabled = {int(x) for x in request.form.getlist("show") if x.isdigit()}
    storage.set_hour_code_choices({code: code in enabled for code in every})
    return calendar_admin.after_change(page)


@bp.route("/settings/hour_codes/mark", methods=["POST"])
def save_mark():
    storage.meta_set("mark_hour_codes", "1" if request.form.get("mark") else "0")
    return saved(url_for("settings.hour_codes"), t("saved"))


# --- Functions of colleagues ----------------------------------------------------------

def _function_row() -> list[dict]:
    codes = storage.function_codes()
    if not codes or not access_module.sees_colleagues():
        return []
    named = sum(1 for code in codes if code in storage.function_names())
    value = t("settings.functions_value", count=named, total=len(codes))
    return [_row("settings.functions", "badge-account", t("settings.functions"), value)]


@bp.route("/settings/functions")
def functions():
    names = storage.function_names()
    return render_template(
        "settings_functions.html", functions=[(code, names.get(code, "")) for code in storage.function_codes()])


@bp.route("/settings/functions", methods=["POST"])
def save_functions():
    # A code that is not on the page (any more) keeps its name.
    names = storage.function_names()
    for code, name in zip(request.form.getlist("code"), request.form.getlist("name")):
        name = " ".join(name.split())[:60]
        if name and code:
            names[code] = name
        else:
            names.pop(code, None)
    storage.set_function_names(names)
    return saved(url_for("settings.functions"), t("saved"))


# --- Balances ---------------------------------------------------------------------

def extra_balances() -> list[str]:
    try:
        listing = json.loads(storage.meta_get("extra_balances") or "[]")
    except ValueError:
        return []
    return [name for name in listing if isinstance(name, str)]


def _balance_text() -> str:
    names = time_balance.balance_names(storage.all_summaries())
    if not names:
        return t("settings.balances_none")
    chosen = storage.meta_get("time_balance_name") or ""
    active = time_balance.choose_time_balance(names, chosen)
    if active is None:
        return t("balance.none")
    name = time_balance.label(active)
    return name if chosen == active else t("settings.balances_auto", name=name)


@bp.route("/settings/balances")
def balances():
    names = time_balance.balance_names(storage.all_summaries())
    chosen = storage.meta_get("time_balance_name") or ""
    automatic = time_balance.choose_time_balance(names)
    extra = set(extra_balances())
    return render_template(
        "settings_balances.html",
        names=[{"name": name, "label": time_balance.label(name), "extra": name in extra} for name in names],
        options=[
            ("", t("balances.auto", name=time_balance.label(automatic)) if automatic else t("balances.auto_none")),
            *((name, time_balance.label(name)) for name in names),
        ],
        chosen=chosen if chosen in names else "",
    )


@bp.route("/settings/balances", methods=["POST"])
def save_balances():
    names = time_balance.balance_names(storage.all_summaries())
    chosen = request.form.get("time_balance") or ""
    storage.meta_set("time_balance_name", chosen if chosen in names else None)
    extra = [name for name in request.form.getlist("extra") if name in names and name != chosen]
    storage.meta_set("extra_balances", json.dumps(extra, ensure_ascii=False) if extra else None)
    return saved(url_for("settings.balances"), t("saved"))


# --- Export --------------------------------------------------------------------------

@bp.route("/settings/export")
def export():
    return render_template("settings_export.html")


@bp.route("/settings/export", methods=["POST"])
def download_export():
    """Download what MyManus returns, without ids and names."""
    page = url_for("settings.export")
    if not tasks.lock.acquire(blocking=False):
        flash(t("task.busy"), "error")
        return redirect(page)
    try:
        text = diagnostics.make_export(ManusClient(), storage, clock.today())
    except ManusError as error:
        flash(str(error), "error")
        return redirect(page)
    except Exception:
        log.exception("Diagnostics export crashed")
        flash(t("export.error.crashed"), "error")
        return redirect(page)
    finally:
        tasks.lock.release()
    return Response(
        text,
        mimetype="text/plain; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="rooster-export.txt"', "Cache-Control": "no-store"},
    )


# --- MyManus login ----------------------------------------------------------------------

@bp.route("/settings/account")
def account():
    return render_template("settings_account.html", account=storage.read_secret())


@bp.route("/settings/account", methods=["POST"])
def save_account():
    page = url_for("settings.account")
    company = company_from(request.form.get("company") or "")
    username = (request.form.get("username") or "").strip()
    # Empty means: keep the password. Otherwise the name cannot be changed without
    # typing the password again.
    password = request.form.get("password") or storage.read_secret().get("password")
    if not company:
        return refused(page, t("account.error.company"))
    if not username:
        return refused(page, t("account.error.username"))
    if not password:
        return refused(page, t("account.error.password"))
    # Try it before saving: a typing error shows up here and not at the next sync, and a
    # login that works is never replaced by one that does not.
    try:
        ManusClient(company=company).login(username, password)
    except ManusError as error:
        refused_by_manus = error.status is not None and error.status < 500
        return refused(page, t("account.error.refused") if refused_by_manus else str(error))
    storage.write_secret(username, password, company)
    # A new login must not continue with the old token.
    storage.meta_set("access_token", None)
    storage.meta_set("token_valid_until", None)
    sync_job.start(queue=True)
    return saved(page, task=True)


# --- Other users of Home Assistant ----------------------------------------------------

@bp.route("/settings/access")
def access():
    return render_template(
        "settings_access.html", levels=access_module.LEVELS, chosen=access_module.level(),
        colleagues=access_module.colleagues_shared())


@bp.route("/settings/access", methods=["POST"])
def save_access():
    page = url_for("settings.access")
    level = request.form.get("level")
    if level not in access_module.LEVELS:
        return refused(page, t("access.error"))
    storage.meta_set("access", level)
    return saved(page, t("saved"))


@bp.route("/settings/access/colleagues", methods=["POST"])
def save_access_colleagues():
    storage.meta_set("access_colleagues", "1" if request.form.get("colleagues") else None)
    return saved(url_for("settings.access"), t("saved"))
