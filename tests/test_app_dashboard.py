"""The existing dashboard against rows from the Round 2 L3 build (L3 change note fixture
16(c)): retired and null fields must not error it. A copy of app.py runs from a temporary
folder so it reads fixture results/ and state/; watchlists and src/ are the real ones.
How it looks is not checked - the copy for the new chain is a later UI part."""

import json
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
# Negative, shrinking weekly MACD histogram: the MACD TURNING badge.
MACD = {"weekly_hist_now": -0.05, "weekly_hist_t1": -0.1, "weekly_hist_t2": -0.2, "weekly_hist_t3": -0.3}
SCENARIOS = {
    "QUALIFIED": ("QUALIFIED", {}),
    "DEVELOPING": ("DEVELOPING", {**TURNING, **MACD}),
    "L1_PASS": ("MONITORED", {"touch_age": None}),
    "L1_FAIL": ("MONITORED", {"l1_ema50": 95.0, "l1_wclose": 90.0}),
    "NOT_EVALUABLE": ("MONITORED", {"l1_completed_weeks": 20}),
}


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


def test_fixture_16c_dashboard_loads_new_rows_without_error(dashboard):
    at, tickers = dashboard
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    at.toggle(key=f"sd_other_{WATCHLIST}_{SETUP}").set_value(True).run()
    assert not at.exception, [e.value for e in at.exception]

    html = "\n".join(str(h.value) for h in at.html)
    for ticker in tickers.values():
        assert f">{ticker}<" in html
    assert "1 Qualified" in html and "1 Developing" in html and "4 Monitored" in html
    assert "MACD TURNING" in html
    # Retired fields render as nothing, never as a literal None.
    assert "None" not in html and "STOCH FLATTENING" not in html
