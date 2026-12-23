"""Short Bursts L1 in the Decision Log Framework (Decision_Log_Framework_SPEC.md, Part 1).

The gate list is read from the L1 code as built (R1-R5), not from the out-of-date L1 spec. L1 passes only
when all six hold, and the engine evaluates every one of them with no short-circuit (rules_engine.evaluate_stock);
`EvalResult.gate_log` is the record of that same evaluation. This module registers the gate names and turns a
result into a decision-log record. Observation only: it reads the result, it never changes it.
"""

from src import decision_log
from src.setups.short_bursts.rules_engine import L1_FAIL, L1_NOT_EVALUABLE, L1_PASS, LOG_GATES

SETUP_ID = "short_bursts"
LAYER = "L1"

L1_GATE_NAMES = tuple(log_name for log_name, _engine_name in LOG_GATES)

decision_log.register_layer(SETUP_ID, LAYER, L1_GATE_NAMES)


def decision_records(ticker: str, result) -> list[dict]:
    """The Setup's decision_records hook: one L1 record for `result`, a ShortBurstsResult, as a one-item list.
    A name with no completed session has no session to file it under and gets no record. A NOT_EVALUABLE
    name gets a record with empty gates."""
    l1 = result.l1
    if l1.evaluated_session is None:
        return []
    if l1.l1_state not in (L1_PASS, L1_FAIL, L1_NOT_EVALUABLE):
        return []
    gates = l1.gate_log if l1.l1_state != L1_NOT_EVALUABLE else {}
    return [decision_log.make_record(SETUP_ID, LAYER, l1.evaluated_session, ticker, l1.l1_state, gates)]
