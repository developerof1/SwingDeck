"""Short Bursts L1 rule 5, the stochastic turn (change note R2, 2026-12-14). Fixture numbers are the
note's: T1-T19 the turn logic, G1-G13 the gate. L1L2 R4 (2026-12-20) removed the 2.0-point minimum on a rise (any
strict rise in K now turns it) and kept deceleration, so the cases that sat on the old boundary are changed
(T1, T14, T15-short) and R4's own T1-R4..T6-R4 are added; everything else is R2's, unchanged. K values are fed directly where the note allows; the
week-completion, no-look-ahead and not-evaluable fixtures run real prices through the gates."""

import csv

import numpy as np
import pandas as pd
import pytest

from src.data_engine import resample_ohlcv, stochastic
from src.setups.short_bursts import roc_warnings, rules_engine
from src.setups.short_bursts.gates import SB_STOCH, add_short_bursts_indicators
from src.setups.short_bursts.rules_engine import (
    L1_FAIL,
    L1_NOT_EVALUABLE,
    L1_PASS,
    TURN_FIELDS,
    evaluate_stock,
    turn_fields,
)
from tests.sb_frames import et, prices, trading_days, walk
from tests.test_short_bursts import row_df

FLAT = (20.0, 20.0, 20.0)  # a timeframe that does not turn, newest first

# Gate setups, on top of row_df (which turns in both timeframes).
NO_DAILY = {"sb_k_prev2": 46.0, "sb_k_prev": 43.0, "sb_k": 40.0}
NO_WEEKLY = {"sb_wk_k3": 30.0, "sb_wk_k2": 26.0, "sb_wk_k": 22.0}
DAILY_DECEL = {"sb_k_prev2": 50.0, "sb_k_prev": 42.0, "sb_k": 40.0}


def daily_type(k2, k1, k0):
    return turn_fields(k0, k1, k2, *FLAT)["sb_daily_turn_type"]


def weekly_type(w3, w2, w1):
    return turn_fields(*FLAT, w1, w2, w3)["sb_weekly_turn_type"]


@pytest.mark.parametrize(
    "ks, expected",
    [
        ((30.00, 30.00, 31.99), "rise"),   # T1 (R4: was "none" under the 2.0-point minimum)
        ((30.00, 30.00, 32.00), "rise"),   # T2
        ((30.00, 28.00, 31.00), "rise"),   # T3
        ((30.00, 33.00, 36.00), "none"),   # T4 (R5: was "rise"; the 2nd up day no longer counts - F2 in the R5 note)
        ((40.00, 34.00, 31.00), "decel"),  # T5
        ((40.00, 34.00, 30.99), "none"),   # T6
        ((40.00, 38.00, 32.00), "none"),   # T7
        ((40.00, 35.00, 35.00), "decel"),  # T8
        ((31.00, 30.00, 30.00), "decel"),  # T9
        ((30.00, 29.01, 29.01), "none"),   # T10
        ((27.15, 33.45, 32.49), "none"),   # T11
        ((33.45, 32.49, 25.51), "none"),   # T12
        ((51.50, 30.50, 11.00), "none"),   # T13
        ((30.50, 11.00, 11.50), "rise"),   # T14 (R4: was "decel"; +0.5 is a rise now)
        ((10.00, 9.50, 9.51), "rise"),     # T1-R4 any increase qualifies
        ((10.00, 9.50, 9.50), "none"),     # T2-R4 flat is not a rise (and a 0.5 fall before it is not a decel)
        ((5.00, 1.00, 1.01), "rise"),      # T3-R4 small increase at the floor
        ((40.00, 34.00, 33.50), "decel"),  # T4-R4 decel still works
        ((30.00, 30.00, 31.50), "rise"),   # T5-R4 the old 2-point boundary is irrelevant
        ((10.00, 0.00, 0.01), "rise"),     # 0.00 -> 0.01
    ],
    ids=[f"T{n}" for n in range(1, 15)] + ["T1-R4", "T2-R4", "T3-R4", "T4-R4", "T5-R4", "floor-zero"],
)
def test_daily_turn_type(ks, expected):
    assert daily_type(*ks) == expected


@pytest.mark.parametrize(
    "ks, expected",
    [
        ((20.00, 20.00, 21.99), "rise"), ((20.00, 20.00, 22.00), "rise"),   # T15 (R4: 21.99 is a rise now)
        ((30.00, 25.00, 25.01), "rise"),                                    # T6-R4
        ((45.00, 30.00, 22.50), "decel"), ((45.00, 30.00, 22.40), "none"),  # T16
    ],
    ids=["T15-short", "T15", "T6-R4", "T16", "T16-short"],
)
def test_weekly_turn_type(ks, expected):
    assert weekly_type(*ks) == expected


def test_boundaries_survive_floating_point_noise():
    assert 0.1 + 0.2 != 0.3  # the two K values below differ only in the last bits: a flat K, not a rise
    assert daily_type(0.1, 0.1 + 0.2, 0.3) == "none"
    assert daily_type(30.3, 30.3, 32.3) == "rise"


@pytest.mark.parametrize("missing", ["sb_k", "sb_k_prev", "sb_k_prev2", "sb_wk_k", "sb_wk_k2", "sb_wk_k3"])
def test_any_missing_k_means_no_turn_types_and_no_turn(missing):
    log = evaluate_stock("XYZ", row_df(**{missing: float("nan")})).diagnostics
    assert log["sb_daily_turn_type"] is None and log["sb_weekly_turn_type"] is None
    assert log["sb_turn_ok"] is False and "turn" in log["fail_reasons"]


# --- T17-T19: completed weeks only, through real prices ------------------------------------------

def rally_prices(end: str) -> pd.DataFrame:
    """A steady slide to Friday 2026-06-05, then a sharp rally from Monday 2026-06-08 to `end`."""
    days = trading_days(end, 200)
    rally = int((days >= pd.Timestamp("2026-06-08")).sum())
    slide = 100 * 0.995 ** np.arange(len(days) - rally)
    return prices(np.append(slide, slide[-1] * 1.08 ** np.arange(1, rally + 1)), days)


def logged(end: str, now: str, df: pd.DataFrame | None = None) -> dict:
    df = rally_prices(end) if df is None else df
    return evaluate_stock("XYZ", add_short_bursts_indicators(df, now=et(now))).diagnostics


def weekly_fields(log: dict) -> dict:
    return {name: log[name] for name in TURN_FIELDS if name.startswith("sb_weekly")}


def test_t17_in_progress_week_is_ignored():
    midweek = rally_prices("2026-06-10")
    partial_k = stochastic(resample_ohlcv(midweek, "W-FRI"), *SB_STOCH)[0]
    assert partial_k.iloc[-1] - partial_k.iloc[-2] >= 2.0  # counting the open week would give a rise
    log = logged("2026-06-10", "2026-06-10T17:00", midweek)
    assert log["sb_weekly_turn_type"] == "none" and log["sb_weekly_week_end_date"] == "2026-06-05"
    assert log["sb_weekly_k_1"] == pytest.approx(partial_k.iloc[-2])


def test_t18_same_weekly_values_all_week_then_friday_moves():
    full = rally_prices("2026-06-12")
    seen = []
    for day in ("2026-06-08", "2026-06-09", "2026-06-10", "2026-06-11"):
        cut = full[full["date"] <= pd.Timestamp(day)]
        seen.append(weekly_fields(logged(day, f"{day}T17:00", cut)))
    assert all(one == seen[0] for one in seen) and seen[0]["sb_weekly_week_end_date"] == "2026-06-05"
    friday = weekly_fields(logged("2026-06-12", "2026-06-12T17:00", full))
    assert friday["sb_weekly_week_end_date"] == "2026-06-12"
    assert friday["sb_weekly_k_2"] == pytest.approx(seen[0]["sb_weekly_k_1"])


def test_t19_holiday_week_completes_on_thursday():
    # Friday 2026-06-19 is Juneteenth.
    log = logged("2026-06-18", "2026-06-18T17:00")
    assert log["sb_weekly_week_end_date"] == "2026-06-18"
    assert log["sb_last_week"] == "2026-06-19"  # the existing field still names the week's Friday


# --- G1-G8: the gate -----------------------------------------------------------------------------

def outcome(**changes):
    result = evaluate_stock("XYZ", row_df(**changes))
    return result.l1_state, result.diagnostics["fail_reasons"], result.diagnostics["sb_turn_source"]


@pytest.mark.parametrize(
    "changes, expected",
    [
        (NO_WEEKLY, (L1_FAIL, ["turn"], "daily")),                              # G1 rise
        ({**NO_WEEKLY, **DAILY_DECEL}, (L1_FAIL, ["turn"], "daily")),           # G1 decel
        (NO_DAILY, (L1_FAIL, ["turn"], "weekly")),                              # G2
        ({}, (L1_PASS, [], "both")),                                            # G3
        (DAILY_DECEL, (L1_PASS, [], "both")),                                   # G3, daily decel
        ({**NO_DAILY, **NO_WEEKLY}, (L1_FAIL, ["turn"], "none")),               # G4
        ({"sb_wk_d": 50.0}, (L1_FAIL, ["weekly"], "both")),                     # G6
        ({"sb_k_prev2": 47.0, "sb_k_prev": 46.0, "sb_k": 50.0}, (L1_FAIL, ["daily"], "both")),  # G7 (R5: k_prev2 44 -> 47 so 50 is the first up day)
        ({**NO_DAILY, **NO_WEEKLY, "sb_atr_pct": 2.99}, (L1_FAIL, ["atr", "turn"], "none")),    # G8
    ],
    ids=["G1-rise", "G1-decel", "G2", "G3", "G3-decel", "G4", "G6", "G7", "G8"],
)
def test_gate(changes, expected):
    assert outcome(**changes) == expected


@pytest.mark.parametrize(
    "changes, expected",
    [
        (NO_WEEKLY, L1_PASS), (NO_DAILY, L1_PASS), ({}, L1_PASS), ({**NO_DAILY, **NO_WEEKLY}, L1_FAIL),
    ],
    ids=["daily-only", "weekly-only", "both", "neither"],
)
def test_g5_either_mode(monkeypatch, changes, expected):
    monkeypatch.setattr(rules_engine, "SB_L1_TURN_TIMEFRAMES", "either")
    assert outcome(**changes)[0] == expected


def test_g9_yesterdays_turn_does_not_carry_over():
    yesterday = evaluate_stock("XYZ", row_df(sb_k_prev2=33.0, sb_k_prev=32.0, sb_k=35.0))  # R5: k_prev2 30 -> 33, a first up day
    today = evaluate_stock("XYZ", row_df(sb_k_prev2=32.0, sb_k_prev=35.0, sb_k=30.0))
    assert yesterday.l1_state == L1_PASS
    assert today.l1_state == L1_FAIL and today.diagnostics["fail_reasons"] == ["turn"]


def nightly(df: pd.DataFrame, session: pd.Timestamp, now) -> dict:
    cut = df[df["date"] <= session]
    result = evaluate_stock("XYZ", add_short_bursts_indicators(cut, now=now))
    return {"state": result.l1_state, "session": result.evaluated_session, **result.diagnostics,
            "sb_partial_dropped": None}


def test_g10_every_night_is_evaluated_from_scratch():
    days = trading_days("2026-11-27", 320)
    df = prices(walk(320, seed=3, drift=-0.003), days)
    now = et("2026-11-30T10:00")
    scratch = nightly(df, days[-1], now)
    for session in days[-4:]:
        last = nightly(df, session, now)
    assert last == scratch


def test_g11_a_past_session_computed_today_matches_that_night():
    days = trading_days("2026-11-27", 320)
    df = prices(walk(320, seed=3, drift=-0.003), days)
    today = et("2026-11-30T10:00")
    seen = set()
    for session in days[-30:]:
        that_night = nightly(df, session, et(f"{session.date().isoformat()}T17:00"))
        assert nightly(df, session, today) == that_night, session
        seen.add(that_night["sb_weekly_week_end_date"])
    assert len(seen) >= 5  # the weekly part really did move across these sessions


def test_g12_not_evaluable_has_null_turn_fields():
    for result in (
        evaluate_stock("XYZ", row_df(sb_wk_bars=29)),
        evaluate_stock("XYZ", add_short_bursts_indicators(
            prices(walk(90, seed=2), trading_days("2026-11-27", 90)), now=et("2026-11-30T10:00"))),
    ):
        assert result.l1_state == L1_NOT_EVALUABLE
        assert [result.diagnostics[name] for name in TURN_FIELDS] == [None] * len(TURN_FIELDS)


def test_g13_every_field_is_logged_and_the_roc_file_is_unchanged(tmp_path):
    result = evaluate_stock("XYZ", row_df(**NO_DAILY, sb_roc_pct=-20.0))
    log = result.diagnostics
    assert [name for name in TURN_FIELDS if log[name] is None] == []
    assert log["fail_reasons"] == ["turn"]
    assert (log["sb_daily_dk_now"], log["sb_daily_dk_prev"], log["sb_weekly_dk_now"]) == (-3.0, -3.0, 3.0)
    row = {"evaluated_session": "2026-11-27", "l1_state": result.l1_state, "capitulation": True,
           "status": "MONITORED", "diagnostics": log}
    roc_warnings.update_roc_warnings({"XYZ": row}, str(tmp_path))
    with open(tmp_path / roc_warnings.ROC_WARNINGS_FILENAME, newline="", encoding="utf-8") as f:
        [written] = list(csv.DictReader(f))
    assert list(written) == ["ticker", "date", "roc_pct", "l1_result", "final_status", "capitulation", "stretch_tier"]
    assert written["l1_result"] == "FAIL"
