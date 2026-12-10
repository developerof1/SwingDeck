"""The hand-coded NYSE closure calendar (src/nyse_calendar.py), checked against the exchange's
published holiday dates for 2025-2027 and the weekend-observance edge cases."""

from datetime import date

import pytest

from src.nyse_calendar import is_trading_day, last_trading_day_of_week, nyse_holidays

PUBLISHED = {
    2025: [
        (1, 1), (1, 20), (2, 17), (4, 18), (5, 26), (6, 19), (7, 4), (9, 1), (11, 27), (12, 25),
    ],
    2026: [
        (1, 1), (1, 19), (2, 16), (4, 3), (5, 25), (6, 19), (7, 3), (9, 7), (11, 26), (12, 25),
    ],
    2027: [
        (1, 1), (1, 18), (2, 15), (3, 26), (5, 31), (6, 18), (7, 5), (9, 6), (11, 25), (12, 24),
    ],
}


@pytest.mark.parametrize("year", sorted(PUBLISHED))
def test_scheduled_closures_match_the_published_dates(year):
    assert nyse_holidays(year) == {date(year, m, d) for m, d in PUBLISHED[year]}


def test_a_saturday_new_years_day_closes_nothing():
    assert date(2022, 1, 1).weekday() == 5
    assert is_trading_day(date(2021, 12, 31))
    assert date(2021, 12, 31) not in nyse_holidays(2021)


def test_a_sunday_holiday_closes_the_monday_after():
    assert date(2022, 12, 25).weekday() == 6
    assert not is_trading_day(date(2022, 12, 26))
    assert not is_trading_day(date(2022, 6, 20))  # Juneteenth 2022, first year, a Sunday


def test_juneteenth_is_not_a_holiday_before_2022():
    assert is_trading_day(date(2021, 6, 18))


def test_special_closure_is_not_a_trading_day():
    assert not is_trading_day(date(2025, 1, 9))


def test_weekends_are_not_trading_days():
    assert not is_trading_day(date(2026, 11, 28)) and not is_trading_day(date(2026, 11, 29))


@pytest.mark.parametrize(
    "day, expected",
    [
        (date(2026, 6, 15), date(2026, 6, 18)),   # Juneteenth, Friday the 19th, is closed
        (date(2026, 6, 19), date(2026, 6, 18)),   # asked on the holiday itself
        (date(2026, 4, 1), date(2026, 4, 2)),     # Good Friday
        (date(2026, 7, 1), date(2026, 7, 2)),     # July 4th is a Saturday, observed on Friday the 3rd
        (date(2026, 11, 24), date(2026, 11, 27)),  # Thanksgiving week: the Friday after still trades
        (date(2026, 6, 9), date(2026, 6, 12)),    # an ordinary week ends on its Friday
        (date(2026, 6, 13), date(2026, 6, 12)),   # a weekend belongs to the week before
    ],
)
def test_last_trading_day_of_week(day, expected):
    assert last_trading_day_of_week(day) == expected
