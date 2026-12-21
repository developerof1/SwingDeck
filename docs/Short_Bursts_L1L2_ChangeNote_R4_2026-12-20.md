# Short Bursts — Change Note: R4 — Turn Simplification, Weekly Veto, EMA Confluence, Primed Rename (2026-12-20)

**What this is:** four targeted changes only. Everything not listed here stays exactly as built in R3. Where this note modifies a rule from the master spec or an earlier note, **this note wins**.

## Why

Live case review on 2026-12-18 through 2026-12-20 evaluated 11 names against stochastic-7 results. Three systematic issues emerged:

1. **Turn gate too slow at the capitulation floor.** Names with daily K pinned below 20 couldn't meet the 2-point rise threshold. By the time the daily turned enough, the 4-hour trade window was missed (ALB, SOUN, SYF, ETN).

2. **No weekly direction veto.** Names qualified when the weekly was actively breaking down — weekly MACD histogram expanding red (AGCO, ONON, TROW, ADBE).

3. **Multi-timeframe EMA confluence not recognized.** ETN showed monthly EMA50 + weekly EMA200 confluence but the algo treated it the same as a single-EMA proximity.

Additionally: "Qualified" label is misleading — renaming to "Primed."

## Summary of changes

| # | Item | What changes |
|---|---|---|
| 1 | L1 turn gate | Remove minimum point threshold on rise. Keep deceleration unchanged. Turn = any K rise (strictly) OR decel |
| 2 | Weekly MACD veto | New 6th L1 gate: block if weekly MACD histogram expanding negative on completed bars |
| 3 | EMA confluence | When `ema_proximity_emas` has both daily and weekly entries, promote tier-B Developing → Primed. Show "EMA Confluence" badge |
| 4 | Rename | "Qualified" → "Primed" across SB and MC — labels only, no logic change |

---

## Rule 1 — Turn Gate Simplification

### Change
Remove `sb_l1_turn_rise_min_pts` (was 2.0). Any K increase (K[t] > K[t-1], strictly greater) now qualifies as a rise. No minimum point requirement.

Deceleration is **unchanged** — it remains an alternative turn path. `sb_l1_turn_decel_ratio` (0.5) and `sb_l1_turn_decel_min_prior_pts` (1.0) stay as-is.

Turn = rise OR decel, applied to both daily and weekly (per `sb_l1_turn_timeframes`).

### Config
```
sb_l1_turn_rise_min_pts = removed (or set to 0 and bypass the check)
```

### Edge cases
- K flat (K[t] == K[t-1]) does NOT qualify as rise — strictly greater only. Decel may still fire.
- K at 0 or pinned at floor: K going from 0.00 to 0.01 qualifies as rise.

### Fixtures

| # | Check | K values | Expected |
|---|---|---|---|
| T1-R4 | Any increase qualifies | daily: 10.00, 9.50, 9.51 | `daily_turn` = true (rise) |
| T2-R4 | Flat does not qualify | daily: 10.00, 9.50, 9.50 | `daily_turn` = false (unless decel fires) |
| T3-R4 | Small increase at floor | daily: 5.00, 1.00, 1.01 | `daily_turn` = true (rise) |
| T4-R4 | Decel still works | daily: 40.00, 34.00, 33.50 | rise = false, decel = true. `daily_turn` = true (decel) |
| T5-R4 | Old 2-pt boundary irrelevant | daily: 30.00, 30.00, 31.50 | `daily_turn` = true (rise) |
| T6-R4 | Weekly any increase | weekly: 30.00, 25.00, 25.01 | `weekly_turn` = true (rise) |

---

## Rule 2 — Weekly MACD Histogram Veto (new L1 gate)

### Change
New 6th L1 gate. L1 now requires all six to pass. `fail_reasons` list order: weekly, atr, stretch, daily, turn, **weekly_macd**.

**FAIL** (veto) if `H[W1] < H[W2]` AND `H[W1] < 0` — the histogram is negative and became more negative this week (expanding selling momentum). Uses completed bars only.

**PASS** otherwise — histogram positive, or negative but contracting/flat.

MACD settings: 12,26,9 (same as the existing L2 MACD bucket — reuse the computation).

### Config
```
sb_l1_weekly_macd_veto = true    (new; enables/disables)
```

### Logged fields (new)
- `weekly_macd_hist_w1` — histogram of most recent completed week (may already exist from L2 MACD bucket; reuse if so)
- `weekly_macd_hist_w2` — histogram of week before
- `weekly_macd_veto` (true/false) — true when veto fires

### Edge cases
- Uses completed weeks only.
- Not enough history → `weekly_macd_veto` = false (no veto).
- The L2 MACD Histogram Contraction bucket is separate and unchanged (3 weeks contracting toward zero). This veto checks 1 week expanding away from zero. They are complementary.

### Fixtures

| # | Check | Setup | Expected |
|---|---|---|---|
| V1 | Expanding negative — veto | H[W2] = -3.0, H[W1] = -5.0 | `weekly_macd_veto` = true, L1 FAIL |
| V2 | Contracting negative — no veto | H[W2] = -5.0, H[W1] = -3.0 | `weekly_macd_veto` = false |
| V3 | Flat negative — no veto | H[W2] = -3.0, H[W1] = -3.0 | `weekly_macd_veto` = false |
| V4 | Positive and declining — no veto | H[W2] = +5.0, H[W1] = +3.0 | `weekly_macd_veto` = false |
| V5 | Crossing zero into negative — veto | H[W2] = +1.0, H[W1] = -0.5 | `weekly_macd_veto` = true |
| V6 | At zero — no veto | H[W2] = -1.0, H[W1] = 0.0 | `weekly_macd_veto` = false |
| V7 | Not enough history | MACD not computable | `weekly_macd_veto` = false |

---

## Rule 3 — EMA Confluence Promotion

### Change
When `ema_proximity_emas` (from R3 Path B) contains entries from **both** daily and weekly timeframes, promote a tier-B L2-pass name from Developing to Primed.

- `has_daily_ema` = list contains any of `"daily_ema50"`, `"daily_ema200"`
- `has_weekly_ema` = list contains any of `"weekly_ema50"`, `"weekly_ema200"`
- `ema_confluence` = `has_daily_ema AND has_weekly_ema`

Status mapping:
- **Tier A + L2 pass** → Primed (unchanged). `ema_confluence` logged but no promotion needed.
- **Tier B + L2 pass + ema_confluence** → **Primed** (promoted from Developing).
- **Tier B + L2 pass + no ema_confluence** → Developing (unchanged).

Show **"EMA Confluence" badge** (not tag) on the row when `ema_confluence` is true — use the existing `sd-badge` style or row-badge hook.

### Important build note
The code does **not** have conviction levels (Low/Moderate/High). It uses a direct tier-based combine (tier A = Primed, tier B = Developing). This rule works within that existing combine. Do not add conviction fields.

If the L2 R2 interim combine label still exists in the code, **remove it** — this is the proper combine now.

### Logged fields (new)
- `ema_confluence` (true/false)
- `ema_confluence_promoted` (true/false) — true only when promoted from Developing to Primed

### Fixtures

| # | Check | Setup | Expected |
|---|---|---|---|
| C1 | Daily + weekly, tier B | `ema_proximity_emas` = ["daily_ema50", "weekly_ema200"], tier B, L2 pass | confluence = true, promoted = true, status = Primed |
| C2 | Daily only, tier B | `ema_proximity_emas` = ["daily_ema50", "daily_ema200"], tier B, L2 pass | confluence = false, status = Developing |
| C3 | Weekly only, tier B | `ema_proximity_emas` = ["weekly_ema50"], tier B, L2 pass | confluence = false, status = Developing |
| C4 | Confluence on tier A | tier A, L2 pass, confluence = true | promoted = false, status = Primed (already Primed) |
| C5 | Confluence but no L2 pass | tier B, L2 not passed, confluence = true | promoted = false, status unchanged |
| C6 | Badge shown | confluence = true, status = Primed | "EMA Confluence" badge visible |

---

## Rule 4 — Rename "Qualified" → "Primed"

Rename every occurrence of "Qualified" to **"Primed"** — status values, section headers, combine logic labels, dashboard rendering, sort/pin logic, row text, logged fields, results files. Applies to both **Short Bursts and Momentum Continuation**. Pure label change, no logic change.

---

## Stochastic consolidation

If the code has split the stochastic into separate daily/weekly constants (e.g. `SB_STOCH_DAILY_PERIOD`, `SB_STOCH_WEEKLY_PERIOD`), **consolidate back to a single `SB_STOCH` constant** at period 7, smoothing 3,3. Both daily and weekly use the same stochastic settings. This is a revert, not a new change.

---

## Queue reset

After all changes are built and tested, **reset the Short Bursts queue** so the entire watchlist is re-evaluated with the simplified turn gate and weekly veto.

**Do NOT use `full_reset.py`** if it also resets Momentum Continuation. MC only gets the Qualified → Primed rename (no queue reset needed for MC).

---

## What NOT to touch

- The five existing L1 level gates and their values
- The four L2 exhaustion buckets and their thresholds
- Max Stretch Carry, EMA Proximity Path B logic
- Stochastic period (7,3,3 for both daily and weekly — do not split or change)
- MACD settings (12,26,9)
- QQQ regime, pins, colours, row format, accordion
- The nightly job
- Do not run `full_reset.py`

## Definition of done

1. Turn gate simplified: any K increase qualifies as rise. Deceleration path retained unchanged.
2. Weekly MACD histogram veto added as 6th L1 gate.
3. EMA confluence promotion implemented. Badge shown. No conviction fields. Interim combine removed if it exists.
4. "Qualified" → "Primed" across SB and MC.
5. Stochastic consolidated back to single `SB_STOCH` at 7,3,3 if it was split.
6. All fixtures pass. Report any that fail.
7. SB queue reset executed. MC queue NOT reset.
8. Nightly job runs end to end with no errors.

---

## Build record (2026-12-20)

- Replaces the first version of this note, which had deceleration removed, a daily/weekly stochastic split (weekly 14) and a conviction-based Rule 3; the first build followed it and was rolled back the same day.
- Status value `PRIMED` (upper case, like `QUALIFIED` was) and group `primed`; legacy `qualified` groups and pins are mapped on read.
- The weekly MACD fields reuse the existing `macd_hist_w1` / `macd_hist_w2` instead of adding `weekly_macd_hist_w1/w2`.
- The EMA Confluence badge shows on Primed and Developing rows (a Monitored row with confluence has none).

