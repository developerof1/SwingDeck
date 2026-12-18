"""Gate-input columns for the Momentum Continuation setup (docs/Momentum Continuation -
V2 Logic Improvement Specs.md, Part A). Composes the shared primitives in
src/data_engine.py (stochastic/resample_ohlcv/atr/rsi/macd_line/macd_hist) with this
setup's own periods/thresholds (the config block below) into the columns rules_engine.py
reads to decide L1/L2/L3. Self-contained: only data_engine's shared math helpers are
reused, no column names or state leak in from the archived V1 engine.
"""

import numpy as np
import pandas as pd

from src.data_engine import atr, macd_hist, macd_line, resample_ohlcv, rsi, stochastic

# --- Config (Part A §1) - every value tunable here, no code change needed elsewhere ---

L1_EMA_WEEKS = 50
L1_LOOKBACK_WEEKS = 4
L1_MIN_WEEKS = 54

# Round 1 (change note 2026-11-18). All provisional.
# L1-R2 second pass route: weekly close above EMA50 and EMA(L1_R2_EMA_WEEKS), with that
# EMA higher than L1_R2_RISE_WEEKS ago.
L1_R2_EMA_WEEKS = 21
L1_R2_RISE_WEEKS = 2
# L1-R1 breakdown cut: monthly stoch rolled over from overbought (K < D and max D over the
# last L1_R1_MONTHS completed months >= L1_R1_OVERBOUGHT; Round 2 - was max K) AND weekly
# close below EMA(L1_R1_EMA_WEEKS) for L1_R1_BELOW_WEEKS consecutive completed weeks.
L1_R1_OVERBOUGHT = 80
L1_R1_MONTHS = 4
L1_R1_BELOW_WEEKS = 2
L1_R1_EMA_WEEKS = 21
# L1-R5 sideways cut (Round 2 tuning, change note 2026-11-30). Provisional. L1 fails when
# the weekly close crossed the weekly EMA50, either way, L1_SIDE_CROSSES or more times
# within the last L1_SIDE_WEEKS completed weeks.
L1_SIDE_WEEKS = 13
L1_SIDE_CROSSES = 4

# Indicator settings (Part A §3). One stochastic (K period, K smoothing, D smoothing) for every timeframe -
# monthly (L1-R1), weekly (L2/L3) and daily (L3-R6, logged only) - as Short Bursts' SB_STOCH (R5, 2026-12-17: 14 -> 7).
MC_STOCH = (7, 3, 3)
WEEKLY_RSI_N = 14
WEEKLY_MACD = (12, 26, 9)

# L2 "confirmed pullback" (Round 2, change note 2026-11-24; drives status since the L3
# part). All provisional. ATR is atr_14, the Wilder ATR over L2_ATR_N sessions.
L2_ATR_N = 14
# L2-R1 pullback: Close at least L2_PB_ATR_K ATRs below the highest close of the last
# L2_PB_LOOKBACK sessions, on any of the last L2_PB_MEMORY sessions.
L2_PB_LOOKBACK = 30
L2_PB_ATR_K = 3.5
L2_PB_MEMORY = 5
# L2-R2 support zones: swing lows confirmed by L2_SUP_PIVOT_BARS sessions each side,
# within L2_SUP_LOOKBACK sessions, grouped when neighbouring prices are no more than
# L2_SUP_CLUSTER_ATR ATRs apart, each group padded by L2_SUP_PAD_ATR ATRs.
L2_SUP_PIVOT_BARS = 5
L2_SUP_LOOKBACK = 250
L2_SUP_CLUSTER_ATR = 0.5
L2_SUP_PAD_ATR = 0.25
L2_SUP_MIN_TOUCHES = 2
# L2-R3: a touch is cancelled by a close this many ATRs below its zone's bottom, and
# otherwise confirms for L2_CONFIRM_SESSIONS sessions (touch day included).
L2_SUP_CANCEL_ATR = 1.0
L2_CONFIRM_SESSIONS = 5
L2_MIN_SESSIONS = 260

# L3 (Round 2, change note 2026-11-30). All provisional.
# L3-R1 anchor: the weekly %K turning from at or below L3_K_CEIL, valid for
# L3_VALID_SESSIONS sessions (today included).
L3_K_CEIL = 50
L3_VALID_SESSIONS = 5
# L3-R1 TURNED exit: the share of the turn leg (from the bar before's %K up to %K on the
# firing session) that weekly %K may give back. A TURNED anchor ends once more is gone.
L3_GIVEBACK = 0.5
# L3-R3 RSI regime: weekly RSI held at or above a floor since the pullback's reference
# high (searched over L3_PB_LOOKBACK sessions). The lower floor applies only while the
# weekly MACD line is more than L3_MACD_FLOOR_PCT percent of the weekly close.
L3_RSI_FLOOR_UP = 40
L3_RSI_FLOOR_OTHER = 50
L3_MACD_FLOOR_PCT = 1.0
L3_PB_LOOKBACK = 30
# L3-R2 / L3-R3 valleys are searched in the last L3_VALLEY_WEEKS weekly bars.
L3_VALLEY_WEEKS = 26
# L3-R5 score: anchor base plus one weight per bonus.
L3_W_TURNED = 2
L3_W_TURNING = 1
L3_W_STRONG = 1
L3_W_RSI = 1
L3_W_MONTHLY = 1
L3_MIN_WEEKS = 54

# MACD_HIST_STEADY_DECLINE badge ("MACD TURNING"): number of trailing completed weekly
# bars that must show a shrinking red histogram - see _l3_weekly_columns below and
# rules_engine._macd_hist_steady_decline. Purely informational, no score weight.
MACD_STEADY_WEEKS = 3


def _weekly_series(df: pd.DataFrame) -> pd.DataFrame:
    """The full weekly series, last row included even if it's only Monday - that row IS
    the spec's "current weekly bar" (Monday open through today's close), used as-is by
    L3. A weekly bar is complete once the last session of that week has closed; for today
    this checks only the common case (a Friday, see _is_friday) and intentionally does not
    special-case holiday-shortened weeks (e.g. a Wednesday pre-Thanksgiving close) - such a
    week is treated as "still in progress" one or two sessions longer than strictly
    necessary, then resolves itself once the following week's first session pushes it off
    the "last row" position. Flagged per the spec's own ask (§12) to surface ambiguity
    rather than guess at a holiday calendar."""
    return resample_ohlcv(df, "W-FRI")


def _is_friday(date: pd.Timestamp) -> bool:
    return date.weekday() == 4


def _week_label(date: pd.Timestamp) -> pd.Timestamp:
    """The Friday that labels this date's weekly bar in _weekly_series."""
    return date.normalize() + pd.Timedelta(days=(4 - date.weekday()) % 7)


def _completed_weekly(df: pd.DataFrame, weekly: pd.DataFrame) -> pd.DataFrame:
    """weekly, minus the in-progress last bar - unless today's session is itself a
    Friday, in which case that bar is already complete (see _weekly_series)."""
    return weekly if _is_friday(df["date"].iloc[-1]) else weekly.iloc[:-1]


def _completed_month_stoch(df: pd.DataFrame, completed: pd.DataFrame) -> tuple[pd.Series, pd.Series] | None:
    """Monthly (%K, %D) on completed calendar months only: months that ended before the
    month of the last completed weekly bar's date (so a month still in progress - or the
    month that bar itself falls in - never feeds it). Shared by L1-R1 and L3-R4. None if
    there is no such month."""
    month_start = completed["date"].iloc[-1].replace(day=1).normalize()
    prior = df[df["date"] < month_start]
    if prior.empty:
        return None
    return stochastic(resample_ohlcv(prior, "ME"), *MC_STOCH)


def _monthly_stoch_columns(df: pd.DataFrame, completed: pd.DataFrame) -> dict:
    """The latest completed month's Stochastic readings (see _completed_month_stoch).
    mo_Dmax4 (what L1-R1 reads, Round 2) is the highest D over the last L1_R1_MONTHS
    completed months, taken over whichever of those D values exist - D is a 3-month average
    of K, so it only starts at month 18 and a name with 18-20 months has fewer than
    L1_R1_MONTHS of them. mo_Kmax4 (the Round 1 K-based reading, logged only for
    l1_mroll_k) keeps its original all-months-present rule. All None when the latest K or D
    doesn't exist (fewer than 18 completed months): L1-R1 can then never fire, which is the
    "False if not computable" rule."""
    empty = {"mo_K": None, "mo_D": None, "mo_Kmax4": None, "mo_Dmax4": None}
    stoch = _completed_month_stoch(df, completed)
    if stoch is None:
        return empty
    k, d = stoch
    if pd.isna(k.iloc[-1]) or pd.isna(d.iloc[-1]):
        return empty
    k_tail = k.iloc[-L1_R1_MONTHS:]
    k_max = k_tail.max() if len(k_tail) == L1_R1_MONTHS and not k_tail.isna().any() else None
    return {
        "mo_K": k.iloc[-1], "mo_D": d.iloc[-1], "mo_Kmax4": k_max,
        "mo_Dmax4": d.iloc[-L1_R1_MONTHS:].max(),
    }


def _l3_monthly_prev_columns(df: pd.DataFrame, weekly: pd.DataFrame) -> dict:
    """L3-R4's "previous completed month" readings, from the same series as L1-R1."""
    completed = _completed_weekly(df, weekly)
    stoch = _completed_month_stoch(df, completed) if len(completed) >= L3_MIN_WEEKS else None
    if stoch is None or len(stoch[0]) < 2:
        return {"mo_K_prev": None, "mo_D_prev": None}
    k, d = stoch
    return {"mo_K_prev": k.iloc[-2], "mo_D_prev": d.iloc[-2]}


def _l1_cross_count(diff: pd.Series) -> int:
    """L1-R5: how often the side of the EMA changed between neighbouring bars among the last
    L1_SIDE_WEEKS of `diff` (weekly close minus that week's own EMA50, completed weeks,
    oldest first). An exact touch (0) keeps the previous week's side, so it is never a
    cross; weeks before the first non-zero diff have no side and count for nothing."""
    side = np.sign(diff).replace(0, np.nan).ffill().iloc[-L1_SIDE_WEEKS:]
    before = side.shift(1)
    return int(((side != before) & side.notna() & before.notna()).sum())


def _l1_columns(df: pd.DataFrame, weekly: pd.DataFrame) -> dict:
    completed = _completed_weekly(df, weekly)
    n = len(completed)
    if n < L1_MIN_WEEKS:
        return {
            "l1_ema50": None, "l1_ema50_4w_ago": None, "l1_completed_weeks": n,
            "l1_wclose": None, "wk_ema21": None, "wk_ema21_prior": None, "l1_below21_2w": False,
            "l1_cross13": None,
            "mo_K": None, "mo_D": None, "mo_Kmax4": None, "mo_Dmax4": None,
        }
    # EMA, not SMA: SMA50's week-over-week increment stays positive long after a sharp
    # reversal, until price drops below whatever closed 50 weeks ago - on a name like ARM
    # that pre-rally anchor sits far below the current price, so SMA50 structurally can't
    # catch the rollover within any reasonable timeframe. EMA50 weights recent closes far
    # more heavily and has no hard 50-bar cutoff, so it reflects the rollover instead.
    wclose = completed["close"]
    ema50 = wclose.ewm(span=L1_EMA_WEEKS, adjust=False).mean()
    # L1-R2's EMA21 (and its value L1_R2_RISE_WEEKS ago) and L1-R1's own EMA, kept as two
    # separately configured spans even though both default to 21.
    ema_r2 = wclose.ewm(span=L1_R2_EMA_WEEKS, adjust=False).mean()
    ema_r1 = wclose.ewm(span=L1_R1_EMA_WEEKS, adjust=False).mean()
    below = bool(all(wclose.iloc[-i] < ema_r1.iloc[-i] for i in range(1, L1_R1_BELOW_WEEKS + 1)))
    return {
        "l1_ema50": ema50.iloc[-1],
        "l1_ema50_4w_ago": ema50.iloc[-1 - L1_LOOKBACK_WEEKS] if n >= L1_EMA_WEEKS + L1_LOOKBACK_WEEKS else None,
        "l1_completed_weeks": n,
        "l1_wclose": wclose.iloc[-1],
        "wk_ema21": ema_r2.iloc[-1],
        "wk_ema21_prior": ema_r2.iloc[-1 - L1_R2_RISE_WEEKS],
        "l1_below21_2w": below,
        "l1_cross13": _l1_cross_count(wclose - ema50),
        **_monthly_stoch_columns(df, completed),
    }


def _l3_valleys(series: pd.Series) -> tuple[float | None, float | None]:
    """(valley_now, valley_prev): the values at the latest valley of a weekly series and at
    the one before it, searching the last L3_VALLEY_WEEKS bars (in-progress bar included).
    Bar i is a valley when x[i] < x[i-1] and x[i] <= x[i+1], both neighbours inside those
    bars - so neither the oldest of them nor the in-progress bar can be one, and the last
    completed bar uses the in-progress bar as its right neighbour."""
    x = series.iloc[-L3_VALLEY_WEEKS:].tolist()
    found = [x[i] for i in range(1, len(x) - 1) if x[i] < x[i - 1] and x[i] <= x[i + 1]]
    return (found[-1] if found else None), (found[-2] if len(found) >= 2 else None)


def _l3_week_end(dates: pd.Series, i: int) -> bool:
    """Whether session i was the last session of its week. A past session is read from the
    data (the next session sits in a later week, so holiday-shortened weeks count). Today
    counts only if it is a Friday: a Thursday before a holiday Friday is recognised from
    the next session on."""
    if i == len(dates) - 1:
        return _is_friday(dates.iloc[i])
    return _week_label(dates.iloc[i]) != _week_label(dates.iloc[i + 1])


def _l3_session_columns(df: pd.DataFrame, weekly: pd.DataFrame) -> dict[str, pd.Series]:
    """L3-R1/R2 inputs for the last L3_VALID_SESSIONS sessions (all rules_engine reads),
    each from the weekly series as it stood at that session's close, in-progress bar
    included: %K/%D and the bar before, the %K valleys, and whether the session ended its
    week. Recomputed every night, so nothing is stored between nights."""
    n = len(df)
    names = ("wk_s_k", "wk_s_k_prev", "wk_s_d", "wk_s_d_prev", "wk_s_kvalley_now", "wk_s_kvalley_prev")
    columns = {name: pd.Series(float("nan"), index=df.index) for name in names}
    week_end = pd.Series(False, index=df.index)
    for i in range(max(0, n - L3_VALID_SESSIONS), n):
        week_end.iloc[i] = _l3_week_end(df["date"], i)
        as_of = weekly if i == n - 1 else _weekly_series(df.iloc[: i + 1])
        if len(as_of) < 2:
            continue
        k, d = stochastic(as_of, *MC_STOCH)
        values = (k.iloc[-1], k.iloc[-2], d.iloc[-1], d.iloc[-2], *_l3_valleys(k))
        for name, value in zip(names, values):
            if value is not None:
                columns[name].iloc[i] = value
    return {**columns, "wk_s_week_end": week_end}


def _l3_pullback_rsi_min(df: pd.DataFrame, weekly: pd.DataFrame, weekly_rsi: pd.Series) -> float:
    """L3-R3: the lowest weekly RSI from the bar holding the pullback's reference high (the
    most recent session with the highest close of the last L3_PB_LOOKBACK) through the
    in-progress bar."""
    window = df.tail(L3_PB_LOOKBACK)
    high_dates = window.loc[window["close"] == window["close"].max(), "date"]
    return weekly_rsi[weekly["date"] >= _week_label(high_dates.iloc[-1])].min()


def _l3_weekly_columns(df: pd.DataFrame, weekly: pd.DataFrame) -> dict:
    """Today's weekly readings (same value on every row): the current (possibly
    in-progress) bar vs. the one before it - weekly.iloc[-1]/[-2], whether or not today is
    a Friday - plus L3-R3's MACD line and weekly close, pullback RSI minimum and RSI valleys.

    weekly_hist_t1..t{MACD_STEADY_WEEKS} are the MACD_HIST_STEADY_DECLINE badge's trailing
    completed-bar window (t1 = last completed bar, t2 the one before that, ...) - kept as
    individual scalar columns, not a list, since a list value would break the "same value
    on every row" broadcast add_continuation_indicators relies on. None until there's
    enough weekly history for the full window.
    """
    hist_cols = {f"weekly_hist_t{i}": None for i in range(1, MACD_STEADY_WEEKS + 1)}
    if len(weekly) < 3:
        return {
            "weekly_k_now": None, "weekly_k_prev": None,
            "weekly_rsi_now": None, "weekly_rsi_prev": None,
            "weekly_hist_now": None, **hist_cols,
            "wk_macd": None, "wk_close": None, "wk_rsi_pb_min": None,
            "wk_rsivalley_now": None, "wk_rsivalley_prev": None,
        }
    k, _d = stochastic(weekly, *MC_STOCH)
    weekly_rsi = rsi(weekly["close"], WEEKLY_RSI_N)
    weekly_hist = macd_hist(weekly["close"], *WEEKLY_MACD)
    if len(weekly) >= MACD_STEADY_WEEKS + 1:
        hist_cols = {f"weekly_hist_t{i}": weekly_hist.iloc[-1 - i] for i in range(1, MACD_STEADY_WEEKS + 1)}
    fast, slow, _signal = WEEKLY_MACD
    valley_now, valley_prev = _l3_valleys(weekly_rsi)
    return {
        "weekly_k_now": k.iloc[-1], "weekly_k_prev": k.iloc[-2],
        "weekly_rsi_now": weekly_rsi.iloc[-1], "weekly_rsi_prev": weekly_rsi.iloc[-2],
        "weekly_hist_now": weekly_hist.iloc[-1], **hist_cols,
        "wk_macd": macd_line(weekly["close"], fast, slow).iloc[-1],
        "wk_close": weekly["close"].iloc[-1],
        "wk_rsi_pb_min": _l3_pullback_rsi_min(df, weekly, weekly_rsi),
        "wk_rsivalley_now": valley_now, "wk_rsivalley_prev": valley_prev,
    }


def _l2_pullback(close: pd.Series, atr14: pd.Series) -> tuple[pd.Series, pd.Series, pd.Series]:
    """L2-R1: (ref_high, dip, pb_active) per session. ref_high is the highest close of the
    last L2_PB_LOOKBACK sessions, today included; a close exactly at the threshold is a dip."""
    ref_high = close.rolling(L2_PB_LOOKBACK).max()
    dip = close <= ref_high - L2_PB_ATR_K * atr14
    pb_active = dip.astype(int).rolling(L2_PB_MEMORY, min_periods=1).max().astype(bool)
    return ref_high, dip, pb_active


def _l2_pivot_lows(lows: list[float]) -> list[int]:
    """L2-R2 swing lows: indices whose Low is the lowest of the L2_SUP_PIVOT_BARS sessions
    each side. The right side must be complete; at the very start of the data the left side
    is whatever exists (build decision, so fixtures 3 and 4 hold). Of equal lows sharing a
    window only the earliest qualifying one counts. Each pivot depends only on data up to
    i + L2_SUP_PIVOT_BARS, so later sessions never repaint it."""
    bars = L2_SUP_PIVOT_BARS
    pivots: list[int] = []
    latest_at_price: dict[float, int] = {}  # low -> latest earlier qualifying index
    for i in range(len(lows) - bars):
        low = lows[i]
        if low != min(lows[max(0, i - bars) : i + bars + 1]):
            continue
        if low not in latest_at_price or i - latest_at_price[low] > bars:
            pivots.append(i)
        latest_at_price[low] = i
    return pivots


def _l2_usable_pivots(pivots: list[int], t: int) -> list[int]:
    """The pivots confirmed by session t and no older than L2_SUP_LOOKBACK sessions."""
    return [i for i in pivots if i + L2_SUP_PIVOT_BARS <= t and t - i <= L2_SUP_LOOKBACK]


def _l2_valid_zones(pivot_prices: list[float], atr_value: float) -> list[dict]:
    """Chain-links the pivot lows into price groups (a gap above L2_SUP_CLUSTER_ATR ATRs
    starts a new one) and returns the zones with at least L2_SUP_MIN_TOUCHES pivots,
    lowest first, each as {"bottom", "top", "touches"}."""
    groups: list[list[float]] = []
    for price in sorted(pivot_prices):
        if groups and price - groups[-1][-1] <= L2_SUP_CLUSTER_ATR * atr_value:
            groups[-1].append(price)
        else:
            groups.append([price])
    pad = L2_SUP_PAD_ATR * atr_value
    return [
        {"bottom": group[0] - pad, "top": group[-1] + pad, "touches": len(group)}
        for group in groups
        if len(group) >= L2_SUP_MIN_TOUCHES
    ]


def _l2_support_zone(zones: list[dict], low: float, close: float, pb_active: bool) -> dict | None:
    """The zone a session is "at support" on: during a pullback, the low reaches the zone and
    the close holds at or above its bottom. Lowest bottom wins; None if not at support."""
    if not pb_active:
        return None
    hits = [z for z in zones if low <= z["top"] and close >= z["bottom"]]
    return min(hits, key=lambda z: z["bottom"]) if hits else None


def _l2_columns(df: pd.DataFrame) -> dict[str, pd.Series]:
    """Per-session L2 inputs. Zones and touches are only built for the last
    L2_CONFIRM_SESSIONS sessions (all rules_engine reads), each as of its own session:
    pivots confirmed by then and that day's ATR. That keeps a touch's cancel level fixed
    from the touch day on without storing state between nights."""
    ref_high, dip, pb_active = _l2_pullback(df["close"], df["atr_14"])
    lows = df["low"].tolist()
    pivots = _l2_pivot_lows(lows)

    n_zones = pd.Series(0, index=df.index)
    at_support = pd.Series(False, index=df.index)
    bottom, top, touches, cancel = (pd.Series(float("nan"), index=df.index) for _ in range(4))
    for t in range(max(0, len(df) - L2_CONFIRM_SESSIONS), len(df)):
        atr_t = df["atr_14"].iloc[t]
        zones = _l2_valid_zones([lows[i] for i in _l2_usable_pivots(pivots, t)], atr_t)
        n_zones.iloc[t] = len(zones)
        zone = _l2_support_zone(zones, lows[t], df["close"].iloc[t], pb_active.iloc[t])
        if zone is None:
            continue
        at_support.iloc[t] = True
        bottom.iloc[t], top.iloc[t], touches.iloc[t] = zone["bottom"], zone["top"], zone["touches"]
        cancel.iloc[t] = zone["bottom"] - L2_SUP_CANCEL_ATR * atr_t

    return {
        "l2_ref_high": ref_high, "l2_dip": dip, "l2_pb_active": pb_active,
        "l2_n_valid_zones": n_zones, "l2_at_support": at_support,
        "l2_touch_bottom": bottom, "l2_touch_top": top, "l2_touch_count": touches,
        "l2_touch_cancel": cancel,
    }


def add_continuation_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Indicators for the Momentum Continuation setup: daily atr_14, the daily Stochastic
    (d_K/d_D, logged only), the per-session l2_* pullback/support columns, the per-session
    wk_s_* weekly-anchor columns, plus the weekly- and monthly-derived L1/L3 readings (same
    value on every row - only the latest row's is ever read, see
    rules_engine.evaluate_stock) and the MACD badge's inputs.
    """
    df = df.copy().sort_values("date").reset_index(drop=True)

    df["atr_14"] = atr(df, L2_ATR_N)
    df["d_K"], df["d_D"] = stochastic(df, *MC_STOCH)
    df["d_K_prev"] = df["d_K"].shift(1)
    df["d_D_prev"] = df["d_D"].shift(1)

    for key, series in _l2_columns(df).items():
        df[key] = series

    weekly = _weekly_series(df)
    for key, series in _l3_session_columns(df, weekly).items():
        df[key] = series
    broadcast = {
        **_l1_columns(df, weekly),
        **_l3_weekly_columns(df, weekly),
        **_l3_monthly_prev_columns(df, weekly),
    }
    for key, value in broadcast.items():
        df[key] = value

    return df
