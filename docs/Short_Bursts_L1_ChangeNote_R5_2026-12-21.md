# Short Bursts — Change Note: L1 R5 — First Up Day and EMA Bounce (2026-12-21)

**What this is:** two changes to L1 only. Everything not listed here stays exactly as built in R4. Where this note differs from the master spec or an earlier change note, **this note wins**.

## Why

1. **Names appear too late.** A daily K rise counts every night it continues, as long as K is under 50. Names keep showing up several sessions after the turn.
2. **The EMA path catches the wrong move.** It counts any EMA within 3% of the close, above or below. A price rising back up into an EMA passes. The setup we want is a price that **falls to an EMA from above and bounces off it**.

## Rule 1 — Daily rise counts on the first up day only

**Daily** rise is true only when both hold:
- `K[t] > K[t-1]` (today is up), and
- `K[t-1] <= K[t-2]` (the day before was not up).

Keep the existing 6-decimal rounding.

Unchanged: the daily deceleration path, the daily K < 50 gate, and the **whole weekly turn** (rise and deceleration). The turn function is shared by daily and weekly, so make sure this limit applies to daily only.

| # | Timeframe | K at t-2, t-1, t | Expected |
|---|---|---|---|
| F1 | daily | 20, 18, 19 | rise = true |
| F2 | daily | 18, 19, 22 | rise = false, turn type = none |
| F3 | daily | 20, 20, 21 | rise = true (flat day before) |
| F4 | daily | 10, 14, 13.9 | turn type = none |
| F5 | daily | 40, 34, 33.5 | turn type = decel (unchanged) |
| F6 | weekly | 20, 25, 30 | rise = true (unchanged) |

## Rule 2 — An EMA counts only as support for a bounce

Applies to each of the four EMAs (daily EMA50, daily EMA200, weekly EMA50, weekly EMA200). It **replaces** the current test (close within ±3% of the EMA).

**Pullback low** = the lowest Low of the last 5 completed sessions, including today. If two sessions tie, use the more recent.

An EMA counts only when all three hold:
1. **Came from above:** at least one close above the EMA in the 10 sessions before the pullback-low session.
2. **Reached it:** the pullback low is within 3% of the EMA, above or below (inclusive).
3. **Still close, and holding:** today's close is at or above the EMA and no more than 3% above it (inclusive).

Today is the night being evaluated, whether the daily turn came from the first up day or from deceleration.

**Which EMA value:** for daily EMAs, use each session's own EMA value. For weekly EMAs, use tonight's value (last completed week) for all three tests.

`ema_proximity_emas` now lists only the EMAs that pass all three, and `ema_proximity_pass` is true when the list is not empty. Both users of the list follow automatically:
- **L1 Path B:** an EMA overhead can no longer get a name listed.
- **EMA Confluence badge and promotion:** still needs at least one daily **and** one weekly EMA from the list.

If there is not enough history to compute an EMA or run its tests, that EMA does not count.

### Config
```
sb_l1_ema_proximity_pct = 3.0          (existing; used in tests 2 and 3)
sb_l1_ema_touch_sessions = 5           (new)
sb_l1_ema_from_above_sessions = 10     (new)
```

### Fixtures (EMA flat at 100 unless stated)

| # | Close above EMA in the 10 sessions before the low? | Pullback low | Today's close | EMA counts? |
|---|---|---|---|---|
| E1 | yes | 99 | 101.5 | yes |
| E2 | yes | 102 | 102.5 | yes |
| E3 | yes | 97 | 100 | yes (both inclusive) |
| E4 | yes | 96.9 | 101 | no (fell too far) |
| E5 | yes | 98 | 99.5 | no (close still under) |
| E6 | yes | 99 | 103 | yes |
| E7 | yes | 99 | 103.1 | no (already run) |
| E8 | no | 99 | 101 | no (rising from below) |
| E9 | yes | 104 | 105 | no (never reached it) |

| # | EMAs that count | Expected confluence |
|---|---|---|
| E10 | daily only | false |
| E11 | one daily and one weekly | true |

## Superseded fixtures

R3 fixtures P1–P9 assume the old close-only distance test, and some older turn fixtures may expect a daily rise on a second or later up day. Where an old fixture conflicts with Rule 1 or Rule 2, update it to match this note and list which ones you changed. Do not change any other fixture to make it pass.

## What not to touch

- Stretch Path A and Max Stretch Carry.
- The weekly D, ATR%, daily K and weekly MACD gates, and all stochastic and MACD settings.
- L2 buckets, combine, tiers (a Path B-only name is still tier B), row text, UI.
- Momentum Continuation and the nightly job.
- **No queue reset of any kind.** Do not run `full_reset.py`. The next nightly run picks up the new rules.

## Definition of done

1. Daily rise passes only on the first up day; weekly turn unchanged.
2. The three-part EMA test replaces the ±3% distance test, and Path B and the badge both use it.
3. New fixtures pass; changed old fixtures are listed; all others still pass.
4. No queue reset was run.
