"""L3 ("turn strength", L3-R1..R6) and the status chain. `test_fixture_N_...` names carry
the fixture numbers of docs/Momentum_Continuation_V2_ChangeNote_Round2_L3_2026-11-30.md;
those feed values straight into the functions, no price history needed. Fixture 16 (retired
logic gone, history kept) is split between here, test_refresh_job.py (nightly run) and
test_app_dashboard.py (dashboard load)."""

import json

import pandas as pd
import pytest

from src.setups import momentum_continuation
from src.setups.momentum_continuation import gates
from src.setups.momentum_continuation.rules_engine import (
    L3_LOG_COLUMNS,
    _l3_anchor,
    _l3_eval,
    _l3_monthly,
    _l3_rsi_regime,
    _l3_score,
    _l3_strong,
    _status,
    evaluate_stock,
)
from tests.mc_rows import NAN, make_df


def _session(k, k_prev, d=40.0, d_prev=40.0, week_end=False) -> dict:
    """One session's weekly readings, as the weekly series stood at its close."""
    return {"k": k, "k_prev": k_prev, "d": d, "d_prev": d_prev, "week_end": week_end}


def _quiet(k, week_end=False) -> dict:
    """A session whose own tier is NONE: %K down on the bar before and the gap wider."""
    return _session(k, k + 1.0, d=40.0, d_prev=40.0, week_end=week_end)


def _tier(*sessions) -> tuple:
    anchor = _l3_anchor(list(sessions))
    return anchor["tier"], anchor["age"]


class TestAnchor:
    def test_fixture_1_turned(self):
        anchor = _l3_anchor([_session(23, 18)])
        assert (anchor["tier"], anchor["turn_level"], anchor["age"]) == ("TURNED", 18, 0)

    @pytest.mark.parametrize(
        "k_prev, k_now, tier", [(45, 50, "TURNED"), (51, 60, "NONE"), (48, 55, "NONE")], ids=["a", "b", "c"]
    )
    def test_fixture_2_the_50_ceiling(self, k_prev, k_now, tier):
        assert _l3_anchor([_session(k_now, k_prev)])["tier"] == tier

    @pytest.mark.parametrize(
        "k_now, d_now, tier",
        [(29, 36, "TURNING"), (30, 36, "TURNING"), (29, 41, "NONE")],
        ids=["a", "b", "c"],
    )
    def test_fixture_3_turning(self, k_now, d_now, tier):
        anchor = _l3_anchor([_session(k_now, 30, d=d_now, d_prev=40)])
        assert anchor["tier"] == tier
        if tier == "TURNING":
            assert anchor["gap_level"] == -10

    @pytest.mark.xfail(
        strict=True,
        reason="Fixture 4 holds %K 'at 18 or above' and expects TURNED; under the amended exit (tuning note "
        "2026-11-30) anything below 20.5 has given back more than half of the 18 -> 23 turn",
    )
    def test_fixture_4_banked_memory(self):
        friday = _session(23, 18, week_end=True)
        week = [_quiet(22), _quiet(21), _quiet(20), _quiet(19), _quiet(18, week_end=True)]  # Mon..next Fri
        for quiet in week:
            assert _l3_anchor([quiet])["tier"] == "NONE", "the day's own tier must be false"
        sessions = [friday]
        for age, today in enumerate(week[:4], start=1):  # Monday to Thursday
            sessions.append(today)
            assert _tier(*sessions) == ("TURNED", age)
        assert _tier(*sessions, week[4]) == ("NONE", None)  # age 5

    def test_fixture_5_unbanked_tick(self):
        wednesday = _session(23, 18, week_end=False)
        assert _tier(wednesday) == ("TURNED", 0)
        assert _tier(wednesday, _quiet(22)) == ("NONE", None)

    # Fixture 6 is replaced by T5 (test_momentum_continuation_tune1.py).

    def test_fixture_7_exit_above_50(self):
        friday = _session(29, 30, d=36, d_prev=40, week_end=True)
        assert _l3_anchor([friday])["tier"] == "TURNING"
        assert _l3_anchor([friday, _session(50.5, 29)])["tier"] == "NONE"

    def test_fixture_8_upgrade(self):
        friday = _session(29, 30, d=36, d_prev=40, week_end=True)
        monday = _session(31, 29, d=35, d_prev=36)
        anchor = _l3_anchor([friday, monday])
        assert (anchor["tier"], anchor["age"], anchor["banked"]) == ("TURNED", 0, False)

    # --- Not note fixtures: the same rules from other angles ---

    def test_banked_memory_lasts_while_k_holds_the_exit_level(self):
        sessions = [_session(23, 18, week_end=True)]  # exit level 20.5
        for age, k in enumerate([22, 21, 21, 20.5], start=1):
            sessions.append(_quiet(k))
            assert _tier(*sessions) == ("TURNED", age)
        assert _tier(*sessions, _quiet(21, week_end=True)) == ("NONE", None)  # age 5

    def test_turning_exits_when_the_gap_falls_below_the_one_stored_on_the_firing_session(self):
        friday = _session(29, 30, d=36, d_prev=40, week_end=True)  # gap_level -10
        holds = _session(25, 29, d=35, d_prev=30)  # gap -10, equal still holds
        fails = _session(25, 29, d=35.1, d_prev=30)
        assert _tier(friday, holds) == ("TURNING", 1)
        assert _tier(friday, fails) == ("NONE", None)

    def test_a_valid_turned_beats_a_younger_turning(self):
        turned = _session(23, 18, week_end=True)
        turning_today = _session(22, 23, d=24, d_prev=40)
        assert _tier(turned, turning_today) == ("TURNED", 1)

    def test_the_youngest_candidate_of_the_chosen_tier_wins(self):
        older = _session(23, 18, week_end=True)
        today = _session(30, 23)
        anchor = _l3_anchor([older, today])
        assert (anchor["age"], anchor["turn_level"]) == (0, 23)

    def test_missing_readings_never_make_a_tier(self):
        assert _l3_anchor([_session(NAN, NAN, d=NAN, d_prev=NAN)])["tier"] == "NONE"


class TestStrongTurned:
    @pytest.mark.parametrize(
        "weekly_k, valleys, strong",
        [
            ([60, 35, 15, 28, 20, 26], (20, 15), True),
            ([60, 35, 20, 28, 15, 22], (15, 20), False),
            ([60, 35, 20, 26], (20, None), False),
        ],
        ids=["a", "b", "c"],
    )
    def test_fixture_9_valley_and_strong_turned(self, weekly_k, valleys, strong):
        assert gates._l3_valleys(pd.Series(weekly_k)) == valleys
        tier = _l3_anchor([_session(weekly_k[-1], weekly_k[-2])])["tier"]
        assert tier == "TURNED"
        assert _l3_strong(tier, *valleys) is strong

    def test_strong_needs_a_turned_anchor(self):
        assert _l3_strong("TURNING", 20, 15) is False

    # Valley edges (not note fixtures).
    def test_the_in_progress_bar_is_never_a_valley(self):
        assert gates._l3_valleys(pd.Series([60, 35, 20])) == (None, None)

    def test_a_tie_on_the_right_counts_but_a_tie_on_the_left_does_not(self):
        assert gates._l3_valleys(pd.Series([30, 20, 20, 25])) == (20, None)

    def test_only_the_last_26_bars_are_searched_and_the_oldest_of_them_is_no_valley(self):
        weeks = gates.L3_VALLEY_WEEKS
        inside = [50.0, 10.0] + [20.0 + i for i in range(weeks - 2)]  # valley on the window's 2nd bar
        assert len(inside) == weeks
        assert gates._l3_valleys(pd.Series(inside)) == (10.0, None)
        # One more bar pushes that low onto the window's oldest bar: no longer a valley.
        assert gates._l3_valleys(pd.Series(inside + [99.0])) == (None, None)

    def test_strong_reads_the_valleys_of_the_anchors_own_session(self):
        # Banked Friday anchor (higher low on that day); today's own valleys say otherwise.
        friday = {"wk_s_week_end": True, "wk_s_kvalley_now": 20.0, "wk_s_kvalley_prev": 15.0}
        today = {
            "wk_s_k": 22.0, "wk_s_k_prev": 23.0, "wk_s_d": 40.0, "wk_s_d_prev": 40.0,
            "wk_s_kvalley_now": 10.0, "wk_s_kvalley_prev": 15.0,
        }
        out = _l3_eval(make_df(overrides={0: today, 1: friday}), True)
        assert (out["l3_tier"], out["l3_tier_age"], out["l3_strong"]) == ("TURNED", 1, True)
        assert (out["l3_kvalley_now"], out["l3_kvalley_prev"]) == (20.0, 15.0)


class TestRsiRegime:
    # Fixture 10 is replaced by T9 (test_momentum_continuation_tune1.py). The floor now also
    # needs the weekly close: at 60, a MACD line of 0.8 is 1.33% of it (floor 40).
    WCLOSE = 60.0

    @pytest.mark.parametrize("macd, floor, held", [(0.8, 40, True), (-0.1, 50, False)])
    def test_fixture_11_rsi_held(self, macd, floor, held):
        # Six weeks of sessions, the highest close in the third: the pullback window is the
        # weekly bars from there on, with RSI 58, 47, 44, 52.
        daily = pd.DataFrame({"date": pd.date_range("2026-10-05", periods=30, freq="B"), "close": 90.0})
        daily.loc[12, "close"] = 100.0
        weekly = pd.DataFrame({"date": pd.date_range("2026-10-09", periods=6, freq="W-FRI")})
        low = gates._l3_pullback_rsi_min(daily, weekly, pd.Series([30.0, 35.0, 58.0, 47.0, 44.0, 52.0]))
        assert low == 44
        out = _l3_rsi_regime(macd, self.WCLOSE, low, 46, 41)
        assert (out["l3_rsi_floor"], out["l3_rsi_held"]) == (floor, held)

    @pytest.mark.parametrize(
        "weekly_rsi, valleys, higher_low",
        [([62, 48, 41, 55, 46, 53], (46, 41), True), ([62, 48, 46, 55, 41, 53], (41, 46), False)],
        ids=["a", "b"],
    )
    def test_fixture_12_rsi_higher_lows(self, weekly_rsi, valleys, higher_low):
        assert gates._l3_valleys(pd.Series(weekly_rsi)) == valleys
        assert _l3_rsi_regime(0.8, self.WCLOSE, 45, *valleys)["l3_rsi_hl"] is higher_low

    # Not note fixtures.
    def test_floor_is_inclusive_and_both_halves_are_required(self):
        assert _l3_rsi_regime(0.8, self.WCLOSE, 40.0, 46, 41)["l3_rsi_regime"] is True
        assert _l3_rsi_regime(0.8, self.WCLOSE, 39.9, 46, 41)["l3_rsi_regime"] is False
        assert _l3_rsi_regime(0.8, self.WCLOSE, 40.0, 41, 46)["l3_rsi_regime"] is False
        assert _l3_rsi_regime(0.8, self.WCLOSE, 40.0, 46, None)["l3_rsi_regime"] is False

    def test_pullback_starts_at_the_most_recent_of_equal_high_closes(self):
        daily = pd.DataFrame({"date": pd.date_range("2026-10-05", periods=30, freq="B"), "close": 90.0})
        daily.loc[[2, 17], "close"] = 100.0  # weeks 1 and 4
        weekly = pd.DataFrame({"date": pd.date_range("2026-10-09", periods=6, freq="W-FRI")})
        assert gates._l3_pullback_rsi_min(daily, weekly, pd.Series([10.0, 20.0, 30.0, 58.0, 47.0, 52.0])) == 47

    def test_pullback_high_older_than_the_lookback_is_ignored(self):
        daily = pd.DataFrame({"date": pd.date_range("2026-09-28", periods=35, freq="B"), "close": 90.0})
        daily.loc[0, "close"] = 200.0  # 35 sessions back: outside L3_PB_LOOKBACK
        daily.loc[25, "close"] = 100.0  # week 6
        weekly = pd.DataFrame({"date": pd.date_range("2026-10-02", periods=7, freq="W-FRI")})
        assert gates._l3_pullback_rsi_min(daily, weekly, pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, 47.0, 52.0])) == 47


class TestMonthly:
    @pytest.mark.parametrize(
        "readings, expected",
        [
            ((44, 50, 38, 50), (True, True)),  # a: up
            ((30, 40, 35, 40), (True, False)),  # b: down, gap widening
            ((34, 40, 36, 45), (True, True)),  # c: K down, K-D rising (K gaining on D)
            ((None, None, None, None), (False, False)),  # d: not enough months
        ],
        ids=["a", "b", "c", "d"],
    )
    def test_fixture_13(self, readings, expected):
        assert _l3_monthly(*readings) == expected

    # Not note fixtures.
    def test_eighteen_months_has_no_previous_d_so_only_the_up_test_can_pass(self):
        assert _l3_monthly(44, 50, 38, NAN) == (True, True)
        assert _l3_monthly(34, 40, 36, NAN) == (True, False)

    def test_flat_is_neither_up_nor_a_rising_k_minus_d(self):
        assert _l3_monthly(40, 45, 40, 45) == (True, False)


class TestStatus:
    TURNED = {}
    STRONG = {"wk_s_kvalley_now": 20.0, "wk_s_kvalley_prev": 15.0}
    TURNING = {"wk_s_k": 29.0, "wk_s_k_prev": 30.0, "wk_s_d": 36.0, "wk_s_d_prev": 40.0}
    NO_MONTHLY = {"mo_K": 30.0, "mo_D": 40.0, "mo_K_prev": 35.0, "mo_D_prev": 40.0}
    NO_REGIME = {"wk_rsi_pb_min": 35.0}

    @pytest.mark.parametrize(
        "changes, status, score",
        [
            ({}, "QUALIFIED", 4),
            (STRONG, "QUALIFIED", 5),
            (NO_MONTHLY, "MONITORED", 3),
            (NO_REGIME, "MONITORED", 3),
            (TURNING, "DEVELOPING", 3),
            ({**TURNING, **NO_MONTHLY}, "MONITORED", 2),
        ],
        ids=["turned", "turned_strong", "turned_no_monthly", "turned_no_regime", "turning", "turning_no_monthly"],
    )
    def test_fixture_14_status_table(self, changes, status, score):
        result = evaluate_stock("T", make_df(**changes))
        assert result.l1_state == "PASS" and result.diagnostics["l2_state"] == "CONFIRMED"
        assert (result.status, result.diagnostics["l3_score"]) == (status, score)

    @pytest.mark.parametrize(
        "tier, regime, monthly, strong, status, score",
        [
            ("TURNED", True, True, False, "QUALIFIED", 4),
            ("TURNED", True, True, True, "QUALIFIED", 5),
            ("TURNED", True, False, False, "MONITORED", 3),
            ("TURNED", False, True, False, "MONITORED", 3),
            ("TURNING", True, True, False, "DEVELOPING", 3),
            ("TURNING", True, False, False, "MONITORED", 2),
        ],
    )
    def test_fixture_14_status_table_values_fed_directly(self, tier, regime, monthly, strong, status, score):
        assert _status("PASS", True, "CONFIRMED", tier, regime, monthly) == status
        assert _l3_score(tier, strong, regime, monthly) == score

    def test_fixture_15a_l2_cancelled(self):
        df = make_df(touch_age=2, overrides={1: {"close": 55.0}})  # closed below the cancel level 55.5
        result = evaluate_stock("T", df)
        assert result.diagnostics["l2_state"] == "CANCELLED"
        assert (result.status, result.label, result.flags) == ("MONITORED", None, [])
        assert result.diagnostics["l3_score"] == 4  # the near miss stays visible

    def test_fixture_15b_l1_fail(self):
        result = evaluate_stock("T", make_df(l1_ema50=95.0, l1_wclose=90.0))
        assert (result.status, result.label, result.flags) == ("MONITORED", None, ["L1_FAILED"])
        assert result.diagnostics["l3_eval"] is False

    def test_fixture_15c_l1_not_evaluable(self):
        result = evaluate_stock("T", make_df(l1_completed_weeks=53))
        assert (result.status, result.label, result.flags) == ("MONITORED", None, ["NOT_EVALUABLE"])
        assert result.diagnostics["l3_eval"] is False

    # Not note fixtures.
    def test_l2_lapsing_drops_a_still_valid_anchor_to_monitored(self):
        result = evaluate_stock("T", make_df(touch_age=None))
        assert result.diagnostics["l3_tier"] == "TURNED"
        assert result.status == "MONITORED"

    def test_breakdown_cut_keeps_its_flag(self):
        result = evaluate_stock("T", make_df(mo_K=74.5, mo_D=77.6, mo_Dmax4=82.1, l1_below21_2w=True))
        assert result.flags == ["L1_FAILED", "L1_BREAKDOWN"]

    def test_no_anchor_means_no_score_and_monitored(self):
        result = evaluate_stock("T", make_df(wk_s_k=60.0, wk_s_k_prev=55.0))
        log = result.diagnostics
        assert (log["l3_tier"], log["l3_score"], log["l3_tier_age"], log["l3_banked"]) == ("NONE", None, None, None)
        assert (log["l3_provisional"], log["l3_strong"], log["l3_turn_level"]) == (False, False, None)
        assert result.status == "MONITORED"

    def test_daily_stoch_is_logged_but_never_gates(self):
        crossed = evaluate_stock("T", make_df())
        falling = evaluate_stock("T", make_df(d_K=10.0, d_D=40.0, d_K_prev=20.0, d_D_prev=45.0))
        assert crossed.diagnostics["d_cross_up"] is True and falling.diagnostics["d_cross_up"] is False
        assert crossed.status == falling.status == "QUALIFIED"
        assert crossed.diagnostics["l3_score"] == falling.diagnostics["l3_score"]


class TestProvisionalAndBanked:
    def test_a_live_tick_on_a_midweek_day_is_provisional(self):
        out = _l3_eval(make_df(), True)
        assert (out["l3_tier"], out["l3_banked"], out["l3_provisional"]) == ("TURNED", False, True)

    def test_a_tick_on_a_week_ending_session_is_banked(self):
        out = _l3_eval(make_df(wk_s_week_end=True), True)
        assert (out["l3_banked"], out["l3_provisional"]) == (True, False)

    def test_a_remembered_turn_is_banked_and_not_provisional(self):
        quiet = {"wk_s_k": 22.0, "wk_s_k_prev": 23.0, "wk_s_d": 40.0, "wk_s_d_prev": 40.0}
        out = _l3_eval(make_df(overrides={0: quiet, 1: {"wk_s_week_end": True}}), True)
        assert (out["l3_tier_age"], out["l3_banked"], out["l3_provisional"]) == (1, True, False)

    def test_week_end_is_friday_today_but_read_from_the_data_for_past_sessions(self):
        # Thu 2026-04-02 precedes Good Friday: unknown on the day, known once Monday exists.
        dates = pd.Series(pd.to_datetime(["2026-04-01", "2026-04-02", "2026-04-06"]))
        assert gates._l3_week_end(dates.iloc[:2], 1) is False
        assert [gates._l3_week_end(dates, i) for i in range(3)] == [False, True, False]
        friday = pd.Series(pd.to_datetime(["2026-04-10"]))
        assert gates._l3_week_end(friday, 0) is True


class TestLogColumns:
    def test_not_evaluable_rows_carry_only_l3_eval(self):
        out = _l3_eval(make_df(), False)
        assert set(out) == set(L3_LOG_COLUMNS)
        assert out["l3_eval"] is False
        assert all(out[c] is None for c in L3_LOG_COLUMNS if c != "l3_eval")

    def test_every_note_column_is_logged_json_safely(self):
        row = momentum_continuation.serialize(evaluate_stock("T", make_df()))
        assert set(L3_LOG_COLUMNS) <= set(row["diagnostics"])
        json.dumps(row, allow_nan=False)

    def test_fixture_16b_retired_columns_are_present_and_null(self):
        row = momentum_continuation.serialize(evaluate_stock("T", make_df()))
        for key in ("armed", "l2_state_old", "l2_age_old", "l3_score_old", "l3_score_now", "stoch_flattening"):
            assert key in row and row[key] is None
        for key in ("l2_knife_guard", "stoch_pt_now", "rsi_pt_now", "score_now", "no_live_trigger"):
            assert key in row["diagnostics"] and row["diagnostics"][key] is None
        assert row["l3_detail"]["stoch_pts"] is None and row["l3_detail"]["rsi_pts"] is None
        assert row["l3_detail"]["k_now"] == 23.0  # the weekly readings are still written
        assert row["label"] is None
        # The colliding names now belong to the new logic, in diagnostics only.
        assert "l2_state" not in row and "l2_age" not in row and "l3_score" not in row
        assert (row["diagnostics"]["l2_state"], row["diagnostics"]["l2_age"], row["diagnostics"]["l3_score"]) == (
            "CONFIRMED", 0, 4,
        )

    def test_config_has_exactly_the_notes_l3_values(self):
        expected = {
            "L3_K_CEIL": 50, "L3_VALID_SESSIONS": 5, "L3_RSI_FLOOR_UP": 40, "L3_RSI_FLOOR_OTHER": 50,
            "L3_GIVEBACK": 0.5, "L3_MACD_FLOOR_PCT": 1.0,
            "L3_VALLEY_WEEKS": 26, "L3_PB_LOOKBACK": 30, "L3_W_TURNED": 2, "L3_W_TURNING": 1, "L3_W_STRONG": 1,
            "L3_W_RSI": 1, "L3_W_MONTHLY": 1, "L3_MIN_WEEKS": 54,
        }
        assert {n: getattr(gates, n) for n in dir(gates) if n.startswith("L3_")} == expected
        for retired in (
            "L2_ATR_K", "L2_EMA_FAST", "L2_EMA_SLOW", "L2_STOCH", "L2_ZONE", "L2_GRACE", "L2_KNIFE_ATR_K",
            "ARMED_MAX_AGE", "FLAT_ZONE", "FLAT_TOL", "FLAT_PRIOR_FALL",
        ):
            assert not hasattr(gates, retired), retired
