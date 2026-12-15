# Short Bursts — L1 Change Note R2 (2026-12-14)

Revises the L1 gate as built under `Short_Bursts_L1_ChangeNote_R1_2026-12-09.md` (R1). Where the two differ, **this note wins**. Everything in R1 not mentioned here stays exactly as built: the four level gates and their values, the capitulation tag, the stretch tier, NOT_EVALUABLE, completed bars only, the weekly-completion rule, naming `short_bursts` / `sb_`, files, not touching MC. If anything is ambiguous or conflicts with the code, ask Satwik instead of guessing.

## Why (short)
The first live Short Bursts rows showed L1 passing names whose stochastic was not turning in any timeframe: daily K in the 20s and 30s still falling, weekly K falling or pinned. The row said "Oversold" because of the price stretch below EMA21, not because the oscillator was washed out and turning. R1 had moved the turn out of L1 and into L2, and L2 then keeps a turn on the board for days after it happened, even when K has fallen again since.

Decision (Satwik, 2026-12-14): Short Bursts flags a name only while its stochastic is turning **today** in both the daily and the weekly timeframe, and every night is evaluated afresh from the completed bars, with nothing carried over from earlier nights. L1 now carries that requirement. L2 and combine follow in the next part.

## Scope
- **Change:** one new L1 rule (the stochastic turn), its config, its logged fields and its fail reason.
- **Do not change (hard rule):** weekly D < 50, ATR% >= 3.0, close >= 6.0% below EMA21, daily K < 50, capitulation, stretch tier, NOT_EVALUABLE; **L2, combine, row lifecycle and UI (no code change in any of them)**; Momentum Continuation logic, config, statuses, results and logs; the shared Tiingo fetch; the QQQ regime; the nightly job. Do not run `full_reset.py`. No queue reset is needed.

## What changes (summary)
| # | Item | R1 | R2 |
|---|------|----|----|
| 1 | Stochastic turn | none (L1 tested levels only; daily K < 50) | **required**: a turn on today's completed bars in **both** the daily and the weekly timeframe (in each, K rising or K's decline clearly slowing) |
| 2 | Evaluation | computed as of the session | same, now stated as a rule: every L1 value comes from the completed bars available at the evaluation session; nothing from an earlier night is read |
| 3 | Logged fields and `fail_reasons` | R1 set | adds the turn fields and the fail reason `turn` |

## L1 — rules after R2
All indicators are Stochastic (14,3,3) (K = smoothed %K, as in L1), completed bars only. **PASS** if all five hold; **FAIL** otherwise; **NOT_EVALUABLE** unchanged (fewer than 30 completed weekly bars).
1. Weekly D < 50 on the last completed week (R1, unchanged).
2. ATR% >= 3.0 (R1, unchanged).
3. Close at least 6.0% below EMA21 (R1, unchanged).
4. Daily K < 50 on the last completed session (R1, unchanged).
5. **`turn_ok` (new)**, defined below.

## The turn (new rule 5)

### Daily turn, on the last completed session `t`
- `dk_now = K[t] - K[t-1]` and `dk_prev = K[t-1] - K[t-2]`.
- **Rise:** `dk_now >= sb_l1_turn_rise_min_pts` (2.0, inclusive).
- **Deceleration:** `dk_prev <= -sb_l1_turn_decel_min_prior_pts` (K fell by at least 1.0 the session before) **and** `dk_now >= dk_prev * (1 - sb_l1_turn_decel_ratio)` (0.5, inclusive). In words: K was falling, and today's change is at least 50% smaller than that decline. K flat or rising also satisfies it.
- `daily_turn_type` = `rise` if the rise holds (it takes precedence), else `decel` if the deceleration holds, else `none`.

### Weekly turn, on the last completed week
Exactly the same formulas on the weekly K of the last three **completed** weeks: `W1` (the last completed week), `W2`, `W3`: `weekly_dk_now = K[W1] - K[W2]`, `weekly_dk_prev = K[W2] - K[W3]`. Result `weekly_turn_type` = `rise`, `decel` or `none`.

### Combining the two
- `daily_turn` = `daily_turn_type` is not `none`; `weekly_turn` likewise.
- `turn_ok` = `daily_turn` AND `weekly_turn` when `sb_l1_turn_timeframes = "both"` (the default); `daily_turn` OR `weekly_turn` when it is `"either"`. In logic terms the default is (daily rise OR daily deceleration) AND (weekly rise OR weekly deceleration).
- `turn_source` (logged, independent of the mode) = `both` if both timeframes turn, `daily`, `weekly`, or `none`.

### Rules that matter
- **Today only.** The daily test uses only the last completed session and the two before it. A rise two sessions ago does not count. If K rose yesterday and fell today, the daily turn is `none` today.
- **Completed weeks only.** The weekly test never uses the in-progress week. A week is complete once its last trading day has closed (a Thursday when Friday is a market holiday), the same rule L1 already uses. So the weekly values are identical for every evaluation inside one week and move when the week completes. That is the data, not retention.
- **No look-ahead.** When L1 is computed as of a past session (L2 does this), the weekly part uses only the weeks completed as of that session.
- **Missing values.** If any K needed for the turn is unavailable, the turn types are null and `turn_ok` is false.
- **No state.** Nothing about the turn (or any L1 value) is stored between nights and read back the next night.
- **Boundaries.** The comparisons are inclusive. Round the K changes to 6 decimals before comparing, so a boundary value is not missed by floating-point noise.

## Config (one `sb_` block; all other values untouched)
```
sb_l1_turn_timeframes = "both"         (new; "both" or "either")
sb_l1_turn_rise_min_pts = 2.0          (new)
sb_l1_turn_decel_ratio = 0.5           (new)
sb_l1_turn_decel_min_prior_pts = 1.0   (new)
```
The names are deliberately different from L2's `sb_k_rise_min_pts` (1.0), which is **not** touched.

## Logged fields
- Per ticker per run, next to the existing L1 fields (follow their naming): `daily_k_prev2` (K[t-2]; `daily_k` and `daily_k_prev` already exist), `daily_dk_now`, `daily_dk_prev`, `daily_turn_type`, `weekly_k_1`, `weekly_k_2`, `weekly_k_3`, `weekly_dk_now`, `weekly_dk_prev`, `weekly_turn_type`, `weekly_week_end_date` (the date of the last completed week used), `turn_ok`, `turn_source`. All null when NOT_EVALUABLE.
- `fail_reasons`: add `turn` when `turn_ok` is false (list order: weekly, atr, stretch, daily, turn).
- ROC / capitulation file: keep its path and columns; its L1-result column now reflects the R2 gate.
- Do not remove or rename any field the dashboard or the nightly job reads.

## Interim behaviour (read before building; do not fix here)
L2, combine, lifecycle and UI are not changed in this part. Two consequences are expected and accepted until the next part:
- L2 reads L1 as of past sessions (arm day, fire day, live episode), so it picks up the new rule on its own: arm days can only occur on sessions where both timeframes are turning, so there will be far fewer arm days and fewer fires. Do not edit L2.
- A name that is already CONFIRMED (fired within the last 5 sessions) does not re-check L1 today, so it can stay on the board after its turn has failed. That is the design problem the next part removes. Do not add a guard for it here.

## Direction for the next parts (information only, do not build)
- L2 and combine are redesigned so that status comes from today's completed bars only: no arm day, no fire day, no episode, no 5-session row life. A name leaves the board on the first night its conditions fail.
- The same principle is applied to Momentum Continuation afterwards.

## What the evidence says (so we do not over-trust it)
In-sample, one bull-heavy period, 18 daily CSVs of 2023 to Dec 2026 (AAP, AFRM, AGCO, ALB, ANET, ASO, AVGO, BJ, CHWY, COIN, COST, CRDO, DRI, INTU, LOGI, MU, NFLX, SNPS), R1 gate as the starting point. Outcome: the high reaches +5% above the signal-day close within the next 10 sessions. An episode is the first flagged day with none in the prior 10 sessions. "20-day low broken" = the low undercuts the 20-session low within the next 10 sessions.

| Gate | Flagged days | Hit | Episodes | Episode hit | 20-day low broken |
|---|---|---|---|---|---|
| R1 (no turn) | 1,162 | 68.8% | 126 | 63.1% | 66.7% |
| R2 `either` | 675 | 68.9% | 118 | 64.4% | 60.6% |
| R2 daily turn only | 506 | 68.3% | 108 | 63.9% | 57.3% |
| R2 weekly turn only | 291 | 71.5% | 93 | 70.7% | 64.7% |
| R2 `both` (shipped default) | 122 | 72.9% | 55 | 72.7% | 56.4% |

- Of the 1,162 R1 days: no turn in either timeframe 487 (42%), daily only 384, weekly only 169, both 122.
- In the `either` form, the days the rule removes hit at the same rate as the days it keeps (68.8% vs 68.9%) but broke the 20-day low far more often (74.9% vs 60.6%). So, like the daily K rise in L2, it is a **timing and risk filter, not a hit-rate filter**.
- `both` (the shipped default, Satwik's decision of 2026-12-14) is the only version that lifts the hit rate (about +4 points on days, about +9 on episodes), but it keeps only about 10% of the days and 44% of the episodes: roughly 55 episodes across 18 tickers over about three years. It trades volume for quality. `either` is one config value away.
- **Deceleration is relative, not a fixed number of points.** A first version ("the decline slows by at least 1 point") let steep declines through (for example, weekly K falling 21 points and then 19.5). Requiring the decline to at least halve fixed that. Ratio 0.25 / 0.5 / 0.75 gave 785 / 675 / 594 days at 68.0% / 68.9% / 68.7%.
- **Rise size:** 2, 3 and 5 points gave 675, 610 and 542 days at 68.9%, 69.3% and 69.0%, no measurable difference once deceleration is included. 2.0 is used (a 1-point rise was rejected earlier as noise).
- Not covered by these CSVs: how the rule behaves on the live cases that triggered it, and how L2 behaves under it.

## Unit-test fixtures (implementation checks only; report pass/fail, never adjust a fixture to make it pass)
Defaults: rise 2.0, ratio 0.5, prior 1.0, `both`. K values are fed directly if the code allows testing on indicator values.

### Turn logic, daily (K[t-2], K[t-1], K[t])
| # | Check | K values | Expected `daily_turn_type` |
|---|---|---|---|
| T1 | Rise boundary, just short | 30.00, 30.00, 31.99 | none |
| T2 | Rise boundary | 30.00, 30.00, 32.00 | rise |
| T3 | Rise after a decline | 30.00, 28.00, 31.00 | rise (deceleration also holds; rise takes precedence) |
| T4 | Second rising day | 30.00, 33.00, 36.00 | rise |
| T5 | Halving boundary | 40.00, 34.00, 31.00 | decel (-3.00 is exactly half of -6.00) |
| T6 | Halving, just short | 40.00, 34.00, 30.99 | none |
| T7 | Decline accelerating | 40.00, 38.00, 32.00 | none |
| T8 | Decline stopped | 40.00, 35.00, 35.00 | decel |
| T9 | Prior decline boundary | 31.00, 30.00, 30.00 | decel (prior -1.00 is inclusive) |
| T10 | Prior decline too small | 30.00, 29.01, 29.01 | none (prior -0.99) |
| T11 | Rose, then fell | 27.15, 33.45, 32.49 | none |
| T12 | Small fall, then a big one | 33.45, 32.49, 25.51 | none |
| T13 | Steep decline barely slowing | 51.50, 30.50, 11.00 | none (-21.0 then -19.5; needs -10.5 or better) |
| T14 | Halt after a steep drop | 30.50, 11.00, 11.50 | decel |

### Turn logic, weekly (K[W3], K[W2], K[W1])
| # | Check | K values | Expected `weekly_turn_type` |
|---|---|---|---|
| T15 | Rise boundary | 20.00, 20.00, 21.99 / 22.00 | none / rise |
| T16 | Halving boundary | 45.00, 30.00, 22.50 / 22.40 | decel / none |
| T17 | In-progress week ignored | evaluate mid-week; the in-progress week's partial K would give a rise | weekly fields come from the last completed week only; `weekly_week_end_date` = the previous completed week's last trading day |
| T18 | Same weekly values all week | evaluate Monday to Thursday of one week, then Friday after the close | Monday to Thursday identical; Friday's evaluation moves to the newly completed week |
| T19 | Holiday-shortened week | Friday is a market holiday | the week completes on Thursday's close and is `W1` on Thursday's evaluation |

### Gate
| # | Check | Setup (the other four gates pass unless stated) | Expected |
|---|---|---|---|
| G1 | Daily turn only | daily rise or decel; weekly none | FAIL, [turn]; `turn_source` = daily |
| G2 | Weekly turn only | weekly rise or decel; daily none | FAIL, [turn]; `turn_source` = weekly |
| G3 | Both | both timeframes turn | PASS, `turn_source` = both |
| G4 | Neither | daily K falling, weekly none | FAIL, `fail_reasons` = [turn] |
| G5 | Mode `either` | `sb_l1_turn_timeframes = "either"`: daily only / weekly only / both / neither | PASS / PASS / PASS / FAIL |
| G6 | Both timeframes turn, weekly D 50.00 | | FAIL, [weekly] (no `turn`) |
| G7 | Both timeframes turn, daily K 50.00 | | FAIL, [daily] |
| G8 | Neither timeframe turns and ATR% 2.99 | | FAIL, [atr, turn] |
| G9 | The daily turn was there on `t-1`, gone on `t` | both timeframes turn on `t-1`; on `t` daily K falls again, weekly unchanged | PASS on `t-1`, FAIL on `t`, [turn] |
| G10 | Fresh each night | the same ticker on session `t`: once from scratch with data to `t`, once after nightly runs on `t-1`, `t-2`, ... | identical L1 output |
| G11 | No look-ahead | L1 as of a past session `s` computed today vs computed on night `s` from data to `s` (including the weekly part) | identical |
| G12 | Not evaluable | fewer than 30 completed weekly bars | NOT_EVALUABLE, all turn fields null |
| G13 | Logging | one run | every new field present; `fail_reasons` carries `turn`; ROC file path and columns unchanged |

### Existing fixtures
- **R1 fixtures that isolate one gate** (weekly D 49.99 / 50.00, ATR% 2.99 / 3.00, below-EMA21 5.99 / 6.00, tier 7.99 / 8.00, daily K 49.99 / 50.00, capitulation at -15%) must now have a turn present in both timeframes in their setup (for example a daily rise and a weekly rise of 2.0 or more) so each still tests only its own gate. List which ones you changed.
- **Superseded:** the R1 fixture "daily K between 30 and 50 and falling must pass". Replace it with: daily K 45 and falling with no deceleration and no weekly turn, other gates passing, gives FAIL with `fail_reasons` = [turn].
- All other V1 and R1 fixtures (Friday-holiday week, fewer than 30 weekly bars, partial bar ignored) must still pass.
- **L2, combine and UI fixtures** (2026-12-09 and 2026-12-10 notes) run as they are. If an L2 fixture fails only because its setup builds L1 from prices without a turn, do not edit it; report which fixture and why.
- **Nothing else touched:** run the nightly job; no MC change; no L2, combine or UI code diff; `full_reset.py` not run.

## Expected results on the CSVs (sanity check, not a fixture)
Reference run of these exact rules in Python on the 18 CSVs above (data end dates differ per file, Nov 11 to Dec 9, 2026). The build should land close; a large gap suggests a bug, a small one can come from indicator or data-adjustment details. Do not adjust the code to force a match; report the difference.
- Whole history: R1 flags 1,162 days (126 episodes); R2 `both` (default) 122 days (55 episodes); R2 `either` 675 days (118 episodes).
- Last bar of each CSV: R1 PASS for COIN, CRDO, INTU and SNPS (as in the R1 note). R2 `both`: CRDO PASS (daily rise, weekly deceleration); COIN, INTU and SNPS FAIL on `turn` (COIN has a daily deceleration but no weekly turn). With `"either"`, COIN would also pass. Every other CSV already fails R1 on its last bar; unchanged.

## Definition of done
1. The turn rule, its config, logged fields and fail reason match this note; the four R1 level gates, L2, combine, lifecycle, UI and MC are untouched.
2. All fixtures pass. Report any that do not, with the reason; do not adjust a fixture to make it pass. List the R1 fixtures whose setup changed.
3. The expected-results check is run and any gap is reported.
4. The nightly job runs end to end with no errors, the results file carries the new fields on the next run, and `full_reset.py` was not run.
