"""Reviews every name in the configured board groups (Primed, then Developing) that has no verdict yet for
its session (spec 2.6): four chart screenshots, the primary model and, only if every try of it fails, the backup, then one log line. Runs
after the hourly refresh job; it only reads results/ and writes ai/logs/, so nothing here can change or
delay a screening result.

    python -m ai.orchestrator --pending                 how many names would be reviewed now
    python -m ai.orchestrator                           review them
    python -m ai.orchestrator --tickers AAP,ALB         review these again, whatever their status
    python -m ai.orchestrator --dry-run --log-dir DIR   real screenshots, a fake model, logs in DIR

A failed name is left for the next hourly run, up to `run_tries` runs per (setup, ticker, session). So are
the names not started within `run_minutes`.
"""

import argparse
import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from ai import contracts
from ai.pipeline import board_integration, inference, verdict_logger
from src.status_groups import normalize_group
from src.user_store import USER_DATA_BRANCH
from src.watchlist_store import discover_watchlists

ROOT = os.path.dirname(contracts.AI_DIR)
# The workflow maps each configured secret onto these; locally the configured name also works.
KEY_ENV = {"primary": "AI_API_KEY", "backup": "AI_BACKUP_API_KEY"}


@dataclass(frozen=True)
class Name:
    setup: str
    ticker: str
    session: str
    attempt: int = 1
    status: str = ""  # the row's board group when picked: primed, developing or other (Monitored)


def active_setups(config: dict, coaching_dir: str = contracts.COACHING_DIR) -> list[str]:
    return [s for s in config.get("setups", []) if os.path.isfile(os.path.join(coaching_dir, s, "task.md"))]


def screened_rows(setup_ids: list[str], root: str = ROOT) -> dict[tuple[str, str], dict]:
    """(setup, ticker) -> its stored row, across every watchlist. A ticker in two watchlists keeps the
    row with the newer session."""
    rows: dict[tuple[str, str], dict] = {}
    for watchlist in discover_watchlists(os.path.join(root, "watchlists")):
        try:
            with open(os.path.join(root, "results", f"{watchlist['id']}.json"), encoding="utf-8") as f:
                setups_doc = json.load(f)["setups"]
        except (OSError, ValueError, KeyError) as exc:
            print(f"Skipping results for {watchlist['id']}: {type(exc).__name__}")
            continue
        for setup_id in setup_ids:
            for row in setups_doc.get(setup_id, {}).get("results", []):
                if not row.get("evaluated_session"):
                    continue
                key = (setup_id, row["ticker"])
                if key not in rows or row["evaluated_session"] > rows[key]["evaluated_session"]:
                    rows[key] = row
    return rows


def pending_names(
    rows: dict[tuple[str, str], dict], history: list[dict], run_tries: int, groups: list[str],
    forced: set[str] | None = None,
) -> list[Name]:
    """Names in `groups` with no verdict for their session and tries left, in the order of `groups`.
    `forced` (upper-case tickers) replaces the conditions: exactly those names, whatever their status
    or history."""
    done: set[tuple[str, str, str]] = set()
    failures: dict[tuple[str, str, str], int] = {}
    for record in history:
        key = (record["setup"], record["ticker"], record["session"])
        if record["kind"] == contracts.KIND_VERDICT:
            done.add(key)
        else:
            failures[key] = failures.get(key, 0) + 1

    names = []
    for (setup_id, ticker), row in sorted(rows.items()):
        key = (setup_id, ticker, row["evaluated_session"])
        status = normalize_group(row.get("ui_group"))
        if forced is not None:
            if ticker.upper() not in forced:
                continue
        elif status not in groups or key in done or failures.get(key, 0) >= run_tries:
            continue
        names.append(Name(*key, attempt=failures.get(key, 0) + 1, status=status))
    return names


def plan(
    config: dict, *, history_path: str, root: str = ROOT, coaching_dir: str = contracts.COACHING_DIR,
    tickers: set[str] | None = None, dry_run: bool = False,
) -> tuple[list[Name], dict, list[str]]:
    """(names to review now, coaching by setup, why anything waiting is not being reviewed). Without
    `dry_run`, a setup is reviewed only when live calls are on and its coaching has no blockers."""
    setup_ids = active_setups(config, coaching_dir)
    history = contracts.read_records(history_path)
    groups = config["groups"]
    waiting = pending_names(screened_rows(setup_ids, root), history, config["run_tries"], groups, tickers)

    names, coachings, reasons = [], {}, []
    for setup_id in setup_ids:
        mine = [n for n in waiting if n.setup == setup_id]
        if not mine:
            continue
        coaching = inference.load_coaching(setup_id, config["examples"], coaching_dir)
        blockers = [] if dry_run else list(coaching.blockers)
        if not dry_run and not config.get("live_calls"):
            blockers.insert(0, "live_calls is false in ai/config.yaml")
        if blockers:
            reasons.append(f"{setup_id}: {len(mine)} name(s) waiting - " + "; ".join(blockers))
            continue
        coachings[setup_id] = coaching
        names += mine
    # Across setups too, so a run that ends early has spent its time on the first group.
    names.sort(key=lambda n: groups.index(n.status) if n.status in groups else len(groups))
    return names, coachings, reasons


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ask_models(
    name: Name, images: dict, coaching, config: dict, api_keys: dict, pacers: dict, calls: dict
) -> tuple[dict, str, dict | None]:
    """(verdict, the model that gave it, why the primary did not). The backup is asked only after every try
    of the primary has failed. When neither answers, the InferenceError raised is the last one and carries
    `model` and `primary_error`."""
    primary, backup = config["primary"], config.get("backup")

    def ask(slot: str, model: dict) -> dict:
        return inference.review(
            name.ticker, images, coaching, model, api_keys[slot], pacer=pacers.get(slot), **calls
        )

    try:
        return ask("primary", primary), primary["model"], None
    except contracts.InferenceError as exc:
        if not backup:
            raise
        failed = {"model": primary["model"], "reason": exc.reason, "detail": exc.detail[:300]}
    print(f"::warning::{primary['model']} failed for {name.ticker} ({failed['reason']}); asking {backup['model']}")
    try:
        return ask("backup", backup), backup["model"], failed
    except Exception as exc:  # noqa: BLE001 - the record must still say that the primary failed first
        exc.model, exc.primary_error = backup["model"], failed
        raise


def review_names(
    names: list[Name], coachings: dict, config: dict, *, engine, history_path: str, dashboard_path: str,
    api_keys: dict, dismissed: set[str] = frozenset(), post=None, client=None, sleep=None, clock=time.monotonic,
) -> list[dict]:
    """One name at a time, each logged as soon as it is decided, so a cancelled run keeps what it did.
    No failure of one name stops the next. `post`, `client` and `sleep` stand in for the network and the
    clock in tests and dry runs."""
    records = []
    calls = {k: v for k, v in (("post", post), ("client", client), ("sleep", sleep)) if v is not None}
    pacers = {
        slot: inference.Pacer(model["min_seconds_between_requests"], sleep=sleep or time.sleep, clock=clock)
        for slot, model in (("primary", config["primary"]), ("backup", config.get("backup")))
        if model and model.get("min_seconds_between_requests")
    }
    started = clock()
    for number, name in enumerate(names):
        if clock() - started > config["run_minutes"] * 60:
            left = ", ".join(n.ticker for n in names[number:])
            print(f"::notice::Time for this run is used up; left for a later run: {left}")
            break
        coaching = coachings[name.setup]
        common = {"coaching_hash": coaching.hash}
        reason = contracts.ERROR_SCREENSHOT
        try:
            with tempfile.TemporaryDirectory(prefix="sd-ai-") as shots:  # screenshots are never kept
                images = engine.capture(name.ticker, shots)
                captured_at = _now()
                reason = contracts.ERROR_API
                result, model, primary_error = _ask_models(
                    name, images, coaching, config, api_keys, pacers, calls
                )
            record = contracts.verdict_record(
                name.setup, name.ticker, name.session, result,
                reviewed_at=_now(), captured_at=captured_at, model=model, primary_error=primary_error,
                status=name.status, **common,
            )
            print(f"{name.setup} {name.ticker} {name.session}: {result['verdict']} ({model})")
        except Exception as exc:  # noqa: BLE001 - one name's failure must not cost the others
            if isinstance(exc, contracts.InferenceError):
                reason, detail = exc.reason, exc.detail
            else:
                detail = f"{type(exc).__name__}: {exc}"
            for key in api_keys.values():
                if key:
                    detail = detail.replace(key, "[key]")
            record = contracts.error_record(
                name.setup, name.ticker, name.session, reason, detail[:300],
                reviewed_at=_now(), attempt=name.attempt, model=getattr(exc, "model", config["primary"]["model"]),
                primary_error=getattr(exc, "primary_error", None), status=name.status, **common,
            )
            print(f"::warning::AI review of {name.ticker} failed ({reason}, try {name.attempt})")
        verdict_logger.log(record, history_path=history_path, dashboard_path=dashboard_path, dismissed_ids=dismissed)
        records.append(record)
    return records


def load_dismissed(root: str = ROOT) -> set[str]:
    """The app's dismissals from the user-data branch. Unreadable means none are known, which only
    keeps more on the dashboard."""
    try:
        subprocess.run(
            ["git", "fetch", "--quiet", "origin", USER_DATA_BRANCH], cwd=root, check=True, capture_output=True, timeout=60
        )
        shown = subprocess.run(
            ["git", "show", f"FETCH_HEAD:{contracts.DISMISSALS_PATH}"], cwd=root, capture_output=True, timeout=60
        )
        if shown.returncode != 0:
            return set()  # nothing has been dismissed yet
        return contracts.dismissed_ids(json.loads(shown.stdout.decode("utf-8")))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"Dismissals not read ({type(exc).__name__}); keeping every flagged verdict.")
        return set()


def _asked_ticker(request: dict) -> str:
    before, after = inference.TICKER_ASK.split("{ticker}")
    for part in request["messages"][-1]["content"]:
        text = part.get("text", "")
        if text.startswith(before) and text.endswith(after):
            return text[len(before):len(text) - len(after)]
    raise ValueError("the request names no ticker")


def fake_post(url: str, **kwargs):
    """Stands in for the model in a dry run: a fixed, valid NO for whichever ticker was asked about."""
    result = {
        "ticker": _asked_ticker(kwargs["json"]), "verdict": "NO", "confidence": "low", "attention": False,
        "turn_stage": "oversold_no_decel",
        "exhaustion_signals": {"daily": "dry run", "4h": "dry run"},
        "strongest_signal": "dry run", "rationale": "Dry run: no model was called.",
        "timeframe_reads": {tf: "dry run" for tf in contracts.TIMEFRAMES},
    }
    body = {"choices": [{"message": {"content": json.dumps(result)}, "finish_reason": "stop"}]}

    class Reply:
        status_code = 200
        text = json.dumps(body)

        def json(self):
            return body

    return Reply()


def _github_output(**values) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.writelines(f"{key}={value}\n" for key, value in values.items())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pending", action="store_true", help="only report what would be reviewed")
    parser.add_argument("--tickers", default="", help="comma-separated tickers to review again, whatever their status")
    parser.add_argument("--dry-run", action="store_true", help="real screenshots, no model call")
    parser.add_argument("--log-dir", help="where a dry run writes its logs")
    args = parser.parse_args(argv)
    if args.dry_run and not args.log_dir and not args.pending:
        parser.error("--dry-run needs --log-dir, so it never writes to the real logs")

    config = contracts.load_config()
    board_integration.check_behavior(config["behavior"])
    if args.dry_run and args.log_dir:
        history_path = os.path.join(args.log_dir, "history.jsonl")
        dashboard_path = os.path.join(args.log_dir, "dashboard.jsonl")
    else:
        history_path = os.path.join(ROOT, contracts.HISTORY_LOG)
        dashboard_path = os.path.join(ROOT, contracts.DASHBOARD_LOG)
    tickers = {t.strip().upper() for t in args.tickers.split(",") if t.strip()} or None

    names, coachings, reasons = plan(config, history_path=history_path, tickers=tickers, dry_run=args.dry_run)
    for reason in reasons:
        print(reason)
    print(f"{len(names)} name(s) to review" + (": " + ", ".join(n.ticker for n in names) if names else ""))
    backup = config.get("backup")
    _github_output(
        count=len(names), key_name=config["primary"]["api_key_env"],
        backup_key_name=backup["api_key_env"] if backup else "",
    )
    if args.pending or not names:
        return 0

    if args.dry_run:  # the fake model stands in for the primary only, with nothing to wait for
        config = {**config, "backup": None, "primary": {
            **config["primary"], "api": "openai", "min_seconds_between_requests": 0,
        }}
        api_keys = {"primary": "dry-run"}
    else:
        api_keys, missing = {}, []
        for slot, env in KEY_ENV.items():
            model = config.get(slot)
            if not model:
                continue
            api_keys[slot] = (os.environ.get(env) or os.environ.get(model["api_key_env"]) or "").strip()
            if not api_keys[slot]:
                missing.append(model["api_key_env"])
        if missing:
            # Nothing is logged: a missing secret is a setup mistake and must not use up any name's tries.
            print(f"::error::Empty or missing secret: {', '.join(missing)}; no name was reviewed.")
            return 1

    from ai.pipeline.screenshot_engine import ScreenshotEngine  # needs Playwright, which --pending does not

    dismissed = set() if args.dry_run else load_dismissed()
    with ScreenshotEngine(config["bars"]) as engine:
        review_names(
            names, coachings, config, engine=engine, history_path=history_path, dashboard_path=dashboard_path,
            api_keys=api_keys, dismissed=dismissed, post=fake_post if args.dry_run else None,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
