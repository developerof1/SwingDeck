"""NYSE full-day closures, hand-coded (no dependency), for deciding whether a weekly bar is
complete: a week is complete once its last *trading* day has closed, so a Thursday completes
the week when Friday is a market holiday. Used by Short Bursts only; Momentum Continuation
keeps its own "Friday completes the week" rule and does not import this.

Covers the regular schedule (New Year's Day, MLK Day, Washington's Birthday, Good Friday,
Memorial Day, Juneteenth from 2022, Independence Day, Labor Day, Thanksgiving, Christmas)
with the exchange's weekend observance: a holiday on a Saturday closes the Friday before it
and one on a Sunday closes the Monday after - except New Year's Day on a Saturday, which does
not close the Friday (Dec 31). Early closes (day after Thanksgiving, Christmas Eve) are
ordinary trading days here: they still end the week's session list the same way.

Unscheduled closures cannot be derived from rules; they are listed in SPECIAL_CLOSURES and
must be added by hand when one happens. Until then a week that ended early on such a day is
treated as in progress until the next week's first session arrives, which is the safe side.
"""

from datetime import date, timedelta

# One-off closures (national days of mourning, disasters). Add new ones here.
SPECIAL_CLOSURES = frozenset({
    date(2025, 1, 9),  # National Day of Mourning for President Carter
})

JUNETEENTH_FIRST_YEAR = 2022

_MONDAY, _THURSDAY, _SATURDAY, _SUNDAY = 0, 3, 5, 6


def _easter(year: int) -> date:
    """Western Easter Sunday (anonymous Gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The n-th `weekday` of a month (n >= 1), or the last one when n == -1."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    next_month = date(year + (month == 12), month % 12 + 1, 1)
    last = next_month - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(holiday: date) -> date:
    """Saturday holidays close the Friday before, Sunday ones the Monday after."""
    if holiday.weekday() == _SATURDAY:
        return holiday - timedelta(days=1)
    if holiday.weekday() == _SUNDAY:
        return holiday + timedelta(days=1)
    return holiday


def nyse_holidays(year: int) -> frozenset[date]:
    """The scheduled full-day closures that fall in `year`, observance applied."""
    closed = {
        _nth_weekday(year, 1, _MONDAY, 3),    # Martin Luther King Jr. Day
        _nth_weekday(year, 2, _MONDAY, 3),    # Washington's Birthday
        _easter(year) - timedelta(days=2),    # Good Friday
        _nth_weekday(year, 5, _MONDAY, -1),   # Memorial Day
        _observed(date(year, 7, 4)),          # Independence Day
        _nth_weekday(year, 9, _MONDAY, 1),    # Labor Day
        _nth_weekday(year, 11, _THURSDAY, 4),  # Thanksgiving Day
        _observed(date(year, 12, 25)),        # Christmas Day
    }
    new_year = date(year, 1, 1)
    if new_year.weekday() != _SATURDAY:  # a Saturday New Year's Day closes nothing
        closed.add(_observed(new_year))
    if year >= JUNETEENTH_FIRST_YEAR:
        closed.add(_observed(date(year, 6, 19)))
    return frozenset(closed)


def is_trading_day(day: date) -> bool:
    return day.weekday() < 5 and day not in nyse_holidays(day.year) and day not in SPECIAL_CLOSURES


def last_trading_day_of_week(day: date) -> date:
    """The last trading day of the Monday-to-Friday week containing `day`: that week's
    Friday, or the closest earlier trading day when Friday is closed."""
    last = day + timedelta(days=4 - day.weekday())
    while not is_trading_day(last):
        last -= timedelta(days=1)
    return last
