"""The dashboard against rows from the real engine: it loads without error (L3 change note
fixture 16(c)) and shows the Round 2 UI part's second line on list rows and pinned tiles,
with the old copy and badges gone (UI change note fixture 10). Also the state right after
the full reset, before any row has been re-evaluated. A copy of app.py runs from a temporary
folder so it reads fixture results/ and state/; watchlists and src/ are the real ones. How it
looks is not checked here."""

import json
import re
import shutil
from pathlib import Path

import pytest
import requests
from streamlit.testing.v1 import AppTest

from src import pins, user_store
from src.setups import momentum_continuation
from src.setups.momentum_continuation.rules_engine import evaluate_stock
from src.user_store import MemoryBackend
from tests.mc_rows import make_df

ROOT = Path(__file__).resolve().parent.parent
WATCHLIST = "ai_trade_names"
SETUP = "momentum_continuation"

TURNING = {"wk_s_k": 29.0, "wk_s_k_prev": 30.0, "wk_s_d": 36.0, "wk_s_d_prev": 40.0}
# Negative, shrinking weekly MACD histogram: what used to raise the MACD TURNING badge.
MACD = {"weekly_hist_now": -0.05, "weekly_hist_t1": -0.1, "weekly_hist_t2": -0.2, "weekly_hist_t3": -0.3}
SCENARIOS = {
    "QUALIFIED": ("QUALIFIED", {}),
    "DEVELOPING": ("DEVELOPING", {**TURNING, **MACD}),
    "L1_PASS": ("MONITORED", {"touch_age": None}),
    "L1_FAIL": ("MONITORED", {"l1_ema50": 95.0, "l1_wclose": 90.0}),
    "NOT_EVALUABLE": ("MONITORED", {"l1_completed_weeks": 20}),
}
EXPECTED_LINES = {
    "QUALIFIED": "Trend ✓ Pullback ✓ Strength ✓ (Stoch +2, RSI +1, Mo ↗ +1) | Score 4/5",
    "DEVELOPING": "Trend ✓ Pullback ✓ Strength ↗ (Stoch +1, RSI +1, Mo ↗ +1) | Score 3/5",
    "L1_PASS": "Trend ✓ Pullback ✕ Strength –",
    "L1_FAIL": "Trend ✕ Pullback ✓ Strength –",
    "NOT_EVALUABLE": "Trend (not enough history yet) Pullback ✓ Strength –",
}
NO_EVALUATION = "Trend – Pullback – Strength –"
OLD_COPY = ("to confirm", "Daily", "Weekly", "FLATTENING", "MACD TURNING", "/4")


def _watchlist_tickers() -> list[str]:
    doc = json.loads((ROOT / "watchlists" / f"{WATCHLIST}.json").read_text(encoding="utf-8"))
    return [e["ticker"] for e in doc["tickers"]]


@pytest.fixture
def dashboard(tmp_path, monkeypatch):
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: None)
    tickers = dict(zip(SCENARIOS, _watchlist_tickers()))
    rows = []
    for name, (status, changes) in SCENARIOS.items():
        result = evaluate_stock(tickers[name], make_df(**changes))
        assert result.status == status, name
        rows.append({"ticker": tickers[name], "name": f"{name} Inc", **momentum_continuation.serialize(result)})
    # A row of nothing but nulls beyond the generic fields.
    blank = dict.fromkeys(rows[0])
    blank.update(ticker=_watchlist_tickers()[len(SCENARIOS)], ui_group="other")
    rows.append(blank)

    shutil.copy(ROOT / "app.py", tmp_path / "app.py")
    (tmp_path / "results").mkdir()
    (tmp_path / "state").mkdir()
    (tmp_path / "results" / f"{WATCHLIST}.json").write_text(
        json.dumps({"setups": {SETUP: {"results": rows, "errors": []}}})
    )
    (tmp_path / "state" / "refresh_queue.json").write_text(json.dumps({"remaining": []}))

    store = MemoryBackend()
    doc = pins.empty_doc()
    for name in ("QUALIFIED", "DEVELOPING", "L1_FAIL"):
        doc = pins.add_pin(doc, SETUP, tickers[name], "qualified", "2026-11-30T12:00Z")
    store.files[pins.PINS_PATH] = (doc, 1)
    monkeypatch.setattr(user_store, "TEST_BACKEND", store)

    at = AppTest.from_file(str(tmp_path / "app.py"), default_timeout=60)
    at.session_state["authenticated"] = True
    at.session_state["selected_watchlist_id"] = WATCHLIST
    return at, tickers


def _text(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def _run_with_monitored_open(at, setup_starts_collapsed=False) -> list[str]:
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    if setup_starts_collapsed:
        at.button(key=f"sd_setup_toggle_{WATCHLIST}_{SETUP}").click().run()
    at.toggle(key=f"sd_other_{WATCHLIST}_{SETUP}").set_value(True).run()
    assert not at.exception, [e.value for e in at.exception]
    return [str(h.value) for h in at.html]


def test_dashboard_shows_the_new_line_on_rows_and_pinned_tiles(dashboard):
    at, tickers = dashboard
    blocks = _run_with_monitored_open(at)

    for name, ticker in tickers.items():
        of_ticker = [_text(b) for b in blocks if f">{ticker}<" in b]
        pinned = name in ("QUALIFIED", "DEVELOPING", "L1_FAIL")
        assert len(of_ticker) == (2 if pinned else 1), name  # list row, plus a wall tile if pinned
        assert all(EXPECTED_LINES[name] in text for text in of_ticker), (name, of_ticker)

    html = "\n".join(blocks)
    assert "1 Qualified" in html and "1 Developing" in html and "4 Monitored" in html
    assert NO_EVALUATION in _text(html)  # the all-null row
    # Fixture 10, on everything rendered; retired fields never print as a literal None.
    assert not [text for text in (*OLD_COPY, "None") if text in html]


def test_dashboard_right_after_the_full_reset(dashboard, tmp_path):
    at, tickers = dashboard
    path = tmp_path / "results" / f"{WATCHLIST}.json"
    doc = json.loads(path.read_text())
    rows = doc["setups"][SETUP]["results"]
    doc["setups"][SETUP]["results"] = [{"ticker": r["ticker"], "name": r["name"]} for r in rows]
    path.write_text(json.dumps(doc))
    (tmp_path / "state" / "refresh_queue.json").write_text(json.dumps({"remaining": [r["ticker"] for r in rows]}))

    # With nothing Qualified or Developing, the setup section starts collapsed.
    blocks = _run_with_monitored_open(at, setup_starts_collapsed=True)

    html = "\n".join(blocks)
    assert "0 Qualified" in html and "0 Developing" in html and f"{len(rows)} Monitored" in html
    for name in ("QUALIFIED", "DEVELOPING", "L1_FAIL"):  # the pins stay on the wall
        tile = [_text(b) for b in blocks if f">{tickers[name]}<" in b and "sd-tile-bottom" in b]
        assert len(tile) == 1 and NO_EVALUATION in tile[0] and f"{name} Inc" in tile[0]
