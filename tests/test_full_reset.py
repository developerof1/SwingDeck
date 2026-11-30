"""scripts/full_reset.py, against the Round 2 UI change note's fixtures 11 and 12. Runs on
temporary results/state/watchlists; the refresh that follows the reset uses the real engine
with only Tiingo faked.
"""

import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

import scripts.full_reset as full_reset
import scripts.refresh_job as refresh_job
import src.watchlist_store as watchlist_store
from src import pins, user_store

SETUP_ID = "momentum_continuation"
PINNED = ("PIN1", "PIN2")
TICKERS = (*PINNED, "FREE1", "FREE2", "FREE3")
OLD_STATUS = "OLD_QUALIFIED"
NEW_STATUSES = {"QUALIFIED", "DEVELOPING", "MONITORED"}


def _old_row(ticker: str) -> dict:
    return {
        "ticker": ticker, "name": f"{ticker} Inc", "sector": "S", "thesis": "T",
        "status": OLD_STATUS, "ui_group": "qualified", "evaluated_session": "2026-11-27",
        "l1_state": "PASS", "l2_state": "ARMED", "armed": True, "l3_score": 4, "flags": [],
        "macd_turning": True, "diagnostics": {"close": 10.0, "score_now": 4},
    }


def _tiingo_rows(ticker: str) -> list[dict]:
    rng = np.random.default_rng(sum(map(ord, ticker)))
    closes = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.02, 515)))
    return [
        {
            "date": day.strftime("%Y-%m-%dT00:00:00.000Z"),
            "adjOpen": float(c), "adjHigh": float(c * 1.01), "adjLow": float(c * 0.99), "adjClose": float(c),
            "adjVolume": 1_000_000,
        }
        for day, c in zip(pd.bdate_range(end="2026-11-27", periods=len(closes)), closes)
    ]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A stored queue and results for five names, two of them pinned."""
    watchlists, results, state = tmp_path / "watchlists", tmp_path / "results", tmp_path / "state"
    for folder in (watchlists, results, state):
        folder.mkdir()
    (watchlists / "w.json").write_text(json.dumps({"name": "W", "tickers": [{"ticker": t} for t in TICKERS]}))
    (results / "w.json").write_text(json.dumps({"setups": {SETUP_ID: {
        "generated_at": "2026-11-27T10:00+00:00", "evaluated_session": "2026-11-27",
        "results": [_old_row(t) for t in TICKERS], "errors": [{"ticker": "FREE3", "error": "old"}],
    }}}))
    (state / "refresh_queue.json").write_text(json.dumps(
        {"night_key": "2026-11-27", "remaining": ["FREE3"], "total": 5, "rotation_cursor": 0}
    ))

    for module in (full_reset, refresh_job):
        monkeypatch.setattr(module, "discover_watchlists", lambda: watchlist_store.discover_watchlists(str(watchlists)))
        monkeypatch.setattr(module, "load_watchlist", lambda wid: watchlist_store.load_watchlist(wid, str(watchlists)))
    monkeypatch.setattr(refresh_job, "RESULTS_DIR", str(results))
    monkeypatch.setattr(refresh_job, "STATE_DIR", str(state))
    monkeypatch.setattr(refresh_job, "fetch_daily_prices", lambda ticker, start: _tiingo_rows(ticker))
    monkeypatch.setattr(refresh_job, "fetch_ticker_meta", lambda ticker: None)
    monkeypatch.delenv(refresh_job.TICKERS_OVERRIDE_ENV, raising=False)

    store = user_store.MemoryBackend()
    doc = pins.empty_doc()
    for ticker in PINNED:
        doc = pins.add_pin(doc, SETUP_ID, ticker, "qualified", "2026-11-27T12:00Z")
    store.files[pins.PINS_PATH] = (doc, 1)
    monkeypatch.setattr(user_store, "TEST_BACKEND", store)
    return {"results": results / "w.json", "queue": state / "refresh_queue.json",
            "status": state / "refresh_status.json", "pins": store}


def _rows(repo) -> dict[str, dict]:
    doc = json.loads(repo["results"].read_text())["setups"][SETUP_ID]
    return {row["ticker"]: row for row in doc["results"]}


def test_fixture_11_reset_keeps_pins_and_every_name_gets_a_new_status(repo):
    pins_before = json.dumps(repo["pins"].files)

    full_reset.full_reset()

    assert json.dumps(repo["pins"].files) == pins_before
    assert all("status" not in row and "ui_group" not in row for row in _rows(repo).values())
    queue = json.loads(repo["queue"].read_text())
    assert sorted(queue["remaining"]) == sorted(TICKERS)

    refresh_job.main()  # the refresh that follows, on the reset queue or a new night's

    rows = _rows(repo)
    assert sorted(rows) == sorted(TICKERS)
    assert all(row["status"] in NEW_STATUSES for row in rows.values())
    assert all(row["diagnostics"]["l2_state"] for row in rows.values())
    assert json.dumps(repo["pins"].files) == pins_before


def test_reset_keeps_only_what_identifies_each_stock(repo):
    full_reset.full_reset()

    doc = json.loads(repo["results"].read_text())["setups"][SETUP_ID]
    assert doc["results"] == [{"ticker": t, "name": f"{t} Inc", "sector": "S", "thesis": "T"} for t in TICKERS]
    assert doc["errors"] == [] and doc["evaluated_session"] is None
    # The refresh job still finds every company name, so none needs re-fetching.
    assert refresh_job.load_prior_names() == {t: f"{t} Inc" for t in TICKERS}


def test_reset_snapshots_the_night_and_stamps_the_utc_date(repo):
    full_reset.full_reset()

    status = json.loads(repo["status"].read_text())
    assert (status["night_key"], status["completed"], status["total"]) == ("2026-11-27", 4, 5)
    queue = json.loads(repo["queue"].read_text())
    assert queue["night_key"] == datetime.now(timezone.utc).date().isoformat()
    assert queue["total"] == 5


@pytest.mark.xfail(strict=True, reason=(
    "Fixture 12 is not met as written, by agreement (2026-11-30): there is no separate daily log. Log values "
    "ride in the result rows the reset wipes, and the earlier ones survive only in git history."
))
def test_fixture_12_reset_leaves_the_log_rows(repo):
    before = _rows(repo)

    full_reset.full_reset()

    after = _rows(repo)
    for ticker, row in before.items():
        assert after[ticker] == row
