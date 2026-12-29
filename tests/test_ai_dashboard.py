"""The dashboard side of the AI chart review (src/ai_reviews.py): header badge, row flags, the flyout,
dismiss and thumbs. A copy of app.py runs from a temporary folder beside fixture results, state and
ai/logs/dashboard.jsonl, against an in-memory user-data store; watchlists and src/ are the real ones.

AppTest cannot rerun a dialog on its own, so the multi-step feedback tests draw the flyout's body directly
(render_flyout). How it looks is not checked here."""

import json
import shutil
from pathlib import Path

import pytest
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from ai import contracts
from src import ai_reviews, user_store
from src.user_store import MemoryBackend, StoreError

ROOT = Path(__file__).resolve().parent.parent
WATCHLIST = "master_watchlist"
MC, SB = "momentum_continuation", "short_bursts"


def _watchlist_tickers(watchlist_id=WATCHLIST) -> list[str]:
    doc = json.loads((ROOT / "watchlists" / f"{watchlist_id}.json").read_text(encoding="utf-8"))
    return sorted(e["ticker"] for e in doc["tickers"])


PRIMED, DEVELOPING, MONITORED, ERRORED, PLAIN = _watchlist_tickers()[:5]


def verdict(ticker, session, *, setup=SB, starred=False, answer="NO", text=None, reviewed_at=None):
    result = {
        "ticker": ticker,
        "verdict": "YES" if starred else answer,
        "confidence": "high",
        "attention": False,
        "rationale": f"Narrative {ticker} {session}" if text is None else text,
        "strongest_signal": "STRUCTURED-FIELD",
    }
    reviewed_at = reviewed_at or f"{session}T23:00:00Z"
    return contracts.verdict_record(
        setup, ticker, session, result,
        reviewed_at=reviewed_at, captured_at=reviewed_at, model="m", coaching_hash="h",
    )


def failure(ticker, session, reason=contracts.ERROR_API, *, setup=SB):
    return contracts.error_record(
        setup, ticker, session, reason, "DETAIL-TEXT",
        reviewed_at=f"{session}T23:00:00Z", attempt=1, model="m", coaching_hash="h",
    )


FLAGGED = verdict(PRIMED, "2026-12-05", starred=True)
QUIET = verdict(MONITORED, "2026-12-03")
FAILED = failure(ERRORED, "2026-12-04")


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: None)
    yield
    # app.py's catch-up trigger is a cached resource; left filled, later test files would never call it.
    st.cache_resource.clear()


@pytest.fixture
def folder(tmp_path):
    shutil.copy(ROOT / "app.py", tmp_path / "app.py")
    groups = {PRIMED: "primed", DEVELOPING: "developing", MONITORED: "other", ERRORED: "developing", PLAIN: "primed"}
    rows = [{"ticker": t, "ui_group": g, "evaluated_session": "2026-12-05"} for t, g in groups.items()]
    setups = {setup: {"results": rows, "errors": []} for setup in (MC, SB)}
    (tmp_path / "results").mkdir()
    for watchlist_id in (WATCHLIST, "ai_trade_names"):
        (tmp_path / "results" / f"{watchlist_id}.json").write_text(json.dumps({"setups": setups}), encoding="utf-8")
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "refresh_queue.json").write_text(json.dumps({"remaining": []}), encoding="utf-8")
    return tmp_path


@pytest.fixture
def store(monkeypatch):
    mem = MemoryBackend()
    monkeypatch.setattr(user_store, "TEST_BACKEND", mem)
    return mem


@pytest.fixture
def no_token(monkeypatch):
    monkeypatch.setattr(user_store, "TEST_BACKEND", None)
    monkeypatch.setattr(user_store, "TOKEN_SECRET_NAME", "NO_SUCH_SECRET_FOR_TESTS")


def write_log(folder, *records):
    contracts.write_records(str(folder / contracts.DASHBOARD_LOG), list(records))


def ok(at):
    assert not at.exception, [e.value for e in at.exception]
    return at


def run_app(folder, watchlist_id=WATCHLIST):
    at = AppTest.from_file(str(folder / "app.py"), default_timeout=60)
    at.secrets["APP_PASSWORD"] = "test-password"  # so no local secrets.toml is needed
    at.session_state["authenticated"] = True
    at.session_state["selected_watchlist_id"] = watchlist_id
    return ok(at.run())


def keys(at, prefix):
    return [b.key for b in at.button if b.key and b.key.startswith(prefix)]


def badge(at, setup=SB):
    found = [b for b in at.button if b.key and b.key.startswith("sd_ai_badge_") and b.key.endswith(f"_{setup}")]
    return found[0] if found else None


def page_html(at):
    return "\n".join(str(h.value) for h in at.html)


def captions(at):
    return [c.value for c in at.caption]


def dismissed(store):
    doc, _ = store.files.get(contracts.DISMISSALS_PATH, ({"dismissed": []}, 0))
    return doc["dismissed"]


def feedback(store):
    doc, _ = store.files.get(contracts.FEEDBACK_PATH, ({"entries": []}, 0))
    return doc["entries"]


def tab(at, label):
    return next(t for t in at.tabs if t.label == label)


def tab_text(at, label):
    return [str(h.value) for h in tab(at, label).get("html")]


# ---- badge -----------------------------------------------------------------------------------


def test_no_log_means_no_badge_no_flags_and_no_dismissals_call(folder, store, monkeypatch):
    reads = []
    real_read = store.read
    monkeypatch.setattr(store, "read", lambda path: reads.append(path) or real_read(path))
    at = run_app(folder)
    assert keys(at, "sd_ai_") == [] and keys(at, "sd_aiflag_") == []
    assert contracts.DISMISSALS_PATH not in reads
    assert "sd-setup-header-ai" not in page_html(at)


def test_badge_counts_the_flagged_rows_and_the_starred_names_of_its_own_setup(folder, store):
    write_log(folder, FLAGGED, QUIET, verdict(DEVELOPING, "2026-12-05", starred=True))
    at = run_app(folder)
    assert badge(at, SB).label == f"{ai_reviews.FLAG} 3 {ai_reviews.STAR} 2"
    assert badge(at, MC) is None


@pytest.mark.parametrize("record", [QUIET, FAILED], ids=["unstarred verdict", "error only"])
def test_badge_has_no_star_when_no_name_is_starred(folder, store, record):
    write_log(folder, record)
    assert badge(run_app(folder)).label == f"{ai_reviews.FLAG} 1"


def test_a_name_counts_once_however_many_entries_it_has(folder, store):
    write_log(folder, verdict(PRIMED, "2026-12-04", starred=True), FLAGGED)
    assert badge(run_app(folder)).label == f"{ai_reviews.FLAG} 1 {ai_reviews.STAR} 1"


def test_a_starred_name_that_left_the_board_is_counted_by_the_star_only(folder, store):
    gone = _watchlist_tickers()[5]  # in the watchlist, with no row in the results
    write_log(folder, verdict(gone, "2026-12-05", starred=True))
    assert badge(run_app(folder)).label == f"{ai_reviews.FLAG} 0 {ai_reviews.STAR} 1"


def test_badge_and_flyout_follow_the_selected_watchlist(folder, store):
    outside = sorted(set(_watchlist_tickers()) - set(_watchlist_tickers("ai_trade_names")))[0]
    write_log(folder, verdict(outside, "2026-12-05", starred=True))
    assert badge(run_app(folder)).label.endswith(f"{ai_reviews.STAR} 1")
    assert badge(run_app(folder, "ai_trade_names")) is None


def test_clicking_the_badge_leaves_the_accordion_as_it_was(folder, store):
    write_log(folder, FLAGGED)
    at = run_app(folder)
    open_key = f"setup_open_{WATCHLIST}_{SB}"
    before = at.session_state[open_key]
    ok(badge(at).click().run())
    assert at.session_state[open_key] == before

    at.session_state[open_key] = False  # and the badge is still there on a closed header
    ok(at.run())
    ok(badge(at).click().run())
    assert at.session_state[open_key] is False
    assert [t.label for t in at.tabs] == [ai_reviews.TAB_QUEUE, ai_reviews.TAB_ALL]


# ---- row flags -------------------------------------------------------------------------------


def test_flags_only_on_rows_with_entries_including_monitored_ones(folder, store):
    write_log(folder, FLAGGED, QUIET, FAILED)
    at = run_app(folder)
    assert set(keys(at, "sd_aiflag_")) == {f"sd_aiflag_on_{SB}_{PRIMED}", f"sd_aiflag_off_{SB}_{ERRORED}"}

    ok(at.toggle(key=f"sd_other_{WATCHLIST}_{SB}").set_value(True).run())
    assert f"sd_aiflag_off_{SB}_{MONITORED}" in keys(at, "sd_aiflag_")
    assert f"sd_pinoff_row_{SB}_{MONITORED}" not in keys(at, "sd_pin")  # Monitored rows have no pin
    assert f"sd_pinoff_row_{SB}_{PLAIN}" in keys(at, "sd_pin")  # a row without entries keeps just its pin


def test_a_dimmed_row_keeps_its_flag(folder, store):
    (folder / "state" / "refresh_queue.json").write_text(json.dumps({"remaining": [PRIMED]}), encoding="utf-8")
    write_log(folder, FLAGGED)
    at = run_app(folder)
    assert "sd-row-stale" in page_html(at)
    assert f"sd_aiflag_on_{SB}_{PRIMED}" in keys(at, "sd_aiflag_")


def test_flags_show_without_a_token(folder, no_token):
    write_log(folder, FLAGGED)
    at = run_app(folder)
    assert keys(at, "sd_aiflag_") == [f"sd_aiflag_on_{SB}_{PRIMED}"]
    assert keys(at, "sd_pin") == []


# ---- the flyout ------------------------------------------------------------------------------


def test_queue_holds_flagged_verdicts_and_all_verdicts_holds_everything_newest_first(folder, store):
    write_log(folder, QUIET, FAILED, FLAGGED)
    at = run_app(folder)
    ok(badge(at).click().run())

    queue = tab_text(at, ai_reviews.TAB_QUEUE)
    assert len(queue) == 1 and '12/5 · <span class="sd-ai-yes">YES</span>' in queue[0]
    everything = tab_text(at, ai_reviews.TAB_ALL)
    assert [PRIMED in everything[0], ERRORED in everything[1], MONITORED in everything[2]] == [True] * 3
    assert f"{ERRORED} · 12/4<" in everything[1]  # no verdict after the date
    assert "Review failed: the model request did not go through." in everything[1]
    assert '12/3 · <span class="sd-ai-no">NO</span>' in everything[2] and f"Narrative {MONITORED}" in everything[2]
    assert not any("STRUCTURED-FIELD" in h or "DETAIL-TEXT" in h for h in queue + everything)


def test_entry_header_names_the_model_that_gave_the_verdict():
    result = {"ticker": PRIMED, "verdict": "NO", "rationale": "text"}
    record = {"ticker": PRIMED, "session": "2026-12-05", "kind": contracts.KIND_VERDICT, "result": result}
    head = ai_reviews._entry_html({**record, "model": "claude-haiku-5-5"})
    assert '<span class="sd-ai-model">claude-haiku-5-5</span></div>' in head
    escaped = ai_reviews._entry_html({**record, "model": "<img src=x>"})
    assert "<img" not in escaped and "&lt;img src=x&gt;" in escaped
    for missing in (record, {**record, "model": None}, {**record, "model": ""}):
        assert "sd-ai-model" not in ai_reviews._entry_html(missing)
    failed = {**record, "kind": contracts.KIND_ERROR, "model": "gemma-4-31b-it", "error": {}}
    assert "sd-ai-model" not in ai_reviews._entry_html(failed)


def test_only_verdicts_get_thumbs_and_only_the_queue_gets_dismiss(folder, store):
    write_log(folder, FAILED, FLAGGED)
    at = run_app(folder)
    ok(badge(at).click().run())
    assert keys(at, "sd_ai_dismiss_") == [f"sd_ai_dismiss_{FLAGGED['id']}"]
    for direction in ("up", "down"):
        assert set(keys(at, f"sd_ai_{direction}_")) == {
            f"sd_ai_{direction}_queue|{FLAGGED['id']}",
            f"sd_ai_{direction}_all|{FLAGGED['id']}",
        }


def test_a_row_flag_opens_the_flyout_for_that_ticker(folder, store):
    write_log(folder, FLAGGED, verdict(DEVELOPING, "2026-12-05", starred=True), QUIET)
    at = run_app(folder)
    ok(at.button(key=f"sd_aiflag_on_{SB}_{PRIMED}").click().run())
    everything = tab_text(at, ai_reviews.TAB_ALL)
    assert len(everything) == 1 and PRIMED in everything[0]


def test_dismiss_saves_and_the_badge_and_flag_follow(folder, store):
    write_log(folder, FLAGGED)
    at = run_app(folder)
    ok(badge(at).click().run())
    ok(at.button(key=f"sd_ai_dismiss_{FLAGGED['id']}").click().run())
    ok(at.run())  # closing the dialog reruns the whole page (on_dismiss); AppTest has no close to click

    assert dismissed(store) == [FLAGGED["id"]]
    assert store.writes[-1][1] == f"[user-data] dismiss AI verdict {PRIMED} ({SB})"
    assert badge(at).label == f"{ai_reviews.FLAG} 1"
    assert keys(at, "sd_aiflag_") == [f"sd_aiflag_off_{SB}_{PRIMED}"]
    assert feedback(store) == []

    ok(badge(at).click().run())
    assert tab_text(at, ai_reviews.TAB_QUEUE) == []
    assert any(PRIMED in h for h in tab_text(at, ai_reviews.TAB_ALL))  # still in the history


def test_a_stored_dismissal_applies_on_load(folder, store):
    store.files[contracts.DISMISSALS_PATH] = (contracts.add_dismissal(contracts.empty_dismissals(), FLAGGED["id"]), 1)
    write_log(folder, FLAGGED)
    assert badge(run_app(folder)).label == f"{ai_reviews.FLAG} 1"


def test_an_old_flagged_verdict_leaves_the_window_once_dismissed(folder, store):
    old = verdict(PRIMED, "2026-12-01", starred=True)
    newer = [verdict(PRIMED, f"2026-12-0{day}") for day in (2, 3, 4)]
    write_log(folder, old, *newer)
    at = run_app(folder)
    ok(badge(at).click().run())
    assert len(tab_text(at, ai_reviews.TAB_ALL)) == 4
    ok(at.button(key=f"sd_ai_dismiss_{old['id']}").click().run())
    ok(badge(at).click().run())
    assert len(tab_text(at, ai_reviews.TAB_ALL)) == 3


def test_without_a_token_the_flyout_is_read_only(folder, no_token):
    write_log(folder, FLAGGED)
    at = run_app(folder)
    ok(badge(at).click().run())
    assert tab_text(at, ai_reviews.TAB_QUEUE) and keys(at, "sd_ai_up_") == [] and keys(at, "sd_ai_dismiss_") == []
    assert any(c.startswith("Read-only") and "NO_SUCH_SECRET_FOR_TESTS" in c for c in captions(at))


def test_unreadable_dismissals_leave_a_read_only_flyout_with_the_reason(folder, store):
    store.fail_reads = StoreError("GitHub unreachable: boom")
    write_log(folder, FLAGGED)
    at = run_app(folder)
    ok(badge(at).click().run())
    assert keys(at, "sd_ai_dismiss_") == []
    assert any("Read-only" in c and "GitHub unreachable: boom" in c for c in captions(at))


def test_a_failed_dismiss_changes_nothing_and_says_why(folder, store):
    write_log(folder, FLAGGED)
    at = run_app(folder)
    ok(badge(at).click().run())
    store.fail_next_write = StoreError("GitHub unreachable: boom")
    ok(at.button(key=f"sd_ai_dismiss_{FLAGGED['id']}").click().run())
    assert dismissed(store) == [] and badge(at).label == f"{ai_reviews.FLAG} 1 {ai_reviews.STAR} 1"
    assert "Couldn't save the dismissal" in at.session_state[ai_reviews.MESSAGE_KEY][2]


# ---- a bad log never breaks the page ---------------------------------------------------------


def test_damaged_and_repeated_lines_are_skipped(folder, store):
    log = folder / contracts.DASHBOARD_LOG
    write_log(folder, FLAGGED, FLAGGED, {**QUIET, "result": None}, {**QUIET, "id": "x", "session": 5})
    with open(log, "a", encoding="utf-8") as f:
        f.write("not json\n")
    at = run_app(folder)
    ok(badge(at).click().run())
    assert len(tab_text(at, ai_reviews.TAB_ALL)) == 1


def test_an_unreadable_log_is_reported_and_the_dashboard_still_renders(folder, store):
    log = folder / contracts.DASHBOARD_LOG
    log.parent.mkdir(parents=True)
    log.write_bytes(b"\xff\xfe\x00")
    at = run_app(folder)
    assert any(c.startswith("AI reviews unavailable") for c in captions(at))
    assert "Momentum Continuation" in page_html(at)


def test_model_text_cannot_inject_html_or_markdown(folder, store):
    hostile = '<img src=x onerror=alert(1)><script>x</script> [click](http://evil.example) ![i](http://evil.example/i)'
    write_log(folder, verdict(PRIMED, "2026-12-05", text=hostile, answer="<b>YES</b>"))
    at = run_app(folder)
    ok(badge(at).click().run())
    entry = tab_text(at, ai_reviews.TAB_ALL)[0]
    assert "<img" not in entry and "<script" not in entry and "<b>" not in entry
    assert "&lt;img" in entry and f"{PRIMED} · 12/5 · ?" in entry
    # Markdown is only dangerous where it is parsed: the text must reach no markdown element.
    assert not any("evil.example" in str(e.value) for e in [*at.markdown, *at.caption])


# ---- thumbs ----------------------------------------------------------------------------------


def _flyout_script(root: str, tickers: list):
    from src import ai_reviews, user_store

    def get_store():
        return user_store.UserStore(user_store.TEST_BACKEND)

    reviews = ai_reviews.load(root, set(tickers), get_store)
    ai_reviews.render_flyout(reviews.records, None, get_store)


@pytest.fixture
def flyout(folder, store):
    write_log(folder, FLAGGED)
    at = AppTest.from_function(_flyout_script, args=(str(folder), [PRIMED]), default_timeout=60)
    return ok(at.run())


def click(at, key):
    return ok(at.button(key=key).click().run())


def thumb(at, direction, where="queue"):
    return click(at, f"sd_ai_{direction}_{where}|{FLAGGED['id']}")


def press(at, name):
    key = keys(at, f"sd_ai_{name}_")[0]
    return click(at, key)


def test_opening_a_panel_saves_nothing(flyout, store):
    thumb(flyout, "up")
    assert len(flyout.text_area) == 1 and store.writes == []


def test_thumbs_up_may_be_submitted_without_a_note_and_does_not_dismiss(flyout, store):
    thumb(flyout, "up")
    press(flyout, "submit")
    [entry] = feedback(store)
    assert entry["direction"] == "up" and entry["note"] == ""
    assert (entry["ticker"], entry["session"], entry["ai_verdict"], entry["setup"]) == (PRIMED, "2026-12-05", "YES", SB)
    assert dismissed(store) == [] and len(flyout.text_area) == 0
    assert [s.value for s in flyout.success] == ["Feedback saved."]


def test_thumbs_down_needs_a_note(flyout, store):
    thumb(flyout, "down", where="all")
    flyout.text_area[0].input("   ")
    press(flyout, "submit")
    assert feedback(store) == [] and len(flyout.text_area) == 1
    assert any("Add a note" in w.value for w in flyout.warning)

    flyout.text_area[0].input("weekly was still accelerating\nsecond line")
    press(flyout, "submit")
    [entry] = feedback(store)
    assert entry["direction"] == "down" and entry["note"] == "weekly was still accelerating\nsecond line"


def test_close_discards_the_note(flyout, store):
    thumb(flyout, "down")
    flyout.text_area[0].input("half a thought")
    assert flyout.button(key=keys(flyout, "sd_ai_close_")[0]).label == "X"
    press(flyout, "close")
    assert len(flyout.text_area) == 0 and store.writes == []
    thumb(flyout, "down")
    assert flyout.text_area[0].value == ""


def test_a_failed_save_keeps_the_note_and_says_why(flyout, store):
    thumb(flyout, "down")
    flyout.text_area[0].input("keep me")
    store.fail_next_write = StoreError("GitHub unreachable: boom")
    press(flyout, "submit")
    assert feedback(store) == [] and flyout.text_area[0].value == "keep me"
    assert any("Couldn't save the feedback" in e.value for e in flyout.error)
    press(flyout, "submit")
    assert [e["note"] for e in feedback(store)] == ["keep me"]
