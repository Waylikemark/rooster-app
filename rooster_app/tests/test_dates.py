"""Dagnummers en ISO-weken.

46303 is 10 oktober 2026. Het Excel-nulpunt van 30 december 1899 maakt
daar 8 oktober van; de app volgt het voorbeeld en de weekdagen uit het
rooster, niet die veelgehoorde uitleg.
"""
from datetime import date, timedelta

from dates import (
    range_around,
    date_to_excel,
    excel_to_date,
    holidays,
    iso_week_days,
    easter,
    weeks_in_range,
)


def test_46303_is_10_oktober_2026():
    assert excel_to_date(46303) == date(2026, 10, 10)
    assert date_to_excel(date(2026, 10, 10)) == 46303


def test_heen_en_terug_voor_een_reeks_datums():
    day = date(2020, 12, 28)
    while day <= date(2027, 1, 10):
        assert excel_to_date(date_to_excel(day)) == day
        day += timedelta(days=17)


def test_het_excel_nulpunt_van_30_december_1899_wijkt_twee_dagen_af():
    assert date(1899, 12, 30) + timedelta(days=46303) == date(2026, 10, 8)


def test_onbruikbaar_serienummer_wordt_geen_datum():
    assert excel_to_date(None) is None
    assert excel_to_date("geen-datum") is None
    assert excel_to_date(-1) is None


def test_week_53_van_2020_loopt_door_in_januari():
    monday, sunday = iso_week_days(2020, 53)
    assert monday == date(2020, 12, 28)
    assert sunday == date(2021, 1, 3)
    assert date(2021, 1, 1).isocalendar()[:2] == (2020, 53)


def test_week_53_van_2026_en_het_weekjaar_niet_het_kalenderjaar():
    monday, sunday = iso_week_days(2026, 53)
    assert monday == date(2026, 12, 28)
    assert sunday == date(2027, 1, 3)
    assert date(2026, 12, 31).isocalendar()[:2] == (2026, 53)
    assert date(2027, 1, 1).isocalendar()[:2] == (2026, 53)
    weeks = weeks_in_range(date(2026, 12, 28), date(2027, 1, 3))
    assert weeks == [(2026, 53)]


def test_weken_in_bereik_zijn_uniek_en_oplopend():
    weeks = weeks_in_range(date(2026, 10, 1), date(2026, 10, 20))
    assert weeks == sorted(set(weeks))
    assert weeks[0] == date(2026, 10, 1).isocalendar()[:2]
    assert weeks[-1] == date(2026, 10, 20).isocalendar()[:2]


def test_bereik_dekt_twee_maanden_terug_en_vijf_weken_vooruit():
    first_day, last_day = range_around(date(2026, 10, 10))
    assert first_day == date(2026, 8, 1)
    assert last_day == date(2026, 11, 14)


def test_10_oktober_2026_raakt_week_46_die_dan_nog_niet_vol_is():
    """Vijf weken vooruit eindigt op 14 november, midden in week 46.

    Die week is 9 tot en met 15 november. Het weeknummer klopt; MyManus
    heeft het rooster dan vaak nog niet. Dat is geen rekenfout.
    """
    _first_day, last_day = range_around(date(2026, 10, 10))
    weeks = weeks_in_range(date(2026, 8, 1), last_day)
    assert weeks[-1] == (2026, 46)
    monday, sunday = iso_week_days(2026, 46)
    assert (monday, sunday) == (date(2026, 11, 9), date(2026, 11, 15))
    assert monday <= last_day < sunday


def test_feestdagen_volgen_pasen_koningsdag_en_het_lustrum():
    assert easter(2026) == date(2026, 4, 5)
    assert easter(2024) == date(2024, 3, 31)
    days_2026 = holidays(2026)
    assert date(2026, 4, 6) in days_2026
    assert date(2026, 5, 14) in days_2026
    assert date(2026, 5, 24) in days_2026
    assert date(2026, 5, 25) in days_2026
    assert date(2026, 4, 27) in days_2026
    assert date(2026, 4, 26) not in days_2026
    assert date(2026, 5, 5) not in days_2026
    # 27 april 2025 viel op een zondag, dus Koningsdag was de zaterdag ervoor.
    assert date(2025, 4, 26) in holidays(2025)
    assert date(2025, 4, 27) not in holidays(2025)
    assert date(2025, 5, 5) in holidays(2025)
    assert date(2030, 5, 5) in holidays(2030)
    assert date(2024, 5, 5) not in holidays(2024)
