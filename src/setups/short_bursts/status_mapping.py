"""Short Bursts' status -> UI mapping and row copy (change notes L2 R2 2026-12-14 and L1L2 R4 2026-12-20). Maps this
setup's statuses into the shared status_groups.py buckets, builds the one-line row text, the single
regime header and the in-section sort order. No other setup reads this file.

Names on screen: Oversold = L1, Exhaustion = L2. A row is one line under the ticker and company name:

    Oversold {glyph} ({stretch}) Exhaustion {glyph} ({buckets}) | QQQ {glyph} ({weak|neutral|n/a})

Built from the stored fields, never hard-coded. Primed and Developing rows carry the Oversold
bracket and the QQQ segment; Monitored rows are the two checks and the Exhaustion bracket only. The tier
letter and the ratios are logged but never shown on a row; QQQ is informational and never
moves a row between buckets. Glyph classes are the
dashboard's existing muted ones (see app.py CUSTOM_CSS): teal-green for a pass, muted orange for a
failed check, gray for a dash.
"""

from src.setups.short_bursts.combine import (
    QQQ_NA,
    QQQ_NEUTRAL,
    QQQ_WEAK,
    STATUS_DEVELOPING,
    STATUS_MONITORED,
    STATUS_PRIMED,
)
from src.setups.short_bursts.gates import SB_QQQ_BELOW_EMA21_MIN_PCT
from src.setups.short_bursts.l2 import BUCKET_CPR, BUCKET_MACD_HIST, BUCKET_RANGE, BUCKET_VOLUME, L2_FAIL, L2_PASS
from src.setups.short_bursts.rules_engine import L1_FAIL, L1_NOT_EVALUABLE, L1_PASS, TIER_A, TIER_B
from src.status_groups import GROUP_DEVELOPING, GROUP_OTHER, GROUP_PRIMED

STATUS_TO_GROUP = {
    STATUS_PRIMED: GROUP_PRIMED,
    STATUS_DEVELOPING: GROUP_DEVELOPING,
    STATUS_MONITORED: GROUP_OTHER,
}

MISSING = "–"
NOT_ENOUGH_HISTORY = "not enough history yet"


def _glyph(css_class: str, glyph: str) -> str:
    return f'<span class="{css_class}">{glyph}</span>'


PASSED = _glyph("sd-check-pass", "✓")
FAILED = _glyph("sd-check-fail", "✕")
NOT_EVALUATED = _glyph("sd-check-none", MISSING)

# Each L2 bucket's short name on a row.
_BUCKET_WORDS = {BUCKET_VOLUME: "vol", BUCKET_RANGE: "range", BUCKET_CPR: "cpr", BUCKET_MACD_HIST: "macd"}


def _oversold(l1_state: str | None, diagnostics: dict, show_bracket: bool) -> str:
    if l1_state == L1_NOT_EVALUABLE:
        return f"Oversold ({NOT_ENOUGH_HISTORY})"
    text = f"Oversold {({L1_PASS: PASSED, L1_FAIL: FAILED}).get(l1_state, NOT_EVALUATED)}"
    if not show_bracket:
        return text
    stretch = {TIER_A: "deep", TIER_B: "shallow"}.get(diagnostics.get("stretch_tier"))
    parts = ([stretch] if stretch else []) + (["capitulation"] if diagnostics.get("capitulation") else [])
    return f"{text} ({', '.join(parts)})" if parts else text


def _exhaustion(l1_state: str | None, diagnostics: dict) -> str:
    """✓ with the buckets that passed, ✕ when none did, a dash when L2 did not look (L1 not passed)."""
    l2_result = diagnostics.get("sb_l2_result")
    if l1_state == L1_PASS and l2_result == L2_PASS:
        reasons = diagnostics.get("sb_l2_pass_reasons") or []
        words = [_BUCKET_WORDS[name] for name in reasons if name in _BUCKET_WORDS]
        return f"Exhaustion {PASSED} ({', '.join(words)})" if words else f"Exhaustion {PASSED}"
    if l1_state == L1_PASS and l2_result == L2_FAIL:
        return f"Exhaustion {FAILED} (none passing)"
    return f"Exhaustion {NOT_EVALUATED}"


def _qqq(result: dict, diagnostics: dict) -> str:
    """The QQQ segment: ✓ weak, ✕ neutral, a dash n/a. Read from the stored label; a row stored
    before the label existed is derived from its stored sb_qqq_weak instead."""
    label = result.get("qqq_display") or diagnostics.get("sb_qqq_display")
    if label not in (QQQ_WEAK, QQQ_NEUTRAL):
        weak = diagnostics.get("sb_qqq_weak")
        label = QQQ_NA if weak is None else (QQQ_WEAK if weak else QQQ_NEUTRAL)
    glyph = {QQQ_WEAK: PASSED, QQQ_NEUTRAL: FAILED}.get(label, NOT_EVALUATED)
    return f"QQQ {glyph} ({label})"


def row_text(result: dict) -> str:
    """The subtext line for one row. A missing value shows a dash, never an error."""
    diagnostics = result.get("diagnostics") or {}
    l1_state = result.get("l1_state")
    graded = result.get("status") in (STATUS_PRIMED, STATUS_DEVELOPING)

    checks = f"{_oversold(l1_state, diagnostics, graded)} {_exhaustion(l1_state, diagnostics)}"
    if not graded:
        return checks
    return f"{checks} | {_qqq(result, diagnostics)}"


# --- the EMA Confluence badge --------------------------------------------------------------------------

BADGE_EMA_CONFLUENCE = "EMA Confluence"
BADGE_CLASS = "sd-badge"  # the dashboard's existing row badge (app.py CUSTOM_CSS)


def badges(result: dict) -> list[tuple[str, str]]:
    """The right-aligned row badges: EMA Confluence on a Primed or Developing row whose close sits near a daily
    and a weekly major EMA (L1L2 R4 rule 3). Never on a Monitored row. A row stored before the field existed has none."""
    if result.get("status") not in (STATUS_PRIMED, STATUS_DEVELOPING):
        return []
    if not (result.get("diagnostics") or {}).get("ema_confluence"):
        return []
    return [(BADGE_EMA_CONFLUENCE, BADGE_CLASS)]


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

def sort_key(row: dict):
    """Every section: ticker A to Z. QQQ is informational and does not order rows."""
    return (row.get("ticker") or "",)
