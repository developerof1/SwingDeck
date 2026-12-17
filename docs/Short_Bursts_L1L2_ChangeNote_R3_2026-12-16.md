# Short Bursts — Change Note: L1 + L2 R3 — Stretch Carry, EMA Proximity Path, MACD Histogram Bucket (2026-12-16)

**What this is:** three additions to the existing L1 and L2 layers. It **does not replace** anything from R2 — the R2 rules (L1 gates, L1 turn, L2 exhaustion buckets, combine, row text) stay exactly as built. Where this note adds to or modifies a rule from the master spec or an earlier note, **this note wins**. Everything not listed under "What changes" stays exactly as built.

**Naming:** unchanged. Setup id `short_bursts`, config prefix `sb_`.

## Why

Live fail analysis on 2026-12-15 and 2026-12-16 reviewed 6 stocks (ILMN, QCOM, STX, WDC, ARM, AMD) that made +6–11% moves but were not flagged as Qualified or Developing. Two common patterns emerged:

1. **Stretch erosion during basing.** A name pulls back sharply from EMA21 (qualifies on stretch), then bases for several sessions. By the time exhaustion confirms and stoch turns, price has drifted back toward EMA21 and the 6% stretch gate fails. The name was oversold — the stretch just wasn't measured at the right moment. (STX, WDC)

2. **Major-EMA bounce without EMA21 stretch.** A name pulls back to its weekly or daily EMA50 or EMA200 — a known support level — but price was never 6% below EMA21 because the decline started from near EMA21, not from above it. The rubber-band is there, just against a different anchor. (QCOM, ARM, AMD, ILMN)

A third improvement adds a weekly MACD histogram contraction bucket to L2 as a 4th OR option, detecting selling momentum fading before the stochastic confirms it. (WHR, LRCX from the live review)

## Scope

- **Change (L1):** add Max Stretch Carry (rule modification to the existing stretch gate); add EMA Proximity Path B (new OR path alongside the existing stretch gate). Both are L1 changes only.
- **Change (L2):** add a 4th exhaustion bucket (Weekly MACD Histogram Contraction) to the existing OR logic. L2 change only.
- **Do not change (hard rule):** the four existing L1 level gates and their values (weekly D < 50, ATR% ≥ 3.0, daily K < 50, the stochastic turn in both timeframes); the existing three L2 exhaustion buckets and their thresholds; Momentum Continuation logic, config, statuses, results, logs or rows; the shared Tiingo fetch; the QQQ regime calculation; the dashboard placement, regime header, pins and accordion structure; the nightly job. Do not run `full_reset.py`. Do not pause or alter the nightly job.

## What changes (summary)

| # | Item | Was (R2) | Now (R3) |
|---|---|---|---|
| 1 | L1 stretch gate | close must be ≥ 6.0% below EMA21 today | **Path A (existing):** close ≥ 6.0% below EMA21 today. **Path B (new):** close within ±3.0% of a major EMA (weekly EMA50, weekly EMA200, daily EMA50, or daily EMA200). L1 passes if **either** path holds (OR). Both paths still require the other four gates (weekly D, ATR%, daily K, turn) |
| 2 | L1 stretch measurement | `below_ema21_pct` recalculated fresh from tonight's close | **Max Stretch Carry:** also compute the peak `below_ema21_pct` over the last N sessions. L1 uses the larger of tonight's value and the carried peak for the Path A test. The peak decays after N sessions |
| 3 | L2 exhaustion buckets | 3 buckets (Volume, Range, CPR) in OR logic | **4 buckets** (Volume, Range, CPR, Weekly MACD Histogram Contraction) in the same OR logic |

## What does NOT change (do not touch)

- L1 R2 turn (both-timeframe requirement, rise/decel, config values).
- L1 weekly D < 50, ATR% ≥ 3.0, daily K < 50 gates and their values.
- The existing three L2 exhaustion buckets (Volume Exhaustion, Range Compression, CPR) and their thresholds.
- L2's `sb_l2_exhaust_mode` logic (OR / 2of3 / and). The 4th bucket participates in the same mode.
- Completed bars only, weekly-completion rule, fresh nightly evaluation principle.
- Combine (interim mapping), status buckets, row text structure, QQQ regime.
- UI: accordions, regime header, pins, colours, row format.

---

## Rule 1 — Max Stretch Carry (L1 modification)

### Problem
The existing L1 computes `below_ema21_pct` as of tonight's close. A name that pulled back 8% below EMA21 five sessions ago but has since based (closing only 4% below) fails the 6% gate tonight, even though it was clearly oversold and is now coiling for the bounce.

### Solution
Track the **peak** (maximum) `below_ema21_pct` over a rolling lookback window. Use the larger of tonight's fresh value and the carried peak when evaluating the Path A stretch gate.

### Definition
1. For each of the last `sb_l1_stretch_carry_sessions` (default: **10**) completed sessions, compute `below_ema21_pct` = `(EMA21 - Close) / EMA21 * 100` (positive when below).
2. `peak_below_ema21_pct` = the maximum of those values (the deepest stretch in the window).
3. `effective_below_ema21_pct` = `max(below_ema21_pct_today, peak_below_ema21_pct)`.
4. The Path A stretch gate uses `effective_below_ema21_pct >= 6.0` instead of the raw `below_ema21_pct_today >= 6.0`.
5. `stretch_tier` also uses `effective_below_ema21_pct`: tier A if `effective_below_ema21_pct >= 8.0` or capitulation, else B.

### Edge cases
- If fewer than `sb_l1_stretch_carry_sessions` completed sessions exist, use whatever is available (minimum 1 = tonight).
- The peak is not carried between nightly runs — it is recomputed from the rolling window of completed bars each night (stateless, consistent with the fresh-evaluation principle).
- `below_ema21_pct_today` (the raw, un-carried value) is still logged separately so live reviews can see whether the name qualified via carry or fresh stretch.

### Config
```
sb_l1_stretch_carry_sessions = 10    (new)
```

### Logged fields (new, per ticker per run)
- `peak_below_ema21_pct` (to 2 decimals) — the peak stretch in the lookback window.
- `effective_below_ema21_pct` (to 2 decimals) — the value used for the gate (max of today and peak).
- `stretch_carried` (true/false) — true when `peak_below_ema21_pct > below_ema21_pct_today` and the peak is what made the name pass Path A.
- `below_ema21_pct` (the existing field) stays and continues to reflect tonight's fresh value.

---

## Rule 2 — EMA Proximity Path B (new L1 OR path)

### Problem
Names bouncing off a major EMA (weekly EMA50, weekly EMA200, daily EMA50, daily EMA200) often don't have 6% EMA21 stretch because the decline started from near EMA21. The rubber-band is there, just against a different anchor.

### Solution
A second path into L1: if price is **within ±3.0%** of any major EMA, the name qualifies via Path B without needing the 6% EMA21 stretch. The other four L1 gates (weekly D, ATR%, daily K, turn) must still hold.

### Definition
1. For each of the four EMAs (weekly EMA50, weekly EMA200, daily EMA50, daily EMA200), compute: `ema_distance_pct = (Close - EMA) / EMA * 100` (positive = above, negative = below).
2. `ema_proximity_pass` = true if **any** of the four distances has `abs(ema_distance_pct) <= sb_l1_ema_proximity_pct` (default: **3.0**).
3. L1 stretch gate now passes if `effective_below_ema21_pct >= 6.0` (Path A, with carry) **OR** `ema_proximity_pass` is true (Path B).
4. When only Path B passes (not Path A), `stretch_tier` = **B** (conservative; the name did not show deep EMA21 stretch). When Path A passes (regardless of Path B), tier uses `effective_below_ema21_pct` as in Rule 1.

### Which EMAs to check
- **Weekly EMA50:** computed from weekly closes (derived from daily bars, completed weeks only).
- **Weekly EMA200:** same derivation.
- **Daily EMA50:** computed from daily closes (completed sessions only). Already available in the codebase (logged as distance from EMA50).
- **Daily EMA200:** same. Already available.

### Edge cases
- If an EMA is not computable (not enough history), that EMA's distance is null and does not contribute to `ema_proximity_pass`. If all four are null, Path B fails.
- A name can pass both Path A and Path B simultaneously. `l1_path` logs which one(s) triggered.
- Path B does not use Max Stretch Carry — the ±3% proximity is checked on tonight's close only (the EMA is a support level being tested now, not a historical stretch).

### Config
```
sb_l1_ema_proximity_pct = 3.0    (new)
```

### Logged fields (new, per ticker per run)
- `weekly_ema50_dist_pct` (to 2 decimals) — distance from weekly EMA50 (positive = above).
- `weekly_ema200_dist_pct` (to 2 decimals) — distance from weekly EMA200.
- `daily_ema50_dist_pct` (to 2 decimals) — distance from daily EMA50 (may already exist; keep or add).
- `daily_ema200_dist_pct` (to 2 decimals) — distance from daily EMA200 (may already exist; keep or add).
- `ema_proximity_pass` (true/false) — whether any EMA is within ±3%.
- `ema_proximity_emas` (list) — which EMAs passed, e.g. `["weekly_ema200", "daily_ema50"]`; empty if none.
- `l1_path` — `"A"` if Path A alone passed, `"B"` if Path B alone passed, `"A+B"` if both passed.

---

## Rule 3 — Weekly MACD Histogram Contraction (new L2 bucket)

### Problem
The existing three L2 buckets measure daily exhaustion (volume, range, close position). Weekly MACD histogram contraction signals that selling momentum is fading on the weekly timeframe before the stochastic confirms it — a higher-timeframe exhaustion signal that the daily buckets miss.

### Solution
Add a 4th bucket to L2's OR logic: weekly MACD histogram bars are becoming less negative (shrinking toward zero) over consecutive completed weeks.

### Definition
1. Compute MACD (12,26,9) on weekly closes (derived from daily bars, completed weeks only). The histogram = MACD line − signal line.
2. Take the histogram values for the last `sb_l2_macd_hist_weeks` (default: **3**) completed weeks: `H[W1]` (most recent), `H[W2]`, `H[W3]`.
3. **Pass** if all of the following hold:
   - `H[W3] < 0` (the histogram was negative — there was selling momentum to fade).
   - `H[W2] > H[W3]` (histogram moved toward zero, strictly).
   - `H[W1] > H[W2]` (histogram continued moving toward zero, strictly).
   In words: three consecutive completed weeks of histogram bars getting less negative (each bar strictly less negative than the one before).
4. The histogram does not need to cross zero — the contraction toward zero is enough. If it has already crossed zero, the condition still passes (each bar is "less negative" / more positive).

### Edge cases
- Uses completed weeks only (same weekly-completion rule as L1). Never use the in-progress week.
- If MACD is not computable (not enough history for the 26-period EMA on weekly closes), `macd_hist_pass = NOT_EVALUABLE`.
- This bucket participates in the same `sb_l2_exhaust_mode` as the other three. In OR mode: any 1 of 4 = L2 PASS.

### Config
```
sb_l2_macd_hist_weeks = 3    (new)
```

### Logged fields (new, per ticker per run)
- `macd_hist_w1` (to 4 decimals) — histogram of the most recent completed week.
- `macd_hist_w2` (to 4 decimals) — histogram of the week before.
- `macd_hist_w3` (to 4 decimals) — histogram of the week before that.
- `macd_hist_pass` (true/false/not_evaluable).

### L2 result change
The `l2_pass_reasons` list now includes `"macd_hist"` when this bucket passes. The row text `Exhaustion ✓ ({detail})` includes `macd` in the passing-bucket list (e.g. `(vol, macd)`, `(macd)`, `(range, cpr, macd)`).

---

## Combined L1 gate (after R3)

For clarity, the full L1 gate after this change note:

**PASS** if all of the following hold:
1. Weekly D < 50 on the last completed week.
2. ATR% ≥ 3.0.
3. **Stretch (Path A OR Path B):**
   - Path A: `effective_below_ema21_pct >= 6.0` (with Max Stretch Carry).
   - Path B: price within ±3.0% of weekly EMA50, weekly EMA200, daily EMA50 or daily EMA200.
4. Daily K < 50 on the last completed session.
5. Stochastic turn in both daily and weekly timeframes (R2, unchanged).

**FAIL** otherwise. **NOT_EVALUABLE** if fewer than 30 completed weekly bars.

`fail_reasons`: the existing reasons (weekly, atr, stretch, daily, turn) stay. `stretch` fires when neither Path A nor Path B passes.

---

## Unit-test fixtures

### Rule 1 — Max Stretch Carry

| # | Check | Setup | Expected |
|---|---|---|---|
| S1 | Carry saves qualification | today `below_ema21_pct` = 4.0%; 5 sessions ago it was 9.0%; `sb_l1_stretch_carry_sessions` = 10 | `peak_below_ema21_pct` = 9.0, `effective_below_ema21_pct` = 9.0, `stretch_carried` = true, Path A passes, tier A |
| S2 | No carry needed | today `below_ema21_pct` = 7.0%; peak in window = 7.0% | `effective` = 7.0, `stretch_carried` = false, Path A passes, tier B |
| S3 | Peak outside window | peak stretch of 10.0% was 12 sessions ago; window = 10; today = 3.0% | `peak` = whatever is in the last 10 sessions (not 10.0%), `effective` = that value; if below 6.0, Path A fails |
| S4 | Carry + tier A boundary | today = 5.0%, peak in window = 8.0% | `effective` = 8.0, tier A, `stretch_carried` = true |
| S5 | Carry + tier B | today = 4.0%, peak in window = 6.5% | `effective` = 6.5, tier B, `stretch_carried` = true |
| S6 | Fewer sessions than window | only 3 completed sessions exist; `sb_l1_stretch_carry_sessions` = 10 | uses 3 sessions; computes normally |

### Rule 2 — EMA Proximity Path B

| # | Check | Setup | Expected |
|---|---|---|---|
| P1 | Within +3% of weekly EMA200 | close = 102, weekly EMA200 = 100 (dist = +2.0%) | `ema_proximity_pass` = true, `ema_proximity_emas` = ["weekly_ema200"], `l1_path` = "B" (assuming Path A fails) |
| P2 | Within -3% of daily EMA50 | close = 97.5, daily EMA50 = 100 (dist = -2.5%) | `ema_proximity_pass` = true, `ema_proximity_emas` = ["daily_ema50"] |
| P3 | Exactly at boundary | close = 97, EMA = 100 (dist = -3.0%) | `ema_proximity_pass` = true (inclusive) |
| P4 | Just outside boundary | close = 96.9, EMA = 100 (dist = -3.1%) | that EMA does not contribute (others might) |
| P5 | Multiple EMAs in range | close within 3% of both weekly EMA200 and daily EMA200 | `ema_proximity_emas` = ["weekly_ema200", "daily_ema200"] |
| P6 | No EMA in range | all four distances > 3% | `ema_proximity_pass` = false; if Path A also fails, `fail_reasons` includes `stretch` |
| P7 | Path B only, tier is B | Path A fails (effective stretch 4%), Path B passes | `stretch_tier` = B, `l1_path` = "B" |
| P8 | Both paths pass | effective stretch = 9%, also within 2% of daily EMA50 | `stretch_tier` = A (from Path A), `l1_path` = "A+B" |
| P9 | Path B passes, other gates fail | within 1% of weekly EMA50, but daily K = 55 | L1 FAIL, `fail_reasons` = ["daily"] (stretch does not appear because Path B passed) |
| P10 | EMA not computable | not enough history for weekly EMA200 | that EMA's distance is null; other EMAs still checked |

### Rule 3 — Weekly MACD Histogram Contraction

| # | Check | Setup | Expected |
|---|---|---|---|
| M1 | Classic contraction | H[W3] = -5.0, H[W2] = -3.0, H[W1] = -1.0 | `macd_hist_pass` = true |
| M2 | Contraction crossing zero | H[W3] = -2.0, H[W2] = -0.5, H[W1] = +1.0 | `macd_hist_pass` = true |
| M3 | Not contracting (W1 worse) | H[W3] = -5.0, H[W2] = -3.0, H[W1] = -4.0 | `macd_hist_pass` = false |
| M4 | Not contracting (flat) | H[W3] = -3.0, H[W2] = -3.0, H[W1] = -2.0 | `macd_hist_pass` = false (W2 not strictly > W3) |
| M5 | Starting positive (no selling to fade) | H[W3] = +1.0, H[W2] = +2.0, H[W1] = +3.0 | `macd_hist_pass` = false (H[W3] not < 0) |
| M6 | Not enough history | fewer weekly closes than needed for MACD(12,26,9) | `macd_hist_pass` = not_evaluable |
| M7 | Bucket in OR logic | vol = false, range = false, cpr = false, macd_hist = true | `l2_result` = PASS, `l2_pass_reasons` = ["macd_hist"] |
| M8 | Bucket NOT_EVALUABLE, others fail | macd_hist = not_evaluable, vol = false, range = false, cpr = false | `l2_result` = FAIL |
| M9 | Bucket NOT_EVALUABLE, another passes | macd_hist = not_evaluable, cpr = true | `l2_result` = PASS, `l2_pass_reasons` = ["cpr"] |
| M10 | In-progress week ignored | mid-week; the in-progress week's histogram would change the result | histogram uses only completed weeks |

### Integration

| # | Check | Setup | Expected |
|---|---|---|---|
| I1 | Path B + L2 MACD hist = Qualified | Path B passes (near daily EMA200), other L1 gates pass, L2 passes via macd_hist only, tier B | Developing (Path B → tier B; tier B caps at Developing) |
| I2 | Path A via carry + existing L2 bucket | today stretch 4%, carried peak 8%, L2 passes via CPR | Qualified (tier A from carry, L2 PASS) |
| I3 | Row text with MACD bucket | L2 PASS via vol and macd_hist, tier A | `Exhaustion ✓ (vol, macd)` |
| I4 | Row text with all 4 buckets | all 4 pass | `Exhaustion ✓ (vol, range, cpr, macd)` |
| I5 | Existing fixtures unchanged | run all R2 L1 and L2 fixtures | all pass (the new rules are additive — they can only add passes, not remove them) |

---

## Definition of done

1. L1 computes Max Stretch Carry and uses `effective_below_ema21_pct` for the Path A stretch gate and tier assignment. The carry window is stateless (recomputed from bars each night).
2. L1 evaluates Path B (EMA proximity) and the stretch gate passes if Path A OR Path B holds. Path B names within ±3% of any of the four EMAs qualify.
3. L2 evaluates the 4th bucket (Weekly MACD Histogram Contraction) alongside the existing three, in the same OR (or 2of3/and) mode.
4. All new config values are added to the `sb_` block. No existing config values are changed or removed.
5. All new logged fields are written. No existing logged fields are removed.
6. All fixtures (new and existing R2) pass. Report any that do not, with the reason; do not adjust a fixture to make it pass.
7. The nightly job runs end to end with no errors.
8. MC, the shared Tiingo fetch, QQQ regime, dashboard structure, pins and UI are untouched. `full_reset.py` is not run.
9. If anything is ambiguous or conflicts with the code, ask Satwik instead of guessing.
