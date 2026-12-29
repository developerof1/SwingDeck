"""The log format, retention and user-data documents every part of the AI layer relies on."""

from ai import contracts


def verdict(session, ticker="AAP", starred=False, setup="short_bursts"):
    return contracts.verdict_record(
        setup, ticker, session, {"verdict": "YES" if starred else "NO", "confidence": "high"},
        reviewed_at=f"{session}T22:00:00Z", captured_at=f"{session}T21:59:00Z", model="m", coaching_hash="h",
    )


def error(session, at="22:00:00", attempt=1):
    return contracts.error_record(
        "short_bursts", "AAP", session, contracts.ERROR_API, "503",
        reviewed_at=f"{session}T{at}Z", attempt=attempt, model="m", coaching_hash="h",
    )


def sessions(records):
    return [r["session"] for r in records]


def test_window_keeps_the_newest_three_verdicts_per_name():
    records = [verdict(f"2026-12-0{n}") for n in (4, 1, 3, 2)] + [verdict("2026-12-01", ticker="ALB")]
    window = contracts.rolling_window(records)
    assert [(r["ticker"], r["session"]) for r in window] == [
        ("ALB", "2026-12-01"), ("AAP", "2026-12-02"), ("AAP", "2026-12-03"), ("AAP", "2026-12-04"),
    ]


def test_an_undismissed_flag_outlives_the_window_until_dismissed():
    flagged = verdict("2026-12-01", starred=True)
    records = [flagged] + [verdict(f"2026-12-0{n}") for n in (2, 3, 4)]
    assert sessions(contracts.rolling_window(records)) == ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
    assert sessions(contracts.rolling_window(records, {flagged["id"]})) == ["2026-12-02", "2026-12-03", "2026-12-04"]


def test_only_a_yes_at_high_confidence_is_starred():
    def queued(answer, confidence, attention):
        record = verdict("2026-12-01")
        record["result"] = {"verdict": answer, "confidence": confidence, "attention": attention}
        return contracts.in_review_queue(record)

    assert queued("YES", "high", False)
    assert not queued("YES", "medium", True) and not queued("YES", "low", True) and not queued("NO", "high", True)


def test_errors_take_no_verdict_slot():
    records = [verdict(f"2026-12-0{n}") for n in (1, 2, 3)] + [error("2026-12-04"), error("2026-12-04", "23:00:00", 2)]
    window = contracts.rolling_window(records)
    assert [r["kind"] for r in window] == ["verdict", "verdict", "verdict", "error"]
    assert window[-1]["error"]["attempt"] == 2


def test_a_later_verdict_clears_the_error():
    records = [error("2026-12-04"), verdict("2026-12-05")]
    assert [r["kind"] for r in contracts.rolling_window(records)] == ["verdict"]


def test_window_is_stable_when_run_again():
    records = [verdict(f"2026-12-0{n}", starred=n == 1) for n in (1, 2, 3, 4, 5)] + [error("2026-12-06")]
    once = contracts.rolling_window(records)
    assert contracts.rolling_window(once) == once


def test_log_round_trip_skips_damaged_lines(tmp_path):
    path = str(tmp_path / "ai" / "logs" / "history.jsonl")
    assert contracts.read_records(path) == []
    contracts.append_record(path, verdict("2026-12-01"))
    with open(path, "a", encoding="utf-8") as f:
        f.write('{"half\n\n{"no": "id"}\n')
    contracts.append_record(path, verdict("2026-12-02"))
    assert sessions(contracts.read_records(path)) == ["2026-12-01", "2026-12-02"]


def test_unicode_line_separators_inside_a_record_do_not_break_it(tmp_path):
    path = str(tmp_path / "history.jsonl")
    record = verdict("2026-12-01")
    record["result"]["rationale"] = "first\u2028second\u2029third\u0085end"
    contracts.append_record(path, record)
    assert contracts.read_records(path) == [record]


def test_user_data_documents_are_idempotent():
    record = verdict("2026-12-01")
    once = contracts.add_dismissal(contracts.empty_dismissals(), record["id"])
    assert contracts.add_dismissal(once, record["id"]) == once
    assert contracts.dismissed_ids(once) == {record["id"]}

    feedback = contracts.add_feedback(contracts.empty_feedback(), record, "down", "still falling", "2026-12-02T10:00Z")
    assert contracts.add_feedback(feedback, record, "down", "still falling", "2026-12-02T10:00Z") == feedback
    assert feedback["entries"][0]["ai_verdict"] == "NO"
