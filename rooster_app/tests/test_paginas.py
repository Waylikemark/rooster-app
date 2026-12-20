"""Pagina's en ingress. Een periode toont alleen de uren van die periode."""
import pathlib
import pytest
from datetime import date
from decimal import Decimal

import opslag
from conftest import INGRESS, csrf_uit


ROOT = pathlib.Path(__file__).resolve().parents[2]


def _oktober_dienst():
    opslag.bewaar_diensten([{
        "datum": date(2026, 10, 11),
        "start_minuten": 10 * 60,
        "eind_minuten": 16 * 60,
        "pauze_minuten": 30,
        "totaal_minuten": 330,
        "winkel": "Bouwmarkt Voorbeeld",
        "afdeling": "Verkoop",
        "afdeling_id": 3,
        "pauzes": [(12 * 60, 12 * 60 + 30)],
        "uniek": "dienst-2026-10-11-600-960-3@rooster-app",
    }])


def test_kalender_standaard_maand_en_wisselen_met_geselecteerde_datum(client, monkeypatch):
    import main

    monkeypatch.setattr(main, "vandaag", lambda: date(2026, 10, 10))
    html = client.get("/", headers=INGRESS).get_data(as_text=True)
    assert 'aria-label="Vorige maand"' in html
    assert 'class="kalender"' in html
    assert 'aria-current="page">Maand</a>' in html
    assert 'weergave=week&amp;datum=2026-10-10' in html
    assert 'weergave=dag&amp;datum=2026-10-10' in html

    html = client.get("/?maand=2026-09", headers=INGRESS).get_data(as_text=True)
    assert "weergave=week&amp;datum=2026-09-01" in html
    html = client.get("/?datum=2026-09-21&maand=2026-09", headers=INGRESS).get_data(as_text=True)
    assert "weergave=dag&amp;datum=2026-09-21" in html
    html = client.get("/?datum=2026-10-10&maand=2026-09", headers=INGRESS).get_data(as_text=True)
    assert "weergave=dag&amp;datum=2026-09-01" in html


def test_week_en_dag_tonen_diensten_over_jaargrens_en_navigeren(client, monkeypatch):
    import main

    monkeypatch.setattr(main, "vandaag", lambda: date(2027, 1, 1))
    opslag.bewaar_diensten([
        {
            "datum": datum, "start_minuten": start, "eind_minuten": start + 120,
            "pauze_minuten": 0, "totaal_minuten": 120,
            "winkel": "Voorbeeld", "afdeling": "Verkoop", "pauzes": [],
            "uniek": f"dienst-{datum}",
        }
        for datum, start in [
            (date(2026, 12, 31), 9 * 60),
            (date(2027, 1, 1), 13 * 60),
            (date(2027, 1, 4), 17 * 60),
        ]
    ])
    opslag.vervang_feestdagen(date(2027, 1, 1), date(2027, 1, 1), [date(2027, 1, 1)])
    html = client.get("/?weergave=week&datum=2027-01-01", headers=INGRESS).get_data(as_text=True)
    assert "28 december 2026 – 3 januari 2027" in html
    assert html.count('class="kaart dagkaart ') == 7
    assert "09:00–11:00" in html and "13:00–15:00" in html
    assert "17:00–19:00" not in html
    assert "Feestdag" in html
    assert 'aria-current="page">Week</a>' in html
    assert 'weergave=week&amp;datum=2026-12-25' in html
    assert 'weergave=week&amp;datum=2027-01-08' in html
    assert 'weergave=dag&amp;datum=2026-12-31' in html

    html = client.get("/?weergave=dag&datum=2026-12-31", headers=INGRESS).get_data(as_text=True)
    assert "donderdag 31 december 2026" in html
    assert "09:00–11:00" in html and "13:00–15:00" not in html
    assert 'weergave=dag&amp;datum=2027-01-01' in html
    assert 'maand=2026-12&amp;datum=2026-12-31' in html
    assert 'aria-current="page">Dag</a>' in html


def test_dagweergave_toont_verlof_en_verbergt_weggevallen_dienst(client):
    _oktober_dienst()
    opslag.vervang_verlof_van_jaren([2026], [{
        "van": date(2026, 10, 11), "tot": date(2026, 10, 11),
        "code": "V", "omschrijving": "", "memo": "", "soort": "Vakantie",
        "gedeeltelijk": False, "uniek": "verlof-voorbeeld",
    }])
    html = client.get("/?weergave=dag&datum=2026-10-11", headers=INGRESS).get_data(as_text=True)
    assert ">Verlof</p>" in html
    assert "Geen diensten op deze dag." in html
    assert "10:00–16:00" not in html


def test_weekweergave_toont_aangevraagd_en_gedeeltelijk_verlof(client):
    _oktober_dienst()
    opslag.vervang_verlof_van_jaren([2026], [
        {
            "van": date(2026, 10, 11), "tot": date(2026, 10, 11),
            "gedeeltelijk": True, "van_minuten": 12 * 60, "tot_minuten": 23 * 60 + 59,
            "uniek": "verlof-deel",
        },
        {
            "van": date(2026, 10, 10), "tot": date(2026, 10, 10),
            "aangevraagd": True, "uniek": "verlof-aanvraag",
        },
    ])
    html = client.get("/?weergave=week&datum=2026-10-11", headers=INGRESS).get_data(as_text=True)
    assert "Vrij vanaf 12:00" in html
    assert "10:00–12:00" in html
    assert "Verlof aangevraagd" in html


def test_kalender_weigert_ongeldige_weergave_of_datum(client):
    for query in ("weergave=jaar", "weergave=dag&datum=2026-02-30", "weergave=week&datum=0001-01-01"):
        assert client.get("/?" + query, headers=INGRESS).status_code == 400


def test_zonder_ingress_geen_dashboard(client):
    antwoord = client.get("/")
    assert antwoord.status_code == 403
    assert "zijbalk" in antwoord.get_data(as_text=True)


def test_vervalste_header_van_buiten_het_netwerk_komt_er_niet_in(client):
    antwoord = client.get(
        "/",
        headers={"X-Ingress-Path": "/api/hassio_ingress/abc"},
        environ_base={"REMOTE_ADDR": "8.8.8.8"},
    )
    assert antwoord.status_code == 403


def test_ingress_prefix_komt_in_de_links(client):
    antwoord = client.get("/", headers={"X-Ingress-Path": "/api/hassio_ingress/abc"})
    html = antwoord.get_data(as_text=True)
    assert antwoord.status_code == 200
    assert 'href="/api/hassio_ingress/abc/instellingen"' in html


def test_agendafeed_bestaat_niet(client):
    # Zonder zijbalk blijft de poortwachter dicht. Mét zijbalk is er geen route.
    assert client.get("/agenda/geheim.ics").status_code == 403
    antwoord = client.get("/agenda/geheim.ics", headers=INGRESS)
    assert antwoord.status_code == 404
    assert b"BEGIN:VCALENDAR" not in antwoord.data


def test_vernieuwen_zonder_gegevens_gaat_niet_naar_buiten(client):
    pagina = client.get("/instellingen", headers=INGRESS)
    token = csrf_uit(pagina.get_data(as_text=True))
    antwoord = client.post(
        "/vernieuwen",
        data={"csrf_token": token},
        headers=INGRESS,
        follow_redirects=True,
    )
    assert "gebruikersnaam" in antwoord.get_data(as_text=True)


def test_post_zonder_csrf_wordt_geweigerd(client):
    antwoord = client.post("/vernieuwen", data={}, headers=INGRESS)
    assert antwoord.status_code == 400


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
    instellingen = (ROOT / "rooster_app" / "app" / "templates" / "instellingen.html").read_text(encoding="utf-8")
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert 'class="in-ingress"' in html
    maand = client.get("/", headers=INGRESS).get_data(as_text=True)
    assert 'class="in-ingress"' in maand
    buiten = client.get("/instellingen")
    assert buiten.status_code == 403
    assert 'class="in-ingress"' not in buiten.get_data(as_text=True)


def test_versie_in_config_en_code_zijn_dezelfde():
    import main

    tekst = (ROOT / "rooster_app" / "config.yaml").read_text(encoding="utf-8")
    assert f'version: "{main.VERSIE}"' in tekst


def test_ingress_blijft_op_de_standaardpoort_zonder_open_poort():
    """8099 is de standaard ingress-poort. Die niet herhalen in config.yaml,
    anders wijst de add-on linter hem af. De app moet daar wel op luisteren.
    Een gepubliceerde poort was er voor de agendalink; die is weg. De
    smoke-test mapt 8099 alleen om de zijbalk te kunnen bereiken.
    """
    config = (ROOT / "rooster_app" / "config.yaml").read_text(encoding="utf-8")
    zonder_commentaar = "\n".join(regel.split("#", 1)[0] for regel in config.splitlines())
    assert "ingress: true" in zonder_commentaar
    assert "ingress_port" not in zonder_commentaar
    assert "ports:" not in zonder_commentaar
    assert "ports_description" not in zonder_commentaar
    script = (ROOT / "rooster_app" / "rootfs" / "usr" / "bin" / "rooster-app").read_text(encoding="utf-8")
    assert 'export PORT="8099"' in script
    app = (ROOT / "rooster_app" / "app" / "main.py").read_text(encoding="utf-8")
    assert 'os.environ.get("PORT", "8099")' in app
    smoke = (ROOT / ".github" / "workflows" / "build.yaml").read_text(encoding="utf-8")
    assert "8099:8099" in smoke
    assert "localhost:8099" in smoke
    assert "X-Ingress-Path" in smoke
    assert "kale poort" not in smoke
    assert "agendafeed" not in smoke


def test_ingress_alleen_het_proxy_adres():
    from main import STANDAARD_INGRESS, afzender_mag, netwerken_uit

    assert STANDAARD_INGRESS == "172.30.32.2"
    netwerken = netwerken_uit(STANDAARD_INGRESS)
    assert afzender_mag("172.30.32.2", netwerken)
    assert not afzender_mag("172.30.32.1", netwerken)
    assert not afzender_mag("172.30.32.3", netwerken)
    assert not afzender_mag("172.30.33.2", netwerken)
    bron = (ROOT / "rooster_app" / "app" / "main.py").read_text(encoding="utf-8")
    assert 'STANDAARD_INGRESS = "172.30.32.2"' in bron
    assert 'ip_network("172.30.32.0/23")' not in bron


def test_week_toont_dienst_en_deeldagverlof_apart(client):
    from agenda import uid_dienst

    opslag.bewaar_diensten([{
        "datum": date(2026, 12, 1),
        "start_minuten": 9 * 60,
        "eind_minuten": 18 * 60,
        "pauze_minuten": 0,
        "totaal_minuten": 9 * 60,
        "winkel": "Bouwmarkt Voorbeeld",
        "winkel_code": "BV01",
        "afdeling": "Verkoop",
        "afdeling_code": "07",
        "afdeling_id": 3,
        "pauzes": [],
        "uniek": uid_dienst(date(2026, 12, 1), "1"),
    }])
    opslag.vervang_verlof_van_jaren([2026], [{
        "van": date(2026, 12, 1),
        "tot": date(2026, 12, 1),
        "code": "V",
        "omschrijving": "",
        "memo": "",
        "soort": "Vakantie",
        "gedeeltelijk": True,
        "van_minuten": 18 * 60,
        "tot_minuten": 23 * 60 + 59,
        "uniek": "verlof-id-42@rooster-app",
    }])
    html = client.get("/?weergave=week&datum=2026-12-01", headers=INGRESS).get_data(as_text=True)
    assert "09:00–18:00" in html
    assert "Vrij vanaf 18:00" in html


def test_instellingen_toont_geen_tarief_uit_het_rooster(client):
    html = client.get("/instellingen", headers=INGRESS).get_data(as_text=True)
    assert "Overnemen" not in html
    assert "per uur vanaf" not in html


def test_geheim_staat_vanaf_het_aanmaken_op_0600():
    import os

    oud = os.umask(0)
    try:
        opslag.schrijf_geheim("voorbeeld", "niet-echt")
        modus = os.stat(opslag.GEHEIM_PATH).st_mode & 0o777
    finally:
        os.umask(oud)
    assert modus == 0o600


def test_uu_mm_laat_halve_minuten_vallen_zoals_mymanus():
    from main import _uu_mm

    assert _uu_mm(Decimal("9.375")) == "9:22"
    assert _uu_mm(Decimal("18.75")) == "18:45"
    assert _uu_mm(Decimal("0.5")) == "0:30"
    assert _uu_mm(0) == "0:00"


def test_de_klok_laat_minuten_staan_zoals_mymanus():
    from main import _klok_minuten, _uren

    assert _klok_minuten(7718) == "128:38"
    assert _klok_minuten(38, teken=True) == "+0:38"
    assert _klok_minuten(-60, teken=True) == "−1:00"
    assert _uren(Decimal(7718) / Decimal(60)) == "128:38"
    assert _uren(Decimal(-15) / Decimal(60), teken=True) == "−0:15"


def test_de_tabbladen_maand_en_periode_bestaan_niet_meer(client):
    for pad in ("/maand", "/periode"):
        antwoord = client.get(pad, headers=INGRESS)
        assert antwoord.status_code == 301 and antwoord.headers["Location"].endswith("/")
    html = client.get("/", headers=INGRESS).get_data(as_text=True)
    assert ">Periode<" not in html and ">Maand</a>" not in html.split("<main")[0]


def test_een_oude_database_verliest_de_salaristabel_en_de_geboortedatum(tmp_path, monkeypatch):
    import sqlite3

    pad = tmp_path / "salaris.db"
    monkeypatch.setattr(opslag, "DB_PATH", str(pad))
    opslag.init_db()
    with sqlite3.connect(pad) as conn:
        conn.execute("CREATE TABLE contractperioden (id INTEGER PRIMARY KEY, naam TEXT)")
        conn.execute("INSERT INTO meta (sleutel, waarde) VALUES ('geboortedatum', '2000-01-01')")
    opslag.init_db()
    with sqlite3.connect(pad) as conn:
        tabellen = {rij[0] for rij in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        meta = conn.execute("SELECT waarde FROM meta WHERE sleutel = 'geboortedatum'").fetchone()
    assert "contractperioden" not in tabellen
    assert meta is None


def test_zonder_bedrijfsnaam_vraagt_de_sync_er_eerst_om(monkeypatch):
    import manus
    import synchronisatie
    from manus import ManusFout

    monkeypatch.setattr(manus, "TENANT", "")
    monkeypatch.setattr(opslag, "inloggegevens", lambda: ("voorbeeld", "geheim", "app"))
    with pytest.raises(ManusFout, match="bedrijfsnaam"):
        synchronisatie.synchroniseer(object(), opslag, date(2026, 12, 20))
