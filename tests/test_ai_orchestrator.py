"""Which names get reviewed, what a failure costs, and that nothing is called until live calls are
allowed. Runs on a temporary repo layout with a fake screenshot engine and a fake model."""

import json
import os

import pytest

from ai import contracts, orchestrator

SETUP = "short_bursts"
PRIMARY = {
    "api": "openai", "model": "test/model", "base_url": "https://example.invalid/v1", "api_key_env": "TEST_KEY",
    "temperature": 0, "max_tokens": 100, "timeout_seconds": 1, "retries": 0, "backoff_seconds": 0,
}
BACKUP = {
    "api": "openai", "model": "test/backup", "base_url": "https://backup.invalid/v1",
    "api_key_env": "TEST_BACKUP_KEY", "temperature": 0, "max_tokens": 100, "timeout_seconds": 1, "retries": 0,
    "backoff_seconds": 0,
}
CONFIG = {
    "behavior": "flag", "live_calls": True, "setups": [SETUP, "not_coached"], "run_tries": 3, "examples": 0,
    "groups": ["primed", "developing"],
    "primary": PRIMARY, "backup": None, "run_minutes": 18,
}


def row(ticker, group="primed", session="2026-12-23"):
    return {"ticker": ticker, "ui_group": group, "evaluated_session": session, "status": "SECRET_STATUS"}


@pytest.fixture
def repo(tmp_path):
    for folder in ("watchlists", "results", os.path.join("coaching", SETUP)):
        os.makedirs(tmp_path / folder)
    for name, text in (("preamble.md", "A1"), ("output_format.md", "A3"), (f"{SETUP}/task.md", "A2")):
        (tmp_path / "coaching" / name).write_text(text)
    write_watchlist(tmp_path, "one", [row("AAA"), row("BBB"), row("CCC", group="other")])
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


def run(repo, config=CONFIG, engine=None, post=orchestrator.fake_post, timing=None, **plan_args):
    history = str(repo / "logs" / "history.jsonl")
    names, coachings, reasons = orchestrator.plan(
        config, history_path=history, root=str(repo), coaching_dir=str(repo / "coaching"), **plan_args
    )
    records = orchestrator.review_names(
        names, coachings, config, engine=engine or Engine(), history_path=history,
        dashboard_path=str(repo / "logs" / "dashboard.jsonl"),
        api_keys={"primary": "k-123", "backup": "k-456"}, post=post, **(timing or {}),
    )
    return names, records, reasons


def test_only_listed_groups_of_coached_setups_are_reviewed_once_per_session(repo):
    names, records, _ = run(repo)
    assert [n.ticker for n in names] == ["AAA", "BBB"]
    assert [r["kind"] for r in records] == ["verdict", "verdict"]
    assert run(repo)[0] == []

    write_watchlist(repo, "one", [row("AAA", session="2026-12-24")])
    assert [(n.ticker, n.session) for n in run(repo)[0]] == [("AAA", "2026-12-24")]


def test_primed_goes_before_developing_and_each_record_says_which(repo):
    write_watchlist(repo, "one", [row("AAA", group="developing"), row("BBB"), row("CCC", group="other")])
    names, records, _ = run(repo)
    assert [n.ticker for n in names] == ["BBB", "AAA"]
    assert [(r["ticker"], r["status"]) for r in records] == [("BBB", "primed"), ("AAA", "developing")]

    write_watchlist(repo, "one", [row("AAA", session="2026-12-24")])  # now Primed: reviewed again
    assert [(r["ticker"], r["status"]) for r in run(repo)[1]] == [("AAA", "primed")]


def test_a_group_left_out_of_the_config_is_not_reviewed(repo):
    write_watchlist(repo, "one", [row("AAA", group="developing"), row("BBB")])
    assert [n.ticker for n in run(repo, config={**CONFIG, "groups": ["primed"]})[0]] == ["BBB"]


def test_a_failed_review_records_the_status_too(repo):
    write_watchlist(repo, "one", [row("AAA", group="developing")])
    _, records, _ = run(repo, engine=Engine(fail={"AAA"}))
    assert [(r["kind"], r["status"]) for r in records] == [("error", "developing")]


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


# --- primary and backup -----------------------------------------------------------------------


def models_post(down=(), asked=None):
    """A fake network for both models; the hosts named in `down` answer 503."""
    def post(url, **kwargs):
        if asked is not None:
            asked.append((kwargs["json"]["model"], kwargs["headers"]["Authorization"]))
        if any(host in url for host in down):
            class Busy:
                status_code, text = 503, '[{"error": {"code": 503, "message": "high demand k-123"}}]'

            return Busy()
        return orchestrator.fake_post(url, **kwargs)

    return post


def test_the_backup_is_not_asked_when_the_primary_answers(repo):
    asked = []
    _, records, _ = run(repo, config={**CONFIG, "backup": BACKUP}, post=models_post(asked=asked))
    assert [model for model, _ in asked] == ["test/model"] * 2
    assert [r["model"] for r in records] == ["test/model"] * 2
    assert not any("primary_error" in r for r in records)


def test_the_backup_is_asked_only_after_every_primary_try(repo):
    asked, waits = [], []
    config = {**CONFIG, "backup": BACKUP, "primary": {**PRIMARY, "retries": 2}}
    _, records, _ = run(
        repo, config=config, post=models_post(down=["example.invalid"], asked=asked), timing={"sleep": waits.append}
    )
    one_name = [("test/model", "Bearer k-123")] * 3 + [("test/backup", "Bearer k-456")]
    assert asked == one_name * 2  # the next name starts with the primary again
    assert [(r["kind"], r["model"]) for r in records] == [("verdict", "test/backup")] * 2
    failed = records[0]["primary_error"]
    assert (failed["model"], failed["reason"]) == ("test/model", contracts.ERROR_API)
    assert "503 high demand" in failed["detail"] and "k-123" not in json.dumps(records)


def test_when_both_fail_the_name_uses_one_try_and_both_are_on_record(repo):
    config = {**CONFIG, "backup": BACKUP}
    _, records, _ = run(repo, config=config, post=models_post(down=["example.invalid", "backup.invalid"]))
    first = records[0]
    assert (first["kind"], first["model"], first["error"]["attempt"]) == ("error", "test/backup", 1)
    assert first["primary_error"]["model"] == "test/model"
    assert [n.attempt for n in run(repo, config=config)[0]] == [2, 2]


def test_no_new_name_is_started_after_the_run_time_is_used_up(repo, capsys):
    now = iter([0, 0, 19 * 60])
    names, records, _ = run(repo, timing={"clock": lambda: next(now)})
    assert [n.ticker for n in names] == ["AAA", "BBB"] and [r["ticker"] for r in records] == ["AAA"]
    assert "left for a later run: BBB" in capsys.readouterr().out
    assert [n.ticker for n in run(repo)[0]] == ["BBB"]  # it used none of its tries


def test_primary_requests_are_paced_across_names(repo):
    now, waits = [0.0], []

    def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    config = {**CONFIG, "primary": {**PRIMARY, "min_seconds_between_requests": 60}}
    run(repo, config=config, timing={"sleep": sleep, "clock": lambda: now[0]})
    assert waits == [60]


@pytest.mark.parametrize("unset", ["TEST_KEY", "TEST_BACKUP_KEY"])
def test_a_missing_secret_stops_the_run_without_using_tries(repo, monkeypatch, tmp_path, capsys, unset):
    config = {**CONFIG, "backup": BACKUP}
    monkeypatch.setattr(contracts, "load_config", lambda *a: config)
    monkeypatch.setattr(orchestrator, "plan", lambda *a, **k: ([orchestrator.Name(SETUP, "AAA", "d")], {}, []))
    for env in ("AI_API_KEY", "AI_BACKUP_API_KEY", "TEST_KEY", "TEST_BACKUP_KEY"):
        monkeypatch.delenv(env, raising=False)
    for env in {"TEST_KEY", "TEST_BACKUP_KEY"} - {unset}:
        monkeypatch.setenv(env, "set")
    output = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert orchestrator.main([]) == 1
    assert f"Empty or missing secret: {unset};" in capsys.readouterr().out
    assert output.read_text() == "count=1\nkey_name=TEST_KEY\nbackup_key_name=TEST_BACKUP_KEY\n"
