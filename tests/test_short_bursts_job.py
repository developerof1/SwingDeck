"""Short Bursts through the nightly job and the dashboard, with the real engines on a small fixture
dataset (only Tiingo is faked): the job writes a short_bursts block beside Momentum Continuation's
without disturbing it, runs the after_batch hook (ROC capitulation file, summary line) on the batch's
tickers, survives a failing hook, and the existing dashboard renders the rows without error."""

import csv
import json
import re
import shutil
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import requests
from streamlit.testing.v1 import AppTest

import scripts.refresh_job as refresh_job
import src.watchlist_store as watchlist_store
from src import nyse_calendar, pins, user_store
from src.data_engine import to_dataframe
from src.providers.tiingo_provider import TiingoError
from src.setups import get_setup, short_bursts
from src.setups.short_bursts import events, regime, roc_warnings
from src.user_store import MemoryBackend

ROOT = Path(__file__).resolve().parent.parent
SB, MC = "short_bursts", "momentum_continuation"
END = "2026-11-27"  # a Friday, long before any real "now" the test can run at

# ticker -> (sessions of history, kind). BROKEN's fetch fails.
FIXTURE = {
    "DOWN": (400, "down"), "UP": (400, "up"), "CRASH": (400, "crash"), "SHORT": (90, "down"), "NEW": (3, "up"),
    # A name that dropped and is basing (armed, waiting for K to turn), one that then ticked up while
    # K and D were still on the floor (a floor hook), and one that turned with K or D off the floor.
    "ARM": (400, "armed"), "HOOK": (400, "hook"), "CONF": (400, "confirmed"),
}
# kind -> (random-walk seed, factors applied to the tail: the last session, then the last two, ...)
TAILS = {
    "armed": (3, [0.9, 1.0, 1.0, 1.0]), "hook": (3, [0.9, 1.0, 1.0, 1.04]), "confirmed": (11, [0.92, 1.01, 1.0, 1.04]),
}


def _closes(kind: str, sessions: int, seed: int) -> np.ndarray:
    tail = []
    if kind in TAILS:
        (seed, tail), kind = TAILS[kind], "down"
    rng = np.random.default_rng(seed)
    # Volatile enough to clear change note R1's ATR% >= 3 floor, and DOWN falls fast enough to
    # sit well below its EMA21 (the V1 fixture data was calmer and fell more slowly).
    drift = {"down": -0.008, "up": 0.006, "crash": -0.006}[kind]
    closes = 100 * np.exp(np.cumsum(rng.normal(drift, 0.015, sessions)))
    if kind == "crash":  # the last five sessions lose a fifth
        closes[-5:] = closes[-6] * np.linspace(1, 0.8, 6)[1:]
    for i, factor in enumerate(reversed(tail)):
        closes[-(i + 1):] *= factor
    return closes


def _tiingo_rows(ticker: str, sessions: int, kind: str) -> list[dict]:
    days, day = [], date.fromisoformat(END)
    while len(days) < sessions:
        if nyse_calendar.is_trading_day(day):
            days.append(day)
        day -= timedelta(days=1)
    closes = _closes(kind, sessions, seed=sum(map(ord, ticker)))
    return [
        {
            "date": f"{d.isoformat()}T00:00:00.000Z",
            "adjOpen": float(c), "adjHigh": float(c * 1.02), "adjLow": float(c * 0.98), "adjClose": float(c),
            "adjVolume": 1_000_000,
        }
        for d, c in zip(sorted(days), closes)
    ]


def _fixture_job(tmp_path, monkeypatch):
    watchlists_dir, results_dir = tmp_path / "watchlists", tmp_path / "results"
    watchlists_dir.mkdir()
    results_dir.mkdir()
    tickers = [*FIXTURE, "BROKEN"]
    (watchlists_dir / "fixture.json").write_text(
        json.dumps({"name": "Fixture", "tickers": [{"ticker": t, "sector": "S", "thesis": "T"} for t in tickers]})
    )

    def fake_prices(ticker, start_date):
        if ticker == "BROKEN":
            raise TiingoError(f"{ticker}: boom")
        sessions, kind = FIXTURE[ticker]
        return _tiingo_rows(ticker, sessions, kind)

    monkeypatch.setattr(refresh_job, "fetch_daily_prices", fake_prices)
    # QQQ for the regime: a steady fall, so it sits well below its EMA21 (weak) on every fixture session.
    monkeypatch.setattr(regime, "fetch_prices", lambda ticker, start_date: _tiingo_rows("QQQ", 300, "down"))
    monkeypatch.setattr(refresh_job, "fetch_ticker_meta", lambda ticker: {"name": f"{ticker} Inc"})
    monkeypatch.setattr(refresh_job, "RESULTS_DIR", str(results_dir))
    monkeypatch.setattr(refresh_job, "STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(refresh_job, "discover_watchlists", lambda: watchlist_store.discover_watchlists(str(watchlists_dir)))
    monkeypatch.setattr(refresh_job, "load_watchlist", lambda wid: watchlist_store.load_watchlist(wid, str(watchlists_dir)))
    monkeypatch.delenv(refresh_job.TICKERS_OVERRIDE_ENV, raising=False)
    return results_dir


@pytest.fixture
def job(tmp_path, monkeypatch, capsys):
    results_dir = _fixture_job(tmp_path, monkeypatch)
    refresh_job.main()
    return results_dir, tmp_path, capsys.readouterr().out


def test_job_writes_a_short_bursts_block_beside_momentum_continuation(job):
    results_dir, tmp_path, _out = job
    setups = json.loads((results_dir / "fixture.json").read_text())["setups"]
    assert set(setups) == {MC, SB}
    assert [e["ticker"] for e in setups[SB]["errors"]] == ["BROKEN"]  # only the fetch failure, no setup error
    assert [e["ticker"] for e in setups[MC]["errors"]] == ["BROKEN"]
    assert json.loads((tmp_path / "state" / "refresh_queue.json").read_text())["remaining"] == []

    rows = {r["ticker"]: r for r in setups[SB]["results"]}
    assert set(rows) == set(FIXTURE)
    group = {"QUALIFIED": "qualified", "DEVELOPING": "developing", "MONITORED": "other"}
    for ticker, row in rows.items():
        assert row["status"] in group and row["ui_group"] == group[row["status"]] and row["sector"] == "S"
        assert row["evaluated_session"] == END
        assert set(row) >= {"l1_state", "l2_state", "conviction", "capitulation", "roc_warning", "flags", "diagnostics"}
        assert row["roc_warning"] == row["capitulation"]  # V1's name kept as an alias
    # status / L2 state / conviction per fixture name (QQQ is weak on every fixture session)
    assert {t: (r["status"], r["l2_state"], r["conviction"]) for t, r in rows.items()} == {
        "DOWN": ("MONITORED", "EXPIRED", None), "UP": ("MONITORED", "NONE", None),
        "CRASH": ("MONITORED", "ARMED", "High"), "SHORT": ("MONITORED", "NOT_EVALUABLE", None),
        "NEW": ("MONITORED", "NOT_EVALUABLE", None), "ARM": ("DEVELOPING", "ARMED", "High"),
        "HOOK": ("DEVELOPING", "CONFIRMED", "High"), "CONF": ("QUALIFIED", "CONFIRMED", "High"),
    }
    conf, hook, arm, crash = (rows[t]["diagnostics"] for t in ("CONF", "HOOK", "ARM", "CRASH"))
    assert (conf["sb_qqq_weak"], conf["sb_fire_date"], conf["sb_floor_hook"], conf["sb_sessions_arm_to_fire"]) == (True, END, False, 16)
    assert (hook["sb_floor_hook"], hook["sb_fire_date"]) == (True, END) and hook["sb_k_rise_pts_at_fire"] >= 1.0
    assert (arm["sb_arm_age"], arm["sb_arm_tier"], arm["sb_fresh_low_today"], arm["sb_l1_pass_today"]) == (10, "B", False, True)
    assert (crash["sb_fresh_low_today"], crash["sb_l1_pass_today"]) == (True, True)  # still falling
    for row in rows.values():
        assert not {"sb_window_day_of_fire", "sb_days_left"} & set(row["diagnostics"])
    assert rows["DOWN"]["l1_state"] == "PASS" and rows["UP"]["l1_state"] == "FAIL"
    assert rows["SHORT"]["l1_state"] == "NOT_EVALUABLE" and rows["NEW"]["l1_state"] == "NOT_EVALUABLE"
    assert rows["CRASH"]["capitulation"] is True and rows["CRASH"]["flags"] == ["CAPITULATION"]
    assert rows["CRASH"]["diagnostics"]["stretch_tier"] == "A"
    assert rows["DOWN"]["capitulation"] is False and rows["DOWN"]["diagnostics"]["fail_reasons"] == []
    assert rows["UP"]["diagnostics"]["fail_reasons"] == ["weekly", "stretch", "daily"]
    assert rows["SHORT"]["diagnostics"]["fail_reasons"] is None
    json.dumps(setups[SB], allow_nan=False)  # nothing numpy or NaN reached the file


def test_job_leaves_momentum_continuation_rows_as_the_engine_alone_would_write_them(job):
    results_dir, _tmp, _out = job
    mc_rows = {r["ticker"]: r for r in json.loads((results_dir / "fixture.json").read_text())["setups"][MC]["results"]}
    assert set(mc_rows) == set(FIXTURE)
    mc = get_setup(MC)
    for ticker, (sessions, kind) in FIXTURE.items():
        expected = mc.serialize(mc.evaluate(ticker, mc.add_indicators(to_dataframe(_tiingo_rows(ticker, sessions, kind)))))
        actual = {k: mc_rows[ticker][k] for k in expected}
        assert json.loads(json.dumps(expected)) == actual, ticker


def test_job_writes_the_roc_warnings_file_and_the_summary_line(job):
    results_dir, _tmp, out = job
    with open(results_dir / roc_warnings.ROC_WARNINGS_FILENAME, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    # final_status is filled now that combine exists.
    assert [(r["ticker"], r["date"], r["final_status"]) for r in rows] == [("CRASH", END, "MONITORED")]
    assert list(rows[0]) == ["ticker", "date", "roc_pct", "l1_result", "final_status", "capitulation", "stretch_tier"]
    crash = rows[0]
    assert crash["l1_result"] == "PASS" and float(crash["roc_pct"]) == pytest.approx(-20.0, abs=1.0)
    assert (crash["capitulation"], crash["stretch_tier"]) == ("true", "A")
    # One summary line for the run, with the counts (SHORT and NEW are the NOT_EVALUABLE ones).
    assert out.count("[short_bursts] 8 ticker(s)") == 1
    assert "8 ticker(s) in this batch: 1 Qualified, 2 Developing, 5 Monitored, 2 NOT_EVALUABLE;" in out
    assert "1 capitulation row(s) in short_bursts_roc_warnings.csv, 4 episode row(s) in short_bursts_events.csv." in out


def test_job_writes_the_events_file_one_row_per_episode(job):
    results_dir, _tmp, _out = job
    with open(results_dir / events.EVENTS_FILENAME, newline="", encoding="utf-8") as f:
        rows = {r["ticker"]: r for r in csv.DictReader(f)}
    assert set(rows) == {"CRASH", "CONF", "ARM", "HOOK"}  # names with no live episode have no row yet
    assert list(rows["ARM"]) == list(events.FIELDS)
    assert (rows["ARM"]["l2_state"], rows["ARM"]["status"], rows["ARM"]["fire_date"], rows["ARM"]["end_date"]) == (
        "ARMED", "DEVELOPING", "", ""
    )
    conf, hook = rows["CONF"], rows["HOOK"]
    assert (conf["l2_state"], conf["fire_date"], conf["sessions_arm_to_fire"], conf["floor_hook"], conf["qqq_weak"]) == (
        "CONFIRMED", END, "16", "false", "true"
    )
    assert (hook["status"], hook["floor_hook"]) == ("DEVELOPING", "true") and float(hook["k_rise_pts_at_fire"]) >= 1.0
    assert (rows["CRASH"]["l2_state"], rows["CRASH"]["status"]) == ("ARMED", "MONITORED")


def test_job_fetches_qqq_once_for_the_whole_run(tmp_path, monkeypatch):
    calls = []
    _fixture_job(tmp_path, monkeypatch)

    def counting(ticker, start_date):
        calls.append(ticker)
        return _tiingo_rows("QQQ", 300, "down")

    monkeypatch.setattr(regime, "fetch_prices", counting)
    refresh_job.main()
    assert calls == ["QQQ"]  # one extra Tiingo call, not one per ticker


def test_a_second_run_of_the_same_session_is_stable(job, monkeypatch, capsys):
    results_dir, tmp_path, _out = job
    first = (results_dir / roc_warnings.ROC_WARNINGS_FILENAME).read_text()
    first_events = (results_dir / events.EVENTS_FILENAME).read_text()
    queue = json.loads((tmp_path / "state" / "refresh_queue.json").read_text())
    queue["remaining"] = [*FIXTURE]  # the same night's queue re-run
    (tmp_path / "state" / "refresh_queue.json").write_text(json.dumps(queue))
    refresh_job.main()
    assert (results_dir / roc_warnings.ROC_WARNINGS_FILENAME).read_text() == first
    assert (results_dir / events.EVENTS_FILENAME).read_text() == first_events


def test_a_failing_after_batch_hook_does_not_stop_the_batch(tmp_path, monkeypatch, capsys):
    results_dir = _fixture_job(tmp_path, monkeypatch)

    def boom(rows, results_dir):
        raise RuntimeError("disk full")

    registered = refresh_job.list_setups()
    broken = replace(short_bursts.SETUP, after_batch=boom)
    monkeypatch.setattr(refresh_job, "list_setups", lambda: [broken if s.id == SB else s for s in registered])
    refresh_job.main()
    out = capsys.readouterr().out
    assert "ERROR [short_bursts] after_batch hook failed: disk full" in out
    setups = json.loads((results_dir / "fixture.json").read_text())["setups"]
    assert len(setups[SB]["results"]) == len(FIXTURE) and len(setups[MC]["results"]) == len(FIXTURE)
    assert json.loads((tmp_path / "state" / "refresh_queue.json").read_text())["remaining"] == []


def test_debug_override_runs_no_hook_and_writes_nothing(tmp_path, monkeypatch, capsys):
    results_dir = _fixture_job(tmp_path, monkeypatch)
    monkeypatch.setenv(refresh_job.TICKERS_OVERRIDE_ENV, "DOWN,CRASH")
    refresh_job.main()
    out = capsys.readouterr().out
    assert "ticker(s) in this batch" not in out  # no after_batch hook, so no summary line
    assert list(results_dir.iterdir()) == []
    assert "Setup: Short Bursts" in out and "DOWN" in out  # the summary prints a row for it too


# --- the existing dashboard on short_bursts rows ------------------------------------------------

def _text(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def test_dashboard_renders_short_bursts_rows_without_error(job, tmp_path, monkeypatch):
    results_dir, _tmp, _out = job
    watchlist = "ai_trade_names"
    names = [e["ticker"] for e in json.loads((ROOT / "watchlists" / f"{watchlist}.json").read_text(encoding="utf-8"))["tickers"]]
    doc = json.loads((results_dir / "fixture.json").read_text())
    rows = []
    for source, ticker in zip(doc["setups"][SB]["results"], names):
        rows.append({**source, "ticker": ticker, "name": f"{ticker} Inc"})
    assert {r["l1_state"] for r in rows} == {"PASS", "FAIL", "NOT_EVALUABLE"}
    assert {r["status"] for r in rows} == {"QUALIFIED", "DEVELOPING", "MONITORED"}

    app_dir = tmp_path / "app"
    (app_dir / "results").mkdir(parents=True)
    (app_dir / "state").mkdir()
    shutil.copy(ROOT / "app.py", app_dir / "app.py")
    (app_dir / "results" / f"{watchlist}.json").write_text(
        json.dumps({"setups": {SB: {"results": rows, "errors": [{"ticker": "BROKEN", "error": "boom"}]}}})
    )
    (app_dir / "state" / "refresh_queue.json").write_text(json.dumps({"remaining": []}))
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: None)
    store = MemoryBackend()
    store.files[pins.PINS_PATH] = (pins.empty_doc(), 1)
    monkeypatch.setattr(user_store, "TEST_BACKEND", store)

    at = AppTest.from_file(str(app_dir / "app.py"), default_timeout=60)
    at.session_state["authenticated"] = True
    at.session_state["selected_watchlist_id"] = watchlist
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    # There are Qualified and Developing rows, so the section starts open; open the monitored list too.
    at.toggle(key=f"sd_other_{watchlist}_{SB}").set_value(True).run()
    assert not at.exception, [e.value for e in at.exception]

    html = "\n".join(str(h.value) for h in at.html)
    assert "Short Bursts" in html and "1 Qualified" in html and "2 Developing" in html and "5 Monitored" in html
    text = _text(html)
    assert text.count("Turn ✓ (K up today, 5d left) | Conviction: High") == 2  # CONF Qualified, HOOK Developing
    assert "Turn ↗ (waiting, armed 10d ago) | Conviction: High" in text  # ARM, Developing
    assert "Oversold ✓ Turn – (still falling)" in text  # CRASH
    assert "Oversold ✓ Turn ✕ (signal over)" in text  # DOWN
    assert "Oversold ✕ Turn –" in text  # UP
    assert "Oversold (not enough history yet) Turn –" in text  # SHORT and NEW
    assert "QQQ" in text and "below its 21-day average - weak" in text  # the regime header, once
    assert text.count("21-day average") == 1
    assert "None" not in text  # no null printed as a literal
    # Momentum Continuation's own section, with none of its rows stored, still renders alongside.
    assert "Momentum Continuation" in html and "0 Qualified" in html
