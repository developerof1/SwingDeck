"""Which names get reviewed, what a failure costs, and that nothing is called until live calls are
allowed. Runs on a temporary repo layout with a fake screenshot engine and a fake model."""

import json
import os

import pytest

from ai import contracts, orchestrator

SETUP = "short_bursts"
CONFIG = {
    "behavior": "flag", "live_calls": True, "setups": [SETUP, "not_coached"], "run_tries": 3, "examples": 0,
    "base_url": "https://example.invalid/v1", "primary_model": "test/model", "api_key_env": "TEST_KEY",
    "request": {"temperature": 0, "max_tokens": 100, "timeout_seconds": 1, "retries": 0, "backoff_seconds": 0},
}


def row(ticker, group="primed", session="2026-12-23"):
    return {"ticker": ticker, "ui_group": group, "evaluated_session": session, "status": "SECRET_STATUS"}


@pytest.fixture
def repo(tmp_path):
    for folder in ("watchlists", "results", os.path.join("coaching", SETUP)):
        os.makedirs(tmp_path / folder)
    for name, text in (("preamble.md", "A1"), ("output_format.md", "A3"), (f"{SETUP}/task.md", "A2")):
        (tmp_path / "coaching" / name).write_text(text)
    write_watchlist(tmp_path, "one", [row("AAA"), row("BBB"), row("CCC", group="developing")])
    return tmp_path


def write_watchlist(root, watchlist_id, rows):
    (root / "watchlists" / f"{watchlist_id}.json").write_text(
        json.dumps({"name": watchlist_id, "tickers": [{"ticker": r["ticker"]} for r in rows]})
    )
    (root / "results" / f"{watchlist_id}.json").write_text(json.dumps({"setups": {SETUP: {"results": rows}}}))


class Engine:
    def __init__(self, fail=()):
        self.fail, self.seen = set(fail), []

    def capture(self, ticker, out_dir):
        self.seen.append(ticker)
        if ticker in self.fail:
            raise contracts.ScreenshotError("chart did not load")
        images = {}
        for tf in contracts.TIMEFRAMES:
            images[tf] = os.path.join(out_dir, f"{ticker}_{tf}.png")
            with open(images[tf], "wb") as f:
                f.write(b"png")
        return images


def run(repo, config=CONFIG, engine=None, post=orchestrator.fake_post, **plan_args):
    history = str(repo / "logs" / "history.jsonl")
    names, coachings, reasons = orchestrator.plan(
        config, history_path=history, root=str(repo), coaching_dir=str(repo / "coaching"), **plan_args
    )
    records = orchestrator.review_names(
        names, coachings, config, engine=engine or Engine(), history_path=history,
        dashboard_path=str(repo / "logs" / "dashboard.jsonl"), api_key="k-123", post=post,
    )
    return names, records, reasons


def test_only_primed_names_of_coached_setups_are_reviewed_once_per_session(repo):
    names, records, _ = run(repo)
    assert [n.ticker for n in names] == ["AAA", "BBB"]
    assert [r["kind"] for r in records] == ["verdict", "verdict"]
    assert run(repo)[0] == []

    write_watchlist(repo, "one", [row("AAA", session="2026-12-24")])
    assert [(n.ticker, n.session) for n in run(repo)[0]] == [("AAA", "2026-12-24")]


def test_a_ticker_in_two_watchlists_is_reviewed_once_at_its_newer_session(repo):
    write_watchlist(repo, "two", [row("AAA", session="2026-12-24")])
    names, _, _ = run(repo)
    assert [(n.ticker, n.session) for n in names] == [("AAA", "2026-12-24"), ("BBB", "2026-12-23")]


def test_a_failed_name_is_retried_by_later_runs_three_times_in_all(repo):
    for attempt in (1, 2, 3):
        _, records, _ = run(repo, engine=Engine(fail={"AAA"}))
        failed = [r for r in records if r["kind"] == "error"]
        assert [(r["ticker"], r["error"]["attempt"], r["error"]["reason"]) for r in failed] == [
            ("AAA", attempt, contracts.ERROR_SCREENSHOT)
        ]
    assert run(repo, engine=Engine(fail={"AAA"}))[0] == []


def test_a_model_failure_is_logged_without_the_key_and_the_next_name_still_runs(repo):
    def post(url, headers=None, **kwargs):
        raise RuntimeError("boom with k-123")

    _, records, _ = run(repo, post=post)
    assert [r["error"]["reason"] for r in records] == [contracts.ERROR_API] * 2
    assert "k-123" not in json.dumps(records)


def test_nothing_is_called_until_live_calls_are_allowed(repo):
    engine = Engine()
    names, records, reasons = run(repo, config={**CONFIG, "live_calls": False}, engine=engine)
    assert (names, records, engine.seen) == ([], [], [])
    assert "live_calls is false" in reasons[0]


def test_too_few_real_examples_block_live_calls(repo):
    names, _, reasons = run(repo, config={**CONFIG, "examples": 2})
    assert names == [] and reasons


def test_the_request_carries_nothing_from_the_screening_results(repo):
    bodies = []

    def post(url, **kwargs):
        bodies.append(json.dumps(kwargs))
        return orchestrator.fake_post(url, **kwargs)

    run(repo, post=post)
    assert bodies and not any("SECRET_STATUS" in b or "primed" in b.lower() for b in bodies)


def test_forced_tickers_are_reviewed_whatever_their_status(repo):
    run(repo)
    names, _, _ = run(repo, tickers={"AAA", "CCC"})
    assert [n.ticker for n in names] == ["AAA", "CCC"]


def test_auto_demote_is_refused(repo):
    with pytest.raises(ValueError):
        orchestrator.board_integration.check_behavior("demote")
