"""Short Bursts L1 (docs/Short_Bursts_L1_Spec.md): the fixtures the spec lists - weekly gate at the
30 boundary, the four daily-gate cases (plus their edges), the capitulation tag at exactly -15%, a
Friday-holiday week completing on Thursday, under 30 weekly bars, a partial daily bar - and the
wiring around them (serialize, reason_for, the ROC warnings file and summary line). Revised for change
note R1 (2026-12-09): ATR and EMA21 gates, weekly D < 50, no daily turn clause, tier and fail_reasons.

Rule-level fixtures set the derived columns by hand; the calendar, completeness and ROC
fixtures run real prices through add_short_bursts_indicators with a fixed clock.
"""

import csv
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

import scripts.refresh_job as refresh_job
from src import nyse_calendar
from src.setups import short_bursts
from src.setups.short_bursts import roc_warnings, side_outputs
from src.setups.short_bursts.gates import (
    SB_CLOSE_BUFFER_MIN,
    SB_MIN_WEEKS,
    add_short_bursts_indicators,
    completed_sessions,
)
from src.setups.short_bursts.rules_engine import (
    L1_FAIL,
    L1_NOT_EVALUABLE,
    L1_PASS,
    evaluate_stock,
)
ET = ZoneInfo("America/New_York")


def et(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=ET)


# --- rule-level: the derived columns set by hand -------------------------------------------

def row_df(**changes) -> pd.DataFrame:
    """One completed session that passes all five L1 gates (tier B, no capitulation, a rise in
    both timeframes); override to vary. sb_below_ema21_pct is positive when the close is below EMA21."""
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


def state(**changes) -> str:
    return evaluate_stock("XYZ", row_df(**changes)).l1_state


# R1 rule 1: the weekly D limit moved from 30 to 50, so the V1 boundary fixtures (29.99 / 30.0 /
# 30.01) now sit at 49.99 / 50.0 / 50.01, and 30.0 - a fail in V1 - is now a pass.
@pytest.mark.parametrize(
    "wk_d, expected",
    [
        (49.99, L1_PASS), (50.0, L1_FAIL), (50.01, L1_FAIL),
        (30.0, L1_PASS), (45.0, L1_PASS), (0.0, L1_PASS), (float("nan"), L1_FAIL),
    ],
)
def test_weekly_gate_boundary_is_strictly_below_50(wk_d, expected):
    result = evaluate_stock("XYZ", row_df(sb_wk_d=wk_d))
    assert result.l1_state == expected
    assert result.diagnostics["sb_weekly_gate"] is (expected == L1_PASS)


# R1 rule 4: daily K below 50. Since R2 the direction matters too (rule 5), so every case here has a
# turn in its setup - k_prev2 is chosen to make a falling or flat K a deceleration - and only the daily
# gate decides. R1's "K between 30 and 50, falling" (no turn) is superseded: see the fixture below.
@pytest.mark.parametrize(
    "name, k, k_prev, k_prev2, expected",
    [
        ("K >= 50 (above), rising", 55.0, 45.0, 44.0, L1_FAIL),
        ("K >= 50 (above), falling", 55.0, 65.0, 90.0, L1_FAIL),
        ("K == 50 exactly, rising", 50.0, 45.0, 44.0, L1_FAIL),
        ("K == 50 exactly, falling", 50.0, 55.0, 70.0, L1_FAIL),
        ("K 49.99, falling but slowing", 49.99, 55.0, 70.0, L1_PASS),
        ("K 49.99, rising", 49.99, 45.0, 46.0, L1_PASS),  # R5: k_prev2 44 -> 46, the daily rise counts on the first up day only
        ("K between 30 and 50, falling but slowing", 40.0, 45.0, 57.0, L1_PASS),
        ("K between 30 and 50, rising", 40.0, 35.0, 36.0, L1_PASS),  # R5: k_prev2 34 -> 36, as above
        ("K between 30 and 50, unchanged after a fall", 40.0, 40.0, 45.0, L1_PASS),
        ("K just above 30, falling but slowing", 30.01, 35.0, 46.0, L1_PASS),
        ("K <= 30, falling but slowing", 25.0, 28.0, 36.0, L1_PASS),
        ("K missing", float("nan"), 30.0, 29.0, L1_FAIL),
    ],
)
def test_daily_gate_cases(name, k, k_prev, k_prev2, expected):
    assert state(sb_k=k, sb_k_prev=k_prev, sb_k_prev2=k_prev2) == expected, name


def test_daily_k_45_and_falling_with_no_turn_anywhere_fails_on_turn():
    """Replaces R1's "daily K between 30 and 50 and falling must pass"."""
    result = evaluate_stock("XYZ", row_df(
        sb_k=45.0, sb_k_prev=48.0, sb_k_prev2=51.0, sb_wk_k=22.0, sb_wk_k2=26.0, sb_wk_k3=30.0,
    ))
    assert result.l1_state == L1_FAIL and result.diagnostics["fail_reasons"] == ["turn"]


# R1 rule 2: ATR% at or above 3.0.
@pytest.mark.parametrize(
    "atr_pct, expected", [(2.99, L1_FAIL), (3.0, L1_PASS), (3.01, L1_PASS), (float("nan"), L1_FAIL)]
)
def test_atr_floor_boundary(atr_pct, expected):
    result = evaluate_stock("XYZ", row_df(sb_atr_pct=atr_pct))
    assert result.l1_state == expected
    assert result.diagnostics["sb_atr_gate"] is (expected == L1_PASS)


# R1 rule 3: the close at least 6.0% below EMA21.
@pytest.mark.parametrize(
    "below, expected",
    [(5.99, L1_FAIL), (6.0, L1_PASS), (6.01, L1_PASS), (0.0, L1_FAIL), (-3.0, L1_FAIL), (float("nan"), L1_FAIL)],
)
def test_snap_back_room_boundary(below, expected):
    result = evaluate_stock("XYZ", row_df(sb_below_ema21_pct=below))
    assert result.l1_state == expected
    assert result.diagnostics["sb_stretch_gate"] is (expected == L1_PASS)


# R1 item 6: tier A from 8.0% below EMA21 (or capitulation), else B; logged, never gating.
@pytest.mark.parametrize(
    "below, tier", [(6.0, "B"), (7.99, "B"), (8.0, "A"), (8.01, "A"), (25.0, "A")]
)
def test_stretch_tier_boundary(below, tier):
    result = evaluate_stock("XYZ", row_df(sb_below_ema21_pct=below))
    assert result.l1_state == L1_PASS and result.diagnostics["stretch_tier"] == tier


def test_stretch_tier_never_changes_the_result():
    tiers = {evaluate_stock("XYZ", row_df(sb_below_ema21_pct=b)).l1_state for b in (6.0, 7.99, 8.0, 30.0)}
    assert tiers == {L1_PASS}


def test_each_gate_logs_its_own_piece_and_fail_reasons_name_the_failures():
    passing = evaluate_stock("XYZ", row_df()).diagnostics
    assert [passing[k] for k in ("sb_weekly_gate", "sb_atr_gate", "sb_stretch_gate", "sb_daily_gate")] == [True] * 4
    assert passing["fail_reasons"] == []

    for column, value, reason in (
        ("sb_wk_d", 60.0, "weekly"), ("sb_atr_pct", 2.0, "atr"),
        ("sb_below_ema21_pct", 3.0, "stretch"), ("sb_k", 60.0, "daily"),
    ):
        result = evaluate_stock("XYZ", row_df(**{column: value}))
        assert result.l1_state == L1_FAIL and result.diagnostics["fail_reasons"] == [reason], reason

    several = evaluate_stock("XYZ", row_df(sb_k=60.0, sb_wk_d=60.0, sb_below_ema21_pct=1.0))
    assert several.diagnostics["fail_reasons"] == ["weekly", "stretch", "daily"]  # fixed order, one entry each


def test_all_four_gates_are_needed():
    assert state() == L1_PASS
    for changes in ({"sb_wk_d": 55.0}, {"sb_atr_pct": 2.5}, {"sb_below_ema21_pct": 4.0}, {"sb_k": 55.0}):
        assert state(**changes) == L1_FAIL, changes


def test_not_evaluable_rows_have_no_fail_reasons_or_tier():
    log = evaluate_stock("XYZ", row_df(sb_wk_bars=12)).diagnostics
    assert log["fail_reasons"] is None and log["stretch_tier"] is None and log["capitulation"] is False
    assert log["below_ema21_pct"] == 7.0  # what is computable is still logged


@pytest.mark.parametrize("weeks, expected", [(29, L1_NOT_EVALUABLE), (30, L1_PASS), (31, L1_PASS)])
def test_thirty_weekly_bars_are_needed_to_evaluate(weeks, expected):
    result = evaluate_stock("XYZ", row_df(sb_wk_bars=weeks))
    assert result.l1_state == expected
    if expected == L1_NOT_EVALUABLE:
        assert result.flags == ["NOT_EVALUABLE"] and result.capitulation is False
        assert result.diagnostics["sb_weekly_gate"] is None and result.diagnostics["sb_daily_gate"] is None


def test_no_completed_session_is_not_evaluable_with_no_session_date():
    result = evaluate_stock("XYZ", row_df().iloc[0:0])
    assert result.l1_state == L1_NOT_EVALUABLE and result.evaluated_session is None


@pytest.mark.parametrize(
    "roc, tagged",
    [(-15.0, True), (-15.000000000000002, True), (-14.99, False), (-15.01, True), (-40.0, True), (5.0, False)],
)
def test_capitulation_threshold_rule_level(roc, tagged):
    result = evaluate_stock("XYZ", row_df(sb_roc_pct=roc))
    assert result.capitulation is tagged and result.diagnostics["capitulation"] is tagged
    assert result.roc_warning is tagged  # V1's name, kept as an alias of the same value
    assert ("CAPITULATION" in result.flags) is tagged
    assert result.l1_state == L1_PASS  # the tag never changes the L1 result


def test_capitulation_forces_tier_a_without_changing_the_result():
    plain = evaluate_stock("XYZ", row_df(sb_below_ema21_pct=6.5, sb_roc_pct=-14.99))
    tagged = evaluate_stock("XYZ", row_df(sb_below_ema21_pct=6.5, sb_roc_pct=-15.0))
    assert plain.diagnostics["stretch_tier"] == "B" and tagged.diagnostics["stretch_tier"] == "A"
    assert plain.l1_state == tagged.l1_state == L1_PASS
    # ... and on a name that fails L1 the tag stays true and the result stays FAIL.
    failing = evaluate_stock("XYZ", row_df(sb_k=70.0, sb_roc_pct=-20.0))
    assert failing.l1_state == L1_FAIL and failing.capitulation is True


def test_logged_fields_are_present_and_json_safe():
    result = evaluate_stock("XYZ", row_df(sb_wk_bars=np.int64(40), sb_k=np.float64(40.0)))
    log = result.diagnostics
    for name in (
        "sb_weekly_k", "sb_weekly_d", "sb_daily_k", "sb_daily_k_prev", "sb_roc_pct",
        "sb_dist_ema21_pct", "sb_dist_ema50_pct", "sb_dist_ema200_pct", "sb_atr_pct",
        "below_ema21_pct", "capitulation", "stretch_tier", "fail_reasons",
    ):
        assert name in log, name
    # serialize now takes the combined result (L1 + L2 + combine); L1's own fields keep their names.
    json.dumps(
        short_bursts.serialize(short_bursts.evaluate("XYZ", row_df(sb_wk_bars=np.int64(40), sb_k=np.float64(40.0)))),
        allow_nan=False,
    )


# --- price-driven: real prices through the indicator columns -------------------------------

def trading_days(end: str, count: int) -> pd.DatetimeIndex:
    """The last `count` NYSE trading days up to and including `end`."""
    days, day = [], date.fromisoformat(end)
    while len(days) < count:
        if nyse_calendar.is_trading_day(day):
            days.append(day)
        day -= timedelta(days=1)
    return pd.DatetimeIndex(sorted(days))


def prices(closes, days, wick: float = 0.01) -> pd.DataFrame:
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({
        "date": days, "open": closes, "high": closes * (1 + wick), "low": closes * (1 - wick),
        "close": closes, "volume": 1_000_000,
    })


def noisy(count: int, drift: float = 0.0, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 100 * np.exp(np.cumsum(rng.normal(drift, 0.01, count)))


def indicators(end: str, count: int, now: str, closes=None) -> pd.DataFrame:
    days = trading_days(end, count)
    closes = noisy(count) if closes is None else closes
    return add_short_bursts_indicators(prices(closes, days), now=et(now))


def weeks_between(first_monday: str, last_friday: str) -> int:
    return (date.fromisoformat(last_friday) - date.fromisoformat(first_monday)).days // 7 + 1


def test_weekly_bar_count_boundary_through_real_data():
    # 30 whole weeks, Monday 2025-08-04 to Friday 2026-02-27, against the same minus the first week.
    assert weeks_between("2025-08-04", "2026-02-27") == 30
    now = "2026-03-02T10:00"

    def run(first_monday):
        days = pd.DatetimeIndex([d for d in pd.date_range(first_monday, "2026-02-27") if nyse_calendar.is_trading_day(d.date())])
        df = add_short_bursts_indicators(prices(noisy(len(days)), days), now=et(now))
        return df, evaluate_stock("XYZ", df)

    df30, result30 = run("2025-08-04")
    df29, result29 = run("2025-08-11")
    assert df30["sb_wk_bars"].iloc[-1] == 30 and result30.l1_state != L1_NOT_EVALUABLE
    assert df29["sb_wk_bars"].iloc[-1] == 29 and result29.l1_state == L1_NOT_EVALUABLE
    assert SB_MIN_WEEKS == 30


def test_in_progress_week_is_not_counted():
    # Data to Wednesday: that week's bar is still open, so it is not one of the completed bars.
    midweek = indicators("2026-06-10", 200, "2026-06-10T17:00")
    friday = indicators("2026-06-12", 200, "2026-06-12T17:00")
    assert midweek["sb_wk_last"].iloc[-1] == "2026-06-05"
    assert friday["sb_wk_last"].iloc[-1] == "2026-06-12"
    assert friday["sb_wk_bars"].iloc[-1] == midweek["sb_wk_bars"].iloc[-1] + 1


@pytest.mark.parametrize(
    "end, now, last_week, note",
    [
        # Friday 2026-06-19 is Juneteenth: Thursday the 18th closes the week.
        ("2026-06-18", "2026-06-18T17:00", "2026-06-19", "Thursday after the close completes a holiday-Friday week"),
        ("2026-06-17", "2026-06-18T10:00", "2026-06-12", "Thursday before the close: Thursday is partial, Wednesday doesn't complete it"),
        # Good Friday 2026-04-03.
        ("2026-04-02", "2026-04-02T17:00", "2026-04-03", "same with Good Friday"),
        # Friday 2026-06-12 trades: Thursday the 11th does not complete its week.
        ("2026-06-11", "2026-06-11T17:00", "2026-06-05", "Thursday of an ordinary week does not complete it"),
        ("2026-06-12", "2026-06-12T17:00", "2026-06-12", "an ordinary Friday does"),
    ],
)
def test_week_completes_on_its_last_trading_day(end, now, last_week, note):
    df = indicators(end, 200, now)
    assert df["sb_wk_last"].iloc[-1] == last_week, note


def test_holiday_week_bar_is_the_one_the_gate_reads():
    # The week completing on Thursday matters to the gate: its bar is the "last completed week".
    holiday = indicators("2026-06-18", 200, "2026-06-18T17:00")
    ordinary = indicators("2026-06-11", 200, "2026-06-11T17:00")
    assert holiday["sb_wk_bars"].iloc[-1] == ordinary["sb_wk_bars"].iloc[-1] + 1  # the 06-19 bar is one more week
    assert evaluate_stock("XYZ", holiday).diagnostics["sb_last_week"] == "2026-06-19"


def partial_bar_fixture(partial_close: float):
    days = trading_days("2026-06-10", 200)  # Wednesday 2026-06-10 is "today"
    base = noisy(200)
    return days, base, prices(np.append(base[:-1], partial_close), days)


@pytest.mark.parametrize(
    "now, kept",
    [
        ("2026-06-10T09:45", False),
        ("2026-06-10T15:59", False),
        ("2026-06-10T16:00", False),   # the bell itself is inside the buffer
        ("2026-06-10T16:29", False),
        ("2026-06-10T16:30", True),    # close + SB_CLOSE_BUFFER_MIN
        ("2026-06-10T23:00", True),
        ("2026-06-11T09:00", True),    # next morning: yesterday's row is plainly complete
    ],
)
def test_today_row_counts_only_after_close_plus_buffer(now, kept):
    assert SB_CLOSE_BUFFER_MIN == 30
    _days, _base, df = partial_bar_fixture(partial_close=1.0)
    done = completed_sessions(df, et(now))
    assert (len(done) == len(df)) is kept


def test_partial_daily_bar_is_ignored_in_the_evaluation():
    days, base, with_partial = partial_bar_fixture(partial_close=1.0)  # a crash that would change everything
    without = prices(base[:-1], days[:-1])
    now = et("2026-06-10T11:00")

    ignored = add_short_bursts_indicators(with_partial, now=now)
    reference = add_short_bursts_indicators(without, now=now)
    assert ignored["sb_partial_dropped"].iloc[-1] and not reference["sb_partial_dropped"].iloc[-1]
    assert ignored["date"].iloc[-1] == days[-2] and ignored["close"].iloc[-1] == base[-2]

    a, b = evaluate_stock("XYZ", ignored), evaluate_stock("XYZ", reference)
    assert a.evaluated_session == b.evaluated_session == days[-2].strftime("%Y-%m-%d")
    assert {**a.diagnostics, "sb_partial_dropped": None} == {**b.diagnostics, "sb_partial_dropped": None}
    assert (a.l1_state, a.capitulation) == (b.l1_state, b.capitulation)

    kept = add_short_bursts_indicators(with_partial, now=et("2026-06-10T17:00"))  # after the close it is real
    assert kept["close"].iloc[-1] == 1.0 and evaluate_stock("XYZ", kept).capitulation is True


def test_utc_dated_tiingo_rows_are_read_as_session_dates():
    days, _base, df = partial_bar_fixture(partial_close=100.0)
    df["date"] = pd.to_datetime(days.strftime("%Y-%m-%dT00:00:00.000Z"))  # as to_dataframe parses Tiingo
    assert df["date"].dt.tz is not None
    out = add_short_bursts_indicators(df, now=et("2026-06-10T11:00"))
    assert out["sb_partial_dropped"].iloc[-1] and out["sb_wk_last"].iloc[-1] == "2026-06-05"


def roc_closes(last: float) -> np.ndarray:
    """A steady decline, then five sessions to `last` with the close 5 sessions earlier at 100."""
    count = 300
    closes = 100 * 1.005 ** np.arange(count - 1, -1, -1)  # falls 0.5% a session, ends near 22
    closes = closes / closes[-6] * 100  # the close 5 sessions before the last is exactly 100
    closes[-5:] = np.linspace(100, last, 6)[1:]
    return closes


@pytest.mark.parametrize("last, tagged", [(85.0, True), (85.01, False), (84.99, True), (95.0, False)])
def test_capitulation_at_exactly_minus_15_percent_through_real_prices(last, tagged):
    closes = roc_closes(last)
    assert closes[-6] == 100
    df = indicators("2026-11-27", 300, "2026-11-30T10:00", closes=closes)
    result = evaluate_stock("XYZ", df)
    assert result.diagnostics["sb_roc_pct"] == pytest.approx(last - 100, abs=1e-9)
    assert result.capitulation is tagged


def test_capitulation_does_not_veto_a_passing_name():
    df = indicators("2026-11-27", 300, "2026-11-30T10:00", closes=roc_closes(80.0))
    # R2: these prices are still falling, so a turn is set by hand to leave capitulation alone under test.
    for column, value in (("sb_k_prev2", 5.0), ("sb_k_prev", 5.0), ("sb_k", 8.0),
                          ("sb_wk_k3", 5.0), ("sb_wk_k2", 5.0), ("sb_wk_k", 8.0)):
        df[column] = value
    result = evaluate_stock("XYZ", df)
    assert result.capitulation is True and result.l1_state == L1_PASS


def test_uptrend_fails_the_weekly_gate_and_downtrend_passes_it():
    up = evaluate_stock("UP", indicators("2026-11-27", 300, "2026-11-30T10:00", closes=noisy(300, drift=0.004)))
    down = evaluate_stock("DN", indicators("2026-11-27", 300, "2026-11-30T10:00", closes=noisy(300, drift=-0.004)))
    assert up.diagnostics["sb_weekly_gate"] is False and up.l1_state == L1_FAIL
    assert down.diagnostics["sb_weekly_gate"] is True
    assert down.diagnostics["sb_weekly_d"] < 30 < up.diagnostics["sb_weekly_d"]


def test_below_ema21_is_positive_below_the_ema_and_mirrors_the_logged_distance():
    ema21 = lambda closes: pd.Series(closes).ewm(span=21, adjust=False).mean().iloc[-1]  # noqa: E731
    for drift, below in ((-0.01, True), (0.01, False)):
        closes = noisy(300, drift=drift)
        log = evaluate_stock("XYZ", indicators("2026-11-27", 300, "2026-11-30T10:00", closes=closes)).diagnostics
        expected = 100 * (ema21(closes) - closes[-1]) / ema21(closes)  # the note's formula
        assert log["below_ema21_pct"] == pytest.approx(expected, abs=1e-9)
        assert (log["below_ema21_pct"] > 0) is below  # a falling name sits below its EMA
        assert log["below_ema21_pct"] == pytest.approx(-log["sb_dist_ema21_pct"], abs=1e-9)  # V1's field keeps its sign


def test_ema_distances_are_null_until_warmed_up():
    short = evaluate_stock("XYZ", indicators("2026-11-27", 120, "2026-11-30T10:00")).diagnostics
    long = evaluate_stock("XYZ", indicators("2026-11-27", 300, "2026-11-30T10:00")).diagnostics
    assert short["sb_dist_ema21_pct"] is not None and short["sb_dist_ema200_pct"] is None
    assert all(long[f"sb_dist_ema{n}_pct"] is not None for n in (21, 50, 200))
    assert long["sb_atr_pct"] > 0


# --- adapter ---------------------------------------------------------------------------------

# V1's "no status yet, shared Other group, L1-only row text" tests are gone: the combine step and the
# row copy now exist (tests/test_short_bursts_combine.py). L1's own row fields are unchanged:
def test_serialize_keeps_the_l1_row_fields():
    row = short_bursts.serialize(short_bursts.evaluate("XYZ", row_df(sb_roc_pct=-20.0)))
    assert row["l1_state"] == L1_PASS and row["capitulation"] is True and row["flags"] == ["CAPITULATION"]
    assert row["roc_warning"] is True  # V1's name, an alias of capitulation
    assert row["evaluated_session"] == "2026-11-27"
    assert row["status"] in ("PRIMED", "DEVELOPING", "MONITORED")  # no longer null


# --- the ROC warnings file and the summary line ------------------------------------------------

def batch_row(session="2026-11-27", roc=-20.0, state=L1_PASS, warning=True, tier="A", status="MONITORED") -> dict:
    return {
        "evaluated_session": session, "l1_state": state, "capitulation": warning, "roc_warning": warning,
        "status": status, "diagnostics": {"sb_roc_pct": roc, "stretch_tier": tier},
    }


def read_csv(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_roc_file_gets_one_row_per_warning_with_the_final_status_filled(tmp_path):
    # final_status was blank until combine existed; now it is the row's status for that session.
    roc_warnings.update_roc_warnings(
        {
            "AAA": batch_row(roc=-21.5, status="PRIMED"), "BBB": batch_row(warning=False, roc=-3.0),
            "CCC": batch_row(state=L1_FAIL),
        },
        str(tmp_path),
    )
    rows = read_csv(tmp_path / roc_warnings.ROC_WARNINGS_FILENAME)
    assert rows == [
        {"ticker": "AAA", "date": "2026-11-27", "roc_pct": "-21.5000", "l1_result": "PASS", "final_status": "PRIMED",
         "capitulation": "true", "stretch_tier": "A"},
        {"ticker": "CCC", "date": "2026-11-27", "roc_pct": "-20.0000", "l1_result": "FAIL", "final_status": "MONITORED",
         "capitulation": "true", "stretch_tier": "A"},
    ]


def test_roc_file_is_rewritten_per_ticker_and_date_not_appended(tmp_path):
    path = tmp_path / roc_warnings.ROC_WARNINGS_FILENAME
    roc_warnings.update_roc_warnings({"AAA": batch_row(roc=-20.0), "BBB": batch_row(roc=-30.0)}, str(tmp_path))
    # The same session re-evaluated the next hour: replaced, not duplicated.
    roc_warnings.update_roc_warnings({"AAA": batch_row(roc=-20.5)}, str(tmp_path))
    assert [(r["ticker"], r["roc_pct"]) for r in read_csv(path)] == [("AAA", "-20.5000"), ("BBB", "-30.0000")]
    # A later session adds a row; the earlier one stays.
    roc_warnings.update_roc_warnings({"AAA": batch_row(session="2026-11-30", roc=-16.0)}, str(tmp_path))
    assert [(r["ticker"], r["date"]) for r in read_csv(path)] == [
        ("AAA", "2026-11-27"), ("BBB", "2026-11-27"), ("AAA", "2026-11-30"),
    ]
    # The warning for a session goes away when re-evaluating that session no longer warns.
    roc_warnings.update_roc_warnings({"AAA": batch_row(session="2026-11-30", warning=False, roc=-10.0)}, str(tmp_path))
    assert [(r["ticker"], r["date"]) for r in read_csv(path)] == [("AAA", "2026-11-27"), ("BBB", "2026-11-27")]


def test_roc_file_final_status_follows_the_latest_evaluation_of_that_session(tmp_path):
    # V1 kept a hand-filled final_status; now the job fills it, so a re-run of the same session
    # (the job runs hourly) refreshes it along with the other columns.
    path = tmp_path / roc_warnings.ROC_WARNINGS_FILENAME
    roc_warnings.update_roc_warnings({"AAA": batch_row(status="DEVELOPING")}, str(tmp_path))
    assert read_csv(path)[0]["final_status"] == "DEVELOPING"
    roc_warnings.update_roc_warnings({"AAA": batch_row(roc=-25.0, status="PRIMED")}, str(tmp_path))
    assert read_csv(path)[0]["final_status"] == "PRIMED" and read_csv(path)[0]["roc_pct"] == "-25.0000"


def test_unchanged_batch_does_not_rewrite_the_file(tmp_path):
    path = tmp_path / roc_warnings.ROC_WARNINGS_FILENAME
    roc_warnings.update_roc_warnings({"AAA": batch_row()}, str(tmp_path))
    before = path.stat().st_mtime_ns
    roc_warnings.update_roc_warnings({"AAA": batch_row()}, str(tmp_path))
    assert path.stat().st_mtime_ns == before


def test_roc_file_beside_the_results_does_not_break_the_name_lookup(tmp_path, monkeypatch):
    roc_warnings.update_roc_warnings({"AAA": batch_row()}, str(tmp_path))
    (tmp_path / "wl.json").write_text(json.dumps({"setups": {"short_bursts": {"results": [{"ticker": "AAA", "name": "A Inc"}]}}}))
    monkeypatch.setattr(refresh_job, "RESULTS_DIR", str(tmp_path))
    assert refresh_job.load_prior_names() == {"AAA": "A Inc"}


def test_summary_line_counts_each_status_and_not_evaluable(tmp_path, capsys):
    rows = {
        "AAA": batch_row(state=L1_NOT_EVALUABLE, warning=False),
        "BBB": batch_row(state=L1_NOT_EVALUABLE, warning=False),
        "CCC": batch_row(status="PRIMED"),
        "DDD": batch_row(status="DEVELOPING", warning=False),
        "EEE": batch_row(status="DEVELOPING", warning=False),
    }
    side_outputs.after_batch(rows, str(tmp_path))
    out = capsys.readouterr().out
    assert out.count("[short_bursts]") == 1  # one line per batch
    assert "5 ticker(s) in this batch: 1 Primed, 2 Developing, 2 Monitored, 2 NOT_EVALUABLE;" in out


def test_empty_batch_prints_and_writes_nothing(tmp_path, capsys):
    side_outputs.after_batch({}, str(tmp_path))
    assert capsys.readouterr().out == "" and list(tmp_path.iterdir()) == []
