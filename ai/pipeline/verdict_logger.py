"""Writes the two audit logs (spec 2.4). history.jsonl is only ever appended to, because feedback and outcome
scoring need every record; dashboard.jsonl is derived from it each time, so it can always be rebuilt and a
dismissal takes effect on the next rebuild. The record format and the retention rule are in ai/contracts.py.
"""

import os

from ai import contracts


def _end_last_line(path: str) -> None:
    """After a write that was cut off, the next record must not be glued onto the broken line."""
    try:
        with open(path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            ended = f.read(1) == b"\n"
    except OSError:  # no file yet, or an empty one
        return
    if not ended:
        with open(path, "ab") as f:
            f.write(b"\n")


def log(record: dict, *, history_path: str, dashboard_path: str, dismissed_ids: set[str] = frozenset()) -> None:
    _end_last_line(history_path)
    contracts.append_record(history_path, record)
    refresh_dashboard(history_path=history_path, dashboard_path=dashboard_path, dismissed_ids=dismissed_ids)


def refresh_dashboard(*, history_path: str, dashboard_path: str, dismissed_ids: set[str] = frozenset()) -> None:
    window = contracts.rolling_window(contracts.read_records(history_path), dismissed_ids)
    # Swapped in whole, so a killed job cannot leave the app a half-written dashboard.
    partial = f"{dashboard_path}.tmp"
    contracts.write_records(partial, window)
    os.replace(partial, dashboard_path)
