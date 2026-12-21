# Momentum Continuation — V2 Logic Improvement Specs (consolidated, v2)

> **Status renamed (2026-12-20, Short Bursts L1L2 R4):** the top status "Qualified" is now **"Primed"** everywhere below (status value `PRIMED`, group `primed`, section header, count pill). A label change only: no condition, score or ordering moved. See `Short_Bursts_L1L2_ChangeNote_R4_2026-12-20.md`.

**Status: locked for v1 implementation.** This is the single document to hand to Claude Code — it
folds together the logic spec, the L1/L2/L3 architecture and rationale, and the dashboard row copy
spec, which previously lived in three separate files. Those three files
(`Momentum_Continuation_V2_Architecture_L1_L2_L3.md`, `Momentum_Continuation_V2_Dashboard_Message_Copy.md`)
remain in the project as a changelog of how we got here, but this is the one doc that needs reading
to build v1.

Screening only; no trade execution logic. Data: Tiingo daily OHLCV with adjusted close.
Streamlit/Python app. Targets `src/rules_engine.py` / `src/data_engine.py` per
`SwingDeck_Context_Brief.md`.

Naming: **L1 Trend gate**, **L2 Pullback confirmation**, **L3 Turn strength**.

**Current as of 2026-11-30 (Round 2 complete plus tuning part 1): Part A is the live engine and Part C the live row
copy.** Part B (the L2/L3 architecture) describes the retired daily signal and weekly score and is kept as history.

---

# Part A — Core logic

## 1. Config (single block, all values tunable without code changes)

Lives at the top of `src/setups/momentum_continuation/gates.py`. All L2 and L3 values are provisional.

```python
MC = dict(
    # L1
    L1_EMA_WEEKS=50, L1_LOOKBACK_WEEKS=4, L1_MIN_WEEKS=54,
    L1_R2_EMA_WEEKS=21, L1_R2_RISE_WEEKS=2,
    L1_R1_OVERBOUGHT=80, L1_R1_MONTHS=4, L1_R1_BELOW_WEEKS=2, L1_R1_EMA_WEEKS=21,
    L1_SIDE_WEEKS=13, L1_SIDE_CROSSES=4,                                     # L1-R5
    # indicator settings (MC_STOCH: one stochastic for the monthly, weekly and daily series; R5, 2026-12-17: 14 -> 7)
    MC_STOCH=(7, 3, 3), WEEKLY_RSI_N=14, WEEKLY_MACD=(12, 26, 9),
    # L2
    L2_ATR_N=14,
    L2_PB_LOOKBACK=30, L2_PB_ATR_K=3.5, L2_PB_MEMORY=5,
    L2_SUP_PIVOT_BARS=5, L2_SUP_LOOKBACK=250, L2_SUP_CLUSTER_ATR=0.5, L2_SUP_PAD_ATR=0.25, L2_SUP_MIN_TOUCHES=2,
    L2_SUP_CANCEL_ATR=1.0, L2_CONFIRM_SESSIONS=5,
    L2_MIN_SESSIONS=260,
    # L3
    L3_K_CEIL=50, L3_VALID_SESSIONS=5,
    L3_GIVEBACK=0.5,                                                         # share of the turn leg %K may give back
    L3_RSI_FLOOR_UP=40, L3_RSI_FLOOR_OTHER=50, L3_MACD_FLOOR_PCT=1.0,
    L3_VALLEY_WEEKS=26,
    L3_PB_LOOKBACK=30,
    L3_W_TURNED=2, L3_W_TURNING=1, L3_W_STRONG=1, L3_W_RSI=1, L3_W_MONTHLY=1,
    L3_MIN_WEEKS=54,
    # MACD TURNING badge (informational)
    MACD_STEADY_WEEKS=3,
)
```

**Change history** (each change note is kept in `docs/`; where it and this doc disagree, the change note wins):
- 2026-11-16: L1 moved from SMA50 to EMA50; zero-signal Monitored added (since retired).
- 2026-11-17: MACD dropped from the old L3 score, kept as the MACD TURNING badge.
- 2026-11-18, Round 1: L1-R1 breakdown cut, L1-R2 second pass route, plus rules for the old L2/L3 (since retired).
- 2026-11-23, Round 2 L1: L1-R1 reads monthly D instead of K.
- 2026-11-24, Round 2 L2: the "confirmed pullback" L2 built, logged only at first.
- 2026-11-30, Round 2 L3 (`Momentum_Continuation_V2_ChangeNote_Round2_L3_2026-11-30.md`): the new L2 and L3 go live and
  statuses switch to the new chain. Retired: the daily signal and armed age, the weekly point score and its 25-session
  memory, the live-trigger rule, the `STOCH_FLATTENING` badge, the `NO_LIVE_TRIGGER` and `DAILY_SIGNAL_IN` flags and the
  status labels.
- 2026-11-30, Round 2 UI (`Momentum_Continuation_V2_ChangeNote_Round2_UI_2026-11-30.md`): Part C replaced by the
  Trend / Pullback / Strength row line, both row badges removed, one-shot full reset (`scripts/full_reset.py`). No logic,
  config or log change.
- 2026-11-30, Round 2 tuning part 1 (`Momentum_Continuation_V2_ChangeNote_Round2_Tune_2026-11-30.md`): L1-R5 sideways
  cut (new), TURNED exit by giveback (L3-R1), margin on the RSI floor (L3-R3), and "K−D narrowing" reworded to "K−D
  rising". No queue or status reset: rows pick the rules up as the nightly queue reaches them.
- 2026-12-01, revised tuning note (same file): fixture T13 replaces L3 fixture 4, the exit formula is written as built, and
  `rule_version` is dropped. No engine change.
- `rule_version`, asked for by the earlier Round 2 notes, has not been built (Satwik's decision each time).

## 2. Data preparation
- Scale O/H/L/C by `AdjClose / Close` per row so all prices are split/dividend adjusted. Drop rows that are dividend/split markers or have no prices. De-duplicate dates (keep first).
- Weekly bars: resample daily data to week ending Friday: Open = first, High = max, Low = min, Close = last (of that week's sessions). A holiday-shortened week is still one bar.
- A weekly bar is **complete** once the last session of that week has closed (a Friday close, or the last session before a holiday Friday). Otherwise it is **in progress** (Monday open through today's close).
- Compute indicators on the full available history (recursive EMA/RMA values depend on warm-up). Keep at least 3 years of daily history per ticker.

## 3. Indicator definitions (match TradingView defaults)
- **ATR14**: Wilder RMA of true range, `ewm(alpha=1/14, adjust=False)`; TR = max(H-L, |H-prevC|, |L-prevC|).
- **EMA(n)**: `ewm(span=n, adjust=False)` on Close.
- **Stochastic(7,3,3)** (`MC_STOCH`, K period 7 since R5, 2026-12-17; was 14): `raw = 100*(C - LL7)/(HH7 - LL7)`; `K = SMA3(raw)`; `D = SMA3(K)`. If HH7 == LL7, carry the previous value.
- **RSI14**: Wilder; `up = RMA(max(diff,0))`, `dn = RMA(max(-diff,0))`, `RSI = 100 - 100/(1+up/dn)`, RMA = `ewm(alpha=1/14, adjust=False)`.
- **MACD(12,26,9)**: line `macd = EMA12 - EMA26` (read by L3-R3); `signal = EMA9(macd)`; `hist = macd - signal` (the badge). EMAs with `adjust=False`.
- **EMA50 (weekly)**: `ewm(span=50, adjust=False)` on the weekly close, computed over the full completed weekly history (not a 50-bar window) so the recursive value is properly warmed up. **Not SMA50** — switched because SMA50's week-over-week increment stays positive long after a sharp reversal, until price drops below whatever closed 50 weeks ago; on a name that spiked and rolled over (e.g. ARM, Nov 2026) that 50-week-ago anchor sits far below the current price, so SMA50 structurally can't catch the rollover within any reasonable timeframe. EMA50 weights recent closes far more heavily and has no hard 50-bar cutoff, so it reflects the rollover instead.

## 4. L1: structural bull (weekly gate)
Use completed weekly bars only (exclude the in-progress bar).
```
if completed_weekly_bars < L1_MIN_WEEKS: L1 = NOT_EVALUABLE
ema50 = EMA(weekly_close, L1_EMA_WEEKS)
L1 = PASS if ema50[-1] > ema50[-1 - L1_LOOKBACK_WEEKS] else FAIL        # net change over 4 weeks
ema50_4w_pct = ema50[-1] / ema50[-5] - 1                                   # kept in the log; no longer shown on the dashboard, see Part C
```
Net change, not "every week up". Slope only; no price-vs-MA check (dips below the MA and re-crosses do not matter). This is unchanged by the SMA50 -> EMA50 switch — only the MA type changed, not the test structure or the 4-week lookback.

**Round 1 (2026-11-18) replaces the pseudocode above** with a slope route, a second pass route and a breakdown cut:
```
ema50 = EMA(wclose, 50);  ema21 = EMA(wclose, 21)                       # ewm span n, adjust=False, completed weeks only
slope_pass = ema50[-1] > ema50[-1 - L1_LOOKBACK_WEEKS]                  # unchanged, zero tolerance
r2_pass    = wclose[-1] > ema50[-1] and wclose[-1] > ema21[-1] and ema21[-1] > ema21[-1 - L1_R2_RISE_WEEKS]   # L1-R2
# monthly stoch on completed calendar months only: months that ended before the month of the last
# completed weekly bar's date. Stoch(7,3,3) (`MC_STOCH`) on monthly H/L/C.
mroll  = (mK[-1] < mD[-1]) and (max(mK[-4:]) >= L1_R1_OVERBOUGHT)       # False if monthly stoch not computable (< 18 months)
below2 = wclose[-1] < ema21[-1] and wclose[-2] < ema21[-2]              # L1_R1_BELOW_WEEKS consecutive completed weeks
r1_cut = mroll and below2                                               # L1-R1, releases on its own when either half stops
L1 = PASS if (slope_pass or r2_pass) and not r1_cut else FAIL           # NOT_EVALUABLE below L1_MIN_WEEKS, as before
```
**Round 2 (2026-11-23) replaces the `mroll` line above** (D, not K, for the "was overbought" test):
```
mroll   = (mK[-1] < mD[-1]) and (max(mD[-L1_R1_MONTHS:]) >= L1_R1_OVERBOUGHT)   # monthly stoch, completed months only; False if not computable
mroll_k = (mK[-1] < mD[-1]) and (max(mK[-L1_R1_MONTHS:]) >= L1_R1_OVERBOUGHT)   # Round 1 test, logged as l1_mroll_k, never used
```
Everything else in L1 (`slope_pass`, `r2_pass`, `below2`, `r1_cut`, the result) is unchanged. A name is cut only while
monthly K < D, monthly D was >= 80 in at least one of the last 4 completed months (exactly 80.0 counts), and the last two
completed weekly closes are both under the weekly EMA21; it is kept as soon as any one stops being true.
**Build decision (min history):** monthly D only exists from month 18, so a name with 18-20 completed months has fewer than
4 D values in the window. `max(mD[-4:])` is taken over whichever of those exist (the cut needs only the latest monthly K and
D, i.e. 18 months); below 18 months it is not computable and no cut. The K-based `l1_mroll_k` keeps the Round 1 rule (all 4
K values present). Each piece is logged separately (`l1_slope_pass, l1_r2_pass, l1_mroll, l1_mroll_k, l1_below21_2w, l1_r1_cut`). A cut or
failed L1 still renders `Trend ✗`; flags: `L1_FAILED`, plus `L1_BREAKDOWN` when `l1_r1_cut`.
Known limits (do not "fix" without asking): evidence is five hand-picked names, in-sample; no hysteresis
this round (log and review). **Parked, not built:** L1-R3 (higher-timeframe pass route, from BJ, untested)
and L1-R4 (weekly close below EMA21 and EMA50 guard, from AFRM, superseded by L2-R1 + S-R1).

**L1-R5 sideways cut (2026-11-30)** sits next to the R1 cut and takes a pass away from either route:
```
ema50      = EMA(wclose, 50)                       # the full completed weekly series, one value per week
diff[i]    = wclose[i] - ema50[i]                   # each week against its own EMA50
side[i]    = sign(diff[i]);  side[i-1] if diff[i] == 0                      # an exact touch is not a cross
cross13    = changes of side between neighbours within the last L1_SIDE_WEEKS completed bars (13 bars, 12 pairs)
sideways   = cross13 >= L1_SIDE_CROSSES
l1_r5_cut  = (slope_pass or r2_pass) and sideways
L1 = PASS if (slope_pass or r2_pass) and not r1_cut and not sideways else FAIL      # NOT_EVALUABLE decided first
```
Logged: `l1_cross13` (null when not evaluable), `l1_r5_cut`; flag `L1_SIDEWAYS` when `l1_r5_cut` (it can sit beside
`L1_BREAKDOWN`). The row still reads `Trend ✕`. Weeks before the first non-zero `diff` have no side and count for no
cross (build decision). Count in `gates._l1_cross_count`, decision in `rules_engine._l1_eval`.
Known limits (do not "fix" without asking): no minimum EMA50 slope floor and no other L1 check beside L1-R5; both were
considered and left out.

## 5. L2: pullback confirmation (every ticker, every EOD, independent of L1)
Two questions: has price dipped meaningfully, and is the dip sitting on a support zone that has not broken. The daily
stoch cross, sloping trendlines and moving-average support are deliberately absent.
Daily adjusted bars, completed sessions only; ATR14 per §3; every window includes the current session `t`.
```
if sessions < L2_MIN_SESSIONS: l2_state = NOT_EVALUABLE; all other L2 outputs null

# L2-R1 pullback
ref_high[t]  = max(Close over the last L2_PB_LOOKBACK sessions)
dip[t]       = Close[t] <= ref_high[t] - L2_PB_ATR_K * ATR14[t]          # equal counts
pb_active[t] = any dip in the last L2_PB_MEMORY sessions

# L2-R2 support zones, rebuilt per day with that day's ATR14
pivot_low(i)   = Low[i] == min(Low[i-5 .. i+5])    # L2_SUP_PIVOT_BARS; of equal lows in a window the earliest pivot counts
                 # all 5 bars after i are required; at the start of the data, "before" is whatever exists
usable on t    = i + L2_SUP_PIVOT_BARS <= t and t - i <= L2_SUP_LOOKBACK
groups         = sorted usable pivot lows, new group when the gap > L2_SUP_CLUSTER_ATR * ATR14[t]   # chain-linked
valid zone     = touches >= L2_SUP_MIN_TOUCHES; bottom/top = min/max of group -/+ L2_SUP_PAD_ATR * ATR14[t]
at_support[t]  = pb_active[t] and a valid zone has Low[t] <= top and Close[t] >= bottom   # lowest bottom wins
cancel_level[t] = bottom - L2_SUP_CANCEL_ATR * ATR14[t]                   # fixed on the touch day

# L2-R3 confirmation
touch s counts on t = at_support[s], s within the last L2_CONFIRM_SESSIONS, no Close < cancel_level[s] in (s, t]
l2_confirmed = any touch counts;  l2_age = sessions since the latest counting touch
sup_broken   = not l2_confirmed and some touch in the window was closed below its cancel_level

state (first match): NOT_EVALUABLE, CONFIRMED, CANCELLED (sup_broken), PULLBACK_NO_SUPPORT (pb_active), NO_PULLBACK
```
Nothing is stored between nights: each recent session's zones and cancel level are recomputed using only data up to that
session. Pivot, zone and pullback inputs are in `gates.py` (`_l2_*`); confirmation and state are in
`rules_engine._l2_eval`. Zone edges can move slightly night to night (they use the evaluation day's ATR).

## 6. L3: turn strength (every ticker with L1 == PASS and >= L3_MIN_WEEKS completed weeks)
Otherwise `l3_eval = False` and every other L3 output is null. The weekly series **includes the in-progress bar**
(Monday open through today's close): `x[-1]` is that bar, `x[-2]` the last completed one. The weekly timeframe is the anchor.

**L3-R1 anchor.**
```
tier_at(s):   # the weekly series as it stood at the close of session s
    turned  = Kn > Kp and Kp <= L3_K_CEIL
    turning = (Kn - Dn) > (Kp - Dp) and Kn <= Kp and Kp <= L3_K_CEIL          # K−D rising (K gaining on D), K not up
    turn_level = Kp;  gap_level = Kp - Dp
    exit_level = Kn - L3_GIVEBACK * (Kn - Kp)                                 # TURNED only; 0.5 = midpoint of the turn leg
candidates: s = t - a, a in 0..L3_VALID_SESSIONS-1, with a == 0 (live) or s the last session of its week (banked)
valid today when K_now(t) <= L3_K_CEIL and
    TURNED:  K_now(t) >= exit_level_s                                         # equal is still valid
    TURNING: K_now(t) - D_now(t) >= gap_level_s
l3_tier = TURNED if any valid TURNED, else TURNING if any valid TURNING, else NONE
l3_tier_age = smallest age of the chosen tier;  l3_banked = that session ended its week
l3_provisional = tier != NONE and today doesn't end the week and age == 0
```
Whether a past session ended its week is read from the data, so holiday-shortened weeks count. Today ends its week only
if it is a Friday (build decision): on a Thursday before a holiday Friday that night logs banked False / provisional True.

**TURNED exit by giveback (2026-11-30)** replaced `K_now >= turn_level`. `exit_level` is fixed on the firing session, like
`turn_level` and `gap_level`. There is **no latch**: every night re-checks the same window, so a turn that dropped out is
valid again if %K climbs back to its exit level, and keeps its age. A turn that fired today is never cut by its own
level. `L3_GIVEBACK` is the share that may be given back (agreed with Satwik; the change note writes the formula from
`Kp`, which is the same only at 0.5). `l3_exit_level` is null unless the tier is TURNED. Do not build a latch.

**L3-R2 StrongTurned (bonus).** Valley, searched in the last `L3_VALLEY_WEEKS` bars taken on their own: bar i is a valley
when `x[i] < x[i-1]` and `x[i] <= x[i+1]`; so neither the oldest of those bars nor the in-progress bar is ever one.
`l3_strong = tier TURNED and both latest %K valleys exist (as of the anchor's session) and latest > previous`.

**L3-R3 RSI regime.**
```
macd_line  = EMA12(wclose) - EMA26(wclose)
macd_pct   = 100 * macd_line / wclose[-1]                       # the in-progress weekly bar's close; this order
rsi_floor  = L3_RSI_FLOOR_UP if macd_pct > L3_MACD_FLOOR_PCT else L3_RSI_FLOOR_OTHER          # exactly 1.0 uses 50
u*         = most recent session in the last L3_PB_LOOKBACK with the highest daily close of that window
rsi_pb_min = min weekly RSI14 from the weekly bar containing u* through the in-progress bar
l3_rsi_regime = rsi_pb_min >= rsi_floor and latest weekly RSI valley > previous (False if either is missing)
```
No RSI cap and no "RSI rising" test. A missing MACD line or weekly close means floor 50.

**L3-R4 monthly confirmation.** Completed months only, the same series as L1-R1.
`mo_ok = computable and (mo_K[-1] > mo_K[-2] or (mo_K[-1]-mo_D[-1]) > (mo_K[-2]-mo_D[-2]))`. Computable means the latest
completed month has K and D (18 months); at exactly 18 months there is no previous D, so only the "K up" test can pass.
The level is not tested. The second half reads as **K−D rising (K gaining on D)**: it shrinks the gap when K is under D
and widens it when K is above. No tolerance on this check and no change to `Mo ↗` (tested 2026-11-30, left as is).

**L3-R5 score.** `base` = 2 TURNED, 1 TURNING, else no score; `l3_score = base + strong + rsi_regime + mo_ok` (1..5).
Logged for every evaluable ticker with an anchor; it ranks and logs, it does not set status.

**L3-R6 daily stoch (log only).** `d_K, d_D, d_K_prev, d_D_prev, d_cross_up = d_K > d_D and d_K_prev <= d_D_prev`.
Never a score or a gate.

## 7. Status
```
if L1 != PASS or not l3_eval or l2_state != CONFIRMED:  Monitored
elif tier == TURNED  and l3_rsi_regime and mo_ok:       Primed
elif tier == TURNING and l3_rsi_regime and mo_ok:       Developing
else:                                                   Monitored
label = null
flags: L1_FAILED, L1_BREAKDOWN (L1 FAIL with l1_r1_cut), L1_SIDEWAYS (L1 FAIL with l1_r5_cut),
       NOT_EVALUABLE (L1 not evaluable). No others.
```
Both confirmations are required; there is no either/or and no minimum-score shortcut. Status is recomputed every EOD, so
a name drops to Monitored when the L2 touch or pullback memory lapses, even if the anchor is still valid.

## 8. Badges
- `MACD_HIST_STEADY_DECLINE` (formerly the "MACD TURNING" badge), computed for L1-pass rows: using the last `MACD_STEADY_WEEKS` completed
  weekly bars plus today's possibly-in-progress bar: all of `hist[t-1..t-N]` negative, `hist[t-1] > hist[t-2] > ... >
  hist[t-N]`, and `hist_now > hist[t-1]`. Informational only. Computed and logged (`macd_turning`), not shown since the
  Round 2 UI part.
- `STOCH_FLATTENING` was retired in Round 2; the TURNING tier replaces it.

## 9. Daily log (required, background; not shown on the dashboard in v1)
**As built:** there is no append-only table and no back-fill job. The log rides in each result row (`results/*.json`,
mostly the `diagnostics` dict), a new row replaces the old one, and earlier nights survive only in git history.

Columns written:
- Row: `status, label` (always null), `evaluated_session, l1_state, flags, macd_turning`, `l3_detail.{k_now, k_prev,
  rsi_now, rsi_prev}` (weekly readings, L1-pass rows).
- `diagnostics`, general and L1: `close, atr_14, l1_slope_pass, l1_r2_pass, l1_mroll, l1_mroll_k, l1_below21_2w,
  l1_r1_cut, l1_cross13, l1_r5_cut, wk_ema21, mo_K, mo_D, mo_Kmax4, mo_Dmax4`.
- `diagnostics`, L2: `l2_state, l2_confirmed, l2_age, pb_ref_high, pb_dip, pb_active, pb_depth_atr, sup_n_valid_zones,
  sup_at_support, sup_zone_bottom, sup_zone_top, sup_zone_touches, sup_cancel_level, sup_broken`.
  `pb_depth_atr` = `(ref_high - Close) / ATR14`; the `sup_zone_*` and `sup_cancel_level` columns describe the latest
  counting touch.
- `diagnostics`, L3: `l3_eval, l3_tier, l3_tier_age, l3_banked, l3_provisional, l3_turn_level, l3_exit_level,
  l3_gap_level, l3_strong, l3_kvalley_now, l3_kvalley_prev, wk_macd, wk_macd_pct, l3_rsi_floor, l3_rsi_pb_min,
  l3_rsi_held, l3_rsivalley_now, l3_rsivalley_prev, l3_rsi_hl, l3_rsi_regime, mo_K_prev, mo_D_prev, mo_computable,
  l3_mo_ok, l3_score, d_K, d_D, d_K_prev, d_D_prev, d_cross_up`.

Retired columns, kept and written as null on new rows: row `armed, l2_state_old, l2_age_old, l3_score_old,
l3_score_now, stoch_flattening`, `l3_detail.{stoch_pts, rsi_pts}`; `diagnostics` `l2_knife_guard, stoch_pt_now,
rsi_pt_now, score_now, no_live_trigger`. The `*_old` keys are the earlier `l2_state, l2_age, l3_score`, whose names now
belong to the new logic. Rows not yet re-evaluated keep their old keys and values.

**Still wanted, not built:** the append-only table and its back-fill of `fwd_ret_5, fwd_ret_20, fwd_ret_60` (close to
close from the log date) and `mae_60` (lowest low in the next 60 sessions vs the log-date close), to retune the
provisional parameters from live results.

## 10. Retired from the locked specs
HTF Regime weighted inputs, /5.5 score and tiers, and the weekly-stoch persistence rule; Daily Trigger input 1 (structural trend); the Combine regime-tier columns and High conviction/Speculative tags. Keep the three top-level statuses and the Daily Trigger inputs 2 and 3 (now the L2 daily signal).

## 11. Acceptance tests (from the research replay, data through 2026-11-11, adjusted prices; tolerance 0.1 on indicators)
Weekly bars are week-ending Friday; "prev" is the prior week.
**The L2, L3 score and status expectations in the first two tables below describe retired logic** (the indicator readings
and the L1 rows still apply). The Round 2 L3 note has no real-price replay table.

| Case | Expected |
|---|---|
| ANET weekly 2024-03-15 | K 82.9, D 79.55, RSI14 65.9, MACD hist 0.23 (match TradingView legend) |
| ANET weekly 2026-11-06 | K 22.19, D 33.68 (TradingView legend); K prev 26.2, K prevprev 52.6 -> `STOCH_FLATTENING` true |
| AVGO weekly 2025-04-11 | K 16.4 (prev 9.9), RSI 47.5 (35.2), hist -8.47 (-9.75) -> stoch 2, RSI 2 = 4 *(replay-era score was 5 incl. MACD; MACD dropped from the score 2026-11-17, see Part A §1 — same stoch/RSI readings now score 4)* |
| AVGO weekly 2026-04-03 | K 22.5 (prev 18.3), RSI 47.1 (42.5), hist -6.42 (-7.30) -> 4 *(same MACD-removal note as above)* |
| AVGO weekly 2024-09-06 | K 48.0 (prev 65.0), RSI 48.6 (61.6), hist -2.01 (-0.29) -> 0 |
| AVGO L1 as of week 2026-11-06 *(pre-EMA50 switch; SMA50 values, no longer reproducible against the live engine)* | SMA50 362.6 vs 365.0 four weeks earlier -> FAIL (-0.66%) |
| AVGO L1 as of week 2026-10-16 *(pre-EMA50 switch, see above)* | SMA50 364.2 vs 364.0 -> PASS |
| AVGO L1 as of week 2024-12-13 | NOT_EVALUABLE (about 50 completed weekly bars; the test file starts 2024-01-02, so 54 bars exist only from late Jan 2025) |

**Round 1 acceptance table (2026-11-18, replay values, tolerance 0.1 on prices/indicators; a one-day difference around "armed" edges is acceptable, anything larger gets flagged).** Needs real price history, so it is a manual replay, not a unit test; the engine-level logic behind each row is covered by unit fixtures in `tests/test_momentum_continuation_rules_engine.py` (ASO R2 route, AFRM knife + no-trigger; the ASML/ADM cut tests were removed in Round 2, see below) and `tests/test_momentum_continuation_gates.py` (RSI band, turn memory, monthly bars).

| Case | Expected |
|---|---|
| ASML weekly 2026-10-23, 10-30, 11-06, 11-13 | `l1_r1_cut` True, L1 FAIL. 11-13: close 1495.16, EMA21 1633.17, EMA50 1501.23, mK 76.55, mD 79.24, max K (4 mo) 89.15. Slope test alone would PASS. |
| ASML historical R1 cuts | 2020-03-20→03-27, 2021-10-08, 2021-12-03→12-17, 2023-09-01→09-08, 2024-07-26 (2020-03 is a known false positive, accepted). |
| ADM weekly 2026-11-06 and 11-13 | `l1_r1_cut` True, L1 FAIL. 11-13: close 72.90, EMA21 78.14, EMA50 73.61 (73.40 four weeks earlier), mK 74.50, mD 77.60, max K 83.31. |
| ASO weekly 2026-10-09 | `l1_r2_pass` True (close 53.49, EMA50 50.44, EMA21 49.62 rising), L1 PASS. |
| ASO daily 2026-10-09 to ~10-14 | Armed (signal 10-02 to 10-07), stoch point carried from the 09-08 to 09-11 turn, RSI point lit → Primed at ~$53.5–55.8. `l2_knife_guard` False on 10-02 to 10-07. |
| ASO weekly turn, week of 2026-09-07 | `rsi_pt_now` 2 on 09-09 (RSI 52.8, prev 39.2), 09-10 (57.5), 09-11 (59.0); stoch point lit 09-08 to 09-11; L1 still FAIL that week → Monitored. |
| ASO weekly 2026-11-13 | RSI 73.3 rising → `rsi_pt_now` 0 (above 60); row shows RSI ✗. |
| BJ weekly (latest) | RSI ~69.5 rising → `rsi_pt_now` 0. |
| AFRM daily 2026-11-18 | Close 58.91, daily EMA21 ~67.8, ATR ~3–3.5 → `l2_knife_guard` True, Daily ✗, weekly score 0 → Monitored with `NO_LIVE_TRIGGER`. |

**Round 2 unit fixtures (2026-11-23, L1-R1 on monthly D).** Run as unit tests in `tests/test_momentum_continuation_rules_engine.py::TestRound2Fixtures`: the monthly K/D lists are fed by monkeypatching `gates.stochastic`, through the real `_monthly_stoch_columns` and `_l1_eval`. Common inputs: ema50 73.61 (73.40 four weeks earlier), wclose 72.90 / 69.97, ema21 78.14 / 78.66, mK 74.50. All pass.

| # | Check | Inputs | Expected | Result |
|---|---|---|---|---|
| 1 | Name gets cut off | `mD[-4:]` 79.0, 82.1, 80.4, 77.60 | cut, L1 FAIL | pass |
| 1a | D never reached 80 | 76.0, 78.0, 79.5, 77.60 | no cut, PASS | pass |
| 1b | K above D | as #1, mK 78.0 | no cut, PASS | pass |
| 1c | Close back above EMA21 | as #1, wclose 79.00 | no cut, PASS | pass |
| 2 | D, not K | mK 85.0, 84.0, 76.0, 74.50; mD 78.0, 79.5, 78.8, 77.60 | no cut, PASS; `l1_mroll_k` True | pass |
| 3a | Window edge, inside | 80.0, 79.0, 78.0, 77.60 | cut, FAIL | pass |
| 3b | Window edge, outside | `mD[-5:]` 82.0, 79.0, 78.0, 77.8, 77.60 | no cut, PASS | pass |
| 4 | Stays cut while D falls through 80 | 84.0, 81.0, 77.0, 74.0; mK 70.0 | cut, FAIL | pass |

Added at build time for the min-history decision (not in the note): a 20-month name (D window `[nan, 82.0, 80.4, 77.60]`) is cut; an 18-month name with a single D value of 81.0 is cut; no latest D means not computable and no cut; `mo_Kmax4` stays None when any of its 4 K values is missing. The Round 1 ASML/ADM unit tests were removed (they fed max K and the note gives no monthly D history for those names). **The real-name replay of ASML/ADM under the D-based test was not run**: it needs price history that is not in the repo, and those names may no longer be cut. The Round 1 acceptance rows for ASML/ADM above are K-based and need re-running with D.

**Round 2 L2 unit fixtures (2026-11-24, §5).** In `tests/test_momentum_continuation_l2.py`; values
fed straight into the functions. Re-run 2026-11-30 after the rename.

| # | Check | Result |
|---|---|---|
| 1 | Pullback depth (equal counts) | pass |
| 2 | Pullback memory (t-4 yes, t-5 no) | pass |
| 3 | Pivot, 5 bars each side | pass (with the left-edge build decision: index 4 has only 4 bars to its left) |
| 4 | Pivot tie | pass (same decision) |
| 5 | Zones | pass |
| 6 | At support, cases a-e | pass |
| 7 | Confirmation and expiry | pass |
| 8 | Cancel | pass |
| 9 | Second touch after a cancel | pass |
| 10 | 259 / 260 sessions | pass |
| 11 | No effect on status | replaced by L3 fixture 16 |

**Round 2 L3 unit fixtures (2026-11-30).** In `tests/test_momentum_continuation_l3.py` (16 also in
`tests/test_refresh_job.py` and `tests/test_app_dashboard.py`).

| # | Check | Result |
|---|---|---|
| 1 | TURNED | pass |
| 2 | The 50 ceiling (a-c) | pass |
| 3 | TURNING (a-c) | pass |
| 4 | Banked memory | pass |
| 5 | Unbanked tick | pass |
| 6 | Exit on a fall | pass |
| 7 | Exit above 50 | pass |
| 8 | Upgrade | pass |
| 9 | Valley and StrongTurned (a-c) | pass |
| 10 | RSI floor from the MACD line | pass |
| 11 | RSI held | pass |
| 12 | RSI higher lows | pass |
| 13 | Monthly (a-d) | pass |
| 14 | Status table | pass |
| 15 | Gates (a-c) | pass |
| 16a | Log table keeps retired columns' earlier values | **not met**: there is no log table; a new row replaces the old one (§9) |
| 16b | Run completes; retired columns null; `rule_version` | run and nulls pass; **`rule_version` not met** (not built) |
| 16c | Existing dashboard loads | pass |

**Round 2 tuning part 1 (2026-11-30, note revised 2026-12-01).** T1 to T13 in `tests/test_momentum_continuation_tune1.py` (T12 also in
`tests/test_refresh_job.py` and `tests/test_app_dashboard.py`); the L3 fixtures above re-run.

| # | Check | Result |
|---|---|---|
| L3 1-3, 5, 7-9, 11-15 | Re-run on the amended engine (11 and 12 pass the new weekly-close argument) | pass |
| L3 4, 6, 10 | Written for the old TURNED exit and RSI floor | replaced by T13, T5, T9 |
| L3 16a | Log table keeps earlier values | **not met**: no log table (§9) |
| L3 16b | Run completes; retired columns null; `rule_version` | run and nulls pass; **`rule_version` not met** |
| L3 16c | Dashboard loads | pass |
| T1 | Crossing count below the limit (a, b) | pass |
| T2 | At the limit | pass |
| T3 | Window edge | pass |
| T4 | Exact touch, second route, no route (a-c) | pass |
| T5 | TURNED giveback exit (a-d) | pass |
| T6 | No latch | pass |
| T7 | Live turn not cut by its own level | pass |
| T8 | TURNING exits unchanged (a, b) | pass |
| T9 | RSI floor margin (a-f) | pass |
| T10 | Margin changes the RSI result | pass |
| T11 | Status uses the amended pieces | pass |
| T12a | All columns and history intact; four new columns | columns pass; **history not met**: no log table, a new row replaces the old one (§9) |
| T12b | Nightly run | pass |
| T12c | Dashboard loads; no reset, job not paused | pass |
| T13 | Banked memory under the new exit | pass |

**Round 2 UI fixtures (2026-11-30, Part C and the reset).** 1 to 10 in
`tests/test_momentum_continuation_status_mapping.py` (10 also on the rendered dashboard,
`tests/test_app_dashboard.py`); 11 and 12 in `tests/test_full_reset.py`.

| # | Check | Result |
|---|---|---|
| 1 | Primed, score 4 | pass |
| 2 | Primed, score 5 | pass |
| 3 | Developing | pass |
| 4 | Monitored, strength fails | pass |
| 5 | Monitored, no anchor | pass |
| 6 | Monitored, pullback not confirmed (three states) | pass |
| 7 | Monitored, trend fails (two cases) | pass |
| 8 | Not enough history | pass |
| 9 | Missing values | pass |
| 10 | Old copy gone | pass |
| 11 | Reset keeps pins | pass (Tiingo faked) |
| 12 | Reset leaves the log | **not met, by agreement**: there is no separate log; the reset wipes the rows that carry the log values, which then survive only in git history (§9). Kept as a strict expected failure |

Build-time cross-check on 4,000 synthetic cases (random walks with dropped sessions, not market data): L1, the L2 and the
MACD flag matched the previous code exactly, and L3 and status matched a separate implementation written from the note.
No replay on real price history was run (no local data); the live log is the first real-data review.

Reference clusters from the replay (not exact tests, because the live "armed" window is rolling; scores below are the
replay-era /5 incl. MACD — read as "full score" against whichever weights were live at replay time, not reproducible
digit-for-digit against the live engine after the 2026-11-17 MACD-removal, see Part A §1): AVGO 2025-04-09/10 and 2026-03-05/06
scored 5 with L1 passing (later +47% and +38% at 60 sessions); AVGO 2026-09-21/22 scored 5 and failed (-8% at 20 sessions); AVGO 2026-11-09 to 11 scored 5
but L1 FAIL, so status Monitored with flags `L1_FAILED` and `DAILY_SIGNAL_IN`.

## 12. Known caveats for the implementer
- Parameters are provisional (see config). Keep them in config, not code.
- The replay anchored the confirmation window to the first signal day of a cluster; the live rolling rule can differ slightly.
- Indicator parity: compute from the full fetched history, not a trimmed window, or RSI/MACD/stoch values drift from TradingView.
- Expect questions; flag any ambiguity back to Satwik rather than guessing, especially around holiday weeks, data gaps and newly listed tickers (< 54 weekly bars = Monitored, NOT_EVALUABLE).

## 13. Status of deferred items
- **Row display** (Part C): a Primed/Developing label or badge on the row, a tooltip, a score breakdown beyond the one
  line, the daily stoch, the L2 state tags, MACD, `l3_provisional`, new colours or layout changes — left out by the
  Round 2 UI note, **do not add** without asking. If `↗` is not distinct enough from `✓` live, Satwik will change it.
- **Append-only log table and back-fill job** (§9): not built.
- **Scorecard view** on the dashboard (read-only; hit rate and average forward return by status, score and tier, from the
  §9 log). Deferred until the log exists with about 4 to 8 weeks of rows.
- **L1-R3** (higher-timeframe pass route, from BJ, untested) and **L1-R4** (weekly close below EMA21 and EMA50 guard, from
  AFRM) — parked in Round 1, **do not build** without asking.
- **L1, beside R5:** a minimum EMA50 slope floor or any other new L1 check — considered and left out (tuning part 1),
  **do not add** without asking.
- **L3 tuning limits:** no latch on the TURNED exit; no change or tolerance on the monthly check or the `Mo ↗` display.
- **L2:** daily stoch cross, sloping trendlines, moving-average support — considered and deferred or rejected, **do not
  add** without asking.
- **L3:** daily stoch as score or gate, weekly MACD cross or slope point, RSI cap, `RSI_now > RSI_low_prev` check —
  considered and left out, **do not add** without asking. Numbers are provisional: retune from the live log, not in code.
- ~~Ticker-specific dashboard message copy~~ — specified in Part C.

---

# Part B — Architecture: L1 / L2 / L3, and why

> **Superseded 2026-11-30 (Round 2).** The L2 daily signal, L3 score, combine table and parameters below are retired;
> Part A §5-7 is current. Kept as history.

Decisions closed for v1. Supersedes the HTF Regime box, the structural-trend input of the old Daily
Trigger box, and the old Combine mapping (see "What this retires" below).

## Numbering and names
Layers are numbered in the order they were decided, which does not match the order they were first
drafted — earlier project notes used a different numbering. For the record:

| Final | Name | Old name in earlier notes |
|---|---|---|
| L1 | Structural bull (gate) | L1 (unchanged) |
| L2 | Daily signal | "Daily trigger", numbered L3 |
| L3 | Weekly confirmation score | "Weekly momentum-turn score", numbered L2 |

Naming note: "signal" replaced "trigger" because pulling a trigger means taking the shot, and in this design only
Primed means take the shot. A daily signal on its own is just the first half of the evidence; the weekly confirmation
score decides whether it becomes Primed. "Confirmation" replaced "turn" because the weekly layer may later check more
than a turn.

## Diagram

```
              Daily adjusted OHLCV (per ticker, one pass each EOD)
                     |                              |
                     v                              v
        +---------------------------+  +---------------------------+
        | L1 STRUCTURAL BULL (gate) |  | L2 DAILY SIGNAL           |
        | weekly, closed bars only  |  | daily, any of last 3 sess |
        | EMA50 rising over 4 wks   |  | ATR proximity AND         |
        | out: pass / fail / n.e.   |  |   stoch cross (<=30)      |
        +---------------------------+  | out: signal today (bool)  |
              |   \ if pass            +---------------------------+
              |    v                                |
              |  +---------------------------+      |  armed = daily signal in
              |  | L3 WEEKLY CONFIRMATION    |      |  the last 5 sessions
              |  | SCORE                     |      |  (age 0..5)
              |  | weekly, in-progress bar   |      |
              |  | stoch 2 + RSI 2           |      |
              |  | out: score 0..4           |      |
              |  +---------------------------+      |
              |           |                         |
              v           v                         v
        +-------------------------------------------------------+
        | COMBINE -> STATUS                                     |
        | Primed = L1 pass AND armed AND L3 score >= 4       |
        | Monitored (zero-signal) = L1 pass AND not armed       |
        |   AND L3 score == 0 - added 2026-11-16                |
        +-------------------------------------------------------+
               |                    |                   |
          Primed            Developing           Monitored
        (shows score 4/4)     (L1 pass; daily       (L1 failed/not
                               signal or weekly      evaluable, OR
                               confirmation due)     L1 pass w/ zero
                                                      signal on both)
```

## What is evaluated, and when

| Layer | Timeframe | Evaluated | Needs | Output |
|---|---|---|---|---|
| L1 | Weekly, completed bars only | Every ticker, every EOD (value changes only when a weekly bar closes, so it can be cached) | >= 54 completed weekly bars, else NOT_EVALUABLE | pass / fail / not evaluable |
| L2 | Daily | Every ticker, every EOD, independent of L1 | ~60 sessions of history for ATR, EMAs, stoch — **needs a formal minimum-session check, see Part A** | signal today (bool), plus days since last signal |
| L3 | Weekly, in-progress bar as of today's close | Every ticker with L1 = pass (always evaluable, since L1 already needs 54 weeks) | >= 40 weekly bars incl. the current one | score 0..4, plus component flags |
| Combine | n/a | After the above | n/a | status, score, badges |

## Combine mapping

| L1 | Armed (L2 signal age <= 5) | L3 score | Status | Label / flags |
|---|---|---|---|---|
| pass | yes | >= 4 | Primed | shows score 4/4 |
| pass | yes | < 4 | Developing | "Daily signal in, awaiting weekly confirmation" |
| pass | no | > 0 | Developing | "Awaiting daily signal" |
| pass | no | == 0 | **Monitored** (added 2026-11-16) | Trend ✓ ; Daily ✗ ; Weekly all ✗ - zero signal on both remaining layers |
| fail | yes | n/a | Monitored | flags `L1_FAILED` + `DAILY_SIGNAL_IN` |
| fail | no | n/a | Monitored | flag `L1_FAILED` |
| not evaluable | any | n/a | Monitored | flag `NOT_EVALUABLE` |

Informational badges (never change status): `L3_PROVISIONAL` (logged, no longer shown — Part C),
`STOCH_FLATTENING` (still shown, Part C), `MACD_HIST_STEADY_DECLINE` (added 2026-11-17, shown as
"MACD TURNING", Part C), `L1_FAILED`, `DAILY_SIGNAL_IN`, `NOT_EVALUABLE`, and the L1
4-week EMA50 % change (logged, no longer shown — Part C). The score `n/4` shows only on Primed
rows (Part C) — not on every L1-pass row as originally drafted.

## Decisions (closed) and why
1. **L1 is a hard gate.** A falling weekly EMA50 means "another setup", not Momentum Continuation. A daily signal with L1 failing goes to Monitored, with the `L1_FAILED` and `DAILY_SIGNAL_IN` flags visible.
2. **L3 gates Primed, not just tags it.** L1 + L2 alone were about a coin flip (91 clusters across 8 names, 51% positive at 20 sessions), so a large Primed list of weak names was expected. Primed should stay small and trustworthy; names failing only on L3 stay visible in Developing.
3. **Weekly confirmation may arrive up to 5 sessions after the daily signal.** The weekly confirmation typically lags the daily signal by about 6 sessions, and same-day confirmation qualified only 2 to 4 of 91 clusters. Window tested at 3/5/7/10: 5 kept the best return per cluster; lags of 6 to 10 sessions added weak names.
4. **L3 uses direction of change from a low zone, not levels.** RSI > 50, MACD crosses and similar are too late. Stoch floor 20 (vs 30) was the only variant that beat no-L3 filtering. Weights stoch 2, RSI 2 (MACD dropped from the score entirely 2026-11-17 — under the old 2/2/1 weights it only ever separated a cosmetic 4/5 from 5/5, never changed Primed/Developing status; kept only as the informational `MACD_HIST_STEADY_DECLINE` badge, Part A §8).
5. **L3 uses the in-progress weekly bar** (Monday open through today's close) so a confirmation can show before Friday. Repaint is real (6 of 13 five-point AVGO days were gone by Friday), hence the `L3_PROVISIONAL` flag (now logged only, not shown — Part C's call was that this is obvious enough mid-week not to need a badge).
6. **L1 stays strict** (no flat-tolerance band). Known edge (pre-EMA50 switch, SMA50-based): AVGO flipped OFF on a -0.7% change in Nov 2026 — the kind of slow-to-reverse edge the EMA50 switch (Part A §3) is meant to fix; worth re-checking this specific case once EMA50 has live data to compare against.
7. **Stoch flattening is a badge, not a score point.** Across 8 names a flat %K after a fall (K <= 30, |change| <= 5) did no better than still-falling (38% positive at 20 sessions vs 51%); only an actual rise stood out (60%). Logged for live review, and still surfaced on the dashboard (Part C).
8. **No extra daily confirmation on L2.** L3 now supplies the selectivity.

## Provisional parameters (single config block; retune from the live log)
stoch floor 20; qualify at score >= 4; weights 2/2 (MACD unweighted, informational badge only); armed age <= 5 sessions; flattening tolerance 5 and prior fall 5; MACD steady-decline window 3 weeks.

## What this retires from the locked specs
- HTF Regime box: the weighted inputs, the /5.5 score, the Confirmed/Ambiguous/Broken tiers and the weekly-stoch persistence rule.
- Daily Trigger box: input 1 (structural trend: Close >= SMA200, SMA50 > SMA200, SMA50 rising 20 sessions). L1 replaces it. Inputs 2 and 3 (ATR proximity, stoch cross) and the 3-session grace window stay, now called the L2 daily signal.
- Combine box: the regime-tier columns and the High conviction / Speculative tags. Replaced by the table above.
- Unchanged: the three top-level statuses (Primed, Developing, Monitored).

## Evidence basis and caveats
8 hand-picked names (AVGO, ANET, BJ, CRDO, DRI, COST, ASO, QQQ), about 3 to 4 years of daily data, no clean holdout. CRDO supplies most
60-session gains, so judge on 20-session return and hit rate. Strong trenders (ANET) make almost any entry look good to date; compare against the
name's own baseline. The replay anchored the confirmation window to the first signal day of a cluster; the live rolling "armed" rule is slightly
more permissive when the signal re-fires, which the log will show. Directional evidence, not proof; the live log is how v1 gets validated.

---

# Part C — Dashboard row copy (UI spec)

Round 2 UI part, 2026-11-30. Replaces the earlier Daily/Weekly copy and both row badges (kept in git history). Built in
`src/setups/momentum_continuation/status_mapping.py`.

**Scope.** Only the second line of each row (under the ticker and company name), on list rows and pinned-wall tiles.
Ticker line, section headings and counts, status dots, pin icon, row order, dimming, layout, colours and card structure
are unchanged. Names on screen: **Trend** = L1, **Pullback** = L2, **Strength** = L3. A row never repeats its section's
status.

## Row format
The three checks in this order, then, on Primed and Developing rows only, the score parts and the score:
```
Trend ✓ Pullback ✓ Strength ✓ (Stoch +2, RSI +1, Mo ↗ +1) | Score 4/5
Trend ✓ Pullback ✓ Strength ✓ (Stoch +2, RSI +1, Mo ↗ +1, StrongTurn +1) | Score 5/5
Trend ✓ Pullback ✓ Strength ↗ (Stoch +1, RSI +1, Mo ↗ +1) | Score 3/5
Trend ✓ Pullback ✓ Strength ✕
Trend ✓ Pullback ✕ Strength –
Trend (not enough history yet) Pullback (not enough history yet) Strength –
```

| Glyph | Meaning | Colour (`app.py`) |
|---|---|---|
| ✓ | passed | muted teal-green (`sd-check-pass`) |
| ✕ | evaluated and failed | muted orange (`sd-check-fail`) |
| ↗ | Strength only: turning, not yet turned (Developing rows) | neutral light slate (`sd-check-turning`) |
| – | not evaluated, or the value is missing | muted gray (`sd-check-none`) |

| Check | Source | Shows |
|---|---|---|
| Trend | `l1_state` | PASS ✓, FAIL ✕, NOT_EVALUABLE `Trend (not enough history yet)` |
| Pullback | `diagnostics.l2_state` | CONFIRMED ✓; CANCELLED, PULLBACK_NO_SUPPORT, NO_PULLBACK ✕; NOT_EVALUABLE `Pullback (not enough history yet)`. Shown whatever Trend says |
| Strength | `status`, `diagnostics.l3_tier` | – unless Trend ✓ and Pullback ✓; then Primed ✓, Developing ↗, otherwise ✕ (so ✕ means trend and pullback are fine but the turn is not strong enough) |

**Strength with no L3 values** (`l3_tier` null) shows – (agreed 2026-11-30). With the current config this cannot happen
on an evaluated row, because L1 PASS already needs the 54 weeks L3 needs; it would if `L3_MIN_WEEKS` were raised above
`L1_MIN_WEEKS`. Tier `NONE` (computed, no anchor) shows ✕.

**Score parts**, only those that earned a point, in this order and these words: `Stoch +2` (TURNED) or `Stoch +1`
(TURNING), `RSI +1` (`l3_rsi_regime`), `Mo ↗ +1` (`l3_mo_ok`), `StrongTurn +1` (`l3_strong`); then
` | Score {l3_score}/5`. The point values and the 5 are read from the `L3_W_*` config.

**Not shown:** badges (`MACD_HIST_STEADY_DECLINE` is still logged), daily stoch, L2 state tags, `l3_provisional`, armed
ages and countdowns.

**A row not yet evaluated** (for example straight after the full reset) reads `Trend – Pullback – Strength –`, sits under
Other monitored and is dimmed until its batch runs; a pinned tile for it reads status "Unknown".

## R5 (2026-12-17): one stochastic, MC_STOCH = (7, 3, 3)
`L1_R1_MONTHLY_STOCH`, `WEEKLY_STOCH` and `DAILY_STOCH` (all (14, 3, 3)) are replaced by a single `MC_STOCH = (7, 3, 3)` used by the monthly (L1-R1), weekly (L2/L3) and daily (L3-R6, logged only) stochastic. See `docs/Momentum_Continuation_V2_ChangeNote_R5_2026-12-17.md`. Older notes that name the three constants or say Stoch(14,3,3) are superseded.
