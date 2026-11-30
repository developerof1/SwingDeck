"""One-shot full reset (docs/Momentum_Continuation_V2_ChangeNote_Round2_UI_2026-11-30.md):
wipes every stored evaluation and queues every ticker, so each row is rebuilt by the current
chain on the refresh job's normal schedule.

Each stored row is cut back to what identifies the stock (ticker, name, sector, thesis). The
name has to survive because the refresh job reads it back from these rows, and only asks
Tiingo for a few missing names per run. Until its batch runs, a row shows as not evaluated.
Stored errors are cleared. The queue follows the usual reset
(.claude/rules/logic-change-workflow.md): snapshot the night, build a fresh queue, stamp it
with the UTC date.

Pins live on the user-data branch and are neither read nor written here. The log values the
old rows carried stay in git history, which this does not rewrite.

Run from the repo root on an up-to-date checkout, with no refresh run in progress, then
commit results/ and state/:

    python scripts/full_reset.py
"""

import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import scripts.refresh_job as refresh_job  # noqa: E402
from src.watchlist_store import discover_watchlists, load_watchlist  # noqa: E402

KEPT_ROW_KEYS = ("ticker", "name", "sector", "thesis")


def wipe_results(watchlist_id: str) -> Counter:
    """Cuts every row of one watchlist's results file back to KEPT_ROW_KEYS and clears its
    errors. Returns the statuses the wiped rows held."""
    path = refresh_job.results_path(watchlist_id)
    wiped: Counter = Counter()
    if not os.path.exists(path):
        return wiped
    with open(path) as f:
        doc = json.load(f)

    for setup_doc in doc.get("setups", {}).values():
        rows = setup_doc.get("results", [])
        wiped.update(row.get("status") for row in rows)
        setup_doc["results"] = [{key: row[key] for key in KEPT_ROW_KEYS if key in row} for row in rows]
        setup_doc["errors"] = []
        setup_doc["evaluated_session"] = None

    with open(path, "w") as f:
        json.dump(doc, f, indent=2)
    return wiped


def reset_queue(all_tickers: set[str]) -> dict:
    """Snapshots the current night into refresh_status.json and replaces its queue with every
    ticker. The night_key is the UTC date because the Actions runner's date is UTC."""
    queue = refresh_job.load_queue()
    if queue is not None:
        refresh_job.finalize_night(queue)
    fresh = refresh_job.build_fresh_queue(all_tickers, (queue or {}).get("rotation_cursor", 0))
    fresh["night_key"] = datetime.now(timezone.utc).date().isoformat()
    refresh_job.save_queue(fresh)
    return fresh


def full_reset() -> None:
    watchlist_ids = [w["id"] for w in discover_watchlists()]
    all_tickers = {entry["ticker"] for wid in watchlist_ids for entry in load_watchlist(wid).get("tickers", [])}

    for watchlist_id in watchlist_ids:
        wiped = wipe_results(watchlist_id)
        counts = ", ".join(f"{status or 'not evaluated'} {n}" for status, n in sorted(wiped.items(), key=str))
        print(f"Wiped {sum(wiped.values())} row(s) in {watchlist_id}: {counts or 'nothing stored'}")

    queue = reset_queue(all_tickers)
    print(f"Queued {queue['total']} ticker(s) for {queue['night_key']}.")


if __name__ == "__main__":
    full_reset()
