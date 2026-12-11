"""Short Bursts' status -> UI mapping and row copy (change notes 2026-12-09 "L2 / combine / UI" and
2026-12-10 "L2 seller-exhaustion revision"). Maps this setup's statuses into the shared
status_groups.py buckets, builds the one-line row text, the single regime header and the in-section
sort order. No other setup reads this file.

Names on screen: Oversold = L1, Turn = L2. A row is one line under the ticker and company name:

    Oversold {glyph} ({stretch}) Turn {glyph} ({detail}) | Conviction: {High|Moderate}

Built from the stored fields, never hard-coded. Qualified and Developing rows carry the Oversold
bracket and the grade; Monitored rows are the two checks and the Turn bracket only. The tier letter,
the QQQ regime, K and D values, the target and the burst low are logged but never shown on a row.
Glyph classes are the dashboard's existing muted ones (see app.py CUSTOM_CSS): teal-green for a
pass, muted amber for armed, muted orange for a failed check, gray for a dash.
"""

from src.setups.short_bursts.combine import (
    CONVICTION_HIGH,
    CONVICTION_MODERATE,
    STATUS_DEVELOPING,
    STATUS_MONITORED,
    STATUS_QUALIFIED,
)
from src.setups.short_bursts.gates import SB_QQQ_BELOW_EMA21_MIN_PCT, SB_ROW_VALID_SESSIONS
from src.setups.short_bursts.l2 import (
    FIRED_STATES,
    L2_ARMED,
    L2_COMPLETED,
    L2_CONFIRMED,
    L2_EXPIRED,
    L2_INVALIDATED,
    L2_LAPSED,
)
from src.setups.short_bursts.rules_engine import L1_FAIL, L1_NOT_EVALUABLE, L1_PASS, TIER_A, TIER_B
from src.status_groups import GROUP_DEVELOPING, GROUP_OTHER, GROUP_QUALIFIED

STATUS_TO_GROUP = {
    STATUS_QUALIFIED: GROUP_QUALIFIED,
    STATUS_DEVELOPING: GROUP_DEVELOPING,
    STATUS_MONITORED: GROUP_OTHER,
}

MISSING = "–"
NOT_ENOUGH_HISTORY = "not enough history yet"


def _glyph(css_class: str, glyph: str) -> str:
    return f'<span class="{css_class}">{glyph}</span>'


PASSED = _glyph("sd-check-pass", "✓")
ARMED = _glyph("sd-check-armed", "↗")
FAILED = _glyph("sd-check-fail", "✕")
NOT_EVALUATED = _glyph("sd-check-none", MISSING)

# The Turn bracket of a Monitored row whose episode is over.
_TURN_ENDED = {
    L2_EXPIRED: "signal over",
    L2_INVALIDATED: "broke burst low",
    L2_COMPLETED: "target reached",
    L2_LAPSED: "signal aged out",
}


def _oversold(result: dict, l2_state: str | None, diagnostics: dict, show_bracket: bool) -> str:
    l1_state = result.get("l1_state")
    if l1_state == L1_NOT_EVALUABLE:
        return f"Oversold ({NOT_ENOUGH_HISTORY})"
    # A fired episode keeps the check at ✓ even if L1 itself fails today: price is no longer 6% below
    # EMA21 once the bounce is under way, and the row must not read ✕ for a name that is Qualified.
    if l1_state == L1_PASS or l2_state in FIRED_STATES:
        glyph = PASSED
    elif l1_state == L1_FAIL:
        glyph = FAILED
    else:
        glyph = NOT_EVALUATED
    text = f"Oversold {glyph}"
    if not show_bracket:
        return text
    stretch = {TIER_A: "deep", TIER_B: "shallow"}.get(diagnostics.get("sb_arm_tier"))
    parts = ([stretch] if stretch else []) + (["capitulation"] if diagnostics.get("sb_capitulation_in_window") else [])
    return f"{text} ({', '.join(parts)})" if parts else text


def _turn(result: dict, l2_state: str | None, diagnostics: dict) -> str:
    if l2_state == L2_CONFIRMED:
        since = diagnostics.get("sb_sessions_since_fire")
        if since is None:
            return f"Turn {PASSED}"
        head = "K up today" if since == 0 else f"K up {since}d ago"
        left = SB_ROW_VALID_SESSIONS - since
        return f"Turn {PASSED} ({head}, {'last day' if left <= 0 else f'{left}d left'})"
    if l2_state == L2_ARMED:
        if result.get("l1_state") != L1_PASS:  # not passing today: reads like no signal at all
            return f"Turn {NOT_EVALUATED}"
        if diagnostics.get("sb_fresh_low_today"):
            return f"Turn {NOT_EVALUATED} (still falling)"
        age = diagnostics.get("sb_arm_age")
        if age is None:
            return f"Turn {ARMED}"
        return f"Turn {ARMED} (waiting, armed {'today' if age == 0 else f'{age}d ago'})"
    if l2_state in _TURN_ENDED:
        return f"Turn {FAILED} ({_TURN_ENDED[l2_state]})"
    return f"Turn {NOT_EVALUATED}"  # NONE, NOT_EVALUABLE, or a row stored without an L2 state


def row_text(result: dict) -> str:
    """The subtext line for one row. A missing value shows a dash, never an error."""
    diagnostics = result.get("diagnostics") or {}
    status = result.get("status")
    l2_state = diagnostics.get("sb_l2_state") or result.get("l2_state")
    graded = status in (STATUS_QUALIFIED, STATUS_DEVELOPING)

    checks = f"{_oversold(result, l2_state, diagnostics, graded)} {_turn(result, l2_state, diagnostics)}"
    if not graded:
        return checks
    return f"{checks} | Conviction: {result.get('conviction') or diagnostics.get('sb_conviction') or MISSING}"


# --- the regime header: one line for the whole Short Bursts area -------------------------------------

def regime_text(below_ema21_pct: float | None) -> str:
    """QQQ against its 21-day average, from 100 * (EMA21 - close) / EMA21 (positive = below)."""
    if below_ema21_pct is None:
        return "QQQ regime unknown"
    size = f"{abs(below_ema21_pct):.1f}"
    if below_ema21_pct >= SB_QQQ_BELOW_EMA21_MIN_PCT:
        return f"QQQ {size}% below its 21-day average - weak"
    if below_ema21_pct >= 0:
        return f"QQQ {size}% below its 21-day average - not weak"
    return f"QQQ {size}% above its 21-day average - not weak"


def regime_header(setup_data: dict) -> str | None:
    """The header line for a watchlist's Short Bursts rows: today's regime as of the newest session
    in the data (every row of that session carries the same reading). None when there are no rows."""
    results = setup_data.get("results") or []
    if not results:
        return None
    newest = max((r.get("evaluated_session") or "" for r in results), default="")
    today = None
    for row in results:
        if (row.get("evaluated_session") or "") != newest:
            continue
        value = (row.get("diagnostics") or {}).get("sb_qqq_today_below_ema21_pct")
        if value is not None:
            today = value
            break
    return regime_text(today)


# --- ordering inside a section ------------------------------------------------------------------

_CONVICTION_RANK = {CONVICTION_HIGH: 0, CONVICTION_MODERATE: 1}
_LAST = 99


def sort_key(row: dict):
    """Qualified: High before Moderate, then the most recent fire, then ticker. Developing: High
    before Moderate; within that CONFIRMED (floor hook) before ARMED, ARMED by the most recently
    armed; then ticker. Everything else (Monitored): ticker. Each section sorts its own rows, so
    the tuple shapes never meet."""
    diagnostics = row.get("diagnostics") or {}
    ticker = row.get("ticker") or ""
    status = row.get("status")
    rank = _CONVICTION_RANK.get(row.get("conviction") or diagnostics.get("sb_conviction"), _LAST)
    if status == STATUS_QUALIFIED:
        since = diagnostics.get("sb_sessions_since_fire")
        return (rank, _LAST if since is None else since, ticker)
    if status == STATUS_DEVELOPING:
        if (diagnostics.get("sb_l2_state") or row.get("l2_state")) == L2_CONFIRMED:
            return (rank, 0, 0, ticker)
        age = diagnostics.get("sb_arm_age")
        return (rank, 1, _LAST if age is None else age, ticker)
    return (ticker,)
