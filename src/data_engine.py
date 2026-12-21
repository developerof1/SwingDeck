"""Shared OHLCV/indicator toolkit - the only things here are primitives more than one
setup could plausibly need: normalizing raw Tiingo rows, resampling to a higher
timeframe, and the handful of technical indicators (Stochastic, ATR, RSI, MACD) with
their periods as real parameters, not hardcoded. Each setup composes these with its own
periods/thresholds in its own package (see src/setups/momentum_continuation/gates.py) -
this file has no opinion on what any setup does with them.
"""

import pandas as pd


def to_dataframe(raw_prices: list[dict]) -> pd.DataFrame:
    """Normalize Tiingo's raw JSON rows into a sorted OHLCV DataFrame using adjusted prices.

    Tiingo's response includes both raw (open/high/low/close/volume) and
    adjusted (adjOpen/adjHigh/...) columns. We select only the adjusted ones
    *before* renaming - renaming in place would collide with the raw columns
    of the same target name and silently produce duplicate columns.
    """
    df = pd.DataFrame(raw_prices)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    df = df[["date", "adjOpen", "adjHigh", "adjLow", "adjClose", "adjVolume"]]
    return df.rename(
        columns={
            "adjOpen": "open",
            "adjHigh": "high",
            "adjLow": "low",
            "adjClose": "close",
            "adjVolume": "volume",
        }
    )


def stochastic(df: pd.DataFrame, k_period: int, k_smooth: int, d_smooth: int) -> tuple[pd.Series, pd.Series]:
    """Stochastic %K/%D, periods as required parameters (no defaults, so no caller can pick
    up a period it did not choose) - each setup passes its own, e.g. stochastic(df, 7, 3, 3)
    from its config constant (SB_STOCH_DAILY_PERIOD / SB_STOCH_WEEKLY_PERIOD, MC_STOCH), without touching any other caller's
    periods. Shared across the daily series and, resampled, the weekly/monthly
    series, so every timeframe agrees on the formula."""
    low = df["low"].rolling(k_period).min()
    high = df["high"].rolling(k_period).max()
    raw_k = 100 * (df["close"] - low) / (high - low)
    k = raw_k.rolling(k_smooth).mean()
    d = k.rolling(d_smooth).mean()
    return k, d


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """Average True Range, Wilder's RMA smoothing (ewm(alpha=1/n, adjust=False)) to match
    TradingView's default ATR. TR = max(H-L, |H-prevC|, |L-prevC|)."""
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def rsi(series: pd.Series, n: int = 14) -> pd.Series:
    """Wilder RSI: up/down moves each smoothed with the same Wilder RMA as atr() above,
    so both match TradingView's default RSI rather than a plain SMA-based variant."""
    diff = series.diff()
    up = diff.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    down = (-diff.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / down
    return 100 - 100 / (1 + rs)


def macd_line(series: pd.Series, fast: int = 12, slow: int = 26) -> pd.Series:
    """MACD line: EMA(fast) - EMA(slow), both ewm(adjust=False)."""
    return series.ewm(span=fast, adjust=False).mean() - series.ewm(span=slow, adjust=False).mean()


def macd_hist(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.Series:
    """MACD histogram: macd = macd_line(fast, slow); signal = EMA(signal) of macd;
    hist = macd - signal. All EMAs ewm(adjust=False), matching TradingView's default."""
    macd = macd_line(series, fast, slow)
    signal_line = macd.ewm(span=signal, adjust=False).mean()
    return macd - signal_line


def resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Resample daily OHLCV to a higher timeframe (e.g. "W-FRI", "ME"). The bin
    containing today's date is necessarily partial/in-progress if today isn't that bin's
    period-end - callers that need "completed bars only" must exclude it themselves
    (see gates.py's weekly-bar-completeness check), this function just aggregates
    whatever sessions exist in each bin."""
    agg = df.set_index("date").resample(rule).agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    return agg.dropna(subset=["close"]).reset_index()
