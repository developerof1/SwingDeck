"""Decision Log Framework, Part 1: the Short Bursts L1 gate log (Decision_Log_Framework_SPEC.md). Fixture numbers
are the spec's (G1-G8, F1-F4); the rule-level cases set the derived columns by hand, as the other L1 tests do.
Offline: no Tiingo."""

import json
import os

import pandas as pd
import pytest

from src import decision_log
from src.setups import short_bursts
from src.setups.short_bursts import l1_gate_log
from src.setups.short_bursts.combine import evaluate_short_bursts
from src.setups.short_bursts.gates import ema_support_readings
from src.setups.short_bursts.rules_engine import (
    LOG_GATES,
    evaluate_stock,
    old_pass_new_fail_emas,
    rise_blocked_by_prior_up,
)
from tests.test_short_bursts_l1_r5 import make_case
from tests.test_short_bursts_r3 import bounce, path_b, row_df

GATES = ["weekly_d", "atr_pct", "stretch", "daily_k", "turn", "weekly_macd"]
# one change to the passing base row that fails exactly that gate
BREAKS = {
    "weekly_d": {"sb_wk_d": 60.0},
    "atr_pct": {"sb_atr_pct": 2.0},
    "stretch": {"sb_below_ema21_pct": 3.0},
    "daily_k": {"sb_k": 60.0},  # still the first up day, so the turn holds
    "turn": {"sb_k_prev2": 34.0},  # a second up day
    "weekly_macd": {"sb_macd_h1": -2.0, "sb_macd_h2": -1.0},
}


def record(ticker="XYZ", **changes) -> dict:
    """The L1 decision record of one row (the real chain: L1, L2, combine, then the Setup hook)."""
    result = evaluate_short_bursts(ticker, row_df(**changes))
    (rec,) = l1_gate_log.decision_records(ticker, result)
    return rec


# --- the registry -------------------------------------------------------------------------------------------------

def test_the_l1_gate_list_and_its_order():
    assert list(l1_gate_log.L1_GATE_NAMES) == GATES
    assert decision_log.registered_gates("short_bursts", "L1") == tuple(GATES)
    assert [engine for _log, engine in LOG_GATES] == ["weekly", "atr", "stretch", "daily", "turn", "weekly_macd"]


def test_every_record_lists_every_gate_in_registry_order():
    for changes in ({}, *BREAKS.values()):
        assert list(record(**changes)["gates"]) == GATES


# --- G1-G5 ---------------------------------------------------------------------------------------------------------

def test_g1_all_gates_pass():
    rec = record()
    assert rec["result"] == "PASS" and rec["failed_gates"] == [] and rec["sole_blocker"] is None
    assert all(g["passed"] for g in rec["gates"].values())
    assert (rec["setup_id"], rec["layer"], rec["session_date"], rec["ticker"]) == ("short_bursts", "L1", "2026-11-27", "XYZ")


@pytest.mark.parametrize("gate", GATES)
def test_g2_exactly_one_gate_fails_and_is_the_sole_blocker(gate):
    rec = record(**BREAKS[gate])
    assert rec["result"] == "FAIL"
    assert rec["failed_gates"] == [gate] and rec["sole_blocker"] == gate
    assert [name for name, g in rec["gates"].items() if not g["passed"]] == [gate]


def test_g3_two_gates_fail_both_listed_no_sole_blocker():
    rec = record(**BREAKS["atr_pct"], **BREAKS["daily_k"])
    assert rec["failed_gates"] == ["atr_pct", "daily_k"] and rec["sole_blocker"] is None


def test_g4_the_first_evaluated_gate_and_a_later_gate_both_fail():
    rec = record(**BREAKS["weekly_d"], **BREAKS["weekly_macd"])  # weekly_d runs first, weekly_macd last
    assert rec["failed_gates"] == ["weekly_d", "weekly_macd"] and rec["sole_blocker"] is None
    # every gate behind the failing first one still carries its own real reading
    assert rec["gates"]["atr_pct"] == {"passed": True, "values": {"atr_pct": 4.0}}
    assert rec["gates"]["weekly_macd"]["values"] == {"macd_hist_w1": -2.0, "macd_hist_w2": -1.0, "veto": True}
    everything = record(**{k: v for changes in BREAKS.values() for k, v in changes.items()})
    assert everything["failed_gates"] == GATES and everything["sole_blocker"] is None


def test_g5_a_not_evaluable_name_has_empty_gates_and_is_in_no_gate_count():
    rec = record(sb_wk_bars=29)
    assert rec["result"] == "NOT_EVALUABLE" and rec["gates"] == {}
    assert rec["failed_gates"] == [] and rec["sole_blocker"] is None
    s = decision_log.summarize([rec, record("OK")], "2026-11-27", l1_gate_log.L1_GATE_NAMES)
    assert (s["n_tickers"], s["n_not_evaluable"], s["n_evaluated"], s["n_pass"]) == (2, 1, 1, 1)
    assert all(c == {"n_fail": 0, "n_sole_blocker": 0} for c in s["per_gate"].values())
    assert s["failed_gate_count"] == {"1": 0, "2": 0, "3_plus": 0}


def test_a_name_with_no_completed_session_gets_no_record():
    result = evaluate_short_bursts("XYZ", row_df().iloc[0:0])
    assert l1_gate_log.decision_records("XYZ", result) == []


# --- G6: the summary ------------------------------------------------------------------------------------------------

def three_names():
    return [
        record("AAA"),  # passes
        record("BBB", **BREAKS["weekly_d"]),  # weekly_d alone
        record("CCC", **BREAKS["weekly_d"], **BREAKS["atr_pct"], **BREAKS["turn"]),  # three gates
    ]


def test_g6_per_gate_and_failed_gate_count_match_the_known_outcomes():
    s = decision_log.summarize(three_names(), "2026-11-27", l1_gate_log.L1_GATE_NAMES, run_at="t")
    assert (s["n_tickers"], s["n_not_evaluable"], s["n_evaluated"], s["n_pass"]) == (3, 0, 3, 1)
    assert s["per_gate"] == {
        "weekly_d": {"n_fail": 2, "n_sole_blocker": 1}, "atr_pct": {"n_fail": 1, "n_sole_blocker": 0},
        "stretch": {"n_fail": 0, "n_sole_blocker": 0}, "daily_k": {"n_fail": 0, "n_sole_blocker": 0},
        "turn": {"n_fail": 1, "n_sole_blocker": 0}, "weekly_macd": {"n_fail": 0, "n_sole_blocker": 0},
    }
    assert s["failed_gate_count"] == {"1": 1, "2": 0, "3_plus": 1}
    two = decision_log.summarize([record(**BREAKS["atr_pct"], **BREAKS["daily_k"])], "2026-11-27")
    assert two["failed_gate_count"] == {"1": 0, "2": 1, "3_plus": 0}  # gate names default to the ones in the records


def test_the_summary_is_a_pure_function_over_the_records():
    records = three_names()
    before = json.dumps(records, sort_keys=True)
    one = decision_log.summarize(records, "2026-11-27", l1_gate_log.L1_GATE_NAMES, run_at="t")
    assert one == decision_log.summarize(list(reversed(records)), "2026-11-27", l1_gate_log.L1_GATE_NAMES, run_at="t")
    assert json.dumps(records, sort_keys=True) == before


# --- G7: the session file ---------------------------------------------------------------------------------------------

def read(root, date="2026-11-27"):
    with open(decision_log.session_path(str(root), "short_bursts", "L1", date), encoding="utf-8") as f:
        return json.load(f)


def test_g7_the_same_session_written_twice_leaves_one_record_per_ticker(tmp_path):
    decision_log.write_records(str(tmp_path), three_names(), run_at="run 1")
    decision_log.write_records(str(tmp_path), three_names(), run_at="run 2")
    doc = read(tmp_path)
    assert [r["ticker"] for r in doc["records"]] == ["AAA", "BBB", "CCC"]
    assert doc["summary"]["n_tickers"] == 3 and doc["summary"]["run_at"] == "run 2"  # rewritten, not appended
    assert doc["summary"] == decision_log.summarize(doc["records"], "2026-11-27", l1_gate_log.L1_GATE_NAMES, run_at="run 2")
    assert list(doc)[:2] == ["schema_version", "summary"]  # the summary sits at the top
    assert os.listdir(tmp_path / "short_bursts" / "L1") == ["2026-11-27.json"]  # no temp files left behind


def test_a_rerun_replaces_a_tickers_record_and_other_batches_survive(tmp_path):
    decision_log.write_records(str(tmp_path), [record("AAA"), record("BBB")])  # batch 1
    decision_log.write_records(str(tmp_path), [record("CCC", **BREAKS["turn"])])  # batch 2, same night
    decision_log.write_records(str(tmp_path), [record("AAA", **BREAKS["atr_pct"])])  # AAA evaluated again, now failing
    doc = read(tmp_path)
    assert {r["ticker"]: r["result"] for r in doc["records"]} == {"AAA": "FAIL", "BBB": "PASS", "CCC": "FAIL"}
    assert doc["summary"]["n_tickers"] == 3 and doc["summary"]["n_pass"] == 1


def test_each_session_date_has_its_own_file(tmp_path):
    other = record("DDD")
    other["session_date"] = "2026-11-26"
    written = decision_log.write_records(str(tmp_path), [record("AAA"), other])
    assert sorted(w[2]["session_date"] for w in written) == ["2026-11-26", "2026-11-27"]
    assert [r["ticker"] for r in read(tmp_path)["records"]] == ["AAA"]
    assert [r["ticker"] for r in read(tmp_path, "2026-11-26")["records"]] == ["DDD"]


def test_an_unreadable_session_file_is_replaced_not_fatal(tmp_path):
    path = decision_log.session_path(str(tmp_path), "short_bursts", "L1", "2026-11-27")
    os.makedirs(os.path.dirname(path))
    with open(path, "w") as f:
        f.write("{ not json")
    decision_log.write_records(str(tmp_path), [record("AAA")])
    assert [r["ticker"] for r in read(tmp_path)["records"]] == ["AAA"]


def test_records_and_summary_are_json_safe_and_the_summary_line_prints_the_counts():
    records = three_names()
    json.dumps(records, allow_nan=False)
    s = decision_log.summarize(records, "2026-11-27", l1_gate_log.L1_GATE_NAMES, run_at="t")
    line = decision_log.summary_line("short_bursts", "L1", s)
    assert "\n" not in line and "weekly_d 2 (sole 1)" in line and "1/0/1" in line and "3 ticker(s)" in line


# --- G8: nothing L1 decides has changed -------------------------------------------------------------------------------

LEGACY = {"weekly_d": "weekly", "atr_pct": "atr", "stretch": "stretch", "daily_k": "daily", "turn": "turn", "weekly_macd": "weekly_macd"}


@pytest.mark.parametrize("changes", [{}, *BREAKS.values(), {**BREAKS["weekly_d"], **BREAKS["turn"]}, {"sb_wk_bars": 29}])
def test_g8_the_log_agrees_with_l1_s_own_result_and_fail_reasons(changes):
    df = row_df(**changes)
    result = evaluate_stock("XYZ", df)
    rec = l1_gate_log.decision_records("XYZ", evaluate_short_bursts("XYZ", df))[0]
    assert rec["result"] == result.l1_state
    if result.l1_state == "NOT_EVALUABLE":
        assert rec["gates"] == {} and result.gate_log == {}
    else:
        assert [LEGACY[name] for name in rec["failed_gates"]] == result.diagnostics["fail_reasons"]


def test_the_log_adds_nothing_to_the_stored_row():
    stored = short_bursts.serialize(evaluate_short_bursts("XYZ", row_df()))
    assert "gate_log" not in stored and "gate_log" not in stored["diagnostics"]
    assert "rise_blocked_by_prior_up" not in json.dumps(stored) and "old_pass_new_fail_emas" not in json.dumps(stored)


# --- F1-F4: the two R5 flags ---------------------------------------------------------------------------------------------

def test_f1_the_rise_the_old_rule_counted_is_flagged():
    assert rise_blocked_by_prior_up(22, 19, 18) is True  # K at t-2, t-1, t = 18, 19, 22
    rec = record(sb_k_prev2=18.0, sb_k_prev=19.0, sb_k=22.0)
    assert rec["gates"]["turn"]["values"]["rise_blocked_by_prior_up"] is True
    assert rec["gates"]["turn"]["values"]["daily_turn_type"] == "none" and rec["gates"]["turn"]["passed"] is False


def test_f2_a_first_up_day_is_not_flagged():
    assert rise_blocked_by_prior_up(19, 18, 20) is False  # 20, 18, 19
    rec = record(sb_k_prev2=20.0, sb_k_prev=18.0, sb_k=19.0)
    assert rec["gates"]["turn"]["values"]["rise_blocked_by_prior_up"] is False
    assert rec["gates"]["turn"]["values"]["daily_turn_type"] == "rise" and rec["gates"]["turn"]["passed"] is True


def test_the_rise_flag_edges():
    assert rise_blocked_by_prior_up(20, 20, 18) is False  # flat today
    assert rise_blocked_by_prior_up(22, 19, 19) is False  # flat the day before
    assert rise_blocked_by_prior_up(22.0, 19.0 + 1e-9, 18.0) is True
    assert rise_blocked_by_prior_up(float("nan"), 19, 18) is None and rise_blocked_by_prior_up(22, None, 18) is None


def emas_for(above, low, close, name="daily_ema50"):
    """The note's EMA-flat-at-100 shape, through the real readings, as the flag's input."""
    closes, lows, ema = make_case(above, low, close)
    readings = ema_support_readings(closes, lows, ema)
    return {name: (readings["from_above"], readings["low_dist_pct"], float(100 * (close / 100.0 - 1)))}


def test_f3_close_under_the_ema_passed_the_old_test_and_fails_the_new_one():
    assert old_pass_new_fail_emas(emas_for(True, 98.0, 99.5)) == ["daily_ema50"]


def test_f4_a_proper_bounce_passes_both_and_is_not_listed():
    assert old_pass_new_fail_emas(emas_for(True, 99.0, 101.5)) == []


def test_the_ema_flag_edges():
    assert old_pass_new_fail_emas(emas_for(False, 99.0, 101.0)) == ["daily_ema50"]  # rising from below: old yes, new no
    assert old_pass_new_fail_emas(emas_for(True, 96.9, 101.0)) == ["daily_ema50"]  # fell too far
    assert old_pass_new_fail_emas(emas_for(True, 99.0, 103.0)) == []  # inclusive edge, both pass
    assert old_pass_new_fail_emas(emas_for(True, 99.0, 103.1)) == []  # beyond 3% above: old fails too, so not "old pass"
    assert old_pass_new_fail_emas({"daily_ema50": (None, None, 1.0)}) == ["daily_ema50"]  # no history: old yes, new no
    assert old_pass_new_fail_emas({"daily_ema50": (True, -1.0, None)}) == []  # no close distance: neither passes
    assert old_pass_new_fail_emas({}) == []


def test_the_flags_reach_the_records_and_follow_the_registry_order():
    rec = path_b_record(**bounce("daily_ema50", -0.5, low_dist=-2.0), **bounce("weekly_ema50", 1.0))
    stretch = rec["gates"]["stretch"]["values"]
    assert stretch["old_pass_new_fail_emas"] == ["daily_ema50"] and stretch["ema_proximity_emas"] == ["weekly_ema50"]
    assert stretch["path_a"] is False and stretch["path_b"] is True and rec["gates"]["stretch"]["passed"] is True


def path_b_record(**changes):
    """Path A fails (4.0% below EMA21); the EMA columns decide Path B."""
    result = evaluate_short_bursts("XYZ", row_df(sb_below_ema21_pct=4.0, sb_peak_below_ema21_pct=4.0, **changes))
    return l1_gate_log.decision_records("XYZ", result)[0]


def test_the_stretch_gate_is_the_or_of_its_paths_and_each_path_is_in_values():
    a_only = record(sb_below_ema21_pct=7.0)["gates"]["stretch"]
    assert (a_only["passed"], a_only["values"]["path_a"], a_only["values"]["path_b"]) == (True, True, False)
    neither = path_b_record()["gates"]["stretch"]
    assert (neither["passed"], neither["values"]["path_a"], neither["values"]["path_b"]) == (False, False, False)
    both = record(**bounce("daily_ema50", 1.0))["gates"]["stretch"]
    assert (both["passed"], both["values"]["path_a"], both["values"]["path_b"]) == (True, True, True)
    carried = record(sb_below_ema21_pct=3.0, sb_peak_below_ema21_pct=9.0)["gates"]["stretch"]["values"]
    assert (carried["path_a"], carried["effective_below_ema21_pct"], carried["below_ema21_pct"]) == (True, 9.0, 3.0)


def test_path_b_helper_is_the_engines_own_view():
    # the stretch values agree with what the row itself logs for Path B
    result = evaluate_stock("XYZ", row_df(sb_below_ema21_pct=4.0, sb_peak_below_ema21_pct=4.0, **bounce("daily_ema50", 1.0)))
    assert result.gate_log["stretch"]["values"]["ema_proximity_emas"] == result.diagnostics["ema_proximity_emas"]
    assert result.gate_log["stretch"]["passed"] is result.diagnostics["sb_stretch_gate"]


# --- through the nightly job (only Tiingo is faked) -----------------------------------------------------------------------

def _strip_times(path):
    doc = json.loads(path.read_text())
    for setup_doc in doc["setups"].values():
        setup_doc.pop("generated_at", None)
    return doc


def test_the_job_writes_the_session_file_and_one_summary_line(tmp_path, monkeypatch, capsys):
    from tests.test_short_bursts_job import END, FIXTURE, _fixture_job
    import scripts.refresh_job as refresh_job

    results_dir = _fixture_job(tmp_path, monkeypatch)
    refresh_job.main()
    out = capsys.readouterr().out
    path = results_dir / "decision_log" / "short_bursts" / "L1" / f"{END}.json"
    doc = json.loads(path.read_text())
    assert sorted(r["ticker"] for r in doc["records"]) == sorted(FIXTURE)  # BROKEN never fetched: no record
    stored = {r["ticker"]: r for r in json.loads((results_dir / "fixture.json").read_text())["setups"]["short_bursts"]["results"]}
    for rec in doc["records"]:
        row = stored[rec["ticker"]]
        assert rec["result"] == row["l1_state"] and rec["session_date"] == row["evaluated_session"] == END
        if rec["result"] != "NOT_EVALUABLE":
            assert [LEGACY[g] for g in rec["failed_gates"]] == row["diagnostics"]["fail_reasons"]
    s = doc["summary"]
    assert (s["n_tickers"], s["n_not_evaluable"], s["n_evaluated"], s["n_pass"]) == (8, 2, 6, 3)
    assert out.count("[decision_log] short_bursts L1") == 1 and out.count("[short_bursts] 8 ticker(s)") == 1

    # the same session again (a rerun, or a later night evaluating the same last session): still one record each
    (tmp_path / "state" / "refresh_queue.json").unlink()
    refresh_job.main()
    again = json.loads(path.read_text())
    assert sorted(r["ticker"] for r in again["records"]) == sorted(FIXTURE)
    assert again["records"] == doc["records"] and os.listdir(path.parent) == [f"{END}.json"]


def test_the_log_never_changes_the_stored_rows_or_the_queue(tmp_path, monkeypatch):
    from dataclasses import replace
    from tests.test_short_bursts_job import _fixture_job
    import scripts.refresh_job as refresh_job

    (tmp_path / "on").mkdir()
    results_dir = _fixture_job(tmp_path / "on", monkeypatch)
    refresh_job.main()
    with_log = (_strip_times(results_dir / "fixture.json"), json.loads((tmp_path / "on" / "state" / "refresh_queue.json").read_text()))
    assert (results_dir / "decision_log").is_dir()

    (tmp_path / "off").mkdir()
    registered = refresh_job.list_setups()
    silent = replace(short_bursts.SETUP, decision_records=None)
    monkeypatch.setattr(refresh_job, "list_setups", lambda: [silent if s.id == "short_bursts" else s for s in registered])
    results_off = _fixture_job(tmp_path / "off", monkeypatch)
    monkeypatch.setattr(refresh_job, "list_setups", lambda: [silent if s.id == "short_bursts" else s for s in registered])
    refresh_job.main()
    without_log = (_strip_times(results_off / "fixture.json"), json.loads((tmp_path / "off" / "state" / "refresh_queue.json").read_text()))
    assert not (results_off / "decision_log").exists()
    for _doc, queue in (with_log, without_log):
        queue.pop("last_batch_at", None)
    assert with_log == without_log


def test_a_failing_log_is_reported_and_never_stops_the_batch(tmp_path, monkeypatch, capsys):
    import scripts.refresh_job as refresh_job
    from tests.test_short_bursts_job import FIXTURE, _fixture_job

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    results_dir = _fixture_job(tmp_path, monkeypatch)
    monkeypatch.setattr(decision_log, "write_records", boom)
    refresh_job.main()
    assert "decision log write failed: disk full" in capsys.readouterr().out
    rows = json.loads((results_dir / "fixture.json").read_text())["setups"]["short_bursts"]["results"]
    assert sorted(r["ticker"] for r in rows) == sorted(FIXTURE)
    assert json.loads((tmp_path / "state" / "refresh_queue.json").read_text())["remaining"] == []


def test_a_failing_record_builder_blanks_nothing(tmp_path, monkeypatch, capsys):
    from dataclasses import replace
    import scripts.refresh_job as refresh_job
    from tests.test_short_bursts_job import FIXTURE, _fixture_job

    def boom(ticker, result):
        raise RuntimeError("bad record")

    results_dir = _fixture_job(tmp_path, monkeypatch)
    registered = refresh_job.list_setups()
    broken = replace(short_bursts.SETUP, decision_records=boom)
    monkeypatch.setattr(refresh_job, "list_setups", lambda: [broken if s.id == "short_bursts" else s for s in registered])
    refresh_job.main()
    assert "decision log record for DEEP failed: bad record" in capsys.readouterr().out
    doc = json.loads((results_dir / "fixture.json").read_text())
    assert sorted(r["ticker"] for r in doc["setups"]["short_bursts"]["results"]) == sorted(FIXTURE)
    assert doc["setups"]["short_bursts"]["errors"][0]["ticker"] == "BROKEN" and len(doc["setups"]["short_bursts"]["errors"]) == 1
