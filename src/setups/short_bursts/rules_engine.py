"""Short Bursts L1 evaluation (docs/Short_Bursts_L1_Spec.md, revised by
docs/Short_Bursts_L1_ChangeNote_R1_2026-12-09.md). Pure logic, no I/O - `df` must already carry
the columns from gates.add_short_bursts_indicators, completed sessions only.

L1 is the gate: PASS if all four hold - weekly D below SB_WEEKLY_D_MAX, ATR% at or above
SB_ATR_PCT_MIN, the close at least SB_BELOW_EMA21_MIN_PCT percent below EMA21, daily K below
SB_DAILY_K_MAX. FAIL otherwise, NOT_EVALUABLE under SB_MIN_WEEKS completed weekly bars. The
daily turn is not an L1 condition any more (L3's). The capitulation tag (ROC5 at or below
SB_ROC_CAPITULATION_PCT) and the stretch tier (A/B) are logged, never gating. L2, L3, the
combine step and the exit layer are not built; there is no status yet (see __init__.serialize).
"""

from dataclasses import dataclass, field

import pandas as pd

from src.setups.short_bursts.gates import (
    SB_ATR_PCT_MIN,
    SB_BELOW_EMA21_MIN_PCT,
    SB_DAILY_K_MAX,
    SB_EMA_SPANS,
    SB_MIN_WEEKS,
    SB_ROC_CAPITULATION_PCT,
    SB_ROC_TOLERANCE_PCT,
    SB_TIER_A_BELOW_EMA21_PCT,
    SB_WEEKLY_D_MAX,
)

L1_PASS = "PASS"
L1_FAIL = "FAIL"
L1_NOT_EVALUABLE = "NOT_EVALUABLE"

TIER_A = "A"
TIER_B = "B"

# The gates, named as they appear in `fail_reasons`, in the order they are listed.
FAIL_WEEKLY = "weekly"
FAIL_ATR = "atr"
FAIL_STRETCH = "stretch"
FAIL_DAILY = "daily"

FLAG_CAPITULATION = "CAPITULATION"
FLAG_NOT_EVALUABLE = "NOT_EVALUABLE"


@dataclass
class EvalResult:
    ticker: str
    l1_state: str = L1_NOT_EVALUABLE
    evaluated_session: str | None = None  # ISO date of the last completed session
    capitulation: bool = False
    flags: list = field(default_factory=list)
    # Every logged field, each rule's pieces separately; JSON-safe.
    diagnostics: dict = field(default_factory=dict)

    @property
    def roc_warning(self) -> bool:
        """V1's name for the same value (the ROC <= -15% condition), kept as an alias."""
        return self.capitulation


def _finite(value) -> bool:
    return value is not None and pd.notna(value)


def _py(value):
    """JSON-safe scalar: numpy bool/int/float -> Python natives, NaN/None -> None."""
    if value is None:
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and pd.isna(value):
        return None
    return value


def _weekly_gate(wk_d) -> bool:
    """Rule 1: weekly D below SB_WEEKLY_D_MAX on the last completed week. A missing D fails."""
    return bool(_finite(wk_d) and wk_d < SB_WEEKLY_D_MAX)


def _atr_gate(atr_pct) -> bool:
    """Rule 2: ATR% at or above SB_ATR_PCT_MIN. A missing reading fails."""
    return bool(_finite(atr_pct) and atr_pct >= SB_ATR_PCT_MIN)


def _stretch_gate(below_ema21_pct) -> bool:
    """Rule 3: the close at least SB_BELOW_EMA21_MIN_PCT percent below EMA21 (positive =
    below). A missing reading fails."""
    return bool(_finite(below_ema21_pct) and below_ema21_pct >= SB_BELOW_EMA21_MIN_PCT)


def _daily_gate(k) -> bool:
    """Rule 4: daily K below SB_DAILY_K_MAX, rising or falling. A missing K fails."""
    return bool(_finite(k) and k < SB_DAILY_K_MAX)


def _capitulation(roc_pct) -> bool:
    """ROC5 at or below SB_ROC_CAPITULATION_PCT percent (with a float tolerance so exactly
    that move tags). A positive tag, never a veto."""
    return bool(_finite(roc_pct) and roc_pct <= SB_ROC_CAPITULATION_PCT + SB_ROC_TOLERANCE_PCT)


def _stretch_tier(below_ema21_pct, capitulation: bool) -> str | None:
    """A when the close is at least SB_TIER_A_BELOW_EMA21_PCT below EMA21 or the name is in
    capitulation, otherwise B. Logged for every evaluable row but only meaningful on PASS
    rows; None when there is neither a distance nor a capitulation to go on."""
    if capitulation or (_finite(below_ema21_pct) and below_ema21_pct >= SB_TIER_A_BELOW_EMA21_PCT):
        return TIER_A
    return TIER_B if _finite(below_ema21_pct) else None


def _logged_fields(latest) -> dict:
    return {
        "close": _py(latest.get("close")),
        "sb_weekly_k": _py(latest.get("sb_wk_k")),
        "sb_weekly_d": _py(latest.get("sb_wk_d")),
        "sb_daily_k": _py(latest.get("sb_k")),
        "sb_daily_k_prev": _py(latest.get("sb_k_prev")),
        "sb_roc_pct": _py(latest.get("sb_roc_pct")),
        **{f"sb_dist_ema{span}_pct": _py(latest.get(f"sb_dist_ema{span}_pct")) for span in SB_EMA_SPANS},
        "sb_atr_pct": _py(latest.get("sb_atr_pct")),
        "below_ema21_pct": _py(latest.get("sb_below_ema21_pct")),
        "sb_weekly_bars": _py(latest.get("sb_wk_bars")),
        "sb_last_week": _py(latest.get("sb_wk_last")),
        "sb_partial_dropped": _py(latest.get("sb_partial_dropped")),
    }


def evaluate_stock(ticker: str, df: pd.DataFrame) -> EvalResult:
    """Evaluate one ticker's last completed session. An empty frame (no completed session)
    is NOT_EVALUABLE with no session date."""
    if df.empty:
        return EvalResult(ticker=ticker, flags=[FLAG_NOT_EVALUABLE])

    latest = df.iloc[-1]
    evaluated_session = (
        latest["date"].strftime("%Y-%m-%d") if hasattr(latest["date"], "strftime") else str(latest["date"])
    )
    diagnostics = {
        **_logged_fields(latest),
        "sb_weekly_gate": None, "sb_atr_gate": None, "sb_stretch_gate": None, "sb_daily_gate": None,
        "capitulation": False, "stretch_tier": None, "fail_reasons": None,
    }

    weeks = latest.get("sb_wk_bars")
    if not _finite(weeks) or weeks < SB_MIN_WEEKS:
        return EvalResult(
            ticker=ticker, l1_state=L1_NOT_EVALUABLE, evaluated_session=evaluated_session,
            flags=[FLAG_NOT_EVALUABLE], diagnostics=diagnostics,
        )

    gates = {
        FAIL_WEEKLY: _weekly_gate(latest.get("sb_wk_d")),
        FAIL_ATR: _atr_gate(latest.get("sb_atr_pct")),
        FAIL_STRETCH: _stretch_gate(latest.get("sb_below_ema21_pct")),
        FAIL_DAILY: _daily_gate(latest.get("sb_k")),
    }
    capitulation = _capitulation(latest.get("sb_roc_pct"))
    fail_reasons = [name for name, passed in gates.items() if not passed]
    diagnostics.update(
        sb_weekly_gate=gates[FAIL_WEEKLY], sb_atr_gate=gates[FAIL_ATR],
        sb_stretch_gate=gates[FAIL_STRETCH], sb_daily_gate=gates[FAIL_DAILY],
        capitulation=capitulation,
        stretch_tier=_stretch_tier(latest.get("sb_below_ema21_pct"), capitulation),
        fail_reasons=fail_reasons,
    )

    return EvalResult(
        ticker=ticker,
        l1_state=L1_FAIL if fail_reasons else L1_PASS,
        evaluated_session=evaluated_session,
        capitulation=capitulation,
        flags=[FLAG_CAPITULATION] if capitulation else [],
        diagnostics=diagnostics,
    )
