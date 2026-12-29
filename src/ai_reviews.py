"""Dashboard side of the AI chart review (docs/SwingDeck_AI_Master_SPEC.md 2.5): the setup header's
badge, a row's flag button, and the flyout with its Review Queue / All Verdicts tabs, dismiss and
thumbs up/down.

The pipeline writes the log (ai/logs/dashboard.jsonl, on `main`) and this only reads it. The app's own
two documents, dismissals and feedback, go to the user-data branch through src/user_store.py. The record
format and retention rules come from ai/contracts.py, so both sides agree on them.

Flag-only: nothing here changes a row's status, order or counts.

Everything in a log record that came from the model is untrusted. It reaches the page only HTML-escaped
inside st.html, which processes no markdown, so it cannot become a link, an image or markup.
"""

import html
import os
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable

import streamlit as st

from ai import contracts
from src import user_store

DISMISSALS_KEY = "ai_dismissals_doc"  # ai_dismissals.json for this session; None = dismiss/feedback unavailable
DISMISSALS_ERROR_KEY = "ai_dismissals_error"
DISMISSALS_RETRY_AT_KEY = "ai_dismissals_retry_at"  # time.monotonic() before which a failed load is not retried
DISMISSALS_RETRY_SECONDS = 30
PANEL_KEY = "ai_feedback_panel"  # the one open feedback panel: {"slot", "direction", "nonce"}
PANEL_COUNT_KEY = "ai_feedback_panel_count"
MESSAGE_KEY = "ai_message"  # (slot, kind, text): the outcome of the last action, shown under its entry

TAB_QUEUE, TAB_ALL = "Review Queue", "All Verdicts"
FLAG = "**AI**"  # the indicator on the header badge and the rows; CSS below draws it wide and heavy
STAR = "\u2605"  # on the header badge, ahead of the count of high-conviction names
CLOSE_KEY = "sd_ai_panel_close"
THUMBS = {"up": "\U0001f44d", "down": "\U0001f44e"}
ERROR_LINES = {
    contracts.ERROR_SCREENSHOT: "Review failed: the charts could not be captured.",
    contracts.ERROR_API: "Review failed: the model request did not go through.",
    contracts.ERROR_PARSE: "Review failed: the model's answer could not be read.",
}

StoreFactory = Callable[[], "user_store.UserStore | None"]

CSS = """
<style>
/* The badge is a real button sitting above the header's invisible full-size toggle button (z-index), in
   room the header reserves at its right end. It spans the header's own height (top to bottom, less the
   open header's margin) so it stays centred when the title wraps. */
.sd-setup-header-ai {
    padding-right: 6rem;
}
.sd-setup-header-ai.sd-setup-header-ai-star {
    padding-right: 8.5rem;  /* the badge also carries the star count */
}
div[class*="st-key-sd_ai_badge_"] {
    position: absolute !important;
    z-index: 2;
    top: 0;
    bottom: 1rem;
    right: 0.9rem;
    width: auto !important;
    height: auto !important;
    margin: 0 !important;
    display: flex;
    align-items: center;
}
div[class*="st-key-sd_ai_badge_closed_"] {
    bottom: 0;
}
div[class*="st-key-sd_ai_badge_"] button {
    background: rgba(245, 158, 11, 0.14) !important;
    border: 1px solid rgba(245, 158, 11, 0.45) !important;
    border-radius: 999px !important;
    padding: 0.1rem 0.7rem !important;
    white-space: nowrap;
}
div[class*="st-key-sd_ai_badge_"] button:hover {
    background: rgba(245, 158, 11, 0.3) !important;
}
/* At phone width the header's counts run past its right edge, so the badge moves up beside the title and
   the counts move to their own line. */
@media (max-width: 640px) {
    .sd-setup-header-ai {
        flex-wrap: wrap;
        row-gap: 0.3rem;
    }
    .sd-setup-header-ai .sd-setup-pills {
        white-space: normal;
        flex-shrink: 1;
        min-width: 0;
        margin-right: -5rem;
    }
    .sd-setup-header-ai-star .sd-setup-pills {
        margin-right: -7.5rem;
    }
    div[class*="st-key-sd_ai_badge_"] {
        top: 0.75rem;
        bottom: auto;
    }
}
/* The flag's column (the middle one of a list row's three) is a small share of the row, narrower than the
   flag on a mid-sized window. It keeps a minimum well over the label's width, and the text column, to its
   left, gives up the difference. */
@media (min-width: 641px) {
    div[data-testid="stHorizontalBlock"]:has(.sd-row-top):has(> div[data-testid="stColumn"]:nth-child(3)) {
        flex-wrap: nowrap !important;
    }
    div[data-testid="stHorizontalBlock"]:has(.sd-row-top) > div[data-testid="stColumn"]:first-child:nth-last-child(3) {
        min-width: 0 !important;
    }
    div[data-testid="stHorizontalBlock"]:has(.sd-row-top) > div[data-testid="stColumn"]:nth-child(2):nth-last-child(2) {
        min-width: 3.25rem !important;
    }
    /* Where pins are unavailable the row has two columns and the flag is in the last one. */
    div[data-testid="stHorizontalBlock"]:has(.sd-row-top)
        > div[data-testid="stColumn"]:has(div[class*="st-key-sd_aiflag_"]) {
        min-width: 3.25rem !important;
    }
}
/* The "AI" indicator itself (the bold part of a badge or flag label): wide, heavy and amber, about the
   size of an icon. */
div[class*="st-key-sd_ai_badge_"] button strong,
div[class*="st-key-sd_aiflag_"] button strong {
    font-family: "Arial Black", "Segoe UI Black", "Helvetica Neue", sans-serif;
    font-weight: 900;
    font-size: 0.95rem;
    letter-spacing: 0.08em;
    color: #f59e0b;
}
/* The header badge's count is set in the same face and size as "AI", so the two sit on one line. */
div[class*="st-key-sd_ai_badge_"] button p {
    font-family: "Arial Black", "Segoe UI Black", "Helvetica Neue", sans-serif;
    font-weight: 900;
    font-size: 0.95rem;
    line-height: 1.4;
}
/* Row flag: quiet until the name is in the review queue, then boxed in amber. Outside the row's HTML, so a
   dimmed (stale) row never dims it. */
div[class*="st-key-sd_aiflag_"] button {
    padding: 0.1rem 0.35rem !important;
    min-width: 3rem !important;  /* not sized to the label: browsers measure the same text differently */
    min-height: unset !important;
    border: 1px solid transparent !important;
    border-radius: 6px !important;
}
/* Streamlit cuts a button label that does not fit down to "A..". No layer inside this button may shrink
   below its text or truncate it. */
div[class*="st-key-sd_aiflag_"] button * {
    flex-shrink: 0 !important;
    min-width: max-content !important;
    overflow: visible !important;
    text-overflow: clip !important;
    white-space: nowrap !important;
}
div[class*="st-key-sd_aiflag_on_"] button {
    background: rgba(245, 158, 11, 0.28) !important;
    border-color: #f59e0b !important;
}
/* Where Streamlit stacks a row's columns (phone width), keep the flag and the pin side by side, and give a
   column with no button no line of its own. (.sd-row-top marks a list row; wall tiles do not have it.) */
@media (max-width: 640px) {
    div[data-testid="stHorizontalBlock"]:has(.sd-row-top) > div[data-testid="stColumn"]:not(:first-child) {
        flex: 0 0 auto !important;
        width: auto !important;
        min-width: 0 !important;
    }
    div[data-testid="stHorizontalBlock"]:has(.sd-row-top)
        > div[data-testid="stColumn"]:not(:first-child):not(:has(button)) {
        display: none;
    }
}
/* The side panel: three quarters of Streamlit's medium width, and never more than three quarters of a
   narrow screen. */
[data-testid="stDialog"] > div:has(div[class*="st-key-sd_ai_panel_close"]) {
    width: min(35.25rem, 75vw) !important;
}
[data-testid="stDialog"] > div:has(div[class*="st-key-sd_ai_panel_close"]) > [role="dialog"] {
    width: 100% !important;
}
/* Save: white with dark text. Close (the panel's) and X (the note's): red with white text. */
[role="dialog"] div[class*="st-key-sd_ai_submit_"] button {
    background: #ffffff !important;
    border-color: #ffffff !important;
    color: #0e1117 !important;
}
[role="dialog"] div[class*="st-key-sd_ai_close_"] button,
[role="dialog"] div[class*="st-key-sd_ai_panel_close"] button {
    background: #dc2626 !important;
    border-color: #dc2626 !important;
    color: #ffffff !important;
}
[role="dialog"] div[class*="st-key-sd_ai_submit_"] button:hover {
    background: #e2e8f0 !important;
}
[role="dialog"] div[class*="st-key-sd_ai_close_"] button:hover,
[role="dialog"] div[class*="st-key-sd_ai_panel_close"] button:hover {
    background: #b91c1c !important;
}
/* The side panel, recognised by its own Close button (the Settings dialog keeps its X). Close sits at the
   top right, on the title's line, in place of the X, and the title is the size of the setup's header. */
[role="dialog"]:has(div[class*="st-key-sd_ai_panel_close"]) button[aria-label="Close"] {
    display: none;
}
[role="dialog"]:has(div[class*="st-key-sd_ai_panel_close"]) h2 {
    font-size: 28px;
    padding-right: 6rem;  /* a long title wraps before it reaches Close */
}
@media (max-width: 640px) {
    [role="dialog"]:has(div[class*="st-key-sd_ai_panel_close"]) h2 {
        font-size: 20px;
    }
}
[role="dialog"] div[class*="st-key-sd_ai_panel_close"] {
    position: absolute;
    top: 1.35rem;
    right: 1.5rem;
    width: auto !important;
    z-index: 3;
}
.sd-ai-head {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    column-gap: 0.75rem;
    font-size: 1rem;
    font-weight: 600;
    color: #fafafa;
}
.sd-ai-yes {
    color: #4ade80;
}
.sd-ai-no {
    color: #f87171;
}
.sd-ai-model {
    margin-left: auto;  /* right edge, also when it wraps onto its own line */
    font-size: 0.75rem;
    font-weight: 400;
    opacity: 0.55;
}
.sd-ai-text {
    color: rgba(250, 250, 250, 0.8);
    line-height: 1.4;
    margin-top: 0.2rem;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
}
.sd-ai-failed {
    color: rgba(250, 250, 250, 0.55);
}
</style>
"""


# --- reading ----------------------------------------------------------------------------------


def _is_usable(record: dict) -> bool:
    """read_records() only checks that the top-level keys exist; this keeps a hand-damaged record
    from raising further down."""
    if not all(isinstance(record[k], str) for k in ("id", "kind", "setup", "ticker", "session", "reviewed_at")):
        return False
    if record["kind"] == contracts.KIND_VERDICT:
        return isinstance(record.get("result"), dict)
    return record["kind"] == contracts.KIND_ERROR


def _read_log(repo_root: str) -> list[dict]:
    records = contracts.read_records(os.path.join(repo_root, contracts.DASHBOARD_LOG))
    # One entry per id: a repeated line would give two widgets the same key.
    return list({r["id"]: r for r in records if _is_usable(r)}.values())


def _ensure_dismissals_loaded(get_store: StoreFactory) -> None:
    """Loads ai_dismissals.json once per browser session, the way app.py loads pins: a failure records
    why and is retried after DISMISSALS_RETRY_SECONDS, and nothing is marked as attempted before the
    attempt finishes, so a load Streamlit interrupts just runs again."""
    if st.session_state.get(DISMISSALS_KEY) is not None:
        return
    retry_at = st.session_state.get(DISMISSALS_RETRY_AT_KEY)
    if retry_at is not None and time.monotonic() < retry_at:
        return
    st.session_state.pop(DISMISSALS_RETRY_AT_KEY, None)

    try:
        store = get_store()
        if store is None:
            _record_load_failure(f"{user_store.TOKEN_SECRET_NAME} is not set in the app's secrets.")
            return
        doc = store.read(contracts.DISMISSALS_PATH, contracts.empty_dismissals)
        contracts.dismissed_ids(doc)  # a document of the wrong shape fails here, not while drawing the page
    except Exception as exc:  # noqa: BLE001 - nothing here may break the page or fail silently
        _record_load_failure(_reason(exc))
        return
    st.session_state[DISMISSALS_KEY] = doc
    st.session_state.pop(DISMISSALS_ERROR_KEY, None)


def _record_load_failure(reason: str) -> None:
    st.session_state[DISMISSALS_ERROR_KEY] = reason
    st.session_state[DISMISSALS_RETRY_AT_KEY] = time.monotonic() + DISMISSALS_RETRY_SECONDS


def _reason(exc: Exception) -> str:
    return str(exc) if isinstance(exc, user_store.StoreError) else f"{type(exc).__name__}: {exc}"


def _dismissed() -> set[str]:
    doc = st.session_state.get(DISMISSALS_KEY)
    return set() if doc is None else contracts.dismissed_ids(doc)


@dataclass(frozen=True)
class SetupReviews:
    """One setup's AI entries for the selected watchlist, as the header and the rows need them."""

    setup_id: str
    label: str
    records: list[dict]  # as logged; the flyout applies the rolling window itself after each dismiss
    with_entries: frozenset[str]
    queued: frozenset[str]  # names with a high-conviction entry not yet dismissed
    get_store: StoreFactory


@dataclass(frozen=True)
class Reviews:
    records: list[dict]
    get_store: StoreFactory
    error: str | None = None  # the log could not be read: shown on the page

    def for_setup(self, setup_id: str, label: str) -> SetupReviews:
        dismissed = _dismissed()
        records = [r for r in self.records if r["setup"] == setup_id]
        window = contracts.rolling_window(records, dismissed)
        queue = [r for r in window if contracts.in_review_queue(r, dismissed)]
        return SetupReviews(
            setup_id=setup_id,
            label=label,
            records=records,
            with_entries=frozenset(r["ticker"] for r in window),
            queued=frozenset(r["ticker"] for r in queue),
            get_store=self.get_store,
        )


def load(repo_root: str, watchlist_tickers: set[str], get_store: StoreFactory) -> Reviews:
    """The log, limited to the selected watchlist. Dismissals are only fetched when there is something
    to dismiss, so a dashboard without AI entries makes no extra GitHub call."""
    try:
        records = [r for r in _read_log(repo_root) if r["ticker"] in watchlist_tickers]
    except Exception as exc:  # noqa: BLE001 - an unreadable log hides the AI layer, never the dashboard
        return Reviews([], get_store, error=_reason(exc))
    if records:
        _ensure_dismissals_loaded(get_store)
    return Reviews(records, get_store)


# --- dashboard controls -----------------------------------------------------------------------


def badge_button(reviews: SetupReviews, key_suffix: str, is_open: bool, names_on_board: int) -> None:
    """The header's entry to the flyout. Call inside the header's container, only when there are entries.
    `names_on_board` is how many rows carry a flag. The star count can include a name that has left the board."""
    state = "open" if is_open else "closed"
    starred = f" {STAR} {len(reviews.queued)}" if reviews.queued else ""
    if st.button(f"{FLAG} {names_on_board}{starred}", key=f"sd_ai_badge_{state}_{key_suffix}"):
        _open_flyout(reviews, None)


def flag_button(reviews: SetupReviews, ticker: str) -> None:
    """A row's flag: the flyout, filtered to this ticker."""
    state = "on" if ticker in reviews.queued else "off"
    if st.button(FLAG, key=f"sd_aiflag_{state}_{reviews.setup_id}_{ticker}", type="tertiary"):
        _open_flyout(reviews, ticker)


def _open_flyout(reviews: SetupReviews, ticker: str | None) -> None:
    st.session_state.pop(PANEL_KEY, None)  # a panel left open last time is discarded, like its X button
    st.session_state.pop(MESSAGE_KEY, None)
    # Built per click because the title names the setup. on_dismiss="rerun": actions inside the panel rerun
    # only the panel, so the whole page is rerun when it closes to bring the badge and the flags up to date.
    panel = st.dialog(f"{reviews.label} - AI Review", width="medium", position="right", on_dismiss="rerun")
    panel(_flyout)(reviews.records, ticker, reviews.get_store)


# --- the flyout -------------------------------------------------------------------------------


def _flyout(records: list[dict], ticker: str | None, get_store: StoreFactory) -> None:
    if st.button("Close", key=CLOSE_KEY):
        st.rerun()  # the whole page, which leaves the panel closed and the counts current
    render_flyout(records, ticker, get_store)


def render_flyout(records: list[dict], ticker: str | None, get_store: StoreFactory) -> None:
    """The flyout's body. Reads dismissals from the session on every run, so a dismiss shows at once."""
    dismissed = _dismissed()
    entries = contracts.rolling_window(records, dismissed)
    if ticker is not None:
        entries = [r for r in entries if r["ticker"] == ticker]
    entries.reverse()  # newest first
    queue = [r for r in entries if contracts.in_review_queue(r, dismissed)]

    writable = st.session_state.get(DISMISSALS_KEY) is not None
    if not writable:
        why = st.session_state.get(DISMISSALS_ERROR_KEY) or "no user store."
        st.caption(f"Read-only, dismiss and feedback are off: {why}")

    # A ticker's flag opens on its whole history; the badge opens on what needs a look.
    queue_tab, all_tab = st.tabs([TAB_QUEUE, TAB_ALL], default=TAB_ALL if ticker is not None else TAB_QUEUE)
    with queue_tab:
        if not queue:
            st.caption("Nothing to review.")
        for record in queue:
            _render_entry(record, "queue", writable, get_store)
    with all_tab:
        if not entries:
            st.caption("No verdicts.")
        for record in entries:
            _render_entry(record, "all", writable, get_store)


def _short_date(session: str) -> str:
    try:
        day = date.fromisoformat(session)
    except ValueError:
        return session
    return f"{day.month}/{day.day}"


def _entry_html(record: dict) -> str:
    head = [html.escape(record["ticker"]), html.escape(_short_date(record["session"]))]
    model_tag = ""
    if record["kind"] == contracts.KIND_ERROR:
        error = record.get("error")
        reason = error.get("reason") if isinstance(error, dict) else None
        text = ERROR_LINES.get(str(reason), "Review failed: unknown reason.")
        text_class = "sd-ai-text sd-ai-failed"
    else:
        verdict = record["result"].get("verdict")
        if verdict in contracts.VERDICTS:
            head.append(f'<span class="sd-ai-{verdict.lower()}">{verdict}</span>')
        else:
            head.append("?")
        model = record.get("model")
        if isinstance(model, str) and model:
            model_tag = f'<span class="sd-ai-model">{html.escape(model)}</span>'
        rationale = record["result"].get("rationale")
        text = rationale if isinstance(rationale, str) else ""
        text_class = "sd-ai-text"
    return (
        f'<div class="sd-ai-head"><span>{" · ".join(head)}</span>{model_tag}</div>'
        f'<div class="{text_class}">{html.escape(text)}</div>'
    )


def _render_entry(record: dict, tab: str, writable: bool, get_store: StoreFactory) -> None:
    slot = f"{tab}|{record['id']}"  # a verdict appears in both tabs; its controls need distinct keys
    with st.container(border=True):
        st.html(_entry_html(record))
        if not writable or record["kind"] != contracts.KIND_VERDICT:
            return
        panel = st.session_state.get(PANEL_KEY)
        active = panel["direction"] if panel and panel["slot"] == slot else None
        with st.container(horizontal=True):
            for direction, icon in THUMBS.items():
                st.button(
                    icon,
                    key=f"sd_ai_{direction}_{slot}",
                    type="primary" if direction == active else "secondary",
                    on_click=_open_panel,
                    args=(slot, direction),
                )
            if tab == "queue":
                st.button("Dismiss", key=f"sd_ai_dismiss_{record['id']}", on_click=_dismiss, args=(record, get_store))
        message = st.session_state.get(MESSAGE_KEY)
        if message and message[0] == slot:
            _, kind, text = message
            {"saved": st.success, "warning": st.warning, "error": st.error}[kind](text)
        if active:
            _render_panel(record, panel, get_store)


def _render_panel(record: dict, panel: dict, get_store: StoreFactory) -> None:
    """The note behind a thumb. A form, so typing reruns nothing and only its two buttons act; Enter is
    not one of them. The widget key changes each time a panel opens, so a closed note never comes back."""
    nonce, direction = panel["nonce"], panel["direction"]
    note_key = f"sd_ai_note_{nonce}"
    with st.form(key=f"sd_ai_form_{nonce}", enter_to_submit=False):
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
            required = "required" if direction == "down" else "optional"
            st.markdown(f"{THUMBS[direction]} Note ({required})", width="content")
            st.form_submit_button("X", key=f"sd_ai_close_{nonce}", on_click=_close_panel)
        st.text_area("Note", key=note_key, label_visibility="collapsed")
        st.form_submit_button(
            "Save",
            key=f"sd_ai_submit_{nonce}",
            type="primary",
            on_click=_submit,
            args=(record, direction, note_key, panel["slot"], get_store),
        )


# --- actions (button callbacks) ---------------------------------------------------------------


def _open_panel(slot: str, direction: str) -> None:
    nonce = st.session_state.get(PANEL_COUNT_KEY, 0) + 1
    st.session_state[PANEL_COUNT_KEY] = nonce
    st.session_state[PANEL_KEY] = {"slot": slot, "direction": direction, "nonce": nonce}
    st.session_state.pop(MESSAGE_KEY, None)


def _close_panel() -> None:
    st.session_state.pop(PANEL_KEY, None)
    st.session_state.pop(MESSAGE_KEY, None)


def _submit(record: dict, direction: str, note_key: str, slot: str, get_store: StoreFactory) -> None:
    """Writes one thumbs up or down. The panel stays open, note intact, unless the write succeeds.
    Feedback does not dismiss."""
    note = (st.session_state.get(note_key) or "").strip()
    if direction == "down" and not note:
        st.session_state[MESSAGE_KEY] = (slot, "warning", "Add a note to submit a thumbs down.")
        return
    submitted_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        get_store().update(
            contracts.FEEDBACK_PATH,
            lambda doc: contracts.add_feedback(doc, record, direction, note, submitted_at),
            contracts.empty_feedback,
            f"AI feedback {direction} {record['ticker']} ({record['setup']})",
        )
    except Exception as exc:  # noqa: BLE001 - a failed save is reported, never raised into the page
        st.session_state[MESSAGE_KEY] = (slot, "error", f"Couldn't save the feedback: {_reason(exc)}")
        return
    st.session_state.pop(PANEL_KEY, None)
    st.session_state[MESSAGE_KEY] = (slot, "saved", "Feedback saved.")


def _dismiss(record: dict, get_store: StoreFactory) -> None:
    """Takes a verdict out of the review queue; on failure nothing changes and the reason is shown."""
    try:
        st.session_state[DISMISSALS_KEY] = get_store().update(
            contracts.DISMISSALS_PATH,
            lambda doc: contracts.add_dismissal(doc, record["id"]),
            contracts.empty_dismissals,
            f"dismiss AI verdict {record['ticker']} ({record['setup']})",
        )
    except Exception as exc:  # noqa: BLE001 - a failed save is reported, never raised into the page
        message = f"Couldn't save the dismissal: {_reason(exc)}"
        st.session_state[MESSAGE_KEY] = (f"queue|{record['id']}", "error", message)
        return
    st.session_state.pop(MESSAGE_KEY, None)
    st.session_state.pop(PANEL_KEY, None)
