"""Clock, calendar and price builders shared by the Short Bursts tests."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from src import nyse_calendar

ET = ZoneInfo("America/New_York")


def et(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=ET)


def trading_days(end: str, count: int) -> pd.DatetimeIndex:
    days, day = [], date.fromisoformat(end)
    while len(days) < count:
        if nyse_calendar.is_trading_day(day):
            days.append(day)
        day -= timedelta(days=1)
    return pd.DatetimeIndex(sorted(days))


def prices(closes, days, wick=0.01) -> pd.DataFrame:
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({
        "date": days, "open": closes, "high": closes * (1 + wick), "low": closes * (1 - wick),
        "close": closes, "volume": 1_000_000,
    })


def walk(count: int, seed: int, drift=0.0, sigma=0.015) -> np.ndarray:
    return 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(drift, sigma, count)))
