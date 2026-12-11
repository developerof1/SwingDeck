"""Short Bursts L2 (change note 2026-12-10, "L2 seller-exhaustion revision"): the L2 logic fixtures,
numbered as in the note (#1-#28). Rule-level fixtures feed the per-session L1 inputs (the sb_h_*
columns), K, D, ATR and lows directly through `frame()`; the no-look-ahead, Friday-holiday,
partial-bar and not-evaluable fixtures run real prices through the gates.

Conventions: `s` is the arm day, `f` the fire day, `t` the evaluation session (a row position);
`at(df, t, passes)` evaluates as of t by cutting the frame after row t, as that session's own run
would.
"""

import numpy as np
import pandas as pd
import pytest

from src.data_engine import atr, stochastic
from src.setups.short_bursts.combine import STATUS_DEVELOPING, combine, evaluate_short_bursts
from src.setups.short_bursts.gates import (
    HISTORY_COLUMNS,
    SB_ATR_N,
    SB_L2_LOOKBACK_SESSIONS,
    SB_STOCH,
    add_short_bursts_history,
    add_short_bursts_indicators,
    prior_low,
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
    decisive_low,
    evaluate_l2,
    fresh_lows,
)
from src.setups.short_bursts.rules_engine import L1_PASS, EvalResult, evaluate_stock
from tests.sb_frames import at, day, et, frame, prices, trading_days, walk

S = 10  # a typical arm day


def falling(n, start=60.0, step=0.5) -> list[float]:
    """A K sequence that never rises."""
    return [start - step * i for i in range(n)]


def rising_on(ks, *positions, by=2.0) -> list[float]:
    """`ks` with K up `by` points on each of `positions` (against the session before)."""
    ks = list(ks)
    for i in sorted(positions):
        ks[i] = ks[i - 1] + by
    return ks


# --- #1-#4: the two tests of exhaustion at their boundaries --------------------------------------

@pytest.mark.parametrize("k_today, fires", [(10.99, False), (11.00, True)])
def test_1_k_rise_boundary(k_today, fires):
    ks = falling(15)
    ks[S - 1], ks[S], ks[S + 1] = 12.0, 10.00, k_today
    passes = [S, S + 1]
    result = at(frame(passes=passes, ks=ks), S + 1, passes)
    assert (result.state == L2_CONFIRMED) is fires
    if not fires:
        assert result.state == L2_ARMED


@pytest.mark.parametrize("low, decisive", [(99.00, False), (98.99, True)])
def test_2_decisive_low_boundary(low, decisive):
    assert decisive_low(prior_low=100.0, low=low, atr=4.0) is decisive


def test_3_prior_low_excludes_the_current_bar():
    lows = pd.Series([50.0, *[100.0 + i for i in range(20)], 60.0])  # the last bar is the new 20-session minimum
    out = prior_low(lows)
    assert out.iloc[-1] == 100.0  # the 20 sessions before it: not itself (60), not the 21st back (50)
    assert out.iloc[:20].isna().all()  # nothing until 20 earlier sessions exist


@pytest.mark.parametrize("offset, fresh", [(3, False), (2, True), (0, True)])
def test_4_lookback_is_three_sessions(offset, fresh):
    t = 12
    df = frame(passes=[S], decisive=[t - offset])
    assert fresh_lows(df)[t] is fresh
    assert at(df, t, [S]).fresh_low_today is fresh


# --- #5-#8: the fire --------------------------------------------------------------------------------

def test_5_a_fresh_decisive_low_blocks_the_fire():
    t = S + 3
    passes = list(range(S, 18))
    ks = rising_on(falling(18), t, t + 1, t + 2)
    df = frame(n=18, passes=passes, ks=ks, decisive=[t - 1])
    assert at(df, t, passes).state == L2_ARMED
    assert at(df, t + 1, passes).state == L2_ARMED  # t-1 is still within three sessions
    fired = at(df, t + 2, passes)
    assert fired.state == L2_CONFIRMED and fired.fire_date == day(df, t + 2)


def test_6_fire_on_the_arm_day():
    df = frame(passes=[S], ks=rising_on(falling(15), S))
    result = at(df, S, [S])
    assert result.state == L2_CONFIRMED and result.sessions_arm_to_fire == 0 and result.sessions_since_fire == 0
    assert result.arm_date == result.fire_date == day(df, S)
    assert result.k_rise_pts_at_fire == pytest.approx(2.0)


def test_7_late_fire_no_fixed_window():
    s = 5
    passes = list(range(s, s + 15))
    df = frame(n=22, passes=passes, ks=rising_on(falling(22), s + 12))
    for offset in range(12):
        result = at(df, s + offset, passes)
        assert (result.state, result.arm_age, result.arm_date) == (L2_ARMED, offset, day(df, s)), offset
    fired = at(df, s + 12, passes)
    assert fired.state == L2_CONFIRMED and fired.sessions_arm_to_fire == 12 and fired.arm_age is None


def test_8_l1_must_pass_on_the_fire_day():
    df = frame(passes=[S], ks=rising_on(falling(15), S + 2))  # K up on s+2, where L1 fails
    result = at(df, S + 2, [S])
    assert result.state == L2_ARMED and result.fire_date is None and result.l1_pass_today is False


# --- #9-#12: the episode ---------------------------------------------------------------------------

def test_9_a_gap_of_four_sessions_does_not_end_the_episode():
    passes = [S, S + 5]
    df = frame(n=17, passes=passes, ks=rising_on(falling(17), S + 5))
    assert at(df, S + 4, passes).state == L2_ARMED
    fired = at(df, S + 5, passes)
    assert fired.state == L2_CONFIRMED and fired.arm_date == day(df, S) and fired.sessions_arm_to_fire == 5


def test_10_a_gap_of_five_sessions_ends_it_and_the_next_pass_arms_again():
    passes = [S, S + 6]
    df = frame(n=17, passes=passes, ks=falling(17))
    assert at(df, S + 4, passes).state == L2_ARMED
    ended = at(df, S + 5, passes)
    assert ended.state == L2_NONE and ended.arm_date is None
    assert (ended.unfired_arm_date, ended.unfired_end_date) == (day(df, S), day(df, S + 5))
    again = at(df, S + 6, passes)
    assert (again.state, again.arm_date, again.arm_age) == (L2_ARMED, day(df, S + 6), 0)
    assert again.unfired_arm_date == day(df, S)  # still reported, for a run that missed the days between


def test_11_quiet_rule_for_arming():
    passes = [S, S + 5]
    df = frame(n=17, passes=passes, ks=falling(17))
    result = at(df, S + 5, passes)
    assert (result.state, result.arm_date, result.arm_age) == (L2_ARMED, day(df, S), 5)


def test_12_one_fire_per_episode():
    f = 5
    passes = list(range(f, 20))
    ks = rising_on(falling(20), f, f + 3, f + 10)
    df = frame(n=20, passes=passes, ks=ks, closes={f + 1: 90.0})  # below the burst low of 99
    assert at(df, f, passes).state == L2_CONFIRMED
    for t in range(f + 1, f + 9):
        result = at(df, t, passes)
        assert (result.state, result.fire_date) == (L2_INVALIDATED, day(df, f)), t
    for t in (f + 9, f + 10, f + 14):
        result = at(df, t, passes)
        assert result.state == L2_EXPIRED and result.fire_date is None, t


# --- #13, #14: the floor hook ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "k, d, hook", [(19.99, 19.99, True), (20.00, 19.99, False), (15.0, 20.50, False)]
)
def test_13_floor_hook_flag(k, d, hook):
    ks = falling(15)
    ks[S - 1], ks[S] = k - 3, k
    result = at(frame(passes=[S], ks=ks, ds={S: d}), S, [S])
    assert result.state == L2_CONFIRMED and result.floor_hook is hook


def test_14_floor_hook_is_frozen_at_the_fire_day():
    ks = falling(15)
    ks[S - 1], ks[S], ks[S + 1] = 10.0, 15.0, 25.0
    df = frame(passes=[S], ks=ks, ds={S: 14.0, S + 1: 30.0})
    cut = df.iloc[: S + 2].reset_index(drop=True)
    result = combine(EvalResult(ticker="XYZ", l1_state="FAIL"), evaluate_l2(cut, "FAIL"), cut)
    assert result.l2.state == L2_CONFIRMED and result.l2.floor_hook is True
    assert result.status == STATUS_DEVELOPING


# --- #15-#17: the burst low ------------------------------------------------------------------------

def flat(n, **kw):
    """A frame priced around 10, for the burst-low fixtures."""
    return frame(n=n, closes={i: 13.0 for i in range(n)}, highs={i: 13.2 for i in range(n)}, **kw)


def test_15_burst_low_short_span_includes_the_arm_day():
    passes = list(range(S, S + 3))
    lows = {S - 1: 5.0, S: 10.0, S + 1: 9.0, S + 2: 9.5}
    result = at(flat(15, passes=passes, ks=rising_on(falling(15), S + 2), lows=lows), S + 2, passes)
    assert result.sessions_arm_to_fire == 2 and result.burst_low == 9.0


def test_16_burst_low_late_fire_uses_the_last_five_sessions():
    s, f = 5, 15
    passes = list(range(s, f + 1))
    lows = {i: 12.9 for i in range(18)}
    lows.update({f - 6: 9.0, f - 4: 12.0, f - 3: 11.5, f - 2: 11.8, f - 1: 12.1, f: 12.4})
    result = at(flat(18, passes=passes, ks=rising_on(falling(18), f), lows=lows), f, passes)
    assert result.sessions_arm_to_fire == 10 and result.burst_low == 11.5


def test_17_burst_low_never_reaches_before_the_arm_day():
    passes = [S, S + 1]
    lows = {S - 3: 4.0, S - 2: 5.0, S - 1: 6.0, S: 11.0, S + 1: 12.0}
    result = at(flat(15, passes=passes, ks=rising_on(falling(15), S + 1), lows=lows), S + 1, passes)
    assert result.burst_low == 11.0


# --- #18-#22: the lifecycle -------------------------------------------------------------------------

F = 8


def fired_on_s(n=20, passes=(F,), **kw) -> pd.DataFrame:
    """Fires on the arm day (s = f = F); confirm close 100, so the target is 105 and the burst low
    is the arm day's low."""
    return frame(n=n, passes=passes, ks=rising_on(falling(n), F), **kw)


@pytest.mark.parametrize("peak, state", [(105.00, L2_COMPLETED), (104.99, L2_CONFIRMED)])
def test_18_target_boundary(peak, state):
    result = at(fired_on_s(highs={F + 2: peak}), F + 2, [F])
    assert result.confirm_close == 100.0 and result.target_price == pytest.approx(105.0)
    assert result.state == state


@pytest.mark.parametrize("close, state", [(9.00, L2_CONFIRMED), (8.99, L2_INVALIDATED)])
def test_19_invalidation_boundary(close, state):
    result = at(fired_on_s(lows={F: 9.0}, closes={F + 1: close}), F + 1, [F])
    assert result.burst_low == 9.0 and result.state == state


def test_20_tie_and_ordering():
    tie = fired_on_s(lows={F: 90.0}, closes={F + 1: 80.0}, highs={F + 1: 110.0})
    assert at(tie, F + 1, [F]).state == L2_COMPLETED
    broke_first = fired_on_s(lows={F: 90.0}, closes={F + 1: 80.0}, highs={F + 3: 110.0})
    for t in (F + 1, F + 2, F + 3):
        assert at(broke_first, t, [F]).state == L2_INVALIDATED, t


def test_21_lapse():
    df = fired_on_s()
    assert at(df, F + 5, [F]).state == L2_CONFIRMED
    lapsed = at(df, F + 6, [F])
    assert lapsed.state == L2_LAPSED and lapsed.end_date == day(df, F + 6) and lapsed.sessions_fire_to_end == 6


def test_22_terminal_display_horizon():
    passes = list(range(F, 20))
    df = fired_on_s(passes=passes)
    assert at(df, F + 8, passes).state == L2_LAPSED
    gone = at(df, F + 9, passes)
    assert gone.state == L2_EXPIRED and gone.arm_date is None and gone.fire_date is None


# --- #23: tier and capitulation come from L1 ------------------------------------------------------

def test_23_tier_and_capitulation_are_read_from_l1():
    passes = list(range(S, S + 3))
    # Arm day 7% below EMA21 -> tier B; capitulation on s+1; another after the fire day, not counted.
    df = frame(
        passes=passes, ks=rising_on(falling(15), S + 2), belows={S: 7.0, S + 3: 12.0},
        rocs={S + 1: -20.0, S + 3: -25.0},
    )
    result = at(df, S + 2, passes)
    assert (result.state, result.arm_tier, result.capitulation_in_window) == (L2_CONFIRMED, "B", True)
    # Only after the fire day: false.
    df = frame(passes=passes, ks=rising_on(falling(15), S + 2), belows={S: 7.0}, rocs={S + 3: -25.0})
    assert at(df, S + 4, passes).capitulation_in_window is False
    # Not fired yet: counted through today, however long the episode has run.
    long_run = list(range(5, 15))
    df = frame(passes=long_run, rocs={12: -20.0})
    assert at(df, 11, long_run).capitulation_in_window is False
    assert at(df, 14, long_run).capitulation_in_window is True


# --- #24-#28: real prices, and the edges of the lookback --------------------------------------------

def test_24_no_look_ahead_each_session_uses_only_what_existed_then():
    days = trading_days("2026-11-27", 320)
    df = prices(walk(320, seed=3, drift=-0.003), days)
    now = et("2026-11-30T10:00")
    full = add_short_bursts_history(df, now=now)
    n = len(full)
    for i in range(n - SB_L2_LOOKBACK_SESSIONS, n):
        prefix = add_short_bursts_indicators(df[df["date"] <= full["date"].iloc[i]], now=now)
        alone = prefix.iloc[-1]
        for column, source in zip(
            HISTORY_COLUMNS, ("sb_wk_bars", "sb_wk_d", "sb_atr_pct", "sb_below_ema21_pct", "sb_roc_pct", "sb_k")
        ):
            assert full[column].iloc[i] == pytest.approx(alone[source], nan_ok=True), (column, i)
        l2_inputs = {  # L2's own, computed on the bars up to that session only
            "sb_k": alone["sb_k"], "sb_d": stochastic(prefix, *SB_STOCH)[1].iloc[-1],
            "sb_atr": atr(prefix, SB_ATR_N).iloc[-1], "sb_prior_low": prior_low(prefix["low"]).iloc[-1],
        }
        for column, value in l2_inputs.items():
            assert full[column].iloc[i] == pytest.approx(value, rel=1e-6), (column, i)
    # The weekly reading really does change with the session, on the session a week completes.
    weekly_d = full["sb_h_wk_d"].iloc[n - SB_L2_LOOKBACK_SESSIONS :]
    assert int((weekly_d.diff().abs() > 0).sum()) >= 2
    assert full["sb_h_wk_d"].iloc[: n - SB_L2_LOOKBACK_SESSIONS].isna().all()


def test_24b_arm_day_and_fire_day_do_not_move_when_later_data_arrives():
    """The same price history, one session more each time: while an episode is live its arm day and
    (once it has one) its fire day never change. Seeds 47 and 52 fire inside the sessions replayed."""
    fired_episodes = 0
    for seed in (9, 47, 52):
        days = trading_days("2026-11-27", 330)
        closes = walk(330, seed=seed, drift=-0.004, sigma=0.02)
        closes[-40:] *= np.linspace(1.0, 1.25, 40)  # a rebound, so L1 stops and starts passing
        fires: dict[str, str] = {}
        last_arm = ""
        for cut in range(314, 328):
            df = prices(closes[:cut], days[:cut], wick=0.02)
            result = evaluate_short_bursts("XYZ", add_short_bursts_history(df, now=et("2026-11-30T10:00"))).l2
            if not result.arm_date:
                continue
            assert result.arm_date >= last_arm, (seed, cut)  # never moves back
            last_arm = result.arm_date
            if result.arm_date in fires:
                assert result.fire_date == fires[result.arm_date], (seed, cut)
            elif result.fire_date:
                fires[result.arm_date] = result.fire_date
        fired_episodes += len(fires)
    assert fired_episodes  # the walks did produce fires to check


def test_25_a_partial_daily_bar_is_ignored():
    days = trading_days("2026-11-27", 320)
    full = prices(walk(320, seed=9, drift=-0.003), days)
    now = et("2026-11-27T15:00")  # the last row is today and in progress
    with_partial = evaluate_short_bursts("XYZ", add_short_bursts_history(full, now=now))
    without = evaluate_short_bursts("XYZ", add_short_bursts_history(full.iloc[:-1], now=now))
    assert with_partial.l1.evaluated_session == without.l1.evaluated_session == "2026-11-25"  # Thanksgiving week
    assert {**with_partial.diagnostics, "sb_partial_dropped": None} == {**without.diagnostics, "sb_partial_dropped": None}
    assert with_partial.l1.diagnostics["sb_partial_dropped"] is True
    assert without.l1.diagnostics["sb_partial_dropped"] is False


def test_26_friday_holiday_week_completes_on_thursday():
    days = trading_days("2026-04-02", 320)  # Thursday; Friday 2026-04-03 is Good Friday
    out = add_short_bursts_history(prices(walk(320, seed=5), days), now=et("2026-04-02T17:00"))
    wednesday, thursday = out.iloc[-2], out.iloc[-1]
    assert thursday["date"].strftime("%Y-%m-%d") == "2026-04-02"
    assert wednesday["sb_h_wk_bars"] + 1 == thursday["sb_h_wk_bars"]
    assert thursday["sb_wk_last"] == "2026-04-03"


def test_27_under_thirty_weekly_bars_is_not_evaluable_with_every_other_field_null():
    days = trading_days("2026-11-27", 90)
    out = add_short_bursts_history(prices(walk(90, seed=2), days), now=et("2026-11-30T10:00"))
    result = evaluate_short_bursts("XYZ", out)
    d = result.diagnostics
    assert result.l2.state == L2_NOT_EVALUABLE == d["sb_l2_state"]
    for key in (
        "sb_arm_date", "sb_fire_date", "sb_sessions_arm_to_fire", "sb_sessions_since_fire", "sb_arm_age",
        "sb_burst_low", "sb_confirm_close", "sb_target_price", "sb_arm_tier", "sb_capitulation_in_window",
        "sb_k_rise_pts_at_fire", "sb_floor_hook", "sb_fresh_low_today", "sb_l1_pass_today", "sb_conviction",
        "sb_qqq_weak",
    ):
        assert d[key] is None, key
    assert result.status == "MONITORED"


def test_28_lookback_cap_on_an_unbroken_run():
    passes = list(range(80))
    df = frame(n=80, passes=passes, ks=falling(80))
    result = at(df, 79, passes)
    assert result.state == L2_ARMED
    assert result.arm_date == day(df, 80 - SB_L2_LOOKBACK_SESSIONS) and result.arm_age == SB_L2_LOOKBACK_SESSIONS - 1
    assert SB_L2_LOOKBACK_SESSIONS == 60


# --- not in the note ---------------------------------------------------------------------------------

def test_a_new_arm_day_replaces_a_fired_episode_still_on_show():
    passes = [F, F + 6]
    result = at(fired_on_s(passes=passes), F + 6, passes)
    assert (result.state, result.arm_age, result.fire_date) == (L2_ARMED, 0, None)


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
