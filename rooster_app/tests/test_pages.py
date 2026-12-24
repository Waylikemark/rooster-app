"""Pagina's en ingress. Een periode toont alleen de uren van die periode."""
import pathlib
import pytest
from datetime import date
from decimal import Decimal

import storage
from conftest import INGRESS, csrf_from


ROOT = pathlib.Path(__file__).resolve().parents[2]


def _october_shift():
    storage.save_shifts([{
        "date": date(2026, 10, 11),
        "start_minutes": 10 * 60,
        "end_minutes": 16 * 60,
        "break_minutes": 30,
        "total_minutes": 330,
        "store": "Bouwmarkt Voorbeeld",
        "department": "Verkoop",
        "department_id": 3,
        "breaks": [(12 * 60, 12 * 60 + 30)],
        "unique_key": "dienst-2026-10-11-600-960-3@rooster-app",
    }])


def test_kalender_standaard_maand_en_wisselen_met_geselecteerde_datum(client, monkeypatch):
    import main

    monkeypatch.setattr(main, "today", lambda: date(2026, 10, 10))
    html = client.get("/", headers=INGRESS).get_data(as_text=True)
    assert 'aria-label="Vorige maand"' in html
    assert 'class="kalender"' in html
    assert 'aria-current="page">Maand</a>' in html
    assert 'view=week&amp;date=2026-10-10' in html
    assert 'view=day&amp;date=2026-10-10' in html

    html = client.get("/?month=2026-09", headers=INGRESS).get_data(as_text=True)
    assert "view=week&amp;date=2026-09-01" in html
    html = client.get("/?date=2026-09-21&month=2026-09", headers=INGRESS).get_data(as_text=True)
    assert "view=day&amp;date=2026-09-21" in html
    html = client.get("/?date=2026-10-10&month=2026-09", headers=INGRESS).get_data(as_text=True)
    assert "view=day&amp;date=2026-09-01" in html


def test_week_en_dag_tonen_diensten_over_jaargrens_en_navigeren(client, monkeypatch):
    import main

    monkeypatch.setattr(main, "today", lambda: date(2027, 1, 1))
    storage.save_shifts([
        {
            "date": date_, "start_minutes": start, "end_minutes": start + 120,
            "break_minutes": 0, "total_minutes": 120,
            "store": "Voorbeeld", "department": "Verkoop", "breaks": [],
            "unique_key": f"dienst-{date_}",
        }
        for date_, start in [
            (date(2026, 12, 31), 9 * 60),
            (date(2027, 1, 1), 13 * 60),
            (date(2027, 1, 4), 17 * 60),
        ]
    ])
    storage.replace_holidays(date(2027, 1, 1), date(2027, 1, 1), [date(2027, 1, 1)])
    html = client.get("/?view=week&date=2027-01-01", headers=INGRESS).get_data(as_text=True)
    assert "28 december 2026 – 3 januari 2027" in html
    assert html.count('class="kaart dagkaart ') == 7
    assert "09:00–11:00" in html and "13:00–15:00" in html
    assert "17:00–19:00" not in html
    assert "Feestdag" in html
    assert 'aria-current="page">Week</a>' in html
    assert 'view=week&amp;date=2026-12-25' in html
    assert 'view=week&amp;date=2027-01-08' in html
    assert 'view=day&amp;date=2026-12-31' in html

    html = client.get("/?view=day&date=2026-12-31", headers=INGRESS).get_data(as_text=True)
    assert "donderdag 31 december 2026" in html
    assert "09:00–11:00" in html and "13:00–15:00" not in html
    assert 'view=day&amp;date=2027-01-01' in html
    assert 'month=2026-12&amp;date=2026-12-31' in html
    assert 'aria-current="page">Dag</a>' in html


def test_dagweergave_toont_verlof_en_verbergt_weggevallen_dienst(client):
    _october_shift()
    storage.replace_leave_of_years([2026], [{
        "first_day": date(2026, 10, 11), "last_day": date(2026, 10, 11),
        "code": "V", "description": "", "memo": "", "kind": "Vakantie",
        "partial": False, "unique_key": "verlof-voorbeeld",
    }])
    html = client.get("/?view=day&date=2026-10-11", headers=INGRESS).get_data(as_text=True)
    assert ">Verlof</p>" in html
    assert "Geen diensten op deze dag." in html
    assert "10:00–16:00" not in html


def test_weekweergave_toont_aangevraagd_en_gedeeltelijk_verlof(client):
    _october_shift()
    storage.replace_leave_of_years([2026], [
        {
            "first_day": date(2026, 10, 11), "last_day": date(2026, 10, 11),
            "partial": True, "from_minutes": 12 * 60, "to_minutes": 23 * 60 + 59,
            "unique_key": "verlof-deel",
        },
        {
            "first_day": date(2026, 10, 10), "last_day": date(2026, 10, 10),
            "requested": True, "unique_key": "verlof-aanvraag",
        },
    ])
    html = client.get("/?view=week&date=2026-10-11", headers=INGRESS).get_data(as_text=True)
    assert "Vrij vanaf 12:00" in html
    assert "10:00–12:00" in html
    assert "Verlof aangevraagd" in html


def test_kalender_weigert_ongeldige_weergave_of_datum(client):
    for query in ("view=jaar", "view=day&date=2026-02-30", "view=week&date=0001-01-01"):
        assert client.get("/?" + query, headers=INGRESS).status_code == 400


def test_zonder_ingress_geen_dashboard(client):
    answer = client.get("/")
    assert answer.status_code == 403
    assert "sidebar" in answer.get_data(as_text=True)


def test_vervalste_header_van_buiten_het_netwerk_komt_er_niet_in(client):
    answer = client.get(
        "/",
        headers={"X-Ingress-Path": "/api/hassio_ingress/abc"},
        environ_base={"REMOTE_ADDR": "8.8.8.8"},
    )
    assert answer.status_code == 403


def test_ingress_prefix_komt_in_de_links(client):
    answer = client.get("/", headers={"X-Ingress-Path": "/api/hassio_ingress/abc"})
    html = answer.get_data(as_text=True)
    assert answer.status_code == 200
    assert 'href="/api/hassio_ingress/abc/settings"' in html


def test_agendafeed_bestaat_niet(client):
    # Zonder zijbalk blijft de poortwachter dicht. Mét zijbalk is er geen route.
    assert client.get("/calendar/secret.ics").status_code == 403
    answer = client.get("/calendar/secret.ics", headers=INGRESS)
    assert answer.status_code == 404
    assert b"BEGIN:VCALENDAR" not in answer.data


def test_vernieuwen_zonder_gegevens_gaat_niet_naar_buiten(client):
    page = client.get("/settings", headers=INGRESS)
    token = csrf_from(page.get_data(as_text=True))
    answer = client.post(
        "/sync",
        data={"csrf_token": token},
        headers=INGRESS,
        follow_redirects=True,
    )
    assert "gebruikersnaam" in answer.get_data(as_text=True)


def test_post_zonder_csrf_wordt_geweigerd(client):
    answer = client.post("/sync", data={}, headers=INGRESS)
    assert answer.status_code == 400


def test_instellingen_passen_op_een_smal_scherm(client):
    """iOS geeft een datumveld een eigen minimumbreedte. De stylesheet moet
    die breedte breken, de waarde links zetten, en in de zijbalk geen extra
    strook boven de balk laten.
    """
    layout = (ROOT / "rooster_app" / "app" / "templates" / "_layout.html").read_text(encoding="utf-8")
    assert "minmax(0, 1fr)" in layout
    assert "::-webkit-date-and-time-value" in layout
    assert "text-align: left" in layout
    assert "body.in-ingress .balk" in layout
    assert "-webkit-appearance: none" in layout
    assert "appearance: none" in layout
    assert '<html lang="nl">' in layout
    assert "align-items: end" in layout
    settings = (ROOT / "rooster_app" / "app" / "templates" / "settings.html").read_text(encoding="utf-8")
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert 'class="in-ingress"' in html
    month = client.get("/", headers=INGRESS).get_data(as_text=True)
    assert 'class="in-ingress"' in month
    outside = client.get("/settings")
    assert outside.status_code == 403
    assert 'class="in-ingress"' not in outside.get_data(as_text=True)


def test_versie_in_config_en_code_zijn_dezelfde():
    import main

    text = (ROOT / "rooster_app" / "config.yaml").read_text(encoding="utf-8")
    assert f'version: "{main.VERSION}"' in text


def test_ingress_blijft_op_de_standaardpoort_zonder_open_poort():
    """8099 is de standaard ingress-poort. Die niet herhalen in config.yaml,
    anders wijst de add-on linter hem af. De app moet daar wel op luisteren.
    Een gepubliceerde poort was er voor de agendalink; die is weg. De
    smoke-test mapt 8099 alleen om de zijbalk te kunnen bereiken.
    """
    config = (ROOT / "rooster_app" / "config.yaml").read_text(encoding="utf-8")
    without_comments = "\n".join(line.split("#", 1)[0] for line in config.splitlines())
    assert "ingress: true" in without_comments
    assert "ingress_port" not in without_comments
    assert "ports:" not in without_comments
    assert "ports_description" not in without_comments
    script = (ROOT / "rooster_app" / "rootfs" / "usr" / "bin" / "rooster-app").read_text(encoding="utf-8")
    assert 'export PORT="8099"' in script
    app = (ROOT / "rooster_app" / "app" / "main.py").read_text(encoding="utf-8")
    assert 'os.environ.get("PORT", "8099")' in app
    smoke = (ROOT / ".github" / "workflows" / "build.yaml").read_text(encoding="utf-8")
    assert "8099:8099" in smoke
    assert "localhost:8099" in smoke
    assert "X-Ingress-Path" in smoke
    assert "kale poort" not in smoke
    assert "calendar_feed" not in smoke


def test_ingress_alleen_het_proxy_adres():
    from main import DEFAULT_INGRESS, sender_allowed, networks_from

    assert DEFAULT_INGRESS == "172.30.32.2"
    networks = networks_from(DEFAULT_INGRESS)
    assert sender_allowed("172.30.32.2", networks)
    assert not sender_allowed("172.30.32.1", networks)
    assert not sender_allowed("172.30.32.3", networks)
    assert not sender_allowed("172.30.33.2", networks)
    source = (ROOT / "rooster_app" / "app" / "main.py").read_text(encoding="utf-8")
    assert 'DEFAULT_INGRESS = "172.30.32.2"' in source
    assert 'ip_network("172.30.32.0/23")' not in source


def test_week_toont_dienst_en_deeldagverlof_apart(client):
    from ics import shift_uid

    storage.save_shifts([{
        "date": date(2026, 12, 1),
        "start_minutes": 9 * 60,
        "end_minutes": 18 * 60,
        "break_minutes": 0,
        "total_minutes": 9 * 60,
        "store": "Bouwmarkt Voorbeeld",
        "store_code": "BV01",
        "department": "Verkoop",
        "department_code": "07",
        "department_id": 3,
        "breaks": [],
        "unique_key": shift_uid(date(2026, 12, 1), "1"),
    }])
    storage.replace_leave_of_years([2026], [{
        "first_day": date(2026, 12, 1),
        "last_day": date(2026, 12, 1),
        "code": "V",
        "description": "",
        "memo": "",
        "kind": "Vakantie",
        "partial": True,
        "from_minutes": 18 * 60,
        "to_minutes": 23 * 60 + 59,
        "unique_key": "verlof-id-42@rooster-app",
    }])
    html = client.get("/?view=week&date=2026-12-01", headers=INGRESS).get_data(as_text=True)
    assert "09:00–18:00" in html
    assert "Vrij vanaf 18:00" in html


def test_instellingen_toont_geen_tarief_uit_het_rooster(client):
    html = client.get("/settings", headers=INGRESS).get_data(as_text=True)
    assert "Overnemen" not in html
    assert "per uur vanaf" not in html


def test_geheim_staat_vanaf_het_aanmaken_op_0600():
    import os

    old = os.umask(0)
    try:
        storage.write_secret("example", "niet-echt")
        mode = os.stat(storage.SECRET_PATH).st_mode & 0o777
    finally:
        os.umask(old)
    assert mode == 0o600


def test_uu_mm_laat_halve_minuten_vallen_zoals_mymanus():
    from main import _hh_mm

    assert _hh_mm(Decimal("9.375")) == "9:22"
    assert _hh_mm(Decimal("18.75")) == "18:45"
    assert _hh_mm(Decimal("0.5")) == "0:30"
    assert _hh_mm(0) == "0:00"


def test_de_klok_laat_minuten_staan_zoals_mymanus():
    from main import _clock_minutes, _hours

    assert _clock_minutes(7718) == "128:38"
    assert _clock_minutes(38, symbol=True) == "+0:38"
    assert _clock_minutes(-60, symbol=True) == "−1:00"
    assert _hours(Decimal(7718) / Decimal(60)) == "128:38"
    assert _hours(Decimal(-15) / Decimal(60), symbol=True) == "−0:15"


def test_zonder_bedrijfsnaam_vraagt_de_sync_er_eerst_om(monkeypatch):
    import manus
    import sync
    from manus import ManusError

    monkeypatch.setattr(manus, "TENANT", "")
    monkeypatch.setattr(storage, "credentials", lambda: ("example", "secret", "app"))
    with pytest.raises(ManusError, match="bedrijfsnaam"):
        sync.synchronize(object(), storage, date(2026, 12, 20))
