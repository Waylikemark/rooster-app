"""Standalone mode (docker compose): its own password instead of the sidebar of Home
Assistant.
"""
from __future__ import annotations

import os
import pathlib
import stat

import pytest

import main
from conftest import INGRESS, csrf_from

PASSWORD = "verzonnen-wachtwoord"


@pytest.fixture
def standalone(monkeypatch):
    monkeypatch.setattr(main, "STANDALONE", True)
    monkeypatch.setattr(main, "INGRESS_NETWORKS", [])
    main.app.jinja_env.globals["standalone"] = True
    yield
    main.app.jinja_env.globals["standalone"] = False


def _choose_password(client, password=PASSWORD, again=None):
    token = csrf_from(client.get("/login").get_data(as_text=True))
    return client.post("/login", data={
        "csrf_token": token, "password": password,
        "again": password if again is None else again,
    })


def _log_in(client, password=PASSWORD):
    token = csrf_from(client.get("/login").get_data(as_text=True))
    return client.post("/login", data={"csrf_token": token, "password": password})


def test_without_a_password_every_page_goes_to_the_login(client, standalone):
    for path in ["/", "/balance", "/leave", "/settings"]:
        answer = client.get(path)
        assert answer.status_code == 302
        assert answer.headers["Location"].endswith("/login")


def test_an_ingress_header_does_not_bypass_the_password(client, standalone):
    answer = client.get("/", headers=INGRESS)
    assert answer.status_code == 302
    assert answer.headers["Location"].endswith("/login")


def test_the_first_time_you_choose_a_password_and_are_in(client, standalone):
    html = client.get("/login").get_data(as_text=True)
    assert "Kies een wachtwoord" in html
    assert 'href="/instellingen"' not in html  # no menu before signing in

    answer = _choose_password(client)
    assert answer.headers["Location"].endswith("/")
    assert client.get("/").status_code == 200

    path = pathlib.Path(main.ACCESS_PATH)
    assert PASSWORD not in path.read_text()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_a_password_that_is_too_short_or_different_is_not_stored(client, standalone):
    _choose_password(client, "short")
    _choose_password(client, PASSWORD, again="iets-anders-123")
    assert not pathlib.Path(main.ACCESS_PATH).exists()
    assert client.get("/").status_code == 302


def test_signing_in_with_the_right_password_and_out_again(client, standalone):
    _choose_password(client)
    with main.app.test_client() as other:
        _log_in(other, "fout-wachtwoord")
        assert other.get("/").status_code == 302
        _log_in(other)
        html = other.get("/settings").get_data(as_text=True)
        assert "Uitloggen" in html
        other.post("/logout", data={"csrf_token": csrf_from(html)})
        assert other.get("/").status_code == 302


def test_after_five_wrong_attempts_the_right_password_does_not_help_for_a_while(client, standalone):
    _choose_password(client)
    with main.app.test_client() as other:
        for _ in range(main.MAX_ATTEMPTS):
            _log_in(other, "fout-wachtwoord")
        _log_in(other)
        assert other.get("/").status_code == 302
        assert "Te veel mislukte pogingen" in other.get("/login").get_data(as_text=True)


def test_removing_toegang_json_signs_everyone_out(client, standalone):
    _choose_password(client)
    assert client.get("/").status_code == 200
    pathlib.Path(main.ACCESS_PATH).unlink()
    answer = client.get("/")
    assert answer.status_code == 302
    assert "Kies een wachtwoord" in client.get("/login").get_data(as_text=True)


def test_the_login_page_does_not_exist_in_home_assistant(client):
    assert client.get("/login", headers=INGRESS).status_code == 404


def test_the_cookie_has_its_own_name():
    assert main.app.config["SESSION_COOKIE_NAME"] == "rooster_app_session"


def test_a_typo_in_standalone_does_not_start_the_app(monkeypatch):
    monkeypatch.setenv("STANDALONE", "jaa")
    with pytest.raises(SystemExit):
        main.switch("STANDALONE")


def test_compose_pins_the_standalone_mode_and_uses_port_8100():
    main_dir = pathlib.Path(__file__).resolve().parents[2]
    compose = (main_dir / "docker-compose.yml").read_text()
    assert 'STANDALONE: "1"' in compose
    assert "${POORT:-8100}" in compose
    assert "POORT=8100" in (main_dir / ".env.example").read_text()
