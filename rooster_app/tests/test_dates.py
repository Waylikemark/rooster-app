"""Day numbers and ISO weeks.

46303 is 10 October 2026. The Excel epoch of 30 December 1899 would make it 8 October;
the app follows the example and the weekdays in the schedule, not that common
explanation.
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


def test_46303_is_10_october_2026():
    assert excel_to_date(46303) == date(2026, 10, 10)
    assert date_to_excel(date(2026, 10, 10)) == 46303


def test_there_and_back_for_a_series_of_dates():
    day = date(2020, 12, 28)
    while day <= date(2027, 1, 10):
        assert excel_to_date(date_to_excel(day)) == day
        day += timedelta(days=17)


def test_the_excel_epoch_of_30_december_1899_is_two_days_off():
    assert date(1899, 12, 30) + timedelta(days=46303) == date(2026, 10, 8)


def test_an_unusable_serial_does_not_become_a_date():
    assert excel_to_date(None) is None
    assert excel_to_date("geen-datum") is None
    assert excel_to_date(-1) is None


def test_week_53_of_2020_runs_into_january():
    monday, sunday = iso_week_days(2020, 53)
    assert monday == date(2020, 12, 28)
    assert sunday == date(2021, 1, 3)
    assert date(2021, 1, 1).isocalendar()[:2] == (2020, 53)


def test_week_53_of_2026_and_the_week_year_not_the_calendar_year():
    monday, sunday = iso_week_days(2026, 53)
    assert monday == date(2026, 12, 28)
    assert sunday == date(2027, 1, 3)
    assert date(2026, 12, 31).isocalendar()[:2] == (2026, 53)
    assert date(2027, 1, 1).isocalendar()[:2] == (2026, 53)
    weeks = weeks_in_range(date(2026, 12, 28), date(2027, 1, 3))
    assert weeks == [(2026, 53)]


def test_weeks_in_range_are_unique_and_ascending():
    weeks = weeks_in_range(date(2026, 10, 1), date(2026, 10, 20))
    assert weeks == sorted(set(weeks))
    assert weeks[0] == date(2026, 10, 1).isocalendar()[:2]
    assert weeks[-1] == date(2026, 10, 20).isocalendar()[:2]


def test_the_range_covers_two_months_back_and_five_weeks_ahead():
    first_day, last_day = range_around(date(2026, 10, 10))
    assert first_day == date(2026, 8, 1)
    assert last_day == date(2026, 11, 14)


def test_10_october_2026_touches_week_46_which_is_not_complete_yet():
    """Five weeks ahead ends on 14 November, in the middle of week 46.

    That week runs from 9 to 15 November. The week number is right; MyManus often does
    not have the schedule yet. That is not a calculation error.
    """
    _first_day, last_day = range_around(date(2026, 10, 10))
    weeks = weeks_in_range(date(2026, 8, 1), last_day)
    assert weeks[-1] == (2026, 46)
    monday, sunday = iso_week_days(2026, 46)
    assert (monday, sunday) == (date(2026, 11, 9), date(2026, 11, 15))
    assert monday <= last_day < sunday


def test_holidays_follow_easter_kings_day_and_the_jubilee_year():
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
    # 27 April 2025 was a Sunday, so King's Day was the Saturday before.
    assert date(2025, 4, 26) in holidays(2025)
    assert date(2025, 4, 27) not in holidays(2025)
    assert date(2025, 5, 5) in holidays(2025)
    assert date(2030, 5, 5) in holidays(2030)
    assert date(2024, 5, 5) not in holidays(2024)
