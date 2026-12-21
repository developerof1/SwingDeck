# Short Bursts — Change Note: L1 + UI R4 — Turn Simplification, Weekly Veto, EMA Confluence, Primed Rename (2026-12-20)

**What this is:** four changes to the existing L1 layer, plus a label rename across all setups. It **does not replace** anything from R3 — the R3 rules (Max Stretch Carry, EMA Proximity Path B, MACD Histogram L2 bucket) stay exactly as built. Where this note modifies a rule from the master spec or an earlier note, **this note wins**. Everything not listed under "What changes" stays exactly as built.

**Naming:** unchanged. Setup id `short_bursts`, config prefix `sb_`.

> **Build note (2026-12-20):** the text below is the note as received. Rule 3 as written refers to conviction levels and a tier × QQQ matrix that no longer exist in the code; Satwik corrected it at build time. See "Build resolutions" at the end, which wins over Rule 3, fixtures C5-C8 and I3 below.

## Why

Live case review on 2026-12-18 through 2026-12-20 evaluated 11 names (AGCO, ALB, SOUN, ONON, STNE, SYF, TROW, W, ADBE, CRM, ETN) flagged or missed by the algo after the stochastic period was changed from 14 to 7 on 2026-12-17. Two systematic problems emerged:

1. **Turn gate too slow at the capitulation floor.** Names with daily K pinned below 20 (ALB K=9.85, SOUN K=6, SYF K=5, ETN K=1.87) couldn't meet the 2-point rise threshold fast enough. By the time the daily turned enough to pass the gate, the 4-hour stoch had already ripped from oversold to overbought — the entire trade window was missed.

2. **No weekly direction veto.** Names qualified when the weekly was actively breaking down — weekly K falling AND weekly MACD histogram expanding red (AGCO, ONON, TROW, ADBE). The existing weekly D < 50 gate and weekly stochastic turn check were not enough: weekly K deceleration can fake a turn while MACD is expanding red.

Two additional improvements:

3. **Multi-timeframe EMA confluence not recognized.** ETN showed monthly EMA50 + weekly EMA200 confluence — a powerful signal — but the algo treated it the same as a single-EMA proximity. The existing `ema_proximity_emas` list from R3 already logs which EMAs passed; it just needs a confluence tag.

4. **"Qualified" label is misleading.** The algo surfaces candidates for visual confirmation (especially the 4-hour chart check), not trade-ready names. Renaming to "Primed" sets the right expectation.

Also includes: **stochastic period split** — daily 7,3,3 and weekly 14,3,3 (the code currently uses 7 for everything since the 12/17 change; the weekly should revert to 14).

## Scope

- **Change (L1):** simplify turn gate; add weekly MACD histogram veto.
- **Change (L1 combine):** add EMA confluence conviction boost.
- **Change (UI, all setups):** rename "Qualified" → "Primed" everywhere (Short Bursts AND Momentum Continuation).
- **Change (indicators):** split stochastic periods — daily 7,3,3, weekly 14,3,3.
- **Do not change (hard rule):** the five existing L1 level gates and their values (weekly D < 50, ATR% ≥ 3.0, stretch Path A/B, daily K < 50); the existing four L2 exhaustion buckets and their thresholds; Max Stretch Carry and EMA Proximity Path B logic; the shared Tiingo fetch; the QQQ regime calculation; the dashboard placement, regime header, pins and accordion structure; the nightly job. Do not run `full_reset.py`.

## What changes (summary)

| # | Item | Was (R3) | Now (R4) |
|---|---|---|---|
| 1 | L1 turn gate | K rise ≥ 2.0 pts OR decline decelerating (halving), in both daily and weekly | **Any K increase** (K > prior K, strictly) in both daily and weekly. No minimum point threshold. No deceleration path. No K/D cross requirement |
| 2 | Weekly direction veto | None (weekly D < 50 and weekly turn only) | **New L1 gate:** block if weekly MACD histogram is expanding negative (more negative than the prior completed week). Uses completed bars only |
| 3 | EMA confluence tag | `ema_proximity_emas` logged but not used for conviction | **Conviction boost:** when `ema_proximity_emas` contains entries from both daily and weekly timeframes, boost conviction by one level (Low → Moderate, Moderate → High). Tag as "EMA Confluence" in row text |
| 4 | "Qualified" label | "Qualified" across SB and MC | **"Primed"** everywhere — section headers, status values, combine logic labels, row text. Pure label change, no logic change |
| 5 | Stochastic periods | 7,3,3 for all timeframes | **Daily: 7,3,3. Weekly: 14,3,3.** The daily K, D use period 7. The weekly K, D use period 14. Smoothing (3,3) unchanged |

## What does NOT change (do not touch)

- L1 level gates: weekly D < 50, ATR% ≥ 3.0, stretch (Path A carry + Path B proximity), daily K < 50.
- L1 `sb_l1_turn_timeframes` config — still supports `"both"` (default) and `"either"`.
- The existing four L2 exhaustion buckets (Volume, Range, CPR, Weekly MACD Histogram Contraction) and their thresholds.
- L2's `sb_l2_exhaust_mode` logic (OR / 2of3 / and).
- Max Stretch Carry, EMA Proximity Path B — unchanged.
- Completed bars only, weekly-completion rule, fresh nightly evaluation principle.
- Combine logic (the tier × QQQ matrix), status buckets (except the label), row lifecycle.
- QQQ regime, pins, colours, row format structure.

---

## Rule 1 — Turn Gate Simplification (L1 modification)

### Problem
The 2-point rise threshold and deceleration logic were designed to filter noise, but at the capitulation floor (K < 20), K physically can't rise 2 points fast enough. The entire 4-hour bounce window is missed by the time the daily turn registers.

### Solution
Remove all thresholds. A turn is simply K increasing (K > prior K, strictly). The weekly direction veto (Rule 2) and the weekly turn gate handle false positive filtering.

### Definition

**Daily turn, on the last completed session `t`:**
- `daily_turn` = true if `K[t] > K[t-1]` (strictly greater).
- `daily_turn_type` = `rise` if true, else `none`.

**Weekly turn, on the last completed week:**
- `weekly_turn` = true if `K[W1] > K[W2]` (strictly greater, completed weeks only).
- `weekly_turn_type` = `rise` if true, else `none`.

**Combining:**
- `turn_ok` = `daily_turn AND weekly_turn` when `sb_l1_turn_timeframes = "both"` (default); `daily_turn OR weekly_turn` when `"either"`.
- `turn_source` logged as before (`both`, `daily`, `weekly`, `none`).

### What is removed
- The deceleration path (`decel` turn type) — no longer needed. `daily_turn_type` and `weekly_turn_type` will only ever be `rise` or `none`.
- `daily_dk_now`, `daily_dk_prev`, `weekly_dk_now`, `weekly_dk_prev` — still logged for diagnostics but no longer used in gate logic.

### Config changes
```
sb_l1_turn_rise_min_pts = removed (was 2.0)
sb_l1_turn_decel_ratio = removed (was 0.5)
sb_l1_turn_decel_min_prior_pts = removed (was 1.0)
```
If the config system requires the keys to exist, set them to 0 and bypass the logic. Prefer removal.

### Edge cases
- K flat (K[t] == K[t-1]) does NOT qualify — strictly greater only.
- K at 0 or pinned at the absolute floor: if K[t] = 0.01 and K[t-1] = 0.00, that qualifies.
- All other turn rules unchanged: completed bars only, no look-ahead, no state between nights, missing values → false.

---

## Rule 2 — Weekly MACD Histogram Veto (new L1 gate)

### Problem
The existing weekly checks (D < 50, stochastic turn) don't catch active weekly breakdowns. Weekly K deceleration can fake a turn while the MACD histogram is expanding red — selling momentum is increasing even as K's decline slows. Names like AGCO, ONON, TROW, and ADBE qualified as false positives because of this gap.

### Solution
New L1 gate: block qualification when the weekly MACD histogram is expanding negative on completed bars.

### Definition
1. Compute MACD (12,26,9) on weekly closes (derived from daily bars, completed weeks only). Histogram = MACD line − signal line. (This is the same MACD already computed for the L2 MACD Histogram Contraction bucket.)
2. Take `H[W1]` (most recent completed week) and `H[W2]` (the week before).
3. **FAIL** (veto) if `H[W1] < H[W2]` AND `H[W1] < 0`. In words: the histogram is negative and became more negative this week — selling momentum is expanding.
4. **PASS** otherwise: histogram is positive, or is negative but contracting (less negative), or is flat.

### Why both conditions
- `H[W1] < H[W2]` alone would block names where the histogram goes from +5 to +3 (still positive, still healthy). Adding `H[W1] < 0` ensures the veto only fires when selling momentum is active and growing.

### Config
```
sb_l1_weekly_macd_veto = true    (new; enables/disables the veto)
```

### Logged fields (new, per ticker per run)
- `weekly_macd_hist_w1` (to 4 decimals) — histogram of the most recent completed week. (May already exist from the L2 MACD bucket; reuse if so.)
- `weekly_macd_hist_w2` (to 4 decimals) — histogram of the week before.
- `weekly_macd_veto` (true/false) — true when the veto fires (H[W1] < H[W2] AND H[W1] < 0).

### Interaction with existing gates
- This is a 6th L1 gate. L1 now requires all six to pass.
- `fail_reasons` list order: weekly, atr, stretch, daily, turn, **weekly_macd**.
- The L2 MACD Histogram Contraction bucket is separate and unchanged — it checks for 3 weeks of contraction toward zero (a bullish exhaustion signal). This veto checks for 1 week of expansion away from zero (a bearish momentum signal). They are complementary.

### Edge cases
- Uses completed weeks only (same weekly-completion rule as all other weekly checks).
- If MACD is not computable (not enough history), `weekly_macd_veto` = false (no veto; same treatment as NOT_EVALUABLE in other gates).
- Mid-week blind spot acknowledged: the veto can only see completed weeks. A name passing on Sunday can break down by Wednesday with no algo catch until the next week closes. Visual confirmation of the weekly chart before entry covers this.

---

## Rule 3 — EMA Confluence Conviction Boost (combine modification)

### Problem
ETN showed confluence across multiple timeframes (monthly EMA50 + weekly EMA200 + daily EMA200) — a powerful signal — but the algo treated it identically to a single-EMA proximity pass. The `ema_proximity_emas` list from R3 already captures which EMAs passed; it just needs to inform conviction.

### Solution
When `ema_proximity_emas` contains entries from **both** daily and weekly timeframes, boost conviction by one level and tag the name.

### Definition
1. Check `ema_proximity_emas` (already computed in R3 Path B).
2. `has_daily_ema` = list contains any of `"daily_ema50"`, `"daily_ema200"`.
3. `has_weekly_ema` = list contains any of `"weekly_ema50"`, `"weekly_ema200"`.
4. `ema_confluence` = `has_daily_ema AND has_weekly_ema`.
5. When `ema_confluence` is true:
   - Conviction is boosted one level: Low → Moderate, Moderate → High, High → High (capped).
   - The existing conviction from the tier × QQQ matrix is computed first, then the boost is applied.

### Interaction with status
- The conviction boost can promote a name from Developing to Primed (since conviction Low caps at Developing, boosting Low → Moderate allows Primed status when l2_state = CONFIRMED).
- The boost does NOT change the tier or the QQQ regime — it's a separate modifier applied after the matrix.

### Config
No new config — the feature is always on when Path B data exists.

### Logged fields (new, per ticker per run)
- `ema_confluence` (true/false).
- `conviction_pre_boost` — the conviction before the boost (High/Moderate/Low).
- `conviction` — the final conviction after the boost (may differ from `conviction_pre_boost`).

### Row text change
When `ema_confluence` is true, append `EMA Confluence` after the conviction on Primed and Developing rows:
```
Oversold ✓ (deep) Turn ✓ (K up today, 5d left) | Conviction: High · EMA Confluence
```

---

## Rule 4 — Rename "Qualified" → "Primed" (UI + logic labels)

### What changes
Every occurrence of "Qualified" in the codebase — status values, section headers, combine logic, dashboard rendering, sort logic, pin logic, row text, logged fields, results files — is renamed to **"Primed"**.

### Scope
- **Short Bursts:** all references.
- **Momentum Continuation:** all references.
- **Dashboard:** section headers change from "Qualified" to "Primed".
- **Results/logs:** the status value written to results files changes to `"Primed"`.

### What does NOT change
- The logic that determines which names are Primed (was Qualified) is identical. The conditions (CONFIRMED + conviction High or Moderate) are unchanged.
- The order inside the Primed section is unchanged.
- Developing, Monitored labels are unchanged.

---

## Rule 5 — Stochastic Period Split (indicator change)

### What changes
- **Daily stochastic:** period 7, K smoothing 3, D smoothing 3 (7,3,3). This is what the code currently uses after the 12/17 change. **No change needed for daily.**
- **Weekly stochastic:** period **14**, K smoothing 3, D smoothing 3 (14,3,3). The code currently uses 7 for weekly (changed on 12/17 along with daily). **Revert weekly to 14.**

### Why
The 7-period stochastic is more responsive on the daily, which helps catch turns early. But on the weekly, 7 is too sensitive — it creates false deceleration signals (ONON) and exaggerates small weekly moves. The 14-period weekly provides the directional stability needed for a higher-timeframe filter.

### Config
```
sb_stoch_daily_period = 7      (new; was implicit)
sb_stoch_weekly_period = 14    (new; was implicit)
sb_stoch_k_smooth = 3          (new; was implicit)
sb_stoch_d_smooth = 3          (new; was implicit)
```

### Impact
- All L1 weekly checks (D < 50, weekly turn, weekly MACD veto) use the 14-period weekly stochastic.
- All L1 daily checks (K < 50, daily turn) use the 7-period daily stochastic.
- The L2 MACD Histogram Contraction bucket uses weekly MACD — MACD settings (12,26,9) are unchanged on both timeframes.
- **Queue must be reset** after this change since all historical weekly stochastic values change. See "Queue reset" below.

---

## Combined L1 gate (after R4)

**PASS** if all of the following hold:
1. Weekly D < 50 on the last completed week (14,3,3).
2. ATR% ≥ 3.0.
3. **Stretch (Path A OR Path B)** — unchanged from R3.
4. Daily K < 50 on the last completed session (7,3,3).
5. **Stochastic turn:** K increasing (K > prior K, strictly) in both daily (7,3,3) and weekly (14,3,3) timeframes.
6. **Weekly MACD veto (new):** weekly MACD histogram is NOT expanding negative (not: H[W1] < H[W2] AND H[W1] < 0).

**FAIL** otherwise. **NOT_EVALUABLE** if fewer than 30 completed weekly bars.

`fail_reasons`: weekly, atr, stretch, daily, turn, weekly_macd.

---

## Queue reset

After all R4 changes are built and tested, run a **full queue reset** so the entire watchlist is re-evaluated with the new stochastic periods, simplified turn gate, and weekly veto. This means clearing all existing Short Bursts statuses/results and re-running the nightly evaluation from scratch.

**Do NOT use `full_reset.py`** if it also resets Momentum Continuation. If `full_reset.py` resets both setups, write a targeted reset that clears only Short Bursts results and re-runs the SB evaluation. If `full_reset.py` is SB-only, it can be used.

MC's "Qualified" → "Primed" rename is a text change only and does not require an MC queue reset.

---

## Unit-test fixtures

### Rule 1 — Turn Simplification

| # | Check | K values (K[t-2], K[t-1], K[t] for daily; K[W3], K[W2], K[W1] for weekly) | Expected |
|---|---|---|---|
| T1-R4 | Any increase qualifies | daily: 10.00, 9.50, 9.51 | `daily_turn` = true |
| T2-R4 | Flat does not qualify | daily: 10.00, 9.50, 9.50 | `daily_turn` = false |
| T3-R4 | Decrease does not qualify | daily: 10.00, 9.50, 9.49 | `daily_turn` = false |
| T4-R4 | Small increase at floor | daily: 5.00, 1.00, 1.01 | `daily_turn` = true |
| T5-R4 | Weekly any increase | weekly: 30.00, 25.00, 25.01 | `weekly_turn` = true |
| T6-R4 | Weekly flat | weekly: 30.00, 25.00, 25.00 | `weekly_turn` = false |
| T7-R4 | Weekly decrease | weekly: 30.00, 25.00, 24.99 | `weekly_turn` = false |
| T8-R4 | Decel no longer a path | daily: 40.00, 34.00, 31.00 (old decel would pass) | `daily_turn` = false (K fell, not rose) |
| T9-R4 | Old 2-pt boundary irrelevant | daily: 30.00, 30.00, 31.50 (old rise would fail at < 2.0) | `daily_turn` = true (any increase) |

### Rule 2 — Weekly MACD Histogram Veto

| # | Check | Setup | Expected |
|---|---|---|---|
| V1 | Expanding negative — veto | H[W2] = -3.0, H[W1] = -5.0 | `weekly_macd_veto` = true, L1 FAIL, fail_reasons includes `weekly_macd` |
| V2 | Contracting negative — no veto | H[W2] = -5.0, H[W1] = -3.0 | `weekly_macd_veto` = false |
| V3 | Flat negative — no veto | H[W2] = -3.0, H[W1] = -3.0 | `weekly_macd_veto` = false |
| V4 | Positive and declining — no veto | H[W2] = +5.0, H[W1] = +3.0 | `weekly_macd_veto` = false (H[W1] > 0) |
| V5 | Crossing zero into negative — veto | H[W2] = +1.0, H[W1] = -0.5 | `weekly_macd_veto` = true (H[W1] < H[W2] AND H[W1] < 0) |
| V6 | At zero — no veto | H[W2] = -1.0, H[W1] = 0.0 | `weekly_macd_veto` = false (H[W1] not < 0) |
| V7 | Not enough history | MACD not computable | `weekly_macd_veto` = false |
| V8 | Veto + other gates pass | all 5 other gates pass, veto fires | L1 FAIL, `fail_reasons` = [weekly_macd] |

### Rule 3 — EMA Confluence

| # | Check | Setup | Expected |
|---|---|---|---|
| C1 | Daily + weekly EMAs | `ema_proximity_emas` = ["daily_ema50", "weekly_ema200"] | `ema_confluence` = true, conviction boosted |
| C2 | Daily only | `ema_proximity_emas` = ["daily_ema50", "daily_ema200"] | `ema_confluence` = false |
| C3 | Weekly only | `ema_proximity_emas` = ["weekly_ema50"] | `ema_confluence` = false |
| C4 | Empty list | `ema_proximity_emas` = [] | `ema_confluence` = false |
| C5 | Boost Low → Moderate | conviction_pre_boost = Low, ema_confluence = true | conviction = Moderate; status can now be Primed (was capped at Developing) |
| C6 | Boost Moderate → High | conviction_pre_boost = Moderate, ema_confluence = true | conviction = High |
| C7 | Boost High → High (cap) | conviction_pre_boost = High, ema_confluence = true | conviction = High (no change) |
| C8 | No boost without confluence | conviction_pre_boost = Low, ema_confluence = false | conviction = Low (unchanged) |

### Rule 4 — Rename

| # | Check | Expected |
|---|---|---|
| R1 | SB status output | CONFIRMED + High conviction → status = "Primed" (not "Qualified") |
| R2 | MC status output | MC equivalent of Qualified → "Primed" |
| R3 | Dashboard section header | "Primed" header, not "Qualified" |
| R4 | Sort order | Primed section sorts same as old Qualified section |

### Rule 5 — Stochastic Split

| # | Check | Expected |
|---|---|---|
| SP1 | Daily K uses period 7 | daily K computed with 7,3,3 |
| SP2 | Weekly K uses period 14 | weekly K computed with 14,3,3 |
| SP3 | Daily and weekly K differ | same price data produces different K values for daily vs weekly stochastic |

### Integration

| # | Check | Setup | Expected |
|---|---|---|---|
| I1 | ALB-like: K at floor, tiny increase | daily K goes from 9.85 to 9.90, weekly K rising, no MACD veto | L1 PASS (old algo would FAIL on 2-pt threshold) |
| I2 | AGCO-like: weekly MACD expanding red | daily turn OK, weekly turn OK, but H[W1] = -8.0, H[W2] = -5.0 | L1 FAIL, `fail_reasons` = [weekly_macd] |
| I3 | ETN-like: EMA confluence | Path B passes with daily_ema200 + weekly_ema200, tier B, QQQ not weak → conviction Low, then boosted to Moderate | status = Primed (was Developing under old rules) |
| I4 | Existing R3 fixtures | run all R3 L1 and L2 fixtures | adjust turn fixtures for simplified gate; all others pass |
| I5 | Queue reset | after build, clear SB results, re-run | all names re-evaluated with new stochastic periods and gates |

---

## Definition of done

1. Turn gate simplified to any K increase (strictly greater). Deceleration path removed. No minimum point threshold.
2. Weekly MACD histogram veto added as 6th L1 gate. Blocks when histogram expanding negative on completed weeks.
3. EMA confluence conviction boost implemented using existing `ema_proximity_emas`. Boost applied after the tier × QQQ matrix.
4. "Qualified" renamed to "Primed" across Short Bursts and Momentum Continuation — UI, status values, results files, logged fields.
5. Stochastic periods split: daily 7,3,3 / weekly 14,3,3.
6. All new config values added. Removed config values cleaned up (or zeroed if removal is not possible).
7. All fixtures (new and existing, adjusted for turn simplification) pass. Report any that do not.
8. SB queue reset executed — all names re-evaluated. MC queue NOT reset (rename only).
9. The nightly job runs end to end with no errors.
10. MC logic is untouched beyond the Qualified → Primed rename. `full_reset.py` is not run (unless it is SB-only).
11. If anything is ambiguous or conflicts with the code, ask Satwik instead of guessing.

---

## Build resolutions (added 2026-12-20, at build; these win over the text above)

**Rule 3, as corrected by Satwik.** The note's conviction levels (High / Moderate / Low), the tier × QQQ matrix, `l2_state = CONFIRMED` and the `Conviction: ...` row text do not exist in the code: the L2 R2 combine replaced them (status = L2 pass on tier A Primed / tier B Developing; QQQ is an informational row segment). The note's reference to them was an error in the note, not something to rebuild. The intent is: **EMA confluence lets a tier-B L2 pass become Primed.**
- `ema_confluence` = `ema_proximity_emas` holds at least one daily EMA (`daily_ema50`, `daily_ema200`) and at least one weekly EMA (`weekly_ema50`, `weekly_ema200`).
- Combine: L2 PASS and (tier A **or** `ema_confluence`) → Primed; L2 PASS, tier B, no confluence → Developing; otherwise Monitored. The tier and the QQQ label are untouched.
- Logged: `ema_confluence` and `ema_confluence_promoted` (true when confluence alone moved the row from Developing to Primed). No `conviction` or `conviction_pre_boost` fields.
- UI: an **EMA Confluence badge**, not inline row text, through the existing row-badge hook (`Setup.badge_for`, the `.sd-badge` CSS), on Primed and Developing rows; the row text is unchanged.
- The "interim" label on the L2 R2 combine is dropped: `combine.status_for` is the combine, now taking the confluence flag.
- Fixtures C5-C8 and I3 are written against this mapping (tier B + L2 pass + confluence → Primed; without confluence → Developing; tier A unchanged), not against conviction levels.

**Other defaults chosen at build** (see the as-built section in `Short_Bursts_L1_Spec.md`): status value `PRIMED` (upper case, like `QUALIFIED` was) and ui group `primed`; the weekly MACD histogram fields reuse the existing `macd_hist_w1` / `macd_hist_w2` instead of adding `weekly_macd_hist_w1/w2`; each timeframe turns on its own last two K values.
