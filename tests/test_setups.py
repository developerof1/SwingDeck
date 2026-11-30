"""Covers the setup registry (src/setups/__init__.py, src/setups/base.py) and the
Momentum Continuation adapter (src/setups/momentum_continuation/__init__.py) - a pure
wrap of rules_engine.evaluate_stock/gates.add_continuation_indicators plus the
serialize()/reason_for()/badge_for() logic. The underlying gate math itself is already
covered by test_momentum_continuation_gates.py/test_momentum_continuation_rules_engine.py;
these tests only check the wrap is faithful.
"""

import pytest

from src.setups import get_setup, list_setups
from src.setups import momentum_continuation
from src.setups.momentum_continuation.gates import add_continuation_indicators
from src.setups.momentum_continuation.rules_engine import (
    EvalResult,
    L1_FAIL,
    L1_NOT_EVALUABLE,
    L1_PASS,
    STATUS_DEVELOPING,
    STATUS_MONITORED,
    STATUS_QUALIFIED,
    evaluate_stock,
)
from src.status_groups import GROUP_DEVELOPING, GROUP_OTHER, GROUP_QUALIFIED


def test_registry_lists_momentum_continuation():
    setups = list_setups()
    assert [s.id for s in setups] == ["momentum_continuation"]
    assert setups[0].label == "Momentum Continuation"


def test_get_setup_returns_the_same_registered_instance():
    assert get_setup("momentum_continuation") is momentum_continuation.SETUP


def test_get_setup_raises_for_an_unregistered_id():
    with pytest.raises(KeyError):
        get_setup("not_a_real_setup")


def test_momentum_continuation_wraps_the_real_indicator_and_eval_functions():
    # Must be the actual functions, not reimplementations - a future setup's indicators must
    # never be computed by anything other than its own module's math.
    assert momentum_continuation.add_indicators is add_continuation_indicators
    assert momentum_continuation.evaluate is evaluate_stock


def _qualified_result() -> EvalResult:
    return EvalResult(
        ticker="NVDA",
        status=STATUS_QUALIFIED,
        evaluated_session="2026-11-06",
        l1_state=L1_PASS,
        weekly={"k_now": 23.0, "k_prev": 18.0, "rsi_now": 55.0, "rsi_prev": 50.0},
        macd_turning=False,
        diagnostics={"close": 101.2, "l2_state": "CONFIRMED", "l3_score": 4},
    )


def test_serialize_round_trips_every_eval_result_field():
    result = _qualified_result()
    row = momentum_continuation.serialize(result)

    assert row["status"] == STATUS_QUALIFIED
    assert row["label"] is None
    assert row["ui_group"] == GROUP_QUALIFIED
    assert row["evaluated_session"] == "2026-11-06"
    assert row["l1_state"] == L1_PASS
    assert row["l3_detail"] == {"stoch_pts": None, "rsi_pts": None, **result.weekly}
    assert row["macd_turning"] is False
    assert row["diagnostics"] == result.diagnostics


@pytest.mark.parametrize(
    "status, l1_state, group, text",
    [
        (STATUS_QUALIFIED, L1_PASS, GROUP_QUALIFIED, ""),
        (STATUS_DEVELOPING, L1_PASS, GROUP_DEVELOPING, ""),
        (STATUS_MONITORED, L1_FAIL, GROUP_OTHER, 'Trend <span class="sd-check-fail">✗</span>'),
        (STATUS_MONITORED, L1_NOT_EVALUABLE, GROUP_OTHER, "Trend (not enough history yet)"),
    ],
)
def test_reason_for_a_new_row_is_never_marked_invalid(status, l1_state, group, text):
    row = momentum_continuation.serialize(EvalResult(ticker="XYZ", status=status, l1_state=l1_state))
    assert row["ui_group"] == group
    assert momentum_continuation.reason_for(row) == (text, False)


def test_badge_for_returns_macd_turning_pill_only_on_developing_rows_with_the_flag():
    turning = EvalResult(ticker="SWK", status=STATUS_DEVELOPING, l1_state=L1_PASS, macd_turning=True)
    not_turning = EvalResult(ticker="ROKU", status=STATUS_DEVELOPING, l1_state=L1_PASS, macd_turning=False)
    qualified = EvalResult(ticker="AVGO", status=STATUS_QUALIFIED, l1_state=L1_PASS, macd_turning=True)

    assert momentum_continuation.badge_for(momentum_continuation.serialize(turning)) == [
        ("MACD TURNING", "sd-row-macd-badge")
    ]
    assert momentum_continuation.badge_for(momentum_continuation.serialize(not_turning)) == []
    assert momentum_continuation.badge_for(momentum_continuation.serialize(qualified)) == []


def test_badge_for_ignores_the_retired_flattening_flag_on_a_stored_row():
    stored = {"status": STATUS_DEVELOPING, "stoch_flattening": True, "macd_turning": False}
    assert momentum_continuation.badge_for(stored) == []
