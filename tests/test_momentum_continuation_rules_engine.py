"""Tests for the L1 gate, the MACD badge flag and the L1 log columns in
src/setups/momentum_continuation/rules_engine.py (docs/Momentum Continuation - V2 Logic
Improvement Specs.md Part A §4). L2 and L3/status have their own files
(test_momentum_continuation_l2.py / _l3.py).

Uses tests/mc_rows.py: minimal DataFrames with directly-set, already-derived gate-input
columns, so each test controls exactly the condition(s) under examination - gates.py's own
indicator math is covered separately in test_momentum_continuation_gates.py. `overrides`
sets columns on specific sessions, keyed by offset-from-today (0 = today).
"""

import json

import pandas as pd
import pytest

from src.setups.momentum_continuation import gates
from src.setups.momentum_continuation.gates import L1_R1_OVERBOUGHT
from src.setups.momentum_continuation.rules_engine import (
    _l1_eval,
    L1_FAIL,
    L1_NOT_EVALUABLE,
    L1_PASS,
    STATUS_MONITORED,
    STATUS_QUALIFIED,
    evaluate_stock,
)
from tests.mc_rows import make_df as _df


class TestL1Gate:
    def test_passes_when_ema50_net_change_over_4_weeks_is_positive(self):
        result = evaluate_stock("TEST", _df())
        assert result.l1_state == L1_PASS

    def test_fails_when_ema50_net_change_is_negative(self):
        df = _df(overrides={0: {"l1_ema50": 95.0, "l1_ema50_4w_ago": 100.0}})
        result = evaluate_stock("TEST", df)
        assert result.l1_state == L1_FAIL
        assert result.status == STATUS_MONITORED

    def test_boundary_is_strict_not_inclusive(self):
        df = _df(overrides={0: {"l1_ema50": 100.0, "l1_ema50_4w_ago": 100.0}})
        result = evaluate_stock("TEST", df)
        assert result.l1_state == L1_FAIL

    def test_not_evaluable_below_54_completed_weeks(self):
        df = _df(overrides={0: {"l1_completed_weeks": 53}})
        result = evaluate_stock("TEST", df)
        assert result.l1_state == L1_NOT_EVALUABLE
        assert result.status == STATUS_MONITORED

    def test_not_evaluable_when_ema50_values_missing_despite_enough_weeks(self):
        df = _df(overrides={0: {"l1_ema50_4w_ago": float("nan")}})
        result = evaluate_stock("TEST", df)
        assert result.l1_state == L1_NOT_EVALUABLE


class TestMacdTurning:
    def test_true_when_three_completed_bars_shrink_in_the_red_and_today_continues(self):
        df = _df(overrides={0: {
            "weekly_hist_now": -0.05,
            "weekly_hist_t1": -0.1, "weekly_hist_t2": -0.2, "weekly_hist_t3": -0.3,
        }})
        result = evaluate_stock("TEST", df)
        assert result.macd_turning is True

    def test_false_when_still_in_the_red_but_not_monotonically_shrinking(self):
        df = _df(overrides={0: {
            "weekly_hist_now": -0.05,
            "weekly_hist_t1": -0.1, "weekly_hist_t2": -0.05, "weekly_hist_t3": -0.3,
        }})
        result = evaluate_stock("TEST", df)
        assert result.macd_turning is False

    def test_false_when_one_of_the_three_completed_bars_is_not_negative(self):
        df = _df(overrides={0: {
            "weekly_hist_now": 0.1,
            "weekly_hist_t1": 0.05, "weekly_hist_t2": -0.2, "weekly_hist_t3": -0.3,
        }})
        result = evaluate_stock("TEST", df)
        assert result.macd_turning is False

    def test_false_when_today_does_not_continue_the_rise(self):
        df = _df(overrides={0: {
            "weekly_hist_now": -0.15,
            "weekly_hist_t1": -0.1, "weekly_hist_t2": -0.2, "weekly_hist_t3": -0.3,
        }})
        result = evaluate_stock("TEST", df)
        assert result.macd_turning is False

    def test_true_when_today_is_the_first_cross_to_positive(self):
        df = _df(overrides={0: {
            "weekly_hist_now": 0.02,
            "weekly_hist_t1": -0.1, "weekly_hist_t2": -0.2, "weekly_hist_t3": -0.3,
        }})
        result = evaluate_stock("TEST", df)
        assert result.macd_turning is True

    def test_badge_is_informational_only_never_changes_score_or_status(self):
        # Same turning histogram as above, laid on top of the qualifying baseline -
        # still Qualified, score still 4, the flag is purely a "go look" signal.
        df = _df(overrides={0: {
            "weekly_hist_now": -0.05,
            "weekly_hist_t1": -0.1, "weekly_hist_t2": -0.2, "weekly_hist_t3": -0.3,
        }})
        result = evaluate_stock("TEST", df)
        assert result.macd_turning is True
        assert result.diagnostics["l3_score"] == 4
        assert result.status == STATUS_QUALIFIED

    def test_not_computed_when_l1_does_not_pass(self):
        assert evaluate_stock("TEST", _df(l1_ema50=95.0, l1_wclose=90.0)).macd_turning is None


class TestL1R1BreakdownCut:
    # Round 2: "was overbought" reads mo_Dmax4 (monthly D), not mo_Kmax4.
    ROLLED = {"mo_K": 74.50, "mo_D": 77.60, "mo_Kmax4": 83.0, "mo_Dmax4": 82.1, "l1_below21_2w": True}

    def test_cut_fails_l1_even_though_the_slope_test_alone_passes(self):
        df = _df(overrides={0: self.ROLLED})
        result = evaluate_stock("TEST", df)
        assert result.diagnostics["l1_slope_pass"] is True
        assert result.diagnostics["l1_mroll"] is True
        assert result.diagnostics["l1_below21_2w"] is True
        assert result.diagnostics["l1_r1_cut"] is True
        assert result.l1_state == L1_FAIL
        assert result.status == STATUS_MONITORED
        assert "L1_BREAKDOWN" in result.flags and "L1_FAILED" in result.flags

    def test_releases_when_price_is_no_longer_below_the_ema_for_two_weeks(self):
        df = _df(overrides={0: {**self.ROLLED, "l1_below21_2w": False}})
        result = evaluate_stock("TEST", df)
        assert result.diagnostics["l1_mroll"] is True
        assert result.diagnostics["l1_r1_cut"] is False
        assert result.l1_state == L1_PASS

    def test_releases_when_the_monthly_stoch_has_not_rolled_over(self):
        df = _df(overrides={0: {"mo_K": 85.0, "mo_D": 79.0, "mo_Dmax4": 89.15, "l1_below21_2w": True}})
        result = evaluate_stock("TEST", df)
        assert result.diagnostics["l1_mroll"] is False
        assert result.l1_state == L1_PASS

    def test_needs_monthly_d_to_have_been_overbought_recently(self):
        df = _df(overrides={0: {
            "mo_K": 60.0, "mo_D": 65.0, "mo_Dmax4": L1_R1_OVERBOUGHT - 0.1, "l1_below21_2w": True,
        }})
        assert evaluate_stock("TEST", df).diagnostics["l1_mroll"] is False

    def test_overbought_boundary_is_inclusive(self):
        df = _df(overrides={0: {
            "mo_K": 60.0, "mo_D": 65.0, "mo_Dmax4": float(L1_R1_OVERBOUGHT), "l1_below21_2w": True,
        }})
        assert evaluate_stock("TEST", df).diagnostics["l1_mroll"] is True

    def test_k_overbought_alone_no_longer_makes_the_name_eligible(self):
        df = _df(overrides={0: {
            "mo_K": 60.0, "mo_D": 65.0, "mo_Kmax4": 89.15, "mo_Dmax4": 70.0, "l1_below21_2w": True,
        }})
        result = evaluate_stock("TEST", df)
        assert result.diagnostics["l1_mroll"] is False
        assert result.diagnostics["l1_mroll_k"] is True
        assert result.l1_state == L1_PASS

    def test_no_cut_when_the_monthly_stoch_is_not_computable(self):
        nan = float("nan")
        df = _df(overrides={0: {
            "mo_K": nan, "mo_D": nan, "mo_Kmax4": nan, "mo_Dmax4": nan, "l1_below21_2w": True,
        }})
        result = evaluate_stock("TEST", df)
        assert result.diagnostics["l1_mroll"] is False
        assert result.diagnostics["l1_mroll_k"] is False
        assert result.diagnostics["l1_r1_cut"] is False
        assert result.l1_state == L1_PASS

    def test_cut_also_overrides_the_r2_route(self):
        df = _df(overrides={0: {
            "l1_ema50": 95.0, "l1_ema50_4w_ago": 100.0,  # slope fails
            "l1_wclose": 120.0, "wk_ema21": 110.0, "wk_ema21_prior": 105.0,  # r2 passes
            **self.ROLLED,
        }})
        result = evaluate_stock("TEST", df)
        assert result.diagnostics["l1_r2_pass"] is True
        assert result.l1_state == L1_FAIL


class TestRound2Fixtures:
    """Round 2 change note's unit-test fixtures. The monthly K/D lists are fed in by
    monkeypatching gates.stochastic, so they run through the real _monthly_stoch_columns
    (the 4-month window, mo_Dmax4) and then the real _l1_eval - nothing is pre-computed."""

    # Common inputs from the note: ema50[-1]=73.61, ema50[-5]=73.40 (slope passes), wclose[-2]=69.97,
    # ema21[-1]=78.14, ema21[-2]=78.66. wk_ema21_prior (EMA21 two weeks ago) is not given by the
    # note; it is set to 78.66 and cannot change any expected result, since the slope route passes.
    EMA21, EMA21_PRIOR, WCLOSE_PREV = 78.14, 78.66, 69.97

    @staticmethod
    def _monthly(monkeypatch, k_list, d_list):
        k, d = pd.Series(k_list, dtype=float), pd.Series(d_list, dtype=float)
        monkeypatch.setattr(gates, "stochastic", lambda df, *args: (k, d))
        daily = pd.DataFrame({
            "date": pd.date_range("2026-06-01", periods=60, freq="B"),
            "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1,
        })
        completed = pd.DataFrame({"date": [pd.Timestamp("2026-11-13")]})
        return gates._monthly_stoch_columns(daily, completed)

    def _eval(self, monkeypatch, d_list, mk_last=74.50, wclose=72.90, k_list=None):
        k_list = k_list if k_list is not None else [float("nan")] * (len(d_list) - 1) + [mk_last]
        latest = pd.Series({
            "l1_completed_weeks": 60, "l1_ema50": 73.61, "l1_ema50_4w_ago": 73.40,
            "l1_wclose": wclose, "wk_ema21": self.EMA21, "wk_ema21_prior": self.EMA21_PRIOR,
            "l1_below21_2w": bool(wclose < self.EMA21 and self.WCLOSE_PREV < self.EMA21_PRIOR),
            **self._monthly(monkeypatch, k_list, d_list),
        })
        return _l1_eval(latest)

    @pytest.mark.parametrize(
        "fixture,d_list,mk_last,wclose,cut,state",
        [
            ("1  name gets cut off", [79.0, 82.1, 80.4, 77.60], 74.50, 72.90, True, L1_FAIL),
            ("1a D never reached 80", [76.0, 78.0, 79.5, 77.60], 74.50, 72.90, False, L1_PASS),
            ("1b K above D", [79.0, 82.1, 80.4, 77.60], 78.0, 72.90, False, L1_PASS),
            ("1c close back above EMA21", [79.0, 82.1, 80.4, 77.60], 74.50, 79.00, False, L1_PASS),
            ("3a window edge, inside (exactly 80.0)", [80.0, 79.0, 78.0, 77.60], 74.50, 72.90, True, L1_FAIL),
            ("3b window edge, outside", [82.0, 79.0, 78.0, 77.8, 77.60], 74.50, 72.90, False, L1_PASS),
            ("4  stays cut while D falls through 80", [84.0, 81.0, 77.0, 74.0], 70.0, 72.90, True, L1_FAIL),
        ],
        ids=lambda v: v if isinstance(v, str) else None,
    )
    def test_fixture(self, monkeypatch, fixture, d_list, mk_last, wclose, cut, state):
        l1_state, pieces = self._eval(monkeypatch, d_list, mk_last=mk_last, wclose=wclose)
        assert pieces["l1_slope_pass"] is True
        assert pieces["l1_r1_cut"] is cut
        assert l1_state == state

    def test_fixture_2_uses_d_not_k(self, monkeypatch):
        l1_state, pieces = self._eval(
            monkeypatch, d_list=[78.0, 79.5, 78.8, 77.60], k_list=[85.0, 84.0, 76.0, 74.50],
        )
        assert pieces["l1_mroll"] is False
        assert pieces["l1_r1_cut"] is False
        assert l1_state == L1_PASS
        assert pieces["l1_mroll_k"] is True

    # --- Added for the min-history decision (not in the note's table) ---

    def test_window_uses_whichever_d_values_exist_for_a_20_month_name(self, monkeypatch):
        # Monthly D only exists from month 18; at 20 months the last-4 window holds 3 values.
        l1_state, pieces = self._eval(monkeypatch, d_list=[float("nan"), 82.0, 80.4, 77.60])
        assert pieces["l1_mroll"] is True
        assert pieces["l1_r1_cut"] is True
        assert l1_state == L1_FAIL

    def test_an_18_month_name_with_a_single_d_value_can_be_cut(self, monkeypatch):
        l1_state, pieces = self._eval(monkeypatch, d_list=[float("nan")] * 3 + [81.0], mk_last=74.50)
        # mD[-1]=81.0 but mK 74.50 < 81.0 and that single value is >= 80 -> cut.
        assert pieces["l1_r1_cut"] is True
        assert l1_state == L1_FAIL

    def test_no_latest_d_means_not_computable_and_no_cut(self, monkeypatch):
        cols = self._monthly(monkeypatch, [float("nan")] * 3 + [74.50], [82.0, 81.0, 80.0, float("nan")])
        assert cols == {"mo_K": None, "mo_D": None, "mo_Kmax4": None, "mo_Dmax4": None}

    def test_k_based_reading_keeps_its_all_four_months_rule(self, monkeypatch):
        cols = self._monthly(monkeypatch, [float("nan"), 85.0, 84.0, 74.50], [79.0, 82.1, 80.4, 77.60])
        assert cols["mo_Kmax4"] is None
        assert cols["mo_Dmax4"] == pytest.approx(82.1)


class TestL1R2SecondPassRoute:
    def test_aso_case_passes_via_r2_while_the_ema50_slope_still_fails(self):
        # ASO weekly 2026-10-09: close 53.49 > EMA50 50.44 and EMA21 49.62, EMA21 rising.
        df = _df(overrides={0: {
            "l1_ema50": 50.44, "l1_ema50_4w_ago": 50.60,  # slope still negative
            "l1_wclose": 53.49, "wk_ema21": 49.62, "wk_ema21_prior": 48.9,
        }})
        result = evaluate_stock("TEST", df)
        assert result.diagnostics["l1_slope_pass"] is False
        assert result.diagnostics["l1_r2_pass"] is True
        assert result.l1_state == L1_PASS

    @pytest.mark.parametrize(
        "wclose,ema21,ema21_prior",
        [
            (50.0, 49.62, 48.9),    # not above EMA50 (50.44)
            (53.49, 54.0, 53.0),    # not above EMA21
            (53.49, 49.62, 49.62),  # EMA21 flat, not strictly higher
            (53.49, 49.62, 50.0),   # EMA21 falling
        ],
    )
    def test_each_condition_is_required(self, wclose, ema21, ema21_prior):
        df = _df(overrides={0: {
            "l1_ema50": 50.44, "l1_ema50_4w_ago": 50.60,
            "l1_wclose": wclose, "wk_ema21": ema21, "wk_ema21_prior": ema21_prior,
        }})
        result = evaluate_stock("TEST", df)
        assert result.diagnostics["l1_r2_pass"] is False
        assert result.l1_state == L1_FAIL

    def test_r2_inputs_missing_just_means_the_route_is_off(self):
        df = _df(overrides={0: {
            "l1_ema50": 50.44, "l1_ema50_4w_ago": 50.60, "wk_ema21": float("nan"),
        }})
        result = evaluate_stock("TEST", df)
        assert result.diagnostics["l1_r2_pass"] is False
        assert result.l1_state == L1_FAIL


class TestLogColumns:
    def test_diagnostics_carry_every_l1_log_column_json_safely(self):
        result = evaluate_stock("TEST", _df())
        expected = {
            "l1_slope_pass", "l1_r2_pass", "l1_mroll", "l1_mroll_k", "l1_below21_2w", "l1_r1_cut",
            "wk_ema21", "mo_K", "mo_D", "mo_Kmax4", "mo_Dmax4",
        }
        assert expected <= set(result.diagnostics)
        json.dumps(result.diagnostics)  # no numpy scalars left in there
