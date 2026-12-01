"""Round 2 tuning, part 1: the L1-R5 sideways cut, the TURNED exit by giveback and the
margin on the L3-R3 RSI floor. `test_fixture_tN_...` names carry the fixture numbers of
docs/Momentum_Continuation_V2_ChangeNote_Round2_Tune_2026-11-30.md; values are fed straight
into the functions, no price history needed. As the note says, the sideways fixtures assume
the slope route passes, no L1-R1 cut and enough weekly bars unless a row says otherwise
(the tests/mc_rows.py baseline). T12 is split between here, test_refresh_job.py (nightly
run) and test_app_dashboard.py (dashboard load). T13 replaces fixture 4 of the L3 note."""

import pandas as pd
import pytest

from src.setups import momentum_continuation
from src.setups.momentum_continuation import gates, rules_engine
from src.setups.momentum_continuation.rules_engine import _l3_anchor, _l3_eval, _l3_rsi_regime, evaluate_stock
from tests.mc_rows import make_df


def _diffs(sides: str) -> pd.Series:
    """'+ - +' (oldest first) as weekly close minus EMA50 values."""
    return pd.Series([1.0 if side == "+" else -1.0 for side in sides.split()])


T2_SIDES = "+ - + - + + + + + + + + +"


def _l1(sides: str, **inputs):
    """The evaluated row for these weekly sides, counted by the real crossing count."""
    return evaluate_stock("T", make_df(l1_cross13=gates._l1_cross_count(_diffs(sides)), **inputs))


# Inputs for the second pass route: slope fails, close above both EMAs and EMA21 rising.
R2_ONLY = {"l1_ema50": 95.0, "l1_wclose": 110.0, "wk_ema21": 108.0, "wk_ema21_prior": 100.0}
NO_ROUTE = {"l1_ema50": 95.0, "l1_wclose": 90.0}


class TestSidewaysCut:
    @pytest.mark.parametrize(
        "sides, crosses",
        [("+ + + - - - - - + + + + +", 2), ("+ - + - - - - - - - - - -", 3)],
        ids=["a", "b"],
    )
    def test_fixture_t1_below_the_limit(self, sides, crosses):
        result = _l1(sides)
        assert (result.l1_state, result.diagnostics["l1_cross13"]) == ("PASS", crosses)
        assert result.diagnostics["l1_r5_cut"] is False and result.flags == []

    def test_fixture_t2_at_the_limit(self):
        result = _l1(T2_SIDES)
        assert result.l1_state == "FAIL"
        assert result.diagnostics["l1_cross13"] == 4
        assert result.diagnostics["l1_r5_cut"] is True
        assert result.flags == ["L1_FAILED", "L1_SIDEWAYS"]

    def test_fixture_t3_window_edge(self, monkeypatch):
        sides = "+ - + + + - + + + + + + + +"
        result = _l1(sides)
        assert (result.l1_state, result.diagnostics["l1_cross13"]) == ("PASS", 3)
        monkeypatch.setattr(gates, "L1_SIDE_WEEKS", 14)  # all 14 bars hold 4 changes
        assert gates._l1_cross_count(_diffs(sides)) == 4

    def test_fixture_t4a_an_exact_touch_carries_the_previous_side(self):
        diffs = pd.Series([2, 0, -1, -1, 0, 1, 1, 1, 1, 1, 1, 1, 1], dtype=float)
        count = gates._l1_cross_count(diffs)
        assert count == 2
        result = evaluate_stock("T", make_df(l1_cross13=count))
        assert result.l1_state == "PASS"

    def test_fixture_t4b_cuts_the_second_route_too(self):
        result = _l1(T2_SIDES, **R2_ONLY)
        assert (result.diagnostics["l1_slope_pass"], result.diagnostics["l1_r2_pass"]) == (False, True)
        assert (result.l1_state, result.diagnostics["l1_r5_cut"]) == ("FAIL", True)

    def test_fixture_t4c_no_pass_to_take_away(self):
        result = _l1(T2_SIDES, **NO_ROUTE)
        assert (result.diagnostics["l1_slope_pass"], result.diagnostics["l1_r2_pass"]) == (False, False)
        assert result.l1_state == "FAIL"
        assert result.diagnostics["l1_r5_cut"] is False
        assert result.flags == ["L1_FAILED"]

    # --- Not note fixtures ---

    def test_both_cuts_can_apply_at_once(self):
        result = _l1(T2_SIDES, mo_K=74.5, mo_D=77.6, mo_Dmax4=82.1, l1_below21_2w=True)
        assert result.flags == ["L1_FAILED", "L1_BREAKDOWN", "L1_SIDEWAYS"]

    def test_not_evaluable_is_decided_first(self):
        result = _l1(T2_SIDES, l1_completed_weeks=53)
        assert (result.l1_state, result.flags) == ("NOT_EVALUABLE", ["NOT_EVALUABLE"])
        assert (result.diagnostics["l1_cross13"], result.diagnostics["l1_r5_cut"]) == (None, False)

    def test_a_sideways_row_reads_like_any_other_l1_fail(self):
        row = momentum_continuation.serialize(_l1(T2_SIDES))
        text, _ = momentum_continuation.reason_for(row)
        assert text.startswith('Trend <span class="sd-check-fail">✕</span>')

    def test_weeks_without_any_side_yet_are_not_crosses(self):
        assert gates._l1_cross_count(pd.Series([0.0] * 13)) == 0
        assert gates._l1_cross_count(pd.Series([0.0] * 12 + [1.0])) == 0

    @staticmethod
    def _from_prices(weekly_closes, monday=None) -> int:
        daily = [c for c in weekly_closes for _ in range(5)] + ([] if monday is None else [monday])
        df = pd.DataFrame({
            "date": pd.date_range("2021-01-04", periods=len(daily), freq="B"),
            "open": daily, "high": daily, "low": daily, "close": daily, "volume": 1,
        })
        return gates.add_continuation_indicators(df).iloc[-1]["l1_cross13"]

    def test_count_uses_completed_weeks_only(self):
        # Ten alternating weeks make 9 changes (the flat weeks before them sit exactly on
        # their EMA50, so have no side). The Monday far above would make a 10th.
        assert self._from_prices([100.0] * 50 + [104.0, 96.0] * 5, monday=500.0) == 9

    def test_each_week_is_compared_with_its_own_ema50(self):
        # Steadily rising: every week sits above its own EMA50, though the older closes in
        # the window are below the latest EMA50 value.
        assert self._from_prices([100.0 + 10 * w for w in range(60)]) == 0

    def test_count_is_none_below_the_minimum_history(self):
        dates = pd.date_range("2021-01-04", periods=53 * 5, freq="B")
        df = pd.DataFrame({"date": dates, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1})
        assert gates.add_continuation_indicators(df).iloc[-1]["l1_cross13"] is None

    def test_config_values(self):
        assert (gates.L1_SIDE_WEEKS, gates.L1_SIDE_CROSSES) == (13, 4)


def _session(k, k_prev, d=30.0, d_prev=30.0, week_end=False) -> dict:
    return {"k": k, "k_prev": k_prev, "d": d, "d_prev": d_prev, "week_end": week_end}


FRIDAY_TURN = _session(23.0, 18.0, d=30.0, d_prev=32.0, week_end=True)  # banked TURNED, exit level 20.5


def _later(k) -> dict:
    """A later day against Friday's %K of 23, with no tier of its own (K-D not rising)."""
    return _session(k, 23.0)


def _columns(k, week_end=False) -> dict:
    """A session's wk_s_* columns for make_df."""
    return {
        "wk_s_k": k, "wk_s_k_prev": 23.0, "wk_s_d": 30.0, "wk_s_d_prev": 30.0, "wk_s_week_end": week_end,
    }


class TestTurnedGiveback:
    @pytest.mark.parametrize(
        "k_now, tier",
        [(20.4, "NONE"), (20.5, "TURNED"), (19.0, "NONE"), (23.0, "TURNED")],
        ids=["a", "b", "c", "d"],
    )
    def test_fixture_t5_exit_by_giveback(self, k_now, tier):
        assert _l3_anchor([FRIDAY_TURN])["exit_level"] == 20.5
        assert _l3_anchor([FRIDAY_TURN, _later(k_now)])["tier"] == tier

    def test_fixture_t6_no_latch(self):
        monday, tuesday = _later(20.0), _later(21.0)
        assert _l3_anchor([FRIDAY_TURN, monday])["tier"] == "NONE"
        # Friday's turn on the baseline's own weekly readings (18 -> 23), two sessions back.
        df = make_df(overrides={2: {"wk_s_week_end": True}, 1: _columns(monday["k"])}, **_columns(tuesday["k"]))
        out = _l3_eval(df, True)
        assert (out["l3_tier"], out["l3_tier_age"], out["l3_exit_level"]) == ("TURNED", 2, 20.5)

    def test_fixture_t7_a_live_turn_is_not_cut_by_its_own_level(self):
        out = _l3_eval(make_df(), True)
        assert (out["l3_tier"], out["l3_tier_age"], out["l3_exit_level"]) == ("TURNED", 0, 20.5)
        assert out["l3_provisional"] is True
        assert out["l3_turn_level"] == 18.0

    @pytest.mark.parametrize("d_now, tier", [(35.5, "NONE"), (35.0, "TURNING")], ids=["a", "b"])
    def test_fixture_t8_turning_exits_unchanged(self, d_now, tier):
        friday = _session(29.0, 30.0, d=36.0, d_prev=40.0, week_end=True)
        assert _l3_anchor([friday])["gap_level"] == -10
        later = _session(25.0, 29.0, d=d_now, d_prev=36.0)  # K-D -10.5 / -10.0
        anchor = _l3_anchor([friday, later])
        assert anchor["tier"] == tier
        assert anchor["exit_level"] is None

    def test_fixture_t13_banked_memory(self):
        week = [_later(k) for k in (22.0, 21.0, 20.5, 21.0)]  # Mon to Thu
        next_friday = _session(21.0, 23.0, week_end=True)
        for day in [*week, next_friday]:
            assert _l3_anchor([day])["tier"] == "NONE", "no new turn fires"
        sessions = [FRIDAY_TURN]
        for age, today in enumerate(week, start=1):
            sessions.append(today)
            anchor = _l3_anchor(sessions)
            assert (anchor["tier"], anchor["age"], anchor["exit_level"]) == ("TURNED", age, 20.5)
        anchor = _l3_anchor([*sessions, next_friday])  # age 5
        assert (anchor["tier"], anchor["age"]) == ("NONE", None)

    # --- Not note fixtures ---

    @pytest.mark.parametrize("giveback, exit_level", [(0.6, 20.0), (0.2, 22.0), (1.0, 18.0)])
    def test_the_config_value_is_the_share_that_may_be_given_back(self, monkeypatch, giveback, exit_level):
        monkeypatch.setattr(rules_engine, "L3_GIVEBACK", giveback)
        assert _l3_anchor([FRIDAY_TURN])["exit_level"] == pytest.approx(exit_level)

    def test_an_older_turn_still_holding_beats_a_younger_one_that_dropped_out(self):
        older = _session(23.0, 18.0, week_end=True)  # exit 20.5
        younger = _session(45.0, 23.0, week_end=True)  # exit 34
        anchor = _l3_anchor([older, younger, _session(30.0, 45.0)])
        assert (anchor["tier"], anchor["age"], anchor["exit_level"]) == ("TURNED", 2, 20.5)

    def test_no_exit_level_without_a_turned_anchor(self):
        assert _l3_eval(make_df(wk_s_k=60.0, wk_s_k_prev=55.0), True)["l3_exit_level"] is None
        assert _l3_eval(make_df(), False)["l3_exit_level"] is None

    def test_config_value(self):
        assert gates.L3_GIVEBACK == 0.5


class TestRsiFloorMargin:
    @pytest.mark.parametrize(
        "wclose, macd, floor",
        [(100, 1.2, 40), (100, 1.0, 50), (100, 0.8, 50), (100, -0.1, 50), (250, 2.6, 40), (250, 2.5, 50)],
        ids=["a", "b", "c", "d", "e", "f"],
    )
    def test_fixture_t9_floor_margin(self, wclose, macd, floor):
        out = _l3_rsi_regime(macd, wclose, 45, 46, 41)
        assert out["l3_rsi_floor"] == floor
        assert out["wk_macd_pct"] == pytest.approx(100 * macd / wclose)

    def test_fixture_t10_margin_changes_the_result(self):
        out = _l3_rsi_regime(0.5, 100, 46, 46, 41)
        assert (out["l3_rsi_floor"], out["l3_rsi_hl"]) == (50, True)
        assert (out["l3_rsi_held"], out["l3_rsi_regime"]) == (False, False)

    # --- Not note fixtures ---

    def test_missing_inputs_use_the_higher_floor(self):
        for macd, wclose in ((None, 100), (1.2, None), (float("nan"), 100), (1.2, 0)):
            out = _l3_rsi_regime(macd, wclose, 45, 46, 41)
            assert (out["l3_rsi_floor"], out["wk_macd_pct"]) == (50, None)

    def test_the_weekly_close_is_the_in_progress_bars(self):
        dates = pd.date_range("2025-01-06", periods=301, freq="B")  # ends on a Monday
        closes = [100.0 + i * 0.1 for i in range(301)]
        df = pd.DataFrame({"date": dates, "open": closes, "high": closes, "low": closes, "close": closes, "volume": 1})
        assert gates.add_continuation_indicators(df).iloc[-1]["wk_close"] == closes[-1]

    def test_config_value(self):
        assert gates.L3_MACD_FLOOR_PCT == 1.0


class TestStatusWithTheAmendedPieces:
    @pytest.mark.parametrize("k_now, status", [(20.0, "MONITORED"), (21.0, "QUALIFIED")])
    def test_fixture_t11(self, k_now, status):
        # Baseline: L1 PASS, L2 CONFIRMED, regime and monthly True. Friday banked 18 -> 23.
        result = evaluate_stock("T", make_df(overrides={1: {"wk_s_week_end": True}}, **_columns(k_now)))
        log = result.diagnostics
        assert (result.l1_state, log["l2_state"]) == ("PASS", "CONFIRMED")
        assert log["l3_rsi_regime"] is True and log["l3_mo_ok"] is True
        assert result.status == status


# Every diagnostics column the previous build (Round 2) wrote.
PREVIOUS_LOG_COLUMNS = """
close atr_14 l1_slope_pass l1_r2_pass l1_mroll l1_mroll_k l1_below21_2w l1_r1_cut wk_ema21 mo_K mo_D mo_Kmax4
mo_Dmax4 l2_knife_guard stoch_pt_now rsi_pt_now score_now no_live_trigger l2_state l2_confirmed l2_age pb_ref_high
pb_dip pb_active pb_depth_atr sup_n_valid_zones sup_at_support sup_zone_bottom sup_zone_top sup_zone_touches
sup_cancel_level sup_broken l3_eval l3_tier l3_tier_age l3_banked l3_provisional l3_turn_level l3_gap_level
l3_strong l3_kvalley_now l3_kvalley_prev wk_macd l3_rsi_floor l3_rsi_pb_min l3_rsi_held l3_rsivalley_now
l3_rsivalley_prev l3_rsi_hl l3_rsi_regime mo_K_prev mo_D_prev mo_computable l3_mo_ok l3_score d_K d_D d_K_prev
d_D_prev d_cross_up
""".split()
NEW_LOG_COLUMNS = ("l1_cross13", "l1_r5_cut", "l3_exit_level", "wk_macd_pct")


class TestLogKept:
    @pytest.mark.parametrize("changes", [{}, NO_ROUTE, {"l1_completed_weeks": 20}], ids=["pass", "fail", "short"])
    def test_fixture_t12a_columns_only_added(self, changes):
        """The column half of T12(a). There is no log table to read: see the spec, §9."""
        log = momentum_continuation.serialize(evaluate_stock("T", make_df(**changes)))["diagnostics"]
        assert set(log) == set(PREVIOUS_LOG_COLUMNS) | set(NEW_LOG_COLUMNS)

    def test_new_columns_carry_the_baseline_values(self):
        log = evaluate_stock("T", make_df()).diagnostics
        assert [log[c] for c in NEW_LOG_COLUMNS] == [0, False, 20.5, pytest.approx(100 * 0.8 / 60)]
