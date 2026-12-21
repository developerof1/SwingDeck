"""Short Bursts L1 R5 (docs/Short_Bursts_L1_ChangeNote_R5_2026-12-21.md): the daily rise counts on the first up day
only (F1-F6) and an EMA counts only as support for a bounce (E1-E11). Fixture numbers are the note's.

E1-E9 run the note's table through the gates (`ema_support_readings`, the real computation of the three inputs) and
the decision (`ema_supports`) with the EMA flat at 100; the rest cover the pullback-low pick, the history limits,
the weekly EMA, and the wiring into Path B and the confluence promotion.
"""

import json

import numpy as np
import pandas as pd
import pytest

from src.setups import short_bursts
from src.setups.short_bursts import gates
from src.setups.short_bursts.combine import STATUS_DEVELOPING, STATUS_PRIMED
from src.setups.short_bursts.gates import add_short_bursts_indicators, ema_support_readings
from src.setups.short_bursts.rules_engine import (
    L1_FAIL,
    L1_PASS,
    ema_confluence,
    ema_supports,
    evaluate_stock,
    proximity_emas,
    turn_fields,
)
from tests.sb_frames import et, prices, trading_days, walk
from tests.test_short_bursts_l1l2_r4 import evaluated
from tests.test_short_bursts_r3 import bounce, path_b, row_df

FLAT = (20.0, 20.0, 20.0)  # a timeframe that does not turn, newest first


# --- F1-F6: the daily rise counts on the first up day only ---------------------------------------------

def daily(k2, k1, k0):
    return turn_fields(k0, k1, k2, *FLAT)["sb_daily_turn_type"]


def weekly(k3, k2, k1):
    return turn_fields(*FLAT, k1, k2, k3)["sb_weekly_turn_type"]


def test_f1_first_up_day_after_a_down_day_is_a_rise():
    assert daily(20, 18, 19) == "rise"


def test_f2_second_up_day_is_not_a_rise_and_not_a_turn():
    t = turn_fields(22, 19, 18, *FLAT)
    assert (t["sb_daily_turn_type"], t["sb_daily_dk_now"], t["sb_daily_dk_prev"]) == ("none", 3.0, 1.0)


def test_f3_a_flat_day_before_is_not_up():
    assert daily(20, 20, 21) == "rise"


def test_f4_a_down_day_after_an_up_day_is_not_a_turn():
    assert daily(10, 14, 13.9) == "none"


def test_f5_deceleration_is_unchanged():
    assert daily(40, 34, 33.5) == "decel"


def test_f6_the_weekly_rise_is_unchanged():
    assert weekly(20, 25, 30) == "rise"  # weeks 20, 25, 30: the second up week still counts


def test_the_first_up_day_limit_can_be_switched_off(monkeypatch):
    from src.setups.short_bursts import rules_engine
    monkeypatch.setattr(rules_engine, "SB_L1_DAILY_RISE_FIRST_UP_ONLY", False)
    assert daily(18, 19, 22) == "rise"


def test_a_second_up_day_fails_l1_on_the_turn_only():
    result = evaluate_stock("XYZ", row_df(sb_k_prev2=34.0, sb_k_prev=35.0, sb_k=40.0))  # the old base row
    assert result.l1_state == L1_FAIL and result.diagnostics["fail_reasons"] == ["turn"]
    assert evaluate_stock("XYZ", row_df()).l1_state == L1_PASS  # first up day: passes


def test_the_same_third_day_up_does_not_carry_the_first_days_turn():
    # K 20 -> 22 (first up day, turns) -> 25 -> 29: tonight is the third up day, no turn
    assert daily(20, 22, 25) == "none" and daily(22, 25, 29) == "none"


# --- E1-E9: an EMA counts only as support for a bounce ---------------------------------------------------

def make_case(above: bool, low: float, close: float):
    """The note's table row as 15 sessions with the EMA flat at 100: sessions 0-9 are the "10 sessions before the
    pullback low" (all at 95, the last one at 101 when `above`), session 10 is the pullback low, sessions 11-14 follow
    with higher lows and today (14) closes at `close`. Returns (closes, lows, ema)."""
    before = [95.0] * 9 + [101.0 if above else 95.0]
    closes = before + [low + 0.1] + [close] * 4
    lows = [c - 0.1 for c in before] + [low] + [low + 0.5] * 4  # low + 0.5 never exceeds a close in the table
    return pd.Series(closes), pd.Series(lows), pd.Series(100.0, index=range(15))


E_TABLE = [
    ("E1", True, 99.0, 101.5, True),
    ("E2", True, 102.0, 102.5, True),
    ("E3", True, 97.0, 100.0, True),   # both edges inclusive
    ("E4", True, 96.9, 101.0, False),  # fell too far
    ("E5", True, 98.0, 99.5, False),   # close still under
    ("E6", True, 99.0, 103.0, True),
    ("E7", True, 99.0, 103.1, False),  # already run
    ("E8", False, 99.0, 101.0, False),  # rising from below
    ("E9", True, 104.0, 105.0, False),  # never reached it
]


@pytest.mark.parametrize("name, above, low, close, counts", E_TABLE, ids=[row[0] for row in E_TABLE])
def test_e1_to_e9_the_three_part_test(name, above, low, close, counts):
    closes, lows, ema = make_case(above, low, close)
    assert lows.iloc[-5:].min() == low  # the pullback low is the one the table names
    readings = ema_support_readings(closes, lows, ema)
    close_dist = float(100 * (close / 100.0 - 1))
    assert readings["from_above"] is above, name
    assert ema_supports(readings["from_above"], readings["low_dist_pct"], close_dist) is counts, name


def test_e10_two_daily_emas_alone_are_not_confluence():
    emas = proximity_emas({
        "daily_ema50": (True, -1.0, 1.0), "daily_ema200": (True, 2.0, 2.0),
    })
    assert emas == ["daily_ema50", "daily_ema200"] and ema_confluence(emas) is False


def test_e11_one_daily_and_one_weekly_is_confluence():
    emas = proximity_emas({"daily_ema50": (True, -1.0, 1.0), "weekly_ema50": (True, 0.0, 2.0)})
    assert emas == ["weekly_ema50", "daily_ema50"] and ema_confluence(emas) is True


def test_e10_e11_through_the_row_and_the_promotion():
    one_each = evaluated(**bounce("daily_ema200", 1.0), **bounce("weekly_ema50", 2.0))
    assert one_each.diagnostics["ema_confluence"] is True and one_each.status == STATUS_PRIMED
    daily_only = evaluated(**bounce("daily_ema200", 1.0), **bounce("daily_ema50", 2.0))
    assert daily_only.diagnostics["ema_confluence"] is False and daily_only.status == STATUS_DEVELOPING


# --- the rest of the rule ----------------------------------------------------------------------------------

def test_missing_pieces_never_count():
    assert ema_supports(None, -1.0, 1.0) is False
    assert ema_supports(True, None, 1.0) is False and ema_supports(True, -1.0, None) is False
    assert ema_supports(True, float("nan"), 1.0) is False and ema_supports(True, -1.0, float("nan")) is False
    assert ema_supports(False, -1.0, 1.0) is False
    assert ema_supports(True, -1.0, 1.0) is True


def test_each_test_fails_on_its_own_in_the_row():
    assert path_b(**bounce("daily_ema50", 1.0)).diagnostics["ema_proximity_pass"] is True
    assert path_b(**bounce("daily_ema50", 1.0, from_above=False)).diagnostics["ema_proximity_pass"] is False
    assert path_b(**bounce("daily_ema50", 1.0, low_dist=-3.01)).diagnostics["ema_proximity_pass"] is False
    assert path_b(**bounce("daily_ema50", -0.5)).diagnostics["ema_proximity_pass"] is False
    assert path_b(**bounce("daily_ema50", 3.01)).diagnostics["ema_proximity_pass"] is False
    assert path_b(**bounce("daily_ema50", 1.0, from_above=None)).diagnostics["ema_proximity_pass"] is False


def test_an_ema_overhead_can_no_longer_list_a_name_on_path_b():
    # the close is 2% under the EMA: the old +/-3% distance test passed it, the bounce test does not
    result = path_b(**bounce("daily_ema200", -2.0))
    assert result.diagnostics["ema_proximity_emas"] == [] and result.l1_state == L1_FAIL
    assert result.diagnostics["fail_reasons"] == ["stretch"]


def test_the_pieces_are_logged_separately_and_json_safe():
    d = path_b(**bounce("daily_ema50", 1.0, low_dist=-2.0, from_above=True)).diagnostics
    assert (d["daily_ema50_from_above"], d["daily_ema50_low_dist_pct"], d["daily_ema50_dist_pct"]) == (True, -2.0, 1.0)
    assert d["weekly_ema200_from_above"] is None and d["weekly_ema200_low_dist_pct"] is None
    json.dumps(d, allow_nan=False)


def test_the_pullback_low_is_the_lowest_of_the_last_five_sessions_and_a_tie_goes_to_the_later():
    low = pd.Series([50.0] * 10 + [99.0, 98.0, 97.0, 98.0, 97.0])  # the 97s tie: sessions 12 and 14
    assert gates._pullback_low_pos(low) == 14
    assert gates._pullback_low_pos(pd.Series([90.0] + [99.0, 98.0, 99.0, 99.0, 99.0])) == 2  # 90 is outside the five
    assert gates._pullback_low_pos(pd.Series([97.0, 98.0, 99.0])) == 0  # fewer than five: all of them


def test_the_pullback_low_includes_tonight():
    closes, lows, ema = make_case(True, 99.0, 101.0)
    lows.iloc[-1] = 98.5  # tonight undercuts the earlier low
    assert gates._pullback_low_pos(lows) == len(lows) - 1
    assert ema_support_readings(closes, lows, ema)["low_dist_pct"] == pytest.approx(-1.5)


def test_from_above_uses_each_sessions_own_ema_for_a_daily_ema():
    closes, lows, _ = make_case(False, 99.0, 101.0)  # all 10 before sit at 95
    rising = pd.Series(np.linspace(80.0, 100.0, len(closes)))  # an EMA that was under those closes then
    assert ema_support_readings(closes, lows, rising)["from_above"] is True
    assert ema_support_readings(closes, lows, pd.Series(100.0, index=closes.index))["from_above"] is False


def test_the_window_is_the_10_sessions_before_the_low_not_the_low_session_itself():
    closes, lows, ema = make_case(False, 99.0, 101.0)
    closes.iloc[10] = 120.0  # the pullback-low session's own close is above the EMA: not "before" it
    assert ema_support_readings(closes, lows, ema)["from_above"] is False
    closes.iloc[9] = 120.0  # the session right before it is in the window
    assert ema_support_readings(closes, lows, ema)["from_above"] is True
    closes.iloc[9] = 95.0
    closes.iloc[0] = 120.0  # the first session of the window
    assert ema_support_readings(closes, lows, ema)["from_above"] is True
    # one session further back is outside it: prepend a high close and the window slides off it
    closes = pd.concat([pd.Series([120.0]), closes.iloc[:0], pd.Series([95.0] * 10), closes.iloc[10:]], ignore_index=True)
    lows = pd.concat([pd.Series([94.0]), pd.Series([94.9] * 10), lows.iloc[10:]], ignore_index=True)
    assert len(closes) == 16 and gates._pullback_low_pos(lows) == 11
    assert ema_support_readings(closes, lows, pd.Series(100.0, index=range(16)))["from_above"] is False


def test_not_enough_history_means_the_ema_does_not_count():
    closes, lows, ema = make_case(True, 99.0, 101.0)
    short = ema_support_readings(closes.iloc[3:], lows.iloc[3:], ema.iloc[3:])  # only 7 sessions before the low
    assert short["from_above"] is None and short["low_dist_pct"] == pytest.approx(-1.0)
    warm = ema.copy()
    warm.iloc[:6] = np.nan  # not warmed up for part of the window
    assert ema_support_readings(closes, lows, warm)["from_above"] is None
    cold = ema.copy()
    cold.iloc[-5:] = np.nan  # not warmed up at the pullback low itself
    assert ema_support_readings(closes, lows, cold) == {"from_above": None, "low_dist_pct": None}
    assert ema_supports(short["from_above"], short["low_dist_pct"], 1.0) is False


# --- through add_short_bursts_indicators on real frames ------------------------------------------------------

def test_the_gates_columns_follow_the_rule_on_real_prices():
    days = trading_days("2026-11-27", 520)
    close = np.full(520, 100.0)
    close[:300] = np.linspace(60.0, 100.0, 300)  # climbing, so closes sit above the daily EMA50
    close[300:] = 100.0 * 0.995 ** np.arange(1, 221)  # a slide that takes it under the EMA
    close[-3:] = close[-4] * np.array([1.0, 1.01, 1.02])  # a bounce back up
    df = prices(close, days)
    out = add_short_bursts_indicators(df, now=et("2026-11-30T10:00"))
    last = out.iloc[-1]
    base = out[["date", "close", "low"]].reset_index(drop=True)
    ema = gates._daily_ema_series(base["close"], 50)
    expect = ema_support_readings(base["close"], base["low"], ema)
    assert last["sb_sup_daily_ema50_from_above"] == expect["from_above"]
    assert last["sb_sup_daily_ema50_low_dist_pct"] == pytest.approx(expect["low_dist_pct"])
    pos = gates._pullback_low_pos(base["low"])
    assert last["sb_pullback_low"] == pytest.approx(base["low"].iloc[pos])
    assert last["sb_pullback_low_date"] == base["date"].iloc[pos].strftime("%Y-%m-%d")
    assert (out["sb_sup_daily_ema50_low_dist_pct"] == last["sb_sup_daily_ema50_low_dist_pct"]).all()  # broadcast


def test_a_weekly_ema_uses_tonights_value_for_all_three_tests():
    days = trading_days("2026-11-27", 520)
    out = add_short_bursts_indicators(prices(walk(520, seed=5, drift=-0.001), days), now=et("2026-11-30T10:00"))
    last = out.iloc[-1]
    wk = last["sb_wk_ema50"]
    assert last["sb_wk_ema50_dist_pct"] == pytest.approx(100 * (last["close"] / wk - 1))
    pos = gates._pullback_low_pos(out["low"])
    assert last["sb_sup_weekly_ema50_low_dist_pct"] == pytest.approx(100 * (out["low"].iloc[pos] / wk - 1))
    # ten sessions before the low, each close against the SAME weekly value
    window = out["close"].iloc[pos - gates.SB_L1_EMA_FROM_ABOVE_SESSIONS: pos]
    assert last["sb_sup_weekly_ema50_from_above"] == bool((window > wk).any())
    # the weekly EMA200 is never computable on the shared fetch (~104 weeks): it never counts
    assert pd.isna(last["sb_wk_ema200"]) and last["sb_sup_weekly_ema200_from_above"] is None


def test_a_daily_ema_without_enough_warm_up_does_not_count():
    days = trading_days("2026-11-27", 520)
    out = add_short_bursts_indicators(prices(walk(520, seed=5, drift=-0.001), days), now=et("2026-11-30T10:00"))
    short = out.iloc[-215:].reset_index(drop=True)  # what is left after a ticker has ~215 sessions of history
    ema = gates._daily_ema_series(short["close"], 200)
    assert ema.iloc[:199].isna().all() and not ema.iloc[199:].isna().any()
    tiny = ema_support_readings(short["close"].iloc[:205], short["low"].iloc[:205], gates._daily_ema_series(short["close"].iloc[:205], 200))
    assert tiny["from_above"] is None  # the 10 sessions before the low are not all warmed up


def test_every_r5_field_is_written_and_json_safe_end_to_end():
    days = trading_days("2026-11-27", 520)
    out = add_short_bursts_indicators(prices(walk(520, seed=5, drift=-0.003), days), now=et("2026-11-30T10:00"))
    stored = short_bursts.serialize(short_bursts.evaluate("XYZ", out))
    d = stored["diagnostics"]
    names = ("weekly_ema50", "weekly_ema200", "daily_ema50", "daily_ema200")
    fields = ["pullback_low", "pullback_low_date"] + [f"{n}_{part}" for n in names for part in ("from_above", "low_dist_pct")]
    assert [f for f in fields if f not in d] == []
    assert d["weekly_ema200_from_above"] is None
    json.dumps(stored, allow_nan=False)


def test_not_evaluable_rows_still_carry_the_fields():
    d = evaluate_stock("XYZ", row_df(sb_wk_bars=29)).diagnostics
    assert "daily_ema50_from_above" in d and d["ema_proximity_emas"] is None
