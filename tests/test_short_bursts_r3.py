"""Short Bursts L1 + L2 R3 (change note 2026-12-16): Max Stretch Carry (S1-S6), EMA Proximity Path B
(P1-P10), the weekly MACD histogram bucket (M1-M10) and the integration rows (I1-I4; I5, the R2 fixtures
unchanged, is the rest of the suite). Numbered as in the note.

Rule-level fixtures set the derived columns by hand (as test_short_bursts.py does); the window, warm-up
and completed-week fixtures run real prices through add_short_bursts_indicators with a fixed clock.
"""

import json
import re

import pandas as pd
import pytest

from src.data_engine import macd_hist, resample_ohlcv
from src.setups import short_bursts
from src.setups.short_bursts import gates
from src.setups.short_bursts.combine import STATUS_DEVELOPING, STATUS_PRIMED, evaluate_short_bursts
from src.setups.short_bursts.gates import add_short_bursts_indicators
from src.setups.short_bursts.l2 import (
    BUCKET_NOT_EVALUABLE as NE,
    L2_FAIL,
    L2_PASS,
    combine_buckets,
    evaluate_l2,
    macd_hist_passes,
)
from src.setups.short_bursts.rules_engine import L1_FAIL, L1_PASS, evaluate_stock
from src.setups.short_bursts.status_mapping import row_text
from tests.sb_frames import et, prices, trading_days, walk


def row_df(**changes) -> pd.DataFrame:
    """One completed session that passes all five L1 gates through Path A (7.0% below EMA21, tier B), with
    no EMA within 3% and no MACD history; override to vary."""
    row = {
        "date": pd.Timestamp("2026-11-27"), "close": 50.0, "high": 51.0, "low": 49.0, "volume": 1_000_000,
        "sb_wk_bars": 40, "sb_wk_k": 22.0, "sb_wk_d": 20.0,
        "sb_k": 40.0, "sb_k_prev": 35.0, "sb_k_prev2": 36.0,  # R5: 40 is the first up day (a second up day no longer turns the daily)
        "sb_wk_k2": 19.0, "sb_wk_k3": 18.0, "sb_wk_end": "2026-11-27",
        "sb_roc_pct": -2.0, "sb_atr_pct": 4.0, "sb_below_ema21_pct": 7.0,
        "sb_wk_last": "2026-11-27", "sb_partial_dropped": False,
        "sb_dist_ema21_pct": -7.0, "sb_dist_ema50_pct": -8.0, "sb_dist_ema200_pct": -15.0,
        **changes,
    }
    return pd.DataFrame([row])


def l1(**changes):
    return evaluate_stock("XYZ", row_df(**changes))


def dist(close: float, ema: float) -> float:
    """The distance as the gates compute it (percent, positive above the EMA)."""
    return float(100 * (close / ema - 1))


# --- S1-S6: Max Stretch Carry ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "name, today, peak, path_a, carried, tier",
    [
        ("S1 carry saves qualification", 4.0, 9.0, True, True, "A"),
        ("S2 no carry needed", 7.0, 7.0, True, False, "B"),
        ("S4 carry reaches tier A", 5.0, 8.0, True, True, "A"),
        ("S5 carry, tier B", 4.0, 6.5, True, True, "B"),
        ("carry still short of 6.0", 4.0, 5.9, False, False, "B"),
    ],
    ids=lambda v: v if isinstance(v, str) and v.startswith("S") else None,
)
def test_stretch_carry_rule_level(name, today, peak, path_a, carried, tier):
    result = l1(sb_below_ema21_pct=today, sb_peak_below_ema21_pct=peak)
    d = result.diagnostics
    assert d["below_ema21_pct"] == today  # tonight's fresh value is still what is logged under the old name
    assert (d["peak_below_ema21_pct"], d["effective_below_ema21_pct"]) == (peak, max(today, peak))
    assert (d["sb_stretch_gate"], d["stretch_carried"], d["stretch_tier"]) == (path_a, carried, tier), name
    assert result.l1_state == (L1_PASS if path_a else L1_FAIL)
    assert d["l1_path"] == ("A" if path_a else None)


def closes_with_dip(flat: int, dip_to: float, recover: int) -> pd.Series:
    """`flat` sessions at 100, one at `dip_to`, then `recover` sessions back at 100."""
    return pd.Series([100.0] * flat + [dip_to] + [100.0] * recover)


def below_series(close: pd.Series) -> pd.Series:
    ema = close.ewm(span=21, adjust=False).mean()
    return 100 * (ema - close) / ema


def test_s3_a_peak_outside_the_window_does_not_count():
    close = closes_with_dip(flat=30, dip_to=88.0, recover=12)  # the dip is 12 sessions back, the window is 10
    below = below_series(close)
    window = below.iloc[-gates.SB_L1_STRETCH_CARRY_SESSIONS:]
    assert below.idxmax() == 30 and below.idxmax() < len(close) - gates.SB_L1_STRETCH_CARRY_SESSIONS
    peak = gates._peak_below_ema21_pct(close)
    assert peak == pytest.approx(window.max()) and peak < below.max()
    # the dip is still deep enough that the gate would have passed had it counted
    assert below.max() >= 6.0 and peak < 6.0
    d = l1(sb_below_ema21_pct=below.iloc[-1], sb_peak_below_ema21_pct=peak).diagnostics
    assert d["effective_below_ema21_pct"] == pytest.approx(peak, abs=0.01)
    assert d["sb_stretch_gate"] is False and d["stretch_carried"] is False and "stretch" in d["fail_reasons"]


def test_the_window_includes_tonight_and_the_dip_inside_it_counts():
    close = closes_with_dip(flat=30, dip_to=88.0, recover=5)
    assert gates._peak_below_ema21_pct(close) == pytest.approx(below_series(close).iloc[30])


def test_s6_fewer_sessions_than_the_window_uses_what_is_there():
    # 23 sessions: only 3 are past the 21-session warm-up, so the peak is over those 3 (not 10).
    close = closes_with_dip(flat=20, dip_to=90.0, recover=2)
    below = below_series(close)
    assert gates._peak_below_ema21_pct(close) == pytest.approx(below.iloc[20:].max())
    # Under 21 sessions the EMA is not warmed up (the existing convention for every EMA reading): None,
    # so the carry adds nothing and tonight's own reading (also None) decides. L1 is NOT_EVALUABLE then anyway.
    assert gates._peak_below_ema21_pct(close.iloc[:3]) is None


def test_the_peak_is_recomputed_from_bars_each_night_not_stored():
    days = trading_days("2026-11-27", 320)
    df = prices(walk(320, seed=3, drift=-0.003), days)
    now = et("2026-11-30T10:00")
    cut = add_short_bursts_indicators(df, now=now)
    peak = cut["sb_peak_below_ema21_pct"].iloc[-1]
    close = cut["close"]
    assert peak == pytest.approx(below_series(close).iloc[-gates.SB_L1_STRETCH_CARRY_SESSIONS:].max())
    assert (cut["sb_peak_below_ema21_pct"] == peak).all()  # the same value on every row; only the last is read


# --- P1-P10: EMA Proximity Path B ------------------------------------------------------------------

EMA_CLOSE_COLUMN = {
    "weekly_ema50": "sb_wk_ema50_dist_pct", "weekly_ema200": "sb_wk_ema200_dist_pct",
    "daily_ema50": "sb_dist_ema50_pct", "daily_ema200": "sb_dist_ema200_pct",
}


def bounce(name, close_dist, low_dist=-1.0, from_above=True) -> dict:
    """Row columns that give one EMA the R5 bounce shape (L1 R5, 2026-12-21): the price came from above
    (`from_above`), the pullback low sat `low_dist` percent from the EMA and the close `close_dist` percent
    above it. Defaults pass all three tests; change one value to fail that test."""
    return {
        EMA_CLOSE_COLUMN[name]: close_dist,
        f"sb_sup_{name}_from_above": from_above, f"sb_sup_{name}_low_dist_pct": low_dist,
    }


def path_b(**changes):
    """Path A fails (4.0% below EMA21, peak 4.0%); override the EMA distances to put Path B in or out."""
    return l1(sb_below_ema21_pct=4.0, sb_peak_below_ema21_pct=4.0, **changes)


def test_p1_within_plus_3_of_weekly_ema200():
    d = path_b(**bounce("weekly_ema200", dist(102, 100))).diagnostics
    assert (d["ema_proximity_pass"], d["ema_proximity_emas"], d["l1_path"]) == (True, ["weekly_ema200"], "B")
    assert d["weekly_ema200_dist_pct"] == 2.0


def test_p2_within_minus_3_of_daily_ema50():
    # R5: the old fixture put the CLOSE at 97.5 (under the EMA); now the pullback LOW is 97.5 and the close is back above
    d = path_b(**bounce("daily_ema50", dist(101, 100), low_dist=dist(97.5, 100))).diagnostics
    assert (d["ema_proximity_pass"], d["ema_proximity_emas"]) == (True, ["daily_ema50"])


def test_p3_exactly_on_the_boundary_is_inclusive():
    # dist(97, 100) may land a hair either side of -3.0 as a float; the tolerance covers it. R5: the pullback
    # low is tested at both edges, and the close at its upper edge (it may not be below the EMA at all).
    for low in (dist(97, 100), dist(103, 100), -3.0, 3.0):
        assert path_b(**bounce("daily_ema200", 1.0, low_dist=low)).diagnostics["ema_proximity_pass"] is True
    for close in (dist(103, 100), 3.0, 0.0):
        assert path_b(**bounce("daily_ema200", close)).diagnostics["ema_proximity_pass"] is True


def test_p4_just_outside_the_boundary_does_not_contribute():
    # R5: the pullback low (96.9) fell too far; the close (101) is fine
    d = path_b(**bounce("daily_ema200", dist(101, 100), low_dist=dist(96.9, 100))).diagnostics
    assert (d["ema_proximity_pass"], d["ema_proximity_emas"], d["l1_path"]) == (False, [], None)
    # the rounded logged copy (2 decimals) must not decide: -3.004 logs as -3.0 but is outside
    d = path_b(**bounce("daily_ema200", 1.0, low_dist=-3.004)).diagnostics
    assert d["daily_ema200_low_dist_pct"] == -3.0 and d["ema_proximity_pass"] is False


def test_p5_multiple_emas_in_range_are_all_listed():
    d = path_b(**bounce("weekly_ema200", 1.0), **bounce("daily_ema200", 2.0)).diagnostics  # R5: daily close -2.0 -> +2.0
    assert d["ema_proximity_emas"] == ["weekly_ema200", "daily_ema200"]


def test_p6_no_ema_in_range_fails_on_stretch():
    result = path_b(sb_wk_ema50_dist_pct=10.0, sb_wk_ema200_dist_pct=-20.0)
    d = result.diagnostics
    assert (d["ema_proximity_pass"], d["ema_proximity_emas"]) == (False, []) and d["sb_stretch_gate"] is False
    assert result.l1_state == L1_FAIL and d["fail_reasons"] == ["stretch"]


def test_p7_path_b_alone_is_tier_b_and_logs_path_b():
    d = path_b(**bounce("daily_ema50", 0.5)).diagnostics
    assert (d["stretch_tier"], d["l1_path"], d["sb_stretch_gate"]) == ("B", "B", True)


def test_p8_both_paths_take_tier_a_from_path_a():
    result = l1(sb_below_ema21_pct=9.0, sb_peak_below_ema21_pct=9.0, **bounce("daily_ema50", 2.0))  # R5: close -2.0 -> +2.0
    assert (result.diagnostics["stretch_tier"], result.diagnostics["l1_path"]) == ("A", "A+B")
    assert result.l1_state == L1_PASS


def test_p9_path_b_passing_does_not_excuse_the_other_gates():
    result = path_b(**bounce("weekly_ema50", 1.0), sb_k=55.0, sb_k_prev=45.0, sb_k_prev2=46.0)  # R5: close -1.0 -> +1.0; k_prev2 44 -> 46 (a first up day)
    assert result.l1_state == L1_FAIL and result.diagnostics["fail_reasons"] == ["daily"]
    assert result.diagnostics["ema_proximity_pass"] is True


def test_p10_an_uncomputable_ema_is_null_and_the_others_are_still_checked():
    d = path_b(**bounce("weekly_ema200", None), **bounce("daily_ema50", 1.5)).diagnostics
    assert d["weekly_ema200_dist_pct"] is None
    assert d["ema_proximity_emas"] == ["daily_ema50"] and d["l1_path"] == "B"
    d = path_b(sb_wk_ema200_dist_pct=float("nan")).diagnostics  # NaN counts as not computable too
    assert d["weekly_ema200_dist_pct"] is None and d["ema_proximity_pass"] is False


def test_path_b_with_every_ema_null_fails():
    assert path_b().diagnostics["ema_proximity_pass"] is False


def test_path_b_only_in_capitulation_keeps_tier_a():
    """Decided by Satwik 2026-12-16: the R2 capitulation rule still gives tier A on a Path-B-only row."""
    d = path_b(**bounce("daily_ema50", 0.5), sb_roc_pct=-20.0).diagnostics
    assert (d["l1_path"], d["capitulation"], d["stretch_tier"]) == ("B", True, "A")


def test_path_b_does_not_use_the_carry():
    # the EMA test reads tonight's close only: a deep earlier stretch with no EMA near tonight does not make Path B
    d = l1(sb_below_ema21_pct=4.0, sb_peak_below_ema21_pct=9.0).diagnostics
    assert d["l1_path"] == "A" and d["ema_proximity_pass"] is False


def test_the_weekly_readings_come_from_completed_weeks_and_the_ema200_is_null_on_the_fetched_history():
    days = trading_days("2026-11-27", 520)  # about what a 750-calendar-day fetch holds
    out = add_short_bursts_indicators(prices(walk(520, seed=5, drift=-0.001), days), now=et("2026-11-30T10:00"))
    last = out.iloc[-1]
    assert pd.isna(last["sb_wk_ema200_dist_pct"])  # ~104 weeks < 200: never computable on the shared fetch
    weekly = resample_ohlcv(prices(walk(520, seed=5, drift=-0.001), days), "W-FRI")
    expected = 100 * (last["close"] / weekly["close"].ewm(span=50, adjust=False).mean().iloc[-1] - 1)
    assert last["sb_wk_ema50_dist_pct"] == pytest.approx(expected)
    assert last["sb_dist_ema200_pct"] is not None and not pd.isna(last["sb_dist_ema200_pct"])


# --- M1-M10: weekly MACD histogram contraction -----------------------------------------------------

@pytest.mark.parametrize(
    "name, h3, h2, h1, expected",
    [
        ("M1 classic contraction", -5.0, -3.0, -1.0, True),
        ("M2 contraction crossing zero", -2.0, -0.5, 1.0, True),
        ("M3 W1 worse again", -5.0, -3.0, -4.0, False),
        ("M4 flat, W2 not strictly above W3", -3.0, -3.0, -2.0, False),
        ("M5 starts positive", 1.0, 2.0, 3.0, False),
        ("W1 flat, not strictly above W2", -3.0, -2.0, -2.0, False),
        ("H[W3] exactly 0 is not negative", 0.0, 1.0, 2.0, False),
    ],
    ids=lambda v: v.split()[0] if isinstance(v, str) and v.startswith("M") else None,
)
def test_macd_hist_bucket_rule(name, h3, h2, h1, expected):
    assert macd_hist_passes(h1, h2, h3) is expected, name


def test_m6_not_enough_history_is_not_evaluable():
    assert macd_hist_passes(None, None, None) == NE and macd_hist_passes(-1.0, float("nan"), -3.0) == NE
    # real prices: 150 sessions is ~30 weekly closes, short of the 36 the MACD(12,26,9) three-bar read needs (26 + 9 - 1 for the signal, 2 more weeks)
    days = trading_days("2026-11-27", 150)
    short = add_short_bursts_indicators(prices(walk(150, seed=2), days), now=et("2026-11-30T10:00"))
    assert short[["sb_macd_h1", "sb_macd_h2", "sb_macd_h3"]].iloc[-1].isna().all()
    assert gates.SB_L2_MACD_MIN_WEEKS == 36


def test_m7_to_m9_the_bucket_in_the_or_logic():
    assert combine_buckets(False, False, False, True) == (L2_PASS, ["macd_hist"])  # M7
    assert combine_buckets(False, False, False, NE) == (L2_FAIL, [])  # M8
    assert combine_buckets(False, False, True, NE) == (L2_PASS, ["cpr"])  # M9
    assert combine_buckets(True, True, True, True)[1] == ["volume", "range", "cpr", "macd_hist"]


def test_the_other_modes_count_four_buckets_when_the_fourth_is_given(monkeypatch):
    from src.setups.short_bursts import l2
    monkeypatch.setattr(l2, "SB_L2_EXHAUST_MODE", "and")
    assert combine_buckets(True, True, True, False) == (L2_FAIL, [])
    assert combine_buckets(True, True, True, True)[0] == L2_PASS
    monkeypatch.setattr(l2, "SB_L2_EXHAUST_MODE", "2of3")
    assert combine_buckets(False, False, True, True)[0] == L2_PASS


def l2_frame(**macd) -> pd.DataFrame:
    """30 sessions on which volume (no down days) is not evaluable, range fails (1.0) and cpr fails (0.05)."""
    frame = pd.DataFrame({"high": 110.0, "low": 100.0, "close": 100.5, "volume": 1}, index=range(30))
    frame.insert(0, "date", trading_days("2026-11-27", 30))
    for name, value in {"sb_macd_h1": None, "sb_macd_h2": None, "sb_macd_h3": None, **macd}.items():
        frame[name] = value
    return frame


def test_m7_through_evaluate_l2_on_a_frame():
    out = evaluate_l2(l2_frame(sb_macd_h1=-1.0, sb_macd_h2=-3.0, sb_macd_h3=-5.0), L1_PASS)
    assert (out.result, out.pass_reasons, out.macd_hist_pass) == (L2_PASS, ["macd_hist"], True)
    assert (out.vol_pass, out.range_pass, out.cpr_pass) == (NE, False, False)
    out = evaluate_l2(l2_frame(), L1_PASS)  # M8: nothing passes and the macd bucket cannot be judged
    assert (out.result, out.pass_reasons, out.macd_hist_pass) == (L2_FAIL, [], NE)


def test_m10_the_in_progress_week_is_ignored():
    days = trading_days("2026-11-25", 330)  # the last row is Wednesday; Thursday 26th is Thanksgiving, Friday is half a day
    df = prices(walk(330, seed=11, drift=-0.002), days)
    out = add_short_bursts_indicators(df, now=et("2026-11-25T17:00"))
    last = out.iloc[-1]
    weekly = resample_ohlcv(df, "W-FRI")
    assert weekly["date"].iloc[-1] == pd.Timestamp("2026-11-27")  # the in-progress week's bar exists in the raw data
    completed = macd_hist(weekly["close"].iloc[:-1], 12, 26, 9)
    with_partial = macd_hist(weekly["close"], 12, 26, 9)
    assert [last["sb_macd_h1"], last["sb_macd_h2"], last["sb_macd_h3"]] == pytest.approx(
        [completed.iloc[-1], completed.iloc[-2], completed.iloc[-3]]
    )
    assert abs(last["sb_macd_h1"] - with_partial.iloc[-1]) > 1e-6  # it would have changed the reading


# --- I1-I5: integration ------------------------------------------------------------------------------

MACD_CONTRACTING = {"sb_macd_h1": -1.0, "sb_macd_h2": -3.0, "sb_macd_h3": -5.0}


def test_i1_path_b_with_only_the_macd_bucket_is_developing():
    result = evaluate_short_bursts("XYZ", row_df(
        sb_below_ema21_pct=4.0, sb_peak_below_ema21_pct=4.0, **bounce("daily_ema200", 1.0), **MACD_CONTRACTING))  # R5: close -1.0 -> +1.0
    d = result.diagnostics
    assert (result.l1.l1_state, d["l1_path"], d["stretch_tier"]) == (L1_PASS, "B", "B")
    assert (result.l2.result, result.l2.pass_reasons, d["macd_hist_pass"]) == (L2_PASS, ["macd_hist"], True)
    assert result.status == STATUS_DEVELOPING  # the note's table title says Primed; its expected result says Developing
    json.dumps(short_bursts.serialize(result), allow_nan=False)


def test_i2_path_a_through_the_carry_with_an_existing_bucket_is_primed():
    frame = pd.concat([row_df(sb_below_ema21_pct=4.0, sb_peak_below_ema21_pct=8.0, high=110.0, low=100.0, close=109.0)] * 30)
    frame = frame.reset_index(drop=True)
    result = evaluate_short_bursts("XYZ", frame)
    d = result.diagnostics
    assert (d["l1_path"], d["stretch_carried"], d["stretch_tier"]) == ("A", True, "A")
    assert (result.l2.result, result.l2.pass_reasons) == (L2_PASS, ["cpr"]) and result.status == STATUS_PRIMED


def plain(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


@pytest.mark.parametrize(
    "reasons, text",
    [
        (["volume", "macd_hist"], "Oversold ✓ (deep) Exhaustion ✓ (vol, macd) | QQQ ✓ (weak)"),  # I3
        (["volume", "range", "cpr", "macd_hist"], "Oversold ✓ (deep) Exhaustion ✓ (vol, range, cpr, macd) | QQQ ✓ (weak)"),  # I4
        (["macd_hist"], "Oversold ✓ (deep) Exhaustion ✓ (macd) | QQQ ✓ (weak)"),
    ],
    ids=["I3", "I4", "macd alone"],
)
def test_i3_i4_the_row_text_names_the_macd_bucket(reasons, text):
    stored = {
        "status": STATUS_PRIMED, "l1_state": L1_PASS, "l2_result": L2_PASS, "qqq_display": "weak",
        "diagnostics": {"sb_l2_result": L2_PASS, "sb_l2_pass_reasons": reasons, "stretch_tier": "A", "capitulation": False},
    }
    assert plain(row_text(stored)) == text


def test_every_r3_logged_field_is_written_and_json_safe():
    days = trading_days("2026-11-27", 520)
    out = add_short_bursts_indicators(prices(walk(520, seed=5, drift=-0.003), days), now=et("2026-11-30T10:00"))
    stored = short_bursts.serialize(short_bursts.evaluate("XYZ", out))
    d = stored["diagnostics"]
    fields = (
        "peak_below_ema21_pct", "effective_below_ema21_pct", "stretch_carried", "below_ema21_pct",
        "weekly_ema50_dist_pct", "weekly_ema200_dist_pct", "daily_ema50_dist_pct", "daily_ema200_dist_pct",
        "ema_proximity_pass", "ema_proximity_emas", "l1_path",
        "macd_hist_w1", "macd_hist_w2", "macd_hist_w3", "macd_hist_pass",
    )
    assert [f for f in fields if f not in d] == []
    assert d["weekly_ema200_dist_pct"] is None and d["weekly_ema50_dist_pct"] is not None
    assert d["daily_ema50_dist_pct"] == round(d["sb_dist_ema50_pct"], 2)
    json.dumps(stored, allow_nan=False)
