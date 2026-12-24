"""Read-only client voor MyManus (MANUS Workforce Management, bedrijfsnaam uit de configuratie).

Alleen de token-aanvraag is een POST. Al het andere is een GET. Een PUT of
een andere POST wijst de client zelf af, nog vóór er iets het netwerk op
gaat: dit is een persoonlijk overzicht, geen manier om het rooster te wijzigen.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
import storage

TENANT = str(storage.read_options().get("tenant", "")).strip()
API_BASE = f"https://server.manus.plus/{TENANT}/api/"
TOKEN_URL = f"https://server.manus.plus/{TENANT}/app/token"
ACCEPT = "application/vnd.manusplus+json"


class ManusError(Exception):
    def __init__(self, message: str, status: int | None = None, content=None):
        super().__init__(message)
        self.status = status
        # De ruwe servertekst blijft hier, buiten de melding aan de gebruiker.
        # De sync herkent daaraan een jaar zonder afgesloten periodes.
        self.content = content


class ReadOnlyError(ManusError):
    pass


class _NoneAutomaticRedirect(urllib.request.HTTPRedirectHandler):
    """urlopen volgt anders zelf, en stuurt Authorization naar de nieuwe host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _manus_url(url: str) -> bool:
    piece = urllib.parse.urlparse(url)
    host = (piece.hostname or "").lower()
    return piece.scheme == "https" and host == "server.manus.plus"


def _response_headers(headers) -> dict:
    if headers is None:
        return {}
    return {str(key): str(value) for key, value in headers.items()}


def _authorization(headers: dict) -> str | None:
    for key, value in headers.items():
        if key.lower() == "authorization":
            return value
    return None


def _without_authorization(headers: dict) -> dict:
    return {
        key: value
        for key, value in headers.items()
        if key.lower() != "authorization"
    }


def follow_redirects(send, method: str, url: str, headers: dict, body: bytes | None, allowed, error_class, max_hops: int = 5):
    """Volg doorverwijzingen zelf. Het token gaat alleen naar een toegestane host.

    urllib stuurt Authorization mee bij elke sprong. Dat willen we niet:
    een andere host krijgt het token niet, en de body van het inloggen ook
    niet. Blijft het doel toegestaan, dan zetten we het token opnieuw.
    """
    token = _authorization(headers)
    base = _without_authorization(headers)
    current = method
    body_ = body
    for _hop in range(max_hops + 1):
        if not allowed(url):
            raise error_class("Die doorverwijzing gaat niet naar de bekende server.")
        to_send = dict(base)
        if token and allowed(url):
            to_send["Authorization"] = token
        status, response_headers, raw = send(current, url, to_send, body_)
        if status not in (301, 302, 307, 308):
            return status, response_headers, raw
        target = None
        for key, value in (response_headers or {}).items():
            if str(key).lower() == "location":
                target = value
                break
        if not target:
            raise error_class("De server stuurde een doorverwijzing zonder adres.", status)
        next_ = urllib.parse.urljoin(url, target)
        if not allowed(next_):
            raise error_class("Die doorverwijzing gaat niet naar de bekende server.")
        # 301 en 302 horen bij een POST geen body meer mee te nemen.
        if status in (301, 302) and current not in ("GET", "HEAD"):
            current = "GET"
            body_ = None
        url = next_
    raise error_class("De server stuurde te veel doorverwijzingen.")


def _once(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
    opener = urllib.request.build_opener(_NoneAutomaticRedirect)
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with opener.open(req, timeout=timeout) as answer:
            return answer.status, _response_headers(answer.headers), answer.read()
    except urllib.error.HTTPError as error:
        return error.code, _response_headers(error.headers), error.read()


def default_opener(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
    def send(current, target, to_send, body_):
        return _once(current, target, to_send, body_, timeout)

    try:
        status, _resp_headers, raw = follow_redirects(
            send, method, url, headers, body, _manus_url, ManusError
        )
    except urllib.error.URLError as error:
        raise ManusError("MyManus is niet bereikbaar. Probeer het later opnieuw.") from error
    return status, raw


class ManusClient:
    def __init__(self, opener=None, timeout: float = 20):
        self._opener = opener or default_opener
        self._timeout = timeout
        self.token: str | None = None

    def login(self, username: str, password: str) -> dict:
        body = urllib.parse.urlencode({
            "client_id": "employee",
            "grant_type": "password",
            "username": username,
            "password": password,
        }).encode()
        status, raw = self._req(
            "POST",
            TOKEN_URL,
            {
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "X-Application-Type": "employee",
            },
            body,
        )
        data = _json(raw)
        if status != 200 or not isinstance(data, dict) or not data.get("access_token"):
            # De fouttekst van de server niet doorgeven: die kan, afhankelijk
            # van de installatie, meer vertellen dan nodig is. Het wachtwoord
            # zit in elk geval niet in onze eigen melding.
            raise ManusError("MyManus weigerde de gebruikersnaam of het wachtwoord.", status)
        self.token = data["access_token"]
        return data

    def get_json(self, path: str):
        if not self.token:
            raise ManusError("Er is geen sessie. Eerst inloggen.")
        status, raw = self._req(
            "GET",
            _url(path),
            {
                "Authorization": f"Bearer {self.token}",
                "Accept": ACCEPT,
                "X-Application-Type": "employee",
            },
            None,
        )
        # De fouttekst van de server niet doorgeven. Wel de json bewaren:
        # een jaar zonder afgesloten periodes is een herkenbare code, geen storing.
        content = _json_lenient(raw) if status >= 400 else None
        if status == 401:
            raise ManusError("De sessie bij MyManus is verlopen.", 401, content)
        if status == 404:
            raise ManusError("MyManus kent dit adres niet.", 404, content)
        if status >= 400:
            raise ManusError(f"MyManus antwoordde met een fout ({status}).", status, content)
        if not raw:
            return None
        return _json(raw)

    def _req(self, method: str, url: str, headers: dict, body: bytes | None):
        if method == "POST" and url != TOKEN_URL:
            raise ReadOnlyError("Alleen het inloggen mag iets sturen; de rest blijft lezen.")
        if method not in ("GET", "POST"):
            raise ReadOnlyError("Deze app schrijft niets terug naar MyManus.")
        return self._opener(method, url, headers, body, self._timeout)


def _url(path: str) -> str:
    if path.startswith("https://"):
        return path
    return API_BASE + path.lstrip("/")


def _json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ManusError("MyManus stuurde geen leesbaar antwoord.") from error


def _json_lenient(raw: bytes):
    """Foutantwoorden zijn niet altijd json. Dan is er niets te herkennen."""
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
