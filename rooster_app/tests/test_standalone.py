"""De losse mode (docker compose op de Pi): een eigen wachtwoord in plaats
van de zijbalk van Home Assistant."""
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


def test_zonder_wachtwoord_stuurt_elke_pagina_naar_inloggen(client, standalone):
    for path in ["/", "/balance", "/leave", "/settings"]:
        answer = client.get(path)
        assert answer.status_code == 302
        assert answer.headers["Location"].endswith("/login")


def test_een_ingressheader_komt_niet_langs_het_wachtwoord(client, standalone):
    answer = client.get("/", headers=INGRESS)
    assert answer.status_code == 302
    assert answer.headers["Location"].endswith("/login")


def test_de_eerste_keer_kies_je_een_wachtwoord_en_ben_je_binnen(client, standalone):
    html = client.get("/login").get_data(as_text=True)
    assert "Kies een wachtwoord" in html
    assert 'href="/instellingen"' not in html  # geen menu vóór het inloggen

    answer = _choose_password(client)
    assert answer.headers["Location"].endswith("/")
    assert client.get("/").status_code == 200

    path = pathlib.Path(main.ACCESS_PATH)
    assert PASSWORD not in path.read_text()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_een_te_kort_of_verschillend_wachtwoord_wordt_niet_bewaard(client, standalone):
    _choose_password(client, "short")
    _choose_password(client, PASSWORD, again="iets-anders-123")
    assert not pathlib.Path(main.ACCESS_PATH).exists()
    assert client.get("/").status_code == 302


def test_inloggen_met_het_goede_wachtwoord_en_weer_uitloggen(client, standalone):
    _choose_password(client)
    with main.app.test_client() as other:
        _log_in(other, "fout-wachtwoord")
        assert other.get("/").status_code == 302
        _log_in(other)
        html = other.get("/settings").get_data(as_text=True)
        assert "Uitloggen" in html
        other.post("/logout", data={"csrf_token": csrf_from(html)})
        assert other.get("/").status_code == 302


def test_na_vijf_foute_pogingen_helpt_ook_het_goede_wachtwoord_even_niet(client, standalone):
    _choose_password(client)
    with main.app.test_client() as other:
        for _ in range(main.MAX_ATTEMPTS):
            _log_in(other, "fout-wachtwoord")
        _log_in(other)
        assert other.get("/").status_code == 302
        assert "Te veel mislukte pogingen" in other.get("/login").get_data(as_text=True)


def test_toegang_json_wissen_logt_iedereen_uit(client, standalone):
    _choose_password(client)
    assert client.get("/").status_code == 200
    pathlib.Path(main.ACCESS_PATH).unlink()
    answer = client.get("/")
    assert answer.status_code == 302
    assert "Kies een wachtwoord" in client.get("/login").get_data(as_text=True)


def test_in_home_assistant_bestaat_de_inlogpagina_niet(client):
    assert client.get("/login", headers=INGRESS).status_code == 404


def test_de_cookie_heeft_een_eigen_naam_naast_de_facturen_app():
    assert main.app.config["SESSION_COOKIE_NAME"] == "rooster_app_session"


def test_een_tikfout_in_zelfstandig_start_de_app_niet(monkeypatch):
    monkeypatch.setenv("STANDALONE", "jaa")
    with pytest.raises(SystemExit):
        main.switch("STANDALONE")


def test_compose_zet_de_losse_modus_vast_en_kiest_poort_8100():
    main_dir = pathlib.Path(__file__).resolve().parents[2]
    compose = (main_dir / "docker-compose.yml").read_text()
    assert 'ZELFSTANDIG: "1"' in compose
    assert "${POORT:-8100}" in compose
    assert "POORT=8100" in (main_dir / ".env.example").read_text()
