"""Short Bursts L2 (change note 2026-12-09, "L2 / combine / UI"): the L2 logic fixtures, numbered as
in the note (#1-#19). Rule-level fixtures feed the per-session L1 inputs (the sb_h_* columns) and
K directly through `frame()`; the no-look-ahead, Friday-holiday, partial-bar and not-evaluable
fixtures run real prices through the gates.

Conventions: `s` is the arm day, `f` the fire day, `t` the evaluation session (a row position);
`at(df, t)` evaluates as of t by cutting the frame after row t, as that session's own run would.
"""

import numpy as np
import pandas as pd
import pytest

from src.setups.short_bursts.combine import evaluate_short_bursts
from src.setups.short_bursts.gates import (
    HISTORY_COLUMNS,
    SB_L2_LOOKBACK_SESSIONS,
    add_short_bursts_history,
    add_short_bursts_indicators,
)
from src.setups.short_bursts.l2 import (
    L2_ARMED,
    L2_COMPLETED,
    L2_CONFIRMED,
    L2_EXPIRED,
    L2_INVALIDATED,
    L2_LAPSED,
    L2_NONE,
    L2_NOT_EVALUABLE,
    evaluate_l2,
)
from src.setups.short_bursts.rules_engine import L1_PASS, evaluate_stock
from tests.sb_frames import at, day, et, frame, prices, trading_days, walk

S = 10  # a typical arm day in a 15-row frame (rows 10..14 are s..s+4)


# --- #1, #2: fire on the arm day and on the last window day --------------------------------------

def test_1_fire_on_the_arm_day():
    passes = [S]
    ks = [40.0] * S + [35.0] + [30.0] * 4  # K[s] = 35 is not above K[s-1] = 40 ...
    ks[S] = 45.0  # ... so raise it: K[s] > K[s-1]
    df = frame(passes=passes, ks=ks)
    result = at(df, S, passes)
    assert result.state == L2_CONFIRMED
    assert result.window_day_of_fire == 0 and result.sessions_since_fire == 0
    assert result.arm_date == result.fire_date == day(df, S)


def test_2_fire_on_the_last_window_day():
    passes = [S]
    ks = [50.0] * S + [48.0, 46.0, 44.0, 45.0, 40.0]  # falls s, s+1, s+2; rises on s+3
    df = frame(passes=passes, ks=ks)
    result = at(df, S + 3, passes)
    assert result.state == L2_CONFIRMED and result.window_day_of_fire == 3
    assert result.fire_date == day(df, S + 3)


# --- #3: the window ends --------------------------------------------------------------------------

def test_3_window_ends_without_a_rise():
    passes = [S]
    ks = [50.0] * S + [48.0, 46.0, 44.0, 42.0, 43.0]  # falls s..s+3, first rise on s+4
    df = frame(passes=passes, ks=ks)
    for offset, left in enumerate([3, 2, 1, 0]):
        result = at(df, S + offset, passes)
        assert (result.state, result.days_left) == (L2_ARMED, left), offset
    expired = at(df, S + 4, passes)
    assert expired.state == L2_EXPIRED and expired.days_left is None
    assert expired.end_date == day(df, S + 4)


def test_3b_expired_stays_expired_until_a_new_arm_day():
    ks = [50.0] * S + [48.0, 46.0, 44.0, 42.0, 43.0]
    df = frame(n=20, passes=[S], ks=ks + [44.0, 45.0, 46.0, 47.0, 48.0])
    for t in range(S + 4, S + 9):  # still inside the episode's live span (t - s <= 8)
        assert at(df, t, [S]).state == L2_EXPIRED, t
    # Past the live span the state table says NONE unless L1 passes today (then EXPIRED, #8).
    assert at(df, S + 9, [S]).state == L2_NONE


# --- #4: K equal to the prior K ------------------------------------------------------------------

def test_4_equal_k_does_not_fire():
    ks = [50.0] * S + [40.0, 40.0, 38.0, 36.0, 34.0]
    df = frame(passes=[S], ks=ks)
    result = at(df, S + 1, [S])
    assert result.state == L2_ARMED and result.days_left == 2


# --- #5: L1 stops passing inside the window ------------------------------------------------------

def test_5_l1_stopping_inside_the_window_does_not_cancel_the_episode():
    ks = [50.0] * S + [40.0, 38.0, 39.0, 36.0, 34.0]  # rises on s+2
    df = frame(passes=[S], ks=ks)  # L1 passes on s only
    assert at(df, S + 1, [S]).state == L2_ARMED
    result = at(df, S + 2, [S])  # L1 fails today, yet the episode confirms
    assert result.state == L2_CONFIRMED and result.window_day_of_fire == 2


# --- #6, #7: the quiet-session rule -------------------------------------------------------------

def test_6_pass_after_five_quiet_sessions_is_a_new_arm_day():
    s0 = 4  # L1 passes on s0, absent s0+1..s0+5, passes again on s0+6 = 10
    passes = [s0, s0 + 6]
    ks = [60.0 - i for i in range(15)]  # always falling
    df = frame(passes=passes, ks=ks)
    result = at(df, s0 + 6, passes)
    assert result.arm_date == day(df, s0 + 6) and result.state == L2_ARMED and result.days_left == 3


def test_7_pass_inside_five_sessions_is_not_a_new_arm_day():
    s0 = 4
    passes = [s0, s0 + 5]  # absent s0+1..s0+4 only
    df = frame(passes=passes, ks=[60.0 - i for i in range(15)])
    result = at(df, s0 + 5, passes)
    assert result.arm_date == day(df, s0)  # still the first pass's episode
    assert result.state == L2_EXPIRED  # its window (s0..s0+3) is over, no rise


# --- #8: a continuing L1 run --------------------------------------------------------------------

def test_8_continuing_run_expires_and_is_not_rearmed():
    s0 = 3
    run = list(range(s0, 15))  # 12 consecutive passing sessions
    ks = [60.0 - 2 * i for i in range(15)]
    for i in range(s0 + 5, 15):  # K starts rising after the window, inside the run
        ks[i] = ks[i - 1] + 1
    df = frame(passes=run, ks=ks)
    for t in range(s0 + 4, s0 + 9):
        result = at(df, t, run)
        assert result.state == L2_EXPIRED and result.arm_date == day(df, s0), t  # expired, not re-armed
    # Past the live span (t - s0 > 8): no arm day within 8 sessions, L1 passes today -> EXPIRED, not NONE.
    late = at(df, 14, run)
    assert late.state == L2_EXPIRED and late.arm_date is None


# --- #9: burst low ------------------------------------------------------------------------------

def test_9_burst_low_spans_the_arm_day_through_the_fire_day_inclusive():
    ks = [50.0] * S + [48.0, 46.0, 44.0, 45.0, 44.0]  # fires on s+3
    lows = {S - 1: 5.0, S: 10.0, S + 1: 9.0, S + 2: 9.5, S + 3: 9.2, S + 4: 4.0}  # outside the span: 5.0, 4.0
    df = frame(passes=[S], ks=ks, lows=lows, closes={i: 10.0 for i in range(15)}, highs={i: 10.5 for i in range(15)})
    result = at(df, S + 3, [S])
    assert result.state == L2_CONFIRMED and result.fire_index == S + 3
    assert result.burst_low == 9.0


# --- #10-#14: the lifecycle ----------------------------------------------------------------------

def fired_on_s(**kw) -> pd.DataFrame:
    """Fires on the arm day (s = f = 8); confirm close 100, so the target is 105 and the burst low
    is the arm day's low."""
    ks = [50.0] * 8 + [60.0] + [55.0] * 6
    return frame(passes=[8], ks=ks, **kw)


F = 8


def test_10_target_boundary():
    for peak, expected in [(105.0, L2_COMPLETED), (104.99, L2_CONFIRMED)]:
        df = fired_on_s(highs={F + 2: peak})
        result = at(df, F + 2, [F])
        assert result.target_price == pytest.approx(105.0)
        assert result.state == expected, peak


def test_11_invalidation_boundary():
    lows = {F: 9.0}
    for close, expected in [(9.0, L2_CONFIRMED), (8.99, L2_INVALIDATED)]:
        # price is rescaled so the confirm close is 100 and the burst low 9.00 sits below it
        df = fired_on_s(lows=lows, closes={F + 1: close}, highs={F + 1: 101.0})
        result = at(df, F + 1, [F])
        assert result.burst_low == 9.0
        assert result.state == expected, close


def test_12_same_session_tie_is_completed():
    df = fired_on_s(lows={F: 90.0}, closes={F + 1: 80.0}, highs={F + 1: 110.0})  # High >= 105 and Close < 90
    assert at(df, F + 1, [F]).state == L2_COMPLETED


def test_13_the_earlier_event_wins():
    df = fired_on_s(lows={F: 90.0}, closes={F + 1: 80.0}, highs={F + 3: 110.0})  # INVALIDATED f+1, target f+3
    for t in (F + 1, F + 2, F + 3):
        assert at(df, t, [F]).state == L2_INVALIDATED, t
    df = fired_on_s(lows={F: 90.0}, closes={F + 3: 80.0}, highs={F + 1: 110.0})  # COMPLETED f+1, break f+3
    for t in (F + 1, F + 2, F + 3):
        assert at(df, t, [F]).state == L2_COMPLETED, t


def test_14_lapse():
    df = fired_on_s()
    assert at(df, F + 5, [F]).state == L2_CONFIRMED
    lapsed = at(df, F + 6, [F])
    assert lapsed.state == L2_LAPSED and lapsed.end_date == day(df, F + 6) and lapsed.sessions_fire_to_end == 6


# --- #15: tier and capitulation come from L1 ------------------------------------------------------

def test_15_tier_and_capitulation_are_read_from_l1():
    ks = [50.0] * S + [48.0, 46.0, 47.0, 40.0, 38.0]  # fires on s+2
    # Arm day: 7% below EMA21 -> tier B. Capitulation (ROC -20%) on s+1, inside the window; a second
    # one on s+3, after the fire day, which must not count.
    df = frame(passes=[S], ks=ks, belows={S: 7.0, S + 3: 12.0}, rocs={S + 1: -20.0, S + 3: -25.0})
    result = at(df, S + 2, [S])
    assert (result.state, result.arm_tier, result.capitulation_in_window) == (L2_CONFIRMED, "B", True)
    # No capitulation inside the window (only after the fire day): false, whatever happens later.
    df = frame(passes=[S], ks=ks, belows={S: 7.0}, rocs={S + 3: -25.0})
    assert at(df, S + 4, [S]).capitulation_in_window is False
    # Tier A on the arm day, from the stretch (8% below) alone.
    df = frame(passes=[S], ks=ks, belows={S: 8.0})
    assert at(df, S + 2, [S]).arm_tier == "A"


# --- #16-#19: real prices through the gates -----------------------------------------------------

def test_16_no_look_ahead_each_session_uses_only_what_existed_then():
    days = trading_days("2026-11-27", 320)
    df = prices(walk(320, seed=3, drift=-0.003), days)
    now = et("2026-11-30T10:00")
    full = add_short_bursts_history(df, now=now)
    n = len(full)
    changes = 0
    for i in range(n - SB_L2_LOOKBACK_SESSIONS, n):
        alone = add_short_bursts_indicators(df[df["date"] <= full["date"].iloc[i]], now=now).iloc[-1]
        for column, source in zip(
            HISTORY_COLUMNS, ("sb_wk_bars", "sb_wk_d", "sb_atr_pct", "sb_below_ema21_pct", "sb_roc_pct", "sb_k")
        ):
            assert full[column].iloc[i] == pytest.approx(alone[source], nan_ok=True), (column, i)
    # The weekly reading really does change with the session, on the session a week completes.
    weekly_d = full["sb_h_wk_d"].iloc[n - SB_L2_LOOKBACK_SESSIONS :]
    changes = int((weekly_d.diff().abs() > 0).sum())
    assert changes >= 2
    # Earlier rows are untouched by the history columns.
    assert full["sb_h_wk_d"].iloc[: n - SB_L2_LOOKBACK_SESSIONS].isna().all()


def test_16b_arm_day_does_not_move_back_when_later_data_arrives():
    """Looking at the same price history one session later never changes an episode's arm day: the
    run of sessions in which an episode is live shows one arm date, with the state moving on.
    Seeds 3, 5 and 9 are random walks that produce an episode (checked by the assertion at the end)."""
    seen = []
    for seed in (3, 5, 9):
        days = trading_days("2026-11-27", 330)
        closes = walk(330, seed=seed, drift=-0.004, sigma=0.02)
        closes[-40:] *= np.linspace(1.0, 1.25, 40)  # a rebound, so L1 stops and starts passing
        per_cut = []
        for cut in range(318, 331):
            df = prices(closes[:cut], days[:cut], wick=0.02)
            result = evaluate_short_bursts("XYZ", add_short_bursts_history(df, now=et("2026-11-30T10:00"))).l2
            per_cut.append((result.arm_date, result.state))
        arm_dates = [a for a, _ in per_cut if a]
        assert arm_dates, seed
        first = arm_dates[0]
        # While the first episode is live every later cut reports the same arm day, never an earlier one.
        live = [a for a, _ in per_cut[per_cut.index(next(p for p in per_cut if p[0] == first)) :] if a]
        assert all(a >= first for a in live)
        assert live[: live.count(first)] == [first] * live.count(first)
        seen.append([state for _, state in per_cut if state != L2_NONE])
    assert any(L2_ARMED in states and L2_CONFIRMED in states for states in seen)  # states did move on


def test_17_friday_holiday_week_completes_on_thursday_in_the_history_too():
    days = trading_days("2026-04-02", 320)  # Thursday; Friday 2026-04-03 is Good Friday
    df = prices(walk(320, seed=5), days)
    now = et("2026-04-02T17:00")
    out = add_short_bursts_history(df, now=now)
    wednesday, thursday = out.iloc[-2], out.iloc[-1]
    assert thursday["date"].strftime("%Y-%m-%d") == "2026-04-02"
    assert wednesday["sb_h_wk_bars"] + 1 == thursday["sb_h_wk_bars"]  # the holiday week closed on Thursday
    assert thursday["sb_wk_last"] == "2026-04-03"


def test_18_a_partial_daily_bar_is_ignored():
    days = trading_days("2026-11-27", 320)
    closes = walk(320, seed=9, drift=-0.003)
    full = prices(closes, days)
    now = et("2026-11-27T15:00")  # the last row is today and in progress
    with_partial = evaluate_short_bursts("XYZ", add_short_bursts_history(full, now=now))
    without = evaluate_short_bursts("XYZ", add_short_bursts_history(full.iloc[:-1], now=now))
    assert with_partial.l1.evaluated_session == without.l1.evaluated_session == "2026-11-25"  # Thanksgiving week
    # Identical but for the flag that says a partial bar was dropped (True only on the first run, by design).
    assert {**with_partial.diagnostics, "sb_partial_dropped": None} == {**without.diagnostics, "sb_partial_dropped": None}
    assert with_partial.l1.diagnostics["sb_partial_dropped"] is True
    assert without.l1.diagnostics["sb_partial_dropped"] is False


def test_19_under_thirty_weekly_bars_is_not_evaluable_with_every_other_field_null():
    days = trading_days("2026-11-27", 90)
    out = add_short_bursts_history(prices(walk(90, seed=2), days), now=et("2026-11-30T10:00"))
    result = evaluate_short_bursts("XYZ", out)
    d = result.diagnostics
    assert result.l2.state == L2_NOT_EVALUABLE == d["sb_l2_state"]
    for key in (
        "sb_arm_date", "sb_fire_date", "sb_window_day_of_fire", "sb_sessions_since_fire", "sb_days_left",
        "sb_burst_low", "sb_confirm_close", "sb_target_price", "sb_arm_tier", "sb_capitulation_in_window",
        "sb_conviction", "sb_qqq_weak",
    ):
        assert d[key] is None, key
    assert result.status == "MONITORED"


def test_rows_without_history_columns_use_only_the_last_row():
    """A hand-built L1 frame (no sb_h_*) still evaluates: only its last row can arm."""
    df = pd.DataFrame([{
        "date": pd.Timestamp("2026-11-27"), "open": 50.0, "high": 51.0, "low": 49.0, "close": 50.0,
        "sb_wk_bars": 40, "sb_wk_d": 20.0, "sb_k": 40.0, "sb_k_prev": 35.0, "sb_roc_pct": -2.0,
        "sb_atr_pct": 4.0, "sb_below_ema21_pct": 7.0,
    }])
    l1 = evaluate_stock("XYZ", df)
    assert l1.l1_state == L1_PASS
    assert evaluate_l2(df, l1.l1_state).state == L2_ARMED  # armed (no previous K to fire on)
