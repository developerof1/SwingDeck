"""The market regime for Short Bursts' combine step: how far QQQ's close sits below its EMA21 on
each session (positive = below, the same sign as L1's below_ema21_pct). One market-wide input,
not a per-name layer.

QQQ is in no watchlist, so the data is fetched here, lazily: the first Short Bursts evaluation in
a process (one refresh-job run) pulls QQQ once through the shared Tiingo client and every later
ticker in that run reuses it - one extra Tiingo call per run that evaluates anything, and
scripts/refresh_job.py is not involved. A failed fetch is remembered for the rest of the process
(no retrying once per ticker) and leaves the regime empty, which combine grades as "not weak".
"""

from datetime import date, timedelta

import pandas as pd

from src.data_engine import to_dataframe
from src.providers import tiingo_provider
from src.setups.short_bursts.gates import (
    SB_REGIME_EMA_SPAN,
    SB_REGIME_FETCH_DAYS,
    SB_REGIME_SYMBOL,
    _naive_dates,
    completed_sessions,
    now_et,
)

# Replaceable, so tests never reach the network.
fetch_prices = tiingo_provider.fetch_daily_prices

_cache: dict = {}


def reset_cache() -> None:
    _cache.clear()


def below_ema21_by_session(closes: pd.Series, dates: pd.Series) -> dict[str, float]:
    """{ISO session date: percent the close is below its EMA(SB_REGIME_EMA_SPAN)}, for every
    session with a full span of history behind it. The EMA at a session depends only on earlier
    closes, so each value is what that session's own run would have seen."""
    ema = closes.ewm(span=SB_REGIME_EMA_SPAN, adjust=False).mean()
    below = 100 * (ema - closes) / ema
    out = {}
    for position, (day, value) in enumerate(zip(dates, below)):
        if position + 1 >= SB_REGIME_EMA_SPAN and pd.notna(value):
            out[day.strftime("%Y-%m-%d")] = float(value)
    return out


def regime_by_session() -> dict[str, float]:
    """QQQ's below-EMA21 percent by ISO session date, fetched once per process; {} when the
    fetch (or its parsing) failed. Completed sessions only, same rule as the stocks'."""
    if "regime" in _cache:
        return _cache["regime"]
    regime: dict[str, float] = {}
    try:
        start = (date.today() - timedelta(days=SB_REGIME_FETCH_DAYS)).isoformat()
        frame = to_dataframe(fetch_prices(SB_REGIME_SYMBOL, start)).sort_values("date").reset_index(drop=True)
        done = completed_sessions(frame, now_et()).reset_index(drop=True)
        regime = below_ema21_by_session(done["close"], _naive_dates(done["date"]))
    except Exception as exc:  # noqa: BLE001 - a missing regime must never stop a stock's evaluation
        print(f"  WARNING [short_bursts] {SB_REGIME_SYMBOL} regime unavailable ({exc}); graded as not weak.")
    _cache["regime"] = regime
    return regime


def attach_regime(df: pd.DataFrame) -> pd.DataFrame:
    """`df` with sb_qqq_below_ema21_pct on every row: the regime on that row's session, NaN where
    QQQ has no bar for it (missing or stale) - which combine treats as unknown."""
    if df.empty:
        return df
    regime = regime_by_session()
    days = _naive_dates(df["date"]).dt.strftime("%Y-%m-%d")
    df["sb_qqq_below_ema21_pct"] = pd.Series([regime.get(day) for day in days], index=df.index, dtype="float64")
    return df
