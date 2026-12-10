"""results/short_bursts_events.csv - one row per episode (ticker + arm date), updated in place as the
episode moves (ARMED -> CONFIRMED -> COMPLETED / INVALIDATED / LAPSED, or ARMED -> EXPIRED). It is a
plain file, not an append-only log, and carries no rule_version: the purpose is to let a person review
live cases against it and revise the thresholds (change note 2026-12-09, "Files and logging").

Columns: ticker, arm_date, arm_tier, fire_date, window_day_of_fire, capitulation_in_window,
qqq_weak (the regime the conviction was graded on, so only once the name has fired), conviction,
l2_state and status (the latest), end_date (the session the episode ended; blank while it is
running) and sessions_fire_to_end.

Rows are only touched while their episode is live (the row's own diagnostics carry the arm date).
A running row whose episode is no longer the ticker's live one has aged out between two runs: it is
closed - LAPSED if it had fired, EXPIRED if not - with the end date counted on the NYSE calendar from
the fire (or arm) date. It has to be CSV, not JSON: refresh_job.load_prior_names reads every
results/*.json and expects the results layout.
"""

import csv
import os
from datetime import date, timedelta

from src.nyse_calendar import is_trading_day
from src.setups.short_bursts.combine import STATUS_MONITORED
from src.setups.short_bursts.gates import SB_L2_WINDOW_SESSIONS, SB_ROW_VALID_SESSIONS
from src.setups.short_bursts.l2 import L2_EXPIRED, L2_LAPSED

EVENTS_FILENAME = "short_bursts_events.csv"
FIELDS = (
    "ticker", "arm_date", "arm_tier", "fire_date", "window_day_of_fire", "capitulation_in_window",
    "qqq_weak", "conviction", "l2_state", "status", "end_date", "sessions_fire_to_end",
)


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _read(path: str) -> dict[tuple[str, str], dict]:
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {
            (row["ticker"], row["arm_date"]): {name: row.get(name) or "" for name in FIELDS}
            for row in csv.DictReader(f)
            if row.get("ticker") and row.get("arm_date")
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


def _add_sessions(start: str, count: int) -> str:
    """The NYSE trading day `count` sessions after ISO date `start`."""
    day = date.fromisoformat(start)
    while count > 0:
        day += timedelta(days=1)
        if is_trading_day(day):
            count -= 1
    return day.isoformat()


def _episode_row(ticker: str, row: dict) -> dict:
    log = row.get("diagnostics") or {}
    fired = bool(log.get("sb_fire_date"))
    return {
        "ticker": ticker,
        "arm_date": _text(log.get("sb_arm_date")),
        "arm_tier": _text(log.get("sb_arm_tier")),
        "fire_date": _text(log.get("sb_fire_date")),
        "window_day_of_fire": _text(log.get("sb_window_day_of_fire")),
        "capitulation_in_window": _text(log.get("sb_capitulation_in_window")),
        "qqq_weak": _text(log.get("sb_qqq_weak")) if fired else "",
        "conviction": _text(log.get("sb_conviction")),
        "l2_state": _text(log.get("sb_l2_state")),
        "status": _text(row.get("status")),
        "end_date": _text(log.get("sb_end_date")),
        "sessions_fire_to_end": _text(log.get("sb_sessions_fire_to_end")),
    }


def _aged_out(stored: dict) -> dict:
    """A running episode that the latest run no longer sees as live: its board life or window is
    over. The end is counted from the fire day (LAPSED) or the arm day (EXPIRED)."""
    closed = dict(stored)
    if stored["fire_date"]:
        closed.update(
            l2_state=L2_LAPSED, end_date=_add_sessions(stored["fire_date"], SB_ROW_VALID_SESSIONS + 1),
            sessions_fire_to_end=str(SB_ROW_VALID_SESSIONS + 1),
        )
    else:
        closed.update(l2_state=L2_EXPIRED, end_date=_add_sessions(stored["arm_date"], SB_L2_WINDOW_SESSIONS + 1))
    closed["status"] = STATUS_MONITORED
    return closed


def update_events(rows: dict[str, dict], results_dir: str) -> int:
    """Applies one batch's serialized rows ({ticker: row}) to the events file and returns how many
    episode rows it holds afterwards. Writes only when something changed."""
    path = os.path.join(results_dir, EVENTS_FILENAME)
    stored = _read(path)
    current = dict(stored)
    for ticker, row in rows.items():
        if not row.get("evaluated_session"):
            continue
        arm = (row.get("diagnostics") or {}).get("sb_arm_date")
        for key, old in stored.items():  # this ticker's running episodes that are no longer live
            if key[0] == ticker and not old["end_date"] and key[1] != arm:
                current[key] = _aged_out(old)
        if arm:
            current[(ticker, arm)] = _episode_row(ticker, row)
    if current != stored:
        _write(path, current)
    return len(current)
