"""Momentum Continuation evaluation (docs/Momentum Continuation - V2 Logic Improvement
Specs.md, Part A §4-7). Pure logic, no I/O - `df` must already carry the columns from
gates.add_continuation_indicators, sorted ascending by date, and must be the *full*
fetched history (L1/L3 read weekly and monthly series derived from the whole thing, not a
tail window - unlike the archived V1 engine, there's no cached-snapshot re-evaluation path
here that would need a minimal-window guarantee).

The chain: L1 (trend gate), L2 ("confirmed pullback", evaluated for every ticker with
enough history, independent of L1) and L3 (turn strength, only where L1 passes) feed one
status step. Qualified and Developing both need L1 pass, L2 CONFIRMED, the weekly RSI
regime and the monthly confirmation; a TURNED weekly anchor makes it Qualified, a TURNING
one Developing. Everything else is Monitored.

History: Round 1 (2026-11-18) added L1-R1/R2; Round 2 moved L1-R1 to the monthly D line
(2026-11-23), then built the new L2 (2026-11-24, logged only at first) and the new L3
(2026-11-30, docs/Momentum_Continuation_V2_ChangeNote_Round2_L3_2026-11-30.md), which made
both live and retired the earlier daily signal, weekly point score and live-trigger rule.
Their log columns are still written, as null. The first Round 2 tuning (2026-11-30,
docs/Momentum_Continuation_V2_ChangeNote_Round2_Tune_2026-11-30.md) added the L1-R5
sideways cut, the TURNED exit by giveback and the margin on the L3-R3 RSI floor.
"""

from dataclasses import dataclass, field

import pandas as pd

from src.setups.momentum_continuation.gates import (
    L1_MIN_WEEKS,
    L1_R1_OVERBOUGHT,
    L1_SIDE_CROSSES,
    L2_CONFIRM_SESSIONS,
    L2_MIN_SESSIONS,
    L3_GIVEBACK,
    L3_K_CEIL,
    L3_MACD_FLOOR_PCT,
    L3_MIN_WEEKS,
    L3_RSI_FLOOR_OTHER,
    L3_RSI_FLOOR_UP,
    L3_VALID_SESSIONS,
    L3_W_MONTHLY,
    L3_W_RSI,
    L3_W_STRONG,
    L3_W_TURNED,
    L3_W_TURNING,
    MACD_STEADY_WEEKS,
)

STATUS_QUALIFIED = "QUALIFIED"
STATUS_DEVELOPING = "DEVELOPING"
STATUS_MONITORED = "MONITORED"

L1_PASS = "PASS"
L1_FAIL = "FAIL"
L1_NOT_EVALUABLE = "NOT_EVALUABLE"

L2_NOT_EVALUABLE = "NOT_EVALUABLE"
L2_CONFIRMED = "CONFIRMED"
L2_CANCELLED = "CANCELLED"
L2_PULLBACK_NO_SUPPORT = "PULLBACK_NO_SUPPORT"
L2_NO_PULLBACK = "NO_PULLBACK"
L2_LOG_COLUMNS = (
    "l2_state", "l2_confirmed", "l2_age", "pb_ref_high", "pb_dip", "pb_active", "pb_depth_atr",
    "sup_n_valid_zones", "sup_at_support", "sup_zone_bottom", "sup_zone_top", "sup_zone_touches",
    "sup_cancel_level", "sup_broken",
)

L3_TURNED = "TURNED"
L3_TURNING = "TURNING"
L3_NONE = "NONE"
L3_LOG_COLUMNS = (
    "l3_eval", "l3_tier", "l3_tier_age", "l3_banked", "l3_provisional", "l3_turn_level", "l3_exit_level",
    "l3_gap_level", "l3_strong", "l3_kvalley_now", "l3_kvalley_prev", "wk_macd", "wk_macd_pct", "l3_rsi_floor",
    "l3_rsi_pb_min", "l3_rsi_held",
    "l3_rsivalley_now", "l3_rsivalley_prev", "l3_rsi_hl", "l3_rsi_regime", "mo_K_prev", "mo_D_prev",
    "mo_computable", "l3_mo_ok", "l3_score", "d_K", "d_D", "d_K_prev", "d_D_prev", "d_cross_up",
)

# Log columns of retired logic: never dropped, written null on every new row. (The retired
# row-level keys are listed beside serialize(), in this package's __init__.py.)
RETIRED_LOG_COLUMNS = ("l2_knife_guard", "stoch_pt_now", "rsi_pt_now", "score_now", "no_live_trigger")


@dataclass
class EvalResult:
    ticker: str
    status: str
    evaluated_session: str | None = None  # ISO date of the evaluation bar
    l1_state: str = L1_NOT_EVALUABLE
    label: str | None = None  # always None since the Round 2 L3 part
    # Weekly readings {"k_now", "k_prev", "rsi_now", "rsi_prev"}, L1-pass rows only.
    weekly: dict = field(default_factory=dict)
    macd_turning: bool | None = None
    flags: list = field(default_factory=list)
    # The daily log's columns, including every L2 and L3 output.
    diagnostics: dict = field(default_factory=dict)


def _finite(value) -> bool:
    return value is not None and pd.notna(value)


def _py(value):
    """JSON-safe scalar for the diagnostics/log columns: numpy bool/int/float -> Python
    natives (json.dump rejects np.bool_/np.int64), NaN/None -> None."""
    if value is None:
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and pd.isna(value):
        return None
    return value


def _l1_eval(latest) -> tuple[str, dict]:
    """(L1 state, the separately-logged pieces: l1_slope_pass, l1_r2_pass, l1_mroll,
    l1_mroll_k, l1_below21_2w, l1_r1_cut, l1_cross13, l1_r5_cut).

    L1 = PASS if (slope_pass or r2_pass) and not r1_cut and not sideways, else FAIL:
      slope_pass (original test, zero tolerance): EMA50 higher than L1_LOOKBACK_WEEKS ago.
      r2_pass (L1-R2): weekly close above both EMA50 and EMA21, EMA21 rising over
        L1_R2_RISE_WEEKS.
      r1_cut (L1-R1 breakdown): monthly stoch rolled over from overbought (mK < mD and the
        highest mD of the last L1_R1_MONTHS months >= L1_R1_OVERBOUGHT - Round 2, was max
        mK) AND the weekly close below EMA21 for L1_R1_BELOW_WEEKS straight completed
        weeks. Releases on its own as soon as either half stops being true. A missing
        monthly stoch (short history) means no cut, never an error.
      l1_mroll_k: what l1_mroll would have been under the Round 1 K-based test. Logged for
        comparison only - never feeds r1_cut or the L1 result.
      sideways (L1-R5): the weekly close crossed EMA50 L1_SIDE_CROSSES or more times in the
        last L1_SIDE_WEEKS completed weeks (l1_cross13). l1_r5_cut is true only when that
        takes away a pass one of the two routes had given."""
    pieces = {
        "l1_slope_pass": False, "l1_r2_pass": False, "l1_mroll": False, "l1_mroll_k": False,
        "l1_below21_2w": bool(latest.get("l1_below21_2w") or False), "l1_r1_cut": False,
        "l1_cross13": None, "l1_r5_cut": False,
    }
    completed_weeks = latest.get("l1_completed_weeks")
    if completed_weeks is None or completed_weeks < L1_MIN_WEEKS:
        return L1_NOT_EVALUABLE, pieces
    ema50, ema50_4w_ago = latest.get("l1_ema50"), latest.get("l1_ema50_4w_ago")
    if not (_finite(ema50) and _finite(ema50_4w_ago)):
        return L1_NOT_EVALUABLE, pieces

    pieces["l1_slope_pass"] = bool(ema50 > ema50_4w_ago)

    wclose, ema21, ema21_prior = latest.get("l1_wclose"), latest.get("wk_ema21"), latest.get("wk_ema21_prior")
    if all(_finite(v) for v in (wclose, ema21, ema21_prior)):
        pieces["l1_r2_pass"] = bool(wclose > ema50 and wclose > ema21 and ema21 > ema21_prior)

    mo_k, mo_d = latest.get("mo_K"), latest.get("mo_D")
    mo_dmax, mo_kmax = latest.get("mo_Dmax4"), latest.get("mo_Kmax4")
    if all(_finite(v) for v in (mo_k, mo_d, mo_dmax)):
        pieces["l1_mroll"] = bool(mo_k < mo_d and mo_dmax >= L1_R1_OVERBOUGHT)
    if all(_finite(v) for v in (mo_k, mo_d, mo_kmax)):
        pieces["l1_mroll_k"] = bool(mo_k < mo_d and mo_kmax >= L1_R1_OVERBOUGHT)
    pieces["l1_r1_cut"] = pieces["l1_mroll"] and pieces["l1_below21_2w"]

    route_pass = pieces["l1_slope_pass"] or pieces["l1_r2_pass"]
    cross13 = latest.get("l1_cross13")
    if _finite(cross13):
        pieces["l1_cross13"] = int(cross13)
        pieces["l1_r5_cut"] = bool(route_pass and cross13 >= L1_SIDE_CROSSES)

    passed = route_pass and not pieces["l1_r1_cut"] and not pieces["l1_r5_cut"]
    return (L1_PASS if passed else L1_FAIL), pieces


def _l2_eval(df: pd.DataFrame) -> dict:
    """L2-R3 and the L2 state, returned as its log columns. A touch (an at-support day in
    the last L2_CONFIRM_SESSIONS sessions) counts unless a later close fell below the
    cancel level fixed on it. The sup_zone_*/sup_cancel_level columns describe the latest
    counting touch. State, first match wins: NOT_EVALUABLE, CONFIRMED, CANCELLED (nothing
    counts and a touch in the window broke), PULLBACK_NO_SUPPORT, NO_PULLBACK."""
    columns = dict.fromkeys(L2_LOG_COLUMNS)
    if len(df) < L2_MIN_SESSIONS:
        columns["l2_state"] = L2_NOT_EVALUABLE
        return columns

    window = df.tail(L2_CONFIRM_SESSIONS)
    closes = window["close"].tolist()
    counting, age, any_broken = None, None, False
    for pos, touched in enumerate(window["l2_at_support"].tolist()):  # oldest -> newest
        if not touched:
            continue
        level = window["l2_touch_cancel"].iloc[pos]
        if any(close < level for close in closes[pos + 1 :]):
            any_broken = True
        else:
            counting, age = window.iloc[pos], len(closes) - 1 - pos

    latest = df.iloc[-1]
    confirmed = counting is not None
    broken = not confirmed and any_broken
    pb_active = bool(latest["l2_pb_active"])
    if confirmed:
        state = L2_CONFIRMED
    elif broken:
        state = L2_CANCELLED
    elif pb_active:
        state = L2_PULLBACK_NO_SUPPORT
    else:
        state = L2_NO_PULLBACK

    ref_high, atr_now = latest["l2_ref_high"], latest["atr_14"]
    depth = (ref_high - latest["close"]) / atr_now if _finite(atr_now) and atr_now > 0 else None
    columns.update(
        l2_state=state, l2_confirmed=confirmed, l2_age=age,
        pb_ref_high=_py(ref_high), pb_dip=bool(latest["l2_dip"]), pb_active=pb_active,
        pb_depth_atr=_py(depth), sup_n_valid_zones=int(latest["l2_n_valid_zones"]),
        sup_at_support=bool(latest["l2_at_support"]), sup_broken=broken,
    )
    if confirmed:
        columns.update(
            sup_zone_bottom=_py(counting["l2_touch_bottom"]), sup_zone_top=_py(counting["l2_touch_top"]),
            sup_zone_touches=int(counting["l2_touch_count"]),
            sup_cancel_level=_py(counting["l2_touch_cancel"]),
        )
    return columns


def _l3_tier_at(k: float, k_prev: float, d: float, d_prev: float) -> str:
    """L3-R1 on one session's weekly readings. TURNED: %K up from at or below L3_K_CEIL.
    TURNING: %K not up, but K−D rising (K gaining on D) against the previous bar. A missing
    reading compares False, so it can never produce a tier."""
    low_enough = k_prev <= L3_K_CEIL
    if k > k_prev and low_enough:
        return L3_TURNED
    if (k - d) > (k_prev - d_prev) and k <= k_prev and low_enough:
        return L3_TURNING
    return L3_NONE


def _l3_anchor(sessions: list[dict]) -> dict:
    """L3-R1: today's anchor from the recent sessions, oldest -> newest with today last, each
    {"k", "k_prev", "d", "d_prev", "week_end"} as the weekly series stood at that close.

    A session can supply the anchor if it is today or ended its week (a banked turn), and
    it holds as long as today's %K is at or below L3_K_CEIL and has not fallen below that
    session's exit level (TURNED: %K may give back L3_GIVEBACK of the turn leg), or today's
    K-D gap is not below the gap stored on that session (TURNING). Nothing latches: a turn
    that dropped out counts again if today's %K is back at its level inside the window.
    TURNED beats TURNING; within a tier the youngest wins. Returns {"tier", "age",
    "banked", "turn_level", "exit_level", "gap_level", "position"}, position being the
    chosen session's index in `sessions`; exit_level is None for TURNING, and all but tier
    are None when there is no anchor."""
    window = sessions[-L3_VALID_SESSIONS:]
    k_now, d_now = window[-1]["k"], window[-1]["d"]
    valid: dict[str, dict] = {}
    for age, session in enumerate(reversed(window)):
        if age > 0 and not session["week_end"]:
            continue
        tier = _l3_tier_at(session["k"], session["k_prev"], session["d"], session["d_prev"])
        if tier == L3_NONE or tier in valid or not k_now <= L3_K_CEIL:
            continue
        turn_level = session["k_prev"]
        gap_level = session["k_prev"] - session["d_prev"]
        exit_level = None
        if tier == L3_TURNED:
            # Fixed on the firing session, like the turn and gap levels.
            exit_level = session["k"] - L3_GIVEBACK * (session["k"] - turn_level)
            holds = k_now >= exit_level
        else:
            holds = (k_now - d_now) >= gap_level
        if holds:
            valid[tier] = {
                "tier": tier, "age": age, "banked": bool(session["week_end"]),
                "turn_level": turn_level, "exit_level": exit_level, "gap_level": gap_level,
                "position": len(sessions) - 1 - age,
            }
    none = {
        "tier": L3_NONE, "age": None, "banked": None, "turn_level": None, "exit_level": None,
        "gap_level": None, "position": None,
    }
    return valid.get(L3_TURNED) or valid.get(L3_TURNING) or none


def _l3_strong(tier: str, valley_now, valley_prev) -> bool:
    """L3-R2 StrongTurned: a TURNED anchor whose latest %K valley is higher than the one
    before. A missing valley fails closed."""
    return bool(tier == L3_TURNED and _finite(valley_now) and _finite(valley_prev) and valley_now > valley_prev)


def _l3_rsi_regime(macd_line, wk_close, rsi_pb_min, valley_now, valley_prev) -> dict:
    """L3-R3, as its log columns: weekly RSI held at or above its floor through the
    pullback AND its latest valley is higher than the one before. The floor is the lower
    one only while the weekly MACD line is more than L3_MACD_FLOOR_PCT percent of
    wk_close, the in-progress weekly bar's close."""
    # Multiply before dividing, so a line exactly on the margin comes out exactly on it.
    macd_pct = 100 * macd_line / wk_close if _finite(macd_line) and _finite(wk_close) and wk_close > 0 else None
    floor = L3_RSI_FLOOR_UP if macd_pct is not None and macd_pct > L3_MACD_FLOOR_PCT else L3_RSI_FLOOR_OTHER
    held = bool(_finite(rsi_pb_min) and rsi_pb_min >= floor)
    higher_low = bool(_finite(valley_now) and _finite(valley_prev) and valley_now > valley_prev)
    return {
        "wk_macd_pct": _py(macd_pct),
        "l3_rsi_floor": floor, "l3_rsi_held": held, "l3_rsi_hl": higher_low,
        "l3_rsi_regime": held and higher_low,
    }


def _l3_monthly(mo_k, mo_d, mo_k_prev, mo_d_prev) -> tuple[bool, bool]:
    """L3-R4: (computable, ok). Computable as in L1-R1, i.e. the latest completed month has
    both K and D. Ok when K is up on the month before, or the K-D gap is above that month's
    (which needs that month's D too). The level is not tested."""
    if not (_finite(mo_k) and _finite(mo_d)):
        return False, False
    up = _finite(mo_k_prev) and mo_k > mo_k_prev
    narrowing = _finite(mo_k_prev) and _finite(mo_d_prev) and (mo_k - mo_d) > (mo_k_prev - mo_d_prev)
    return True, bool(up or narrowing)


def _l3_score(tier: str, strong: bool, rsi_regime: bool, mo_ok: bool) -> int | None:
    """L3-R5 score, 1..5: the anchor's base plus each bonus. None without an anchor."""
    base = {L3_TURNED: L3_W_TURNED, L3_TURNING: L3_W_TURNING}.get(tier)
    if base is None:
        return None
    return base + L3_W_STRONG * strong + L3_W_RSI * rsi_regime + L3_W_MONTHLY * mo_ok


def _l3_eval(df: pd.DataFrame, evaluable: bool) -> dict:
    """The L3 log columns (L3-R1..R4, the L3-R5 score and L3-R6's daily stoch). When the
    ticker isn't evaluable (L1 not PASS, or under L3_MIN_WEEKS completed weeks) l3_eval is
    False and every other column is None."""
    columns = dict.fromkeys(L3_LOG_COLUMNS)
    columns["l3_eval"] = evaluable
    if not evaluable:
        return columns

    latest = df.iloc[-1]
    window = df.tail(L3_VALID_SESSIONS)
    sessions = [
        {
            "k": row["wk_s_k"], "k_prev": row["wk_s_k_prev"], "d": row["wk_s_d"], "d_prev": row["wk_s_d_prev"],
            "week_end": bool(row["wk_s_week_end"]),
        }
        for row in window.to_dict("records")
    ]
    anchor = _l3_anchor(sessions)
    tier = anchor["tier"]
    # StrongTurned reads the %K valleys as they stood on the anchor's own session.
    kvalley_now = kvalley_prev = None
    if tier == L3_TURNED:
        fired = window.iloc[anchor["position"]]
        kvalley_now, kvalley_prev = fired.get("wk_s_kvalley_now"), fired.get("wk_s_kvalley_prev")
    strong = _l3_strong(tier, kvalley_now, kvalley_prev)

    regime = _l3_rsi_regime(
        latest.get("wk_macd"), latest.get("wk_close"), latest.get("wk_rsi_pb_min"),
        latest.get("wk_rsivalley_now"), latest.get("wk_rsivalley_prev"),
    )
    mo_computable, mo_ok = _l3_monthly(
        latest.get("mo_K"), latest.get("mo_D"), latest.get("mo_K_prev"), latest.get("mo_D_prev")
    )

    daily = [latest.get(name) for name in ("d_K", "d_D", "d_K_prev", "d_D_prev")]
    d_k, d_d, d_k_prev, d_d_prev = daily
    d_cross_up = bool(d_k > d_d and d_k_prev <= d_d_prev) if all(_finite(v) for v in daily) else None

    columns.update(
        l3_tier=tier,
        l3_tier_age=anchor["age"],
        l3_banked=anchor["banked"],
        # A live tick on a day that doesn't end its week: it may be gone by Friday.
        l3_provisional=bool(tier != L3_NONE and not sessions[-1]["week_end"] and anchor["age"] == 0),
        l3_turn_level=_py(anchor["turn_level"]),
        l3_exit_level=_py(anchor["exit_level"]),
        l3_gap_level=_py(anchor["gap_level"]),
        l3_strong=strong,
        l3_kvalley_now=_py(kvalley_now),
        l3_kvalley_prev=_py(kvalley_prev),
        wk_macd=_py(latest.get("wk_macd")),
        **regime,
        l3_rsi_pb_min=_py(latest.get("wk_rsi_pb_min")),
        l3_rsivalley_now=_py(latest.get("wk_rsivalley_now")),
        l3_rsivalley_prev=_py(latest.get("wk_rsivalley_prev")),
        mo_K_prev=_py(latest.get("mo_K_prev")),
        mo_D_prev=_py(latest.get("mo_D_prev")),
        mo_computable=mo_computable,
        l3_mo_ok=mo_ok,
        l3_score=_l3_score(tier, strong, regime["l3_rsi_regime"], mo_ok),
        d_K=_py(d_k), d_D=_py(d_d), d_K_prev=_py(d_k_prev), d_D_prev=_py(d_d_prev),
        d_cross_up=d_cross_up,
    )
    return columns


def _status(l1_state: str, l3_eval: bool, l2_state: str, tier, rsi_regime, mo_ok) -> str:
    """L3-R5: Qualified and Developing each need L1 pass, a CONFIRMED L2, the anchor and
    BOTH confirmations; the tier picks which. Everything else is Monitored."""
    if l1_state != L1_PASS or not l3_eval or l2_state != L2_CONFIRMED:
        return STATUS_MONITORED
    if rsi_regime and mo_ok:
        if tier == L3_TURNED:
            return STATUS_QUALIFIED
        if tier == L3_TURNING:
            return STATUS_DEVELOPING
    return STATUS_MONITORED


def _macd_hist_steady_decline(latest) -> bool:
    """MACD_HIST_STEADY_DECLINE ("MACD TURNING" badge, informational only - no score
    weight, no status effect). A red (negative) histogram that has been shrinking toward
    zero for MACD_STEADY_WEEKS straight completed bars, with today's (possibly
    in-progress) bar continuing the rise - deliberately anchored to the negative zone,
    not sign-agnostic: a red histogram shrinking is a building-reversal signal, a green
    one growing is just existing momentum."""
    hist_now = latest.get("weekly_hist_now")
    completed = [latest.get(f"weekly_hist_t{i}") for i in range(1, MACD_STEADY_WEEKS + 1)]
    if not _finite(hist_now) or not all(_finite(v) for v in completed):
        return False
    if not all(h < 0 for h in completed):
        return False
    # completed[0] is t-1 (most recent), completed[-1] is t-MACD_STEADY_WEEKS (oldest) -
    # each must be less negative than the one before it.
    if not all(completed[i] > completed[i + 1] for i in range(len(completed) - 1)):
        return False
    return bool(hist_now > completed[0])


def _log_columns(latest, l1_pieces: dict) -> dict:
    """The L1 daily-log columns (change notes' "Log additions"), stored under the row's
    `diagnostics` so each rule can be reviewed on its own, plus the retired ones as null."""
    return {
        **l1_pieces,
        "wk_ema21": _py(latest.get("wk_ema21")),
        "mo_K": _py(latest.get("mo_K")),
        "mo_D": _py(latest.get("mo_D")),
        "mo_Kmax4": _py(latest.get("mo_Kmax4")),
        "mo_Dmax4": _py(latest.get("mo_Dmax4")),
        **dict.fromkeys(RETIRED_LOG_COLUMNS),
    }


def evaluate_stock(ticker: str, df: pd.DataFrame) -> EvalResult:
    """Evaluate one ticker's latest session. `df` must already carry the columns from
    gates.add_continuation_indicators, sorted ascending by date."""
    latest = df.iloc[-1]
    evaluated_session = (
        latest["date"].strftime("%Y-%m-%d") if hasattr(latest["date"], "strftime") else str(latest["date"])
    )

    l1_state, l1_pieces = _l1_eval(latest)
    l2_columns = _l2_eval(df)  # independent of L1
    l3_evaluable = l1_state == L1_PASS and bool(latest.get("l1_completed_weeks") >= L3_MIN_WEEKS)
    l3_columns = _l3_eval(df, l3_evaluable)

    flags: list = []
    if l1_state == L1_FAIL:
        flags.append("L1_FAILED")
        if l1_pieces["l1_r1_cut"]:
            flags.append("L1_BREAKDOWN")
        if l1_pieces["l1_r5_cut"]:
            flags.append("L1_SIDEWAYS")
    elif l1_state == L1_NOT_EVALUABLE:
        flags.append("NOT_EVALUABLE")

    status = _status(
        l1_state, l3_evaluable, l2_columns["l2_state"],
        l3_columns["l3_tier"], l3_columns["l3_rsi_regime"], l3_columns["l3_mo_ok"],
    )

    weekly, macd_turning = {}, None
    if l1_state == L1_PASS:
        weekly = {
            name: _py(latest.get(f"weekly_{name}")) for name in ("k_now", "k_prev", "rsi_now", "rsi_prev")
        }
        macd_turning = _macd_hist_steady_decline(latest)

    return EvalResult(
        ticker=ticker,
        status=status,
        evaluated_session=evaluated_session,
        l1_state=l1_state,
        weekly=weekly,
        macd_turning=macd_turning,
        flags=flags,
        diagnostics={
            "close": _py(latest.get("close")), "atr_14": _py(latest.get("atr_14")),
            **_log_columns(latest, l1_pieces),
            **l2_columns,
            **l3_columns,
        },
    )
