"""Short Bursts combine (change note 2026-12-09, "L2 / combine / UI"): turns L1, L2, the stretch
tier and the QQQ regime into one conviction and one status per ticker, and composes the setup's
whole result (`evaluate_short_bursts`, the Setup's evaluate). Pure logic, no I/O.

Conviction is the arm-day stretch tier graded by the regime: tier A + QQQ weak = High, A + not weak
or B + weak = Moderate, B + not weak = Low. The regime is read as of today for an ARMED name and as
of the fire day for a name that has fired, so conviction does not move after the signal. An unknown
regime (no QQQ bar for that session) is graded as not weak. The capitulation tag is shown, never
graded: it already forces tier A in L1.
"""

from dataclasses import dataclass, field

import pandas as pd

from src.setups.short_bursts.gates import SB_QQQ_BELOW_EMA21_MIN_PCT
from src.setups.short_bursts.l2 import (
    L2_ARMED,
    L2_CONFIRMED,
    L2Result,
    evaluate_l2,
)
from src.setups.short_bursts.rules_engine import TIER_A, EvalResult, _finite, _py, evaluate_stock

CONVICTION_HIGH = "High"
CONVICTION_MODERATE = "Moderate"
CONVICTION_LOW = "Low"

STATUS_QUALIFIED = "QUALIFIED"
STATUS_DEVELOPING = "DEVELOPING"
STATUS_MONITORED = "MONITORED"

REGIME_COLUMN = "sb_qqq_below_ema21_pct"


def conviction_for(tier: str | None, qqq_weak: bool | None) -> str | None:
    """None when there is no tier to grade (no episode). An unknown regime (None) is not weak."""
    if tier is None:
        return None
    weak = bool(qqq_weak)
    if tier == TIER_A:
        return CONVICTION_HIGH if weak else CONVICTION_MODERATE
    return CONVICTION_MODERATE if weak else CONVICTION_LOW


def status_for(l2_state: str, conviction: str | None) -> str:
    """Qualified: CONFIRMED with High or Moderate. Developing: ARMED, or CONFIRMED with Low (Low
    is capped there). Everything else - including NOT_EVALUABLE - is Monitored."""
    if l2_state == L2_CONFIRMED:
        return STATUS_DEVELOPING if conviction == CONVICTION_LOW else STATUS_QUALIFIED
    if l2_state == L2_ARMED:
        return STATUS_DEVELOPING
    return STATUS_MONITORED


def _regime_at(df: pd.DataFrame, position: int | None) -> float | None:
    """Percent QQQ was below its EMA21 on the session at `position`; None when unknown."""
    if position is None or REGIME_COLUMN not in df.columns:
        return None
    value = df[REGIME_COLUMN].iloc[position]
    return float(value) if _finite(value) else None


@dataclass
class ShortBurstsResult:
    l1: EvalResult
    l2: L2Result
    conviction: str | None = None
    qqq_weak: bool | None = None
    qqq_below_ema21_pct: float | None = None  # the reading conviction was graded on
    qqq_today_below_ema21_pct: float | None = None  # today's, for the header
    status: str = STATUS_MONITORED
    diagnostics: dict = field(default_factory=dict)


def combine(l1: EvalResult, l2: L2Result, df: pd.DataFrame) -> ShortBurstsResult:
    graded_at = None
    if l2.state == L2_ARMED:
        graded_at = l2.today_index
    elif l2.fire_index is not None:
        graded_at = l2.fire_index
    pct = _regime_at(df, graded_at)
    weak = None if pct is None else pct >= SB_QQQ_BELOW_EMA21_MIN_PCT
    conviction = conviction_for(l2.arm_tier, weak) if graded_at is not None else None
    today = _regime_at(df, len(df) - 1) if not df.empty else None
    status = status_for(l2.state, conviction)

    diagnostics = {
        **l1.diagnostics,
        "sb_l2_state": l2.state,
        "sb_arm_date": l2.arm_date,
        "sb_fire_date": l2.fire_date,
        "sb_window_day_of_fire": l2.window_day_of_fire,
        "sb_sessions_since_fire": l2.sessions_since_fire,
        "sb_days_left": l2.days_left,
        "sb_burst_low": _py(l2.burst_low),
        "sb_confirm_close": _py(l2.confirm_close),
        "sb_target_price": _py(l2.target_price),
        "sb_arm_tier": l2.arm_tier,
        "sb_capitulation_in_window": l2.capitulation_in_window,
        "sb_qqq_weak": weak,
        "sb_qqq_below_ema21_pct": pct,
        "sb_qqq_today_below_ema21_pct": today,
        "sb_conviction": conviction,
        "sb_status": status,
        "sb_end_date": l2.end_date,
        "sb_sessions_fire_to_end": l2.sessions_fire_to_end,
    }
    return ShortBurstsResult(
        l1=l1, l2=l2, conviction=conviction, qqq_weak=weak, qqq_below_ema21_pct=pct,
        qqq_today_below_ema21_pct=today, status=status, diagnostics=diagnostics,
    )


def evaluate_short_bursts(ticker: str, df: pd.DataFrame) -> ShortBurstsResult:
    """The Setup's evaluate: L1 (unchanged), then L2, then combine, on the last completed session."""
    l1 = evaluate_stock(ticker, df)
    l2 = evaluate_l2(df, l1.l1_state)
    return combine(l1, l2, df)
