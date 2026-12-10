# Short Bursts — L1 Change Note R1 (2026-12-09)

Revises `Short_Bursts_L1_Spec.md` (V1). Where the two differ, this note wins. Everything in V1 not mentioned here stays as it is (data and timing, completed bars only, weekly-completion rule, naming `short_bursts` / `sb_`, files, NOT_EVALUABLE, not touching MC).

## Why
Tested on 16 daily CSVs (AFRM, ANET, ASO, AVGO, BJ, CHWY, COIN, COST, CRDO, DRI, INTU, LOGI, MU, NFLX, QQQ, SNPS; data through Dec 7, 2026; about 9,300 ticker-days). Outcome: the high reaches +5% above the signal-day close within the next 10 sessions.

- V1 as built hit 53% (82 episodes) and had no measurable edge over a random day of the same volatility. The hit rate is driven mostly by volatility: 18% for the calmest names, 75% and up for the most volatile.
- It missed the mid-stochastic flushes (SNPS and CHWY on Nov 20 had weekly D of 56 and 55) that bounced hard.
- It fired on names with no room to snap back (CHWY Dec 7: 0.9% below EMA21).

## Changes

| # | Rule | V1 | R1 |
|---|------|----|----|
| 1 | Weekly gate | weekly D < 30 | **weekly D < 50** (last completed week) |
| 2 | Volatility floor | none (logged only) | **ATR% >= 3.0** (hard gate) |
| 3 | Snap-back room | none | **close at least 6.0% below EMA21** (hard gate) |
| 4 | Daily gate | K < 50 AND (K <= 30 OR K > prior K) | **K < 50** (turn condition removed from L1; turn confirmation moves to L3) |
| 5 | ROC <= -15% | warning, not a veto | **capitulation tag** (positive, still not a veto) |
| 6 | Stretch tier | none | **logged tier A / B** (non-gating) |

**L1 result:** PASS if rules 1-4 all hold; FAIL otherwise; NOT_EVALUABLE unchanged (fewer than 30 completed weekly bars).

### Definitions (use MC master spec section 3 indicator conventions, completed bars only)
- `below_ema21_pct = 100 * (EMA21 - close) / EMA21` on the last completed session. Positive means below the EMA. EMA via ewm span=21, adjust=False. V1 already logs percent distance from EMA21: reuse it but confirm the sign so that "below" is positive here.
- `ATR% = 100 * Wilder ATR14 / close` (already logged in V1; now gating).
- Daily K and weekly D: Stochastic (14,3,3) as in V1.
- `capitulation = ROC5 <= -15%` where ROC5 = close / close 5 completed sessions ago - 1 (same calculation as V1's warning).
- `stretch_tier = "A"` if `below_ema21_pct >= 8.0` OR `capitulation`; else `"B"`. Only meaningful for PASS rows; log it, do not gate on it.

### Config block (all `sb_` prefixed, one place, per MC's `gates.py` convention)
- `sb_weekly_d_max = 50`
- `sb_atr_pct_min = 3.0`
- `sb_below_ema21_min_pct = 6.0`
- `sb_tier_a_below_ema21_pct = 8.0`
- `sb_daily_k_max = 50`
- `sb_roc_capitulation_pct = -15`
- Remove V1's daily-turn clause and any config it used (including the K <= 30 oversold threshold); nothing replaces it in L1. Keep logging daily K and previous daily K so L3 can derive the turn.

### Logged fields (additions to V1's list)
- `below_ema21_pct`, `capitulation`, `stretch_tier`.
- `fail_reasons`: list of which gates failed (weekly, atr, stretch, daily), so the dashboard or a log can show why a name did not pass.
- ROC file: keep its path and columns. Add `capitulation` and `stretch_tier`. If anything reads `roc_warning`, keep that column too (same value as `capitulation`) and tell me; do not remove a field the dashboard reads without asking.

## What the evidence says (so we do not over-trust it)
All figures are in-sample, from one bull-heavy period, after roughly a dozen ideas were tried. Treat thresholds as reasonable, not optimal.

- New gate (K < 50 variant): 86 episodes (first flagged day with none in the prior 10 sessions), **64% hit**. Tier A (>= 8% below EMA21): 79.5% on 39 episodes. Tier B (6-8% below): 51% on 47 episodes, so it is the weaker group, close to a coin flip on episodes.
- Day level (734 flagged days): 74% hit vs 70% for any day of the same volatility. **The gate's edge over plain volatility is modest, about +4 points.** Most of the lift over V1 comes from the ATR% floor. The stretch requirement adds a few points and sorts tier A from tier B.
- Capitulation (ROC5 <= -15%) inside the new gate: 10 episodes, 7 hit; at day level 87 days, 87% vs 72% for the rest. Strong but a small sample, so it is a tag, not a gate.
- Daily turn clause: removing it changes nothing measurable (hit 64% vs 67%, lift +3.7 vs +3.8 points) and it blocks names like SNPS (daily K 31.9 and falling on Dec 7). It does not change whether a name reaches +5%, but it does change entry quality: turning days reached +5% in a median 2 sessions with a -1.6% drawdown first and broke the 20-day low 47% of the time, vs 3 sessions, -2.7% and 75% when K was not turning. So the turn is a confirmation (timing and risk) signal, and it belongs in L3, not in the L1 watchlist gate.
- Weekly D < 30 vs < 50: with the stretch and ATR gates on, hit rates were 74% (< 30), 74% (< 40), 77% (< 50). Stretch and volatility do the filtering, not the weekly level.
- Weakest names: CHWY (45% on 11 episodes), SNPS (56% on 9), COIN (60% on 10). Deep stretch alone is not a guarantee.
- By year: 64% (2024, 11 episodes), 52% (2025, 29), 73% (2026, 44).

## Expected results on the Dec 7 data (sanity check, if the CSVs are available)
PASS: COIN (tier A), INTU (tier B), SNPS (tier B). CRDO also passes on its last data (Nov 12, tier B). FAIL: CHWY (0.9% below EMA21), MU (daily K 74), NFLX, AFRM. Data for other names ends Nov 12-27, so their status is stale.

## Unit-test fixtures (replace or add; report pass/fail, never adjust a fixture to pass)
- Weekly D at 49.99 (pass) and 50.00 (fail); update the old 30-boundary fixtures to the new boundary and list which changed.
- ATR% at 2.99 (fail) and 3.00 (pass).
- below_ema21_pct at 5.99 (fail), 6.00 (pass); tier boundary at 7.99 (B) and 8.00 (A).
- Daily K at 49.99 (pass) and 50.00 (fail), with K falling and with K rising (both pass below 50; K between 30 and 50 falling must now pass).
- Capitulation at exactly -15%: tag true, result unchanged; capitulation forces tier A.
- All V1 fixtures not listed above (Friday-holiday week, fewer than 30 weekly bars, partial bar ignored) must still pass.

## Out of scope
L2, L3, combine, exit, UI, pinning, badges. Tier A / B and capitulation are logged for L2 and combine to use later. Do not touch MC.
