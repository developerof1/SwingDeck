# Short Bursts — L1 Specification (V1)

## What Short Bursts is
A second SwingDeck setup, independent of Momentum Continuation (MC). Long side only, ultra-short holds (days, under about 2 weeks), aiming for 5%+ trades, with a high volume of trades. It looks for oversold names that are positioned to bounce, including names in bearish trends, to keep the candidate pool wide. Entry timing is manual (TradingView); SwingDeck only flags names.

It must plug in as its own module and must not change MC logic, config, statuses, results or logs.

## Layer structure (same chain idea as MC)
- **L1 — gate.** Is the name oversold on the weekly and not still rolling over on the daily? This spec.
- **L2 — setup layer.** Not designed yet. Defined in a later part.
- **L3 — confirmation/trigger layer.** Not designed yet. Defined in a later part.
- **Combine** maps L1/L2/L3 into a status (Qualified / Developing / Monitored), then an **exit layer** (stop, trail, time stop). Both later.

Only L1 is built now. Do not build L2, L3, combine or exit.

## Naming
- Label: **Short Bursts**. Setup id (results/pin key): `short_bursts`. Config prefix: `sb_`.
- All thresholds live in one config block (follow MC's convention in `gates.py`).

## Data and timing
- Same watchlists as MC and the same shared Tiingo daily fetch (fetch once per ticker, shared across setups). Use the most recent 12-15 months of it.
- Completed bars only. Never evaluate a partial daily bar (the nightly cron also runs hourly during market hours).
- Weekly bars are derived from daily. A week is complete once its last trading day has closed, so Thursday completes the week when Friday is a market holiday. (MC treats holiday-shortened weeks as in progress; Short Bursts uses this corrected rule. Do not change MC.) Use the NYSE holiday calendar; if the repo has none, ask me.

## L1 rules
All indicators: Stochastic (7,3,3) (was (14,3,3) until R4, 2026-12-17).
1. **Weekly gate:** weekly D < 30 on the last completed week.
2. **Daily gate:** on the last completed session, K < 50 AND (K <= 30 OR K > previous session's K). In words: daily K is below 50, and either deeply oversold or already turning up.
3. **ROC warning (not a veto):** 5-day ROC = close / close 5 completed sessions ago - 1. If ROC <= -15%, set `roc_warning` true. It does not change the L1 result; the name can still pass.

L1 result: **PASS** if rules 1 and 2 both hold; **FAIL** otherwise; **NOT_EVALUABLE** if there are fewer than 30 completed weekly bars (this also covers the daily and ROC history needs, so there is no separate daily minimum).

Deliberately not in V1: no trend or net-price-change condition, no monthly condition, no MA gate, no beta filter, no badges.

## Logged fields (non-gating), per ticker
- Weekly K, weekly D, daily K, previous daily K, 5-day ROC, `roc_warning`.
- Percent distance of the last close from EMA 21, 50 and 200.
- ATR% = 14-day ATR / close (no floor yet; we will set one after seeing data).

## Files and logging
- ROC warnings: a plain file (not an append-only log, no `rule_version`) with ticker, date, ROC value, L1 result and final status. Final status stays blank until combine exists. Choose the format and location to fit the repo and tell me what you chose.
- One summary line per run: how many tickers were NOT_EVALUABLE.
- No traded flag.

## Not in this part (decided later, in the combine chat)
Status mapping, pinning groups, row copy, UI accordion and reset scope. For now write the results file for `short_bursts`, and make sure the existing dashboard and nightly job do not error on it. Do not run `full_reset.py`.

## Tests
Write unit-test fixtures for: weekly gate pass/fail at the 30 boundary; daily gate cases (K >= 50; K <= 30 falling; K between 30 and 50 rising; K between 30 and 50 falling); ROC warning at exactly -15%; Friday-holiday week completing on Thursday; fewer than 30 weekly bars giving NOT_EVALUABLE; a partial daily bar being ignored. Report pass/fail; do not adjust a fixture to make it pass.

---

# As built (2026-12-02)

Code: `src/setups/short_bursts/` (`gates.py` config block and indicator columns, `rules_engine.py` L1, `roc_warnings.py` the file and summary line, `__init__.py` the Setup adapter) and `src/nyse_calendar.py`. Tests: `tests/test_short_bursts.py`, `tests/test_short_bursts_job.py`, `tests/test_nyse_calendar.py`.

## Decisions Satwik made
- **Calendar:** hand-coded NYSE rules module, no new dependency. Scheduled closures plus weekend observance (Saturday holiday closes the Friday, Sunday the Monday, New Year's on a Saturday closes nothing), Juneteenth from 2022, Good Friday from an Easter calculation. One-off closures go in `SPECIAL_CLOSURES` by hand (only 2025-01-09 so far).
- **Completed daily bar:** a row dated today (US/Eastern) counts only on a trading day from 16:00 ET plus `SB_CLOSE_BUFFER_MIN` = 30 minutes. Earlier rows always count. The clock is `gates.now_et()` and is injectable.
- **UI:** the setup is registered normally, so the existing generic accordion shows it. Rows carry `status: null` and `ui_group: other`, so they sit under "Monitored"; the one line of copy is `L1 PASS`, `L1 FAIL` or `L1 not evaluable (under 30 completed weeks)`. No pin control appears (pinning is Qualified/Developing only). No `app.py` change.
- **Side outputs:** an optional `Setup.after_batch(rows, results_dir)` hook, called by `refresh_job.run_after_batch_hooks` once per scheduled batch (never in the TICKERS_OVERRIDE debug path; a hook that raises is reported and skipped). Both the Actions cron and the app's `workflow_dispatch` run the same `scripts/refresh_job.py`, so one hook covers both. MC defines none.

## Defaults I chose (not asked; change on request)
- History trimmed to the last `SB_HISTORY_MONTHS` = 15 months of completed sessions.
- Config constants are `SB_*` (upper case, like MC's); logged keys are `sb_*`.
- Percent fields are percent numbers, not fractions: `sb_roc_pct` = -15.0 means -15%, likewise the EMA distances and `sb_atr_pct`. `SB_ROC_WARN_PCT` = -15.0, compared with a 1e-9 tolerance so exactly -15% warns despite float rounding.
- A missing weekly D or daily K fails its gate (so L1 FAIL); only fewer than 30 weekly bars gives NOT_EVALUABLE. A NOT_EVALUABLE row logs whatever is computable, with the gates null and `roc_warning` false.
- EMA distances are null until there are at least that many sessions (EMA200 needs 200).
- ROC warnings file: `results/short_bursts_roc_warnings.csv`, columns `ticker,date,roc_pct,l1_result,final_status`. One row per (ticker, evaluated session): re-evaluating the same session rewrites it (or removes it if the warning is gone), other sessions and tickers are never touched, an already filled `final_status` is kept. CSV rather than JSON because `refresh_job.load_prior_names` reads every `results/*.json`. The Actions job already commits `results/`.
- Summary line, per scheduled batch: `[short_bursts] N of M ticker(s) in this batch NOT_EVALUABLE; K ROC warning row(s) in short_bursts_roc_warnings.csv.`
- Results live where MC's do: a `short_bursts` key inside each `results/<watchlist>.json`.
- Not run: `full_reset.py`, and no queue reset (nothing of the new setup's rows can mix with old-rule rows). Rows appear as the queue drains.

## Row shape (`results/<watchlist>.json` → `setups.short_bursts.results[]`)
`ticker, name, sector, thesis, status (null), ui_group ("other"), evaluated_session, l1_state, roc_warning, flags (["ROC_WARNING"] / ["NOT_EVALUABLE"]), diagnostics`. Diagnostics: `close, sb_weekly_k, sb_weekly_d, sb_daily_k, sb_daily_k_prev, sb_roc_pct, sb_dist_ema21_pct, sb_dist_ema50_pct, sb_dist_ema200_pct, sb_atr_pct, sb_weekly_bars, sb_last_week, sb_partial_dropped`, and each rule's pieces separately: `sb_weekly_gate, sb_gate_k_below_max, sb_gate_k_oversold, sb_gate_k_rising, sb_daily_gate`.

## Known limits
- An unscheduled exchange closure not yet in `SPECIAL_CLOSURES` makes a week look in progress until the next week's first session arrives (the safe side).
- The 30-minute buffer is a guess at Tiingo's end-of-day lag; it has not been measured against real fetch times.
- No acceptance replay on real prices has been run (no Tiingo key locally); the end-to-end job test uses synthetic prices.

---

# R1 as built (2026-12-09)

Change note: `Short_Bursts_L1_ChangeNote_R1_2026-12-09.md` (same folder). It wins over V1 above where they differ. L1 now PASSES when all four hold: weekly D < 50, ATR% >= 3.0, close >= 6.0% below EMA21, daily K < 50. The daily turn clause is gone (L3's job); capitulation (ROC5 <= -15%) is a positive tag, not a veto; a stretch tier A/B is logged, never gating.

## Config (top of `gates.py`; the note's lower-case names are the upper-case constants here)
`SB_WEEKLY_D_MAX` 50, `SB_ATR_PCT_MIN` 3.0, `SB_BELOW_EMA21_MIN_PCT` 6.0, `SB_TIER_A_BELOW_EMA21_PCT` 8.0, `SB_DAILY_K_MAX` 50, `SB_ROC_CAPITULATION_PCT` -15.0 (was `SB_ROC_WARN_PCT`). Removed: `SB_DAILY_K_OVERSOLD` (the K <= 30 clause).

## Logged fields
New in `diagnostics`: `below_ema21_pct` (= 100 * (EMA21 - close) / EMA21, **positive below the EMA**), `capitulation`, `stretch_tier`, `fail_reasons` (subset of `weekly, atr, stretch, daily`, in that order; `[]` on PASS; null when NOT_EVALUABLE), and one piece per gate: `sb_weekly_gate`, `sb_atr_gate`, `sb_stretch_gate`, `sb_daily_gate`. `sb_dist_ema21_pct` keeps its V1 sign (negative below) and is exactly `-below_ema21_pct`. Removed (nothing read them): `sb_gate_k_below_max`, `sb_gate_k_oversold`, `sb_gate_k_rising`. `sb_daily_k` and `sb_daily_k_prev` are still logged for L3.
Row level: `capitulation` added; `roc_warning` kept with the same value as an alias (read by nothing but this setup's own CSV code and tests; the dashboard and job never read it). The flag `ROC_WARNING` is renamed `CAPITULATION` (nothing read flags).
ROC file `results/short_bursts_roc_warnings.csv`: same path and columns, plus `capitulation` ("true") and `stretch_tier` appended; rows exist only for capitulation. Summary line now says "capitulation row(s)".

## Defaults I chose where the note was silent
- `stretch_tier` is computed on every evaluable row (A if >= 8.0% below EMA21 or capitulation, else B; null only when there is neither a distance nor a capitulation), though it is only meaningful on PASS rows. NOT_EVALUABLE rows: null.
- A missing ATR%, EMA21 distance or daily K fails its own gate. A NOT_EVALUABLE row still logs what is computable, with the gates, tier and `fail_reasons` null and `capitulation` false.
- New diagnostics keys use the note's unprefixed names; the V1 keys keep their `sb_` prefix.

## Not run
The Dec 7 sanity check (COIN, INTU, SNPS, CRDO pass; CHWY, MU, NFLX, AFRM fail) needs the 16 daily CSVs, which are not in the repo or the upload. It has not been run. The unit fixtures and the end-to-end job test use synthetic prices.

---

# L2 / combine / row lifecycle / UI as built (2026-12-10)

Change note: `Short_Bursts_L2_Combine_UI_ChangeNote_2026-12-09.md` (same folder). It wins over everything above where they differ; L1 R1 is unchanged. Chain: **L1 gate, L2 confirmation, combine, row lifecycle**; the QQQ regime is one market-wide input to combine.

## Where it lives
`gates.py` (config, plus `add_short_bursts_history`: L1's inputs as of each of the last 15 sessions), `l2.py` (the L2 state machine), `combine.py` (conviction, status, `evaluate_short_bursts` = the Setup's `evaluate`), `regime.py` (QQQ), `events.py` (episodes file), `side_outputs.py` (`after_batch`: ROC file, events file, summary line), `status_mapping.py` (status to group, row text, regime header, sort order). `rules_engine.py` (L1) is untouched. Shared code: `Setup` (src/setups/base.py) gains two optional hooks, `header_for` and `sort_key_for`; `app.py` uses them (one muted line above a setup's accordion, and a per-setup row order) plus two CSS classes (`.sd-check-armed`, `.sd-setup-note`). Momentum Continuation defines neither hook, so its dashboard output is unchanged.

## Config (top of `gates.py`)
`SB_L2_WINDOW_SESSIONS` 3, `SB_L2_QUIET_SESSIONS` 5, `SB_TARGET_PCT` 5.0, `SB_ROW_VALID_SESSIONS` 5, `SB_QQQ_BELOW_EMA21_MIN_PCT` 2.0 (the note's five), plus: `SB_L2_LOOKBACK_SESSIONS` 15 (the note's "last 15 completed sessions"), `SB_PRICE_TOLERANCE` 1e-9 (a High exactly at the target and a Close exactly at the burst low land on the note's side of the boundary despite float rounding), `SB_REGIME_SYMBOL` "QQQ", `SB_REGIME_EMA_SPAN` 21, `SB_REGIME_FETCH_DAYS` 480.

## No look-ahead
`add_short_bursts_history` re-runs the L1 indicator function on each prefix of the completed sessions (untrimmed history, then the usual 15-month trim relative to that session) and stores the inputs as `sb_h_wk_bars, sb_h_wk_d, sb_h_atr_pct, sb_h_below_ema21_pct, sb_h_roc_pct, sb_h_k` on the last 15 rows. A week counts in a session's input only if it was complete by then (Thursday before a Friday holiday included). L2 applies L1's own gate functions to those inputs; it recomputes neither the tier nor the capitulation tag. Cost: about 0.2 s per ticker.

## L2 and combine, as built
- Sessions are counted as rows of the completed-session frame. Arm day: the most recent session `s` with `t - s <= 8` where L1 passed on `s` and on none of the previous 5. Fire: first session in `s..min(s+3, t)` with K strictly above the prior session's. Burst low = lowest Low `s..f`. Target = `Close[f] * 1.05`. Events are scanned over the sessions after `f` up to today.
- States, first match wins, exactly as the note's table. NONE vs EXPIRED when there is no live episode: EXPIRED if L1 passes today, else NONE.
- Conviction: arm-day tier x regime (A+weak High; A+not weak and B+weak Moderate; B+not weak Low). The regime is read as of today for ARMED and as of the fire day for any fired state, so it does not move after the signal. An unknown regime (no QQQ bar for that session) is graded as not weak. Capitulation is a tag only.
- Status: CONFIRMED with High or Moderate Qualified; ARMED, and CONFIRMED with Low, Developing; everything else Monitored (NOT_EVALUABLE included). Written for every ticker on every run, pinned ones too.
- Status strings are `QUALIFIED / DEVELOPING / MONITORED` (same words as MC), mapped to the shared groups.

## Logged fields
Row level: `status, ui_group, evaluated_session, l1_state, l2_state, conviction, capitulation, roc_warning (alias), flags, diagnostics`. New in `diagnostics` (all `sb_`): `l2_state, arm_date, fire_date, window_day_of_fire, sessions_since_fire, days_left (ARMED only), burst_low, confirm_close, target_price, arm_tier, capitulation_in_window, qqq_weak, qqq_below_ema21_pct (the reading conviction was graded on), conviction, status`, plus three the note did not list: `qqq_today_below_ema21_pct` (today's reading, for the header), `end_date` and `sessions_fire_to_end` (the session the episode ended and the sessions from the fire to it; null while running).

## QQQ regime
`regime.py`. QQQ is in no watchlist, so the first Short Bursts evaluation in a process fetches it once through the shared Tiingo client (one extra Tiingo call per job run that evaluates anything; `scripts/refresh_job.py` is not involved) and every later ticker reuses it. The regime on a session is `100 * (EMA21 - close) / EMA21` on QQQ's completed closes (positive = below, EMA span 21, `adjust=False`, same method as L1's EMA21). A failed fetch is remembered for the process (no per-ticker retry), prints `WARNING [short_bursts] QQQ regime unavailable ...` and leaves the regime null, graded as not weak. The separate regime note `Short_Bursts_MarketRegime_Note_2026-12-09.md` was not available; the formula above is the one in the UI section of the change note.

## Files (in `results/`, committed by the Actions job like the rest)
- `short_bursts_events.csv`: one row per episode (ticker + arm date), updated in place, not append-only, no `rule_version`. Columns: `ticker, arm_date, arm_tier, fire_date, window_day_of_fire, capitulation_in_window, qqq_weak (only once fired), conviction, l2_state, status, end_date, sessions_fire_to_end`. A running episode that the next run no longer sees as live is closed (LAPSED if it had fired, EXPIRED if not) with the end date counted on the NYSE calendar. CSV (not JSON) because `refresh_job.load_prior_names` reads every `results/*.json`.
- `short_bursts_roc_warnings.csv`: `final_status` is now filled with the row's status for that session (refreshed whenever the row is rewritten).
- Summary line, one per batch: `[short_bursts] N ticker(s) in this batch: Q Qualified, D Developing, M Monitored, U NOT_EVALUABLE; K capitulation row(s) in short_bursts_roc_warnings.csv, E episode row(s) in short_bursts_events.csv.`

## Row text (status_mapping.py)
`Oversold {glyph} ({deep|shallow}[, capitulation]) Turn {glyph} ({detail}) | Conviction: X`; bracket and grade on Qualified/Developing only; the tier letter, QQQ, K values, target and burst low never appear. Where the note contradicted itself (fixtures 21 and 25 say the row shows `QQQ unknown` / `Tier A, capitulation`; the UI section and fixtures 26 and 41 say it never shows QQQ or Tier) the UI section won, per Satwik: the unknown regime shows only in the header (`QQQ regime unknown`). Pins: as in MC (pin control on Qualified and Developing rows; a pinned name that turns Monitored stays on the wall and in its Monitored list), stored under the `short_bursts` key.

## Defaults I chose where the note was silent
- `capitulation_in_window` for an unfired episode counts through the end of the window (arm day + 3), not "today" once the window is over.
- Events after a flag's board life still count while the episode is live (the state table's `(f, t]`): a target hit on the session the flag lapses, or later, shows COMPLETED, not LAPSED.
- A newer arm day (after 5 quiet sessions) replaces an older episode that is still on the board; the older one stops being tracked (its events row is closed as above).
- `state NONE` (not EXPIRED) once an episode is no longer live and L1 fails today; fixture 3's "EXPIRED on s+4 and later" is read as the live span of 8 sessions.
- Header regime = the reading carried by the rows of the newest evaluated session in the watchlist's results.
- Regime on a session QQQ has no bar for is unknown (not carried forward).

## Not run
No acceptance replay on real prices (no key, no CSVs); the QQQ fetch has never run against live Tiingo (tests stub it). The first live night will show whether the extra call fits the hourly Tiingo budget alongside 45 price fetches.

---

# L2 seller-exhaustion revision as built (2026-12-10)

Change note: `Short_Bursts_L2_Exhaustion_ChangeNote_2026-12-10.md` (same folder). It replaces the L2 trigger and episode rules, the burst low, conviction, the status mapping and the row text that depends on them, including everything in the section above that describes those. L1 R1, the QQQ regime, the row lifecycle (apart from the burst low), the regime header, pins and the dashboard layout are unchanged.

## Rules, as built
- **Fire:** first session on or after the arm day where L1 passes, `K[j] - K[j-1] >= 1.0`, and no decisive new low on `j-2..j`. No time window. One fire per episode.
- **Decisive low:** `(prior_low20 - Low) / ATR14 > 0.25`, strictly; `prior_low20` is the lowest Low of the 20 sessions before that one.
- **Unfired episode:** live until the 5th consecutive session without an L1 pass, then NONE. **Fired episode:** live through `f + 8` (5 on the board, 3 more showing how it ended).
- **Burst low:** lowest Low of `max(s, f-4)..f`.
- **Floor hook:** K and D both under 20 on the fire day; fixed there.
- **Conviction:** High if QQQ weak, else Moderate (unknown included). Today's regime while ARMED, the fire day's once fired.
- **Status:** Qualified = CONFIRMED without a floor hook. Developing = CONFIRMED with one, or ARMED with L1 passing today and no fresh decisive low. Everything else Monitored.

## Config (top of `gates.py`)
New: `SB_K_RISE_MIN_PTS` 1.0, `SB_DECISIVE_LOW_ATR` 0.25, `SB_PRIOR_LOW_SESSIONS` 20, `SB_EXH_LOOKBACK_SESSIONS` 3, `SB_FLOOR_LEVEL` 20, `SB_BURST_LOW_LOOKBACK_SESSIONS` 5, `SB_TERMINAL_DISPLAY_SESSIONS` 3. Changed: `SB_L2_LOOKBACK_SESSIONS` 15 to 60 (about 0.9 s per ticker). Removed: `SB_L2_WINDOW_SESSIONS`.

## Logged fields
Added to `diagnostics`: `sb_sessions_arm_to_fire`, `sb_arm_age` (ARMED only), `sb_k_rise_pts_at_fire`, `sb_floor_hook`, `sb_fresh_low_today`, `sb_l1_pass_today`, and two the note did not list, `sb_unfired_arm_date` / `sb_unfired_end_date` (the latest episode that ended without firing, so the events file can close its row). Removed: `sb_window_day_of_fire`, `sb_days_left`.

`short_bursts_events.csv` columns: `ticker, arm_date, arm_tier, fire_date, sessions_arm_to_fire, floor_hook, k_rise_pts_at_fire, capitulation_in_window, qqq_weak, conviction, l2_state, status, end_date, sessions_fire_to_end`. Old rows are carried over (`window_day_of_fire` is the same quantity as `sessions_arm_to_fire`). An unfired episode that ends is written with `l2_state` NONE.

## Choices made where the note was silent
- A new arm day (possible from `f + 6`) replaces a fired episode that is still showing its end state.
- Developing floor-hook rows of equal conviction sort A to Z (the note gives no other order for them).
- An ARMED name that both fails L1 today and has a fresh decisive low reads `Oversold ✕ Turn –`.
- L2's D, ATR14 and prior low are computed on the completed-session frame; each only reads a session and the ones before it.

## Known edge
With an L1 run longer than the 60-session lookback and no fire, the arm day is the earliest session in the lookback (the note's rule), so it moves forward each night and the events file gets a new row each time.

## Not run
The note's "expected results on the CSVs" check: the 19 daily CSVs are not in the repo.

---

# L1 R2 as built (2026-12-14): the stochastic turn

Change note: `Short_Bursts_L1_ChangeNote_R2_2026-12-14.md` (same folder). It adds L1 rule 5 and changes nothing else in the four level gates. Where it differs from R1, or from the "L2 does not re-check" wording above, it wins.

## Rule, as built
- **Daily turn:** on the last completed session, `rise` if K is up at least 2.0, else `decel` if K fell at least 1.0 the session before and today's change is at least half that decline smaller (flat and rising included), else `none`.
- **Weekly turn:** the same on the K of the last three completed weeks.
- **Gate:** `turn_ok` needs both timeframes (`SB_L1_TURN_TIMEFRAMES = "both"`; `"either"` needs one). Fail reason `turn`, last in the list.
- Nothing is stored between nights; every value comes from the completed bars of the evaluated session.

## Config (top of `gates.py`)
`SB_L1_TURN_TIMEFRAMES` "both", `SB_L1_TURN_RISE_MIN_PTS` 2.0, `SB_L1_TURN_DECEL_RATIO` 0.5, `SB_L1_TURN_DECEL_MIN_PRIOR_PTS` 1.0, `SB_L1_TURN_DECIMALS` 6 (the note's rounding before comparing). Separate from L2's `SB_K_RISE_MIN_PTS` (1.0).

## Logged fields (in `diagnostics`, all null when NOT_EVALUABLE)
`sb_daily_k_prev2, sb_daily_dk_now, sb_daily_dk_prev, sb_daily_turn_type, sb_weekly_k_1, sb_weekly_k_2, sb_weekly_k_3, sb_weekly_dk_now, sb_weekly_dk_prev, sb_weekly_turn_type, sb_weekly_week_end_date, sb_turn_ok, sb_turn_source`. `sb_weekly_week_end_date` is the week's last trading day (a Thursday before a Friday holiday); the older `sb_last_week` still names the week's Friday.

## Defaults I chose where the note was silent
- "Any K needed is unavailable" is read literally: if any of the six is missing, both turn types are null (also in `either` mode) and `sb_turn_source` is `none`.
- The new fields take the `sb_` prefix, like `sb_daily_k`.

## Not run
The note's expected results on the 18 CSVs: the files are not in the repo or on this machine's usual folders. No live run yet.

---

# L2 R2 as built (2026-12-14): stateless seller exhaustion

Change note: `Short_Bursts_L2_ChangeNote_R2_2026-12-14.md` (same folder). It replaces every L2, combine, lifecycle, events-file and row-text description above this section.

## Rules, as built
- L2 runs only on an L1 PASS. Three buckets, any one passing = PASS (`SB_L2_EXHAUST_MODE` "or"; also "2of3", "and"): volume (3 latest down days' average over that of all down days in 20 sessions <= 0.70), range (3-session mean true range / ATR14 <= 0.70), close position (3-session mean of (C-L)/(H-L) >= 0.45).
- Nothing is carried between nights. No arm or fire day, episode, burst low, target or board lifetime.
- **Status (interim):** PASS + stretch tier A = Qualified, tier B = Developing, else Monitored.
- **QQQ segment (replaces the Conviction label, Satwik 2026-12-15, per the note):** an independent check, as of today, informational only - it never moves a row between buckets. `QQQ ✓ (weak)` when QQQ is >= 2.0% below its EMA21, `QQQ ✕ (neutral)` when not, `QQQ – (n/a)` when the regime is unknown. Shown on Qualified and Developing rows only. A row stored before the label existed is read from its stored `sb_qqq_weak`.
- **Row (interim):** `Oversold {glyph} (deep|shallow[, capitulation]) Exhaustion {glyph} (buckets) | QQQ {glyph} (weak|neutral|n/a)`. Every section sorts by ticker A to Z.
- The first build of this note (3ba3d67) wrongly kept `Conviction: High|Moderate` and a High-before-Moderate sort; this change removes both.

## Where it lives
`l2.py` (buckets), `combine.py`, `status_mapping.py`, config `SB_L2_*` at the top of `gates.py`. `events.py` and the per-session L1 history are deleted; `results/short_bursts_events.csv` is no longer written and is kept as history.

## Logged fields
`sb_l2_result, sb_l2_pass_reasons, sb_exhaust_mode, sb_vol_ratio, sb_vol_pass, sb_vol_recent_n_actual, sb_vol_total_down_days, sb_range_ratio, sb_range_pass, sb_cpr_avg, sb_cpr_pass, sb_qqq_weak, sb_qqq_below_ema21_pct, sb_qqq_today_below_ema21_pct (read by the header), sb_qqq_display (weak / neutral / n/a, logged on every row), sb_status`. `sb_conviction` is gone. Row level: `l2_result` replaces `l2_state`, and `qqq_display` replaces `conviction`.

## Decisions and defaults
- **Volume, Satwik 2026-12-14:** always the 3 latest down days. The note's "only 2 recent in the window" case cannot occur with prices (4 down days in the window always include the 3 latest), so fixture 5 feeds the ratio function directly.
- Volume is not evaluable if the average down-day volume is zero.
- Boundaries carry a 1e-9 tolerance (2.10 / 3.00 computes as just over 0.70); ratios are logged to 4 decimals.
- `sb_qqq_weak` is logged on every row. L1 failing reads `Exhaustion -` (fixture 38), not the failed glyph.
- In "2of3" or "and" mode a FAIL row still reads "(none passing)" even if one bucket passed, as the note words it.

## Not run
No comparison against the 18 CSVs, and no live run yet.


---

# L1 + L2 R3 as built (2026-12-16): stretch carry, EMA proximity path, MACD histogram bucket

Change note: `Short_Bursts_L1L2_ChangeNote_R3_2026-12-16.md` (same folder). It is additive: the R2 gates, turn, three buckets, combine and row text stand; where this note adds to a rule, it wins.

## Rules, as built
- **Max Stretch Carry (L1 rule 3, Path A):** `peak_below_ema21_pct` is the largest below-EMA21 percent over the last `SB_L1_STRETCH_CARRY_SESSIONS` (10) completed sessions, tonight included, each session against the EMA21 as of that session. Path A passes at `effective_below_ema21_pct = max(today, peak) >= 6.0`; the stretch tier (A at >= 8.0 or capitulation) also reads the effective value. Recomputed from the bars every night. `below_ema21_pct` stays tonight's own value; `stretch_carried` is true when tonight alone would have failed Path A and the peak made it pass.
- **Path B (EMA proximity):** the close within +/-3.0% (`SB_L1_EMA_PROXIMITY_PCT`, inclusive) of the weekly EMA50, weekly EMA200, daily EMA50 or daily EMA200, on tonight's close only (no carry). The stretch gate passes on A or B; `stretch` is a fail reason only when neither holds. Path B alone is tier B, **except in capitulation, which still gives tier A (Satwik, 2026-12-16; the note says B)**. `l1_path` is `A`, `B`, `A+B`, or null.
- **MACD bucket (L2, 4th):** weekly MACD(12,26,9) histogram of the last 3 completed weeks: `H[W3] < 0`, `H[W2] > H[W3]`, `H[W1] > H[W2]`, all strict. Joins the same `SB_L2_EXHAUST_MODE` as `macd_hist` in `sb_l2_pass_reasons`, shown as `macd` on the row (`Exhaustion ✓ (vol, macd)`). Not evaluable (counts as not passing) with fewer than `SB_L2_MACD_MIN_WEEKS` completed weekly closes.

## Config (top of `gates.py`)
`SB_L1_STRETCH_CARRY_SESSIONS` 10, `SB_L1_EMA_PROXIMITY_PCT` 3.0, `SB_WEEKLY_EMA_SPANS` (50, 200), `SB_L2_MACD_PARAMS` (12, 26, 9), `SB_L2_MACD_HIST_WEEKS` 3, `SB_L2_MACD_MIN_WEEKS` 36 (derived: 26 + 9 - 1 + 2). No existing value changed.

## Logged fields (in `diagnostics`)
`peak_below_ema21_pct, effective_below_ema21_pct, stretch_carried, weekly_ema50_dist_pct, weekly_ema200_dist_pct, daily_ema50_dist_pct, daily_ema200_dist_pct, ema_proximity_pass, ema_proximity_emas, l1_path, macd_hist_w1, macd_hist_w2, macd_hist_w3, macd_hist_pass`. Names are the note's (no `sb_` prefix). `daily_ema*_dist_pct` repeat `sb_dist_ema50_pct` / `sb_dist_ema200_pct` (kept) rounded to 2 decimals. Nothing was removed. The weekly distances and the three histogram bars are logged on every evaluable row; `macd_hist_pass` only when L1 passes, like the other buckets.

## Decisions (Satwik, 2026-12-16)
- **Weekly EMA200 is never computable:** the shared fetch is 750 calendar days (~107 weeks) and a 200-week EMA needs ~4 years. Accepted as null; Path B effectively uses three EMAs until the fetch is lengthened (not done: the note forbids touching the shared fetch).
- **Capitulation keeps tier A on a Path-B-only row** (above).
- **Weekly warm-up:** the weekly EMA50/EMA200 and the MACD are computed from every fetched completed session (~107 weeks), not the 15-month cut, so they are better converged. The existing indicators stay on the 15-month frame.
- **No queue reset** this time (Satwik): the rows update as the nightly queue drains.

## Defaults I chose where the note was silent
- A weekly EMA distance is tonight's daily close against the EMA as of the last completed week.
- Under 21 sessions the EMA21 is not warmed up (the existing rule), so the carry window only counts warmed-up sessions. S6 ("3 sessions") therefore yields null, not a 3-session peak; with 23 sessions it uses the 3 warmed-up ones. L1 is NOT_EVALUABLE at that depth anyway.
- `SB_L2_MACD_MIN_WEEKS`: a 3-bar histogram read needs 36 weekly closes. `"2of3"` still needs 2 and `"and"` needs all 4 when the fourth bucket is in play (live mode is `or`).
- The proximity test reads the unrounded distances, not the 2-decimal logged copies.
- Fixture I1's title says Qualified but its expected result says Developing; Developing is built (Path B is tier B).

## Known effects
- **The carry can promote a row's tier:** a name 6-8% below EMA21 tonight, with a deeper reading in the last 10 sessions, is now tier A (Qualified) where R2 gave tier B (Developing). The note's I5 says the rules "can only add passes"; tier promotion is the one exception. The job-test name SHAL moved from Developing to Qualified this way (tonight 7.1%, peak 12.4% three sessions back).

## Not run
- Live run: no Tiingo key locally. The job was exercised through `tests/test_short_bursts_job.py` with stubbed prices only.
- No comparison against the live ILMN / QCOM / STX / WDC / ARM / AMD cases from the note's "Why".

## R4 (2026-12-17): Stochastic (7,3,3)
`SB_STOCH` changed from (14, 3, 3) to (7, 3, 3); daily K and weekly K/D both use it, no threshold changed. See `docs/Short_Bursts_L1_ChangeNote_R4_2026-12-17.md` (HOOD 2026-12-16 went from FAIL on the turn gate to PASS). No queue reset.

---

# L1 + combine + UI R4 as built (2026-12-20): minimum rise removed, weekly MACD veto, EMA confluence, Primed

Change note: `Short_Bursts_L1L2_ChangeNote_R4_2026-12-20.md` (same folder; the corrected version). Not to be confused with the 2026-12-17 R4 above (Stochastic 14 -> 7). It supersedes the R2 rise threshold, the L2 R2 "interim" status/row notes and every "Qualified" in this file (renamed **Primed**, status value `PRIMED`); the sections above stay as the history. A first build of this note the same day removed deceleration, split the stochastic (weekly 14) and added conviction fields; the first two were wrong and are rolled back, and the conviction fields were never built.

## Rules, as built
- **Turn (L1 rule 5):** `rise` is now any strict increase in K on the last bar (daily `K[t] > K[t-1]`, weekly `K[W1] > K[W2]`), after rounding the change to `SB_L1_TURN_DECIMALS` (6) so float noise on a flat K is not a rise. **Deceleration is unchanged** (`SB_L1_TURN_DECEL_RATIO` 0.5, `SB_L1_TURN_DECEL_MIN_PRIOR_PTS` 1.0): K fell at least 1.0 the bar before and today's change is at least half that decline smaller, flat included. Types are `rise`, `decel`, `none`; the six-values-or-none rule is as in R2. `SB_L1_TURN_TIMEFRAMES` unchanged.
- **Weekly MACD veto (L1 rule 6):** fails when the weekly MACD(12,26,9) histogram of the last completed week is negative and below the week before (`H[W1] < H[W2]` and `H[W1] < 0`). No veto when either bar is not computable or `SB_L1_WEEKLY_MACD_VETO` is False. `fail_reasons` order: weekly, atr, stretch, daily, turn, weekly_macd. NOT_EVALUABLE (< 30 completed weeks) is checked first, unchanged.
- **EMA confluence (combine):** `ema_confluence` is true when `ema_proximity_emas` has a daily EMA and a weekly EMA. Combine: L2 PASS and (tier A or confluence) = Primed; L2 PASS, tier B, no confluence = Developing; else Monitored. The tier and the QQQ label are untouched. Badge `EMA Confluence` on Primed and Developing rows via `Setup.badge_for` (the `.sd-badge` CSS); no row-text change. There are no conviction levels, and the combine is no longer called "interim".
- **Stochastic:** unchanged, one `SB_STOCH` (7,3,3) for daily and weekly.
- **Primed:** `STATUS_PRIMED = "PRIMED"` and group `primed` in both setups, section header, count pill, empty-state copy, job summary line, roc-warnings `final_status`. Rows and pins stored before the rename (`ui_group` / `pinned_group` = `qualified`) are mapped to `primed` on read (`status_groups.normalize_group`) until rewritten. Momentum Continuation's logic is untouched.

## Config (top of `gates.py`)
New: `SB_L1_WEEKLY_MACD_VETO` True, `SB_EMA_CONFLUENCE_DAILY` ("daily_ema50", "daily_ema200"), `SB_EMA_CONFLUENCE_WEEKLY` ("weekly_ema50", "weekly_ema200"). Removed: `SB_L1_TURN_RISE_MIN_PTS`. `SB_STOCH`, the decel constants and `SB_L1_TURN_DECIMALS` are kept.

## Logged fields
New in `diagnostics`: `weekly_macd_veto`, `sb_weekly_macd_gate`, `ema_confluence`, `ema_confluence_promoted`; all null on a NOT_EVALUABLE row except `ema_confluence_promoted`, which combine sets false. `macd_hist_w1` / `macd_hist_w2` (R3, 4 decimals) are the note's `weekly_macd_hist_w1/w2`. No `conviction` fields.

## Decisions and defaults
- Status value upper case `PRIMED`; the note writes "Primed".
- The veto reads `sb_macd_h1` / `sb_macd_h2`, which exist only with at least 36 completed weekly closes (the L2 bucket's three-bar minimum), so a name with 30-35 weeks is evaluable but cannot be vetoed.
- Weekly EMA200 is still null on the live fetch (R3 decision), so live confluence comes from the weekly EMA50 plus a daily EMA.
- Queue: the queue is per ticker and evaluates every setup, so the reset re-evaluates Momentum Continuation rows too (same logic, new label); only Short Bursts rows were wiped. `scripts/full_reset.py` was not run.

## Not run
- The acceptance replay on real price history (ALB, SOUN, SYF, ETN turns; AGCO, ONON, TROW, ADBE vetoes): no Tiingo key or CSVs locally.
- Before/after counts on the live universe: "after" exists only once the reset queue has drained.

---

# L1 R5 as built (2026-12-21): first up day only, EMA as support for a bounce

Change note: `Short_Bursts_L1_ChangeNote_R5_2026-12-21.md` (same folder). L1 only; it supersedes the R4 (2026-12-20) daily rise and the R3 / R4 "close within +/-3% of the EMA" test. Stretch Path A and Max Stretch Carry, the weekly D / ATR% / daily K / weekly MACD gates, every stochastic and MACD setting, L2, combine, tiers (a Path-B-only name is still tier B), row text, UI, Momentum Continuation and the nightly job are untouched.

## Rules, as built
- **Daily rise (rule 5):** `rise` needs `K[t] > K[t-1]` **and** `K[t-1] <= K[t-2]` (rounded changes, `SB_L1_TURN_DECIMALS`), so a name shows up on the first up day only. The weekly rise is unchanged (`turn_type(..., first_up_only=False)`), and so is the daily deceleration path and the daily K < 50 gate. A second up day is `none` (a decel needs a prior fall of 1.0, so it cannot rescue it). Switch: `SB_L1_DAILY_RISE_FIRST_UP_ONLY`.
- **EMA as support (Path B and the confluence badge):** each of daily EMA50 / EMA200 and weekly EMA50 / EMA200 counts only when all three hold. The pullback low is the lowest Low of the last `SB_L1_EMA_TOUCH_SESSIONS` (5) completed sessions, tonight included; a tie goes to the more recent. (1) **From above:** at least one close above the EMA in the `SB_L1_EMA_FROM_ABOVE_SESSIONS` (10) sessions before the pullback-low session. (2) **Reached it:** the pullback low is within `SB_L1_EMA_PROXIMITY_PCT` (3.0) percent of the EMA, either side, inclusive. (3) **Holding:** tonight's close is at or above the EMA and no more than 3.0 percent above it, inclusive. Daily EMAs use each session's own EMA value; weekly EMAs use tonight's value (last completed week) for all three tests. `ema_proximity_emas` lists the EMAs that pass all three and `ema_proximity_pass` is true when it is not empty; Path B and the confluence badge / promotion both read it (confluence still needs one daily and one weekly EMA from the list).
- **Split between gates and decision:** `gates.py` computes the inputs (`ema_support_readings`: `from_above` and the pullback low's percent distance from its own session's EMA) into `sb_pullback_low`, `sb_pullback_low_date` and `sb_sup_<ema>_from_above` / `sb_sup_<ema>_low_dist_pct`; `rules_engine.ema_supports` makes the call with the thresholds from the config block.

## Config (top of `gates.py`)
New: `SB_L1_DAILY_RISE_FIRST_UP_ONLY` True, `SB_L1_EMA_TOUCH_SESSIONS` 5, `SB_L1_EMA_FROM_ABOVE_SESSIONS` 10. `SB_L1_EMA_PROXIMITY_PCT` 3.0 is kept and now serves tests 2 and 3.

## Logged fields
New in `diagnostics`, each test's piece on its own: `pullback_low`, `pullback_low_date`, and per EMA (`weekly_ema50`, `weekly_ema200`, `daily_ema50`, `daily_ema200`) `<ema>_from_above` (true / false / null) and `<ema>_low_dist_pct` (2 decimals, positive above the EMA). The existing `<ema>_dist_pct` is test 3's close distance. Null when not computable.

## Decisions and defaults
- **Not enough history:** `from_above` is null (the EMA does not count) when the 10 sessions before the pullback low do not all exist or the EMA is not warmed up for all of them (a daily EMA is warmed from its span-th close, as everywhere else); the pullback low's distance is null when the EMA is not warmed up at that session. The note says such an EMA does not count and gives no partial-window rule, so a short window is not evaluated on the sessions that do exist.
- The 10 sessions and the 5 touch sessions are daily sessions for weekly EMAs too (the note: weekly EMAs use tonight's value for all three tests). The weekly EMA200 is still null on the live fetch (R3), so it never counts.
- The EMA series is computed on the same 15-month daily frame as the existing daily EMA distances (weekly EMAs on the full completed history, as in R3).

## Fixtures changed (superseded by Rule 1 or Rule 2; nothing else was changed to pass)
- Base `row_df` (`test_short_bursts.py`, `test_short_bursts_r3.py`): `sb_k_prev2` 34 -> 36, so tonight's K 40 is the first up day.
- `test_short_bursts.py::test_daily_gate_cases`: "K 49.99, rising" `k_prev2` 44 -> 46; "K between 30 and 50, rising" `k_prev2` 34 -> 36.
- `test_short_bursts_turn.py`: T4 (30, 33, 36) "rise" -> "none"; G7 `sb_k_prev2` 44 -> 47; G9 "yesterday" `sb_k_prev2` 30 -> 33.
- `test_short_bursts_r3.py`: P1-P5, P7-P10, the capitulation Path-B-only row and I1 now give the EMA a bounce shape through a `bounce(...)` helper (P2's close -2.5% below became a pullback low 2.5% below with the close back above; P3 tests the edges on the low and on the close; P4 tests the low falling too far and logs `daily_ema200_low_dist_pct`; closes that sat -1% / -2% below an EMA in P5, P8, P9, I1 now sit above it); P9 also `sb_k_prev2` 44 -> 46. P6 and the others are unchanged.
- `test_short_bursts_l1l2_r4.py`: C1-C3 and the confluence rows built on `CONFLUENT` use the same helper (daily EMA200 close -1.0 -> +1.0, C2's daily closes -1.0 / -2.0 -> +1.0 / +2.0).

## Fixtures added
`tests/test_short_bursts_l1_r5.py`: F1-F6, E1-E11 and the cases around them (pullback-low pick and tie, window edges, history limits, weekly EMA on real prices, logged fields).

## Not run
- The replay on real price history: no Tiingo key or CSVs locally.
- Before/after counts on the live universe. **No queue reset was run** (the note forbids it); the next nightly run picks up the new rules and rows update as the queue drains.
