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
from zoneinfo import ZoneInfo

import pandas as pd

from src.data_engine import atr, resample_ohlcv, stochastic
from src.nyse_calendar import is_trading_day, last_trading_day_of_week

# --- Config - every value tunable here, no code change needed elsewhere ---

SB_HISTORY_MONTHS = 15  # the spec's "most recent 12-15 months" of the shared fetch
SB_STOCH = (14, 3, 3)  # daily and weekly Stochastic: (K period, K smoothing, D smoothing)
SB_MIN_WEEKS = 30  # fewer completed weekly bars -> NOT_EVALUABLE

# L1 gates (change note R1, 2026-12-09). All four must hold for PASS.
SB_WEEKLY_D_MAX = 50  # rule 1: weekly D below this on the last completed week
SB_ATR_PCT_MIN = 3.0  # rule 2: ATR% (Wilder ATR14 / close, in percent) at or above this
SB_BELOW_EMA21_MIN_PCT = 6.0  # rule 3: close at least this many percent below EMA21
SB_DAILY_K_MAX = 50  # rule 4: daily K below this (the turn condition is L3's, not L1's)

# Capitulation tag (not a veto) and the logged stretch tier (not a gate)
SB_ROC_SESSIONS = 5
SB_ROC_CAPITULATION_PCT = -15.0  # tagged at or below this many percent over SB_ROC_SESSIONS
SB_ROC_TOLERANCE_PCT = 1e-9  # so a move of exactly -15% still tags despite float rounding
SB_TIER_A_BELOW_EMA21_PCT = 8.0  # tier A: at least this far below EMA21, or capitulation; else tier B

# Logged only
SB_EMA_SPANS = (21, 50, 200)
SB_ATR_N = 14

# L2 confirmation: seller exhaustion (change note 2026-12-10, "L2 seller-exhaustion revision")
SB_K_RISE_MIN_PTS = 1.0  # a fire needs daily K up at least this many points on the session (inclusive)
SB_DECISIVE_LOW_ATR = 0.25  # a low is "decisive" when it undercuts the prior low by MORE than this many ATRs
SB_PRIOR_LOW_SESSIONS = 20  # the prior low is the lowest Low of this many sessions before the one judged
SB_EXH_LOOKBACK_SESSIONS = 3  # no decisive low on any of this many sessions, today included
SB_FLOOR_LEVEL = 20  # K and D both strictly below this on the fire day = a floor hook (graded Developing)
SB_BURST_LOW_LOOKBACK_SESSIONS = 5  # burst low: lowest Low of this many sessions up to the fire day
SB_L2_QUIET_SESSIONS = 5  # sessions without an L1 pass that end an unfired episode and allow a new arm day
SB_L2_LOOKBACK_SESSIONS = 60  # L1 is recomputed as of this many latest sessions (no look-ahead)

# Row lifecycle
SB_TARGET_PCT = 5.0  # the target is the confirm close plus this many percent
SB_ROW_VALID_SESSIONS = 5  # a flag stays on the board this many sessions after the fire day
SB_TERMINAL_DISPLAY_SESSIONS = 3  # then its end state stays visible for this many more
SB_PRICE_TOLERANCE = 1e-9  # so a value exactly on a boundary lands on the right side despite float rounding
assert SB_L2_LOOKBACK_SESSIONS >= SB_ROW_VALID_SESSIONS + SB_TERMINAL_DISPLAY_SESSIONS + SB_L2_QUIET_SESSIONS + 1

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


def add_short_bursts_indicators(df: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Completed sessions of the last SB_HISTORY_MONTHS months with: daily sb_k, sb_k_prev,
    sb_roc_pct, sb_atr_pct, and - the same value on every row, only the last row is ever
    read - the weekly readings (sb_wk_k, sb_wk_d, sb_wk_bars, sb_wk_last), the EMA distances
    (sb_dist_ema*_pct, negative below the EMA), sb_below_ema21_pct (positive below) and
    sb_partial_dropped. Returns an empty frame when no completed session is left."""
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
    df["sb_roc_pct"] = 100 * (df["close"] / df["close"].shift(SB_ROC_SESSIONS) - 1)
    df["sb_atr_pct"] = 100 * atr(df, SB_ATR_N) / df["close"]

    weekly = completed_weekly(df)
    broadcast = {"sb_wk_bars": len(weekly), "sb_wk_k": None, "sb_wk_d": None, "sb_wk_last": None}
    if len(weekly):
        wk_k, wk_d = stochastic(weekly, *SB_STOCH)
        broadcast.update(
            sb_wk_k=wk_k.iloc[-1], sb_wk_d=wk_d.iloc[-1],
            sb_wk_last=_naive_dates(weekly["date"]).iloc[-1].strftime("%Y-%m-%d"),
        )
    for span in SB_EMA_SPANS:
        broadcast[f"sb_dist_ema{span}_pct"] = _ema_distance_pct(df["close"], span)
    broadcast["sb_below_ema21_pct"] = _below_ema_pct(df["close"], 21)
    broadcast["sb_partial_dropped"] = partial_dropped
    for key, value in broadcast.items():
        df[key] = value
    return df


# L1's inputs as they stood on each of the last SB_L2_LOOKBACK_SESSIONS sessions (L2's input)
HISTORY_COLUMNS = (
    "sb_h_wk_bars", "sb_h_wk_d", "sb_h_atr_pct", "sb_h_below_ema21_pct", "sb_h_roc_pct", "sb_h_k",
)
_HISTORY_SOURCES = ("sb_wk_bars", "sb_wk_d", "sb_atr_pct", "sb_below_ema21_pct", "sb_roc_pct", "sb_k")


def prior_low(low: pd.Series) -> pd.Series:
    """For each session, the lowest Low of the SB_PRIOR_LOW_SESSIONS sessions before it - the session
    itself excluded. NaN until that many earlier sessions exist."""
    return low.shift(1).rolling(SB_PRIOR_LOW_SESSIONS).min()


def add_short_bursts_history(df: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """add_short_bursts_indicators plus, on each of the last SB_L2_LOOKBACK_SESSIONS rows, the L1
    inputs (sb_h_*) exactly as that session's own run would have seen them: the bars up to that
    session only, the last week counted only if it was complete by then. Nothing after a session
    leaks into its values, so an arm day is never moved back by later data. Earlier rows hold NaN.

    Also adds L2's own inputs on every row: daily sb_d, sb_atr (Wilder ATR14, in price) and
    sb_prior_low. All three only ever read a row and the rows before it. Everything else in the frame
    is the L1 output, unchanged."""
    now = now or now_et()
    out = add_short_bursts_indicators(df, now)
    if out.empty:
        return out
    n = len(out)
    first = max(0, n - SB_L2_LOOKBACK_SESSIONS)
    # The completed sessions with no history trim: a session's own run trimmed relative to that
    # session, so each prefix below is trimmed the same way (inside add_short_bursts_indicators).
    done = completed_sessions(df.sort_values("date").reset_index(drop=True), now)
    offset = len(done) - n  # rows of `done` before the first row of `out`
    last_date = _naive_dates(out["date"]).iloc[-1]
    # A clock two days past the newest bar, so every row of a prefix counts as a finished session.
    later = datetime(last_date.year, last_date.month, last_date.day, 12, tzinfo=ZoneInfo(SB_MARKET_TZ)) + timedelta(days=2)
    history = {name: [float("nan")] * n for name in HISTORY_COLUMNS}
    for i in range(first, n):
        # The newest session is the L1 output itself; an older one is recomputed on its prefix.
        asof = out.iloc[-1] if i == n - 1 else add_short_bursts_indicators(done.iloc[: offset + i + 1], later).iloc[-1]
        for name, source in zip(HISTORY_COLUMNS, _HISTORY_SOURCES):
            value = asof[source]
            history[name][i] = float("nan") if value is None else value
    for name, values in history.items():
        out[name] = pd.Series(values, index=out.index, dtype="float64")
    out["sb_d"] = stochastic(out, *SB_STOCH)[1]
    out["sb_atr"] = atr(out, SB_ATR_N)
    out["sb_prior_low"] = prior_low(out["low"])
    return out
