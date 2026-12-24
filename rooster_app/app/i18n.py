"""The texts of the app in Dutch and English.

Every text on the screen has a key in locales/nl.json and locales/en.json. The language
of a request comes from Home Assistant (a cookie set by static/theme.js), otherwise from
the browser. Work in the background has no request; it uses the language that was used
last, because its messages are stored and shown later.

Notes in the calendars are not translated: the iPhone shortcut reads them.
"""
from __future__ import annotations

import json
import os

from flask import g, has_request_context, request

import storage

LANGUAGES = ("nl", "en")
DEFAULT = "nl"
COOKIE = "rooster_lang"

_FOLDER = os.path.join(os.path.dirname(__file__), "locales")


def _load(language: str) -> dict:
    with open(os.path.join(_FOLDER, f"{language}.json"), encoding="utf-8") as file:
        return json.load(file)


CATALOG = {language: _load(language) for language in LANGUAGES}


def choose_language() -> str:
    """The language for this request, and remember it for work in the background."""
    stored = storage.meta_get("language")
    chosen = request.cookies.get(COOKIE)
    if chosen not in LANGUAGES:
        chosen = request.accept_languages.best_match(LANGUAGES) if request.accept_languages else None
    chosen = chosen or (stored if stored in LANGUAGES else DEFAULT)
    if chosen != stored:
        storage.meta_set("language", chosen)
    g.language = chosen
    return chosen


def language() -> str:
    if has_request_context() and "language" in g:
        return g.language
    stored = storage.meta_get("language")
    return stored if stored in LANGUAGES else DEFAULT


def t(key: str, **values) -> str:
    text = CATALOG[language()][key]
    return text.format(**values) if values else text


def tn(key: str, count: int, **values) -> str:
    """A text that depends on a number: `key.one` or `key.other`."""
    return t(f"{key}.{'one' if count == 1 else 'other'}", count=count, **values)


def names(key: str) -> list[str]:
    """A list, such as the names of the months."""
    return CATALOG[language()][key]
