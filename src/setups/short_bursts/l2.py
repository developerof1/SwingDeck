"""Short Bursts L2, the confirmation (change note 2026-12-09, "L2 / combine / UI"). Pure logic, no
I/O: `df` is the frame from gates.add_short_bursts_history (completed sessions only), `l1_state` is
today's L1 result from rules_engine.evaluate_stock.

L1 says the name is oversold and stretched; L2 says the first sign of the turn - daily K rising -
showed up within SB_L2_WINDOW_SESSIONS sessions of L1 passing. The episode starts on an *arm day*
(L1 passes, and did not on any of the previous SB_L2_QUIET_SESSIONS sessions); L1 is judged on each
past session with only what existed then (the sb_h_* columns), so nothing is looked ahead. The
fire day is the first window session whose K is strictly above the previous session's. After a
fire the lifecycle (target / burst low / board lifetime) decides how long the flag stays up.

Sessions are counted as frame rows (completed sessions). L1's own logic is used as it is - the gate
functions are imported from rules_engine, never re-implemented - and L2 recomputes neither the
stretch tier nor the capitulation tag, it reads them from L1 as of each session.
"""

from dataclasses import dataclass

import pandas as pd

from src.setups.short_bursts.gates import (
    HISTORY_COLUMNS,
    SB_L2_LOOKBACK_SESSIONS,
    SB_L2_QUIET_SESSIONS,
    SB_L2_WINDOW_SESSIONS,
    SB_MIN_WEEKS,
    SB_PRICE_TOLERANCE,
    SB_ROW_VALID_SESSIONS,
    SB_TARGET_PCT,
)
from src.setups.short_bursts.rules_engine import (
    L1_NOT_EVALUABLE,
    L1_PASS,
    _atr_gate,
    _capitulation,
    _daily_gate,
    _finite,
    _stretch_gate,
    _stretch_tier,
    _weekly_gate,
)

L2_NOT_EVALUABLE = "NOT_EVALUABLE"
L2_NONE = "NONE"
L2_ARMED = "ARMED"
L2_CONFIRMED = "CONFIRMED"
L2_EXPIRED = "EXPIRED"
L2_INVALIDATED = "INVALIDATED"
L2_COMPLETED = "COMPLETED"
L2_LAPSED = "LAPSED"


@dataclass
class L2Result:
    state: str
    arm_date: str | None = None
    fire_date: str | None = None
    window_day_of_fire: int | None = None
    sessions_since_fire: int | None = None
    days_left: int | None = None  # ARMED only
    burst_low: float | None = None
    confirm_close: float | None = None
    target_price: float | None = None
    arm_tier: str | None = None
    capitulation_in_window: bool | None = None
    end_date: str | None = None  # the session the episode ended (EXPIRED/COMPLETED/INVALIDATED/LAPSED)
    sessions_fire_to_end: int | None = None
    # Row positions in the frame (not logged): where the regime is read for grading.
    arm_index: int | None = None
    fire_index: int | None = None
    today_index: int | None = None


def _l1_as_of(df: pd.DataFrame, first: int) -> tuple[dict, dict, dict]:
    """For each session position from `first` on: did L1 pass (as of then), was the capitulation
    tag set, and the stretch tier. A frame without the sb_h_* columns (a hand-built one) gives
    only its last row, from the L1 columns. Sessions that could not be evaluated (under
    SB_MIN_WEEKS weekly bars) count as not passed, as does anything missing."""
    n = len(df)
    has_history = all(column in df.columns for column in HISTORY_COLUMNS)
    passed, capitulation, tier = {}, {}, {}
    for i in range(first, n):
        row = df.iloc[i]
        if has_history:
            weeks, wk_d, atr_pct, below, roc, k = (row[c] for c in HISTORY_COLUMNS)
        elif i == n - 1:
            weeks, wk_d, atr_pct, below, roc, k = (
                row.get(c) for c in ("sb_wk_bars", "sb_wk_d", "sb_atr_pct", "sb_below_ema21_pct", "sb_roc_pct", "sb_k")
            )
        else:
            passed[i], capitulation[i], tier[i] = False, False, None
            continue
        evaluable = _finite(weeks) and weeks >= SB_MIN_WEEKS
        cap = bool(evaluable and _capitulation(roc))
        capitulation[i] = cap
        tier[i] = _stretch_tier(below, cap) if evaluable else None
        passed[i] = bool(
            evaluable and _weekly_gate(wk_d) and _atr_gate(atr_pct) and _stretch_gate(below) and _daily_gate(k)
        )
    return passed, capitulation, tier


def _day(df: pd.DataFrame, position: int) -> str:
    value = df["date"].iloc[position]
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else str(value)


def evaluate_l2(df: pd.DataFrame, l1_state: str) -> L2Result:
    """The L2 state for the last completed session of `df` (`t` below), with its episode fields."""
    if df.empty or l1_state == L1_NOT_EVALUABLE:
        return L2Result(state=L2_NOT_EVALUABLE)

    n = len(df)
    t = n - 1
    window, quiet, valid = SB_L2_WINDOW_SESSIONS, SB_L2_QUIET_SESSIONS, SB_ROW_VALID_SESSIONS
    first = max(0, n - SB_L2_LOOKBACK_SESSIONS)
    passed, capitulation, tier = _l1_as_of(df, first)

    # The live episode: the most recent arm day no older than the window plus the board lifetime.
    arm = next(
        (
            s for s in range(t, max(first, t - (window + valid)) - 1, -1)
            if passed.get(s) and not any(passed.get(j, False) for j in range(s - quiet, s))
        ),
        None,
    )
    if arm is None:
        return L2Result(state=L2_EXPIRED if l1_state == L1_PASS else L2_NONE, today_index=t)

    k = df["sb_k"].astype(float)
    rising = k > k.shift(1)  # NaN on either side compares False
    fire = next((f for f in range(arm, min(arm + window, t) + 1) if bool(rising.iloc[f])), None)

    result = L2Result(
        state=L2_ARMED, arm_date=_day(df, arm), arm_tier=tier.get(arm), arm_index=arm, today_index=t,
    )
    window_end = min(t, arm + window)
    result.capitulation_in_window = any(capitulation.get(j, False) for j in range(arm, (fire if fire is not None else window_end) + 1))

    if fire is None:
        if t <= arm + window:
            result.days_left = arm + window - t
        else:
            result.state = L2_EXPIRED
            result.end_date = _day(df, arm + window + 1)
        return result

    low, high, close = df["low"].astype(float), df["high"].astype(float), df["close"].astype(float)
    result.fire_index, result.fire_date = fire, _day(df, fire)
    result.window_day_of_fire = fire - arm
    result.sessions_since_fire = t - fire
    result.burst_low = float(low.iloc[arm : fire + 1].min())
    result.confirm_close = float(close.iloc[fire])
    result.target_price = result.confirm_close * (1 + SB_TARGET_PCT / 100)

    reached = next(
        (j for j in range(fire + 1, t + 1) if high.iloc[j] >= result.target_price - SB_PRICE_TOLERANCE), None
    )
    broke = next(
        (j for j in range(fire + 1, t + 1) if close.iloc[j] < result.burst_low - SB_PRICE_TOLERANCE), None
    )
    if reached is not None and (broke is None or reached <= broke):  # a same-session tie is COMPLETED
        result.state, end = L2_COMPLETED, reached
    elif broke is not None:
        result.state, end = L2_INVALIDATED, broke
    elif t - fire > valid:
        result.state, end = L2_LAPSED, fire + valid + 1
    else:
        result.state, end = L2_CONFIRMED, None
    if end is not None:
        result.end_date, result.sessions_fire_to_end = _day(df, end), end - fire
    return result
