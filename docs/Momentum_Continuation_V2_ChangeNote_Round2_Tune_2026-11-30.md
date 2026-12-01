# Momentum Continuation V2 — Change Note, Round 2 (tuning part 1) (2026-11-30) — three rule changes from the first live review

**What this is:** the delta to build. It is self-contained. It adds to the existing V2 spec (master spec v3.5; Round 1 and all three parts of Round 2 are already part of it
and live). Section numbers refer to that spec (§1 config, §2 data, §3 indicators, §4 L1, §6b L3, §9 log). If anything here conflicts with the existing spec or the
earlier change notes, this note wins; if it is ambiguous, ask Satwik instead of guessing.

**Prerequisite:** the L3 part of Round 2 (new L2 and new L3 live) must already be in the code. This note changes only the places named below.

## Scope

**Changes (3 rule changes, 1 wording fix):**
1. **L1-R5 (new): sideways cut.** L1 fails when the weekly close has crossed the weekly EMA50 four or more times in the last 13 weeks.
2. **L3-R1 (amended): TURNED exit.** A TURNED anchor now ends when weekly %K gives back more than half of the turn leg (it used to end only when %K fell back below the level it turned from).
3. **L3-R3 (amended): RSI floor.** The floor is 40 only when the weekly MACD line is more than 1.0% of the weekly close; otherwise 50 (it used to be 40 whenever the MACD line was above zero).
4. **Wording fix, no logic change.** Where the spec says the K−D gap is "narrowing" (the TURNING tier and the monthly check), read it as **K−D rising (%K gaining on %D)**. The formula `(K−D)_now > (K−D)_prev` is what is built and it stays.

**Does not change:** L2 (all of it); the monthly stoch check (L3-R4) logic; the status chain, the score and its weights; StrongTurned; the dashboard row text (including the `Mo ↗` part, which still shows whenever the monthly check passes); the daily stoch (log only); all other config values.

**Not in this note:** no queue reset and no pause of the nightly job. All three changes are recomputed from price data in the nightly run, so the stored queue and the board update by themselves over the next daily cycles. Do not reset the stored status. Do not drop or rewrite any log column or any logged history.

## Why (short)
The first live review of a signal showed three gaps:
1. A name whose weekly EMA50 was flat (4-week change a hair above zero) passed L1 while price went sideways around that average for months.
2. A turn banked on a Friday stayed valid on the following days even after %K had given back most of the turn, because the only exit was %K falling below its starting level.
3. The RSI floor switched from 50 to 40 on a weekly MACD line barely above zero, which is not a bull range.

Each fix is broad (one number each, kept in config), not tuned to one chart.

## Rules in this part

| ID | Change |
|---|---|
| L1-R5 | **Sideways cut (new).** L1 fails when the weekly close crossed the weekly EMA50, in either direction, 4 or more times in the last 13 completed weeks. Applies to either pass route. |
| L3-R1 (amended) | **TURNED exit.** A TURNED anchor ends when weekly %K falls below the midpoint of the turn leg (gives back more than 50% of it). TURNING exits are unchanged. |
| L3-R3 (amended) | **RSI floor.** Floor 40 when the weekly MACD line is more than 1.0% of the weekly close, else 50. Everything else in L3-R3 is unchanged. |
| Wording | **"K−D narrowing" is read as "K−D rising".** No code change. |

## Config additions (add to the config block; provisional, keep in config, not code)
```python
L1_SIDE_WEEKS=13, L1_SIDE_CROSSES=4,        # L1-R5
L3_GIVEBACK=0.5,                            # L3-R1 (amended): share of the turn leg that %K may give back
L3_MACD_FLOOR_PCT=1.0,                      # L3-R3 (amended): weekly MACD line as a percent of the weekly close
```
`L3_RSI_FLOOR_UP=40` and `L3_RSI_FLOOR_OTHER=50` stay as they are.

## Exact logic

### L1-R5: sideways cut (weekly, completed bars only, same series as the rest of L1)
```
ema50      = EMA(wclose, 50)                        # the full weekly EMA series (ewm span=50, adjust=False), one value per completed week
diff[i]    = wclose[i] - ema50[i]                    # each past week against that week's own EMA50 value
side[i]    = +1 if diff[i] > 0, -1 if diff[i] < 0, and side[i-1] if diff[i] == 0     # an exact touch is not a cross
cross13    = number of weeks i in the last L1_SIDE_WEEKS completed bars (i = -12 .. -1, so 13 bars and 12 adjacent pairs) with side[i] != side[i-1]
sideways   = cross13 >= L1_SIDE_CROSSES

l1_r5_cut  = (slope_pass or r2_pass) and sideways     # the sideways rule is what takes away a pass
L1 = PASS if (slope_pass or r2_pass) and not r1_cut and not sideways else FAIL
```
- `NOT_EVALUABLE` (fewer than `L1_MIN_WEEKS` = 54 completed weekly bars) is unchanged and is decided first.
- The rule applies to both pass routes (the EMA50 slope route and the L1-R2 route) and sits next to the L1-R1 cut; either one can take the pass away.
- Both pieces are logged: `l1_cross13` (the count) and `l1_r5_cut`. When L1 fails and `l1_r5_cut` is true, add the flag `L1_SIDEWAYS` (log and debug only, like `L1_BREAKDOWN`; the display does not change: any L1 FAIL shows `Trend ✕`). If the L1-R1 cut also applies, both flags can be set.
- L1 still changes only when a weekly bar closes, so it can stay cached as today.

### L3-R1 (amended): TURNED exit by giveback
```
tier_at(s):   # unchanged for TURNING; for TURNED add the exit level
    turned  = Kn > Kp and Kp <= L3_K_CEIL
    turn_level = Kp                                         # logged as before
    exit_level = Kn - L3_GIVEBACK * (Kn - Kp)               # fixed on the firing session s; L3_GIVEBACK is the share of the turn leg %K may give back (0.6 would allow 60%); with 0.5 this is the midpoint leg

a TURNED candidate is valid today when ALL of:
    K_now(t) <= L3_K_CEIL                                   # unchanged
    K_now(t) >= exit_level_s                                # replaces "K_now(t) >= turn_level_s"
```
- A TURNED anchor therefore ends when %K falls **below** the midpoint, that is, when it has given back **more than** half the leg. Exactly at the midpoint it is still valid.
- There is **no latch.** The candidate list is re-checked every night against the same 5-session window, so a turn that dropped out can be valid again on a later day inside the window (if %K climbs back to or above `exit_level`). Its age still counts from the session `s` it fired on.
- `exit_level` is fixed on the firing session, the same way `turn_level` and `gap_level` are. It is not recomputed on later days.
- A TURNED candidate that fired today (age 0, live) is never cut by its own exit level, because `K_now = Kn >= exit_level`.
- The TURNING exits (K−D gap falling below `gap_level`, %K above the ceiling, L2 no longer CONFIRMED) are unchanged. The upgrade from TURNING to TURNED is unchanged.
- New log column `l3_exit_level` (the chosen TURNED candidate's `exit_level`; null when the tier is not TURNED). `l3_turn_level` keeps its meaning (the %K level before the turn) and is still logged.

### L3-R3 (amended): RSI floor margin
```
macd_line  = EMA12(wclose) - EMA26(wclose)                  # weekly, in-progress bar included; unchanged
macd_pct   = 100 * macd_line / wclose[-1]                    # as a percent of the in-progress weekly bar's close (compute it in this order, to avoid float surprises)
rsi_floor  = L3_RSI_FLOOR_UP (40) if macd_pct > L3_MACD_FLOOR_PCT (1.0) else L3_RSI_FLOOR_OTHER (50)       # exactly 1.0 uses 50
```
It replaces `macd_line > 0`; it is not in addition to it (anything above +1.0% is already above zero). `rsi_held`, `rsi_hl` and `l3_rsi_regime` are unchanged. New log column `wk_macd_pct`; `wk_macd` and `l3_rsi_floor` stay as they are.

### Wording fix (L3-R1 TURNING and L3-R4), no logic change
`(K−D)_now > (K−D)_prev` means **K−D rose**: %K is gaining on %D. When %K is under %D that does shrink the gap, which is why the older text says "narrowing". When %K is above %D the same test widens the gap. The test is the signed difference and is unchanged. In comments, log descriptions and docs, say "K−D rising (K gaining on D)". Do not change the code for this.

## Log additions (§9)
Append-only. New columns: `l1_cross13, l1_r5_cut, l3_exit_level, wk_macd_pct`. The new flag is `L1_SIDEWAYS` (see above). No column is dropped or renamed.

## Unit-test fixtures (implementation checks only; feed the values directly, no price data needed)
Run the L3 note's fixtures 1 to 16 again, except fixtures 4, 6 and 10, which were written for the old TURNED exit and the old RSI floor and are replaced by T13, T5 and T9 below. Fixtures 3 and 13 give the same results as before (wording only). Fixture 14 (the status table) is unchanged. In the sideways fixtures assume `slope_pass` True, `r1_cut` False and at least 54 weekly bars, unless the row says otherwise.

| # | Check | Inputs | Expected |
|---|---|---|---|
| T1 | Crossing count, below the limit | Sides over 13 bars, oldest first: (a) + + + − − − − − + + + + + (b) + − + − − − − − − − − − − | (a) 2 crossings: L1 PASS. (b) 3 crossings: L1 PASS |
| T2 | Crossing count at the limit | + − + − + + + + + + + + + (13 bars) | 4 crossings: L1 FAIL, `l1_cross13` 4, `l1_r5_cut` True, flag `L1_SIDEWAYS` |
| T3 | Window edge | 14 bars: + − + + + − + + + + + + + + | 4 sign changes in all 14 bars, but only 3 inside the last 13: L1 PASS, `l1_cross13` 3 |
| T4 | Exact touch and the second route | (a) `wclose − ema50` for 13 bars: 2, 0, −1, −1, 0, 1, 1, 1, 1, 1, 1, 1, 1. (b) the T2 sides with `slope_pass` False and `r2_pass` True. (c) the T2 sides with both pass routes False | (a) the zeros carry the previous side: + + − − − + + ... = 2 crossings, L1 PASS (counting the zeros as their own side would give 4 and fail it). (b) L1 FAIL, `l1_r5_cut` True. (c) L1 FAIL for the existing reason; `l1_r5_cut` False, no `L1_SIDEWAYS` flag |
| T5 | TURNED giveback exit (replaces fixture 6) | Banked TURNED on a Friday: K_prev 18, K_now 23, so `exit_level` 20.5. Later day %K: (a) 20.4 (b) 20.5 (c) 19.0 (d) 23.0 | (a) NONE (gave back more than half). (b) TURNED (exactly half is still valid). (c) NONE. (d) TURNED |
| T6 | No latch | Same turn as T5. Monday %K 20.0, Tuesday %K 21.0 | Monday NONE. Tuesday TURNED again, age 2, `l3_exit_level` still 20.5 |
| T7 | Live turn is not cut by its own level | K_prev 18, K_now 23 today (not a week close) | TURNED, age 0, `l3_exit_level` 20.5, `l3_provisional` True |
| T8 | TURNING exits unchanged | Banked TURNING on a Friday with `gap_level` −10. A later day K−D is (a) −10.5 (b) −10.0 | (a) NONE. (b) TURNING (still valid) |
| T9 | RSI floor margin (replaces fixture 10) | (weekly close, macd_line): (a) 100, 1.2 (b) 100, 1.0 (c) 100, 0.8 (d) 100, −0.1 (e) 250, 2.6 (f) 250, 2.5 | floor: (a) 40 (b) 50 (exactly 1.0 uses 50) (c) 50 (d) 50 (e) 40 (macd_pct 1.04) (f) 50 (macd_pct 1.0) |
| T10 | Margin changes the RSI result | Weekly close 100, macd_line 0.5, RSI minimum over the pullback 46, higher lows True | floor 50, `rsi_held` False, `l3_rsi_regime` False (the earlier "above zero" rule would have used floor 40 and passed) |
| T11 | Status uses the amended pieces | L1 PASS, `l2_state` CONFIRMED, banked TURNED (K 18 → 23) that has fallen to K 20.0, regime True, monthly True | Monitored (the anchor has exited). With K back at 21.0: Qualified |
| T12 | History kept, nothing else moves | After the build: (a) read the log table (b) run one nightly cycle (c) load the dashboard | (a) all columns and history intact; the four new columns exist. (b) runs with no error. (c) loads with no error. No queue reset happened and the job was not paused |
| T13 | Banked memory under the new exit (replaces fixture 4) | TURNED true on a Friday: K_prev 18, K_now 23, so `exit_level` 20.5. Following Mon, Tue, Wed, Thu %K: 22, 21, 20.5, 21 (each at or above 20.5 and at or below 50; no new turn fires). Next Friday: same conditions | Mon–Thu: TURNED, ages 1–4. Next Friday: age 5, NONE |

## Known limits (do not "fix" without asking)
- Do not add a minimum EMA50 slope floor, or any other L1 check, next to L1-R5. They were considered and left out.
- Do not change the monthly stoch check (L3-R4) logic, a tolerance on it, or the `Mo ↗` display. It was tested and left as is.
- Do not change L2, the weights, the status chain or any other number. The new numbers above are provisional and are retuned from the live log, not in code.
- Do not build a latch for the TURNED exit.

## Definition of done
1. L1-R5, the amended TURNED exit and the amended RSI floor are in the code, config-driven, with the four new log columns written (append-only).
2. The fixtures pass: the L3 note's fixtures 1 to 16 (except 4, 6 and 10) and T1 to T13 above. Report any that do not. Do not adjust a fixture to make it pass.
3. No queue reset, no pause of the nightly job, no log column dropped.
4. The nightly job code runs end to end on a small fixture dataset and the existing dashboard code loads without error. (Live counts are read from the log after the first real nightly run, not by Claude Code.)

---

## Build decisions (added at build time; the note above is verbatim)

**Revision received 2026-12-01.** The note above is the revised version. It differs from the one first built in three places,
all matching or confirming the build, so no engine code changed:
- `exit_level = Kn - L3_GIVEBACK * (Kn - Kp)`: `L3_GIVEBACK` is the share of the turn leg that %K may give back, as
  agreed with Satwik at build time (the first version read `Kp + L3_GIVEBACK * (Kn - Kp)`).
- `rule_version` is no longer asked for by this note (it was not built).
- Fixture T13 replaces L3 fixture 4, which no longer held under the amended exit.

**Log storage** is unchanged from earlier parts: no append-only table exists, so fixture T12(a) can only be checked for
columns (all kept, four added). Earlier nights survive in git history.

**Choices made without asking (tell Claude to change any):**
- Weeks before the first non-zero `diff` have no side and count for no cross.
- `l1_cross13` is null when L1 is not evaluable. `wk_macd_pct` and `l3_exit_level` are null when L3 is not evaluable.
- If the MACD line or the weekly close is missing, the floor is 50 and `wk_macd_pct` is null.
- `wk_close` (the in-progress weekly bar's close) is a new indicator column, not a log column.
