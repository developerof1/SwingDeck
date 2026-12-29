"""The two audit logs: history only grows, the dashboard file is rebuilt from it."""

import os

import pytest

from ai import contracts
from ai.pipeline import verdict_logger


def verdict(session, starred=False, ticker="AAP"):
    return contracts.verdict_record(
        "some_setup", ticker, session, {"verdict": "YES" if starred else "NO", "confidence": "high"},
        reviewed_at=f"{session}T22:00:00Z", captured_at=f"{session}T21:59:00Z", model="m", coaching_hash="h",
    )


@pytest.fixture
def paths(tmp_path):
    logs = tmp_path / "ai" / "logs"
    return {"history_path": str(logs / "history.jsonl"), "dashboard_path": str(logs / "dashboard.jsonl")}


def raw(path):
    with open(path, "rb") as f:
        return f.read()


def sessions(path):
    return [r["session"] for r in contracts.read_records(path)]


def test_history_keeps_everything_while_the_dashboard_keeps_the_window(paths):
    before = b""
    for day in range(1, 6):
        verdict_logger.log(verdict(f"2026-12-0{day}"), **paths)
        assert raw(paths["history_path"]).startswith(before)  # appended to, never rewritten
        before = raw(paths["history_path"])
    assert sessions(paths["history_path"]) == [f"2026-12-0{d}" for d in range(1, 6)]
    assert sessions(paths["dashboard_path"]) == ["2026-12-03", "2026-12-04", "2026-12-05"]
    assert sorted(os.listdir(os.path.dirname(paths["history_path"]))) == ["dashboard.jsonl", "history.jsonl"]


def test_a_flag_stays_until_it_is_dismissed(paths):
    flagged = verdict("2026-12-01", starred=True)
    verdict_logger.log(flagged, **paths)
    for day in (2, 3, 4):
        verdict_logger.log(verdict(f"2026-12-0{day}"), **paths)
    assert sessions(paths["dashboard_path"])[0] == "2026-12-01"

    history = raw(paths["history_path"])
    verdict_logger.refresh_dashboard(**paths, dismissed_ids={flagged["id"]})
    assert sessions(paths["dashboard_path"]) == ["2026-12-02", "2026-12-03", "2026-12-04"]
    assert raw(paths["history_path"]) == history

    verdict_logger.log(verdict("2026-12-05"), **paths, dismissed_ids={flagged["id"]})
    assert sessions(paths["dashboard_path"]) == ["2026-12-03", "2026-12-04", "2026-12-05"]


def test_a_cut_off_line_does_not_take_the_next_record_with_it(paths):
    verdict_logger.log(verdict("2026-12-01"), **paths)
    with open(paths["history_path"], "ab") as f:
        f.write(b'{"half')
    verdict_logger.log(verdict("2026-12-02"), **paths)
    assert sessions(paths["history_path"]) == ["2026-12-01", "2026-12-02"]
    assert sessions(paths["dashboard_path"]) == ["2026-12-01", "2026-12-02"]


def test_refresh_with_no_history_writes_an_empty_dashboard(paths):
    verdict_logger.refresh_dashboard(**paths)
    assert raw(paths["dashboard_path"]) == b""
    assert not os.path.exists(paths["history_path"])
