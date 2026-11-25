# Momentum Continuation V2 — Change Note, Round 2 (L2 part) (2026-11-24) — new L2 "confirmed pullback", shadow mode

**What this is:** the delta to build. It is self-contained. It adds to the existing V2 spec (master spec v3.2; Round 1 and the L1 part of
Round 2 are already part of it). Section numbers refer to that spec (§1 config, §3 indicators, §9 log). If anything here conflicts with the
existing spec, this note wins; if it is ambiguous, ask Satwik instead of guessing.

**Round 2 is the V2 redesign of L1, L2 and L3, done in that order.** The L1 part is the earlier note
(`Momentum_Continuation_V2_ChangeNote_Round2_2026-11-23.md`: the L1 monthly K → D change and the `l2_knife` → `l2_knife_guard` rename).
This note is the L2 part. The L3 part comes next.
**Prerequisite:** the L1 part must already be in the code. If it is not, stop and tell Satwik before starting.

**Scope:** add the new L2 as a **shadow L2**, computed every night and **logged only**. It does **not** change any status, label, badge or
dashboard text in this part. The existing L2 daily signal (`l2_signal`, `l2_age`, `armed`, `l2_knife_guard`) stays exactly as it is and keeps
driving status until the L3 part, when the statuses are switched over. L1, L3, the combine/status step, the dashboard and the queue are not touched.

**Naming in code:** in plain language this is simply "the new L2". Because the current L2 keeps running beside it for now, the new L2's
config, log columns and rule IDs use the prefix `L2S` / `l2s` ("S" for shadow) so they do not clash with the current L2 names.

**Layer names (high level):** L1 = Trend Gate, L2 = Pullback confirmation, L3 = Turn strength. These are descriptive names for now; do
not rename anything on the dashboard.

**Why (short):** today's L2 only checks that price is near the EMA8 or EMA21 plus a daily stoch cross. It never checks that the stock
actually pulled back, it ignores real support levels, and it lets weak names into Developing. The new L2 asks two separate questions in
order: (1) has price dipped meaningfully, (2) is the dip sitting on a support zone that has not broken. Both must be true. The daily
stoch cross is deliberately not part of it (it is being moved to L3 in the L3 part). Running it in shadow mode first lets us review
real nightly output before it drives any status.

## Rules in this part

| ID | Change |
|---|---|
| L2S-R1 | **Pullback test.** Close is at least 3.5 ATR below the highest close of the last 30 sessions on any of the last 5 sessions. |
| L2S-R2 | **Support test.** Zones built from confirmed swing lows of the last 250 sessions (at least 2 touches). "At support" = during the pullback, today's low reaches a zone and the close stays at or above the zone's bottom. |
| L2S-R3 | **Confirmation and cancel.** An at-support day confirms the new L2 for that day and the next 4 sessions (5 sessions, today included). A close more than 1.0 ATR below the zone's bottom cancels that touch. |

## Config additions (add to the `MC` block; all provisional, keep them in config, not code)
```python
L2S_PB_LOOKBACK=30, L2S_PB_ATR_K=3.5, L2S_PB_MEMORY=5,
L2S_SUP_PIVOT_BARS=5, L2S_SUP_LOOKBACK=250, L2S_SUP_CLUSTER_ATR=0.5, L2S_SUP_PAD_ATR=0.25, L2S_SUP_MIN_TOUCHES=2,
L2S_SUP_CANCEL_ATR=1.0, L2S_CONFIRM_SESSIONS=5,
L2S_MIN_SESSIONS=260,
```

## Exact logic

Inputs: dividend/split-adjusted daily O/H/L/C (§2), completed sessions only. `t` is the latest session. ATR14 is the Wilder ATR in §3.
All windows below count the current session `t` as the most recent one.

```
if number_of_daily_sessions < L2S_MIN_SESSIONS:
    l2s_state = NOT_EVALUABLE; every other new output is null; stop

# L2S-R1: pullback
ref_high[t]  = max(Close[t-L2S_PB_LOOKBACK+1 .. t])                       # highest close of the last 30 sessions, today included
dip[t]       = Close[t] <= ref_high[t] - L2S_PB_ATR_K * ATR14[t]          # exactly equal counts as a dip
pb_active[t] = any(dip[u] for u in t-L2S_PB_MEMORY+1 .. t)                # 5 sessions, today included; no latch, no maximum depth, no minimum duration

# L2S-R2: support zones
pivot_low(i) = Low[i] == min(Low[i-5 .. i+5])                             # L2S_SUP_PIVOT_BARS = 5 each side
               # if several sessions inside that 11-bar window share the exact same lowest Low, count one pivot (the earliest)
usable pivots on day t = pivot indices i with  i + L2S_SUP_PIVOT_BARS <= t  and  t - i <= L2S_SUP_LOOKBACK
               # a pivot is confirmed only 5 sessions after it forms; it never moves or repaints afterwards

# zones are rebuilt every day from the usable pivots, using ATR14[t]
sort the usable pivot Lows by price
start a new group whenever the gap to the previous sorted price is greater than L2S_SUP_CLUSTER_ATR * ATR14[t]   # chain-linking: neighbours link transitively
zone.touches = number of pivots in the group
zone.bottom  = min(group) - L2S_SUP_PAD_ATR * ATR14[t]
zone.top     = max(group) + L2S_SUP_PAD_ATR * ATR14[t]
valid zone   = zone.touches >= L2S_SUP_MIN_TOUCHES

at_support[t] = pb_active[t] and exists valid zone Z with  Low[t] <= Z.top  and  Close[t] >= Z.bottom
                # if more than one zone qualifies, use the one with the lowest bottom
if at_support[t]:  cancel_level[t] = Z.bottom - L2S_SUP_CANCEL_ATR * ATR14[t]     # stored on the touch day and not recomputed later

# L2S-R3: confirmation window and cancel
a touch s "counts" on day t when:
    t - (L2S_CONFIRM_SESSIONS - 1) <= s <= t      # ages 0..4 with the default of 5
    and at_support[s]
    and there is no u in (s, t] with Close[u] < cancel_level[s]
l2s_confirmed[t] = at least one touch counts on day t
l2s_age[t]       = t - (latest counting touch s)  (0 = touched today)
sup_broken[t]    = (not l2s_confirmed[t]) and some touch s in the window has a close below its cancel_level in (s, t]
```

### State (exactly one per ticker per night, first match wins)
```
NOT_EVALUABLE        fewer than L2S_MIN_SESSIONS daily sessions
CONFIRMED            l2s_confirmed
CANCELLED            sup_broken            # support broke within the last 5 sessions
PULLBACK_NO_SUPPORT  pb_active and not the two states above
NO_PULLBACK          everything else
```
The new L2 is evaluated for every ticker with enough history, independent of L1. Combining it with L1 and L3 into statuses is **not** part of
this part (see "Planned status logic" in the master spec, marked not built).

## Log additions (§9)
Append-only, one row per ticker per EOD, as for the existing log. New columns:
`l2s_state, l2s_confirmed, l2s_age, pb_ref_high, pb_dip, pb_active, pb_depth_atr, sup_n_valid_zones, sup_at_support, sup_zone_bottom, sup_zone_top, sup_zone_touches, sup_cancel_level, sup_broken`.
- `pb_depth_atr` = `(ref_high - Close) / ATR14`, so it is positive when price is below the reference high.
- `sup_zone_bottom`, `sup_zone_top`, `sup_zone_touches`, `sup_cancel_level` describe the zone of the latest counting touch (null when there is none).
- `rule_version` for new rows = `Rnd2-L2`. Rows from earlier builds keep their values (including `Rnd2` from the L1 part).
- Do not change or remove any existing column.

## Unit-test fixtures (implementation checks only; feed the values directly into the functions, no price data needed)

| # | Check | Inputs | Expected |
|---|---|---|---|
| 1 | Pullback depth | ATR=2.0; highest close of last 30 sessions = 100.0 (threshold 93.0). Close = 92.0 / 93.0 / 93.01 | dip True / True (equal counts) / False |
| 2 | Pullback memory | Dip True only on day t-4, False on every later day | `pb_active` True. Dip only on day t-5 → False |
| 3 | Pivot, 5 bars each side | Lows (12 sessions): 9, 8, 7, 6, 5, 6, 7, 8, 9, 10, 11, 12 | pivot at index 4 (Low 5). It is usable only on day index 9 or later |
| 4 | Pivot tie | Lows: 9, 8, 7, 6, 5, 5, 6, 7, 8, 9, 10, 11 | one pivot (the earlier of the two equal lows), not two |
| 5 | Zones | ATR=2.0 (cluster gap 1.0, pad 0.5). Pivot Lows: 50.0, 50.8, 51.7, 58.0, 58.4, 70.0 | Zone A: touches 3, bottom 49.5, top 52.2. Zone B: touches 2, bottom 57.5, top 58.9. Zone C (70.0): touches 1, not valid |
| 6 | At support | Zones from #5, ATR=2.0, `pb_active` True. (a) Low 58.5, Close 59.5. (b) Low 59.2, Close 60.0. (c) Low 57.0, Close 57.0. (d) Low 69.9, Close 70.5. (e) as (a) but `pb_active` False | (a) True. (b) False (low never reached the zone top). (c) False (closed below the bottom). (d) False (zone C is not valid). (e) False |
| 7 | Confirmation and cancel | Touch on day s in Zone B (bottom 57.5), ATR=2.0 → `cancel_level` 55.5. Closes after s: 58.0, 56.0, 55.6, 57.0, 58.5, 59.0 | day s+3: CONFIRMED, age 3. Day s+4: CONFIRMED, age 4. Day s+5: not confirmed (age 5 is outside the 5-session window) → state NO_PULLBACK or PULLBACK_NO_SUPPORT depending on `pb_active` |
| 8 | Cancel | Same touch, but the closes after s are 58.0, 55.4, 57.0 | day s+1: still CONFIRMED. Day s+2: not confirmed, `sup_broken` True → CANCELLED. Day s+3 to s+4: still CANCELLED (broken touch is inside the window). Day s+5: not CANCELLED any more |
| 9 | Second touch after a cancel | Touch at s is cancelled on s+2; a new at-support day occurs at s+4 with `pb_active` and a valid zone | day s+4: CONFIRMED, age 0 (the new touch counts; the cancelled touch does not) |
| 10 | History check | 259 sessions / 260 sessions | NOT_EVALUABLE / evaluated |
| 11 | No effect on status | Run one night before and after the change | existing `status`, `label`, `armed`, `l2_signal` identical; only the new columns differ |

## Known limits (do not "fix" without asking)
- This part does not change any status or the dashboard. Do not wire the new L2 into `armed`, status, labels or badges.
- Do not add the daily stoch cross, sloping trendlines or moving-average support. They were considered and deferred or rejected.
- Do not change any of the numbers above. They are provisional and will be retuned from the live log, not in code.
- Zones use the ATR of the evaluation day, so a zone's edges can move slightly from night to night. The cancel level is fixed on the touch day.

## Definition of done
1. The new L2 is computed nightly for every ticker with enough history, config-driven, with the new log columns written (append-only) and `rule_version = Rnd2-L2`.
2. The fixtures above pass; report any that do not. Do not adjust a fixture to make it pass.
3. Existing status, labels, badges, `armed` and the dashboard are unchanged (fixture 11).
4. Do not reset the queue or the stored status.
5. Report one number list after the first full run: how many tickers fall in each `l2s_state`. The new L2 is not on the dashboard, so this is the only way to see it. No before/after counts are needed.

---

## Build decisions (added at build time, 2026-11-24, agreed with Satwik; the note above is otherwise verbatim)
- **Prerequisite:** the `l2_knife` → `l2_knife_guard` rename was missing and was built first, as its own commit, everywhere
  (code, log key, tests, docs). Stored rows keep the old key until re-evaluated.
- **`rule_version` was not built** (Satwik's call, as in the L1 part).
- **Log storage:** no append-only table exists. The new columns ride in each result row's `diagnostics`
  (results/*.json), like earlier rounds; older nights survive only in git history.
- **State counts** are reported after the commit is pushed and every ticker has been refreshed.
- **Support lookback:** the formula `t - i <= 250` is followed, so 251 sessions are in range.
- **Pivot left edge:** fixtures 3 and 4 expect a pivot at index 4, which has only 4 bars to its left. Decision: at the
  very start of the data the left side is whatever exists; all 5 bars on the right are still required. With 260+ sessions
  and a 250 lookback this has practically no effect on live results.
- **Tied lows:** if the earlier of two equal lows is not itself a pivot, the later one still counts.
- **Cancel level:** recomputed each night using only data up to the touch day (nothing is stored between nights).
- **Master spec:** the repo copy has no "Planned status logic" section; only the shadow L2 was documented.
