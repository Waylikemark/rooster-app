"""The texts: both languages complete, every key used, and the choice of the language."""
from __future__ import annotations

import json
import pathlib
import re

import i18n
import storage
from conftest import INGRESS, page

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
# Keys that are put together in the code: t("legend." ~ name).
BUILT = ("access.", "nav.", "legend.", "field.", "action.", "leave.", "schedule.previous.", "schedule.next.", "report.", "alarms.codes.")


def test_both_languages_have_the_same_keys_and_fields():
    dutch, english = i18n.CATALOG["nl"], i18n.CATALOG["en"]
    assert list(dutch) == list(english)
    for key, text in dutch.items():
        assert type(text) is type(english[key]), key
        if isinstance(text, str):
            assert set(re.findall(r"{(\w+)}", text)) == set(re.findall(r"{(\w+)}", english[key])), key
            assert text.strip() and english[key].strip(), key
        else:
            assert len(text) == len(english[key]), key


def test_every_text_in_the_code_exists_and_every_text_is_used():
    source = "\n".join(path.read_text(encoding="utf-8") for path in [*APP.glob("*.py"), *APP.glob("templates/*.html")])
    whole = set(re.findall(r"""["']([a-z_]+(?:\.[a-z_]+)*)["']""", source))
    catalog = i18n.CATALOG["nl"]
    called = set(re.findall(r"""\bt\(\s*["']([\w.]+)["']\s*[,)]""", source))
    counted = set(re.findall(r"""\btn\(\s*["']([\w.]+)["']\s*,""", source))
    assert not [key for key in called if key not in catalog]
    assert not [key for key in counted if f"{key}.one" not in catalog or f"{key}.other" not in catalog]
    unused = [
        key for key in catalog
        if key not in whole and re.sub(r"\.(one|other)$", "", key) not in counted and not key.startswith(BUILT)
    ]
    assert unused == []


def test_the_language_comes_from_home_assistant_then_the_browser_then_the_last_choice(client):
    lang = lambda **headers: re.search(r'<html lang="(\w+)"', client.get(
        "/settings", headers={**INGRESS, **headers}).get_data(as_text=True)).group(1)
    assert lang() == "nl"
    assert lang(**{"Accept-Language": "en-GB,en;q=0.9"}) == "en"
    assert storage.meta_get("language") == "en" and i18n.language() == "en"  # for work in the background
    client.set_cookie("rooster_lang", "nl")
    assert lang(**{"Accept-Language": "en-GB"}) == "nl"
    client.set_cookie("rooster_lang", "../../etc")
    assert lang(**{"Accept-Language": "nl"}) == "nl"


def test_the_notes_for_the_iphone_stay_dutch_in_english(client):
    """The shortcut on the iPhone looks for these words."""
    from datetime import date

    import icloud
    from test_alarm import RULES, _shift

    client.set_cookie("rooster_lang", "en")
    page(client, "/")
    storage.set_hour_codes([{"id": 1, "code": "99", "name": "Gewerkt", "present": True}])
    storage.save_shifts([dict(
        _shift(), break_minutes=30, total_minutes=450, department="", department_id=0, breaks=[], hour_code_id=1)])
    storage.write_alarm_rules(RULES)
    (event,) = icloud._wanted_events(storage, "m", "https://a.test/", date(2026, 12, 1), date(2026, 12, 31)).values()
    for line in ("Wekker: 08:10", "Uurcode: 99"):
        assert line in event["core"]["description"]


def test_the_locale_files_are_valid_json_without_double_keys():
    for path in (APP / "locales").glob("*.json"):
        pairs = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=lambda found: found)
        keys = [key for key, _ in pairs]
        assert len(keys) == len(set(keys)), path.name
