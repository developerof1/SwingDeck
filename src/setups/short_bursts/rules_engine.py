"""Short Bursts L1 evaluation (docs/Short_Bursts_L1_Spec.md, revised by
docs/Short_Bursts_L1_ChangeNote_R1_2026-12-09.md and ..._R2_2026-12-14.md). Pure logic, no I/O -
`df` must already carry the columns from gates.add_short_bursts_indicators, completed sessions only.

(R3, docs/Short_Bursts_L1L2_ChangeNote_R3_2026-12-16.md: the stretch gate passes on Path A - the larger of tonight's
and the 10-session peak below-EMA21 percent, "Max Stretch Carry" - or Path B, the close within +/-3% of a
weekly or daily EMA50/EMA200.)

(L1L2 R4, docs/Short_Bursts_L1L2_ChangeNote_R4_2026-12-20.md: a "rise" is any strict rise in K, with deceleration
unchanged; a sixth gate vetoes a weekly MACD histogram that is negative and growing more negative; and
`ema_confluence` is logged when the close is near a daily AND a weekly EMA - combine.py promotes on it.)

L1 is the gate: PASS if all six hold - weekly D below SB_WEEKLY_D_MAX, ATR% at or above
SB_ATR_PCT_MIN, the stretch (Path A or B), daily K below SB_DAILY_K_MAX, the stochastic turning
today (turn_fields, per SB_L1_TURN_TIMEFRAMES), and no weekly MACD veto. FAIL
otherwise, NOT_EVALUABLE under SB_MIN_WEEKS completed weekly bars. Every value comes from the
completed bars of the evaluated session; nothing from an earlier run is read. The capitulation tag
(ROC5 at or below SB_ROC_CAPITULATION_PCT) and the stretch tier (A/B) are logged, never gating.
"""

from dataclasses import dataclass, field

import pandas as pd

from src.setups.short_bursts.gates import (
    SB_ATR_PCT_MIN,
    SB_BELOW_EMA21_MIN_PCT,
    SB_DAILY_K_MAX,
    SB_EMA_SPANS,
    SB_L1_EMA_PROXIMITY_PCT,
    SB_EMA_CONFLUENCE_DAILY,
    SB_EMA_CONFLUENCE_WEEKLY,
    SB_L1_TURN_DECEL_MIN_PRIOR_PTS,
    SB_L1_TURN_DECEL_RATIO,
    SB_L1_TURN_DECIMALS,
    SB_L1_TURN_TIMEFRAMES,
    SB_L1_WEEKLY_MACD_VETO,
    SB_MIN_WEEKS,
    SB_PRICE_TOLERANCE,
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
FAIL_TURN = "turn"
FAIL_WEEKLY_MACD = "weekly_macd"

TURN_RISE = "rise"
TURN_DECEL = "decel"
TURN_NONE = "none"

SOURCE_BOTH = "both"
SOURCE_DAILY = "daily"
SOURCE_WEEKLY = "weekly"
SOURCE_NONE = "none"

# Every logged field of the turn; all null on a NOT_EVALUABLE row.
TURN_FIELDS = (
    "sb_daily_k_prev2", "sb_daily_dk_now", "sb_daily_dk_prev", "sb_daily_turn_type",
    "sb_weekly_k_1", "sb_weekly_k_2", "sb_weekly_k_3", "sb_weekly_dk_now", "sb_weekly_dk_prev",
    "sb_weekly_turn_type", "sb_weekly_week_end_date", "sb_turn_ok", "sb_turn_source",
)

# The EMAs Path B checks, as named in `ema_proximity_emas`.
PROXIMITY_EMAS = ("weekly_ema50", "weekly_ema200", "daily_ema50", "daily_ema200")
PATH_A, PATH_B, PATH_AB = "A", "B", "A+B"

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


def _rounded(value, decimals: int):
    """JSON-safe and rounded for the log; None when missing."""
    value = _py(value)
    return None if value is None else round(value, decimals)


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


def effective_below_ema21_pct(today, peak) -> float | None:
    """Max Stretch Carry (R3 rule 1): the larger of tonight's below-EMA21 percent and the peak over the
    carry window. Whichever of the two is missing is ignored; None when both are."""
    values = [float(v) for v in (today, peak) if _finite(v)]
    return max(values) if values else None


def proximity_emas(distances: dict) -> list[str]:
    """Path B (R3 rule 2): the major EMAs the close sits within SB_L1_EMA_PROXIMITY_PCT percent of, either
    side and inclusive. `distances` maps each PROXIMITY_EMAS name to its percent distance (None when the
    EMA could not be computed, which then never counts)."""
    return [
        name for name in PROXIMITY_EMAS
        if _finite(distances.get(name)) and abs(distances[name]) <= SB_L1_EMA_PROXIMITY_PCT + SB_PRICE_TOLERANCE
    ]


def _daily_gate(k) -> bool:
    """Rule 4: daily K below SB_DAILY_K_MAX, rising or falling. A missing K fails."""
    return bool(_finite(k) and k < SB_DAILY_K_MAX)


def _k_change(later, earlier) -> float | None:
    """The change in K between two bars, rounded for the boundary comparisons (so a flat K that differs by
    float noise reads as 0); None if either is missing."""
    if not (_finite(later) and _finite(earlier)):
        return None
    return round(float(later - earlier), SB_L1_TURN_DECIMALS)


def turn_type(dk_now: float, dk_prev: float) -> str:
    """One timeframe's turn from its last two K changes. "rise": K went up at all on the last bar (strictly
    greater - flat is not a rise; takes precedence). "decel": K had been falling and the last change is at
    least SB_L1_TURN_DECEL_RATIO smaller than that decline, flat included. Otherwise "none"."""
    if dk_now > 0:
        return TURN_RISE
    slowest_fall = round(dk_prev * (1 - SB_L1_TURN_DECEL_RATIO), SB_L1_TURN_DECIMALS)
    if dk_prev <= -SB_L1_TURN_DECEL_MIN_PRIOR_PTS and dk_now >= slowest_fall:
        return TURN_DECEL
    return TURN_NONE


def turn_fields(k, k_prev, k_prev2, wk_k1, wk_k2, wk_k3) -> dict:
    """Rule 5 from the last three daily K values (newest first) and those of the last three completed
    weeks (W1 the latest): the logged turn fields, sb_turn_ok among them. If any of the six is
    missing, neither timeframe gets a turn type and sb_turn_ok is False."""
    daily_now, daily_prev = _k_change(k, k_prev), _k_change(k_prev, k_prev2)
    weekly_now, weekly_prev = _k_change(wk_k1, wk_k2), _k_change(wk_k2, wk_k3)
    daily = weekly = None
    if None not in (daily_now, daily_prev, weekly_now, weekly_prev):
        daily, weekly = turn_type(daily_now, daily_prev), turn_type(weekly_now, weekly_prev)
    daily_turns = daily not in (None, TURN_NONE)
    weekly_turns = weekly not in (None, TURN_NONE)
    if daily_turns and weekly_turns:
        source = SOURCE_BOTH
    elif daily_turns:
        source = SOURCE_DAILY
    elif weekly_turns:
        source = SOURCE_WEEKLY
    else:
        source = SOURCE_NONE
    ok = (daily_turns or weekly_turns) if SB_L1_TURN_TIMEFRAMES == "either" else (daily_turns and weekly_turns)
    return {
        "sb_daily_k_prev2": _py(k_prev2), "sb_daily_dk_now": daily_now, "sb_daily_dk_prev": daily_prev,
        "sb_daily_turn_type": daily,
        "sb_weekly_k_1": _py(wk_k1), "sb_weekly_k_2": _py(wk_k2), "sb_weekly_k_3": _py(wk_k3),
        "sb_weekly_dk_now": weekly_now, "sb_weekly_dk_prev": weekly_prev, "sb_weekly_turn_type": weekly,
        "sb_turn_ok": ok, "sb_turn_source": source,
    }


def weekly_macd_veto(h_w1, h_w2) -> bool:
    """Rule 6 (L1L2 R4): the weekly MACD histogram is negative and became more negative this week -
    H[W1] < H[W2] and H[W1] < 0, on completed weeks. False (no veto) when either bar is not computable
    or the veto is switched off by SB_L1_WEEKLY_MACD_VETO."""
    if not SB_L1_WEEKLY_MACD_VETO or not (_finite(h_w1) and _finite(h_w2)):
        return False
    return bool(h_w1 < h_w2 and h_w1 < 0)


def ema_confluence(emas) -> bool:
    """L1L2 R4 rule 3: the close is near at least one daily AND at least one weekly EMA (`emas` is the
    ema_proximity_emas list). An empty or missing list is False."""
    names = set(emas or ())
    return bool(names & set(SB_EMA_CONFLUENCE_DAILY)) and bool(names & set(SB_EMA_CONFLUENCE_WEEKLY))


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
        "peak_below_ema21_pct": _rounded(latest.get("sb_peak_below_ema21_pct"), 2),
        "weekly_ema50_dist_pct": _rounded(latest.get("sb_wk_ema50_dist_pct"), 2),
        "weekly_ema200_dist_pct": _rounded(latest.get("sb_wk_ema200_dist_pct"), 2),
        "daily_ema50_dist_pct": _rounded(latest.get("sb_dist_ema50_pct"), 2),
        "daily_ema200_dist_pct": _rounded(latest.get("sb_dist_ema200_pct"), 2),
        "macd_hist_w1": _rounded(latest.get("sb_macd_h1"), 4),
        "macd_hist_w2": _rounded(latest.get("sb_macd_h2"), 4),
        "macd_hist_w3": _rounded(latest.get("sb_macd_h3"), 4),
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
        "sb_weekly_macd_gate": None, "weekly_macd_veto": None, "ema_confluence": None,
        "capitulation": False, "stretch_tier": None, "fail_reasons": None,
        "effective_below_ema21_pct": None, "stretch_carried": None, "ema_proximity_pass": None,
        "ema_proximity_emas": None, "l1_path": None,
        **dict.fromkeys(TURN_FIELDS),
    }

    weeks = latest.get("sb_wk_bars")
    if not _finite(weeks) or weeks < SB_MIN_WEEKS:
        return EvalResult(
            ticker=ticker, l1_state=L1_NOT_EVALUABLE, evaluated_session=evaluated_session,
            flags=[FLAG_NOT_EVALUABLE], diagnostics=diagnostics,
        )

    turn = turn_fields(
        latest.get("sb_k"), latest.get("sb_k_prev"), latest.get("sb_k_prev2"),
        latest.get("sb_wk_k"), latest.get("sb_wk_k2"), latest.get("sb_wk_k3"),
    )
    diagnostics.update(turn, sb_weekly_week_end_date=_py(latest.get("sb_wk_end")))
    below_today = latest.get("sb_below_ema21_pct")
    effective = effective_below_ema21_pct(below_today, latest.get("sb_peak_below_ema21_pct"))
    path_a = _stretch_gate(effective)
    near = proximity_emas({  # the unrounded readings; the logged copies are rounded for display
        "weekly_ema50": latest.get("sb_wk_ema50_dist_pct"), "weekly_ema200": latest.get("sb_wk_ema200_dist_pct"),
        "daily_ema50": latest.get("sb_dist_ema50_pct"), "daily_ema200": latest.get("sb_dist_ema200_pct"),
    })
    path_b = bool(near)
    veto = weekly_macd_veto(latest.get("sb_macd_h1"), latest.get("sb_macd_h2"))
    gates = {
        FAIL_WEEKLY: _weekly_gate(latest.get("sb_wk_d")),
        FAIL_ATR: _atr_gate(latest.get("sb_atr_pct")),
        FAIL_STRETCH: path_a or path_b,
        FAIL_DAILY: _daily_gate(latest.get("sb_k")),
        FAIL_TURN: turn["sb_turn_ok"],
        FAIL_WEEKLY_MACD: not veto,
    }
    capitulation = _capitulation(latest.get("sb_roc_pct"))
    fail_reasons = [name for name, passed in gates.items() if not passed]
    tier = _stretch_tier(effective, capitulation)
    if path_b and not path_a:
        tier = TIER_A if capitulation else TIER_B  # no deep EMA21 stretch behind it: B unless in capitulation
    diagnostics.update(
        effective_below_ema21_pct=_rounded(effective, 2),
        stretch_carried=bool(path_a and not _stretch_gate(below_today)),
        ema_proximity_pass=path_b, ema_proximity_emas=near,
        l1_path={(True, True): PATH_AB, (True, False): PATH_A, (False, True): PATH_B}.get((path_a, path_b)),
        sb_weekly_gate=gates[FAIL_WEEKLY], sb_atr_gate=gates[FAIL_ATR],
        sb_stretch_gate=gates[FAIL_STRETCH], sb_daily_gate=gates[FAIL_DAILY],
        sb_weekly_macd_gate=gates[FAIL_WEEKLY_MACD], weekly_macd_veto=veto, ema_confluence=ema_confluence(near),
        capitulation=capitulation,
        stretch_tier=tier,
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
