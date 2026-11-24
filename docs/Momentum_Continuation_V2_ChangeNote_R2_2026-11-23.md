# Momentum Continuation V2 — Change Note, Round 2 (2026-11-23) — L1 only

**What this is:** the delta to build. It is self-contained. It modifies the existing V2 spec (master spec v3, which already
includes Round 1). Section numbers below (§1 config, §4 L1, §9 log) refer to that spec. Where this note gives pseudocode
for a line, it **replaces** that line. If anything here conflicts with the existing spec, this note wins; if it is
ambiguous, ask Satwik instead of guessing.

**Scope:** L1 only. L2, L3 and the status step do not change in this round. Separate notes will follow for those.

**Why (short):** The L1 breakdown cut (L1-R1) exists so that a name gets cut off while it is breaking down from an
overbought monthly stoch, and L1 does not call a trend at the wrong time. Today the "was overbought" test reads the
monthly **K** line, which is jumpy: a single month with K at 80 or more makes a name eligible for the cut for the next
four months. The monthly **D** line (the 3-month average of K) is smoother, so "overbought" has to be sustained, not a
one-month spike. The breakdown we want to catch looks like this: D was at 80 or more recently, and K has fallen under D.

L1's job is to confirm a trend. This round does not try to catch recoveries sooner; that belongs to the Reversal setup,
not to L1.

## Rule in this round

| ID | Layer | Change |
|---|---|---|
| L1-R1 (revised) | L1 | The "was overbought" test in the breakdown cut reads monthly **D** instead of monthly **K**: D at 80 or more in any of the last 4 completed months (the latest completed month counts as one of the 4). Monthly K under D, and the two weekly closes under the EMA21, are unchanged. |

## Exact logic

This replaces the `mroll` line in §4. Everything else in §4 (`slope_pass`, `r2_pass`, `below2`, `r1_cut`, the L1 result)
is unchanged and shown only for context.

```
mroll  = (mK[-1] < mD[-1]) and (max(mD[-L1_R1_MONTHS:]) >= L1_R1_OVERBOUGHT)   # monthly stoch, completed months only; False if not computable
below2 = wclose[-1] < ema21[-1] and wclose[-2] < ema21[-2]                      # unchanged
r1_cut = mroll and below2                                                       # unchanged
L1 = PASS if (slope_pass or r2_pass) and not r1_cut else FAIL                   # unchanged
```

In plain words, a name gets cut off from L1 only when all three of these are true:
1. Monthly K is under monthly D.
2. Monthly D was at 80 or more in at least one of the last 4 completed months.
3. The last two completed weekly closes are both under the weekly EMA21.

The name stays as soon as any one of the three stops being true. For example: monthly K moves back above D; one weekly
close gets back above the EMA21; or D has stayed under 80 for 4 completed months in a row. While D is falling through 80,
the name stays cut off, because it is still inside the 4-month window.

Unchanged: completed months only; the monthly stoch needs about 18 completed months (if it is not computable, `mroll`
is False and the name is not cut off); the 80 threshold and the 4-month window stay as the existing config values
`L1_R1_OVERBOUGHT` and `L1_R1_MONTHS`. No new config values.

## Log additions (§9)

Add `mo_Dmax4, l1_mroll_k`.
- `mo_Dmax4` = the maximum monthly D over the last `L1_R1_MONTHS` completed months.
- `l1_mroll_k` = what `mroll` would have been under the Round 1 K-based test. Log only, never used. It lets us compare
  the old and new tests later.
- `l1_mroll` now logs the new D-based value. Keep `mo_K`, `mo_D` and `mo_Kmax4` as they are.
- `rule_version`: the Round 1 note required this column but it was not stored in the rows reported back. Store it now.
  New rows = `Rnd2`. Rows from the Round 1 build stay `R1`.

## Unit-test fixtures (implementation checks only; feed the values directly, no price data needed)

Common inputs unless a row says otherwise: `ema50[-1]`=73.61, `ema50[-5]`=73.40 (slope passes); `wclose[-1]`=72.90,
`wclose[-2]`=69.97; `ema21[-1]`=78.14, `ema21[-2]`=78.66; `mK[-1]`=74.50. Monthly D lists run oldest to latest.

| # | Check | Inputs | Expected |
|---|---|---|---|
| 1 | Name gets cut off | `mD[-4:]` = 79.0, 82.1, 80.4, 77.60 | `mroll` True, `r1_cut` True, **L1 FAIL** |
| 1a | D never reached 80 | `mD[-4:]` = 76.0, 78.0, 79.5, 77.60 | no cut, **L1 PASS** |
| 1b | K above D | as #1, but `mK[-1]`=78.0 (above `mD[-1]`=77.60) | no cut, **L1 PASS** |
| 1c | Weekly close back above the EMA21 | as #1, but `wclose[-1]`=79.00 | no cut, **L1 PASS** |
| 2 | D, not K | `mK[-4:]` = 85.0, 84.0, 76.0, 74.50; `mD[-4:]` = 78.0, 79.5, 78.8, 77.60 | no cut, **L1 PASS**; `l1_mroll_k` True |
| 3a | Window edge, inside | `mD[-4:]` = 80.0, 79.0, 78.0, 77.60 (exactly 80.0 counts) | cut, **L1 FAIL** |
| 3b | Window edge, outside | `mD[-5:]` = 82.0, 79.0, 78.0, 77.8, 77.60 | no cut, **L1 PASS** |
| 4 | Stays cut off while D falls through 80 | `mD[-4:]` = 84.0, 81.0, 77.0, 74.0; `mK[-1]`=70.0 | cut, **L1 FAIL** |

Round 1 fixture 1 (which fed max K) is replaced by the rows above. Round 1 fixture 3 (completed months only) still
applies and must still pass.

## Known limits (do not "fix" without asking)
- Do not change the 80 threshold or the 4-month window this round.
- No other checks around the cut this round, for example no extra "release when monthly K ticks up" rule.
- The D-based test is harder to meet than the K-based test, so it should cut off fewer names. The effect is not measured
  yet; `l1_mroll_k` is logged so it can be compared.

## Definition of done
1. The L1-R1 revision is implemented and config-driven, with the new log columns added and `rule_version` stored.
2. The fixtures above pass; report any that do not.
3. Do not reset the queue or the stored status. Satwik does that after the build.
4. No dashboard copy or layout changes. No before/after counts needed.

---

## Build decisions (added at build time, 2026-11-23, agreed with Satwik; the note above is otherwise verbatim)
- **`rule_version` was not built.** No `rule_version` field or `RULE_VERSION` constant exists; the log additions are `mo_Dmax4`
  and `l1_mroll_k` only. Stored rows are not backfilled.
- **Min history:** the last-4 window takes the max over whichever monthly D values exist (D starts at month 18), so names with
  18-20 completed months can be cut. Below 18 months the monthly stoch is not computable and there is no cut. `mo_Kmax4` keeps its
  Round 1 all-4-values rule.
- **Fixtures** run through the real `_monthly_stoch_columns` and `_l1_eval` by monkeypatching `gates.stochastic`; `gates.py`
  was not refactored for testability. The Round 1 ASML/ADM unit tests were removed rather than re-based (no monthly D history for
  those names); the real-name replay under the D-based test was not run.
