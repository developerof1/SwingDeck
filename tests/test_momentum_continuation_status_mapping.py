"""Tests for src/setups/momentum_continuation/status_mapping.py - the row's second line and
the STATUS_TO_GROUP mapping. The numbered tests are the unit-test fixtures of the Round 2 UI
change note (field values fed straight in; expected lines copied from the note). Fixture 10
also renders on the dashboard in test_app_dashboard.py; 11 and 12 are in test_full_reset.py.
"""

import re

import pytest

from src.setups import momentum_continuation
from src.setups.momentum_continuation.rules_engine import (
    STATUS_DEVELOPING,
    STATUS_MONITORED,
    STATUS_QUALIFIED,
)
from src.setups.momentum_continuation.status_mapping import STATUS_TO_GROUP, row_text
from src.status_groups import GROUP_DEVELOPING, GROUP_OTHER, GROUP_QUALIFIED

OLD_COPY = ("to confirm", "Daily", "Weekly", "FLATTENING", "MACD TURNING", "/4")


def _row(status, l1_state, l2_state, tier=None, strong=None, rsi=None, monthly=None, score=None) -> dict:
    return {
        "status": status,
        "l1_state": l1_state,
        "diagnostics": {
            "l2_state": l2_state, "l3_tier": tier, "l3_strong": strong, "l3_rsi_regime": rsi,
            "l3_mo_ok": monthly, "l3_score": score,
        },
    }


def _line(row: dict) -> str:
    """The text a reader sees: the row's line with the colour spans removed."""
    return re.sub(r"<[^>]+>", "", row_text(row))


QUALIFIED_4 = _row("QUALIFIED", "PASS", "CONFIRMED", "TURNED", False, True, True, 4)
QUALIFIED_5 = _row("QUALIFIED", "PASS", "CONFIRMED", "TURNED", True, True, True, 5)
DEVELOPING = _row("DEVELOPING", "PASS", "CONFIRMED", "TURNING", False, True, True, 3)


def test_fixture_1_qualified_score_4():
    assert _line(QUALIFIED_4) == "Trend ✓ Pullback ✓ Strength ✓ (Stoch +2, RSI +1, Mo ↗ +1) | Score 4/5"


def test_fixture_2_qualified_score_5():
    assert _line(QUALIFIED_5) == "Trend ✓ Pullback ✓ Strength ✓ (Stoch +2, RSI +1, Mo ↗ +1, StrongTurn +1) | Score 5/5"


def test_fixture_3_developing():
    assert _line(DEVELOPING) == "Trend ✓ Pullback ✓ Strength ↗ (Stoch +1, RSI +1, Mo ↗ +1) | Score 3/5"


def test_fixture_4_monitored_strength_fails():
    row = _row("MONITORED", "PASS", "CONFIRMED", "TURNED", False, False, True, 3)
    assert _line(row) == "Trend ✓ Pullback ✓ Strength ✕"


def test_fixture_5_monitored_no_anchor():
    row = _row("MONITORED", "PASS", "CONFIRMED", "NONE", False, True, True, None)
    assert _line(row) == "Trend ✓ Pullback ✓ Strength ✕"


@pytest.mark.parametrize("l2_state", ["NO_PULLBACK", "CANCELLED", "PULLBACK_NO_SUPPORT"])
def test_fixture_6_monitored_pullback_not_confirmed(l2_state):
    row = _row("MONITORED", "PASS", l2_state, "TURNED", False, True, True, 4)
    assert _line(row) == "Trend ✓ Pullback ✕ Strength –"


@pytest.mark.parametrize(
    "l2_state, text",
    [("CONFIRMED", "Trend ✕ Pullback ✓ Strength –"), ("NO_PULLBACK", "Trend ✕ Pullback ✕ Strength –")],
)
def test_fixture_7_monitored_trend_fails(l2_state, text):
    assert _line(_row("MONITORED", "FAIL", l2_state)) == text


def test_fixture_8_not_enough_history():
    row = _row("MONITORED", "NOT_EVALUABLE", "NOT_EVALUABLE")
    assert _line(row) == "Trend (not enough history yet) Pullback (not enough history yet) Strength –"


def test_fixture_9_missing_values():
    assert _line(_row("MONITORED", "PASS", None)) == "Trend ✓ Pullback – Strength –"
    assert momentum_continuation.reason_for(_row("MONITORED", "PASS", None))[1] is False


@pytest.mark.parametrize("row", [QUALIFIED_4, QUALIFIED_5, DEVELOPING, _row("MONITORED", "PASS", "CONFIRMED", "NONE")])
def test_fixture_10_old_copy_and_badges_are_gone(row):
    # Retired values on the stored row must not bring any of the old copy or badges back.
    stored = {**row, "macd_turning": True, "stoch_flattening": True, "armed": True, "l2_age": 2, "l3_score": 4}
    shown = row_text(stored) + str(momentum_continuation.SETUP.badge_for(stored))
    assert not [text for text in OLD_COPY if text in shown]
    assert momentum_continuation.SETUP.badge_for(stored) == []


# --- Beyond the note's fixtures --------------------------------------------------------------


@pytest.mark.parametrize(
    "row, spans",
    [
        (QUALIFIED_4, ["pass", "pass", "pass"]),
        (DEVELOPING, ["pass", "pass", "turning"]),
        (_row("MONITORED", "FAIL", "NO_PULLBACK"), ["fail", "fail", "none"]),
    ],
)
def test_each_glyph_carries_its_colour_class(row, spans):
    assert re.findall(r'<span class="sd-check-(\w+)">', row_text(row)) == spans


def test_score_parts_follow_the_logged_fields_not_the_status():
    # If the status rules are relaxed, a part that didn't earn its point is left out.
    row = _row("QUALIFIED", "PASS", "CONFIRMED", "TURNED", False, False, True, 3)
    assert _line(row) == "Trend ✓ Pullback ✓ Strength ✓ (Stoch +2, Mo ↗ +1) | Score 3/5"


@pytest.mark.parametrize("status", [STATUS_QUALIFIED, STATUS_DEVELOPING, STATUS_MONITORED])
def test_strength_is_not_evaluated_when_l3_was_not_computed(status):
    line = _line(_row(status, "PASS", "CONFIRMED"))
    assert line.startswith("Trend ✓ Pullback ✓ Strength –")


def test_a_scored_row_with_nothing_else_stored_does_not_error():
    assert _line(_row("QUALIFIED", "PASS", "CONFIRMED")) == "Trend ✓ Pullback ✓ Strength – | Score –/5"


@pytest.mark.parametrize(
    "row",
    [
        {},
        {"status": None, "l1_state": None, "diagnostics": None},
        {"ticker": "AAA", "name": "Company A", "sector": None, "thesis": None},  # a row after the reset
    ],
)
def test_a_row_without_an_evaluation_shows_three_dashes(row):
    assert _line(row) == "Trend – Pullback – Strength –"


def test_a_row_stored_by_an_earlier_build_does_not_read_the_retired_daily_signal():
    # Row-level l2_state held the retired signal; only diagnostics' l2_state is the pullback.
    old = {"status": "MONITORED", "l1_state": "PASS", "l2_state": "CONFIRMED", "l3_score": 4, "diagnostics": {}}
    assert _line(old) == "Trend ✓ Pullback – Strength –"


def test_status_to_group_covers_every_status():
    assert STATUS_TO_GROUP == {
        STATUS_QUALIFIED: GROUP_QUALIFIED,
        STATUS_DEVELOPING: GROUP_DEVELOPING,
        STATUS_MONITORED: GROUP_OTHER,
    }
