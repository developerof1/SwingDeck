"""Short Bursts combine, row lifecycle outputs and UI (change note 2026-12-09, "L2 / combine / UI"):
fixtures #20-#25 (combine), #26-#38 and #41 (row text, header, sort order), #39 (pins), plus the
QQQ regime feed, the events file and the dashboard rendering. Fixture numbers are the note's.

Row-text fixtures feed stored field values straight into `reason_for`, as the note says; combine
fixtures run `combine()` over hand-built frames from tests/sb_frames.py with a regime column.
"""

import csv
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
from src.setups.short_bursts import events, regime
from src.setups.short_bursts.combine import (
    CONVICTION_HIGH,
    CONVICTION_LOW,
    CONVICTION_MODERATE,
    STATUS_DEVELOPING,
    STATUS_MONITORED,
    STATUS_QUALIFIED,
    combine,
    conviction_for,
    status_for,
)
from src.setups.short_bursts.gates import SB_ROW_VALID_SESSIONS
from src.setups.short_bursts.l2 import (
    L2_ARMED,
    L2_COMPLETED,
    L2_CONFIRMED,
    L2_EXPIRED,
    L2_INVALIDATED,
    L2_LAPSED,
    L2_NONE,
    L2_NOT_EVALUABLE,
    evaluate_l2,
)
from src.setups.short_bursts.rules_engine import L1_FAIL, L1_NOT_EVALUABLE, L1_PASS, EvalResult
from src.setups.short_bursts.status_mapping import regime_header, regime_text, row_text, sort_key
from src.user_store import MemoryBackend
from tests.sb_frames import at, frame, prices, trading_days, walk, et

ROOT = Path(__file__).resolve().parent.parent
SB, MC = "short_bursts", "momentum_continuation"
S = 10


# --- #20-#25: combine -------------------------------------------------------------------------

@pytest.mark.parametrize(
    "tier, weak, expected",
    [
        ("A", True, CONVICTION_HIGH), ("A", False, CONVICTION_MODERATE),
        ("B", True, CONVICTION_MODERATE), ("B", False, CONVICTION_LOW),
    ],
)
def test_20_conviction_matrix(tier, weak, expected):
    assert conviction_for(tier, weak) == expected


def test_20b_no_tier_means_no_conviction():
    assert conviction_for(None, True) is None


@pytest.mark.parametrize("tier, expected", [("A", CONVICTION_MODERATE), ("B", CONVICTION_LOW)])
def test_21_unknown_regime_is_graded_as_not_weak(tier, expected):
    assert conviction_for(tier, None) == expected
    # Through combine on a row whose regime column is empty. By the UI section the row itself never
    # says "QQQ" (see test_41); the unknown regime is the header's job (test_37).
    df = frame(passes=[S], belows={S: 9.0 if tier == "A" else 7.0})
    df["sb_qqq_below_ema21_pct"] = np.nan
    result = combine(l1(), evaluate_l2(df.iloc[: S + 1], L1_PASS), df.iloc[: S + 1].reset_index(drop=True))
    assert result.qqq_weak is None and result.conviction == expected


def test_22_status_mapping():
    table = {
        (L2_CONFIRMED, CONVICTION_HIGH): STATUS_QUALIFIED,
        (L2_CONFIRMED, CONVICTION_MODERATE): STATUS_QUALIFIED,
        (L2_CONFIRMED, CONVICTION_LOW): STATUS_DEVELOPING,  # Low is capped at Developing
        (L2_ARMED, CONVICTION_HIGH): STATUS_DEVELOPING,
        (L2_ARMED, CONVICTION_MODERATE): STATUS_DEVELOPING,
        (L2_ARMED, CONVICTION_LOW): STATUS_DEVELOPING,
    }
    for (state, conviction), expected in table.items():
        assert status_for(state, conviction) == expected, (state, conviction)
    for state in (L2_NONE, L2_EXPIRED, L2_INVALIDATED, L2_COMPLETED, L2_LAPSED, L2_NOT_EVALUABLE):
        assert status_for(state, None) == STATUS_MONITORED, state
        assert status_for(state, CONVICTION_HIGH) == STATUS_MONITORED, state  # whatever the grade


def l1() -> EvalResult:
    return EvalResult(ticker="XYZ", l1_state=L1_PASS, evaluated_session="2026-11-27")


def graded(df, t, passes, regime_by_row):
    """combine() as of row t, with QQQ's below-EMA21 reading per row given by `regime_by_row`."""
    df = df.copy()
    df["sb_qqq_below_ema21_pct"] = [regime_by_row.get(i, np.nan) for i in range(len(df))]
    cut = df.iloc[: t + 1].reset_index(drop=True)
    return combine(l1(), evaluate_l2(cut, L1_PASS if t in set(passes) else L1_FAIL), cut)


def test_23_an_armed_name_follows_todays_regime():
    # Tier A on the arm day (9% below EMA21); K keeps falling, so the name stays ARMED.
    df = frame(passes=[S], belows={S: 9.0})
    weak_day = graded(df, S, [S], {S: 3.0, S + 1: 1.0})
    next_day = graded(df, S + 1, [S], {S: 3.0, S + 1: 1.0})
    assert (weak_day.l2.state, weak_day.qqq_weak, weak_day.conviction) == (L2_ARMED, True, CONVICTION_HIGH)
    assert (next_day.l2.state, next_day.qqq_weak, next_day.conviction) == (L2_ARMED, False, CONVICTION_MODERATE)
    assert weak_day.status == next_day.status == STATUS_DEVELOPING


def test_24_a_fired_name_keeps_the_fire_days_regime():
    ks = [50.0] * S + [48.0, 50.0, 49.0, 47.0, 46.0]  # fires on s+1
    df = frame(passes=[S], ks=ks, belows={S: 9.0})
    regimes = {S: 0.5, S + 1: 3.0, S + 2: 0.5, S + 3: 0.5}  # weak on the fire day only
    for t in (S + 1, S + 2, S + 3):
        result = graded(df, t, [S], regimes)
        assert result.l2.state == L2_CONFIRMED, t
        assert (result.qqq_weak, result.qqq_below_ema21_pct, result.conviction) == (True, 3.0, CONVICTION_HIGH), t
        assert result.qqq_today_below_ema21_pct == regimes[t]  # today's reading is kept apart, for the header
        assert result.status == STATUS_QUALIFIED


def test_25_capitulation_is_not_a_bonus():
    # Capitulation on the arm day (ROC -20%) with only 7% below EMA21: L1 makes it tier A on its own.
    df = frame(passes=[S], belows={S: 7.0}, rocs={S: -20.0})
    result = graded(df, S, [S], {S: 0.5})  # QQQ not weak
    assert result.l2.arm_tier == "A" and result.l2.capitulation_in_window is True
    assert result.conviction == CONVICTION_MODERATE  # A + not weak, not stepped up to High
    # The same name without capitulation and 7% below: tier B -> Low. Capitulation only moved the tier.
    plain = graded(frame(passes=[S], belows={S: 7.0}), S, [S], {S: 0.5})
    assert plain.l2.arm_tier == "B" and plain.conviction == CONVICTION_LOW
    # Row wording (UI section wins over the note's "Tier A, capitulation"): the bracket, no tier letter.
    row = {"status": STATUS_DEVELOPING, "l1_state": L1_PASS, "conviction": result.conviction, "diagnostics": result.diagnostics}
    text = plain_text(row_text(row))
    assert text.startswith("Oversold ✓ (deep, capitulation) Turn ↗") and "Tier" not in text


# --- #26-#36, #41: the row text -----------------------------------------------------------------

def plain_text(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def row(status, l2, conviction=None, l1=L1_PASS, **fields) -> dict:
    """A stored row from field values only: `fields` are the diagnostics (sb_ prefix added)."""
    return {
        "ticker": fields.pop("ticker", "AAA"), "status": status, "l1_state": l1, "l2_state": l2,
        "conviction": conviction,
        "diagnostics": {"sb_l2_state": l2, "sb_conviction": conviction, **{f"sb_{k}": v for k, v in fields.items()}},
    }


def text_of(**kwargs) -> str:
    return plain_text(short_bursts.reason_for(row(**kwargs))[0])


def test_26_qualified_fired_today():
    text = text_of(
        status=STATUS_QUALIFIED, l2=L2_CONFIRMED, conviction="High", sessions_since_fire=0, arm_tier="A",
        capitulation_in_window=True, arm_date="2026-11-20",
    )
    assert text == "Oversold ✓ (deep, capitulation) Turn ✓ (K up today, 5d left) | Conviction: High"
    assert "\n" not in text  # nothing under it


def test_27_qualified_fired_two_sessions_ago():
    text = text_of(
        status=STATUS_QUALIFIED, l2=L2_CONFIRMED, conviction="Moderate", sessions_since_fire=2, arm_tier="A",
        capitulation_in_window=False, arm_date="2026-11-20",
    )
    assert text == "Oversold ✓ (deep) Turn ✓ (K up 2d ago, 3d left) | Conviction: Moderate"


def test_28_last_day_on_the_board():
    text = text_of(
        status=STATUS_QUALIFIED, l2=L2_CONFIRMED, conviction="High", sessions_since_fire=SB_ROW_VALID_SESSIONS,
        arm_tier="A", arm_date="2026-11-20",
    )
    assert "Turn ✓ (K up 5d ago, last day)" in text


def test_29_developing_waiting():
    text = text_of(
        status=STATUS_DEVELOPING, l2=L2_ARMED, conviction="Moderate", days_left=2, arm_tier="B", arm_date="2026-11-25"
    )
    assert text == "Oversold ✓ (shallow) Turn ↗ (waiting, 2d left) | Conviction: Moderate"


def test_30_developing_last_day():
    text = text_of(status=STATUS_DEVELOPING, l2=L2_ARMED, conviction="Low", days_left=0, arm_tier="B", arm_date="2026-11-24")
    assert "Turn ↗ (waiting, last day)" in text


def test_31_developing_low_conviction_confirmed():
    text = text_of(
        status=STATUS_DEVELOPING, l2=L2_CONFIRMED, conviction="Low", sessions_since_fire=0, arm_tier="B", arm_date="2026-11-27"
    )
    assert text == "Oversold ✓ (shallow) Turn ✓ (K up today, 5d left) | Conviction: Low"


def test_32_oversold_stays_a_check_after_the_bounce_starts():
    text = text_of(
        status=STATUS_QUALIFIED, l2=L2_CONFIRMED, conviction="High", l1=L1_FAIL, sessions_since_fire=1, arm_tier="A",
        arm_date="2026-11-25",
    )
    assert text.startswith("Oversold ✓") and "✕" not in text
    # Without a live episode a failing L1 is a cross.
    assert text_of(status=STATUS_MONITORED, l2=L2_NONE, l1=L1_FAIL) == "Oversold ✕ Turn –"


@pytest.mark.parametrize(
    "state, words",
    [
        (L2_EXPIRED, "window ended"), (L2_INVALIDATED, "broke burst low"),
        (L2_COMPLETED, "target reached"), (L2_LAPSED, "signal aged out"),
    ],
)
def test_33_monitored_detail_words(state, words):
    # Live episode (arm date set), tier and capitulation stored - none of it shows on a Monitored row.
    text = text_of(status=STATUS_MONITORED, l2=state, arm_date="2026-11-20", arm_tier="A", capitulation_in_window=True)
    assert text == f"Oversold ✓ Turn ✕ ({words})"


def test_34_monitored_l1_failed_no_episode():
    assert text_of(status=STATUS_MONITORED, l2=L2_NONE, l1=L1_FAIL) == "Oversold ✕ Turn –"


def test_35_not_enough_history():
    text = text_of(status=STATUS_MONITORED, l2=L2_NOT_EVALUABLE, l1=L1_NOT_EVALUABLE)
    assert text == "Oversold (not enough history yet) Turn –"


def test_36_missing_values_do_not_error():
    assert plain_text(short_bursts.reason_for({"status": STATUS_MONITORED})[0]) == "Oversold – Turn –"
    assert plain_text(short_bursts.reason_for({})[0]) == "Oversold – Turn –"
    assert plain_text(short_bursts.reason_for({"status": STATUS_MONITORED, "diagnostics": None})[0]) == "Oversold – Turn –"
    # A graded row missing its fields still renders.
    assert plain_text(short_bursts.reason_for({"status": STATUS_QUALIFIED, "l1_state": L1_PASS, "l2_state": L2_CONFIRMED})[0]) == (
        "Oversold ✓ Turn ✓ | Conviction: –"
    )


def test_37_regime_header_text():
    assert regime_text(3.1) == "QQQ 3.1% below its 21-day average - weak"
    assert regime_text(1.2) == "QQQ 1.2% below its 21-day average - not weak"
    assert regime_text(-0.8) == "QQQ 0.8% above its 21-day average - not weak"
    assert regime_text(None) == "QQQ regime unknown"
    assert regime_text(2.0) == "QQQ 2.0% below its 21-day average - weak"  # 2.0 or more is weak
    assert regime_text(1.99) == "QQQ 2.0% below its 21-day average - not weak"  # judged on the raw value
    assert regime_text(0.0) == "QQQ 0.0% below its 21-day average - not weak"


def test_37b_header_comes_from_the_newest_session_of_the_data():
    def stored(session, pct):
        return {"evaluated_session": session, "diagnostics": {"sb_qqq_today_below_ema21_pct": pct}}

    data = {"results": [stored("2026-11-25", 5.0), stored("2026-11-27", 3.1), stored("2026-11-27", 3.1)]}
    assert regime_header(data) == "QQQ 3.1% below its 21-day average - weak"
    assert regime_header({"results": [stored("2026-11-27", None)]}) == "QQQ regime unknown"
    assert regime_header({"results": []}) is None and regime_header({}) is None


def test_38_sort_order():
    def fired(ticker, conviction, since, status=STATUS_QUALIFIED):
        return row(status, L2_CONFIRMED, conviction, ticker=ticker, sessions_since_fire=since)

    def armed(ticker, conviction, left):
        return row(STATUS_DEVELOPING, L2_ARMED, conviction, ticker=ticker, days_left=left)

    qualified = [
        fired("CCC", "Moderate", 0), fired("AAA", "High", 2), fired("DDD", "High", 0), fired("BBB", "High", 0),
    ]
    assert [r["ticker"] for r in sorted(qualified, key=sort_key)] == ["BBB", "DDD", "AAA", "CCC"]
    developing = [
        armed("T1", "High", 2), armed("T4", "Low", 3), fired("T5", "Low", 0, STATUS_DEVELOPING),
        armed("T3", "Moderate", 1), armed("T2", "High", 0), armed("T6", "Low", 1),
    ]
    assert [r["ticker"] for r in sorted(developing, key=sort_key)] == ["T2", "T1", "T3", "T5", "T6", "T4"]
    monitored = [row(STATUS_MONITORED, L2_NONE, ticker=t) for t in ("MMM", "AAA", "ZZZ")]
    assert [r["ticker"] for r in sorted(monitored, key=sort_key)] == ["AAA", "MMM", "ZZZ"]


def test_41_old_and_extra_copy_is_absent_and_no_row_has_a_third_line():
    rows = [
        row(STATUS_QUALIFIED, L2_CONFIRMED, "High", sessions_since_fire=0, arm_tier="A", capitulation_in_window=True, arm_date="d"),
        row(STATUS_DEVELOPING, L2_ARMED, "Low", days_left=2, arm_tier="B", arm_date="d"),
        row(STATUS_MONITORED, L2_EXPIRED, arm_date="d"),
        row(STATUS_MONITORED, L2_INVALIDATED, arm_date="d"),
        row(STATUS_MONITORED, L2_COMPLETED, arm_date="d"),
        row(STATUS_MONITORED, L2_LAPSED, arm_date="d"),
        row(STATUS_MONITORED, L2_NONE, l1=L1_FAIL),
        row(STATUS_MONITORED, L2_NOT_EVALUABLE, l1=L1_NOT_EVALUABLE),
    ]
    for r in rows:
        html = short_bursts.reason_for(r)[0]
        text = plain_text(html)
        for word in ("Score", "/5", "Strength", "Pullback", "Trend", "Tier", "QQQ", "Target", "Burst low"):
            assert word not in text, (word, text)
        assert "\n" not in html and "<br" not in html and "<div" not in html  # one line, no third line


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
    assert result.qqq_weak is None and result.qqq_today_below_ema21_pct is None


# --- the events file -----------------------------------------------------------------------------

def episode_row(state, status, **diag) -> dict:
    base = {
        "sb_arm_date": "2026-11-20", "sb_arm_tier": "A", "sb_l2_state": state, "sb_conviction": "High",
        "sb_capitulation_in_window": True, "sb_qqq_weak": True,
    }
    return {"evaluated_session": "2026-11-27", "status": status, "diagnostics": {**base, **diag}}


def read_events(tmp_path) -> list[dict]:
    with open(tmp_path / events.EVENTS_FILENAME, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_events_file_has_one_row_per_episode_and_is_updated_in_place(tmp_path):
    armed = episode_row(L2_ARMED, STATUS_DEVELOPING)
    events.update_events({"AAA": armed}, str(tmp_path))
    [first] = read_events(tmp_path)
    assert list(first) == list(events.FIELDS)
    assert (first["ticker"], first["arm_date"], first["arm_tier"], first["l2_state"], first["status"]) == (
        "AAA", "2026-11-20", "A", "ARMED", "DEVELOPING"
    )
    assert first["fire_date"] == "" and first["qqq_weak"] == "" and first["end_date"] == ""  # not fired yet
    # Fired, then completed: the same row, rewritten.
    fired = episode_row(L2_CONFIRMED, STATUS_QUALIFIED, sb_fire_date="2026-11-23", sb_window_day_of_fire=1)
    events.update_events({"AAA": fired}, str(tmp_path))
    done = episode_row(
        L2_COMPLETED, STATUS_MONITORED, sb_fire_date="2026-11-23", sb_window_day_of_fire=1, sb_end_date="2026-11-25",
        sb_sessions_fire_to_end=2,
    )
    events.update_events({"AAA": done}, str(tmp_path))
    [last] = read_events(tmp_path)
    assert (last["fire_date"], last["window_day_of_fire"], last["qqq_weak"], last["conviction"]) == ("2026-11-23", "1", "true", "High")
    assert (last["l2_state"], last["status"], last["end_date"], last["sessions_fire_to_end"]) == (
        "COMPLETED", "MONITORED", "2026-11-25", "2"
    )
    assert last["capitulation_in_window"] == "true"


def test_events_file_gets_a_new_row_for_a_new_episode_and_leaves_other_tickers_alone(tmp_path):
    events.update_events({"AAA": episode_row(L2_ARMED, STATUS_DEVELOPING), "BBB": episode_row(L2_ARMED, STATUS_DEVELOPING)}, str(tmp_path))
    events.update_events({"AAA": episode_row(L2_ARMED, STATUS_DEVELOPING, sb_arm_date="2026-12-08")}, str(tmp_path))
    keys = [(r["ticker"], r["arm_date"]) for r in read_events(tmp_path)]
    assert sorted(keys) == [("AAA", "2026-11-20"), ("AAA", "2026-12-08"), ("BBB", "2026-11-20")]


def test_events_rows_without_an_episode_write_nothing(tmp_path):
    none = {"evaluated_session": "2026-11-27", "status": STATUS_MONITORED, "diagnostics": {"sb_arm_date": None, "sb_l2_state": L2_NONE}}
    events.update_events({"AAA": none}, str(tmp_path))
    assert not (tmp_path / events.EVENTS_FILENAME).exists()


def test_a_running_episode_that_ages_out_between_runs_is_closed(tmp_path):
    # Fired on 2026-11-20 (Fri); last seen CONFIRMED. The next run no longer has a live episode.
    running = episode_row(L2_CONFIRMED, STATUS_QUALIFIED, sb_fire_date="2026-11-20", sb_arm_date="2026-11-19")
    events.update_events({"AAA": running}, str(tmp_path))
    gone = {"evaluated_session": "2026-12-01", "status": STATUS_MONITORED, "diagnostics": {"sb_arm_date": None, "sb_l2_state": L2_NONE}}
    events.update_events({"AAA": gone}, str(tmp_path))
    [closed] = read_events(tmp_path)
    # Six sessions after 2026-11-20: 23, 24, 25, 27 (Thanksgiving the 26th), 30, then 2026-12-01.
    assert (closed["l2_state"], closed["status"], closed["end_date"], closed["sessions_fire_to_end"]) == (
        "LAPSED", "MONITORED", "2026-12-01", "6"
    )
    # An unfired one expires: the window ends on the 4th session after the arm day.
    events.update_events({"BBB": episode_row(L2_ARMED, STATUS_DEVELOPING, sb_arm_date="2026-11-23")}, str(tmp_path))
    events.update_events({"BBB": gone}, str(tmp_path))
    bbb = [r for r in read_events(tmp_path) if r["ticker"] == "BBB"][0]
    assert (bbb["l2_state"], bbb["end_date"], bbb["fire_date"]) == ("EXPIRED", "2026-11-30", "")


def test_unchanged_events_are_not_rewritten(tmp_path):
    events.update_events({"AAA": episode_row(L2_ARMED, STATUS_DEVELOPING)}, str(tmp_path))
    path = tmp_path / events.EVENTS_FILENAME
    before = path.stat().st_mtime_ns
    events.update_events({"AAA": episode_row(L2_ARMED, STATUS_DEVELOPING)}, str(tmp_path))
    assert path.stat().st_mtime_ns == before


# --- the dashboard -----------------------------------------------------------------------------

WATCHLIST = "ai_trade_names"


def watchlist_tickers() -> list[str]:
    data = json.loads((ROOT / "watchlists" / f"{WATCHLIST}.json").read_text(encoding="utf-8"))
    return sorted(e["ticker"] for e in data["tickers"])


def stored_row(ticker, status, l2, conviction=None, l1=L1_PASS, **fields) -> dict:
    group = {STATUS_QUALIFIED: "qualified", STATUS_DEVELOPING: "developing", STATUS_MONITORED: "other"}[status]
    made = row(status, l2, conviction, l1=l1, ticker=ticker, **fields)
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


def test_38_dashboard_sections_follow_the_sort_order_and_show_the_header_once(tmp_path, monkeypatch):
    t = watchlist_tickers()
    sb_rows = [
        stored_row(t[0], STATUS_QUALIFIED, L2_CONFIRMED, "Moderate", sessions_since_fire=0, arm_tier="A", arm_date="d"),
        stored_row(t[1], STATUS_QUALIFIED, L2_CONFIRMED, "High", sessions_since_fire=2, arm_tier="A", arm_date="d"),
        stored_row(t[2], STATUS_QUALIFIED, L2_CONFIRMED, "High", sessions_since_fire=0, arm_tier="A", arm_date="d"),
        stored_row(t[3], STATUS_DEVELOPING, L2_ARMED, "Low", days_left=3, arm_tier="B", arm_date="d"),
        stored_row(t[4], STATUS_DEVELOPING, L2_ARMED, "High", days_left=2, arm_tier="A", arm_date="d"),
        stored_row(t[5], STATUS_DEVELOPING, L2_CONFIRMED, "Low", sessions_since_fire=1, arm_tier="B", arm_date="d"),
        stored_row(t[6], STATUS_DEVELOPING, L2_ARMED, "Moderate", days_left=1, arm_tier="B", arm_date="d"),
    ]
    at, _ = run_dashboard(tmp_path, monkeypatch, sb_rows)
    assert ticker_order(at) == [t[2], t[1], t[0], t[4], t[6], t[5], t[3]]
    html = page_html(at)
    assert html.count("QQQ 3.1% below its 21-day average - weak") == 1  # once, inside the open accordion
    # ...after Short Bursts' own header (section titles are markdown, so only the html elements are ordered here).
    assert html.index("Short Bursts") < html.index("QQQ 3.1% below")
    assert "3 Qualified" in html and "4 Developing" in html and "0 Monitored" in html
    # The Short Bursts section comes after Momentum Continuation's.
    assert html.index("Momentum Continuation") < html.index("Short Bursts")


def test_regime_line_belongs_to_the_open_accordion(tmp_path, monkeypatch):
    t = watchlist_tickers()
    sb_rows = [stored_row(t[0], STATUS_QUALIFIED, L2_CONFIRMED, "High", sessions_since_fire=0, arm_tier="A", arm_date="d")]
    at, _ = run_dashboard(tmp_path, monkeypatch, sb_rows)
    assert "QQQ 3.1% below its 21-day average - weak" in page_html(at)
    at.button(key=f"sd_setup_toggle_{WATCHLIST}_{SB}").click().run()  # collapse Short Bursts
    assert not at.exception, [e.value for e in at.exception]
    assert "QQQ 3.1% below its 21-day average" not in page_html(at)  # the line collapses with the accordion
    assert "Momentum Continuation" in page_html(at)  # MC's header is unaffected


def test_dashboard_monitored_rows_and_unknown_regime(tmp_path, monkeypatch):
    t = watchlist_tickers()
    sb_rows = [
        stored_row(t[1], STATUS_MONITORED, L2_EXPIRED, arm_date="d"),
        stored_row(t[0], STATUS_MONITORED, L2_NONE, l1=L1_FAIL),
        stored_row(t[2], STATUS_MONITORED, L2_NOT_EVALUABLE, l1=L1_NOT_EVALUABLE),
    ]
    at, _ = run_dashboard(tmp_path, monkeypatch, sb_rows, today_pct=None)
    at.button(key=f"sd_setup_toggle_{WATCHLIST}_{SB}").click().run()
    at.toggle(key=f"sd_other_{WATCHLIST}_{SB}").set_value(True).run()
    assert not at.exception, [e.value for e in at.exception]
    assert ticker_order(at) == [t[0], t[1], t[2]]  # A to Z
    text = plain_text(page_html(at))
    assert "QQQ regime unknown" in text
    assert "Oversold ✓ Turn ✕ (window ended)" in text and "Oversold ✕ Turn –" in text
    assert "Oversold (not enough history yet) Turn –" in text
    assert "None" not in text


def test_39_pins_are_kept_apart_from_mc_and_a_pinned_name_stays_when_it_turns_monitored(tmp_path, monkeypatch):
    t = watchlist_tickers()
    pinned = t[0]
    mc_row = {
        "ticker": pinned, "name": f"{pinned} Inc", "status": "DEVELOPING", "ui_group": "developing",
        "evaluated_session": "2026-11-27", "l1_state": "PASS", "diagnostics": {},
    }
    # Pinned on an earlier night while Qualified (and its MC counterpart pinned too); now Monitored.
    sb_rows = [stored_row(pinned, STATUS_MONITORED, L2_COMPLETED, arm_date="d")]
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


def test_39b_pinning_a_short_bursts_row_writes_under_its_own_key(tmp_path, monkeypatch):
    t = watchlist_tickers()
    sb_rows = [stored_row(t[0], STATUS_QUALIFIED, L2_CONFIRMED, "High", sessions_since_fire=0, arm_tier="A", arm_date="d")]
    at, store = run_dashboard(tmp_path, monkeypatch, sb_rows)
    at.button(key=f"sd_pinoff_row_{SB}_{t[0]}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert [(p["setup"], p["ticker"]) for p in store.files[pins.PINS_PATH][0]["pins"]] == [(SB, t[0])]
    assert store.files[pins.PINS_PATH][0]["pins"][0]["pinned_group"] == "qualified"
