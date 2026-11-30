"""Tests for src/setups/momentum_continuation/status_mapping.py - the interim row copy
(Trend check only; the parts that read retired fields render blank until the UI part of
Round 2) and the STATUS_TO_GROUP mapping, in isolation from the adapter/engine.
"""

import pytest

from src.setups.momentum_continuation.rules_engine import (
    L1_FAIL,
    L1_NOT_EVALUABLE,
    L1_PASS,
    STATUS_DEVELOPING,
    STATUS_MONITORED,
    STATUS_QUALIFIED,
)
from src.setups.momentum_continuation.status_mapping import (
    STATUS_TO_GROUP,
    macd_turning_badge_text,
    row_text,
)
from src.status_groups import GROUP_DEVELOPING, GROUP_OTHER, GROUP_QUALIFIED

TREND_PASS = 'Trend <span class="sd-check-pass">✓</span>'
TREND_FAIL = 'Trend <span class="sd-check-fail">✗</span>'


def test_a_row_from_the_pre_rebuild_engine_is_not_misread_as_l1_fail():
    # Old-schema row: has "status"/"ui_group" but no "l1_state" at all (that field is
    # new). Must not silently fall through to the L1_FAIL branch and claim a Trend
    # failure that was never actually decided.
    old_row = {"status": "DEVELOPING", "ui_group": "developing"}
    assert row_text(old_row) == "(awaiting re-evaluation)"


def test_status_to_group_covers_every_status():
    assert STATUS_TO_GROUP == {
        STATUS_QUALIFIED: GROUP_QUALIFIED,
        STATUS_DEVELOPING: GROUP_DEVELOPING,
        STATUS_MONITORED: GROUP_OTHER,
    }


@pytest.mark.parametrize(
    "status, l1_state, text",
    [
        (STATUS_QUALIFIED, L1_PASS, ""),
        (STATUS_DEVELOPING, L1_PASS, ""),
        (STATUS_MONITORED, L1_PASS, TREND_PASS),
        (STATUS_MONITORED, L1_FAIL, TREND_FAIL),
        (STATUS_MONITORED, L1_NOT_EVALUABLE, "Trend (not enough history yet)"),
    ],
)
def test_row_text_shows_trend_and_leaves_retired_parts_blank(status, l1_state, text):
    new_row = {
        "status": status, "l1_state": l1_state, "armed": None, "l2_state_old": None, "l2_age_old": None,
        "l3_score_old": None, "l3_detail": {"stoch_pts": None, "rsi_pts": None},
    }
    assert row_text(new_row) == text
    # A row stored by the previous build (not yet re-evaluated) renders the same way.
    old_row = {
        "status": status, "l1_state": l1_state, "armed": True, "l2_state": "ARMED", "l2_age": 2,
        "l3_score": 4, "l3_detail": {"stoch_pts": 2, "rsi_pts": 2},
    }
    assert row_text(old_row) == text


def test_row_text_survives_a_row_of_nulls():
    assert row_text({"l1_state": None, "status": None}) == TREND_FAIL


def test_macd_turning_badge_only_on_developing_rows_with_the_flag():
    assert macd_turning_badge_text({"status": STATUS_DEVELOPING, "macd_turning": True}) == "MACD TURNING"
    assert macd_turning_badge_text({"status": STATUS_DEVELOPING, "macd_turning": False}) is None
    assert macd_turning_badge_text({"status": STATUS_QUALIFIED, "macd_turning": True}) is None
    assert macd_turning_badge_text({"status": STATUS_MONITORED, "macd_turning": True}) is None
