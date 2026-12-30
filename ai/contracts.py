"""What the AI layer's parts share: names, the log record format, retention, and the two documents
the dashboard writes. The pipeline (GitHub Actions) and the app both import this, so it needs only
the standard library; PyYAML is imported inside load_config(), which the app never calls.

Logs (on `main`, written only by the pipeline), one JSON object per line, oldest first:
    ai/logs/history.jsonl    append-only, every verdict and every failed attempt
    ai/logs/dashboard.jsonl  what the flyout reads: history after rolling_window()

A record:
    {"schema": 1, "id": ..., "kind": "verdict" | "error", "setup": ..., "ticker": ...,
     "session": "YYYY-MM-DD",          # evaluated_session of the reviewed row
     "status": "primed" | "developing" | "other",  # the row's board group at review time; absent on
                                       # records written before 2026-12-30, which were Primed or forced
     "reviewed_at": "YYYY-MM-DDTHH:MM:SSZ",
     "model": ...,                     # the one that answered; on an error, the last one asked
     "coaching_hash": ...,
     # only when the primary model failed and the backup was asked:
     "primary_error": {"model": ..., "reason": ..., "detail": ...},
     # kind "verdict":
     "captured_at": ..., "result": {the model's JSON, output format of spec A3},
     # kind "error":
     "error": {"reason": "screenshot_error" | "api_error" | "parse_error", "detail": ..., "attempt": 1}}

Documents on the `user-data` branch (written only by the app, through src/user_store.py):
    ai_dismissals.json  {"schema": 1, "dismissed": [record id, ...]}
    ai_feedback.json    {"schema": 1, "entries": [{"entry_id", "setup", "ticker", "session",
                         "ai_verdict", "direction": "up" | "down", "note", "submitted_at"}]}
"""

import json
import os

SCHEMA = 1
TIMEFRAMES = ("weekly", "daily", "4h", "1h")
ROLLING_WINDOW = 3  # verdicts kept on the dashboard per (setup, ticker), spec 2.4

KIND_VERDICT, KIND_ERROR = "verdict", "error"
ERROR_SCREENSHOT, ERROR_API, ERROR_PARSE = "screenshot_error", "api_error", "parse_error"

VERDICTS = ("YES", "NO")
CONFIDENCES = ("high", "medium", "low")
TURN_STAGES = ("oversold_no_decel", "decelerating", "converging", "hooked", "crossed")

AI_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(AI_DIR, "config.yaml")
COACHING_DIR = os.path.join(AI_DIR, "coaching")
# Relative to the repo root, so a test or a dry run can point them somewhere else.
HISTORY_LOG = os.path.join("ai", "logs", "history.jsonl")
DASHBOARD_LOG = os.path.join("ai", "logs", "dashboard.jsonl")

DISMISSALS_PATH = "ai_dismissals.json"
FEEDBACK_PATH = "ai_feedback.json"


class ScreenshotError(Exception):
    """A ticker's four charts could not all be captured."""


class InferenceError(Exception):
    """The model gave no usable verdict. `reason` is ERROR_API or ERROR_PARSE."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def load_config(path: str = CONFIG_PATH) -> dict:
    """The `ai:` block of config.yaml."""
    import yaml

    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)["ai"]


# --- records ---------------------------------------------------------------------------------


def _record(
    kind: str, setup: str, ticker: str, session: str, reviewed_at: str, model: str, coaching_hash: str,
    status: str | None,
) -> dict:
    record = {
        "schema": SCHEMA,
        "id": f"{setup}|{ticker}|{session}|{reviewed_at}",
        "kind": kind,
        "setup": setup,
        "ticker": ticker,
        "session": session,
        "reviewed_at": reviewed_at,
        "model": model,
        "coaching_hash": coaching_hash,
    }
    return {**record, "status": status} if status else record


def verdict_record(
    setup: str, ticker: str, session: str, result: dict, *,
    reviewed_at: str, captured_at: str, model: str, coaching_hash: str, primary_error: dict | None = None,
    status: str | None = None,
) -> dict:
    record = _record(KIND_VERDICT, setup, ticker, session, reviewed_at, model, coaching_hash, status)
    fallback = {"primary_error": primary_error} if primary_error else {}
    return {**record, **fallback, "captured_at": captured_at, "result": result}


def error_record(
    setup: str, ticker: str, session: str, reason: str, detail: str, *,
    reviewed_at: str, attempt: int, model: str, coaching_hash: str, primary_error: dict | None = None,
    status: str | None = None,
) -> dict:
    record = _record(KIND_ERROR, setup, ticker, session, reviewed_at, model, coaching_hash, status)
    fallback = {"primary_error": primary_error} if primary_error else {}
    return {**record, **fallback, "error": {"reason": reason, "detail": detail, "attempt": attempt}}


def read_records(path: str) -> list[dict]:
    """A missing file is an empty log; a damaged line is skipped, so one bad write cannot hide the rest."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().split("\n")  # not splitlines(): model text may hold other line separators
    except FileNotFoundError:
        return []
    records = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and {"id", "kind", "setup", "ticker", "session", "reviewed_at"} <= record.keys():
            records.append(record)
    return records


def append_record(path: str, record: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_records(path: str, records: list[dict]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in records)


def order_key(record: dict) -> tuple[str, str]:
    """Sorts records oldest to newest."""
    return record["session"], record["reviewed_at"]


# --- retention and the review queue ----------------------------------------------------------


def in_review_queue(record: dict, dismissed: set[str] | frozenset = frozenset()) -> bool:
    """A high-conviction entry (starred on the dashboard): a YES at high confidence, until dismissed. The
    model's own `attention` field is logged but does not decide this."""
    return (
        record["kind"] == KIND_VERDICT
        and record["result"].get("verdict") == "YES"
        and record["result"].get("confidence") == "high"
        and record["id"] not in dismissed
    )


def rolling_window(records: list[dict], dismissed: set[str] | frozenset = frozenset()) -> list[dict]:
    """What the dashboard shows, oldest first. Per (setup, ticker): the newest ROLLING_WINDOW verdicts,
    plus any older one still in the review queue. Failed attempts take none of those slots: only the
    latest one is kept, and only while it is newer than every verdict. Running it again on its own
    output changes nothing."""
    by_name: dict[tuple[str, str], list[dict]] = {}
    for record in records:
        by_name.setdefault((record["setup"], record["ticker"]), []).append(record)

    kept = []
    for group in by_name.values():
        group.sort(key=order_key)
        verdicts = [r for r in group if r["kind"] == KIND_VERDICT]
        kept += [r for r in verdicts[:-ROLLING_WINDOW] if in_review_queue(r, dismissed)]
        kept += verdicts[-ROLLING_WINDOW:]
        errors = [r for r in group if r["kind"] == KIND_ERROR]
        if errors and (not verdicts or order_key(errors[-1]) > order_key(verdicts[-1])):
            kept.append(errors[-1])
    kept.sort(key=order_key)
    return kept


# --- user-data documents (pure doc -> doc, for UserStore.update) ------------------------------


def empty_dismissals() -> dict:
    return {"schema": SCHEMA, "dismissed": []}


def dismissed_ids(doc: dict) -> set[str]:
    return set(doc.get("dismissed", []))


def add_dismissal(doc: dict, entry_id: str) -> dict:
    if entry_id in doc.get("dismissed", []):
        return doc
    return {**doc, "dismissed": [*doc.get("dismissed", []), entry_id]}


def empty_feedback() -> dict:
    return {"schema": SCHEMA, "entries": []}


def add_feedback(doc: dict, record: dict, direction: str, note: str, submitted_at: str) -> dict:
    """One submitted thumbs-up or thumbs-down on a verdict record. Idempotent for one submission, so
    UserStore.update() may safely re-run it after a conflict."""
    entry = {
        "entry_id": record["id"],
        "setup": record["setup"],
        "ticker": record["ticker"],
        "session": record["session"],
        "ai_verdict": record["result"].get("verdict"),
        "direction": direction,
        "note": note,
        "submitted_at": submitted_at,
    }
    if entry in doc.get("entries", []):
        return doc
    return {**doc, "entries": [*doc.get("entries", []), entry]}
