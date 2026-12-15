"""Short Bursts combine: turns tonight's L2 result and the QQQ regime into one conviction and one
status per ticker (the interim mapping of change note L2 R2, 2026-12-14), and composes the setup's
whole result (`evaluate_short_bursts`, the Setup's evaluate). Pure logic, no I/O, no state.
"""

from dataclasses import dataclass, field

import pandas as pd

from src.setups.short_bursts.gates import SB_L2_EXHAUST_MODE, SB_QQQ_BELOW_EMA21_MIN_PCT
from src.setups.short_bursts.l2 import L2_PASS, L2Result, evaluate_l2
from src.setups.short_bursts.rules_engine import TIER_A, EvalResult, _finite, evaluate_stock

CONVICTION_HIGH = "High"
CONVICTION_MODERATE = "Moderate"

STATUS_QUALIFIED = "QUALIFIED"
STATUS_DEVELOPING = "DEVELOPING"
STATUS_MONITORED = "MONITORED"

REGIME_COLUMN = "sb_qqq_below_ema21_pct"


def conviction_for(qqq_weak: bool | None) -> str:
    """High when QQQ is weak; Moderate when it is not, or unknown (None)."""
    return CONVICTION_HIGH if qqq_weak else CONVICTION_MODERATE


def status_for(l2_result: str, stretch_tier: str | None) -> str:
    """An L2 PASS is Qualified on stretch tier A and Developing on tier B; everything else -
    including an L1 that did not pass and NOT_EVALUABLE - is Monitored."""
    if l2_result != L2_PASS:
        return STATUS_MONITORED
    return STATUS_QUALIFIED if stretch_tier == TIER_A else STATUS_DEVELOPING


def _regime_today(df: pd.DataFrame) -> float | None:
    """Percent QQQ is below its EMA21 on the evaluated session; None when unknown."""
    if df.empty or REGIME_COLUMN not in df.columns:
        return None
    value = df[REGIME_COLUMN].iloc[-1]
    return float(value) if _finite(value) else None


@dataclass
class ShortBurstsResult:
    l1: EvalResult
    l2: L2Result
    conviction: str | None = None
    qqq_weak: bool | None = None
    qqq_below_ema21_pct: float | None = None
    status: str = STATUS_MONITORED
    diagnostics: dict = field(default_factory=dict)


def combine(l1: EvalResult, l2: L2Result, df: pd.DataFrame) -> ShortBurstsResult:
    pct = _regime_today(df)
    weak = None if pct is None else pct >= SB_QQQ_BELOW_EMA21_MIN_PCT
    conviction = conviction_for(weak) if l2.result == L2_PASS else None  # graded as of today
    status = status_for(l2.result, l1.diagnostics.get("stretch_tier"))

    diagnostics = {
        **l1.diagnostics,
        "sb_l2_result": l2.result,
        "sb_l2_pass_reasons": l2.pass_reasons,
        "sb_exhaust_mode": SB_L2_EXHAUST_MODE,
        "sb_vol_ratio": l2.vol_ratio,
        "sb_vol_pass": l2.vol_pass,
        "sb_vol_recent_n_actual": l2.vol_recent_n_actual,
        "sb_vol_total_down_days": l2.vol_total_down_days,
        "sb_range_ratio": l2.range_ratio,
        "sb_range_pass": l2.range_pass,
        "sb_cpr_avg": l2.cpr_avg,
        "sb_cpr_pass": l2.cpr_pass,
        "sb_qqq_weak": weak,
        "sb_qqq_below_ema21_pct": pct,
        "sb_qqq_today_below_ema21_pct": pct,  # the dashboard's regime header reads this one
        "sb_conviction": conviction,
        "sb_status": status,
    }
    return ShortBurstsResult(
        l1=l1, l2=l2, conviction=conviction, qqq_weak=weak, qqq_below_ema21_pct=pct, status=status,
        diagnostics=diagnostics,
    )


def evaluate_short_bursts(ticker: str, df: pd.DataFrame) -> ShortBurstsResult:
    """The Setup's evaluate: L1, then L2, then combine, on the last completed session."""
    l1 = evaluate_stock(ticker, df)
    l2 = evaluate_l2(df, l1.l1_state)
    return combine(l1, l2, df)
