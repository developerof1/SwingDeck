"""results/short_bursts_roc_warnings.csv: the capitulation rows, i.e. ROC5 at or below
SB_ROC_CAPITULATION_PCT (docs/Short_Bursts_L1_Spec.md "Files and logging"; the file keeps its V1 name
and columns, change note R1 added capitulation and stretch_tier at the end). Written once per batch
by side_outputs.after_batch.

The file is a plain CSV, not an append-only log and with no rule_version: one row per
(ticker, date), where date is the evaluated session. Re-evaluating the same session (the job
runs hourly) rewrites that row, or removes it if the tag is gone; rows of other sessions
and tickers are never touched. final_status is the row's combine status for that session
(QUALIFIED / DEVELOPING / MONITORED), refreshed whenever the row is rewritten. It has to be CSV,
not JSON: refresh_job.load_prior_names reads every results/*.json and expects the results layout.
"""

import csv
import os

ROC_WARNINGS_FILENAME = "short_bursts_roc_warnings.csv"
FIELDS = ("ticker", "date", "roc_pct", "l1_result", "final_status", "capitulation", "stretch_tier")


def _read(path: str) -> dict[tuple[str, str], dict]:
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {
            (row["ticker"], row["date"]): {name: row.get(name) or "" for name in FIELDS}
            for row in csv.DictReader(f)
            if row.get("ticker") and row.get("date")
        }


def _write(path: str, rows: dict[tuple[str, str], dict]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = f"{path}.tmp"
    with open(temp, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for key in sorted(rows, key=lambda k: (k[1], k[0])):
            writer.writerow(rows[key])
    os.replace(temp, path)


def update_roc_warnings(rows: dict[str, dict], results_dir: str) -> int:
    """Applies one batch's serialized rows ({ticker: row}) to the warnings file and returns
    how many rows the file holds afterwards. A row is kept for a name only while its `capitulation`
    tag is true. Writes only when something changed."""
    path = os.path.join(results_dir, ROC_WARNINGS_FILENAME)
    stored = _read(path)
    current = dict(stored)
    for ticker, row in rows.items():
        session = row.get("evaluated_session")
        if not session:
            continue
        key = (ticker, session)
        if not row.get("capitulation"):
            current.pop(key, None)
            continue
        log = row.get("diagnostics") or {}
        roc = log.get("sb_roc_pct")
        current[key] = {
            "ticker": ticker, "date": session, "roc_pct": "" if roc is None else f"{roc:.4f}",
            "l1_result": row.get("l1_state") or "", "final_status": row.get("status") or "",
            "capitulation": "true", "stretch_tier": log.get("stretch_tier") or "",
        }
    if current != stored:
        _write(path, current)
    return len(current)
