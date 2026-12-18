"""Tests for src/setups/momentum_continuation/gates.py - the composition layer built on
top of the shared data_engine primitives (already tested independently in
test_data_engine.py). Covers: the weekly completed-vs-current bar split (including the
"net change only, not every week up" semantic Part A insists on), the L1 weekly/monthly
columns, and the daily, weekly and monthly L3 readings.
"""

import pandas as pd
import pytest

from src.data_engine import macd_line, resample_ohlcv, rsi, stochastic
from src.setups.momentum_continuation import gates
from src.setups.momentum_continuation.gates import L1_MIN_WEEKS, add_continuation_indicators


def _daily_df(n: int, start_close: float = 100.0, start: str = "2021-01-04", step: float = 0.0) -> pd.DataFrame:
    closes = [start_close + i * step for i in range(n)]
    return pd.DataFrame(
        {
            "date": pd.date_range(start, periods=n, freq="B"),
            "open": closes,
            "high": [c + 1 for c in closes],
            "low": [c - 1 for c in closes],
            "close": closes,
            "volume": [1_000_000] * n,
        }
    )


def _weekly_daily_df(weekly_closes: list[float], start: str = "2021-01-04") -> pd.DataFrame:
    """5 business days per week (start must be a Monday so weeks align with no gaps),
    every day's close flat at that week's target close - the Friday close (and so the
    whole week's resampled close) ends up exactly `weekly_closes[w]`."""
    closes = [c for c in weekly_closes for _ in range(5)]
    n = len(closes)
    return pd.DataFrame(
        {
            "date": pd.date_range(start, periods=n, freq="B"),
            "open": closes,
            "high": [c + 1 for c in closes],
            "low": [c - 1 for c in closes],
            "close": closes,
            "volume": [1_000_000] * n,
        }
    )


class TestWeeklyBarCompleteness:
    def test_not_evaluable_below_54_completed_weeks(self):
        df = _weekly_daily_df([100.0 + w for w in range(50)])  # 50 weeks < L1_MIN_WEEKS
        result = add_continuation_indicators(df)
        assert result.iloc[-1]["l1_completed_weeks"] < L1_MIN_WEEKS

    def test_l1_ema50_uses_only_completed_bars_and_excludes_todays_partial_week(self):
        weekly_closes = [100.0 + w for w in range(60)]
        df = _weekly_daily_df(weekly_closes)
        df = pd.concat([df, pd.DataFrame({  # one extra Monday session, not a full week yet
            "date": [df["date"].iloc[-1] + pd.tseries.offsets.BDay(1)],
            "open": [500.0], "high": [501.0], "low": [499.0], "close": [500.0], "volume": [1_000_000],
        })], ignore_index=True)
        result = add_continuation_indicators(df)
        last = result.iloc[-1]
        # The last COMPLETED week is still week 59 (close 159.0) - the stray Monday close
        # of 500 must not leak into l1_ema50's EMA.
        expected_ema50 = pd.Series(weekly_closes).ewm(span=50, adjust=False).mean().iloc[-1]
        assert last["l1_ema50"] == pytest.approx(expected_ema50)

    def test_l1_passes_despite_a_dip_partway_through_the_lookback_as_long_as_net_change_is_positive(self):
        weekly_closes = [100.0 + w for w in range(55)]
        weekly_closes[-2] -= 5.0  # a dip two weeks ago...
        weekly_closes[-1] += 0.1  # ...but this week still nets above 4 weeks ago overall
        df = _weekly_daily_df(weekly_closes)
        result = add_continuation_indicators(df)
        last = result.iloc[-1]
        assert last["l1_ema50"] > last["l1_ema50_4w_ago"]


class TestWeeklyReadings:
    def test_weekly_k_now_reflects_the_in_progress_bar_weekly_k_prev_does_not(self):
        weekly_closes = [100.0 + w for w in range(45)]
        df = _weekly_daily_df(weekly_closes)
        before = add_continuation_indicators(df).iloc[-1]

        df_with_partial_week = pd.concat([df, pd.DataFrame({
            "date": [df["date"].iloc[-1] + pd.tseries.offsets.BDay(1)],
            "open": [10.0], "high": [10.0], "low": [1.0], "close": [1.0], "volume": [1_000_000],
        })], ignore_index=True)
        after = add_continuation_indicators(df_with_partial_week).iloc[-1]

        assert after["weekly_k_now"] != pytest.approx(before["weekly_k_now"])
        assert after["weekly_k_prev"] == pytest.approx(before["weekly_k_now"])


# --- Round 1 (change note 2026-11-18) ---


def _wiggly_daily_df(n: int = 400, seed: int = 7) -> pd.DataFrame:
    import numpy as np

    rng = np.random.default_rng(seed)
    closes = 100 + np.cumsum(rng.normal(0, 1.5, n))
    return pd.DataFrame(
        {
            "date": pd.date_range("2021-01-04", periods=n, freq="B"),
            "open": closes,
            "high": closes + 1.0,
            "low": closes - 1.0,
            "close": closes,
            "volume": [1_000_000] * n,
        }
    )


class TestL3Columns:
    def test_per_session_anchor_inputs_are_point_in_time(self):
        """Each recent session's readings equal what that night's own run computed."""
        raw = _wiggly_daily_df(600)
        full = add_continuation_indicators(raw)
        columns = [c for c in full.columns if c.startswith("wk_s_") and c != "wk_s_week_end"]
        assert len(columns) == 6
        for back in range(1, gates.L3_VALID_SESSIONS):
            then = add_continuation_indicators(raw.iloc[:-back]).iloc[-1]
            now = full.iloc[-1 - back]
            pd.testing.assert_series_equal(then[columns], now[columns], check_names=False, check_dtype=False)

    def test_only_the_valid_sessions_carry_anchor_inputs(self):
        full = add_continuation_indicators(_wiggly_daily_df(600))
        assert full["wk_s_k"].notna().sum() == gates.L3_VALID_SESSIONS
        assert full["wk_s_k"].tail(gates.L3_VALID_SESSIONS).notna().all()

    def test_weekly_readings_come_from_the_series_with_the_in_progress_bar(self):
        raw = _wiggly_daily_df(598)
        last = add_continuation_indicators(raw).iloc[-1]
        weekly = resample_ohlcv(raw, "W-FRI")
        k, d = stochastic(weekly, *gates.MC_STOCH)
        assert (last["wk_s_k"], last["wk_s_k_prev"]) == pytest.approx((k.iloc[-1], k.iloc[-2]))
        assert (last["wk_s_d"], last["wk_s_d_prev"]) == pytest.approx((d.iloc[-1], d.iloc[-2]))
        assert last["wk_macd"] == pytest.approx(macd_line(weekly["close"], 12, 26).iloc[-1])
        valleys = gates._l3_valleys(rsi(weekly["close"], 14))
        assert (last["wk_rsivalley_now"], last["wk_rsivalley_prev"]) == pytest.approx(valleys)
        assert last["wk_rsi_pb_min"] <= rsi(weekly["close"], 14).iloc[-1]

    def test_previous_month_comes_from_the_same_completed_series_as_l1(self):
        raw = _wiggly_daily_df(600)
        last = add_continuation_indicators(raw).iloc[-1]
        weekly = resample_ohlcv(raw, "W-FRI")
        completed_end = weekly["date"].iloc[-1] if raw["date"].iloc[-1].weekday() == 4 else weekly["date"].iloc[-2]
        monthly = resample_ohlcv(raw[raw["date"] < completed_end.replace(day=1)], "ME")
        k, d = stochastic(monthly, *gates.MC_STOCH)
        assert (last["mo_K"], last["mo_K_prev"]) == pytest.approx((k.iloc[-1], k.iloc[-2]))
        assert (last["mo_D"], last["mo_D_prev"]) == pytest.approx((d.iloc[-1], d.iloc[-2]))

    def test_previous_month_is_none_with_too_little_history(self):
        last = add_continuation_indicators(_weekly_daily_df([100.0 + w for w in range(40)])).iloc[-1]
        assert pd.isna(last["mo_K_prev"]) and pd.isna(last["mo_D_prev"])

    def test_daily_stoch_columns(self):
        raw = _wiggly_daily_df(120)
        result = add_continuation_indicators(raw)
        k, d = stochastic(raw, *gates.MC_STOCH)
        pd.testing.assert_series_equal(result["d_K"], k, check_names=False)
        pd.testing.assert_series_equal(result["d_D_prev"], d.shift(1), check_names=False)

    @pytest.mark.parametrize("n", [1, 2, 3, 15, 60])
    def test_very_short_histories_do_not_error(self, n):
        assert len(add_continuation_indicators(_wiggly_daily_df(n))) == n


class TestL1R1R2Columns:
    def test_below_ema21_needs_both_of_the_last_two_completed_weeks(self):
        both = [100.0 + w for w in range(58)] + [60.0, 55.0]
        one = [100.0 + w for w in range(59)] + [55.0]
        assert bool(add_continuation_indicators(_weekly_daily_df(both)).iloc[-1]["l1_below21_2w"]) is True
        assert bool(add_continuation_indicators(_weekly_daily_df(one)).iloc[-1]["l1_below21_2w"]) is False

    def test_r2_columns_are_the_completed_week_ema21_and_its_value_two_weeks_ago(self):
        weekly_closes = [100.0 + w for w in range(60)]
        last = add_continuation_indicators(_weekly_daily_df(weekly_closes)).iloc[-1]
        ema21 = pd.Series(weekly_closes).ewm(span=21, adjust=False).mean()
        assert last["l1_wclose"] == pytest.approx(weekly_closes[-1])
        assert last["wk_ema21"] == pytest.approx(ema21.iloc[-1])
        assert last["wk_ema21_prior"] == pytest.approx(ema21.iloc[-3])

    def test_r2_columns_use_completed_weeks_only(self):
        weekly_closes = [100.0 + w for w in range(60)]
        df = _weekly_daily_df(weekly_closes)
        df = pd.concat([df, pd.DataFrame({
            "date": [df["date"].iloc[-1] + pd.tseries.offsets.BDay(1)],
            "open": [500.0], "high": [501.0], "low": [499.0], "close": [500.0], "volume": [1_000_000],
        })], ignore_index=True)
        last = add_continuation_indicators(df).iloc[-1]
        assert last["l1_wclose"] == pytest.approx(weekly_closes[-1])

    def test_monthly_stoch_is_none_with_too_little_history(self):
        # ~11 months: too few monthly bars for MC_STOCH (7,3,3: K at month 9, D at 11, the 4-month max at 12 and 14).
        # With the old (14,3,3) this held at ~14 months, past L1_MIN_WEEKS; at 7 the monthly reading arrives with it.
        last = add_continuation_indicators(_weekly_daily_df([100.0 + w for w in range(48)])).iloc[-1]
        assert last["l1_completed_weeks"] < L1_MIN_WEEKS
        assert pd.isna(last["mo_K"]) and pd.isna(last["mo_D"]) and pd.isna(last["mo_Kmax4"])
        assert pd.isna(last["mo_Dmax4"])

    def test_monthly_stoch_is_computed_with_enough_history(self):
        last = add_continuation_indicators(_wiggly_daily_df(600)).iloc[-1]
        assert pd.notna(last["mo_K"]) and pd.notna(last["mo_D"])
        assert last["mo_Kmax4"] >= last["mo_K"]
        assert last["mo_Dmax4"] >= last["mo_D"]

    def test_monthly_stoch_ignores_the_month_of_the_last_completed_weekly_bar(self):
        df = _wiggly_daily_df(600)
        before = add_continuation_indicators(df).iloc[-1]
        weekly = resample_ohlcv(df, "W-FRI")
        completed_end = weekly["date"].iloc[-1] if df["date"].iloc[-1].weekday() == 4 else weekly["date"].iloc[-2]
        month_start = completed_end.replace(day=1).normalize()
        # Wreck every session from that month onward: the monthly stoch may only read months
        # that ended before the month of the last completed weekly bar.
        tampered = df.copy()
        mask = tampered["date"] >= month_start
        tampered.loc[mask, ["open", "high", "low", "close"]] = tampered.loc[mask, ["open", "high", "low", "close"]] * 3
        after = add_continuation_indicators(tampered).iloc[-1]
        for col in ("mo_K", "mo_D", "mo_Kmax4", "mo_Dmax4"):
            assert after[col] == pytest.approx(before[col])
