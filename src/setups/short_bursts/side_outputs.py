"""Short Bursts' per-batch side outputs, run by the refresh job once per batch through the Setup's
after_batch hook (scripts/refresh_job.py): the capitulation file (roc_warnings.py), the episodes
file (events.py) and one summary line. None of it is row data, and a failure here never stops the
batch (the job catches it)."""

from src.setups.short_bursts.combine import STATUS_DEVELOPING, STATUS_MONITORED, STATUS_QUALIFIED
from src.setups.short_bursts.events import EVENTS_FILENAME, update_events
from src.setups.short_bursts.roc_warnings import ROC_WARNINGS_FILENAME, update_roc_warnings
from src.setups.short_bursts.rules_engine import L1_NOT_EVALUABLE


def summary_line(rows: dict[str, dict], capitulation_rows: int, episode_rows: int) -> str:
    """Counts of this batch's rows by status plus how many are NOT_EVALUABLE (a subset of Monitored)."""
    by_status = {name: 0 for name in (STATUS_QUALIFIED, STATUS_DEVELOPING, STATUS_MONITORED)}
    for row in rows.values():
        if row.get("status") in by_status:
            by_status[row["status"]] += 1
    not_evaluable = sum(1 for row in rows.values() if row.get("l1_state") == L1_NOT_EVALUABLE)
    return (
        f"[short_bursts] {len(rows)} ticker(s) in this batch: {by_status[STATUS_QUALIFIED]} Qualified, "
        f"{by_status[STATUS_DEVELOPING]} Developing, {by_status[STATUS_MONITORED]} Monitored, "
        f"{not_evaluable} NOT_EVALUABLE; {capitulation_rows} capitulation row(s) in {ROC_WARNINGS_FILENAME}, "
        f"{episode_rows} episode row(s) in {EVENTS_FILENAME}."
    )


def after_batch(rows: dict[str, dict], results_dir: str) -> None:
    """The Setup.after_batch hook. `rows` holds this batch's serialized Short Bursts rows by ticker;
    nothing is printed or written for an empty batch."""
    if not rows:
        return
    capitulation_rows = update_roc_warnings(rows, results_dir)
    episode_rows = update_events(rows, results_dir)
    print(summary_line(rows, capitulation_rows, episode_rows))
