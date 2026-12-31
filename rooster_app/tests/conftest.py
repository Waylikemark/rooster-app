"""A clean database for every test.

DATA_DIR must be set before importing: the app creates the database while loading, and
the tests must not write to the /data of an add-on.
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
import time

import pytest

APP_DIR = pathlib.Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="rooster-tests-")
os.environ["SECRET_KEY"] = "sleutel-voor-de-tests"
os.environ["INGRESS_NETWORK"] = "127.0.0.0/8"
os.environ["ROOSTER_NO_BACKGROUND"] = "1"

import access  # noqa: E402
import main  # noqa: E402
import storage  # noqa: E402
import tasks  # noqa: E402

TABLES = [
    "shifts",
    "leave",
    "colleagues",
    "photos",
    "period_summary",
    "meta",
]

# From the sidebar, by an administrator.
INGRESS = {"X-Ingress-Path": "/", "X-Remote-User-Id": "admin"}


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
    access = pathlib.Path(main.ACCESS_PATH)
    if access.exists():
        access.unlink()
    main.FAILED.clear()
    wait_for_task()
    tasks.dismiss()


@pytest.fixture(autouse=True)
def clean():
    _empty()
    yield
    _empty()


@pytest.fixture(autouse=True)
def administrators(request, monkeypatch):
    """Without asking a Home Assistant that is not there."""
    if "real_admins" not in request.keywords:
        monkeypatch.setattr(access, "admins", lambda: {"admin"})


@pytest.fixture
def client():
    main.app.config["TESTING"] = True
    return main.app.test_client()


def wait_for_task() -> dict | None:
    """The end of the task in the background. Without waiting it leaks into the next test."""
    for _ in range(500):
        if not tasks.running():
            return tasks.state()
        time.sleep(0.01)
    raise AssertionError("the task did not finish")


def page(client, path: str) -> str:
    """The HTML of a page, opened from the sidebar."""
    answer = client.get(path, headers=INGRESS)
    assert answer.status_code == 200, path
    return answer.get_data(as_text=True)


def send(client, path: str, **fields) -> dict:
    """Send a form the way static/app.js does. Returns the JSON answer."""
    answer = client.post(
        path, data={"csrf_token": csrf_from(page(client, "/settings")), **fields},
        headers={**INGRESS, "X-Requested-With": "fetch"},
    )
    assert answer.status_code == 200, answer.get_data(as_text=True)
    return answer.get_json()


def csrf_from(html: str) -> str:
    import re

    found = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert found, html[:500]
    return found.group(1)
