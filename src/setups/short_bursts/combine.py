"""Short Bursts combine: turns tonight's L2 result and L1's stretch tier into one status per ticker -
Primed, Developing or Monitored - and reads the QQQ regime as an independent, informational label.
Composes the setup's whole result (`evaluate_short_bursts`, the Setup's evaluate). Pure logic, no I/O,
no state. QQQ never affects which bucket a row lands in. (L1L2 R4, 2026-12-20: EMA confluence promotes a
tier-B name to Primed; there is no conviction level.)
"""

from dataclasses import dataclass, field

import pandas as pd

from src.setups.short_bursts.gates import SB_L2_EXHAUST_MODE, SB_QQQ_BELOW_EMA21_MIN_PCT
from src.setups.short_bursts.l2 import L2_PASS, L2Result, evaluate_l2
from src.setups.short_bursts.rules_engine import TIER_A, EvalResult, _finite, evaluate_stock

QQQ_WEAK = "weak"
QQQ_NEUTRAL = "neutral"
QQQ_NA = "n/a"

STATUS_PRIMED = "PRIMED"
STATUS_DEVELOPING = "DEVELOPING"
STATUS_MONITORED = "MONITORED"

REGIME_COLUMN = "sb_qqq_below_ema21_pct"


def qqq_display_for(qqq_weak: bool | None) -> str:
    """The QQQ label as of today: weak, neutral, or n/a when the regime is unknown (None)."""
    if qqq_weak is None:
        return QQQ_NA
    return QQQ_WEAK if qqq_weak else QQQ_NEUTRAL


def status_for(l2_result: str, stretch_tier: str | None, ema_confluence: bool = False) -> str:
    """An L2 PASS is Primed on stretch tier A and Developing on tier B, except that EMA confluence (the
    close near a daily and a weekly major EMA) takes a tier-B pass to Primed too; everything else -
    including an L1 that did not pass and NOT_EVALUABLE - is Monitored."""
    if l2_result != L2_PASS:
        return STATUS_MONITORED
    return STATUS_PRIMED if stretch_tier == TIER_A or ema_confluence else STATUS_DEVELOPING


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
    qqq_display: str = QQQ_NA
    qqq_weak: bool | None = None
    qqq_below_ema21_pct: float | None = None
    status: str = STATUS_MONITORED
    diagnostics: dict = field(default_factory=dict)


def combine(l1: EvalResult, l2: L2Result, df: pd.DataFrame) -> ShortBurstsResult:
    pct = _regime_today(df)
    weak = None if pct is None else pct >= SB_QQQ_BELOW_EMA21_MIN_PCT
    qqq_display = qqq_display_for(weak)  # as of today; informational, never moves a row between buckets
    confluence = bool(l1.diagnostics.get("ema_confluence"))
    status = status_for(l2.result, l1.diagnostics.get("stretch_tier"), confluence)
    promoted = status != status_for(l2.result, l1.diagnostics.get("stretch_tier"))  # only confluence moved the row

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
        "macd_hist_pass": l2.macd_hist_pass,
        "sb_qqq_weak": weak,
        "sb_qqq_below_ema21_pct": pct,
        "sb_qqq_today_below_ema21_pct": pct,  # the dashboard's regime header reads this one
        "sb_qqq_display": qqq_display,
        "ema_confluence_promoted": promoted,
        "sb_status": status,
    }
    return ShortBurstsResult(
        l1=l1, l2=l2, qqq_display=qqq_display, qqq_weak=weak, qqq_below_ema21_pct=pct, status=status,
        diagnostics=diagnostics,
    )


def evaluate_short_bursts(ticker: str, df: pd.DataFrame) -> ShortBurstsResult:
    """The Setup's evaluate: L1, then L2, then combine, on the last completed session."""
    l1 = evaluate_stock(ticker, df)
    l2 = evaluate_l2(df, l1.l1_state)
    return combine(l1, l2, df)
