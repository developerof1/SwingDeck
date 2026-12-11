"""Short Bursts combine (change note 2026-12-10, "L2 seller-exhaustion revision"): turns L2 and the
QQQ regime into one conviction and one status per ticker, and composes the setup's whole result
(`evaluate_short_bursts`, the Setup's evaluate). Pure logic, no I/O.

Conviction is the regime alone: High when QQQ is weak, Moderate otherwise (an unknown regime - no
QQQ bar for that session - included). It is read as of today for an ARMED name and as of the fire day
for a name that has fired, so it does not move after the signal. The stretch tier and capitulation
are logged and shown on the row, never graded.

Status: Qualified is a fire with K or D off the floor. Developing is a floor-hook fire, or an ARMED
name that passes L1 today with no fresh decisive low. Everything else is Monitored.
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
from src.setups.short_bursts.rules_engine import EvalResult, _finite, _py, evaluate_stock

CONVICTION_HIGH = "High"
CONVICTION_MODERATE = "Moderate"

STATUS_QUALIFIED = "QUALIFIED"
STATUS_DEVELOPING = "DEVELOPING"
STATUS_MONITORED = "MONITORED"

REGIME_COLUMN = "sb_qqq_below_ema21_pct"


def conviction_for(qqq_weak: bool | None) -> str:
    """High when QQQ is weak; Moderate when it is not, or unknown (None)."""
    return CONVICTION_HIGH if qqq_weak else CONVICTION_MODERATE


def status_for(
    l2_state: str, floor_hook: bool | None = None, l1_pass_today: bool | None = None,
    fresh_low_today: bool | None = None,
) -> str:
    """CONFIRMED: Qualified, or Developing for a floor hook. ARMED: Developing only if L1 passes
    today with no fresh decisive low. Everything else - including NOT_EVALUABLE - is Monitored."""
    if l2_state == L2_CONFIRMED:
        return STATUS_DEVELOPING if floor_hook else STATUS_QUALIFIED
    if l2_state == L2_ARMED and l1_pass_today and not fresh_low_today:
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
    conviction = conviction_for(weak) if graded_at is not None else None
    today = _regime_at(df, len(df) - 1) if not df.empty else None
    status = status_for(l2.state, l2.floor_hook, l2.l1_pass_today, l2.fresh_low_today)

    diagnostics = {
        **l1.diagnostics,
        "sb_l2_state": l2.state,
        "sb_arm_date": l2.arm_date,
        "sb_fire_date": l2.fire_date,
        "sb_sessions_arm_to_fire": l2.sessions_arm_to_fire,
        "sb_sessions_since_fire": l2.sessions_since_fire,
        "sb_arm_age": l2.arm_age,
        "sb_burst_low": _py(l2.burst_low),
        "sb_confirm_close": _py(l2.confirm_close),
        "sb_target_price": _py(l2.target_price),
        "sb_arm_tier": l2.arm_tier,
        "sb_capitulation_in_window": l2.capitulation_in_window,
        "sb_k_rise_pts_at_fire": _py(l2.k_rise_pts_at_fire),
        "sb_floor_hook": l2.floor_hook,
        "sb_fresh_low_today": l2.fresh_low_today,
        "sb_l1_pass_today": l2.l1_pass_today,
        "sb_qqq_weak": weak,
        "sb_qqq_below_ema21_pct": pct,
        "sb_qqq_today_below_ema21_pct": today,
        "sb_conviction": conviction,
        "sb_status": status,
        "sb_end_date": l2.end_date,
        "sb_sessions_fire_to_end": l2.sessions_fire_to_end,
        "sb_unfired_arm_date": l2.unfired_arm_date,
        "sb_unfired_end_date": l2.unfired_end_date,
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
