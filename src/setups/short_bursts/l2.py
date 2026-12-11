"""Short Bursts L2, the confirmation: seller exhaustion (change note 2026-12-10). Pure logic, no
I/O: `df` is the frame from gates.add_short_bursts_history (completed sessions only), `l1_state` is
today's L1 result from rules_engine.evaluate_stock.

L1 says the name is oversold and stretched; L2 asks whether the selling has actually stopped. An
episode starts on an *arm day* (L1 passes, and did not on any of the previous SB_L2_QUIET_SESSIONS
sessions). It fires on the first session where L1 passes, daily K rose by at least
SB_K_RISE_MIN_PTS and there was no decisive new low in the last SB_EXH_LOOKBACK_SESSIONS sessions.
There is no time window: an unfired episode stays live until L1 has been absent for
SB_L2_QUIET_SESSIONS sessions in a row. One fire per episode. After a fire the lifecycle (target /
burst low / board lifetime) decides how long the flag stays up.

L1 is judged on each past session with only what existed then (the sb_h_* columns), and every other
input reads only a session and the ones before it, so nothing is looked ahead. Sessions are counted
as frame rows (completed sessions). L1's own logic is used as it is - the gate functions are imported
from rules_engine, never re-implemented - and L2 recomputes neither the stretch tier nor the
capitulation tag, it reads them from L1 as of each session.
"""

from dataclasses import dataclass

import pandas as pd

from src.setups.short_bursts.gates import (
    HISTORY_COLUMNS,
    SB_BURST_LOW_LOOKBACK_SESSIONS,
    SB_DECISIVE_LOW_ATR,
    SB_EXH_LOOKBACK_SESSIONS,
    SB_FLOOR_LEVEL,
    SB_K_RISE_MIN_PTS,
    SB_L2_LOOKBACK_SESSIONS,
    SB_L2_QUIET_SESSIONS,
    SB_MIN_WEEKS,
    SB_PRICE_TOLERANCE,
    SB_ROW_VALID_SESSIONS,
    SB_TARGET_PCT,
    SB_TERMINAL_DISPLAY_SESSIONS,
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

# The states of an episode that has fired.
FIRED_STATES = (L2_CONFIRMED, L2_COMPLETED, L2_INVALIDATED, L2_LAPSED)


@dataclass
class L2Result:
    state: str
    arm_date: str | None = None
    fire_date: str | None = None
    sessions_arm_to_fire: int | None = None
    sessions_since_fire: int | None = None
    arm_age: int | None = None  # ARMED only
    burst_low: float | None = None
    confirm_close: float | None = None
    target_price: float | None = None
    arm_tier: str | None = None
    capitulation_in_window: bool | None = None  # arm day through fire day, or through today
    k_rise_pts_at_fire: float | None = None
    floor_hook: bool | None = None  # fixed on the fire day
    fresh_low_today: bool | None = None
    l1_pass_today: bool | None = None
    end_date: str | None = None  # the session the episode ended (COMPLETED/INVALIDATED/LAPSED)
    sessions_fire_to_end: int | None = None
    # The latest episode that ended without ever firing, so the events file can close its row.
    unfired_arm_date: str | None = None
    unfired_end_date: str | None = None
    # Row positions in the frame (not logged): where the regime is read for grading.
    arm_index: int | None = None
    fire_index: int | None = None
    today_index: int | None = None


def k_rose(k, k_prev) -> bool:
    """K up by at least SB_K_RISE_MIN_PTS on the session. A missing reading is not a rise."""
    return bool(_finite(k) and _finite(k_prev) and k - k_prev >= SB_K_RISE_MIN_PTS - SB_PRICE_TOLERANCE)


def decisive_low(prior_low, low, atr) -> bool:
    """The Low undercuts the prior 20-session low by MORE than SB_DECISIVE_LOW_ATR ATRs; a smaller
    undercut is basing. A missing reading is not a decisive low."""
    if not (_finite(prior_low) and _finite(low) and _finite(atr) and atr > 0):
        return False
    return bool((prior_low - low) / atr > SB_DECISIVE_LOW_ATR + SB_PRICE_TOLERANCE)


def is_floor_hook(k, d) -> bool:
    """K and D both still strictly under SB_FLOOR_LEVEL."""
    level = SB_FLOOR_LEVEL - SB_PRICE_TOLERANCE
    return bool(_finite(k) and _finite(d) and k < level and d < level)


def _column(df: pd.DataFrame, name: str) -> list:
    """A column as a list; all NaN when the frame does not have it (a hand-built L1 frame)."""
    return df[name].astype(float).tolist() if name in df.columns else [float("nan")] * len(df)


def fresh_lows(df: pd.DataFrame) -> list[bool]:
    """Per session: was there a decisive new low on it or on the SB_EXH_LOOKBACK_SESSIONS - 1
    sessions before it."""
    decisive = [
        decisive_low(prior, low, atr)
        for prior, low, atr in zip(_column(df, "sb_prior_low"), _column(df, "low"), _column(df, "sb_atr"))
    ]
    return [any(decisive[max(0, i - SB_EXH_LOOKBACK_SESSIONS + 1) : i + 1]) for i in range(len(decisive))]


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


def _arm_days(passed: dict, first: int, n: int) -> list[int]:
    """Every arm day in the lookback, oldest first: a pass with no pass on any of the previous
    SB_L2_QUIET_SESSIONS sessions. Sessions before the lookback are not looked at, so a pass run
    reaching its start arms on the earliest session in it."""
    arms, last_pass = [], None
    for i in range(first, n):
        if passed.get(i):
            if last_pass is None or i - last_pass > SB_L2_QUIET_SESSIONS:
                arms.append(i)
            last_pass = i
    return arms


def _day(df: pd.DataFrame, position: int) -> str:
    value = df["date"].iloc[position]
    return value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else str(value)


def evaluate_l2(df: pd.DataFrame, l1_state: str) -> L2Result:
    """The L2 state for the last completed session of `df` (`t` below), with its episode fields."""
    if df.empty or l1_state == L1_NOT_EVALUABLE:
        return L2Result(state=L2_NOT_EVALUABLE)

    n = len(df)
    t = n - 1
    first = max(0, n - SB_L2_LOOKBACK_SESSIONS)
    passed, capitulation, tier = _l1_as_of(df, first)
    k, fresh = _column(df, "sb_k"), fresh_lows(df)
    today = {"fresh_low_today": fresh[t], "l1_pass_today": l1_state == L1_PASS, "today_index": t}

    # Walk the episodes oldest first; each runs from its arm day up to the next one. The fire is the
    # first session in it where L1 passes, K rose and there is no fresh decisive low.
    arms = _arm_days(passed, first, n)
    arm = fire = unfired = None
    for position, start in enumerate(arms):
        stop = arms[position + 1] if position + 1 < len(arms) else n
        arm = start
        fire = next(
            (j for j in range(max(start, 1), stop) if passed.get(j) and k_rose(k[j], k[j - 1]) and not fresh[j]),
            None,
        )
        if fire is None:
            ended = max(j for j in range(start, stop) if passed.get(j)) + SB_L2_QUIET_SESSIONS
            if ended <= t:
                unfired = (start, ended)

    if unfired is not None:
        today.update(unfired_arm_date=_day(df, unfired[0]), unfired_end_date=_day(df, unfired[1]))

    # Is the latest episode still live? Unfired: until it ends. Fired: through the board lifetime
    # plus the sessions its end state stays on show.
    if arm is None:
        live = False
    elif fire is None:
        live = unfired is None or unfired[0] != arm
    else:
        live = t - fire <= SB_ROW_VALID_SESSIONS + SB_TERMINAL_DISPLAY_SESSIONS
    if not live:
        return L2Result(state=L2_EXPIRED if l1_state == L1_PASS else L2_NONE, **today)

    result = L2Result(state=L2_ARMED, arm_date=_day(df, arm), arm_tier=tier.get(arm), arm_index=arm, **today)
    result.capitulation_in_window = any(
        capitulation.get(j, False) for j in range(arm, (fire if fire is not None else t) + 1)
    )
    if fire is None:
        result.arm_age = t - arm
        return result

    low, high, close = df["low"].astype(float), df["high"].astype(float), df["close"].astype(float)
    result.fire_index, result.fire_date = fire, _day(df, fire)
    result.sessions_arm_to_fire = fire - arm
    result.sessions_since_fire = t - fire
    result.k_rise_pts_at_fire = float(k[fire] - k[fire - 1])
    result.floor_hook = is_floor_hook(k[fire], _column(df, "sb_d")[fire])
    result.burst_low = float(low.iloc[max(arm, fire - SB_BURST_LOW_LOOKBACK_SESSIONS + 1) : fire + 1].min())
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
    elif t - fire > SB_ROW_VALID_SESSIONS:
        result.state, end = L2_LAPSED, fire + SB_ROW_VALID_SESSIONS + 1
    else:
        result.state, end = L2_CONFIRMED, None
    if end is not None:
        result.end_date, result.sessions_fire_to_end = _day(df, end), end - fire
    return result
