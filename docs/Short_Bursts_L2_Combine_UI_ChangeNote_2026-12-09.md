# Short Bursts — Change Note: L2 confirmation, combine, row lifecycle and UI (2026-12-09)

**What this is:** the delta to build. It completes Short Bursts after L1 (R1). Where it differs from `Short_Bursts_L1_Spec.md` or earlier Short Bursts notes, this note wins. If anything is ambiguous or conflicts with the code, ask Satwik instead of guessing.

**Prerequisite:** L1 R1 must be built first (`Short_Bursts_L1_ChangeNote_R1_2026-12-09.md`); if it is not in the repo, stop and tell Satwik. This note adds the confirmation layer, the status mapping, the row lifecycle and the dashboard rows. Build in this order: L2, then combine and lifecycle, then UI.

**Naming:** the chain is **L1 gate, L2 confirmation, combine, row lifecycle**. There is no per-name layer between L1 and L2: the QQQ regime is one market-wide input to combine. Id `short_bursts`, config prefix `sb_`, as before. Momentum Continuation's own L1/L2/L3 are separate and unchanged.

## Why (short)
L1 finds oversold, stretched names but cannot say when the turn starts. Testing showed daily K rising on or soon after the L1 pass gives faster hits, smaller drawdowns and fewer new lows, even though it does not raise the hit rate. Because these trades are meant to pay in days, the wait is capped at 3 sessions. Combine then turns that into the same Qualified / Developing / Monitored buckets as Momentum Continuation, graded by stretch tier and the QQQ regime. The row lifecycle keeps the board short: a flag leaves when the target is reached, the bounce fails, or it gets old.

## Scope
- **Add:** L2 logic, the regime value used by combine, status mapping, row lifecycle (reference levels logged, not shown), the Short Bursts dashboard accordions and one-line row text, one plain events file.
- **Do not change:** Momentum Continuation logic, config, statuses, results, logs or rows; L1 R1 logic; the shared Tiingo fetch.
- **Do not run `full_reset.py`.** No Short Bursts rows exist on the dashboard yet, so there is no queue to reset. Do not pause or alter the nightly job.
- Short Bursts pins are stored separately from MC pins.

## Files and logging
- Write the L2 and combine fields listed below into the existing `short_bursts` results file.
- **Fill the `final status` column** of the existing ROC/capitulation file now that combine exists (it was blank until this part). Keep its path and columns.
- **New plain events file, one row per episode** (ticker + arm date), updated in place as the state changes (not an append-only log; no `rule_version`). Columns: ticker, arm_date, arm_tier, fire_date, window_day_of_fire, capitulation_in_window, qqq_weak at fire, conviction, latest l2_state, latest status, date the episode ended (COMPLETED, INVALIDATED, LAPSED or EXPIRED), sessions from fire to that end. Purpose: Satwik reviews live cases against it and revises the thresholds. Choose the format and location to fit the repo and tell Satwik what you chose.
- One summary line per run with counts of Qualified, Developing, Monitored and NOT_EVALUABLE.

## L2 — confirmation (the turn)

**Purpose:** L1 says the name is oversold and stretched. L2 says the first sign of the turn has appeared (daily K rising) inside a short window after L1 passed, so the flag is early. Every session counts in a trade that is expected to pay in days, so the window is short.

All indicators are Stochastic (14,3,3) on completed daily sessions, as in L1. Never use a partial bar.

### Definitions
- **L1 as of a past session.** Compute L1 for each of the last 15 completed sessions using only the bars, and the last completed week, that existed at that session (no look-ahead). NOT_EVALUABLE counts as not passed.
- **Arm day `s` (episode start).** A session where L1 PASSED and L1 did not pass on any of the previous `sb_l2_quiet_sessions` (5) completed sessions.
- **Window.** Arm day `s` through `s + sb_l2_window_sessions` (3), so up to four sessions including the arm day. Sessions keep counting even if L1 stops passing during the window.
- **Fire day `f`.** The first session in the window where `K[f] > K[f-1]` (strictly greater; equal does not count). The fire can be the arm day itself.
- **Burst low** = the lowest Low from `s` through `f`, both included.
- **Confirm close** = `Close[f]`. **Target** = `Close[f] * (1 + sb_target_pct/100)`, with `sb_target_pct = 5.0`.
- **Live episode.** For evaluation session `t`, use the most recent arm day `s` with `t - s <= sb_l2_window_sessions + sb_row_valid_sessions` (3 + 5 = 8 sessions). If there is none, there is no live episode.

### L2 state (exactly one per ticker per run, first match wins)
```
NOT_EVALUABLE  L1 is NOT_EVALUABLE for the ticker (fewer than 30 completed weekly bars)
no live episode:
    EXPIRED    L1 PASSES today (it belongs to an older episode whose window is over)
    NONE       otherwise
live episode, no fire yet:
    ARMED      t <= s + 3          days_left = s + 3 - t
    EXPIRED    t >  s + 3          window ended without K rising
live episode, fired on f (f <= t):
    COMPLETED    some session k in (f, t] has High[k] >= target
    INVALIDATED  some session k in (f, t] has Close[k] < burst low (strictly below)
                 # if both happen on the same session, COMPLETED wins; if on different sessions, the earlier one wins
    LAPSED       t - f > sb_row_valid_sessions (5), and neither of the above happened
    CONFIRMED    otherwise     sessions_since_fire = t - f   (0 = fired today)
```
An INVALIDATED, COMPLETED, LAPSED or EXPIRED name does not come back until a new arm day exists (L1 must be absent for 5 sessions and then pass again).

### Fields to log per ticker per run (L2 and combine; prefix `sb_`)
`l2_state, arm_date, fire_date, window_day_of_fire` (0 to 3), `sessions_since_fire, days_left, burst_low, confirm_close, target_price, arm_tier` (the stretch tier A/B on the arm day, from L1), `capitulation_in_window` (L1 capitulation true on any session from the arm day through the fire day, or through today if not fired), `qqq_weak, qqq_below_ema21_pct, conviction, status`.

### Evidence and honest limits
All in-sample, bull-heavy, tested on the R1 daily CSVs from 2024 onward.
- **K rising as a turn signal (16 names, inside the L1 gate, 685 resolved days):** hit rate (+5% within 10 sessions) 73.7% vs 74.9% when K is not rising, so it does not raise the hit rate. It improves entry quality: median 2 vs 3 sessions to hit, median drawdown before the hit -2.8% vs -4.0%, and the 20-session low broke on 35% of days vs 62%. So L2 is a **risk and timing trigger, not a hit-rate filter**.
- **The 3-session window itself was only tested on 5 names** (AFRM, COIN, CHWY, SNPS, ANET), 51 episodes (an episode = first L1 pass with none in the previous 5 sessions): K rising fired in 41 (80%); hit 58.5% vs 65.9% for entering on the arm day in the same 41; median drawdown -3.8% vs -5.3%; 20-session low broke 54% vs 63%. Small sample.
- **Gap narrowing (K below D with the K-D gap shrinking) as a second path was tested and dropped:** an OR of the two paths fired in 100% of episodes, 35% of them on the arm day, with hit rate identical to entering on the arm day (60.8%) and almost no drawdown benefit.
- **Dropped for V1 (tested on the 16-name set):** K deceleration alone (70.9% vs 75.9%), K crossing above D (too late; fresh cross 72.3% on 83 days), MACD histogram or cross (adds little on top of K rising; the cross fired on only 12 days), weekly K tapering or rising (the +9 point gain was only in 2025 and in low-ATR names; run-level p about 0.37), RSI (overlaps stochastic; no trend requirement in this setup).
- **Known gap:** in a long continuing L1 run where K does not rise inside the 3-session window, the name expires and is not re-armed until L1 has been absent for 5 sessions. K rising later in that run is missed. Accepted for V1; first candidate for a revision once live cases show how often it happens.

## Combine — status

### Conviction
`tier` = the L1 stretch tier on the arm day (A or B). `qqq_weak` = the market regime value (QQQ close at least `sb_qqq_below_ema21_min_pct` = 2.0% below QQQ EMA21; see `Short_Bursts_MarketRegime_Note_2026-12-09.md`), taken **as of today for ARMED names and as of the fire day for names that have fired** (so conviction does not flicker after the signal). If QQQ data for that session is missing or stale, `qqq_weak` is null and is graded as **not weak**; the row shows `QQQ unknown`.

| Tier | QQQ weak | QQQ not weak or unknown |
|---|---|---|
| A | **High** | **Moderate** |
| B | **Moderate** | **Low** |

Capitulation (ROC5 <= -15%) is shown as a tag and does **not** change conviction: it already forces tier A in L1, so adding it again would count it twice.

### Status (one per ticker per run)
| Status | Condition |
|---|---|
| **Qualified** | `l2_state` = CONFIRMED and conviction is High or Moderate |
| **Developing** | `l2_state` = ARMED (any conviction), or `l2_state` = CONFIRMED with conviction Low (Low is capped at Developing, never Qualified) |
| **Monitored** | everything else: NOT_EVALUABLE, NONE, EXPIRED, INVALIDATED, COMPLETED, LAPSED |

The status is written for every ticker on every run, including pinned ones.

## Row lifecycle (the exit layer, informational only)
SwingDeck is a screener, not an execution tool, so the exit layer **does not place or manage anything**. It only decides how long a flag stays on the board and which reference levels the row shows. There is no trailing stop and no position sizing.
- **Reference levels (logged, not shown on the row):** target price (confirm close +5%), burst low (the line below which the bounce has failed) and sessions left on the board are written to the results file and the events file, so Satwik can read them there. The row stays one line, like MC.
- **A flag leaves the board** (moves to Monitored) on the first of: target reached (COMPLETED), a close below the burst low (INVALIDATED), or `sb_row_valid_sessions` (5) sessions after the fire day (LAPSED).
- **Why close below the burst low:** among the 41 fires in the 5-name test, 20 closed below the burst low within 10 sessions before reaching +5%, and only 20% of those (4 of 20) still reached +5% afterwards, against 59% for all fires; 11 of the 20 did it on the first session after the fire. Running the lifecycle rules above exactly as written over those 41 fires gives 18 INVALIDATED, 18 COMPLETED while still on the board, and 5 LAPSED. The median distance from the confirm close down to the burst low was 4.3%, so the invalidation line sits at about the same distance as the 5% target. Shown for information; reward-to-risk is not used as a gate.
- **Why 5 sessions:** of the hits in that test, 71% came by session 3 and 79% by session 5; a flag older than a week is not an early entry. The trade itself is still judged on the 10-session horizon of the +5% test.

## UI

Names on screen: **Oversold** = L1, **Turn** = L2. No other new labels.

### Placement and structure
- A **Short Bursts accordion for each watchlist**, placed after the Momentum Continuation accordions. Reuse MC's status buckets (Qualified, Developing, and Monitored as the collapsed "Other monitored" toggle), section headings with counts, status dots, pin icon, dimming, layout and colours. No new colours except the two glyph colours below.
- **Regime header, once:** a single line at the top of the Short Bursts area (not per row, not per watchlist). With `qqq_below_ema21_pct = 100 * (EMA21 - close) / EMA21` (positive = below), show its absolute value to one decimal: `QQQ {x.x}% below its 21-day average - weak` when the value is 2.0 or more; `QQQ {x.x}% below its 21-day average - not weak` when it is between 0 and 2.0; `QQQ {x.x}% above its 21-day average - not weak` when it is negative; `QQQ regime unknown` when it is null.
- **Order inside Qualified:** conviction High before Moderate, then the most recent fire first (smaller `sessions_since_fire`), then ticker A to Z. **Developing:** conviction High, Moderate, Low; within that, CONFIRMED (Low) before ARMED; ARMED with fewer `days_left` first; then ticker A to Z. **Monitored:** ticker A to Z.
- **Pins:** the pin icon works as in MC. Pins for Short Bursts are stored under the `short_bursts` key, independent of MC pins. A pinned name stays visible in its section whatever its status.
- **No queue reset.** There are no Short Bursts rows in the dashboard yet, so nothing needs wiping. Do not run `full_reset.py`. Do not touch MC rows.

### Row text
One line under the ticker and company name, the same shape as MC's row. Line 1 (ticker and company name) is unchanged. Line 2 is built from fields, never hard-coded, in an "attribute: value" style for the grade:

```
Oversold {glyph} ({stretch}) Turn {glyph} ({detail}) | Conviction: {High|Moderate|Low}
```
- **Oversold glyph** from the L1 result: ✓ if L1 PASSES today **or** a live episode exists (L1 can fail the day after a bounce starts, because price is no longer 6% below EMA21, and the row must not show ✕ for a name that is Qualified); otherwise ✕; NOT_EVALUABLE shows `Oversold (not enough history yet)` with no glyph.
- **Oversold bracket `({stretch})`:** Qualified and Developing rows only. `deep` when `arm_tier` is A, `shallow` when B, then `, capitulation` appended when `capitulation_in_window` is true (for example `(deep, capitulation)`). Not shown on Monitored rows.
- **Turn glyph:** CONFIRMED ✓ (muted teal-green); ARMED ↗ (muted amber, from the existing palette); EXPIRED, INVALIDATED, COMPLETED, LAPSED ✕ (muted orange); NONE and NOT_EVALUABLE –.
- **Turn bracket `({detail})`:**
  - CONFIRMED: `K up today, {sessions_left}d left` when `sessions_since_fire` = 0, else `K up {n}d ago, {sessions_left}d left`, where `sessions_left = sb_row_valid_sessions - sessions_since_fire`; when `sessions_left` = 0 write `last day` instead of `0d left`
  - ARMED: `waiting, {days_left}d left`; when `days_left` = 0, `waiting, last day`
  - EXPIRED: `window ended`; INVALIDATED: `broke burst low`; COMPLETED: `target reached`; LAPSED: `signal aged out`
  - NONE, NOT_EVALUABLE: no bracket
- **Grade, after the `|`:** Qualified and Developing rows only, always as `Conviction: High`, `Conviction: Moderate` or `Conviction: Low`. The tier and the QQQ regime that produced it are not repeated on the row: the tier shows in the Oversold bracket and the regime in the header.
- **Monitored rows:** the two checks and the Turn bracket only, no Oversold bracket, no grade.
- **No third line.** Target price and burst low are logged, not shown.

Examples (placeholder names):
```
Qualified
  AAA  Company A
  Oversold ✓ (deep, capitulation) Turn ✓ (K up today, 5d left) | Conviction: High
  BBB  Company B
  Oversold ✓ (deep) Turn ✓ (K up 2d ago, 3d left) | Conviction: Moderate
Developing
  CCC  Company C
  Oversold ✓ (shallow) Turn ↗ (waiting, 2d left) | Conviction: Moderate
  DDD  Company D
  Oversold ✓ (shallow) Turn ✓ (K up today, 5d left) | Conviction: Low
Monitored
  Oversold ✓ Turn ✕ (window ended)
  Oversold ✓ Turn ✕ (broke burst low)
  Oversold ✓ Turn ✕ (target reached)
  Oversold ✓ Turn ✕ (signal aged out)
  Oversold ✕ Turn –
  Oversold (not enough history yet) Turn –
```

### Not on screen (do not add)
Badges, tooltips, a third line, target or burst-low prices, the tier letter, the QQQ regime (header only), the daily K value, the K-D gap, MACD, weekly K, ATR%, `below_ema21_pct`, a score or number out of any maximum, a status word on the row.

## Config (one `sb_` block, with the L1 values already there)
```
sb_l2_window_sessions = 3
sb_l2_quiet_sessions = 5
sb_target_pct = 5.0
sb_row_valid_sessions = 5
sb_qqq_below_ema21_min_pct = 2.0
```

## Unit-test fixtures (implementation checks only; report pass/fail, never adjust a fixture to make it pass)

Price fixtures are small synthetic daily OHLC series. Where a row says "K sequence", build prices that produce those K values, or feed K directly if the code lets you test the layer on indicator values. `s` is the arm day, `f` the fire day, `t` the evaluation session.

### L2 logic
| # | Check | Setup | Expected |
|---|---|---|---|
| 1 | Fire on the arm day | L1 PASSES on `s`; K[s] > K[s-1] | state CONFIRMED on `s`, `window_day_of_fire` = 0, `sessions_since_fire` = 0 |
| 2 | Fire on the last window day | K falls on s, s+1, s+2; K[s+3] > K[s+2] | CONFIRMED on s+3, `window_day_of_fire` = 3 |
| 3 | Window ends | K falls on s to s+3; K rises first on s+4 | ARMED with `days_left` 3, 2, 1, 0 on s, s+1, s+2, s+3; EXPIRED on s+4 and later (until a new arm day) |
| 4 | K equal to the prior K | K[s+1] == K[s] exactly | no fire on s+1 |
| 5 | L1 stops passing inside the window | L1 passes on s, fails from s+1; K rises on s+2 | still CONFIRMED on s+2 |
| 6 | Quiet-session rule | L1 passes on s, not on s+1..s+5, passes on s+6 | new arm day on s+6 |
| 7 | No new arm day inside 5 sessions | L1 passes on s, fails s+1..s+4, passes on s+5 | s+5 is not a new arm day |
| 8 | Continuing L1 run | L1 passes on 12 consecutive sessions, K never rises in the first 4 | EXPIRED from s+4; not re-armed during the run; if L1 passes today and no arm day is within 8 sessions, state EXPIRED, not NONE |
| 9 | Burst low | Lows s..f are 10, 9, 9.5, 9.2 (f = s+3) | burst low 9 (includes `s` and `f`) |
| 10 | Target boundary | confirm close 100; High on f+2 exactly 105.00 | COMPLETED; with 104.99 not COMPLETED |
| 11 | Invalidation boundary | burst low 9.00; close on f+1 exactly 9.00 | not INVALIDATED; close 8.99 INVALIDATED |
| 12 | Same-session tie | on f+1 High >= target and Close < burst low | COMPLETED |
| 13 | Earlier event wins | INVALIDATED on f+1, High >= target only on f+3 | INVALIDATED on f+1 and stays INVALIDATED on f+3 |
| 14 | Lapse | no target, no invalidation | CONFIRMED when `t - f` = 5; LAPSED when `t - f` = 6 |
| 15 | Tier and capitulation are read from L1 | arm day tier B, capitulation true on s+1 | `arm_tier` B, `capitulation_in_window` true; L2 does not recompute either |
| 16 | No look-ahead | a name whose weekly D is below 50 only after a week completes on a later day | L1 as of an earlier session uses the earlier week's values, and the arm day is not moved back |
| 17 | Friday-holiday week | week ending Thursday | completes on Thursday, as L1 |
| 18 | Partial daily bar | latest bar is in progress | ignored; evaluation uses the last completed session |
| 19 | Not evaluable | fewer than 30 completed weekly bars | NOT_EVALUABLE, all other L2 fields null |

### Combine
| # | Check | Inputs | Expected |
|---|---|---|---|
| 20 | Conviction matrix | tier A/B x weak true/false | A+weak High; A+not weak Moderate; B+weak Moderate; B+not weak Low |
| 21 | Unknown regime | `qqq_weak` null, tier A and tier B | graded as not weak: Moderate and Low; row text says `QQQ unknown` |
| 22 | Status mapping | CONFIRMED with High, Moderate, Low; ARMED with High, Moderate, Low; each of NONE, EXPIRED, INVALIDATED, COMPLETED, LAPSED, NOT_EVALUABLE | Qualified, Qualified, Developing; Developing x3; Monitored x6 |
| 23 | Regime timing | ARMED name on a weak day, QQQ turns not weak next day | conviction follows today's regime while ARMED |
| 24 | Regime frozen at fire | name fires on a weak day, QQQ turns not weak next day | CONFIRMED conviction stays graded on the fire day's regime |
| 25 | Capitulation is not a bonus | capitulation true on the arm day, QQQ not weak | L1 gives tier A; conviction is Moderate (A + not weak), not stepped up to High; row shows `Tier A, capitulation` |

### UI row text (feed field values directly)
| # | Check | Inputs | Expected |
|---|---|---|---|
| 26 | Qualified, fired today | CONFIRMED, tier A, capitulation, High, `sessions_since_fire` 0 | `Oversold ✓ (deep, capitulation) Turn ✓ (K up today, 5d left) \| Conviction: High`; nothing under it |
| 27 | Qualified, fired 2 sessions ago | `sessions_since_fire` 2, tier A, no capitulation, Moderate | `Oversold ✓ (deep) Turn ✓ (K up 2d ago, 3d left) \| Conviction: Moderate` |
| 28 | Last day on board | `sessions_since_fire` 5 | Turn bracket `K up 5d ago, last day` |
| 29 | Developing, waiting | ARMED, `days_left` 2, tier B, Moderate | `Oversold ✓ (shallow) Turn ↗ (waiting, 2d left) \| Conviction: Moderate` |
| 30 | Developing, last day | ARMED, `days_left` 0 | Turn bracket `waiting, last day` |
| 31 | Developing, Low conviction confirmed | CONFIRMED, tier B, Low | `Oversold ✓ (shallow) Turn ✓ (K up today, 5d left) \| Conviction: Low` |
| 32 | Oversold after the bounce | CONFIRMED, L1 FAILS today | `Oversold ✓` (live episode), not ✕ |
| 33 | Monitored detail words | EXPIRED, INVALIDATED, COMPLETED, LAPSED | `Oversold ✓ Turn ✕ (window ended)`, `(broke burst low)`, `(target reached)`, `(signal aged out)`; no Oversold bracket, no grade |
| 34 | Monitored, L1 failed, no episode | NONE | `Oversold ✕ Turn –` |
| 35 | Not enough history | NOT_EVALUABLE | `Oversold (not enough history yet) Turn –` |
| 36 | Missing values | status Monitored, L2 fields null | no error; the missing check shows – |
| 37 | Regime header | `qqq_below_ema21_pct` 3.1, 1.2, -0.8, null | `QQQ 3.1% below its 21-day average - weak`; `QQQ 1.2% below its 21-day average - not weak`; `QQQ 0.8% above its 21-day average - not weak`; `QQQ regime unknown` |
| 38 | Sort order | 3 Qualified and 4 Developing rows with mixed conviction, fire age and `days_left` | order as in the UI section |
| 39 | Pins | pin a Monitored name; run | the name stays visible in Monitored with a pin; MC pins unchanged |
| 40 | Nothing else touched | run the nightly job | no MC row, status, config, result or log changes; no queue reset; `full_reset.py` not run |
| 41 | Old and extra copy absent | render one row of each status | none of `Score`, `/5`, `Strength`, `Pullback`, `Trend`, `Tier`, `QQQ`, `Target`, `Burst low` appears on a Short Bursts row, and no row has a third line |

## Open items, handled later with live data (do not build)
- Whether a long continuing L1 run should re-arm L2 (see the known gap above).
- Whether the board lifetime should be 5 sessions or longer, and whether the burst low is the right invalidation line (the events file will show).
- Whether tier B with a not-weak QQQ should show at all, and whether Moderate should be Qualified.
- Crypto: the regime is null for crypto rows; the R1 gate had no edge on crypto in testing. Not changed here.
- QQQ CSV used for the evidence ended 2026-11-12; production reads live QQQ data.

## Definition of done
1. L2 states, the combine status and the lifecycle match the rules above; L1 R1 unchanged; MC untouched.
2. Short Bursts accordions render with the regime header, row text, reference line, ordering and pins as specified; nothing else on the dashboard changed.
3. The events file and the filled `final status` column exist, and the run summary line is logged.
4. All fixtures pass. Report any that do not, with the reason; do not adjust a fixture to make it pass.
5. The nightly job runs end to end on a small fixture dataset, with no errors from the new module.
