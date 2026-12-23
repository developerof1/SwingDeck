"""Decision Log Framework (Decision_Log_Framework_SPEC.md): one record shape for every setup and layer -
what each gate decided for each name on each completed session. OBSERVATION ONLY: nothing here is read by
any rule, status, tier, score or the dashboard, and a failure while writing it never stops a batch.

A record (schema_version 1):
    setup_id, layer, session_date, ticker
    result        PASS | FAIL | NOT_EVALUABLE   (copied from the layer's own result)
    gates         {gate_name: {"passed": bool, "values": {}}}   (empty for NOT_EVALUABLE)
    failed_gates  [gate names, in registry order]
    sole_blocker  the gate name when exactly one gate failed, else null

Gates come from a registry (`register_layer`): every condition that can make a layer fail has a stable
snake_case name, and adding or removing one touches only the layer's registry entry and its record builder -
nothing in this module. The gates of one record are evaluated independently by the layer (no short-circuit),
so a gate never looks like the bottleneck only because it runs first.

Storage: one file per setup, layer and session date, `<root>/<setup_id>/<layer>/<session_date>.json`, holding
the summary at the top and then the records. The refresh job evaluates a night's tickers in batches over
several hourly runs, and the same completed session again on a rerun, so a write is an UPSERT BY TICKER into
that session's file followed by a full rewrite - one record per ticker, never duplicates, never appended
history - and the summary is recomputed from the records (`summarize`, a pure function). Extension points
(other layers and setups, outcome tracking, AI verdicts) join on (setup_id, layer, session_date, ticker);
none is built.
"""

import json
import os
import tempfile
from datetime import datetime, timezone

SCHEMA_VERSION = 1

PASS = "PASS"
FAIL = "FAIL"
NOT_EVALUABLE = "NOT_EVALUABLE"

DEFAULT_DIRNAME = "decision_log"  # under the job's results dir, so the workflow's `git add results/` carries it

# (setup_id, layer) -> the layer's gate names, in the fixed order used for failed_gates and per_gate.
_REGISTRY: dict[tuple[str, str], tuple[str, ...]] = {}


def register_layer(setup_id: str, layer: str, gate_names) -> None:
    """Declares a layer's gates (stable snake_case names, in the order they are listed in records)."""
    names = tuple(gate_names)
    if len(set(names)) != len(names):
        raise ValueError(f"{setup_id} {layer}: duplicate gate names {names}")
    _REGISTRY[(setup_id, layer)] = names


def registered_gates(setup_id: str, layer: str) -> tuple[str, ...] | None:
    return _REGISTRY.get((setup_id, layer))


def make_record(setup_id: str, layer: str, session_date: str, ticker: str, result: str, gates: dict) -> dict:
    """One record. `gates` maps gate name -> {"passed": bool, "values": dict}, in registry order (empty for a
    NOT_EVALUABLE name). failed_gates keeps that order; sole_blocker is set only when exactly one failed."""
    failed = [name for name, gate in gates.items() if not gate["passed"]]
    return {
        "schema_version": SCHEMA_VERSION,
        "setup_id": setup_id,
        "layer": layer,
        "session_date": session_date,
        "ticker": ticker,
        "result": result,
        "gates": gates,
        "failed_gates": failed,
        "sole_blocker": failed[0] if len(failed) == 1 else None,
    }


def summarize(records: list[dict], session_date: str, gate_names=None, run_at: str | None = None) -> dict:
    """The session summary - a pure function over the records. NOT_EVALUABLE names count in n_tickers and
    n_not_evaluable only, never in a gate count. per_gate lists every gate in `gate_names` (default: the gate
    names found in the records, in first-seen order), so a gate nobody failed shows 0."""
    if gate_names is None:
        seen: dict[str, None] = {}
        for record in records:
            seen.update(dict.fromkeys(record["gates"]))
        gate_names = tuple(seen)
    per_gate = {name: {"n_fail": 0, "n_sole_blocker": 0} for name in gate_names}
    failed_gate_count = {"1": 0, "2": 0, "3_plus": 0}
    n_pass = n_not_evaluable = 0
    for record in records:
        if record["result"] == NOT_EVALUABLE:
            n_not_evaluable += 1
            continue
        if record["result"] == PASS:
            n_pass += 1
        for name in record["failed_gates"]:
            per_gate.setdefault(name, {"n_fail": 0, "n_sole_blocker": 0})["n_fail"] += 1
        if record["sole_blocker"] is not None:
            per_gate.setdefault(record["sole_blocker"], {"n_fail": 0, "n_sole_blocker": 0})["n_sole_blocker"] += 1
        if record["result"] == FAIL:
            count = len(record["failed_gates"])
            if count >= 1:
                failed_gate_count["1" if count == 1 else "2" if count == 2 else "3_plus"] += 1
    return {
        "session_date": session_date,
        "run_at": run_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "n_tickers": len(records),
        "n_not_evaluable": n_not_evaluable,
        "n_evaluated": len(records) - n_not_evaluable,
        "n_pass": n_pass,
        "per_gate": per_gate,
        "failed_gate_count": failed_gate_count,
    }


def summary_line(setup_id: str, layer: str, summary: dict) -> str:
    """The summary as one line of run output."""
    gates = ", ".join(
        f"{name} {counts['n_fail']} (sole {counts['n_sole_blocker']})" for name, counts in summary["per_gate"].items()
    )
    counts = summary["failed_gate_count"]
    return (
        f"[decision_log] {setup_id} {layer} {summary['session_date']}: {summary['n_tickers']} ticker(s), "
        f"{summary['n_not_evaluable']} not evaluable, {summary['n_evaluated']} evaluated, {summary['n_pass']} pass; "
        f"failed gates: {gates}; failed layer on 1/2/3+ gates: {counts['1']}/{counts['2']}/{counts['3_plus']}."
    )


def session_path(root: str, setup_id: str, layer: str, session_date: str) -> str:
    return os.path.join(root, setup_id, layer, f"{session_date}.json")


def _load_records(path: str) -> list[dict]:
    """The records already in a session file; a missing or unreadable file is an empty session."""
    try:
        with open(path, encoding="utf-8") as f:
            return list(json.load(f).get("records", []))
    except (OSError, ValueError, AttributeError, TypeError):
        return []


def _serialize(summary: dict, records: list[dict]) -> str:
    """Summary first, then one record per line (a night is a few hundred names; indenting each would bloat
    a file the repo keeps one of per session). Raises on NaN/Infinity so a non-JSON-safe value is caught."""
    lines = [json.dumps(record, allow_nan=False, separators=(",", ":")) for record in records]
    body = ",\n".join(f"    {line}" for line in lines)
    return (
        "{\n"
        f'  "schema_version": {SCHEMA_VERSION},\n'
        f'  "summary": {json.dumps(summary, allow_nan=False, indent=2).replace(chr(10), chr(10) + "  ")},\n'
        '  "records": [\n'
        f"{body}\n"
        "  ]\n"
        "}\n"
    )


def _write_atomic(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def write_records(root: str, records: list[dict], run_at: str | None = None) -> list[tuple[str, str, dict]]:
    """Upserts `records` into their session files (grouped by setup_id, layer and session_date) and rewrites
    each touched file, summary first. Returns [(setup_id, layer, summary)] for the files written. Every other
    record already in a file is kept as it was; a record for a ticker already in the file replaces it."""
    groups: dict[tuple[str, str, str], dict[str, dict]] = {}
    for record in records:
        key = (record["setup_id"], record["layer"], record["session_date"])
        groups.setdefault(key, {})[record["ticker"]] = record
    written = []
    for (setup_id, layer, session_date), fresh in sorted(groups.items()):
        path = session_path(root, setup_id, layer, session_date)
        merged = {record["ticker"]: record for record in _load_records(path)}
        merged.update(fresh)
        ordered = [merged[ticker] for ticker in sorted(merged)]
        summary = summarize(ordered, session_date, registered_gates(setup_id, layer), run_at)
        _write_atomic(path, _serialize(summary, ordered))
        written.append((setup_id, layer, summary))
    return written
