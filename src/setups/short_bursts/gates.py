"""Gate-input columns for the Short Bursts setup, L1 only (docs/Short_Bursts_L1_Spec.md).
Composes the shared primitives in src/data_engine.py (stochastic/resample_ohlcv/atr) with
this setup's own thresholds (the config block below) into the columns rules_engine.py
reads. Self-contained: nothing is imported from the Momentum Continuation package, whose
weekly-completeness rule (a week is complete on its Friday) deliberately differs from the
one here (a week is complete once its last trading day has closed).

Input is the pristine per-ticker base frame; the output is that frame cut down to completed
sessions of the last SB_HISTORY_MONTHS months, with sb_* columns. A partial last daily bar
is dropped here, so nothing downstream can ever read one.
"""

from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from src.data_engine import atr, macd_hist, resample_ohlcv, stochastic
from src.nyse_calendar import is_trading_day, last_trading_day_of_week

# --- Config - every value tunable here, no code change needed elsewhere ---

SB_HISTORY_MONTHS = 15  # the spec's "most recent 12-15 months" of the shared fetch
SB_STOCH = (7, 3, 3)  # daily and weekly Stochastic (R4, 2026-12-17: K period 14 -> 7): (K period, K smoothing, D smoothing)
SB_MIN_WEEKS = 30  # fewer completed weekly bars -> NOT_EVALUABLE

# L1 level gates (change note R1, 2026-12-09). These four and the turn below must all hold for PASS.
SB_WEEKLY_D_MAX = 50  # rule 1: weekly D below this on the last completed week
SB_ATR_PCT_MIN = 3.0  # rule 2: ATR% (Wilder ATR14 / close, in percent) at or above this
SB_BELOW_EMA21_MIN_PCT = 6.0  # rule 3: close at least this many percent below EMA21
SB_DAILY_K_MAX = 50  # rule 4: daily K below this

# L1 rule 5: the stochastic turn on today's completed bars (change note R2, 2026-12-14). L1L2 R4 (2026-12-20) removed
# the minimum rise (was SB_L1_TURN_RISE_MIN_PTS 2.0): any strict rise in K is a "rise". Deceleration is unchanged.
SB_L1_TURN_TIMEFRAMES = "both"  # "both": daily AND weekly must turn; "either": one is enough
SB_L1_TURN_DECEL_RATIO = 0.5  # "decel": the last change is at least this much smaller than the decline before it
SB_L1_TURN_DECEL_MIN_PRIOR_PTS = 1.0  # ...which must itself have been a fall of at least this many points
SB_L1_DAILY_RISE_FIRST_UP_ONLY = True  # R5 (2026-12-21): a DAILY rise counts on the first up day only (K[t-1] <= K[t-2]); weekly is unchanged
SB_L1_TURN_DECIMALS = 6  # K changes are rounded to this before comparing, so a flat K that differs by float noise is not a rise
assert SB_L1_TURN_TIMEFRAMES in ("both", "either")

# L1 rule 6 (L1L2 R4): the weekly MACD histogram veto - blocks when H[W1] < H[W2] and H[W1] < 0 on completed weeks
SB_L1_WEEKLY_MACD_VETO = True

# L1L2 R4: EMA confluence - the close within the proximity band of a daily AND a weekly EMA (names as in ema_proximity_emas)
SB_EMA_CONFLUENCE_DAILY = ("daily_ema50", "daily_ema200")
SB_EMA_CONFLUENCE_WEEKLY = ("weekly_ema50", "weekly_ema200")

# Capitulation tag (not a veto) and the logged stretch tier (not a gate)
SB_ROC_SESSIONS = 5
SB_ROC_CAPITULATION_PCT = -15.0  # tagged at or below this many percent over SB_ROC_SESSIONS
SB_ROC_TOLERANCE_PCT = 1e-9  # so a move of exactly -15% still tags despite float rounding
SB_TIER_A_BELOW_EMA21_PCT = 8.0  # tier A: at least this far below EMA21, or capitulation; else tier B

# Logged only
SB_EMA_SPANS = (21, 50, 200)
SB_ATR_N = 14

# L2 confirmation: seller exhaustion (change note L2 R2, 2026-12-14; a fourth bucket, the weekly MACD histogram, in R3 below)
SB_L2_VOL_LOOKBACK = 20  # sessions searched for down days
SB_L2_VOL_RECENT_N = 3  # the most recent down days, compared with all down days in the window
SB_L2_VOL_THRESHOLD = 0.70  # volume passes at or below this ratio (inclusive)
SB_L2_VOL_MIN_DOWN_DAYS = 4  # fewer down days in the window -> not evaluable
SB_L2_VOL_MIN_RECENT = 2  # fewer recent down days than this -> not evaluable
SB_L2_RANGE_SHORT_N = 3  # sessions whose mean true range is compared with ATR14
SB_L2_RANGE_THRESHOLD = 0.70  # range passes at or below this ratio (inclusive)
SB_L2_CPR_N = 3  # sessions whose close position in the day's range is averaged
SB_L2_CPR_THRESHOLD = 0.45  # close position passes at or above this (inclusive)
SB_L2_FLAT_BAR_CPR = 0.5  # the close position of a bar with High == Low
SB_L2_EXHAUST_MODE = "or"  # "or": any bucket passes L2; "2of3": two of them; "and": all of them (four since R3)
SB_L2_LOG_DECIMALS = 4  # the three ratios are logged to this many decimals
assert SB_L2_EXHAUST_MODE in ("or", "2of3", "and")

# L1 R3 (change note 2026-12-16): Max Stretch Carry (rule 1) and EMA Proximity Path B (rule 2)
SB_L1_STRETCH_CARRY_SESSIONS = 10  # the peak below-EMA21 stretch over this many completed sessions (tonight included)
SB_L1_EMA_PROXIMITY_PCT = 3.0  # Path B (R5: EMA as support for a bounce): the pullback low within +/- this percent of the EMA, and
#                                the close at or above it and no more than this percent above it (both inclusive)
SB_L1_EMA_TOUCH_SESSIONS = 5  # R5: the pullback low is the lowest Low of this many completed sessions, tonight included (a tie goes to the more recent)
SB_L1_EMA_FROM_ABOVE_SESSIONS = 10  # R5: at least one close above the EMA in this many sessions before the pullback-low session
SB_WEEKLY_EMA_SPANS = (50, 200)  # weekly EMAs Path B reads; the daily 50 and 200 come from SB_EMA_SPANS

# L2 R3: the 4th exhaustion bucket, weekly MACD histogram contraction (rule 3)
SB_L2_MACD_PARAMS = (12, 26, 9)  # weekly MACD (fast, slow, signal)
SB_L2_MACD_HIST_WEEKS = 3  # completed weeks of histogram bars that must each be strictly less negative than the last
# Fewer completed weekly closes than the slow EMA plus the signal EMA plus the extra weeks compared -> not evaluable
SB_L2_MACD_MIN_WEEKS = SB_L2_MACD_PARAMS[1] + SB_L2_MACD_PARAMS[2] - 1 + (SB_L2_MACD_HIST_WEEKS - 1)
assert SB_L2_MACD_HIST_WEEKS == 3  # the sb_macd_h1..h3 columns and the pass rule are written for three weeks

SB_PRICE_TOLERANCE = 1e-9  # so a value exactly on a boundary lands on the right side despite float rounding

# Market regime (one market-wide input to combine): QQQ at least this many percent below its EMA21
SB_REGIME_SYMBOL = "QQQ"
SB_REGIME_EMA_SPAN = 21
SB_QQQ_BELOW_EMA21_MIN_PCT = 2.0
SB_REGIME_FETCH_DAYS = 480  # calendar days of QQQ history requested (warm-up for the EMA)

# Completed daily bars: a row dated today (US/Eastern) counts only on a trading day, from the
# close plus this buffer on (Tiingo's end-of-day row can lag the bell). Earlier rows always count.
SB_MARKET_TZ = "America/New_York"
SB_CLOSE_HOUR_ET = 16
SB_CLOSE_MINUTE_ET = 0
SB_CLOSE_BUFFER_MIN = 30


def now_et() -> datetime:
    """The current time in US/Eastern. A function so tests can replace the clock; the zone
    lookup is lazy so merely importing this package never needs the tz database."""
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo(SB_MARKET_TZ))


def _naive_dates(series: pd.Series) -> pd.Series:
    """Session dates as naive midnight timestamps. Tiingo rows parse as UTC midnight, which
    already is the session date, so dropping the zone keeps it."""
    if getattr(series.dt, "tz", None) is not None:
        series = series.dt.tz_localize(None)
    return series.dt.normalize()


def completed_sessions(df: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """`df` without any row that is not a finished session as of `now` (US/Eastern; a naive
    `now` is read as Eastern). A row dated after today is dropped as well - never seen in
    practice, but it is not a completed session either."""
    today = pd.Timestamp(now.date())
    close_at = now.replace(
        hour=SB_CLOSE_HOUR_ET, minute=SB_CLOSE_MINUTE_ET, second=0, microsecond=0
    ) + timedelta(minutes=SB_CLOSE_BUFFER_MIN)
    today_done = is_trading_day(now.date()) and now >= close_at
    dates = _naive_dates(df["date"])
    return df[(dates < today) | ((dates == today) & today_done)]


def completed_weekly(df: pd.DataFrame) -> pd.DataFrame:
    """Weekly bars (W-FRI) of completed sessions, without the last one unless that week is
    done: its last trading day (per the NYSE calendar) has been seen. Every earlier bar is
    done by construction. `df` must already hold completed sessions only."""
    weekly = resample_ohlcv(df, "W-FRI")
    if weekly.empty:
        return weekly
    week_end = _naive_dates(weekly["date"]).iloc[-1].date()
    last_session = _naive_dates(df["date"]).iloc[-1].date()
    if last_session < last_trading_day_of_week(week_end):
        return weekly.iloc[:-1].reset_index(drop=True)
    return weekly


def _ema_distance_pct(close: pd.Series, span: int) -> float | None:
    """Percent distance of the last close from its EMA(span): negative when the close is
    below the EMA (the logged sb_dist_ema*_pct fields). None while there are fewer sessions
    than the span (not warmed up)."""
    if len(close) < span:
        return None
    ema = close.ewm(span=span, adjust=False).mean().iloc[-1]
    return float(100 * (close.iloc[-1] / ema - 1))


def _below_ema_pct(close: pd.Series, span: int) -> float | None:
    """The opposite sign: 100 * (EMA - close) / EMA, so POSITIVE means the close is below the
    EMA. This is what L1 rule 3 reads (below_ema21_pct). None while not warmed up."""
    if len(close) < span:
        return None
    ema = close.ewm(span=span, adjust=False).mean().iloc[-1]
    return float(100 * (ema - close.iloc[-1]) / ema)


def _peak_below_ema21_pct(close: pd.Series) -> float | None:
    """The largest below-EMA21 percent (positive = below) over the last SB_L1_STRETCH_CARRY_SESSIONS
    sessions, tonight's included; each session's EMA21 is the one as of that session. Sessions before
    the EMA is warmed up (fewer than 21 closes) do not count; None if none of them does."""
    span = 21
    ema = close.ewm(span=span, adjust=False).mean()
    below = (100 * (ema - close) / ema).iloc[span - 1:].iloc[-SB_L1_STRETCH_CARRY_SESSIONS:]
    return float(below.max()) if len(below) else None


def _pullback_low_pos(low: pd.Series) -> int:
    """Position (in `low`) of the lowest Low of the last SB_L1_EMA_TOUCH_SESSIONS sessions, tonight included.
    On a tie the more recent session wins."""
    window = low.to_numpy()[-SB_L1_EMA_TOUCH_SESSIONS:]
    return len(low) - 1 - int(np.argmin(window[::-1])) if len(window) else -1


def _from_above(close: pd.Series, ema: pd.Series, pos: int) -> bool | None:
    """R5 test 1: at least one close above the EMA in the SB_L1_EMA_FROM_ABOVE_SESSIONS sessions before
    session `pos`, each against that session's own EMA value in `ema`. None when those sessions do not all
    exist or the EMA is not warmed up for any of them (not enough history to run the test)."""
    start = pos - SB_L1_EMA_FROM_ABOVE_SESSIONS
    if start < 0:
        return None
    ema_before = ema.iloc[start:pos]
    if ema_before.isna().any():
        return None
    return bool((close.iloc[start:pos] > ema_before).any())


def ema_support_readings(close: pd.Series, low: pd.Series, ema: pd.Series) -> dict:
    """The R5 inputs for one EMA (the decision is rules_engine.ema_supports): `ema` is the EMA value each
    session is compared with, aligned to `close` and `low` (NaN where not computable; for a weekly EMA
    the same value on every row). Returns from_above (test 1) and low_dist_pct, the pullback low's percent
    distance from the EMA of its own session (positive above; None when not computable)."""
    pos = _pullback_low_pos(low)
    if pos < 0 or pd.isna(ema.iloc[pos]):
        return {"from_above": None, "low_dist_pct": None}
    return {
        "from_above": _from_above(close, ema, pos),
        "low_dist_pct": float(100 * (low.iloc[pos] / ema.iloc[pos] - 1)),
    }


def _daily_ema_series(close: pd.Series, span: int) -> pd.Series:
    """EMA(span) of every session, NaN until it is warmed up (span closes, as everywhere else)."""
    ema = close.ewm(span=span, adjust=False).mean()
    ema.iloc[:span - 1] = np.nan
    return ema


def _support_columns(df: pd.DataFrame, weekly_ema: dict) -> dict:
    """The R5 broadcast columns: the pullback low (and its date), and per EMA (names as in
    rules_engine.PROXIMITY_EMAS) sb_sup_<name>_from_above and sb_sup_<name>_low_dist_pct. `weekly_ema` maps
    each weekly span to tonight's weekly EMA (None when not computable)."""
    close, low = df["close"], df["low"]
    pos = _pullback_low_pos(low)
    out = {"sb_pullback_low": float(low.iloc[pos]), "sb_pullback_low_date": df["date"].iloc[pos].strftime("%Y-%m-%d")}
    series = {f"daily_ema{span}": _daily_ema_series(close, span) for span in (50, 200)}
    for span in SB_WEEKLY_EMA_SPANS:
        value = weekly_ema.get(span)
        series[f"weekly_ema{span}"] = pd.Series(np.nan if value is None else value, index=close.index)
    for name, ema in series.items():
        readings = ema_support_readings(close, low, ema)
        out[f"sb_sup_{name}_from_above"] = readings["from_above"]
        out[f"sb_sup_{name}_low_dist_pct"] = readings["low_dist_pct"]
    return out


def _weekly_readings(done: pd.DataFrame, close_now: float) -> dict:
    """The R3 weekly readings from every completed session fetched (not the 15-month cut, so the EMAs
    and the MACD are well warmed up): tonight's close against the weekly EMA50 and EMA200 as of the last
    completed week (percent, positive above; None when there are fewer completed weeks than the span),
    and the weekly MACD histogram of the last three completed weeks, newest first (None when there are
    fewer than SB_L2_MACD_MIN_WEEKS completed weekly closes)."""
    weekly = completed_weekly(done)
    closes = weekly["close"] if len(weekly) else pd.Series(dtype=float)
    out = {}
    for span in SB_WEEKLY_EMA_SPANS:
        ema = None if len(closes) < span else float(closes.ewm(span=span, adjust=False).mean().iloc[-1])
        out[f"sb_wk_ema{span}"] = ema
        out[f"sb_wk_ema{span}_dist_pct"] = None if ema is None else float(100 * (close_now / ema - 1))
    hist = [None] * SB_L2_MACD_HIST_WEEKS
    if len(closes) >= SB_L2_MACD_MIN_WEEKS:
        values = macd_hist(closes, *SB_L2_MACD_PARAMS)
        hist = [float(values.iloc[-back]) for back in range(1, SB_L2_MACD_HIST_WEEKS + 1)]
    out.update(sb_macd_h1=hist[0], sb_macd_h2=hist[1], sb_macd_h3=hist[2])
    return out


def add_short_bursts_indicators(df: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Completed sessions of the last SB_HISTORY_MONTHS months with: daily sb_k, sb_k_prev,
    sb_k_prev2, sb_roc_pct, sb_atr_pct, and - the same value on every row, only the last row is ever
    read - the weekly readings (sb_wk_k and the two weeks before it, sb_wk_k2 and sb_wk_k3; sb_wk_d,
    sb_wk_bars, sb_wk_last, and sb_wk_end, that week's last trading day), the EMA distances
    (sb_dist_ema*_pct, negative below the EMA), sb_below_ema21_pct (positive below) and
    sb_partial_dropped, and (R3) sb_peak_below_ema21_pct, the weekly EMA50/EMA200 distances
    (sb_wk_ema*_dist_pct; sb_wk_ema* are the EMA values) and the last three weekly MACD histogram bars (sb_macd_h1..h3, newest first; the veto reads h1 and h2), and (R5) the EMA-support inputs: sb_pullback_low (+ _date) and sb_sup_<ema>_from_above / _low_dist_pct for the four EMAs. Returns an empty frame when no completed session is left."""
    df = df.copy().sort_values("date").reset_index(drop=True)
    done = completed_sessions(df, now or now_et())
    partial_dropped = len(done) < len(df)
    if done.empty:
        return done.reset_index(drop=True)

    dates = _naive_dates(done["date"])
    start = dates.iloc[-1] - pd.DateOffset(months=SB_HISTORY_MONTHS)
    df = done[dates >= start].reset_index(drop=True)

    df["sb_k"], _d = stochastic(df, *SB_STOCH)
    df["sb_k_prev"] = df["sb_k"].shift(1)
    df["sb_k_prev2"] = df["sb_k"].shift(2)
    df["sb_roc_pct"] = 100 * (df["close"] / df["close"].shift(SB_ROC_SESSIONS) - 1)
    df["sb_atr_pct"] = 100 * atr(df, SB_ATR_N) / df["close"]

    weekly = completed_weekly(df)
    broadcast = {
        "sb_wk_bars": len(weekly), "sb_wk_k": None, "sb_wk_k2": None, "sb_wk_k3": None, "sb_wk_d": None,
        "sb_wk_last": None, "sb_wk_end": None,
    }
    if len(weekly):
        wk_k, wk_d = stochastic(weekly, *SB_STOCH)
        friday = _naive_dates(weekly["date"]).iloc[-1]
        broadcast.update(
            sb_wk_k=wk_k.iloc[-1], sb_wk_d=wk_d.iloc[-1], sb_wk_last=friday.strftime("%Y-%m-%d"),
            sb_wk_end=last_trading_day_of_week(friday.date()).isoformat(),
        )
        for back, name in ((2, "sb_wk_k2"), (3, "sb_wk_k3")):
            if len(wk_k) >= back:
                broadcast[name] = wk_k.iloc[-back]
    for span in SB_EMA_SPANS:
        broadcast[f"sb_dist_ema{span}_pct"] = _ema_distance_pct(df["close"], span)
    broadcast["sb_below_ema21_pct"] = _below_ema_pct(df["close"], 21)
    broadcast["sb_peak_below_ema21_pct"] = _peak_below_ema21_pct(df["close"])
    broadcast.update(_weekly_readings(done, float(df["close"].iloc[-1])))
    broadcast.update(_support_columns(df, {span: broadcast[f"sb_wk_ema{span}"] for span in SB_WEEKLY_EMA_SPANS}))
    broadcast["sb_partial_dropped"] = partial_dropped
    for key, value in broadcast.items():
        df[key] = value
    return df
