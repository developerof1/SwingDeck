"""Momentum-Continuation-owned status -> UI mapping. Maps this setup's statuses into the
shared status_groups.py taxonomy and builds the row subtext (docs/Momentum Continuation -
V2 Logic Improvement Specs.md, Part C "Dashboard Row Copy"; change note
docs/Momentum_Continuation_V2_ChangeNote_Round2_UI_2026-11-30.md). No setup other than
this one should ever need to read this file.

Every row shows the same three checks in the same order - Trend (L1), Pullback (L2),
Strength (L3) - and Qualified and Developing rows add what makes up the score. The section a
row sits in already says its status, so the row never repeats it.

Glyphs are literal characters, colored muted (never red/green, never an alarm color),
including on not-enough-history rows, which is why `reason_for` always reports
is_invalid=False.
"""

from src.setups.momentum_continuation.gates import (
    L3_W_MONTHLY,
    L3_W_RSI,
    L3_W_STRONG,
    L3_W_TURNED,
    L3_W_TURNING,
)
from src.setups.momentum_continuation.rules_engine import (
    L1_FAIL,
    L1_NOT_EVALUABLE,
    L1_PASS,
    L2_CANCELLED,
    L2_CONFIRMED,
    L2_NO_PULLBACK,
    L2_NOT_EVALUABLE,
    L2_PULLBACK_NO_SUPPORT,
    L3_TURNED,
    L3_TURNING,
    STATUS_DEVELOPING,
    STATUS_MONITORED,
    STATUS_QUALIFIED,
)
from src.status_groups import GROUP_DEVELOPING, GROUP_OTHER, GROUP_QUALIFIED

STATUS_TO_GROUP = {
    STATUS_QUALIFIED: GROUP_QUALIFIED,
    STATUS_DEVELOPING: GROUP_DEVELOPING,
    STATUS_MONITORED: GROUP_OTHER,
}

NOT_ENOUGH_HISTORY = "not enough history yet"
MAX_SCORE = L3_W_TURNED + L3_W_STRONG + L3_W_RSI + L3_W_MONTHLY
MISSING = "–"


def _glyph(css_class: str, glyph: str) -> str:
    return f'<span class="{css_class}">{glyph}</span>'


PASSED = _glyph("sd-check-pass", "✓")
FAILED = _glyph("sd-check-fail", "✕")
TURNING = _glyph("sd-check-turning", "↗")
NOT_EVALUATED = _glyph("sd-check-none", MISSING)


def _trend(l1_state: str | None) -> str:
    if l1_state == L1_NOT_EVALUABLE:
        return f"Trend ({NOT_ENOUGH_HISTORY})"
    glyph = {L1_PASS: PASSED, L1_FAIL: FAILED}.get(l1_state, NOT_EVALUATED)
    return f"Trend {glyph}"


def _pullback(l2_state: str | None) -> str:
    """L2's own state, whatever Trend says - the two resolve independently."""
    if l2_state == L2_NOT_EVALUABLE:
        return f"Pullback ({NOT_ENOUGH_HISTORY})"
    glyph = {
        L2_CONFIRMED: PASSED,
        L2_CANCELLED: FAILED,
        L2_PULLBACK_NO_SUPPORT: FAILED,
        L2_NO_PULLBACK: FAILED,
    }.get(l2_state, NOT_EVALUATED)
    return f"Pullback {glyph}"


def _strength(status: str | None, l1_state: str | None, l2_state: str | None, l3_tier: str | None) -> str:
    """Evaluated only when Trend and Pullback both pass. A missing tier means L3 wasn't
    computed (or isn't stored), which is "not evaluated" - distinct from tier NONE, a
    computed "no anchor" that fails. So a cross always means trend and pullback are fine
    but the turn isn't strong enough yet."""
    if l1_state != L1_PASS or l2_state != L2_CONFIRMED or l3_tier is None:
        glyph = NOT_EVALUATED
    else:
        glyph = {
            STATUS_QUALIFIED: PASSED,
            STATUS_DEVELOPING: TURNING,
            STATUS_MONITORED: FAILED,
        }.get(status, NOT_EVALUATED)
    return f"Strength {glyph}"


def _score_parts(diagnostics: dict) -> list[str]:
    """The parts that earned a point, in the note's order and words, read from the logged
    fields so the line stays right if the status rules are relaxed."""
    tier = diagnostics.get("l3_tier")
    parts = []
    if tier == L3_TURNED:
        parts.append(f"Stoch +{L3_W_TURNED}")
    elif tier == L3_TURNING:
        parts.append(f"Stoch +{L3_W_TURNING}")
    if diagnostics.get("l3_rsi_regime"):
        parts.append(f"RSI +{L3_W_RSI}")
    if diagnostics.get("l3_mo_ok"):
        parts.append(f"Mo ↗ +{L3_W_MONTHLY}")
    if diagnostics.get("l3_strong"):
        parts.append(f"StrongTurn +{L3_W_STRONG}")
    return parts


def row_text(result: dict) -> str:
    """The subtext line for one row. `status` and `l1_state` are row keys; the L2 and L3
    outputs are read from `diagnostics` only, because a row stored by an earlier build holds
    a retired signal under the row-level name `l2_state`. A missing value shows a dash."""
    diagnostics = result.get("diagnostics") or {}
    status = result.get("status")
    l1_state = result.get("l1_state")
    l2_state = diagnostics.get("l2_state")

    checks = " ".join([
        _trend(l1_state),
        _pullback(l2_state),
        _strength(status, l1_state, l2_state, diagnostics.get("l3_tier")),
    ])
    if status not in (STATUS_QUALIFIED, STATUS_DEVELOPING):
        return checks

    parts = _score_parts(diagnostics)
    breakdown = f" ({', '.join(parts)})" if parts else ""
    score = diagnostics.get("l3_score")
    return f"{checks}{breakdown} | Score {MISSING if score is None else score}/{MAX_SCORE}"
