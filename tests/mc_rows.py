"""A hand-set Momentum Continuation DataFrame: the already-derived columns that
rules_engine.evaluate_stock reads, so a test controls exactly the condition under
examination without deriving anything from price data.

The baseline qualifies: L1 passes on the slope route, L2 is CONFIRMED by a touch today, the
weekly anchor is a live TURNED (K 18 -> 23, no StrongTurned), the RSI regime holds and the
monthly stoch is up - Qualified, score 4.
"""

import pandas as pd

from src.setups.momentum_continuation.gates import L2_MIN_SESSIONS

NAN = float("nan")

BASELINE_ROW = {
    "close": 60.0,
    "atr_14": 2.0,
    # L1
    "l1_completed_weeks": 60,
    "l1_ema50": 105.0,
    "l1_ema50_4w_ago": 100.0,  # rising -> slope route passes
    "l1_wclose": 110.0,
    "wk_ema21": 108.0,
    "wk_ema21_prior": 109.0,  # EMA21 falling -> R2 route off, slope test is the only pass
    "l1_below21_2w": False,
    "l1_cross13": 0,
    "mo_K": 60.0,
    "mo_D": 55.0,
    "mo_Kmax4": 70.0,
    "mo_Dmax4": 65.0,
    # L2: pullback with a support touch on the last row only (set in make_df)
    "l2_ref_high": 70.0,
    "l2_dip": False,
    "l2_pb_active": True,
    "l2_n_valid_zones": 2,
    "l2_at_support": False,
    "l2_touch_bottom": NAN,
    "l2_touch_top": NAN,
    "l2_touch_count": NAN,
    "l2_touch_cancel": NAN,
    # L3 anchor inputs, per session
    "wk_s_k": 23.0,
    "wk_s_k_prev": 18.0,
    "wk_s_d": 30.0,
    "wk_s_d_prev": 32.0,
    "wk_s_kvalley_now": NAN,
    "wk_s_kvalley_prev": NAN,
    "wk_s_week_end": False,
    # L3 RSI regime and monthly (mo_K/mo_D above)
    "wk_macd": 0.8,
    "wk_close": 60.0,  # the MACD line is 1.33% of it: RSI floor 40
    "wk_rsi_pb_min": 45.0,
    "wk_rsivalley_now": 46.0,
    "wk_rsivalley_prev": 41.0,
    "mo_K_prev": 55.0,
    "mo_D_prev": 52.0,
    # L3-R6 daily stoch (logged only)
    "d_K": 25.0,
    "d_D": 20.0,
    "d_K_prev": 18.0,
    "d_D_prev": 19.0,
    # weekly readings and MACD badge inputs (non-negative history keeps the badge off)
    "weekly_k_now": 23.0,
    "weekly_k_prev": 18.0,
    "weekly_rsi_now": 55.0,
    "weekly_rsi_prev": 50.0,
    "weekly_hist_now": 0.5,
    "weekly_hist_t1": 0.2,
    "weekly_hist_t2": 0.1,
    "weekly_hist_t3": 0.05,
}

TOUCH = {
    "l2_at_support": True,
    "l2_touch_bottom": 57.5,
    "l2_touch_top": 58.9,
    "l2_touch_count": 2,
    "l2_touch_cancel": 55.5,
}


def make_df(n: int = L2_MIN_SESSIONS + 10, overrides: dict[int, dict] | None = None, touch_age: int | None = 0,
            **today) -> pd.DataFrame:
    """`overrides` sets columns on sessions keyed by offset from today (0 = today);
    `today` is shorthand for offset 0; `touch_age` places the support touch (None = none)."""
    df = pd.DataFrame({column: [value] * n for column, value in BASELINE_ROW.items()})
    df["date"] = pd.date_range("2024-01-01", periods=n, freq="B")
    changes: dict[int, dict] = {}
    if touch_age is not None and touch_age < n:
        changes[touch_age] = dict(TOUCH)
    for offset, columns in (overrides or {}).items():
        changes.setdefault(offset, {}).update(columns)
    changes.setdefault(0, {}).update(today)
    for offset, columns in changes.items():
        for column, value in columns.items():
            df.loc[n - 1 - offset, column] = value
    return df
