"""Shadow L2 ("confirmed pullback", L2S-R1..R3). Test names carry the fixture numbers of
docs/Momentum_Continuation_V2_ChangeNote_Round2_L2_2026-11-24.md; those feed values straight
into the functions, no price history needed."""

import json

import numpy as np
import pandas as pd
import pytest

from src.setups.momentum_continuation import gates
from src.setups.momentum_continuation.gates import add_continuation_indicators
from src.setups.momentum_continuation.rules_engine import L2S_LOG_COLUMNS, _l2s_eval, evaluate_stock

ZONE_PIVOTS = [50.0, 50.8, 51.7, 58.0, 58.4, 70.0]  # fixture 5, ATR 2.0


class TestPullback:
    @pytest.mark.parametrize("close, dip", [(92.0, True), (93.0, True), (93.01, False)])
    def test_fixture_1_depth(self, close, dip):
        closes = pd.Series([100.0] * 29 + [close])
        ref_high, dips, _active = gates._l2s_pullback(closes, pd.Series([2.0] * 30))
        assert ref_high.iloc[-1] == 100.0
        assert bool(dips.iloc[-1]) is dip

    @pytest.mark.parametrize("days_ago, active", [(4, True), (5, False)])
    def test_fixture_2_memory(self, days_ago, active):
        closes = [100.0] * 40
        closes[-1 - days_ago] = 90.0
        _high, dips, pb_active = gates._l2s_pullback(pd.Series(closes), pd.Series([2.0] * 40))
        assert dips.tolist().count(True) == 1
        assert bool(pb_active.iloc[-1]) is active


class TestPivots:
    def test_fixture_3_five_bars_each_side(self):
        pivots = gates._l2s_pivot_lows([9, 8, 7, 6, 5, 6, 7, 8, 9, 10, 11, 12])
        assert pivots == [4]
        assert gates._l2s_usable_pivots(pivots, 8) == []
        assert gates._l2s_usable_pivots(pivots, 9) == [4]

    def test_fixture_4_tie(self):
        assert gates._l2s_pivot_lows([9, 8, 7, 6, 5, 5, 6, 7, 8, 9, 10, 11]) == [4]

    # Not note fixtures: the same rules away from the start of the data.
    def test_pivot_with_full_windows(self):
        assert gates._l2s_pivot_lows([12, 11, 10, 9, 8, 7, 6, 5, 6, 7, 8, 9, 10, 11]) == [7]

    def test_pivot_is_usable_only_five_sessions_later(self):
        assert gates._l2s_usable_pivots([7], 11) == []
        assert gates._l2s_usable_pivots([7], 12) == [7]

    def test_tie_with_full_windows_counts_only_the_earlier(self):
        lows = [12, 11, 10, 9, 8, 7, 5, 6, 5, 7, 8, 9, 10, 11, 12]
        assert gates._l2s_pivot_lows(lows) == [6]

    def test_later_equal_low_counts_when_the_earlier_one_is_not_a_pivot(self):
        # Index 9 (low 5) has the 4 at index 5 inside its window, so it is no pivot; the
        # equal low at index 11 doesn't, and counts.
        lows = [20, 19, 18, 17, 16, 4, 12, 11, 10, 5, 9, 5, 9, 10, 11, 12, 13, 14]
        assert gates._l2s_pivot_lows(lows) == [5, 11]

    def test_lookback_limit_is_inclusive(self):
        assert gates._l2s_usable_pivots([10], 10 + gates.L2S_SUP_LOOKBACK) == [10]
        assert gates._l2s_usable_pivots([10], 11 + gates.L2S_SUP_LOOKBACK) == []


class TestZones:
    def test_fixture_5(self):
        zones = gates._l2s_valid_zones(ZONE_PIVOTS, 2.0)
        assert [z["touches"] for z in zones] == [3, 2]  # 70.0 has one touch: not valid
        assert [z["bottom"] for z in zones] == pytest.approx([49.5, 57.5])
        assert [z["top"] for z in zones] == pytest.approx([52.2, 58.9])

    @pytest.mark.parametrize(
        "low, close, pb_active, hit",
        [
            (58.5, 59.5, True, True),
            (59.2, 60.0, True, False),
            (57.0, 57.0, True, False),
            (69.9, 70.5, True, False),
            (58.5, 59.5, False, False),
        ],
        ids=["a", "b", "c", "d", "e"],
    )
    def test_fixture_6_at_support(self, low, close, pb_active, hit):
        zone = gates._l2s_support_zone(gates._l2s_valid_zones(ZONE_PIVOTS, 2.0), low, close, pb_active)
        assert (zone is not None) is hit

    def test_lowest_bottom_wins(self):
        zone = gates._l2s_support_zone(gates._l2s_valid_zones(ZONE_PIVOTS, 2.0), 50.0, 60.0, True)
        assert zone["bottom"] == pytest.approx(49.5)


def _confirm_df(closes_after: list[float], touches=(0,), pb_active=True, n_before: int = 270) -> pd.DataFrame:
    """History ending with a Zone B touch on day s followed by `closes_after`; `touches`
    lists the offsets from s that are at-support days. Cancel level 55.5."""
    n = n_before + 1 + len(closes_after)
    df = pd.DataFrame({
        "close": [60.0] * (n_before + 1) + closes_after,
        "atr_14": [2.0] * n,
        "l2s_ref_high": 70.0, "l2s_dip": False, "l2s_pb_active": pb_active,
        "l2s_n_valid_zones": 2, "l2s_at_support": False,
        "l2s_touch_bottom": np.nan, "l2s_touch_top": np.nan,
        "l2s_touch_count": np.nan, "l2s_touch_cancel": np.nan,
    })
    for offset in touches:
        if offset <= len(closes_after):
            row = n_before + offset
            df.loc[row, "l2s_at_support"] = True
            df.loc[row, "l2s_touch_bottom"] = 57.5
            df.loc[row, "l2s_touch_top"] = 58.9
            df.loc[row, "l2s_touch_count"] = 2
            df.loc[row, "l2s_touch_cancel"] = 55.5
    return df


class TestConfirmation:
    CLOSES = [58.0, 56.0, 55.6, 57.0, 58.5, 59.0]

    @pytest.mark.parametrize("day", [3, 4])
    def test_fixture_7_confirmed_inside_window(self, day):
        out = _l2s_eval(_confirm_df(self.CLOSES[:day]))
        assert (out["l2s_state"], out["l2s_age"]) == ("CONFIRMED", day)
        assert out["sup_cancel_level"] == pytest.approx(55.5)
        assert (out["sup_zone_bottom"], out["sup_zone_touches"]) == (57.5, 2)

    @pytest.mark.parametrize("pb_active, state", [(True, "PULLBACK_NO_SUPPORT"), (False, "NO_PULLBACK")])
    def test_fixture_7_expires_on_day_5(self, pb_active, state):
        out = _l2s_eval(_confirm_df(self.CLOSES[:5], pb_active=pb_active))
        assert out["l2s_state"] == state
        assert out["l2s_confirmed"] is False and out["l2s_age"] is None and out["sup_broken"] is False
        assert out["sup_zone_bottom"] is None and out["sup_cancel_level"] is None

    @pytest.mark.parametrize(
        "day, state, broken",
        [(1, "CONFIRMED", False), (2, "CANCELLED", True), (3, "CANCELLED", True),
         (4, "CANCELLED", True), (5, "PULLBACK_NO_SUPPORT", False)],
    )
    def test_fixture_8_cancel(self, day, state, broken):
        out = _l2s_eval(_confirm_df([58.0, 55.4, 57.0, 57.0, 57.0][:day]))
        assert (out["l2s_state"], out["sup_broken"]) == (state, broken)

    def test_fixture_9_second_touch_after_a_cancel(self):
        out = _l2s_eval(_confirm_df([58.0, 55.4, 57.0, 58.0], touches=(0, 4)))
        assert (out["l2s_state"], out["l2s_age"], out["sup_broken"]) == ("CONFIRMED", 0, False)


def _random_walk(n: int, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    closes = 200 + np.cumsum(rng.normal(0, 1.5, n))
    return pd.DataFrame({
        "date": pd.date_range("2021-01-04", periods=n, freq="B"),
        "open": closes,
        "high": closes + rng.uniform(0.2, 2, n),
        "low": closes - rng.uniform(0.2, 2, n),
        "close": closes,
        "volume": [1_000_000] * n,
    })


class TestEndToEnd:
    def test_fixture_10_history_check(self):
        short = evaluate_stock("T", add_continuation_indicators(_random_walk(259))).diagnostics
        assert short["l2s_state"] == "NOT_EVALUABLE"
        assert all(short[c] is None for c in L2S_LOG_COLUMNS if c != "l2s_state")
        full = evaluate_stock("T", add_continuation_indicators(_random_walk(260))).diagnostics
        assert full["l2s_state"] != "NOT_EVALUABLE"
        assert full["pb_ref_high"] is not None

    def test_fixture_11_no_effect_on_status(self):
        """Forcing the shadow L2 to CONFIRMED moves nothing but its own log columns. (The
        old-code vs new-code comparison was run separately at build time.)"""
        df = add_continuation_indicators(_random_walk(500))
        base = evaluate_stock("T", df)
        forced = df.copy()
        forced["l2s_at_support"] = True
        forced["l2s_touch_cancel"] = 0.0
        for column in ("l2s_touch_bottom", "l2s_touch_top", "l2s_touch_count"):
            forced[column] = 2.0
        changed = evaluate_stock("T", forced)
        assert changed.diagnostics["l2s_state"] == "CONFIRMED"
        for name in ("status", "l1_state", "l2_state", "l2_age", "armed", "l3_score", "flags"):
            assert getattr(changed, name) == getattr(base, name)

    def test_logged_when_l1_does_not_pass_and_json_safe(self):
        result = evaluate_stock("T", add_continuation_indicators(_random_walk(262)))  # under L1's 54 weeks
        assert result.l1_state != "PASS"
        assert result.diagnostics["l2s_state"] != "NOT_EVALUABLE"
        json.dumps({c: result.diagnostics[c] for c in L2S_LOG_COLUMNS}, allow_nan=False)

    def test_a_sessions_values_do_not_change_when_later_sessions_arrive(self):
        """The stateless recompute gives each recent session exactly what that night's run
        computed, so a touch's zone and cancel level stay fixed."""
        touches = 0
        for seed in range(15):
            raw = _random_walk(420, seed)
            full = add_continuation_indicators(raw)
            columns = [c for c in full.columns if c.startswith("l2s_")]
            for back in range(1, gates.L2S_CONFIRM_SESSIONS):
                then = add_continuation_indicators(raw.iloc[:-back]).iloc[-1]
                now = full.iloc[-1 - back]
                pd.testing.assert_series_equal(then[columns], now[columns], check_names=False)
                touches += bool(now["l2s_at_support"])
        assert touches > 0, "the data must contain at least one touch"
