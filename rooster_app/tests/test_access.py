"""What users of Home Assistant who are not an administrator may see and do."""
from __future__ import annotations

import json

import pytest

import access
import storage
from conftest import INGRESS, page, send
from ha_calendar import HaClient, HaError

OTHER = {**INGRESS, "X-Remote-User-Id": "someone"}
VIEW = ("/", "/?view=week", "/balance", "/leave")
SETTINGS = ("/settings", "/settings/account", "/settings/export", "/settings/icloud", "/settings/ha",
            "/settings/events", "/settings/events/preview?title=x", "/settings/access")


@pytest.fixture(autouse=True)
def addon(monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")


def _codes(client, paths, headers=OTHER):
    return {path: client.get(path, headers=headers).status_code for path in paths}


@pytest.mark.parametrize("level,opened", [
    (None, ()), ("none", ()), ("nonsense", ()), ("schedule", VIEW[:2]), ("view", VIEW), ("all", VIEW + SETTINGS[:-1]),
])
def test_each_level_opens_only_its_pages(client, level, opened):
    storage.meta_set("access", level)
    assert _codes(client, VIEW + SETTINGS) == {p: 200 if p in opened else 403 for p in VIEW + SETTINGS}
    assert set(_codes(client, VIEW + SETTINGS, INGRESS).values()) == {200}


def test_only_the_whole_app_can_change_something(client):
    import main

    page(client, "/settings")
    with client.session_transaction() as session:
        token = session["csrf_token"]
    paths = [rule.rule.replace("<action>", "dismiss") for rule in main.app.url_map.iter_rules()
             if "POST" in rule.methods and rule.endpoint not in ("login", "logout")]
    assert len(paths) > 15
    for level in ("none", "schedule", "view"):
        storage.meta_set("access", level)
        for path in paths:
            assert client.post(path, data={"csrf_token": token}, headers=OTHER).status_code == 403, path
    # With everything open they still cannot change who sees what.
    storage.meta_set("access", "all")
    answer = client.post("/settings/access", data={"csrf_token": token, "level": "none"}, headers=OTHER)
    assert answer.status_code == 403 and access.level() == "all"


def test_the_screens_have_no_buttons_that_do_not_work(client):
    storage.meta_set("access", "view")
    storage.meta_set("last_success", "2026-10-12T09:05:00+02:00")
    for path in (*VIEW, "/?month=2020-01"):
        html = client.get(path, headers=OTHER).get_data(as_text=True)
        assert "/settings" not in html and 'action="/sync"' not in html and 'type="password"' not in html, path
    assert 'href="/balance"' in html
    storage.meta_set("access", "schedule")
    assert 'class="tabs"' not in client.get("/", headers=OTHER).get_data(as_text=True)


def test_messages_about_tasks_are_not_for_others(client):
    send(client, "/sync")  # fails: there is no login
    from conftest import wait_for_task

    wait_for_task()
    storage.meta_set("access", "view")
    assert client.get("/task", headers=INGRESS).get_json()["status"] == "error"
    assert client.get("/task", headers=OTHER).get_json() == {"status": "none"}
    assert '"status": "error"' not in client.get("/", headers=OTHER).get_data(as_text=True)


def test_the_administrator_chooses_the_level(client):
    assert "Andere gebruikers" in page(client, "/settings")
    assert send(client, "/settings/access", level="view")["ok"]
    assert access.level() == "view"
    assert 'value="view" data-autosave checked' in page(client, "/settings/access")
    assert not send(client, "/settings/access", level="admin")["ok"]
    assert access.level() == "view"


def test_without_a_user_nobody_is_an_administrator(client):
    assert client.get("/", headers={"X-Ingress-Path": "/"}).status_code == 403


def test_the_list_of_administrators_comes_from_home_assistant():
    users = [
        {"id": "owner", "is_owner": True, "is_active": True, "group_ids": []},
        {"id": "admin", "is_owner": False, "is_active": True, "group_ids": ["system-admin"]},
        {"id": "gone", "is_owner": False, "is_active": False, "group_ids": ["system-admin"]},
        {"id": "user", "is_owner": False, "is_active": True, "group_ids": ["system-users"]},
    ]

    class Socket:
        answers = [{"type": "auth_required"}, {"type": "auth_ok"},
                   {"id": 1, "type": "result", "success": True, "result": users}]

        def recv(self):
            return json.dumps(self.answers.pop(0))

        def send(self, text):
            self.sent = json.loads(text)

        def close(self):
            pass

    socket = Socket()
    assert HaClient(token="x", websocket=lambda url, timeout: socket).admins() == {"owner", "admin"}
    assert socket.sent["type"] == "config/auth/list"


@pytest.mark.real_admins
def test_when_home_assistant_does_not_answer_the_last_list_counts(client, monkeypatch):
    def refuse():
        raise HaError("away")

    groups = {**OTHER, "X-Remote-User-Groups": "system-admin"}
    monkeypatch.setattr(access, "_known", None)
    monkeypatch.setattr(access, "_until", 0.0)
    monkeypatch.setattr(access, "_fetch_admins", refuse)
    # Never an answer: only what the Supervisor says about the groups.
    assert client.get("/", headers=INGRESS).status_code == 403
    assert client.get("/", headers=groups).status_code == 200
    monkeypatch.setattr(access, "_until", 0.0)
    monkeypatch.setattr(access, "_fetch_admins", lambda: {"admin"})
    assert client.get("/", headers=INGRESS).status_code == 200
    # Now the groups no longer count: a browser may have made them up.
    assert client.get("/", headers=groups).status_code == 403
    monkeypatch.setattr(access, "_until", 0.0)
    monkeypatch.setattr(access, "_fetch_admins", refuse)
    assert client.get("/", headers=INGRESS).status_code == 200
