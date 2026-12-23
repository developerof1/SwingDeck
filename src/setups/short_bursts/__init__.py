"""Short Bursts, wrapped behind the Setup interface (src/setups/base.py). Long side, ultra-short holds
(days): L1 the gate (docs/Short_Bursts_L1_Spec.md, change notes R1, R2 and L1L2 R4), L2 the confirmation -
seller exhaustion (docs/Short_Bursts_L2_ChangeNote_R2_2026-12-14.md) - and combine (status;
QQQ is an informational label). Every run evaluates tonight's completed bars afresh; nothing is carried between nights.

Independent of Momentum Continuation: no import from that package, no shared columns, rows or
config. The chain is L1 gate -> L2 confirmation -> combine; the QQQ regime is one market-wide
input to combine (regime.py), not a per-name layer.
"""

from src.setups.base import Setup
from src.setups.short_bursts import regime
from src.setups.short_bursts.combine import ShortBurstsResult, evaluate_short_bursts
from src.setups.short_bursts.gates import SB_MIN_WEEKS, add_short_bursts_indicators
from src.setups.short_bursts.l1_gate_log import decision_records
from src.setups.short_bursts.side_outputs import after_batch
from src.setups.short_bursts.status_mapping import STATUS_TO_GROUP, badges, regime_header, row_text, sort_key
from src.status_groups import group_for_status

ID = "short_bursts"
LABEL = "Short Bursts"

evaluate = evaluate_short_bursts


def add_indicators(df):
    """Completed sessions with the L1 columns and QQQ's regime on every row. The only network call is
    QQQ's, once per process (regime.py)."""
    return regime.attach_regime(add_short_bursts_indicators(df))


def serialize(result: ShortBurstsResult) -> dict:
    """The per-ticker row fields this setup owns - ticker/name are generic and attached by
    refresh_job.py itself. L1's own fields keep their names; L2 and combine live in `diagnostics`
    (sb_* keys), with the L2 result, QQQ label and status also at the top level."""
    l1 = result.l1
    return {
        "status": result.status,
        "ui_group": group_for_status(result.status, STATUS_TO_GROUP),
        "evaluated_session": l1.evaluated_session,
        "l1_state": l1.l1_state,
        "l2_result": result.l2.result,
        "qqq_display": result.qqq_display,
        "capitulation": l1.capitulation,
        "roc_warning": l1.roc_warning,  # V1's name for the same value, kept as an alias
        "flags": l1.flags,
        "diagnostics": result.diagnostics,
    }


def reason_for(result: dict) -> tuple[str, bool]:
    """(display text, is_invalid_badge) for one serialized row; never an invalid badge - the
    dashboard keeps muted styling everywhere, as for Momentum Continuation."""
    return row_text(result), False


SETUP = Setup(
    id=ID,
    label=LABEL,
    add_indicators=add_indicators,
    evaluate=evaluate,
    serialize=serialize,
    reason_for=reason_for,
    badge_for=badges,
    after_batch=after_batch,
    decision_records=decision_records,
    header_for=regime_header,
    sort_key_for=sort_key,
)
