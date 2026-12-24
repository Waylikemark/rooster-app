"""Schone database per test.

DATA_DIR moet gezet zijn vóór het importeren: de app maakt bij het laden
meteen de database aan, en de tests mogen niet in /data van een add-on schrijven.
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

import pytest

APP_DIR = pathlib.Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="rooster-tests-")
os.environ["SECRET_KEY"] = "sleutel-voor-de-tests"
os.environ["INGRESS_NETWORK"] = "127.0.0.0/8"
os.environ["ROOSTER_NO_BACKGROUND"] = "1"
# De bedrijfsnaam staat in de add-on-configuratie; de tests gebruiken een voorbeeldnaam.
pathlib.Path(os.environ["DATA_DIR"], "options.json").write_text('{"tenant": "intergamma"}', encoding="utf-8")

import main  # noqa: E402
import storage  # noqa: E402

TABLES = [
    "shifts",
    "leave",
    "period_summary",
    "meta",
]

INGRESS = {"X-Ingress-Path": "/"}


def _empty():
    with storage.connection() as conn:
        for table in TABLES:
            conn.execute(f"DELETE FROM {table}")
    secret = pathlib.Path(storage.SECRET_PATH)
    if secret.exists():
        secret.unlink()
    icloud = pathlib.Path(storage.ICLOUD_PATH)
    if icloud.exists():
        icloud.unlink()
    options = pathlib.Path(storage.DATA_DIR) / "options.json"
    if options.exists():
        options.unlink()
    access = pathlib.Path(main.ACCESS_PATH)
    if access.exists():
        access.unlink()
    main.FAILED.clear()


@pytest.fixture(autouse=True)
def clean():
    _empty()
    yield
    _empty()


@pytest.fixture
def client():
    main.app.config["TESTING"] = True
    return main.app.test_client()


def csrf_from(html: str) -> str:
    import re

    found = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert found, html[:500]
    return found.group(1)
