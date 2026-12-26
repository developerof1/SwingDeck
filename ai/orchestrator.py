"""Reviews every Primed name that has no verdict yet for its session (spec 2.6): four chart
screenshots, one model call, one log line. Runs after the hourly refresh job; it only reads
results/ and writes ai/logs/, so nothing here can change or delay a screening result.

    python -m ai.orchestrator --pending                 how many names would be reviewed now
    python -m ai.orchestrator                           review them
    python -m ai.orchestrator --tickers AAP,ALB         review these again, Primed or not
    python -m ai.orchestrator --dry-run --log-dir DIR   real screenshots, a fake model, logs in DIR

A failed name is left for the next hourly run, up to `run_tries` runs per (setup, ticker, session).
"""

import argparse
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone

from ai import contracts
from ai.pipeline import board_integration, inference, verdict_logger
from src.status_groups import GROUP_PRIMED, normalize_group
from src.user_store import USER_DATA_BRANCH
from src.watchlist_store import discover_watchlists

ROOT = os.path.dirname(contracts.AI_DIR)
KEY_ENV = "AI_API_KEY"  # the workflow maps the configured secret onto this; locally the configured name also works


@dataclass(frozen=True)
class Name:
    setup: str
    ticker: str
    session: str
    attempt: int = 1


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
    rows: dict[tuple[str, str], dict], history: list[dict], run_tries: int, forced: set[str] | None = None
) -> list[Name]:
    """Primed names with no verdict for their session and tries left. `forced` (upper-case tickers)
    replaces both conditions: exactly those names, whatever their status or history."""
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
        if forced is not None:
            if ticker.upper() not in forced:
                continue
        elif normalize_group(row.get("ui_group")) != GROUP_PRIMED or key in done or failures.get(key, 0) >= run_tries:
            continue
        names.append(Name(*key, attempt=failures.get(key, 0) + 1))
    return names


def plan(
    config: dict, *, history_path: str, root: str = ROOT, coaching_dir: str = contracts.COACHING_DIR,
    tickers: set[str] | None = None, dry_run: bool = False,
) -> tuple[list[Name], dict, list[str]]:
    """(names to review now, coaching by setup, why anything waiting is not being reviewed). Without
    `dry_run`, a setup is reviewed only when live calls are on and its coaching has no blockers."""
    setup_ids = active_setups(config, coaching_dir)
    history = contracts.read_records(history_path)
    waiting = pending_names(screened_rows(setup_ids, root), history, config["run_tries"], tickers)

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
    return names, coachings, reasons


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def review_names(
    names: list[Name], coachings: dict, config: dict, *, engine, history_path: str, dashboard_path: str,
    api_key: str, dismissed: set[str] = frozenset(), post=None,
) -> list[dict]:
    """One name at a time, each logged as soon as it is decided, so a cancelled run keeps what it did.
    No failure of one name stops the next."""
    records = []
    call = {} if post is None else {"post": post}
    for name in names:
        coaching = coachings[name.setup]
        common = {"model": config["primary_model"], "coaching_hash": coaching.hash}
        reason = contracts.ERROR_SCREENSHOT
        try:
            with tempfile.TemporaryDirectory(prefix="sd-ai-") as shots:  # screenshots are never kept
                images = engine.capture(name.ticker, shots)
                captured_at = _now()
                reason = contracts.ERROR_API
                result = inference.review(name.ticker, images, coaching, config, api_key, **call)
            record = contracts.verdict_record(
                name.setup, name.ticker, name.session, result,
                reviewed_at=_now(), captured_at=captured_at, **common,
            )
            print(f"{name.setup} {name.ticker} {name.session}: {result['verdict']}")
        except Exception as exc:  # noqa: BLE001 - one name's failure must not cost the others
            if isinstance(exc, contracts.InferenceError):
                reason, detail = exc.reason, exc.detail
            else:
                detail = f"{type(exc).__name__}: {exc}"
            if api_key:
                detail = detail.replace(api_key, "[key]")
            record = contracts.error_record(
                name.setup, name.ticker, name.session, reason, detail[:300],
                reviewed_at=_now(), attempt=name.attempt, **common,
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
        "exhaustion_signals": {
            "volume": "no change", "candle_structure": "dry run", "range": "stable", "macd": "flattening",
            "divergence": "none",
        },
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
    parser.add_argument("--tickers", default="", help="comma-separated tickers to review again, Primed or not")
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
    _github_output(count=len(names), key_name=config["api_key_env"])
    if args.pending or not names:
        return 0

    api_key = "dry-run" if args.dry_run else (
        os.environ.get(KEY_ENV) or os.environ.get(config["api_key_env"]) or ""
    ).strip()
    if not api_key:
        # Nothing is logged: a missing secret is a setup mistake and must not use up any name's tries.
        print(f"::error::The secret {config['api_key_env']} is empty or missing; no name was reviewed.")
        return 1

    from ai.pipeline.screenshot_engine import ScreenshotEngine  # needs Playwright, which --pending does not

    dismissed = set() if args.dry_run else load_dismissed()
    with ScreenshotEngine(config["bars"]) as engine:
        review_names(
            names, coachings, config, engine=engine, history_path=history_path, dashboard_path=dashboard_path,
            api_key=api_key, dismissed=dismissed, post=fake_post if args.dry_run else None,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
