"""Short Bursts L2, the three seller-exhaustion buckets (change note L2 R2, 2026-12-14): fixtures
#1-#26, numbered as in the note. It replaces the arm-day/fire-day fixtures of the 2026-12-10 note.

Bucket fixtures build small daily series or feed the bucket functions their values directly; the
combination fixtures feed verdicts. Real prices through the gates cover the completed-bars and
no-state properties at the end."""

import pandas as pd
import pytest

from src.setups.short_bursts import l2
from src.setups.short_bursts.combine import evaluate_short_bursts
from src.setups.short_bursts.gates import add_short_bursts_indicators
from src.setups.short_bursts.l2 import (
    BUCKET_NOT_EVALUABLE as NE,
    L2_FAIL,
    L2_NOT_EVALUABLE,
    L2_PASS,
    average_close_position,
    close_position,
    combine_buckets,
    cpr_passes,
    down_day_volumes,
    evaluate_l2,
    range_compression_ratio,
    range_passes,
    range_ratio,
    true_range,
    volume_passes,
    volume_ratio,
)
from src.setups.short_bursts.rules_engine import L1_FAIL, L1_NOT_EVALUABLE, L1_PASS
from tests.sb_frames import et, prices, trading_days, walk


def bars(rows) -> pd.DataFrame:
    """Sessions from (high, low, close, volume) tuples."""
    frame = pd.DataFrame(rows, columns=["high", "low", "close", "volume"])
    frame.insert(0, "date", trading_days("2026-11-27", len(frame)))
    return frame


def volume_frame(down: dict[int, float], n=25) -> pd.DataFrame:
    """`n` sessions; the positions in `down` close 1 lower with that volume, every other session
    closes unchanged (not a down day) on a large volume that must not be counted."""
    close, rows = 100.0, []
    for i in range(n):
        close -= 1.0 if i in down else 0.0
        rows.append((close + 1, close - 1, close, down.get(i, 9_999)))
    return bars(rows)


def volume_of(df):
    down = down_day_volumes(df)
    ratio = volume_ratio(down[-3:], down)
    return ratio, volume_passes(ratio), len(down)


# --- #1-#6: volume exhaustion ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "older, recent, ratio, passes",
    [(1450, 700, 0.70, True), (1435, 710, 0.71, False)],
    ids=["1-at-boundary", "2-just-above"],
)
def test_1_2_volume_ratio_boundary(older, recent, ratio, passes):
    df = volume_frame({8: older, 11: older, 15: recent, 19: recent, 23: recent})
    got, verdict, total = volume_of(df)
    assert total == 5 and got == pytest.approx(ratio) and verdict is passes


def test_3_too_few_down_days():
    assert volume_of(volume_frame({15: 700, 19: 700, 23: 700})) == (None, NE, 3)


def test_4_exactly_four_down_days():
    got, verdict, total = volume_of(volume_frame({11: 2000, 15: 600, 19: 600, 23: 600}))
    assert total == 4 and got == pytest.approx(600 / 950) and verdict is True


def test_5_two_recent_down_days():
    """Fed directly: with prices this case cannot arise, since a window holding 4 down days always
    holds the 3 most recent ones (Satwik, 2026-12-14: keep "the last 3" as written)."""
    assert volume_ratio([500, 500], [1500, 1500, 500, 500]) == pytest.approx(0.5)
    assert volume_ratio([500], [1500, 1500, 1500, 500]) is None


def test_6_an_unchanged_close_is_not_a_down_day():
    df = volume_frame({20: 100})
    assert down_day_volumes(df) == [100.0]


def test_only_the_last_twenty_sessions_are_searched_and_the_first_compares_with_the_one_before():
    df = volume_frame({4: 1, 5: 2, 24: 3})  # 25 rows: the window is rows 5-24
    assert down_day_volumes(df) == [2.0, 3.0]


# --- #7-#10: range compression --------------------------------------------------------------------

@pytest.mark.parametrize("mean_tr, passes", [(2.10, True), (2.13, False)], ids=["7-at-boundary", "8-just-above"])
def test_7_8_range_ratio_boundary(mean_tr, passes):
    assert range_passes(range_ratio(mean_tr, 3.00)) is passes


def test_9_true_range_uses_the_prior_close():
    assert true_range(bars([(52, 50, 51, 1), (50, 48, 49, 1)])).iloc[-1] == 3


def test_10_an_atr_of_zero_is_not_evaluable():
    ratio = range_compression_ratio(bars([(100, 100, 100, 1)] * 20))
    assert ratio is None and range_passes(ratio) == NE


def test_range_needs_fifteen_sessions():
    assert range_compression_ratio(bars([(101, 99, 100, 1)] * 14)) is None
    assert range_compression_ratio(bars([(101, 99, 100, 1)] * 15)) == pytest.approx(1.0)


# --- #11-#15: close position in range -------------------------------------------------------------

@pytest.mark.parametrize(
    "close, passes", [(104.50, True), (104.49, False)], ids=["11-at-boundary", "12-just-below"]
)
def test_11_12_cpr_boundary(close, passes):
    average = average_close_position(bars([(110, 100, close, 1)] * 3))
    assert average == pytest.approx((close - 100) / 10) and cpr_passes(average) is passes


def test_13_a_flat_bar_counts_as_the_middle():
    assert close_position(100, 100, 100) == 0.5


def test_14_close_at_the_high():
    assert close_position(50, 45, 50) == 1.0


def test_15_close_at_the_low():
    assert close_position(50, 45, 45) == 0.0


def test_cpr_needs_three_sessions():
    assert average_close_position(bars([(110, 100, 105, 1)] * 2)) is None and cpr_passes(None) == NE


# --- #16-#24: the combination ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "mode, verdicts, expected",
    [
        ("or", (True, False, False), (L2_PASS, ["volume"])),
        ("or", (False, False, False), (L2_FAIL, [])),
        ("or", (True, True, True), (L2_PASS, ["volume", "range", "cpr"])),
        ("or", (NE, False, False), (L2_FAIL, [])),
        ("or", (NE, False, True), (L2_PASS, ["cpr"])),
        ("2of3", (True, True, False), (L2_PASS, ["volume", "range"])),
        ("2of3", (True, False, False), (L2_FAIL, [])),
        ("and", (True, True, True), (L2_PASS, ["volume", "range", "cpr"])),
        ("and", (True, True, False), (L2_FAIL, [])),
    ],
    ids=[str(n) for n in range(16, 25)],
)
def test_16_to_24_combination(monkeypatch, mode, verdicts, expected):
    monkeypatch.setattr(l2, "SB_L2_EXHAUST_MODE", mode)
    assert combine_buckets(*verdicts) == expected


# --- #25, #26: L1 comes first ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "l1_state, result", [(L1_FAIL, L2_FAIL), (L1_NOT_EVALUABLE, L2_NOT_EVALUABLE)], ids=["25", "26"]
)
def test_25_26_buckets_are_not_evaluated_without_an_l1_pass(l1_state, result):
    out = evaluate_l2(bars([(110, 100, 109, 1)] * 30), l1_state)  # CPR would pass if it were looked at
    assert out.result == result and out.pass_reasons == []
    assert [out.vol_ratio, out.vol_pass, out.range_ratio, out.range_pass, out.cpr_avg, out.cpr_pass] == [None] * 6


# --- the whole of L2 on a frame -------------------------------------------------------------------

def test_an_l1_pass_evaluates_all_three_buckets_and_logs_each():
    out = evaluate_l2(bars([(110, 100, 109, 1)] * 30), L1_PASS)
    assert (out.result, out.pass_reasons) == (L2_PASS, ["cpr"])
    assert (out.vol_pass, out.vol_ratio, out.vol_recent_n_actual, out.vol_total_down_days) == (NE, None, None, 0)
    assert (out.range_ratio, out.range_pass, out.cpr_avg, out.cpr_pass) == (1.0, False, 0.9, True)


def test_a_partial_daily_bar_is_ignored():
    days = trading_days("2026-11-27", 320)
    full = prices(walk(320, seed=9, drift=-0.003), days)
    now = et("2026-11-27T15:00")  # the last row is today and in progress
    with_partial = evaluate_short_bursts("XYZ", add_short_bursts_indicators(full, now=now))
    without = evaluate_short_bursts("XYZ", add_short_bursts_indicators(full.iloc[:-1], now=now))
    assert with_partial.l1.evaluated_session == without.l1.evaluated_session == "2026-11-25"
    assert {**with_partial.diagnostics, "sb_partial_dropped": None} == {**without.diagnostics, "sb_partial_dropped": None}
