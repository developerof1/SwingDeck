"""Short Bursts combine and UI (interim, change note L2 R2 2026-12-14): fixtures #27-#33 (status and
the QQQ segment), #34-#40 (row text) and ordering, plus what that note leaves unchanged - the regime
header, pins, the QQQ regime feed and the dashboard rendering.

Row-text fixtures feed stored field values straight into `reason_for`; combine fixtures run
`combine()` with hand-built L1 and L2 results over a one-row frame carrying the regime.
"""

import json
import re
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import requests
from streamlit.testing.v1 import AppTest

from src import pins, user_store
from src.providers.tiingo_provider import TiingoError
from src.setups import short_bursts
from src.setups.short_bursts import regime
from src.setups.short_bursts.combine import (
    STATUS_DEVELOPING,
    STATUS_MONITORED,
    STATUS_QUALIFIED,
    combine,
)
from src.setups.short_bursts.gates import add_short_bursts_indicators
from src.setups.short_bursts.l2 import L2_FAIL, L2_NOT_EVALUABLE, L2_PASS, L2Result
from src.setups.short_bursts.rules_engine import L1_FAIL, L1_NOT_EVALUABLE, L1_PASS, EvalResult
from src.setups.short_bursts.status_mapping import regime_header, regime_text, sort_key
from src.user_store import MemoryBackend
from tests.sb_frames import et, prices, trading_days, walk

ROOT = Path(__file__).resolve().parent.parent
SB, MC = "short_bursts", "momentum_continuation"


# --- #27-#33: status and the QQQ label ----------------------------------------------------------------

def graded(l2_result, tier, qqq_pct, l1_state=L1_PASS):
    l1 = EvalResult(ticker="XYZ", l1_state=l1_state, evaluated_session="2026-11-27",
                    diagnostics={"stretch_tier": tier})
    df = pd.DataFrame([{"date": pd.Timestamp("2026-11-27"), "sb_qqq_below_ema21_pct": qqq_pct}])
    return combine(l1, L2Result(result=l2_result), df)


@pytest.mark.parametrize(
    "l1_state, l2_result, tier, pct, status, qqq_display",
    [
        (L1_PASS, L2_PASS, "A", 3.0, STATUS_QUALIFIED, "weak"),
        (L1_PASS, L2_PASS, "A", 0.5, STATUS_QUALIFIED, "neutral"),
        (L1_PASS, L2_PASS, "B", 3.0, STATUS_DEVELOPING, "weak"),
        (L1_PASS, L2_PASS, "B", 0.5, STATUS_DEVELOPING, "neutral"),
        (L1_PASS, L2_FAIL, "A", 3.0, STATUS_MONITORED, "weak"),
        (L1_FAIL, L2_FAIL, "A", 0.5, STATUS_MONITORED, "neutral"),
        (L1_PASS, L2_PASS, "A", np.nan, STATUS_QUALIFIED, "n/a"),
    ],
    ids=[str(n) for n in range(27, 34)],
)
def test_27_to_33_status_and_qqq_label(l1_state, l2_result, tier, pct, status, qqq_display):
    result = graded(l2_result, tier, pct, l1_state)
    assert (result.status, result.qqq_display) == (status, qqq_display)
    assert result.diagnostics["sb_qqq_display"] == qqq_display and "sb_conviction" not in result.diagnostics


def test_qqq_never_moves_a_row_between_buckets():
    for pct in (3.0, 0.5, np.nan):
        assert [graded(L2_PASS, tier, pct).status for tier in ("A", "B")] == [STATUS_QUALIFIED, STATUS_DEVELOPING]
        assert graded(L2_FAIL, "A", pct).status == STATUS_MONITORED


def test_not_evaluable_is_monitored():
    result = graded(L2_NOT_EVALUABLE, None, 3.0, L1_NOT_EVALUABLE)
    assert result.status == STATUS_MONITORED


NEW_FIELDS = (
    "sb_l2_result", "sb_l2_pass_reasons", "sb_exhaust_mode", "sb_vol_ratio", "sb_vol_pass",
    "sb_vol_recent_n_actual", "sb_vol_total_down_days", "sb_range_ratio", "sb_range_pass", "sb_cpr_avg",
    "sb_cpr_pass", "sb_qqq_weak", "sb_qqq_below_ema21_pct", "sb_qqq_display", "sb_status",
)
REMOVED_FIELDS = (
    "l2_state", "arm_date", "fire_date", "sessions_arm_to_fire", "sessions_since_fire", "arm_age", "burst_low",
    "confirm_close", "target_price", "arm_tier", "capitulation_in_window", "k_rise_pts_at_fire", "floor_hook",
    "fresh_low_today", "l1_pass_today", "days_left", "window_day_of_fire", "end_date", "sessions_fire_to_end",
    "unfired_arm_date", "unfired_end_date",
)


def test_the_stored_row_has_the_new_fields_and_none_of_the_old_ones():
    days = trading_days("2026-11-27", 320)
    df = add_short_bursts_indicators(prices(walk(320, seed=3, drift=-0.003), days), now=et("2026-11-30T10:00"))
    stored = short_bursts.serialize(short_bursts.evaluate("XYZ", df))
    assert stored["l2_result"] in (L2_PASS, L2_FAIL) and "l2_state" not in stored
    assert stored["diagnostics"]["sb_exhaust_mode"] == "or"
    assert [n for n in NEW_FIELDS if n not in stored["diagnostics"]] == []
    assert [n for n in REMOVED_FIELDS if f"sb_{n}" in stored["diagnostics"]] == []
    assert "conviction" not in stored and "sb_conviction" not in stored["diagnostics"]
    assert stored["qqq_display"] == stored["diagnostics"]["sb_qqq_display"] in ("weak", "neutral", "n/a")
    json.dumps(stored, allow_nan=False)


def test_the_same_session_gives_the_same_row_however_often_it_is_run():
    days = trading_days("2026-11-27", 320)
    df = prices(walk(320, seed=3, drift=-0.003), days)

    def night(session, now):
        cut = add_short_bursts_indicators(df[df["date"] <= session], now=et(now))
        return {**short_bursts.serialize(short_bursts.evaluate("XYZ", cut))["diagnostics"], "sb_partial_dropped": None}

    today = night(days[-6], "2026-11-30T10:00")
    for session in days[-10:-6]:  # earlier nights leave nothing behind
        night(session, f"{session.date().isoformat()}T17:00")
    assert night(days[-6], f"{days[-6].date().isoformat()}T17:00") == today


# --- #34-#40: the row text ----------------------------------------------------------------------

def plain_text(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def row(status, l2, qqq=None, l1=L1_PASS, ticker="AAA", reasons=(), tier=None, capitulation=False) -> dict:
    """A stored row from field values only."""
    return {
        "ticker": ticker, "status": status, "l1_state": l1, "l2_result": l2, "qqq_display": qqq,
        "diagnostics": {
            "sb_l2_result": l2, "sb_l2_pass_reasons": list(reasons), "sb_qqq_display": qqq,
            "stretch_tier": tier, "capitulation": capitulation,
        },
    }


EXAMPLES = {
    "34": (
        row(STATUS_QUALIFIED, L2_PASS, "weak", reasons=["volume", "cpr"], tier="A", capitulation=True),
        "Oversold ✓ (deep, capitulation) Exhaustion ✓ (vol, cpr) | QQQ ✓ (weak)",
    ),
    "35": (
        row(STATUS_DEVELOPING, L2_PASS, "neutral", reasons=["range"], tier="B"),
        "Oversold ✓ (shallow) Exhaustion ✓ (range) | QQQ ✕ (neutral)",
    ),
    "36": (
        row(STATUS_QUALIFIED, L2_PASS, "weak", reasons=["volume", "range", "cpr"], tier="A"),
        "Oversold ✓ (deep) Exhaustion ✓ (vol, range, cpr) | QQQ ✓ (weak)",
    ),
    "37": (row(STATUS_MONITORED, L2_FAIL, tier="A"), "Oversold ✓ Exhaustion ✕ (none passing)"),
    "38": (row(STATUS_MONITORED, L2_FAIL, l1=L1_FAIL, tier="A"), "Oversold ✕ Exhaustion –"),
    "39": (
        row(STATUS_MONITORED, L2_NOT_EVALUABLE, l1=L1_NOT_EVALUABLE),
        "Oversold (not enough history yet) Exhaustion –",
    ),
}


@pytest.mark.parametrize("stored, expected", list(EXAMPLES.values()), ids=list(EXAMPLES))
def test_34_to_39_row_text(stored, expected):
    assert plain_text(short_bursts.reason_for(stored)[0]) == expected


def test_40_no_old_copy_and_one_line():
    for stored, _expected in EXAMPLES.values():
        html = short_bursts.reason_for(stored)[0]
        for word in ("ARMED", "CONFIRMED", "K up", "days_left", "waiting", "floor hook", "Low", "Turn", "Conviction:", "Conviction"):
            assert word not in plain_text(html), word
        assert "\n" not in html and "<br" not in html and "<div" not in html


def test_missing_values_do_not_error():
    for stored in ({}, {"status": STATUS_MONITORED}, {"status": STATUS_MONITORED, "diagnostics": None}):
        assert plain_text(short_bursts.reason_for(stored)[0]) == "Oversold – Exhaustion –"
    assert plain_text(short_bursts.reason_for({"status": STATUS_QUALIFIED, "l1_state": L1_PASS})[0]) == (
        "Oversold ✓ Exhaustion – | QQQ – (n/a)"
    )


def test_a_row_stored_before_the_label_existed_is_read_from_its_qqq_flag():
    for weak, expected in ((True, "QQQ ✓ (weak)"), (False, "QQQ ✕ (neutral)"), (None, "QQQ – (n/a)")):
        stored = row(STATUS_QUALIFIED, L2_PASS, reasons=["cpr"], tier="A")
        stored["diagnostics"]["sb_qqq_weak"] = weak
        assert plain_text(short_bursts.reason_for(stored)[0]).endswith(f"| {expected}")


def test_the_qqq_segment_is_only_on_qualified_and_developing_rows():
    for stored in (row(STATUS_MONITORED, L2_FAIL, "weak", tier="A"), row(STATUS_MONITORED, L2_NOT_EVALUABLE, "n/a", l1=L1_NOT_EVALUABLE)):
        assert "QQQ" not in plain_text(short_bursts.reason_for(stored)[0])


def test_regime_header_text():
    assert regime_text(3.1) == "QQQ 3.1% below its 21-day average - weak"
    assert regime_text(1.2) == "QQQ 1.2% below its 21-day average - not weak"
    assert regime_text(-0.8) == "QQQ 0.8% above its 21-day average - not weak"
    assert regime_text(None) == "QQQ regime unknown"
    assert regime_text(2.0) == "QQQ 2.0% below its 21-day average - weak"  # 2.0 or more is weak
    assert regime_text(1.99) == "QQQ 2.0% below its 21-day average - not weak"  # judged on the raw value
    assert regime_text(0.0) == "QQQ 0.0% below its 21-day average - not weak"


def test_header_comes_from_the_newest_session_of_the_data():
    def stored(session, pct):
        return {"evaluated_session": session, "diagnostics": {"sb_qqq_today_below_ema21_pct": pct}}

    data = {"results": [stored("2026-11-25", 5.0), stored("2026-11-27", 3.1), stored("2026-11-27", 3.1)]}
    assert regime_header(data) == "QQQ 3.1% below its 21-day average - weak"
    assert regime_header({"results": [stored("2026-11-27", None)]}) == "QQQ regime unknown"
    assert regime_header({"results": []}) is None and regime_header({}) is None


def test_sort_order():
    def graded_row(ticker, qqq):
        return row(STATUS_QUALIFIED, L2_PASS, qqq, ticker=ticker)

    rows = [graded_row("CCC", "neutral"), graded_row("DDD", "weak"), graded_row("AAA", "neutral"),
            graded_row("BBB", "weak")]
    assert [r["ticker"] for r in sorted(rows, key=sort_key)] == ["AAA", "BBB", "CCC", "DDD"]  # QQQ does not order
    monitored = [row(STATUS_MONITORED, L2_FAIL, ticker=t) for t in ("MMM", "AAA", "ZZZ")]
    assert [r["ticker"] for r in sorted(monitored, key=sort_key)] == ["AAA", "MMM", "ZZZ"]


# --- the QQQ regime feed --------------------------------------------------------------------------

def qqq_rows(closes, end="2026-11-27") -> list[dict]:
    days = trading_days(end, len(closes))
    return [
        {"date": f"{d.date().isoformat()}T00:00:00.000Z", "adjOpen": c, "adjHigh": c, "adjLow": c, "adjClose": c, "adjVolume": 1}
        for d, c in zip(days, closes)
    ]


def test_regime_is_positive_below_its_ema21_and_matches_the_formula():
    closes = pd.Series(np.linspace(100, 80, 60))
    days = pd.Series(trading_days("2026-11-27", 60))
    by_day = regime.below_ema21_by_session(closes, days)
    ema = closes.ewm(span=21, adjust=False).mean()
    last = days.iloc[-1].strftime("%Y-%m-%d")
    assert by_day[last] == pytest.approx(100 * (ema.iloc[-1] - closes.iloc[-1]) / ema.iloc[-1])
    assert by_day[last] > 0  # a falling QQQ is below its average
    assert len(by_day) == 60 - 20  # no value until a full span of history is behind the session


def test_the_regime_is_fetched_once_per_process_and_attached_per_row(monkeypatch):
    calls = []

    def fake(ticker, start):
        calls.append(ticker)
        return qqq_rows(list(np.linspace(100, 70, 120)))

    monkeypatch.setattr(regime, "fetch_prices", fake)
    monkeypatch.setattr(regime, "now_et", lambda: et("2026-11-30T10:00"))
    df = prices(walk(320, seed=4), trading_days("2026-11-27", 320))
    first = short_bursts.add_indicators(df)
    short_bursts.add_indicators(df)
    assert calls == ["QQQ"]  # one fetch for the whole process
    assert first["sb_qqq_below_ema21_pct"].iloc[-1] > 2.0  # a steady fall: QQQ well below its EMA21
    # A stock session QQQ has no bar for is unknown, not carried forward (a stale regime).
    short = qqq_rows(list(np.linspace(100, 70, 120)))[:-3]
    regime.reset_cache()
    monkeypatch.setattr(regime, "fetch_prices", lambda t, s: short)
    stale = short_bursts.add_indicators(df)
    assert stale["sb_qqq_below_ema21_pct"].iloc[-3:].isna().all()
    assert stale["sb_qqq_below_ema21_pct"].iloc[-4:-3].notna().all()


def test_a_failed_regime_fetch_leaves_it_unknown_and_is_not_retried_per_ticker(monkeypatch, capsys):
    calls = []

    def failing(ticker, start):
        calls.append(ticker)
        raise TiingoError("QQQ: Tiingo returned HTTP 429")

    monkeypatch.setattr(regime, "fetch_prices", failing)
    df = prices(walk(320, seed=4), trading_days("2026-11-27", 320))
    out = [short_bursts.add_indicators(df) for _ in range(3)]
    assert calls == ["QQQ"]
    assert all(frame_["sb_qqq_below_ema21_pct"].isna().all() for frame_ in out)
    assert "QQQ regime unavailable" in capsys.readouterr().out
    result = short_bursts.evaluate("XYZ", out[0])  # the evaluation itself still works
    assert result.qqq_weak is None and result.qqq_below_ema21_pct is None


# --- the dashboard -----------------------------------------------------------------------------

WATCHLIST = "ai_trade_names"


def watchlist_tickers() -> list[str]:
    data = json.loads((ROOT / "watchlists" / f"{WATCHLIST}.json").read_text(encoding="utf-8"))
    return sorted(e["ticker"] for e in data["tickers"])


def stored_row(ticker, status, l2, qqq=None, l1=L1_PASS, **fields) -> dict:
    group = {STATUS_QUALIFIED: "qualified", STATUS_DEVELOPING: "developing", STATUS_MONITORED: "other"}[status]
    made = row(status, l2, qqq, l1=l1, ticker=ticker, **fields)
    return {**made, "name": f"{ticker} Inc", "ui_group": group, "evaluated_session": "2026-11-27", "flags": []}


def run_dashboard(tmp_path, monkeypatch, sb_rows, mc_rows=(), pinned=(), today_pct=3.1):
    app_dir = tmp_path / "app"
    (app_dir / "results").mkdir(parents=True)
    (app_dir / "state").mkdir()
    shutil.copy(ROOT / "app.py", app_dir / "app.py")
    for r in sb_rows:
        r["diagnostics"]["sb_qqq_today_below_ema21_pct"] = today_pct
    doc = {"setups": {SB: {"results": list(sb_rows), "errors": []}}}
    if mc_rows:
        doc["setups"][MC] = {"results": list(mc_rows), "errors": []}
    (app_dir / "results" / f"{WATCHLIST}.json").write_text(json.dumps(doc))
    (app_dir / "state" / "refresh_queue.json").write_text(json.dumps({"remaining": []}))
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: None)
    store = MemoryBackend()
    pin_doc = pins.empty_doc()
    for setup_id, ticker, group in pinned:
        pin_doc = pins.add_pin(pin_doc, setup_id, ticker, group, "2026-11-23T14:05Z")
    store.files[pins.PINS_PATH] = (pin_doc, 1)
    monkeypatch.setattr(user_store, "TEST_BACKEND", store)
    at = AppTest.from_file(str(app_dir / "app.py"), default_timeout=60)
    at.session_state["authenticated"] = True
    at.session_state["selected_watchlist_id"] = WATCHLIST
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at, store


def page_html(at) -> str:
    return "\n".join(str(h.value) for h in at.html)


def ticker_order(at) -> list[str]:
    return re.findall(r'sd-row-ticker"[^>]*>(\w+)<', page_html(at))


def test_dashboard_sections_follow_the_sort_order_and_show_the_header_once(tmp_path, monkeypatch):
    t = watchlist_tickers()
    def passing(i, status, qqq):
        return stored_row(t[i], status, L2_PASS, qqq, reasons=["cpr"], tier="A")

    sb_rows = [
        passing(0, STATUS_QUALIFIED, "neutral"), passing(2, STATUS_QUALIFIED, "weak"),
        passing(1, STATUS_QUALIFIED, "weak"), passing(6, STATUS_DEVELOPING, "neutral"),
        passing(5, STATUS_DEVELOPING, "weak"), passing(4, STATUS_DEVELOPING, "neutral"),
        passing(3, STATUS_DEVELOPING, "neutral"),
    ]
    at, _ = run_dashboard(tmp_path, monkeypatch, sb_rows)
    assert ticker_order(at) == [t[0], t[1], t[2], t[3], t[4], t[5], t[6]]  # A to Z in each section
    html = page_html(at)
    assert html.count("QQQ 3.1% below its 21-day average - weak") == 1  # once, inside the open accordion
    # ...after Short Bursts' own header (section titles are markdown, so only the html elements are ordered here).
    assert html.index("Short Bursts") < html.index("QQQ 3.1% below")
    assert "3 Qualified" in html and "4 Developing" in html and "0 Monitored" in html
    # The Short Bursts section comes after Momentum Continuation's.
    assert html.index("Momentum Continuation") < html.index("Short Bursts")


def test_regime_line_belongs_to_the_open_accordion(tmp_path, monkeypatch):
    t = watchlist_tickers()
    sb_rows = [stored_row(t[0], STATUS_QUALIFIED, L2_PASS, "weak", reasons=["cpr"], tier="A")]
    at, _ = run_dashboard(tmp_path, monkeypatch, sb_rows)
    assert "QQQ 3.1% below its 21-day average - weak" in page_html(at)
    at.button(key=f"sd_setup_toggle_{WATCHLIST}_{SB}").click().run()  # collapse Short Bursts
    assert not at.exception, [e.value for e in at.exception]
    assert "QQQ 3.1% below its 21-day average" not in page_html(at)  # the line collapses with the accordion
    assert "Momentum Continuation" in page_html(at)  # MC's header is unaffected


def test_dashboard_monitored_rows_and_unknown_regime(tmp_path, monkeypatch):
    t = watchlist_tickers()
    sb_rows = [
        stored_row(t[1], STATUS_MONITORED, L2_FAIL),
        stored_row(t[0], STATUS_MONITORED, L2_FAIL, l1=L1_FAIL),
        stored_row(t[2], STATUS_MONITORED, L2_NOT_EVALUABLE, l1=L1_NOT_EVALUABLE),
    ]
    at, _ = run_dashboard(tmp_path, monkeypatch, sb_rows, today_pct=None)
    at.button(key=f"sd_setup_toggle_{WATCHLIST}_{SB}").click().run()
    at.toggle(key=f"sd_other_{WATCHLIST}_{SB}").set_value(True).run()
    assert not at.exception, [e.value for e in at.exception]
    assert ticker_order(at) == [t[0], t[1], t[2]]  # A to Z
    text = plain_text(page_html(at))
    assert "QQQ regime unknown" in text
    assert "Oversold ✓ Exhaustion ✕ (none passing)" in text and "Oversold ✕ Exhaustion –" in text
    assert "Oversold (not enough history yet) Exhaustion –" in text
    assert "None" not in text


def test_pins_are_kept_apart_from_mc_and_a_pinned_name_stays_when_it_turns_monitored(tmp_path, monkeypatch):
    t = watchlist_tickers()
    pinned = t[0]
    mc_row = {
        "ticker": pinned, "name": f"{pinned} Inc", "status": "DEVELOPING", "ui_group": "developing",
        "evaluated_session": "2026-11-27", "l1_state": "PASS", "diagnostics": {},
    }
    # Pinned on an earlier night while Qualified (and its MC counterpart pinned too); now Monitored.
    sb_rows = [stored_row(pinned, STATUS_MONITORED, L2_FAIL)]
    at, store = run_dashboard(
        tmp_path, monkeypatch, sb_rows, mc_rows=[mc_row],
        pinned=[(SB, pinned, "qualified"), (MC, pinned, "developing")],
    )
    keys = {b.key for b in at.button if b.key and b.key.startswith("sd_pin")}
    assert f"sd_pinon_tile_{SB}_{pinned}" in keys and f"sd_pinon_tile_{MC}_{pinned}" in keys  # both stay on the wall
    assert f"sd_pinon_row_{MC}_{pinned}" in keys  # MC row still Developing: pin control as before
    assert not any(k.endswith(f"_row_{SB}_{pinned}") for k in keys)  # a Monitored row carries no pin control
    # The Short Bursts row is still in its Monitored list.
    at.button(key=f"sd_setup_toggle_{WATCHLIST}_{SB}").click().run()
    at.toggle(key=f"sd_other_{WATCHLIST}_{SB}").set_value(True).run()
    assert page_html(at).count(f">{pinned}<") >= 4  # MC row + tile, SB tile + SB monitored row
    # Unpinning the Short Bursts tile leaves the MC pin untouched.
    at.button(key=f"sd_pinon_tile_{SB}_{pinned}").click().run()
    stored = [(p["setup"], p["ticker"]) for p in store.files[pins.PINS_PATH][0]["pins"]]
    assert stored == [(MC, pinned)]


def test_pinning_a_short_bursts_row_writes_under_its_own_key(tmp_path, monkeypatch):
    t = watchlist_tickers()
    sb_rows = [stored_row(t[0], STATUS_QUALIFIED, L2_PASS, "weak", reasons=["cpr"], tier="A")]
    at, store = run_dashboard(tmp_path, monkeypatch, sb_rows)
    at.button(key=f"sd_pinoff_row_{SB}_{t[0]}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert [(p["setup"], p["ticker"]) for p in store.files[pins.PINS_PATH][0]["pins"]] == [(SB, t[0])]
    assert store.files[pins.PINS_PATH][0]["pins"][0]["pinned_group"] == "qualified"
