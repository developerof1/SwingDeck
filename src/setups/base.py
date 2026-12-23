"""The Setup interface every trading-setup module implements (see src/setups/__init__.py
for the registry that collects them).

Split into its own module, separate from __init__.py, purely to avoid a circular import:
each setup module (e.g. momentum_continuation.py) builds its own `Setup` instance at import
time, and __init__.py imports both `Setup` and every setup module - if `Setup` lived in
__init__.py itself, a setup module importing it back would run into the registry package
still being mid-import.
"""

from dataclasses import dataclass
from typing import Any, Callable

import pandas as pd


@dataclass(frozen=True)
class Setup:
    """One trading setup, wrapped so refresh_job.py and app.py can loop over every
    registered setup without knowing which ones exist.

    add_indicators must always be called against a pristine per-ticker base DataFrame,
    never chained setup-to-setup - one setup's indicator columns (e.g. sma_50, ema_8,
    stoch_k, ...) can overlap another's names with different semantics, so threading an
    already-enriched df from one setup into another's add_indicators would silently
    produce wrong values, not a crash.
    """

    id: str
    label: str
    add_indicators: Callable[[pd.DataFrame], pd.DataFrame]
    evaluate: Callable[[str, pd.DataFrame], Any]
    # result object (whatever `evaluate` returned) -> the row fields this setup owns
    # (status, ui_group, and its own detail/diagnostic fields) - ticker/name are NOT
    # included here, they're generic and attached by refresh_job.py itself.
    serialize: Callable[[Any], dict]
    # serialized row -> (display text, is_invalid_badge) - replaces a hardcoded
    # primed/developing/other dispatch in app.py with a setup-owned one.
    reason_for: Callable[[dict], tuple[str, bool]]
    # serialized row -> a list of (text, css_class) right-aligned row badges, possibly empty.
    # Defaulted so a setup with no such badges doesn't need to implement this at all (Momentum
    # Continuation has none). A setup that does reuses the .sd-badge CSS in app.py or supplies its own.
    badge_for: Callable[[dict], list[tuple[str, str]]] = lambda result: []
    # (this batch's serialized rows by ticker, results dir) -> None. Optional per-batch side
    # work that isn't row data (a summary line, a side file); scripts/refresh_job.py calls it
    # once per scheduled batch, after the results merge, with only the tickers this setup
    # evaluated. A failure inside it is reported and never stops the batch. Not run by the
    # TICKERS_OVERRIDE debug path, which writes nothing. Momentum Continuation has none.
    after_batch: Callable[[dict[str, dict], str], None] | None = None
    # (ticker, the object `evaluate` returned) -> decision-log records (src/decision_log.py), possibly empty.
    # Optional and observation-only: scripts/refresh_job.py collects them for each scheduled batch and writes the
    # session files after the results merge; a failure inside it is reported and never touches the row or the batch.
    decision_records: Callable[[str, Any], list[dict]] | None = None
    # Dashboard hooks, both optional (Momentum Continuation uses neither). header_for: one setup's
    # whole results block for a watchlist -> a single plain-text line shown once above that setup's
    # section, or None for nothing. sort_key_for: serialized row -> a sort key for ordering the rows
    # inside each section (Primed / Developing / Monitored); None keeps the stored order.
    header_for: Callable[[dict], str | None] = lambda setup_data: None
    sort_key_for: Callable[[dict], Any] | None = None
