"""Frame and price builders shared by the Short Bursts L2 / combine / UI tests (see
tests/test_short_bursts_l2.py for the conventions: `s` the arm day, `f` the fire day, `t` the
evaluation session, `at(df, t, passes)` evaluating as of row t)."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from src import nyse_calendar
from src.setups.short_bursts.l2 import evaluate_l2
from src.setups.short_bursts.rules_engine import L1_FAIL, L1_PASS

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


def frame(
    n=15, passes=(), ks=None, lows=None, highs=None, closes=None, belows=None, rocs=None, ds=None, decisive=(),
) -> pd.DataFrame:
    """`n` completed sessions ending 2026-11-27. `passes` lists the row positions where L1 passes
    (as of that session); every other session fails the weekly gate. K defaults to a steady fall
    (no fire anywhere); price defaults to a flat 100 (low 99, high 101), so no target or burst-low
    event happens unless a fixture sets one. `belows`/`rocs`/`ds` map a position to a value; D is
    otherwise 40 (off the floor). `decisive` lists the positions that print a decisive new low: ATR
    is 4 everywhere and the prior low sits a full ATR above that session's Low, on every other
    session exactly at it - so a fixture can set any Low without creating a decisive one."""
    passes = set(passes)
    ks = list(ks) if ks is not None else [60.0 - 0.5 * i for i in range(n)]
    belows, rocs, ds = belows or {}, rocs or {}, ds or {}
    rows = []
    for i, day in enumerate(trading_days("2026-11-27", n)):
        close = (closes or {}).get(i, 100.0)
        rows.append({
            "date": day,
            "open": close,
            "high": (highs or {}).get(i, 101.0),
            "low": (lows or {}).get(i, 99.0),
            "close": close,
            "sb_k": ks[i],
            "sb_d": ds.get(i, 40.0),
            "sb_atr": 4.0,
            "sb_prior_low": (lows or {}).get(i, 99.0) + (4.0 if i in set(decisive) else 0.0),
            # L1's inputs as of this session. The daily-K input is kept apart from sb_k (the K
            # sequence under test) so a fixture can move K freely without changing L1's verdict.
            "sb_h_wk_bars": 40.0,
            "sb_h_wk_d": 20.0 if i in passes else 80.0,
            "sb_h_atr_pct": 4.0,
            "sb_h_below_ema21_pct": belows.get(i, 7.0),
            "sb_h_roc_pct": rocs.get(i, -2.0),
            "sb_h_k": 40.0,
        })
    return pd.DataFrame(rows)


def at(df: pd.DataFrame, t: int, passes) -> "L2":
    cut = df.iloc[: t + 1].reset_index(drop=True)
    return evaluate_l2(cut, L1_PASS if t in set(passes) else L1_FAIL)


def day(df: pd.DataFrame, i: int) -> str:
    return df["date"].iloc[i].strftime("%Y-%m-%d")


def prices(closes, days, wick=0.01) -> pd.DataFrame:
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({
        "date": days, "open": closes, "high": closes * (1 + wick), "low": closes * (1 - wick),
        "close": closes, "volume": 1_000_000,
    })


def walk(count: int, seed: int, drift=0.0, sigma=0.015) -> np.ndarray:
    return 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(drift, sigma, count)))
