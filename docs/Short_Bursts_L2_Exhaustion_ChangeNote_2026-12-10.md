# Short Bursts — Change Note: L2 seller-exhaustion revision (2026-12-10)

**What this is:** a delta to the Short Bursts build that is already live (L1 R1, L2, combine, row lifecycle, UI, from `Short_Bursts_L2_Combine_UI_ChangeNote_2026-12-09.md`). It **replaces the L2 trigger, the L2 state rules, the conviction rule and the status mapping**, and makes the small row-text and logging changes that follow from them. Where it differs from the 2026-12-09 note or the master spec `Short_Bursts_L1_Spec.md`, **this note wins**. Everything not listed under "What changes" stays exactly as built. If anything is ambiguous or conflicts with the code, ask Satwik instead of guessing.

**Naming:** unchanged. Setup id `short_bursts`, config prefix `sb_`, layer chain L1 gate, L2 confirmation, combine, row lifecycle.

## Why (short)
The first live days showed the L2 turn signal firing on names where selling had not abated. Examples: AAP (K ticked up 1-2 points on a down-close day, K and D still under 20, price still below every EMA), AGCO (a fresh multi-month low, closed at the low, no wick) and ALB (weekly stoch pinned at the floor for months, daily K arriving under 50 only by rolling over from about 55). The old rule, "K strictly above the previous K within 3 sessions of L1 passing", counts any uptick, however small, and arms every name that passes L1 regardless of whether it is still making lows. The core question for this setup is **seller exhaustion**: has the selling actually stopped. This revision makes L2 test that directly, using price (no decisive new low) plus the stochastic (a meaningful K rise, graded by whether K/D has left the floor).

## Scope
- **Change:** the L2 fire trigger and episode rules, the burst-low definition, conviction, the status mapping, the ARMED/Developing treatment, and the row text that depends on them (listed below). Logging and config follow from these.
- **Do not change (hard rule):** Momentum Continuation logic, config, statuses, results, logs or rows; **L1 R1 in every respect** (gate values, the 6% floor, tier and capitulation computation); the shared Tiingo fetch; the QQQ regime calculation; the dashboard placement, regime header, pins and accordion structure; the nightly job. Do not run `full_reset.py`. Do not pause or alter the nightly job.
- Short Bursts rows already exist on the dashboard from the 2026-12-09 build. This change recomputes their L2 state, status and row text on the next run. No queue reset is needed.

## What changes (summary)
| # | Item | Was | Now |
|---|---|---|---|
| 1 | Fire trigger | K[t] > K[t-1], any size | **K rises by at least 1.0 point** (`K[t] - K[t-1] >= 1.0`) **and no decisive new low in the last 3 sessions**, and L1 passes on that session |
| 2 | Time window | fire only within arm day + 3 sessions | **no fixed window**: the name can fire on any session while its oversold episode is still live |
| 3 | Burst low | lowest Low from arm day to fire day | lowest Low over the **last 5 sessions up to the fire day, but not earlier than the arm day** |
| 4 | ARMED treatment | ARMED always shows as Developing | ARMED is Developing only if L1 passes today **and** there is no decisive new low in the last 3 sessions; otherwise Monitored |
| 5 | Grading | conviction from stretch tier and QQQ regime; Low conviction capped at Developing | **Qualified** = fire with K or D off the floor; **Developing** = fire while K and D are both under 20 (a "floor hook"); conviction from QQQ regime only |
| 6 | Conviction | A/B tier x QQQ weak (High / Moderate / Low) | **High** if QQQ weak, **Moderate** otherwise (including unknown); no Low |

## What does NOT change (do not touch)
- L1 R1 entirely: weekly D < 50, ATR% >= 3.0, close >= 6.0% below EMA21, daily K < 50, NOT_EVALUABLE rule, capitulation tag, stretch tier A/B (still computed and logged).
- Arm day definition: L1 passes and did not pass on any of the previous `sb_l2_quiet_sessions` (5) completed sessions. L1-as-of-a-past-session with no look-ahead.
- Confirm close = Close[f]. Target = confirm close x 1.05. COMPLETED, INVALIDATED (strictly below burst low) and LAPSED (more than 5 sessions after the fire day) rules, including the tie rules. **Only the value of the burst low changes (item 3).**
- Row life of 5 sessions; one fire per episode; a COMPLETED, INVALIDATED or LAPSED name does not fire again until a new arm day exists (see "Open items").
- QQQ regime value and its timing (as of today while ARMED, as of the fire day once fired; null graded as not weak).
- UI structure: accordions per watchlist after MC, regime header, status buckets, pins under `short_bursts`, the Oversold bracket text (`deep` / `shallow`, `, capitulation`) which still reads `arm_tier` and `capitulation_in_window`, colours, no third line, no badges.
- The ROC/capitulation file and its columns, the one-line run summary, and the events file (columns updated below).
- Weekly-completion rule, completed bars only, never evaluate a partial bar.

## L2 — revised rules

All indicators are Stochastic (14,3,3) (K = smoothed %K as in L1, D = 3-period average of K) and Wilder ATR14, on completed daily sessions, using the same adjusted data as L1. Never use a partial bar.

### New definitions
- `prior_low20[j]` = the lowest Low over the 20 completed sessions **before** `j` (session `j` itself excluded).
- **Decisive new low on session `j`:** `(prior_low20[j] - Low[j]) / ATR14[j] > sb_decisive_low_atr` (0.25), strictly greater. A low that undercuts the prior 20-session low by 0.25 ATR or less is a marginal low (basing) and does not count.
- **`fresh_low[t]`** = a decisive new low occurred on any of sessions `t-2, t-1, t` (three sessions, including today; `sb_exh_lookback_sessions = 3`).
- **`k_rise[t]`** = `K[t] - K[t-1] >= sb_k_rise_min_pts` (1.0, inclusive).
- **`floor_hook[f]`** = `K[f] < sb_floor_level` and `D[f] < sb_floor_level` (20, strictly below) **on the fire day**. Fixed at the fire day; it does not change afterwards.
- **L1 as of a past session** and **arm day `s`**: as before (no look-ahead). Look back at most `sb_l2_lookback_sessions` (60) completed sessions to find the arm day; if an unbroken run of L1 passes reaches the start of that lookback, treat the earliest session in the lookback as the arm day.

### Live episode
- An **unfired episode** starting on arm day `s` stays live while the number of **consecutive** completed sessions without an L1 pass (counting back from today) is **less than `sb_l2_quiet_sessions` (5)**. It ends, without a fire, on the 5th consecutive non-passing session. This is the same 5-session counter that allows a new arm day, so an episode and a re-arm can never overlap. A gap of 1 to 4 non-passing sessions does not end the episode.
- A **fired episode** stays live until `sb_row_valid_sessions + sb_terminal_display_sessions` (5 + 3 = 8) sessions after the fire day, so its terminal state (COMPLETED, INVALIDATED, LAPSED) is still shown for a few sessions, as before.

### Fire day `f`
The first session `j` on or after the arm day, inside the live episode, where **all** hold: L1 PASSES on `j` (as of `j`), `k_rise[j]` is true, and `fresh_low[j]` is false. The fire can be the arm day itself. Only the first fire in an episode counts.

### Burst low
`burst_low` = the lowest Low from `max(s, f - 4)` through `f`, both included (the last 5 sessions up to the fire day, never reaching back before the arm day). When `f - s <= 4` this equals the old definition (arm day to fire day).

### L2 state (exactly one per ticker per run, first match wins)
```
NOT_EVALUABLE  L1 is NOT_EVALUABLE (fewer than 30 completed weekly bars)
no live episode:
    EXPIRED    L1 PASSES today (an older episode is over and no new arm day exists yet)
    NONE       otherwise
live episode, no fire yet:
    ARMED      fields: arm_age = t - s, fresh_low_today, l1_pass_today
live episode, fired on f (f <= t):
    COMPLETED    some session k in (f, t] has High[k] >= target
    INVALIDATED  some session k in (f, t] has Close[k] < burst_low (strictly below)
                 # same session: COMPLETED wins; different sessions: the earlier one wins
    LAPSED       t - f > sb_row_valid_sessions (5), and neither of the above happened
    CONFIRMED    otherwise     sessions_since_fire = t - f   (0 = fired today)
```
Removed: the old `days_left` field and the old "EXPIRED because the 3-session window ended" case. An unfired episode that ends (5 consecutive non-passing sessions) simply becomes NONE.

## Combine — revised

### Conviction (replaces the tier x QQQ matrix)
`conviction` = **High** if `qqq_weak` is true, **Moderate** otherwise (not weak, or null/unknown). Regime timing is unchanged: as of today for ARMED names, as of the fire day for fired names. The stretch tier and capitulation are **no longer used in conviction**; both are still computed in L1, logged, and shown in the Oversold bracket text. There is no Low conviction and no "Low capped at Developing" rule anymore.

### Status (replaces the old table)
| Status | Condition |
|---|---|
| **Qualified** | `l2_state` = CONFIRMED and `floor_hook` is false |
| **Developing** | `l2_state` = CONFIRMED and `floor_hook` is true; **or** `l2_state` = ARMED with L1 passing today and `fresh_low[t]` false |
| **Monitored** | everything else: NOT_EVALUABLE, NONE, EXPIRED, INVALIDATED, COMPLETED, LAPSED, ARMED with `fresh_low[t]` true, ARMED with L1 not passing today |

Written for every ticker on every run, pinned ones included. Conviction (High / Moderate) is shown on Qualified and Developing rows.

## Row lifecycle
Unchanged except for the burst low definition above. Reference levels (target, burst low, sessions left) are logged, not shown.

## UI — only these changes

**Oversold glyph (changed):** ✓ if L1 PASSES today **or** the live episode has already fired (so a Qualified name does not show ✕ the day after the bounce takes it above the 6% line); otherwise ✕. An ARMED name whose L1 does not pass today therefore shows ✕ (previously any live episode gave ✓).

**Turn glyph and bracket (changed rows only):**
- CONFIRMED: unchanged (`K up today, {n}d left`, `K up {n}d ago, {n}d left`, `last day`).
- ARMED, Developing: glyph ↗ with `waiting, armed today` when `arm_age` = 0, else `waiting, armed {n}d ago`.
- ARMED, Monitored because of a decisive new low in the last 3 sessions: glyph – with `still falling`, Oversold ✓ (L1 passes today). Example: `Oversold ✓ Turn – (still falling)`.
- ARMED, Monitored because L1 does not pass today: shown like NONE: `Oversold ✕ Turn –`.
- EXPIRED: glyph ✕ with `signal over` (replaces `window ended`). INVALIDATED `broke burst low`, COMPLETED `target reached`, LAPSED `signal aged out`: unchanged.

**Grade:** `Conviction: High` or `Conviction: Moderate` only (no `Low`). Qualified and Developing rows only; Monitored rows unchanged (no Oversold bracket, no grade).

**Order:** Qualified: conviction High before Moderate, then most recent fire first (smaller `sessions_since_fire`), then ticker A to Z. Developing: conviction High, Moderate; within that, CONFIRMED (floor hook) before ARMED; ARMED with smaller `arm_age` first (most recently armed); then ticker A to Z. Monitored: ticker A to Z.

Everything else on screen is unchanged. Still not on screen: tier letter, QQQ regime (header only), K or D values, the rise size, burst low and target prices, a third line, badges.

Examples (placeholder names):
```
Qualified
  AAA  Company A
  Oversold ✓ (deep, capitulation) Turn ✓ (K up today, 5d left) | Conviction: High
  BBB  Company B
  Oversold ✓ (shallow) Turn ✓ (K up 2d ago, 3d left) | Conviction: Moderate
Developing
  CCC  Company C
  Oversold ✓ (shallow) Turn ✓ (K up today, 5d left) | Conviction: Moderate      <- floor hook
  DDD  Company D
  Oversold ✓ (deep) Turn ↗ (waiting, armed 4d ago) | Conviction: Moderate
Monitored
  Oversold ✓ Turn – (still falling)
  Oversold ✕ Turn –
  Oversold ✓ Turn ✕ (signal over)
```

## Config (one `sb_` block; L1 values untouched)
```
sb_l2_quiet_sessions = 5               (unchanged)
sb_target_pct = 5.0                    (unchanged)
sb_row_valid_sessions = 5              (unchanged)
sb_qqq_below_ema21_min_pct = 2.0       (unchanged)

sb_k_rise_min_pts = 1.0                (new)
sb_decisive_low_atr = 0.25             (new)
sb_prior_low_sessions = 20             (new)
sb_exh_lookback_sessions = 3           (new)
sb_floor_level = 20                    (new)
sb_burst_low_lookback_sessions = 5     (new)
sb_terminal_display_sessions = 3       (new)
sb_l2_lookback_sessions = 60           (new)

sb_l2_window_sessions                  REMOVE (no longer used anywhere)
```

## Logging changes
- **Results file, per ticker per run:** `l2_state, arm_date, fire_date, sessions_arm_to_fire, sessions_since_fire, arm_age, burst_low, confirm_close, target_price, arm_tier, capitulation_in_window` (arm day through fire day, or through today if not fired), `k_rise_pts_at_fire, floor_hook, fresh_low_today, l1_pass_today, qqq_weak, qqq_below_ema21_pct, conviction, status`. **Remove** `window_day_of_fire` and `days_left`.
- **Events file** (same plain file, one row per episode, updated in place): replace `window_day_of_fire` with `sessions_arm_to_fire`, add `floor_hook` and `k_rise_pts_at_fire`, keep the rest; "date the episode ended" now includes the episode ending unfired (5 consecutive non-passing sessions). Tell Satwik if you must change the file layout.
- **ROC/capitulation file:** keep as is; the `final status` column now follows the new status mapping.
- **Run summary line:** counts of Qualified, Developing, Monitored and NOT_EVALUABLE, as before.

## Unit-test fixtures (implementation checks only; report pass/fail, never adjust a fixture to make it pass)
Price fixtures are small synthetic daily OHLC series; feed K, D, ATR and lows directly if the code allows testing the layer on indicator values. `s` = arm day, `f` = fire day, `t` = evaluation session.

### L2 logic
| # | Check | Setup | Expected |
|---|---|---|---|
| 1 | K rise boundary | K[t-1] = 10.00; K[t] = 10.99 vs 11.00 (L1 passes, no fresh low) | 10.99: no fire; 11.00: fire |
| 2 | Decisive-low boundary | prior_low20 = 100, ATR = 4; Low = 99.00 (0.25 ATR) vs 98.99 | 99.00 is not decisive; 98.99 is decisive |
| 3 | Prior low excludes the current bar | session whose Low is the new minimum | `prior_low20` uses the 20 sessions before it only |
| 4 | Lookback is 3 sessions | decisive low on `t-3`; separately on `t-2` | on `t-3`: `fresh_low[t]` false; on `t-2`: true |
| 5 | Fire blocked by a fresh decisive low | K rises >= 1 on `t`, decisive low on `t-1` | no fire on `t`; fire possible on `t+2` if no new decisive low and K rises that day |
| 6 | Fire on the arm day | L1 passes on `s`, K up >= 1, no fresh low | CONFIRMED on `s`, `sessions_arm_to_fire` = 0 |
| 7 | Late fire, no fixed window | L1 passes on 15 consecutive sessions; no fire until `s+12` | ARMED on s..s+11, CONFIRMED on s+12 |
| 8 | L1 must pass on the fire day | K up >= 1, no fresh low, L1 fails on `t` (episode live) | no fire on `t` |
| 9 | Gap of 4 non-passing sessions | L1 passes s, fails s+1..s+4, passes s+5; K up >= 1, no fresh low on s+5 | episode still live; fire on s+5 |
| 10 | Gap of 5 non-passing sessions | L1 passes s, fails s+1..s+5, passes s+6 | the first episode ended on s+5 (state NONE); s+6 is a **new arm day** |
| 11 | Quiet rule for arming | L1 passes s, fails s+1..s+4, passes s+5 | s+5 is not a new arm day (unchanged rule) |
| 12 | One fire per episode | fire on `f`, then INVALIDATED; K rises >= 1 again later in the same L1 run | no second fire; state stays INVALIDATED until the display horizon, then EXPIRED if L1 still passes |
| 13 | Floor hook flag | fire day K = D = 19.99 vs K = 20.00 vs K = 15, D = 20.50 | true; false; false |
| 14 | Floor hook is frozen | fire with floor hook true; K = 25 the next day | status stays Developing |
| 15 | Burst low, short span | `f = s + 2`, lows s..f 10, 9, 9.5 | burst low 9 (arm day included) |
| 16 | Burst low, late fire | `f = s + 10`; lows of f-4..f are 12, 11.5, 11.8, 12.1, 12.4; an older low of 9 sits before f-4 | burst low 11.5 |
| 17 | Burst low never reaches before the arm day | `f = s + 1` | span is s..f only |
| 18 | Target boundary | confirm close 100; High on f+2 = 105.00 vs 104.99 | COMPLETED vs not |
| 19 | Invalidation boundary | burst low 9.00; close 9.00 vs 8.99 on f+1 | not INVALIDATED vs INVALIDATED |
| 20 | Tie and ordering | same-session target and invalidation; invalidation first, target later | COMPLETED; INVALIDATED stays INVALIDATED |
| 21 | Lapse | no target, no invalidation | CONFIRMED when `t - f` = 5; LAPSED when `t - f` = 6 |
| 22 | Terminal display horizon | fired episode, `t - f` = 8 vs 9, L1 still passing | terminal state shown at 8; EXPIRED at 9 |
| 23 | Tier and capitulation come from L1 | arm tier B, capitulation true on s+1 | `arm_tier` B, `capitulation_in_window` true; L2 recomputes neither |
| 24 | No look-ahead | L1 as of an earlier session uses only data and the completed week available then | arm day and fire day do not move back |
| 25 | Partial daily bar | latest bar in progress | ignored |
| 26 | Friday-holiday week | week ending Thursday | completes on Thursday, as L1 |
| 27 | Not evaluable | fewer than 30 completed weekly bars | NOT_EVALUABLE, other L2 fields null |
| 28 | Lookback cap | unbroken L1 pass run of 80 sessions | arm day treated as the earliest session in the 60-session lookback; no error |

### Combine
| # | Check | Inputs | Expected |
|---|---|---|---|
| 29 | Conviction | `qqq_weak` true / false / null | High / Moderate / Moderate |
| 30 | Tier does not affect conviction | tier A and B, same regime | same conviction |
| 31 | Status mapping | CONFIRMED with floor_hook false / true; ARMED (L1 passes today, no fresh low); ARMED with fresh low; ARMED with L1 not passing today; each of NONE, EXPIRED, INVALIDATED, COMPLETED, LAPSED, NOT_EVALUABLE | Qualified; Developing; Developing; Monitored; Monitored; Monitored x6 |
| 32 | Regime timing | ARMED on a weak day, QQQ turns not weak next day | conviction follows today's regime while ARMED |
| 33 | Regime frozen at fire | fires on a weak day, QQQ turns not weak next day | CONFIRMED conviction stays High |

### UI row text (feed field values directly)
| # | Check | Inputs | Expected |
|---|---|---|---|
| 34 | Qualified, fired today | CONFIRMED, floor_hook false, tier A, capitulation, High, `sessions_since_fire` 0 | `Oversold ✓ (deep, capitulation) Turn ✓ (K up today, 5d left) \| Conviction: High` |
| 35 | Developing, floor hook | CONFIRMED, floor_hook true, tier B, Moderate, 2 sessions since fire | `Oversold ✓ (shallow) Turn ✓ (K up 2d ago, 3d left) \| Conviction: Moderate` |
| 36 | Last day on board | `sessions_since_fire` 5 | `K up 5d ago, last day` |
| 37 | ARMED, Developing | arm_age 0; arm_age 4; tier A, Moderate | `Oversold ✓ (deep) Turn ↗ (waiting, armed today) \| Conviction: Moderate`; `... (waiting, armed 4d ago) ...` |
| 38 | ARMED with fresh decisive low | L1 passes today | Monitored: `Oversold ✓ Turn – (still falling)`; no Oversold bracket, no grade |
| 39 | ARMED, L1 fails today | not fired | Monitored: `Oversold ✕ Turn –` |
| 40 | Oversold after the bounce | CONFIRMED, L1 fails today | `Oversold ✓` (episode has fired) |
| 41 | Monitored detail words | EXPIRED, INVALIDATED, COMPLETED, LAPSED | `Turn ✕ (signal over)`, `(broke burst low)`, `(target reached)`, `(signal aged out)` |
| 42 | No old copy | render one row of each status | none of `Low` (as a conviction), `window ended`, `Score`, `/5`, `Tier`, `QQQ`, `Target`, `Burst low`; no third line |
| 43 | Sorting | 3 Qualified and 4 Developing rows with mixed conviction, fire age, arm age | order as in the UI section |
| 44 | Nothing else touched | run the nightly job | no MC change; L1 outputs identical to before for every ticker; no queue reset; `full_reset.py` not run |

## Expected results on the CSVs (sanity check, not a fixture)
Reference run of these exact rules in Python on 19 daily CSVs (AFRM, ANET, ASO, AVGO, BJ, CHWY, COIN, COST, CRDO, DRI, INTU, LOGI, MU, NFLX, QQQ, SNPS, AAP, ALB, AGCO; data from 2024; most end between Nov 11 and Dec 9, 2026). The build should land close to these; a large gap suggests a bug, a small one can come from indicator implementation details. Do not adjust the code to force a match; report the difference.
- 136 episodes (arm days); 57 fired (42%); 74 ended without a fire.
- Fires come late: median 5 sessions after the arm day, only about a quarter within 3 sessions, 5% on the arm day. (This is why the 3-session window is gone.)
- First fires: 56 resolved. Share reaching +5% within 10 sessions: about 79% overall; about 88% for non-floor-hook fires (17) and about 74% for floor-hook fires (39).
- Lifecycle over the 57 fires: about 31 COMPLETED, 18 INVALIDATED, 8 LAPSED; median distance from confirm close down to the burst low about 5%.
- State on the last bar of each CSV: AAP, AGCO: ARMED, fresh decisive low, L1 not passing (Monitored). ALB: ARMED, no fresh low, L1 not passing (Monitored). SNPS (Dec 7): ARMED, no fresh low, L1 passing (Developing). INTU: fired Dec 4, floor hook, INVALIDATED (Monitored). The rest: no live episode.
- Dates when the rules fire for AAP, AGCO and ALB in 2026: AAP Sep 4 (floor hook, lapsed); ALB Jul 2 and Sep 21 (floor hooks, both invalidated). The AAP October, AGCO August and ALB October turns do **not** fire (see limits).

## Evidence and honest limits
All in-sample, from one bull-heavy period (2024 on), after several ideas were tried. Thresholds were set on the 16 original CSVs; AAP, ALB and AGCO were added afterwards as a spot check. The outcome measured is "the high reaches +5% above the signal-day close within the next 10 sessions".
- **No decisive new low in the last 3 sessions** (inside L1, daily K rising): about 85% hit vs about 66% when a decisive low was present; it held when each ticker was left out in turn, in 2025 and 2026 (2024 was easy for every variant), in both halves of the sample, and in both QQQ regimes. Counting any new low at all (margin 0) was a little cleaner (about 85%) but blocked a third more signals including near-flat basing lows; 0.25 ATR was chosen as the margin; 0.5 ATR and above gave up quality.
- **K or D off the floor** (not both under 20): about 86% vs 69%. Together with the low test about 91%. With only the low test, a floor hook (K and D both under 20) still showed about 79%, which is why a floor hook is graded Developing rather than dropped.
- **K rise size:** a rise under 1 point was no better than baseline (about 65%) and was about a fifth of K-rising days, so the minimum is 1 point. Bigger single-day thresholds (5, 10 points) did not raise the hit rate, only reduced new-low breaks, and removed most signals and every reference burst. **Parked** (see below).
- **QQQ weak** stayed additive on top of the exhaustion tests. **Stretch tier** added nothing once the low test was applied (tier B did as well as tier A), so it left conviction.
- **Tested and not adopted:** K crossing above D from under 20 as the trigger (no better than K rising), candle shape (close location, lower wick, green candle), a wide-range reversal candle (worse), weekly stoch pinned, failed-rally vs washout, time at the floor, and a deeper stretch floor (15% would have missed all three reference bursts and the signal count collapses; with the low test on, depth adds nothing). The 6% floor stays. A lower floor (about 4%) looked like it adds signals at similar quality but is **not** adopted here.
- **Limit that matters most:** with these rules, **none of the three reference bursts the design was checked against fires on its signal days**: AAP early October (a decisive low about 0.6 ATR two sessions before the hook), AGCO mid-August, ALB October 21-22. Each was a hook off the floor right after a low that was slightly too decisive. The rules accept those misses to cut the falling-knife signals (a decisive low just before the turn is where most failures sit). Separately, AGCO's late-October burst was never flagged because price was only 2.5-4.9% below EMA21 (under the 6% floor).
- Fewer, later signals: only about 42% of episodes fire. The daily screen is a watchlist; entry timing is done manually on 4h and 1h charts.

## Open items, handled later with live data (do not build)
- **Rise size:** a meaningful K rise (for example 3 points over 2 sessions, or a "strong turn" marker of 5+ points) is parked. Do not add it.
- **Re-fire after a failed or aged-out signal in the same oversold run.** Currently one fire per episode. A test of allowing a re-fire found similar hit rates (about 73% on 15 cases) but ALB re-fired and failed repeatedly in July. Needs live cases first.
- A lower stretch floor (about 4%) and what to do about the AGCO October type of case.
- Whether the Developing (floor hook) grade should stay on the board for the full 5 sessions.
- Whether the Oversold bracket (`deep` / `shallow`) is still worth showing now that the tier no longer affects conviction.
- Crypto: regime null, R1 gate had no edge; unchanged. QQQ CSV used in testing ended 2026-11-12; production reads live QQQ data.

## Definition of done
1. The L2 trigger, episode rules, burst low, conviction and status mapping match this note; L1 R1 and MC are untouched.
2. The listed row-text, ordering, logging and config changes are made and nothing else on the dashboard changed; `sb_l2_window_sessions` and the old `days_left` / `window_day_of_fire` fields are gone.
3. All fixtures pass. Report any that do not, with the reason; do not adjust a fixture to make it pass.
4. The expected-results check is run and any gap from it is reported.
5. The nightly job runs end to end on a small fixture dataset with no errors, and on the next live run the results file, events file and `final status` column are written.
