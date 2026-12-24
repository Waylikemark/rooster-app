"""Read-only client for MyManus (MANUS Workforce Management).

Only the token request is a POST. Everything else is a GET. The client itself refuses a
PUT or any other POST before anything reaches the network: this is a personal overview,
not a way to change the schedule.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

import storage
from i18n import t

SERVER = "https://server.manus.plus"
ACCEPT = "application/vnd.manusplus+json"


class ManusError(Exception):
    def __init__(self, message: str, status: int | None = None, content=None):
        super().__init__(message)
        self.status = status
        # The raw text of the server stays here, outside the message to the user. The
        # sync uses it to recognise a year without closed periods.
        self.content = content


class ReadOnlyError(ManusError):
    pass


def company_from(text: str) -> str:
    """The company name, also from a whole address such as ess.manus.plus/voorbeeld/login.

    Empty when there is no usable name in it. The name becomes part of the address the
    password goes to, so only what fits in one piece of a path is accepted.
    """
    text = re.sub(r"^(https?://)?([^/]*\.)?manus\.plus(/|$)", "", text.strip(), flags=re.IGNORECASE).lstrip("/")
    name = re.split(r"[/?#]", text, maxsplit=1)[0]
    return name if re.fullmatch(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*", name) else ""


class _NoneAutomaticRedirect(urllib.request.HTTPRedirectHandler):
    """urlopen follows redirects by itself otherwise, and sends Authorization to the new
    host.
    """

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
    """Follow redirects ourselves. The token only goes to an allowed host.

    urllib sends Authorization along with every hop. We do not want that: another host
    does not get the token, nor the body of the login. When the target is still allowed,
    we set the token again.
    """
    token = _authorization(headers)
    base = _without_authorization(headers)
    current = method
    body_ = body
    for _hop in range(max_hops + 1):
        if not allowed(url):
            raise error_class(t("error.redirect"))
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
            raise error_class(t("error.redirect"), status)
        next_ = urllib.parse.urljoin(url, target)
        if not allowed(next_):
            raise error_class(t("error.redirect"))
        # After a 301 or 302 a POST must not send its body along any more.
        if status in (301, 302) and current not in ("GET", "HEAD"):
            current = "GET"
            body_ = None
        url = next_
    raise error_class(t("error.redirect"))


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
        raise ManusError(t("manus.error.unreachable")) from error
    return status, raw


class ManusClient:
    def __init__(self, opener=None, timeout: float = 20, company: str = ""):
        company = company or storage.company()
        self._api_base = f"{SERVER}/{company}/api/"
        self._token_url = f"{SERVER}/{company}/app/token"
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
        status, raw = self._request(
            "POST",
            self._token_url,
            {
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "X-Application-Type": "employee",
            },
            body,
        )
        if status >= 500:
            raise ManusError(t("manus.error.status", status=status), status)
        data = _json_lenient(raw)
        if status != 200 or not isinstance(data, dict) or not data.get("access_token"):
            # Do not pass on the error text of the server: depending on the installation
            # it can say more than needed. The password is not in our own message in any
            # case.
            raise ManusError(t("manus.error.credentials"), status)
        self.token = data["access_token"]
        return data

    def get_json(self, path: str):
        if not self.token:
            raise ManusError(t("manus.error.session"))
        status, raw = self._request(
            "GET",
            self._url(path),
            {
                "Authorization": f"Bearer {self.token}",
                "Accept": ACCEPT,
                "X-Application-Type": "employee",
            },
            None,
        )
        # Do not pass on the error text of the server. Do keep the json: a year without
        # closed periods has a recognisable code and is not a failure.
        content = _json_lenient(raw) if status >= 400 else None
        if status == 401:
            raise ManusError(t("manus.error.session"), 401, content)
        if status == 404:
            raise ManusError(t("manus.error.not_found"), 404, content)
        if status >= 400:
            raise ManusError(t("manus.error.status", status=status), status, content)
        if not raw:
            return None
        return _json(raw)

    def _request(self, method: str, url: str, headers: dict, body: bytes | None):
        if method == "POST" and url != self._token_url:
            raise ReadOnlyError("Only the login may send something; the rest is read-only.")
        if method not in ("GET", "POST"):
            raise ReadOnlyError("This app writes nothing back to MyManus.")
        return self._opener(method, url, headers, body, self._timeout)

    def _url(self, path: str) -> str:
        if path.startswith("https://"):
            return path
        return self._api_base + path.lstrip("/")


def _json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ManusError(t("manus.error.unreadable")) from error


def _json_lenient(raw: bytes):
    """Error answers are not always json. Then there is nothing to recognise."""
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
