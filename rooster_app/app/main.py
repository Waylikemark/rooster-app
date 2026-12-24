"""Rooster: MyManus in de zijbalk van Home Assistant.

De pagina's praten met de lokale database. MyManus wordt aangeroepen vanuit
de achtergrondsync en vanaf de knop Vernieuwen, niet bij elke paginaweergave.
De iCloud-agenda alleen als je daar zelf op Instellingen om vraagt, en na
elke geslaagde sync als dat aan staat.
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

import agenda_titel
import agenda_beheer
import diagnose
import icloud_beheer
import opslag
import rooster_pagina
from agenda import titel_dienst
from datums import maandnaam, WEEKDAGEN
from ha_agenda import beschikbaar as ha_beschikbaar, spiegel_naar_ha, tekst_van_verslag as ha_tekst_van_verslag
from icloud import spiegel_naar_icloud, tekst_van_verslag
from manus import ManusClient, ManusFout
from synchronisatie import synchroniseer
from plusmin import weergave as plusmin_weergave
import plusmin as plusmin_module
import wekker as wekker_module
from verlof import weergave as verlof_weergave

VERSIE = "1.18.2"
AMSTERDAM = ZoneInfo("Europe/Amsterdam")
log = logging.getLogger("rooster")

# Alleen de ingress-proxy van de Supervisor, niet het hele docker-netwerk
# 172.30.32.0/23. Een ander adres in dat netwerk is geen bewijs dat het
# verzoek uit de zijbalk komt. Tests en de smoke-test zetten INGRESS_NETWERK
# op hun eigen bron; in Home Assistant blijft deze standaard staan.
STANDAARD_INGRESS = "172.30.32.2"


def netwerken_uit(tekst: str) -> list:
    uit = []
    for stuk in tekst.split(","):
        stuk = stuk.strip()
        if not stuk:
            continue
        try:
            uit.append(ipaddress.ip_network(stuk))
        except ValueError:
            log.warning("INGRESS_NETWERK slaat '%s' over", stuk)
    return uit


def schakelaar(naam: str) -> bool:
    """Aan/uit uit de omgeving. Een onbekende waarde stopt de app: een
    tikfout mag de inlog niet stil uitzetten."""
    waarde = os.environ.get(naam, "").strip().lower()
    if waarde in {"1", "ja", "true", "yes", "on", "aan"}:
        return True
    if waarde in {"", "0", "nee", "false", "no", "off", "uit"}:
        return False
    raise SystemExit(f"{naam}={os.environ.get(naam)!r} begrijp ik niet. Gebruik 1 (aan) of 0 (uit).")


# Losse container (docker compose) in plaats van de add-on. Dan is er geen
# zijbalk die al om een login vroeg, en vraagt de app zelf een wachtwoord.
ZELFSTANDIG = schakelaar("ZELFSTANDIG")

INGRESS_NETWERKEN = netwerken_uit(os.environ.get("INGRESS_NETWERK", STANDAARD_INGRESS))
if not INGRESS_NETWERKEN:
    INGRESS_NETWERKEN = netwerken_uit(STANDAARD_INGRESS)
# Docker deelt zijn eigen netwerken uit in 172.16.0.0/12, en daar kan
# 172.30.32.2 zomaar tussen zitten. Zonder Home Assistant is een
# ingress-header dus nooit echt; dan zou hij langs het wachtwoord gaan.
if ZELFSTANDIG:
    INGRESS_NETWERKEN = []


def afzender_mag(afzender: str, netwerken=None) -> bool:
    gekozen = INGRESS_NETWERKEN if netwerken is None else netwerken
    try:
        ip = ipaddress.ip_address(afzender)
    except ValueError:
        return False
    return any(ip in netwerk for netwerk in gekozen)

_SYNC = threading.Lock()


def _secret_key() -> str:
    vast = os.environ.get("SECRET_KEY")
    if vast:
        return vast
    pad = os.path.join(opslag.DATA_DIR, "secret_key")
    if os.path.exists(pad):
        with open(pad, encoding="utf-8") as bestand:
            sleutel = bestand.read().strip()
        if sleutel:
            return sleutel
    sleutel = secrets.token_hex(32)
    opslag.schrijf_bestand_0600(pad, sleutel)
    return sleutel


class IngressMiddleware:
    """Ingress zet de app onder een pad dat per installatie verschilt.

    Zonder SCRIPT_NAME wijzen de links naar de wortel van Home Assistant
    in plaats van naar deze add-on.
    """

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        pad = environ.get("HTTP_X_INGRESS_PATH")
        # Zonder Home Assistant zou een meegestuurde header alle links naar
        # een verzonnen pad laten wijzen.
        if pad and not ZELFSTANDIG:
            environ["SCRIPT_NAME"] = pad.rstrip("/")
        return self.wsgi_app(environ, start_response)


app = Flask(__name__)
app.secret_key = _secret_key()
app.wsgi_app = IngressMiddleware(app.wsgi_app)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# De facturen-app draait op dezelfde Pi, alleen een andere poort. Een browser
# scheidt cookies niet per poort; met de standaardnaam "session" logden de
# twee apps elkaar uit.
app.config["SESSION_COOKIE_NAME"] = "rooster_app_session"
app.config["SESSION_COOKIE_SECURE"] = schakelaar("SESSION_COOKIE_SECURE")
app.config["TEMPLATES_AUTO_RELOAD"] = os.environ.get("TEMPLATES_AUTO_RELOAD") == "1"

opslag.init_db()


def nu() -> datetime:
    return datetime.now(AMSTERDAM)


def vandaag() -> date:
    return nu().date()


def csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def _uren(waarde, teken: bool = False) -> str:
    """Uren (als decimaal getal) als uu:mm, zoals MyManus ze toont."""
    if waarde is None:
        return "—"
    minuten = int((Decimal(str(waarde)) * 60).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    tekst = f"{abs(minuten) // 60}:{abs(minuten) % 60:02d}"
    if minuten < 0:
        return "−" + tekst
    if teken and minuten > 0:
        return "+" + tekst
    return tekst


def _uu_mm(waarde) -> str:
    """Uren als uu:mm, zoals MyManus ze toont. Halve minuten vallen weg,
    net als daar: 9,375 uur is 9:22."""
    minuten = int(Decimal(str(waarde or 0)) * 60)
    return f"{minuten // 60}:{minuten % 60:02d}"


def _klok_minuten(minuten, teken: bool = False) -> str:
    """Minuten als uu:mm, zoals MyManus ze toont. Halve minuten vallen weg."""
    waarde = int(abs(Decimal(str(minuten or 0))))
    tekst = f"{waarde // 60}:{waarde % 60:02d}"
    if not teken or waarde == 0:
        return tekst
    return ("+" if Decimal(str(minuten)) > 0 else "−") + tekst


def _nummer(waarde) -> str:
    """Decimalen weghalen, maar de nullen van het hele getal laten staan.

    50 mag niet 5 worden: rstrip op de hele tekst eet ook de nul van 50 op.
    """
    tekst = format(Decimal(waarde), "f")
    if "." in tekst:
        heel, fractie = tekst.split(".", 1)
        fractie = fractie.rstrip("0")
        tekst = heel if not fractie else f"{heel}.{fractie}"
    return tekst.replace(".", ",")


def _geleden(iso: str | None) -> str:
    if not iso:
        return "nog niet"
    try:
        toen = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    if toen.tzinfo is None:
        toen = toen.replace(tzinfo=AMSTERDAM)
    minuten = int((nu() - toen).total_seconds() // 60)
    if minuten < 1:
        return "zojuist"
    if minuten < 60:
        return f"{minuten} min geleden" if minuten != 1 else "1 minuut geleden"
    uren = minuten // 60
    if uren < 48:
        return f"{uren} uur geleden" if uren != 1 else "1 uur geleden"
    dagen = uren // 24
    return f"{dagen} dagen geleden" if dagen != 1 else "1 dag geleden"


@app.context_processor
def sjabloon_basis():
    # Alleen tijdens een request. Bij het starten is er nog geen request.
    try:
        ingress = via_ingress()
    except RuntimeError:
        ingress = False
    return {"via_ingress": ingress}


app.jinja_env.globals["csrf_token"] = csrf_token
app.jinja_env.globals["versie"] = VERSIE
app.jinja_env.globals["zelfstandig"] = ZELFSTANDIG
app.jinja_env.globals["maandnaam"] = maandnaam
app.jinja_env.filters["geleden"] = lambda iso: _geleden(iso)
app.jinja_env.filters["uren"] = lambda waarde: _uren(waarde)
app.jinja_env.filters["uren_teken"] = lambda waarde: _uren(waarde, teken=True)
app.jinja_env.filters["nummer"] = _nummer
app.jinja_env.filters["uu_mm"] = _uu_mm
app.jinja_env.filters["klok"] = _klok_minuten
app.jinja_env.filters["klok_teken"] = lambda minuten: _klok_minuten(minuten, teken=True)
app.jinja_env.filters["kort"] = lambda dag: f"{WEEKDAGEN[dag.weekday()][:2]} {dag.day} {maandnaam(dag.year, dag.month).split()[0][:3]}"


def via_ingress() -> bool:
    if not request.environ.get("HTTP_X_INGRESS_PATH"):
        return False
    return afzender_mag(request.remote_addr or "")


def _csrf_ok() -> bool:
    verwacht = session.get("csrf_token") or ""
    gekregen = request.form.get("csrf_token") or ""
    if not verwacht or len(verwacht) != len(gekregen):
        return False
    return secrets.compare_digest(verwacht, gekregen)


def _terug(standaard: str) -> str:
    referer = request.referrer or ""
    if referer:
        stuk = urlsplit(referer)
        eigen = urlsplit(request.host_url)
        if stuk.netloc == eigen.netloc and stuk.path.startswith("/"):
            return stuk.path + (f"?{stuk.query}" if stuk.query else "")
    return standaard


TOEGANG_PATH = os.path.join(opslag.DATA_DIR, "toegang.json")
WACHTWOORD_MINIMUM = 8
MAX_POGINGEN = 5
WACHTTIJD = timedelta(minutes=15)
# Per afzender (pogingen, laatste keer). In het geheugen: na een herstart
# mag dit weg.
MISLUKT: dict[str, tuple[int, datetime]] = {}
OPEN_PAGINAS = {"inloggen", "static"}


def _wachtwoord_hash() -> str:
    try:
        with open(TOEGANG_PATH, encoding="utf-8") as bestand:
            return str(json.load(bestand).get("hash") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def _kenmerk(wachtwoord_hash: str) -> str:
    # Een sessie hoort bij één wachtwoord. Na een nieuw wachtwoord (of een
    # gewist toegang.json) is elk ander apparaat uitgelogd. De hash zelf
    # komt niet in de cookie: die is ondertekend, niet versleuteld.
    return hmac.new(str(app.secret_key).encode(), wachtwoord_hash.encode(), hashlib.sha256).hexdigest()[:32]


def ingelogd() -> bool:
    huidig = _wachtwoord_hash()
    return bool(huidig) and secrets.compare_digest(session.get("toegang") or "", _kenmerk(huidig))


def _wacht_nog() -> int:
    pogingen, laatst = MISLUKT.get(request.remote_addr or "", (0, None))
    if pogingen < MAX_POGINGEN or laatst is None:
        return 0
    over = laatst + WACHTTIJD - nu()
    if over <= timedelta(0):
        MISLUKT.pop(request.remote_addr or "", None)
        return 0
    return int(over.total_seconds() // 60) + 1


@app.before_request
def poortwachter():
    if ZELFSTANDIG:
        if request.endpoint in OPEN_PAGINAS or ingelogd():
            return None
        return redirect(url_for("inloggen"))
    # Alles hoort via de zijbalk, waar Home Assistant al om een login
    # heeft gevraagd. Zonder die proxy is het verzoek niet van de gebruiker.
    if via_ingress():
        return None
    abort(403)


@app.route("/inloggen", methods=["GET", "POST"])
def inloggen():
    if not ZELFSTANDIG:
        abort(404)
    eerste_keer = not _wachtwoord_hash()
    if request.method == "POST":
        wacht = _wacht_nog()
        wachtwoord = request.form.get("wachtwoord", "")
        if eerste_keer:
            if len(wachtwoord) < WACHTWOORD_MINIMUM:
                flash(f"Kies een wachtwoord van minstens {WACHTWOORD_MINIMUM} tekens.", "fout")
            elif wachtwoord != request.form.get("nogmaals", ""):
                flash("De twee wachtwoorden zijn niet hetzelfde.", "fout")
            else:
                opslag.schrijf_bestand_0600(TOEGANG_PATH, json.dumps({"hash": generate_password_hash(wachtwoord)}))
                session["toegang"] = _kenmerk(_wachtwoord_hash())
                session.permanent = True
                flash("Je wachtwoord staat. Vanaf nu log je hiermee in.", "gelukt")
                return redirect(url_for("rooster"))
        elif wacht:
            flash(f"Te veel mislukte pogingen. Probeer het over {wacht} minuten opnieuw.", "fout")
        elif check_password_hash(_wachtwoord_hash(), wachtwoord):
            MISLUKT.pop(request.remote_addr or "", None)
            session["toegang"] = _kenmerk(_wachtwoord_hash())
            # Zonder het vinkje ben je eruit zodra je de browser sluit.
            session.permanent = request.form.get("onthoud") == "ja"
            return redirect(url_for("rooster"))
        else:
            pogingen, _ = MISLUKT.get(request.remote_addr or "", (0, None))
            MISLUKT[request.remote_addr or ""] = (pogingen + 1, nu())
            flash("Dat wachtwoord klopt niet.", "fout")
        return redirect(url_for("inloggen"))
    return render_template("inloggen.html", eerste_keer=eerste_keer, minimum=WACHTWOORD_MINIMUM)


@app.route("/uitloggen", methods=["POST"])
def uitloggen():
    session.pop("toegang", None)
    flash("Je bent uitgelogd.", "gelukt")
    return redirect(url_for("inloggen"))


@app.before_request
def controleer_csrf():
    if request.method != "POST":
        return None
    if not _csrf_ok():
        abort(400, "Deze opdracht kwam niet van de app zelf.")
    return None


@app.errorhandler(403)
def geen_toegang(_fout):
    return render_template("geen_toegang.html"), 403


@app.route("/")
def rooster():
    try:
        context = rooster_pagina.bouw_context(
            request.args,
            vandaag(),
            nu(),
            _geleden(opslag.meta_get("laatste_gelukt")),
        )
    except rooster_pagina.OngeldigeAanvraag as fout:
        abort(400, str(fout))
    anker = context["anker"]
    context["venster_melding"] = _venster_melding(anker.year, anker.month)
    return render_template("rooster.html", **context)


def _venster_melding(jaar: int, maand: int) -> str:
    """Een maand helemaal buiten het opgehaalde venster: wat er staat is van eerder, of er is niets."""
    van, tot = opslag.bereik(vandaag())
    eerste = date(jaar, maand, 1)
    laatste = (date(jaar + (maand == 12), maand % 12 + 1, 1)) - timedelta(days=1)
    if laatste >= van and eerste <= tot:
        return ""
    return (
        f"Deze maand valt buiten wat de app ophaalt ({_datum_tekst(van)} t/m {_datum_tekst(tot)}). "
        "Je ziet alleen wat eerder is opgehaald, en wijzigingen in het rooster komen hier niet binnen. "
        "Het venster stel je in bij Instellingen, onder Synchroniseren."
    )


@app.route("/maand")
@app.route("/periode")
def maand_oud():
    # De tabbladen Maand en Periode bestaan niet meer: uren en plus/min staan onder Plus/min.
    return redirect(url_for("rooster"), code=301)


@app.route("/plusmin")
def plusmin():
    stand = plusmin_weergave(
        opslag.alle_samenvattingen(),
        vandaag(),
        opslag.meta_get("plusmin_saldo") or "",
        _extra_saldi(),
    )
    return render_template("saldo.html", p=stand)


@app.route("/saldo")
def saldo_oud():
    return redirect(url_for("plusmin"), code=301)


def _extra_saldi() -> list[str]:
    try:
        lijst = json.loads(opslag.meta_get("extra_saldi") or "[]")
    except ValueError:
        return []
    return [naam for naam in lijst if isinstance(naam, str)]


@app.route("/instellingen/saldi", methods=["POST"])
def saldi_opslaan():
    namen = plusmin_module.saldo_namen(opslag.alle_samenvattingen())
    gekozen = request.form.get("plusmin") or ""
    opslag.meta_set("plusmin_saldo", gekozen if gekozen in namen else None)
    extra = [naam for naam in request.form.getlist("extra") if naam in namen and naam != gekozen]
    opslag.meta_set("extra_saldi", json.dumps(extra, ensure_ascii=False) if extra else None)
    flash("Saldi opgeslagen.", "gelukt")
    return redirect(url_for("instellingen"))


def _saldi_keuze() -> dict:
    samenvattingen = opslag.alle_samenvattingen()
    namen = plusmin_module.saldo_namen(samenvattingen)
    gekozen = opslag.meta_get("plusmin_saldo") or ""
    automatisch = plusmin_module.kies_plusmin(namen)
    actief = plusmin_module.kies_plusmin(namen, gekozen)
    extra = set(_extra_saldi())
    return {
        "namen": [
            {"naam": n, "label": plusmin_module.label(n), "extra": n in extra, "plusmin": n == actief}
            for n in namen
        ],
        "gekozen": gekozen if gekozen in namen else "",
        "automatisch": plusmin_module.label(automatisch) if automatisch else "",
    }


@app.route("/verlof")
def verlof():
    stand = verlof_weergave(opslag.lees_verlofsaldo(), opslag.alle_verlof(), vandaag(), opslag.alle_samenvattingen(), opslag.lees_verlofdagen())
    return render_template(
        "verlof.html",
        stand=stand,
        bijgewerkt=_geleden(opslag.meta_get("verlofsaldo_opgehaald")),
    )


icloud_beheer.instellen(_SYNC, nu)
app.register_blueprint(icloud_beheer.bp)
app.register_blueprint(agenda_beheer.bp)


@app.route("/instellingen", methods=["GET"])
def instellingen():
    context = _instellingen_context()
    context.update(icloud_beheer.context({}))
    context.update(agenda_beheer.context())
    return render_template("instellingen.html", **context)


def _instellingen_context():
    naam, _wachtwoord, bron = opslag.inloggegevens()
    return {
        "bron": bron,
        "gebruikersnaam": naam if bron == "app" else "",
        "addon_naam": naam if bron == "addon" else "",
        "laatste_sync": _geleden(opslag.meta_get("laatste_gelukt")),
        "laatste_poging": _geleden(opslag.meta_get("laatste_poging")),
        "laatste_fout": opslag.meta_get("laatste_fout") or "",
        "winkel": opslag.meta_get("winkel") or "",
        "functie": opslag.meta_get("functie") or "",
        "sync_uren": opslag.sync_uren(),
        "venster_maanden": opslag.venster()[0],
        "venster_weken": opslag.venster()[1],
        "venster_max_maanden": opslag.MAX_MAANDEN_TERUG,
        "venster_max_weken": opslag.MAX_WEKEN_VOORUIT,
        "venster_tekst": _venster_tekst(),
        "sync_standaard": _sync_is_standaard(),
        "inlogformulier": ZELFSTANDIG or bron == "app",
        "saldi_keuze": _saldi_keuze(),
        "wekker": _wekker_context(),
        "uurcodes": opslag.lees_uurcodes(),
        "uurcode_markeren": opslag.uurcode_markeren(),
        "titel_sjabloon": opslag.icloud_titel() or "",
        "titel_standaard": "{eindtijd} - {filiaal}",
        "titel_velden": agenda_titel.VELDEN,
        "titel_voorbeeld": _titel_voorbeeld(),
    }


def _venster_tekst() -> str:
    van, tot = opslag.bereik(vandaag())
    return f"Nu van {_datum_tekst(van)} tot {_datum_tekst(tot)}."


def _datum_tekst(dag: date) -> str:
    return f"{dag.day} {maandnaam(dag.year, dag.month).split()[0].lower()} {dag.year}"


def _sync_is_standaard() -> bool:
    return all(opslag.meta_get(s) in (None, "") for s in ("sync_uren", "venster_maanden_terug", "venster_weken_vooruit"))


def _titel_voorbeeld() -> tuple[str, bool, dict]:
    """De titel van je eerstvolgende dienst, of dat een echte dienst is, en de velden daarvan (voor de live weergave)."""
    dag = vandaag()
    diensten = opslag.zichtbare_diensten(opslag.diensten_tussen(dag, dag + timedelta(days=90)))
    echt = bool(diensten)
    dienst = diensten[0] if diensten else {
        "datum": dag, "start_minuten": 540, "eind_minuten": 1050, "winkel": "Sittard",
        "afdeling": "Verkoop", "pauze_minuten": 30, "totaal_minuten": 450, "uurcode_id": None,
    }
    codes = {c["id"]: (c["code"], c["naam"]) for c in opslag.lees_uurcodes()}
    waarden = agenda_titel.waarden(dienst, codes)
    sjabloon = opslag.icloud_titel()
    if not sjabloon:
        return titel_dienst(int(dienst["eind_minuten"]), dienst.get("winkel") or ""), echt, waarden
    return agenda_titel.maak_titel(sjabloon, dienst, codes), echt, waarden


@app.route("/instellingen/gegevens", methods=["POST"])
def gegevens_opslaan():
    _naam, _wachtwoord, bron = opslag.inloggegevens()
    if bron == "addon":
        flash("De inloggegevens staan in de add-onconfiguratie. Wijzig ze daar.", "fout")
        return redirect(url_for("instellingen"))
    gebruikersnaam = (request.form.get("gebruikersnaam") or "").strip()
    wachtwoord = request.form.get("wachtwoord")
    if not gebruikersnaam:
        flash("Vul een gebruikersnaam in.", "fout")
        return redirect(url_for("instellingen"))
    # Leeg veld: het bestaande wachtwoord laten staan. Anders kun je de
    # naam niet wijzigen zonder het wachtwoord opnieuw te typen.
    if wachtwoord == "":
        wachtwoord = None
        if not opslag.lees_geheim().get("wachtwoord"):
            flash("Vul ook het wachtwoord in. De app bewaart het lokaal, versleuteld is het niet.", "fout")
            return redirect(url_for("instellingen"))
    opslag.schrijf_geheim(gebruikersnaam, wachtwoord)
    # Een nieuw wachtwoord hoort niet verder te gaan met het oude token.
    opslag.meta_set("access_token", None)
    opslag.meta_set("token_geldig_tot", None)
    flash("Inloggegevens opgeslagen. Tik op Vernieuwen om ze te proberen.", "gelukt")
    return redirect(url_for("instellingen"))


@app.route("/instellingen/wekkers", methods=["POST"])
def wekkers_opslaan():
    anders = request.form.getlist("filiaal_anders")
    filialen = [
        (anders[n] if n < len(anders) and anders[n].strip() else keuze)
        for n, keuze in enumerate(request.form.getlist("filiaal"))
    ]
    regels, fout = wekker_module.regels_uit_formulier(
        filialen, [request.form.getlist(f"uurcode_{n}") for n in range(len(filialen))],
        request.form.getlist("begin"), request.form.getlist("wekker"),
        request.form.getlist("weg"),
    )
    if fout:
        flash(fout, "fout")
        return redirect(url_for("instellingen"))
    opslag.schrijf_wekkerregels(regels)
    flash("Wekkerregels opgeslagen. Tik op Nu synchroniseren om ze meteen in je agenda te zetten.", "gelukt")
    return redirect(url_for("instellingen"))


def _wekker_context() -> dict:
    """De regels en per regel de uurcodes om uit te kiezen."""
    codes = [c for c in opslag.lees_uurcodes() if c["tonen"]]
    bekend = {c["code"] for c in codes}
    rijen = []
    for regel in opslag.lees_wekkerregels() + [None]:
        gekozen = set(regel["uurcodes"]) if regel else set()
        keuzes = [{"code": c["code"], "naam": c["naam"], "aan": c["code"] in gekozen} for c in codes]
        # Een code die niet meer bij de zichtbare diensten hoort blijft staan, zodat hij niet stil verdwijnt.
        keuzes += [{"code": code, "naam": "niet meer zichtbaar", "aan": True} for code in sorted(gekozen - bekend)]
        rijen.append({
            "filiaal": regel["filiaal"] if regel else "",
            "begin": wekker_module.minuten_naar_klok(regel["begin"]) if regel else "",
            "wekker": wekker_module.minuten_naar_klok(regel["wekker"]) if regel else "",
            "keuzes": keuzes,
            "nieuw": regel is None,
        })
    filialen = opslag.filialen_in_rooster()
    bekend = {f["waarde"].casefold() for f in filialen}
    for rij in rijen:
        # Een filiaal uit een bestaande regel dat niet (meer) in je rooster staat blijft kiesbaar.
        rij["filialen"] = filialen + (
            [{"waarde": rij["filiaal"], "tekst": rij["filiaal"]}]
            if rij["filiaal"] and rij["filiaal"].casefold() not in bekend else []
        )
    return {"rijen": rijen}


@app.route("/instellingen/rooster", methods=["POST"])
def rooster_opslaan():
    opslag.meta_set("uurcode_markeren", "1" if request.form.get("markeren") else "0")
    flash("Opgeslagen.", "gelukt")
    return redirect(url_for("instellingen"))


@app.route("/instellingen/synchronisatie", methods=["POST"])
def synchronisatie_opslaan():
    if request.form.get("herstel"):
        opslag.wis_synchronisatie()
        flash("Het interval en het venster staan weer op de standaard.", "gelukt")
        return redirect(url_for("instellingen"))
    try:
        uren = int(request.form.get("uren") or "")
        maanden = int(request.form.get("maanden") or "")
        weken = int(request.form.get("weken") or "")
    except ValueError:
        flash("Vul bij alle drie de velden een geheel getal in.", "fout")
        return redirect(url_for("instellingen"))
    if not 1 <= uren <= 168:
        flash("Kies een interval tussen 1 en 168 uur.", "fout")
    elif not 0 <= maanden <= opslag.MAX_MAANDEN_TERUG:
        flash(f"Kies tussen 0 en {opslag.MAX_MAANDEN_TERUG} maanden terug.", "fout")
    elif not 1 <= weken <= opslag.MAX_WEKEN_VOORUIT:
        flash(f"Kies tussen 1 en {opslag.MAX_WEKEN_VOORUIT} weken vooruit.", "fout")
    else:
        opslag.zet_synchronisatie(uren, maanden, weken)
        flash("Opgeslagen. Een groter venster wordt bij de volgende synchronisatie opgehaald. Tik op Nu synchroniseren om het meteen te doen.", "gelukt")
    return redirect(url_for("instellingen"))


@app.route("/instellingen/uurcodes", methods=["POST"])
def uurcodes_opslaan():
    alle = [int(x) for x in request.form.getlist("alle") if x.isdigit()]
    aan = {int(x) for x in request.form.getlist("tonen") if x.isdigit()}
    opslag.zet_uurcode_keuzes({i: i in aan for i in alle})
    flash("Uurcodes opgeslagen.", "gelukt")
    return redirect(url_for("instellingen"))


@app.route("/instellingen/uurcodes/herstel", methods=["POST"])
def uurcodes_herstellen():
    opslag.wis_uurcode_keuzes()
    flash("Uurcodes staan weer op de standaard van MyManus.", "gelukt")
    return redirect(url_for("instellingen"))


@app.route("/vernieuwen", methods=["POST"])
def vernieuwen():
    uitkomst, bericht = voer_sync_uit()
    if uitkomst == "bezig":
        flash("Er loopt al een synchronisatie.", "fout")
    elif uitkomst == "fout":
        flash(bericht, "fout")
    else:
        flash(bericht, "gelukt")
    return redirect(_terug(url_for("rooster")))


@app.route("/instellingen/diagnose", methods=["POST"])
def diagnose_export():
    """Download met wat MyManus aanlevert, zonder id's en namen."""
    if not _SYNC.acquire(blocking=False):
        flash("Er loopt al een synchronisatie. Probeer het zo opnieuw.", "fout")
        return redirect(url_for("instellingen"))
    try:
        tekst = diagnose.maak_export(ManusClient(), opslag, nu().date())
    except ManusFout as fout:
        flash(str(fout), "fout")
        return redirect(url_for("instellingen"))
    except Exception:
        log.exception("Diagnose-export liep vast")
        flash("De export is mislukt. Kijk in het add-onlog voor de technische melding.", "fout")
        return redirect(url_for("instellingen"))
    finally:
        _SYNC.release()
    return Response(
        tekst,
        mimetype="text/plain; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="rooster-diagnose.txt"', "Cache-Control": "no-store"},
    )


def voer_sync_uit() -> tuple[str, str]:
    if not _SYNC.acquire(blocking=False):
        return "bezig", ""
    try:
        moment = nu()
        opslag.meta_set("laatste_poging", moment.replace(microsecond=0).isoformat())
        verslag = synchroniseer(ManusClient(), opslag, moment.date())
        if verslag["waarschuwingen"]:
            opslag.meta_set("laatste_fout", " ".join(verslag["waarschuwingen"]))
        else:
            opslag.meta_set("laatste_fout", "")
        opslag.meta_set("laatste_gelukt", moment.replace(microsecond=0).isoformat())
        tekst = (
            f"Rooster bijgewerkt: {verslag['weken']} weken opgehaald, "
            f"{verslag['periodes']} periodeoverzicht bewaard."
        )
        if verslag["waarschuwingen"]:
            tekst += " " + verslag["waarschuwingen"][0]
        tekst += _icloud_na_sync(moment.date())
        tekst += _ha_na_sync(moment.date())
        log.info("Sync klaar, %s weken", verslag["weken"])
        return "gelukt", tekst
    except ManusFout as fout:
        opslag.meta_set("laatste_fout", str(fout))
        log.info("Sync mislukt: %s", fout)
        return "fout", str(fout)
    except Exception:
        log.exception("Sync liep vast")
        opslag.meta_set("laatste_fout", "Synchroniseren is mislukt.")
        return "fout", "Synchroniseren is mislukt. Kijk in het add-onlog voor de technische melding."
    finally:
        _SYNC.release()


def _icloud_na_sync(vandaag: date) -> str:
    """Na een geslaagde MyManus-sync. Een fout hier laat het rooster staan."""
    try:
        verslag = spiegel_naar_icloud(opslag, vandaag)
    except Exception:
        log.exception("iCloud-agenda liep vast")
        opslag.zet_icloud_status(fout="De agenda bij Apple is niet bijgewerkt.")
        return " De agenda bij Apple is niet bijgewerkt."
    if not verslag.get("gedaan"):
        fout = verslag.get("fout") or ""
        return f" {fout}" if fout else ""
    tekst = " " + tekst_van_verslag(verslag) + "."
    if verslag.get("fout"):
        tekst += " " + verslag["fout"]
    return tekst


def _ha_na_sync(vandaag: date) -> str:
    """Na een geslaagde MyManus-sync. Een fout hier laat het rooster staan."""
    try:
        verslag = spiegel_naar_ha(opslag, vandaag)
    except Exception:
        log.exception("Home Assistant-agenda liep vast")
        opslag.zet_ha_status(fout="De Home Assistant-agenda is niet bijgewerkt.")
        return " De Home Assistant-agenda is niet bijgewerkt."
    if not verslag.get("gedaan"):
        fout = verslag.get("fout") or ""
        return f" {fout}" if fout else ""
    tekst = " " + ha_tekst_van_verslag(verslag) + "."
    if verslag.get("fout"):
        tekst += " " + verslag["fout"]
    return tekst


def _sync_nodig() -> bool:
    _naam, _wachtwoord, bron = opslag.inloggegevens()
    if bron == "geen":
        return False
    laatste = opslag.meta_get("laatste_poging")
    if not laatste:
        return True
    try:
        toen = datetime.fromisoformat(laatste)
    except ValueError:
        return True
    if toen.tzinfo is None:
        toen = toen.replace(tzinfo=AMSTERDAM)
    return nu() - toen >= timedelta(hours=opslag.sync_uren())


def _ha_eerste_keer() -> None:
    """Na de update naar 1.12.0 staat de Home Assistant-agenda aan maar is hij nog niet gevuld.

    Dat wachten we niet af tot de volgende MyManus-sync (tot sync_uren uur later):
    het rooster staat al in de database. Een mislukte poging komt met de gewone sync terug.
    """
    inst = opslag.lees_ha()
    if not inst["aan"] or not ha_beschikbaar() or opslag.meta_get("ha_laatste") or opslag.meta_get("ha_fout"):
        return
    if not _SYNC.acquire(blocking=False):
        return
    try:
        log.info("Home Assistant-agenda voor het eerst vullen")
        _ha_na_sync(nu().date())
    finally:
        _SYNC.release()


def achtergrondlus() -> None:
    # Niet meteen bij het starten: Home Assistant is dan zelf nog bezig,
    # en een mislukte eerste poging hoort geen herstartstorm te worden.
    time.sleep(20)
    try:
        _ha_eerste_keer()
    except Exception:
        log.exception("Eerste vulling van de Home Assistant-agenda sloeg over")
    while True:
        try:
            if _sync_nodig():
                voer_sync_uit()
        except Exception:
            log.exception("Achtergrondsync sloeg over")
        time.sleep(60)


def _log_instellen() -> None:
    niveau = os.environ.get("LOG_LEVEL", "info").upper()
    if niveau == "NOTICE":
        niveau = "INFO"
    if niveau == "FATAL":
        niveau = "CRITICAL"
    if niveau == "TRACE":
        niveau = "DEBUG"
    logging.basicConfig(level=getattr(logging, niveau, logging.INFO), format="%(levelname)s %(message)s")


if __name__ == "__main__":
    _log_instellen()
    # 0.0.0.0 omdat de Supervisor de container via het docker-netwerk bereikt,
    # niet via localhost binnen de container.
    poort = int(os.environ.get("PORT", "8099"))
    if os.environ.get("ROOSTER_GEEN_ACHTERGROND") != "1":
        threading.Thread(target=achtergrondlus, name="sync", daemon=True).start()
    from waitress import serve

    log.info("Rooster luistert op poort %s", poort)
    serve(app, host="0.0.0.0", port=poort, threads=4)
