# Short Bursts — Change Note: L2 R2 — Seller-Exhaustion Redesign (2026-12-14)

**What this is:** a complete replacement of the L2 layer. It **supersedes** `Short_Bursts_L2_Exhaustion_ChangeNote_2026-12-10.md` and the L2 sections of `Short_Bursts_L2_Combine_UI_ChangeNote_2026-12-09.md`. Where this note differs from the master spec `Short_Bursts_L1_Spec.md` or any earlier L2 note, **this note wins**. Everything not listed under "What changes" stays exactly as built.

**Naming:** unchanged. Setup id `short_bursts`, config prefix `sb_`, layer chain L1 gate → L2 confirmation → combine → row lifecycle.

## Why

L2's sole role is to detect **seller exhaustion** — has the selling pressure actually dried up? Once the box is checked, Satwik uses lower timeframes (15-min charts) to time entry visually and manually.

The previous L2 (2026-12-10) used an arm-day/fire-day/episode model with K-rise ≥ 1.0, a no-decisive-new-low test, and 5-session retention. That architecture carried state between nights, conflicting with the fresh-nightly-evaluation principle established in L1 R2. It also mixed a turn signal (K rising) with an exhaustion signal (no new low), making it hard to interpret.

R2 drops all retained state and replaces L2 with three stateless exhaustion measures, each computed fresh every night from the completed bars. The three measures are combined with **OR** logic (any one passing = exhaustion detected). The 1-point K rise is now redundant (L1 R2 already requires a ≥ 2.0 point turn in both timeframes). The no-decisive-new-low test is dropped (range compression and CPR capture the same idea more directly).

## Scope

- **Change:** the entire L2 evaluation (drop arm day, fire day, episode, 5-session retention, K-rise ≥ 1.0, no-decisive-new-low, burst low, floor hook, conviction mapping, status mapping). Replace with three exhaustion buckets in OR logic, evaluated fresh every night.
- **Do not change (hard rule):** Momentum Continuation logic, config, statuses, results, logs or rows; **L1 R2 in every respect** (gate values, the 6% floor, tier and capitulation, the stochastic turn, all turn config); the shared Tiingo fetch; the QQQ regime calculation; the dashboard placement, regime header, pins and accordion structure; the nightly job. Do not run `full_reset.py`. Do not pause or alter the nightly job.

## What changes (summary)

| # | Item | Was (2026-12-10) | Now (R2) |
|---|---|---|---|
| 1 | L2 evaluation model | Arm day, fire day, episode, 5-session retention, states (ARMED/CONFIRMED/etc.) | **Three stateless exhaustion buckets, evaluated fresh every night** |
| 2 | Turn signal | K rise ≥ 1.0 point | **Dropped** (L1 R2 carries the turn at ≥ 2.0 pts in both timeframes) |
| 3 | No-decisive-new-low | Low more than 0.25 ATR below prior 20-session low | **Dropped** (range compression and CPR capture this) |
| 4 | Exhaustion test | None (K rise + no new low was a proxy) | **Three buckets in OR logic**: Volume Exhaustion, Range Compression, Close Position in Range (CPR) |
| 5 | State between nights | Arm day, fire day, burst low, floor hook, episode carried forward | **Nothing carried**. Every night is a fresh evaluation from completed bars |
| 6 | L2 states | NOT_EVALUABLE, NONE, EXPIRED, ARMED, CONFIRMED, COMPLETED, INVALIDATED, LAPSED | **PASS / FAIL / NOT_EVALUABLE** |

## What does NOT change (do not touch)

- L1 R2 entirely: weekly D < 50, ATR% ≥ 3.0, close ≥ 6.0% below EMA21, daily K < 50, the stochastic turn (both timeframes), NOT_EVALUABLE rule, capitulation tag, stretch tier A/B.
- Weekly-completion rule, completed bars only, never evaluate a partial bar.
- QQQ regime value, its timing and its header.
- UI structure: accordions per watchlist after MC, regime header, status buckets, pins under `short_bursts`, colours, no badges.
- The ROC/capitulation file and its columns, the one-line run summary.

## L2 — revised rules: three exhaustion buckets

L2 requires L1 to PASS on tonight's evaluation. If L1 is FAIL or NOT_EVALUABLE, L2 is FAIL or NOT_EVALUABLE respectively, and the three buckets are not evaluated.

When L1 PASSES, L2 evaluates the three buckets below. **Any one passing = L2 PASSES** (OR logic; configurable via `sb_l2_exhaust_mode`).

All indicators use completed daily sessions only. Never use a partial bar.

---

### Bucket 1 — Volume Exhaustion

**Idea:** selling volume is drying up on down days. When sellers run out of shares to dump, down-day volume shrinks relative to the average.

**Definition:**
1. Look at the last `sb_l2_vol_lookback` (20) completed sessions.
2. Identify all **down days** in that window: sessions where `Close < Close[prior session]` (strictly less).
3. Take the `sb_l2_vol_recent_n` (3) most recent down days. Compute their average volume.
4. Compute the average volume of **all** down days in the 20-session window.
5. `volume_ratio` = recent-down-day avg volume / all-down-day avg volume.
6. **Pass** if `volume_ratio <= sb_l2_vol_threshold` (0.70, inclusive).

**Edge cases:**
- If fewer than 4 down days total in the 20-session window, or fewer than 2 of the 3 most recent down days fall within the window: `volume_exhaustion = NOT_EVALUABLE` (not enough data). This does not block L2 — the other buckets can still pass via OR.
- If exactly 2 recent down days are available (the window has at least 4 total but only 2 of the most recent 3 are inside it), use 2 instead of 3.

**Logged fields:** `vol_ratio` (to 4 decimals), `vol_pass` (true/false/not_evaluable), `vol_recent_n_actual` (how many recent down days used), `vol_total_down_days` (total down days in the window).

---

### Bucket 2 — Range Compression

**Idea:** the daily price range is tightening — sellers can no longer push the price down as far as they used to. The name is basing.

**Definition:**
1. Compute the **mean true range** of the last `sb_l2_range_short_n` (3) completed sessions. True range for each session = max(High − Low, |High − Close[prior]|, |Low − Close[prior]|).
2. ATR14 (Wilder smoothing, already computed for L1).
3. `range_ratio` = 3-day mean true range / ATR14.
4. **Pass** if `range_ratio <= sb_l2_range_threshold` (0.70, inclusive).

**Edge cases:**
- ATR14 must be computable (at least 15 completed sessions). If not, `range_compression = NOT_EVALUABLE`.
- ATR14 = 0 (all sessions identical): `range_compression = NOT_EVALUABLE`.

**Logged fields:** `range_ratio` (to 4 decimals), `range_pass` (true/false/not_evaluable).

---

### Bucket 3 — Close Position in Range (CPR)

**Idea:** where the close sits inside the day's range signals who controlled the session. A close near the high means buyers absorbed the selling; a close near the low means sellers were in control. When the average close position rises, buyers are stepping in.

**Definition:**
1. For each of the last `sb_l2_cpr_n` (3) completed sessions, compute: `cpr = (Close − Low) / (High − Low)`.
2. If `High == Low` for a session (a flat bar), `cpr = 0.5` for that session.
3. `avg_cpr` = average of the 3 CPR values.
4. **Pass** if `avg_cpr >= sb_l2_cpr_threshold` (0.45, inclusive).

**Edge cases:**
- Needs at least 3 completed sessions. If not, `cpr = NOT_EVALUABLE`.

**Logged fields:** `cpr_avg` (to 4 decimals), `cpr_pass` (true/false/not_evaluable).

---

### L2 result

```
NOT_EVALUABLE    L1 is NOT_EVALUABLE (fewer than 30 completed weekly bars)
FAIL             L1 FAIL, or L1 PASS but none of the three buckets passes
PASS             L1 PASS and at least one bucket passes (OR logic)
```

**Logged fields (L2 level):** `l2_result` (PASS/FAIL/NOT_EVALUABLE), `l2_pass_reasons` (list of bucket names that passed, e.g. `["volume", "cpr"]`; empty if FAIL), `exhaust_mode` (the value of `sb_l2_exhaust_mode`, currently `"or"`).

The `sb_l2_exhaust_mode` config controls the combination:
- `"or"` (default): any one bucket passing = L2 PASS.
- `"2of3"`: at least 2 buckets passing = L2 PASS. NOT_EVALUABLE counts as not passing.
- `"and"`: all three buckets passing = L2 PASS.

## Combine and status — deferred

The combine step (conviction, status mapping to Qualified/Developing/Monitored) and the row lifecycle (burst low, target, sessions on board) depend on the arm-day/fire-day/episode model that L2 R2 removes. They need to be re-specced to work with the stateless L2 (PASS/FAIL/NOT_EVALUABLE).

**For now, use this interim mapping:**

| Status | Condition |
|---|---|
| **Qualified** | L2 = PASS and stretch tier A |
| **Developing** | L2 = PASS and stretch tier B |
| **Monitored** | L2 = FAIL, or L2 = NOT_EVALUABLE, or L1 did not pass |

Conviction: **High** if `qqq_weak` true and L2 PASS; **Moderate** if L2 PASS and not `qqq_weak`; not shown on Monitored rows. Regime timing: as of today (no freezing — everything is stateless).

**Row lifecycle:** no burst low, no target, no sessions-on-board counter. A name appears when L2 PASS and disappears the first night L2 FAIL. This is interim; the full lifecycle will be re-specced.

**Row text (interim):**
```
Oversold ✓ ({stretch}) Exhaustion ✓ ({detail}) | Conviction: {High|Moderate}
```
- **Oversold glyph:** ✓ if L1 PASSES; ✕ if FAIL; `Oversold (not enough history yet)` if NOT_EVALUABLE.
- **Oversold bracket:** `deep` if tier A, `shallow` if B; `, capitulation` appended when ROC5 ≤ −15%. Qualified and Developing only.
- **Exhaustion glyph:** ✓ if L2 PASS (muted teal-green); ✕ if FAIL (muted orange); – if NOT_EVALUABLE.
- **Exhaustion bracket `({detail})`:** when L2 PASS, list the passing buckets: `vol` for Volume Exhaustion, `range` for Range Compression, `cpr` for CPR. Examples: `(vol, cpr)`, `(range)`, `(vol, range, cpr)`. When L2 FAIL: `(none passing)`. When NOT_EVALUABLE: no bracket.
- **Grade:** `Conviction: High` or `Conviction: Moderate`. Qualified and Developing only.
- **Monitored rows:** `Oversold ✓ Exhaustion ✕ (none passing)` or `Oversold ✕ Exhaustion –` etc. No bracket, no grade.

**Label change:** "Turn" becomes "Exhaustion" on screen to reflect L2's new role. The L1 turn is already captured in L1's own evaluation.

**Order:** Qualified: conviction High before Moderate, then ticker A to Z. Developing: same. Monitored: ticker A to Z.

Examples:
```
Qualified
  AAA  Company A
  Oversold ✓ (deep, capitulation) Exhaustion ✓ (vol, cpr) | Conviction: High
  BBB  Company B
  Oversold ✓ (deep) Exhaustion ✓ (range) | Conviction: Moderate
Developing
  CCC  Company C
  Oversold ✓ (shallow) Exhaustion ✓ (vol, range, cpr) | Conviction: Moderate
Monitored
  Oversold ✓ Exhaustion ✕ (none passing)
  Oversold ✕ Exhaustion –
  Oversold (not enough history yet) Exhaustion –
```

## Config

**New (add to the `sb_` block):**
```
sb_l2_vol_lookback = 20
sb_l2_vol_recent_n = 3
sb_l2_vol_threshold = 0.70
sb_l2_range_short_n = 3
sb_l2_range_threshold = 0.70
sb_l2_cpr_n = 3
sb_l2_cpr_threshold = 0.45
sb_l2_exhaust_mode = "or"
```

**Remove (no longer used anywhere):**
```
sb_k_rise_min_pts
sb_decisive_low_atr
sb_prior_low_sessions
sb_exh_lookback_sessions
sb_floor_level
sb_burst_low_lookback_sessions
sb_terminal_display_sessions
sb_l2_lookback_sessions
sb_l2_quiet_sessions
sb_target_pct
sb_row_valid_sessions
```

**L1 config is untouched.** The QQQ regime config (`sb_qqq_below_ema21_min_pct = 2.0`) stays.

## Logging changes

- **Results file, per ticker per run:** `l2_result, l2_pass_reasons, exhaust_mode, vol_ratio, vol_pass, vol_recent_n_actual, vol_total_down_days, range_ratio, range_pass, cpr_avg, cpr_pass, qqq_weak, qqq_below_ema21_pct, conviction, status`. All L1 fields stay. **Remove:** `l2_state, arm_date, fire_date, sessions_arm_to_fire, sessions_since_fire, arm_age, burst_low, confirm_close, target_price, arm_tier, capitulation_in_window, k_rise_pts_at_fire, floor_hook, fresh_low_today, l1_pass_today, days_left, window_day_of_fire`.
- **Events file:** no longer needed (no episodes). Remove or stop writing to it. Keep the file for history.
- **ROC/capitulation file:** keep as is; `final status` column follows the new status mapping.
- **Run summary line:** counts of Qualified, Developing, Monitored and NOT_EVALUABLE, as before.

## Evidence (18 CSVs, in-sample, bull-heavy)

Outcome = high reaches +5% above signal-day close within 10 sessions. Episode = first flagged day with none in the prior 10 sessions.

**Baseline (L1 R2 with both-timeframe turn, no L2):** 126 days, 70.6% hit, 57.9% 20-day low broken, 69 episodes, 72.5% episode hit.

**Individual bucket sweeps (on L1-passing days):**

| Bucket | Threshold | Days | Hit rate | 20d low break | Notes |
|---|---|---|---|---|---|
| Volume | ≤ 0.70 | 6 | 83.3% | — | Too few days for confidence |
| Volume | ≤ 0.80 | 16 | 62.5% | — | Hurts hit rate |
| Range | ≤ 0.70 | 19 | 73.7% | — | Solid but few days |
| CPR | ≥ 0.45 | 67 | 74.6% | 46.3% | Best single filter for risk reduction |

**Chosen combination (vol ≤ 0.70 / range ≤ 0.70 / CPR ≥ 0.45, OR):**
- 75 days, 76.0% hit, 45.3% 20-day low break, 44 episodes, 77.3% episode hit.
- Lifts hit rate ~5 points and cuts 20-day low breaks by ~12 points vs baseline.

**Rejected alternatives:**
- AND logic: 5–13 days (too restrictive).
- 2-of-3: 23–34 days (in between; loses too many signals for the marginal gain).
- OR at these thresholds was recommended and accepted.

## Honest limits

- In-sample, bull-heavy (2024 onward), tested on 18 CSVs. The backtest was run after thresholds were chosen, not as a blind out-of-sample test.
- Volume exhaustion fires very rarely (6 days at ≤ 0.70). It is included because volume drying up is a strong theoretical signal and may fire more often in different market conditions.
- CPR carries most of the OR signal (67 of 75 days). The other two add breadth but not much volume.
- The combine, status mapping and row lifecycle are interim. They will be re-specced once the stateless L2 is built and live cases are reviewed.
- The three reference bursts from the 2026-12-10 note (AAP Oct, AGCO Aug, ALB Oct) were not re-tested against these buckets.

## Unit-test fixtures

Price fixtures are small synthetic daily OHLC series. Feed indicator values directly where the code allows.

### Bucket 1 — Volume Exhaustion
| # | Check | Setup | Expected |
|---|---|---|---|
| 1 | Ratio at boundary | 20-session window with 5 down days; last 3 down days avg vol 700, all 5 avg vol 1000; ratio = 0.70 | vol_pass = true |
| 2 | Ratio just above | same but last 3 avg vol 710; ratio = 0.71 | vol_pass = false |
| 3 | Too few total down days | only 3 down days in the window | vol_pass = not_evaluable |
| 4 | Exactly 4 total down days | 4 down days total, 3 most recent used | vol_pass computed normally |
| 5 | Only 2 recent in window | 3 most recent down days but only 2 fall within the 20-session window; 4+ total | uses 2 recent; vol_pass computed |
| 6 | Down day definition | Close = Close[prior] (not strictly less) | not a down day |

### Bucket 2 — Range Compression
| # | Check | Setup | Expected |
|---|---|---|---|
| 7 | Ratio at boundary | 3-session mean TR = 2.10, ATR14 = 3.00; ratio = 0.70 | range_pass = true |
| 8 | Ratio just above | 3-session mean TR = 2.13, ATR14 = 3.00; ratio = 0.71 | range_pass = false |
| 9 | True range uses prior close | High = 50, Low = 48, prior Close = 51; TR = max(2, 1, 3) = 3 | TR = 3 |
| 10 | ATR14 = 0 | all sessions identical OHLC | range_pass = not_evaluable |

### Bucket 3 — Close Position in Range (CPR)
| # | Check | Setup | Expected |
|---|---|---|---|
| 11 | CPR at boundary | 3 sessions each with CPR = 0.45; avg = 0.45 | cpr_pass = true |
| 12 | CPR just below | 3 sessions with CPR avg = 0.449 | cpr_pass = false |
| 13 | Flat bar | High = Low = 100, Close = 100 | cpr = 0.5 for that session |
| 14 | Close at high | Close = High = 50, Low = 45 | cpr = 1.0 |
| 15 | Close at low | Close = Low = 45, High = 50 | cpr = 0.0 |

### L2 combination logic
| # | Check | Setup | Expected |
|---|---|---|---|
| 16 | OR: one passes | vol_pass = true, range_pass = false, cpr_pass = false | l2_result = PASS, l2_pass_reasons = ["volume"] |
| 17 | OR: none pass | all false | l2_result = FAIL |
| 18 | OR: all pass | all true | l2_result = PASS, l2_pass_reasons = ["volume", "range", "cpr"] |
| 19 | OR: one NOT_EVALUABLE, two fail | vol = not_evaluable, range = false, cpr = false | l2_result = FAIL |
| 20 | OR: one NOT_EVALUABLE, one passes | vol = not_evaluable, range = false, cpr = true | l2_result = PASS |
| 21 | 2of3 mode | sb_l2_exhaust_mode = "2of3"; vol = true, range = true, cpr = false | l2_result = PASS |
| 22 | 2of3 mode: one pass | vol = true, range = false, cpr = false | l2_result = FAIL |
| 23 | AND mode | all true | l2_result = PASS |
| 24 | AND mode: one fails | vol = true, range = true, cpr = false | l2_result = FAIL |
| 25 | L1 FAIL | L1 = FAIL | l2_result = FAIL; buckets not evaluated |
| 26 | L1 NOT_EVALUABLE | L1 = NOT_EVALUABLE | l2_result = NOT_EVALUABLE |

### Combine (interim)
| # | Check | Inputs | Expected |
|---|---|---|---|
| 27 | Qualified | L2 PASS, tier A, qqq_weak true | Qualified, conviction High |
| 28 | Qualified, not weak | L2 PASS, tier A, qqq_weak false | Qualified, conviction Moderate |
| 29 | Developing | L2 PASS, tier B, qqq_weak true | Developing, conviction High |
| 30 | Developing, not weak | L2 PASS, tier B, qqq_weak false | Developing, conviction Moderate |
| 31 | Monitored: L2 FAIL | L1 PASS, L2 FAIL | Monitored |
| 32 | Monitored: L1 FAIL | L1 FAIL | Monitored |
| 33 | Regime null | L2 PASS, qqq_weak null | conviction Moderate |

### UI row text
| # | Check | Inputs | Expected |
|---|---|---|---|
| 34 | Qualified | L2 PASS (vol, cpr), tier A, capitulation, High | `Oversold ✓ (deep, capitulation) Exhaustion ✓ (vol, cpr) \| Conviction: High` |
| 35 | Developing | L2 PASS (range), tier B, Moderate | `Oversold ✓ (shallow) Exhaustion ✓ (range) \| Conviction: Moderate` |
| 36 | All three pass | L2 PASS (vol, range, cpr), tier A, High | `Oversold ✓ (deep) Exhaustion ✓ (vol, range, cpr) \| Conviction: High` |
| 37 | Monitored: L2 FAIL | L1 PASS | `Oversold ✓ Exhaustion ✕ (none passing)` |
| 38 | Monitored: L1 FAIL | | `Oversold ✕ Exhaustion –` |
| 39 | NOT_EVALUABLE | | `Oversold (not enough history yet) Exhaustion –` |
| 40 | No old copy | render one row of each status | none of `ARMED`, `CONFIRMED`, `K up`, `days_left`, `waiting`, `floor hook`, `Low` (conviction), `Turn`; label is `Exhaustion` not `Turn` |
| 41 | Nothing else touched | run the nightly job | no MC change; L1 outputs identical; no queue reset; `full_reset.py` not run |

## Definition of done

1. L2 evaluates the three exhaustion buckets fresh every night with OR logic; no state carried between runs. L1 R2 and MC are untouched.
2. All old L2 state (arm day, fire day, episode, burst low, floor hook, K-rise, decisive-low, retention) is removed from the L2 evaluation path.
3. The interim combine, status mapping and row text match this note.
4. Config: the new `sb_l2_*` values are added; the removed values are gone.
5. Logging: the new fields are written; the removed fields are gone; the events file is no longer written to.
6. All fixtures pass. Report any that do not, with the reason; do not adjust a fixture to make it pass.
7. The nightly job runs end to end with no errors.
8. If anything is ambiguous or conflicts with the code, ask Satwik instead of guessing.
