# Momentum Continuation V2 - R5 change note (2026-12-17)

**Change (Satwik):** the three Momentum Continuation stochastic constants - `L1_R1_MONTHLY_STOCH`, `WEEKLY_STOCH`,
`DAILY_STOCH`, all (14, 3, 3) - are replaced by **one `MC_STOCH = (7, 3, 3)`** in `src/setups/momentum_continuation/gates.py`,
the same pattern as Short Bursts' `SB_STOCH`. K period 14 -> 7 (to match the chart settings); smoothing unchanged.
It feeds all three call sites: the monthly series (L1-R1 overbought, `mo_K/mo_D/mo_Kmax4/mo_Dmax4` and the previous month),
the weekly series (L2/L3 `wk_s_k/wk_s_d` and the anchor reads) and the daily series (L3-R6 `d_K/d_D`, logged only).
`SB_STOCH` and `data_engine.stochastic()` are untouched. No other threshold changed.
Supersedes every "Stoch(14,3,3)" and the three constant names in the earlier MC notes and in the logic doc.

**Known effects (not acted on - asked-for scope only):**
- Warm-up shortens: the monthly stochastic now needs ~12 months of monthly bars instead of ~19 (K at month 9, D at 11, the 4-month
  maxima at 12 and 14). `DATA_VALID_MIN_SESSIONS = 420` was sized from the 19-month figure and is unchanged; lowering it would
  admit short-history names (SKHY, SSNLF) - Satwik's call.
- Thresholds were tuned on 14: overbought (monthly K/D >= 80), the L3 stochastic scoring points and valley logic all react faster
  on a 7-period K. Expect more names to cross them; the counts need a review once the queue drains.
- The MC spec's "carry the previous value when HH == LL" line is a pre-existing spec statement; not touched.

**Verification:** `python -m pytest -q`: 595 passed, 1 xfailed (the xfail is pre-existing; includes the 2 new tests). Three test expectations that hard-coded
`stochastic(..., 14, 3, 3)` now read `gates.MC_STOCH`. One test changed meaning:
`test_monthly_stoch_is_none_with_too_little_history` used 60 weeks (~14 months, past `L1_MIN_WEEKS` = 54); at 7 the monthly reading
is already there from 54 weeks, so it now uses 48 weeks (~11 months) and asserts fewer than `L1_MIN_WEEKS`. New test file
`tests/test_momentum_continuation_r5.py` pins the config and that the old names are gone.
**Not run:** the acceptance-table replay (no Tiingo key locally); before/after Qualified / Developing / Monitored counts.
**Queue reset later the same day** (Satwik, 0918612, covering this and Short Bursts R4): all 258 tickers re-queued with UTC night_key 2026-12-18; rows are rebuilt as the queue drains, so the dashboard mixes old and new rows until then.

**Follow-up (same day):** `data_engine.stochastic()` no longer has default periods - K period, K smoothing and D smoothing are
required. Archived V1 passes its own `V1_STOCH = (14, 3, 3)` (new constant in `src/data_engine.py`; V1 output unchanged), so
(14,3,3) lived only in V1. **Superseded the same day:** V1 (`rules_engine_v1.py` and its block in `data_engine.py`, including
`V1_STOCH`) was deleted outright; it stays in git history at tag `v1-archive`. No 14-period stochastic is left in the code. `docs/SwingDeck_Context_Brief.md` describes the archived V1 engine, so its Stochastic(14,3,3)
lines stay (accurate for V1) and a banner at the top now says so. `docs/SPEC.md` (the original V1 spec) is left as history.
