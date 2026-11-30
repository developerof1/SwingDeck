"""Momentum-Continuation-owned status -> UI mapping (docs/Momentum Continuation - V2
Logic Improvement Specs.md, Part C "Dashboard Row Copy"). Maps this setup's statuses
into the shared status_groups.py taxonomy and builds the row subtext. No setup other than
this one should ever need to read this file.

Interim state (Round 2, L3 part, 2026-11-30): the Daily and Weekly parts of Part C's
templates read fields that were retired with the old L2/L3, so they render blank. Only the
Trend check (L1, unchanged) and the MACD TURNING badge remain. The copy for the new chain
is a separate UI part - don't add any here.

✓/✗ are literal glyphs, colored muted teal-green/muted orange (never red/green, never an
alarm color) - including on NOT_EVALUABLE rows, which is why `reason_for` always reports
is_invalid=False; the old alarm-badge styling for "data invalid" doesn't exist in this
model at all.
"""

from src.setups.momentum_continuation.rules_engine import (
    L1_NOT_EVALUABLE,
    L1_PASS,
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

MACD_TURNING_BADGE_TEXT = "MACD TURNING"

_PASS_CLASS = "sd-check-pass"
_FAIL_CLASS = "sd-check-fail"


def _check(ok: bool) -> str:
    cls = _PASS_CLASS if ok else _FAIL_CLASS
    glyph = "✓" if ok else "✗"
    return f'<span class="{cls}">{glyph}</span>'


NOT_ENOUGH_HISTORY = "not enough history yet"


def row_text(result: dict) -> str:
    """The subtext line for one row: the Trend part of Part C's templates, with everything
    that came from retired fields left blank. That leaves Qualified and Developing rows
    (whose templates had no Trend part) with no subtext at all.

    A row written by the pre-rebuild engine has no "l1_state" key at all (it's a new
    field) - that's a reliable, unambiguous "not re-evaluated under this engine yet"
    signal, since the real evaluator always sets l1_state to one of the three real
    states, never leaves it absent. Without this check, a missing l1_state silently
    fell through to the L1_FAIL branch below, rendering a confident "Trend failed" that
    was never actually decided - misleading, not just cosmetically stale."""
    if "l1_state" not in result:
        return "(awaiting re-evaluation)"

    l1_state = result.get("l1_state")
    if l1_state == L1_NOT_EVALUABLE:
        return f"Trend ({NOT_ENOUGH_HISTORY})"
    if l1_state != L1_PASS:
        return f"Trend {_check(False)}"
    if result.get("status") == STATUS_MONITORED:
        return f"Trend {_check(True)}"
    return ""


def macd_turning_badge_text(result: dict) -> str | None:
    """Right-aligned, muted/neutral pill - shown only on Developing rows where the
    weekly MACD histogram is turning up out of the red zone (Part A §8). Purely
    informational ("go look at this chart"): never changes score or status."""
    if result.get("status") != STATUS_DEVELOPING:
        return None
    return MACD_TURNING_BADGE_TEXT if result.get("macd_turning") else None
