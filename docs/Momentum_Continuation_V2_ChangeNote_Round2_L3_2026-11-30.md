# Momentum Continuation V2 — Change Note, Round 2 (L3 part) (2026-11-30) — new L2 and new L3 go live, statuses switch to the new chain

**What this is:** the delta to build. It is self-contained, except that the L2 logic itself stays as written in the L2 change note
(`Momentum_Continuation_V2_ChangeNote_Round2_L2_2026-11-24.md`). It adds to the existing V2 spec (master spec v3.3; Round 1 and the L1 part of Round 2
are already part of it). Section numbers refer to that spec (§1 config, §2 data, §3 indicators, §9 log). If anything here conflicts with the existing
spec or the L2 note, this note wins; if it is ambiguous, ask Satwik instead of guessing.

**Round 2 is the V2 redesign of L1, L2 and L3, done in that order.** The L1 part is `Momentum_Continuation_V2_ChangeNote_Round2_2026-11-23.md`.
The L2 part defined the new L2 (confirmed pullback) as a shadow build. This note is the L3 part, and it also takes the new L2 out of shadow.
**Prerequisite:** the L1 part must already be in the code. If the new L2 is already in the code as the shadow L2, rename it and use it; if it is not, build it
exactly as in the L2 note. Either way, tell Satwik which it was.

## Scope: what goes live, what is retired

**Goes live (drives status):**
1. **The new L2** (pullback test, support test, confirmation and cancel, state), exactly as in the L2 note. Only the names change (below). The "shadow" framing in that note no longer applies.
2. **The new L3** (this note).
3. **The new status chain** (L3S-R5 below, now `L3-R5`), written into `status` every night.

**Retired (remove the logic and stop writing it):**
- The Round 1 L2 daily signal: `l2_prox_any3, l2_cross_any3, l2_signal, l2_age, armed, l2_knife_guard`, and the config values only they use (`L2_ATR_K, L2_EMA_FAST, L2_EMA_SLOW, L2_STOCH, L2_ZONE, L2_GRACE, L2_KNIFE_ATR_K, ARMED_MAX_AGE`).
- The built L3 score: `score, score_now, stoch_pts, rsi_pts, stoch_pt_now, rsi_pt_now`, the 25-session memory and the L3-R1/L3-R2 rules, and their config values (`L3_*`).
- S-R1 (Developing needs a live trigger) and the flags `NO_LIVE_TRIGGER` and `DAILY_SIGNAL_IN`.
- The `STOCH_FLATTENING` badge (and `FLAT_*` config). The TURNING tier replaces it.
- The `label` text ("Daily signal in, awaiting weekly confirmation" and so on). Write `label = null`.

**Stays:** L1 as it is (including `L1_FAILED`, `L1_BREAKDOWN`, `NOT_EVALUABLE`), `MACD_HIST_STEADY_DECLINE` (keep computing and logging it; its display is decided in the UI part), the daily log and its back-fill job.

**Log history:** the log is append-only. Old columns of the retired logic stay in the table with their earlier values; new rows write null in them. Do not drop any column.

**Not in this note (a separate UI part):** the dashboard copy and tags for the new chain, and the one-shot queue reset.
- **Do not reset the queue or the stored status.**
- **Do not pause the nightly job.** It keeps running. The existing dashboard will look wrong or empty in places until the UI part lands; that is expected. The only display work in this part is making sure the existing dashboard does not error or crash on retired or null fields (show them blank). Do not try to make it look right.

## Names: drop the S prefix
The new L2 and L3 are simply L2 and L3 in code, config, log columns and rule IDs. Everything that was `L2S` / `l2s` in the L2 note becomes `L2` / `l2`
(for example `L2S_PB_LOOKBACK` → `L2_PB_LOOKBACK`, `l2s_state` → `l2_state`, `l2s_confirmed` → `l2_confirmed`, `L2S-R1` → `L2-R1`). The L3 names below are written without the prefix.
- If a new name collides with a column that already exists, rename the existing column with the suffix `_old` and keep its history (same approach as the `l2_knife` rename in the L1 part). Known collisions: `l2_age` (the old signal age) and `l3_provisional`. Check for others.
- The new `pb_*` and `sup_*` log columns keep their names. Config values used only by retired logic are deleted, so config names do not need a suffix.
- No name with an S prefix or the word "shadow" should remain in code or comments.
- `rule_version` for new rows = `Rnd2-L3`. Earlier rows keep their values.

## Why (short)
Today's L3 scores a weekly stoch turn from 20 or lower plus an RSI band, and Qualified rests mostly on that turn. Too many names reach Developing (62 on one watchlist) and mid-range turns are missed. The new L2 and L3 together are:
1. **L2:** a confirmed pullback sitting on a support that has not broken (L2 note).
2. **L3 anchor:** the weekly stoch is turning from at or below 50 (two tiers, Turned and Turning), with a bonus for a higher low.
3. **L3 confirmation:** weekly RSI held its floor through the pullback and is making higher lows. The floor depends on the weekly MACD line.
4. **Higher timeframe:** the monthly stoch is up or turning up.
5. **Status:** Qualified and Developing both need the anchor and both confirmations. Everything else is Monitored.

The weekly timeframe is the anchor. The daily stoch is not part of the score or the gate (L3-R6).

## Rules in this part

| ID | Change |
|---|---|
| L3-R1 | **Anchor.** Weekly stoch tier **TURNED** (%K up from at or below 50) or **TURNING** (%K not up, but the K−D gap is narrowing), valid for 5 sessions with exits. |
| L3-R2 | **StrongTurned.** A TURNED anchor whose weekly %K valley is higher than the previous %K valley. Bonus point only. |
| L3-R3 | **RSI regime (weekly RSI).** Weekly RSI held at or above a floor through the pullback and its latest valley is higher than the previous one. Floor 40 when the weekly MACD line is above zero, else 50. |
| L3-R4 | **Monthly stoch confirmation.** Monthly %K is up, or the monthly K−D gap is narrowing (completed months). |
| L3-R5 | **Score and status.** Score = anchor base + bonuses. Qualified = TURNED + RSI regime + monthly. Developing = TURNING + RSI regime + monthly. Else Monitored. Needs L1 pass and L2 confirmed. |
| L3-R6 | **Daily stoch.** Not a score or a gate. Logged only, as a guide for entry timing. |

## Config additions (add to the config block; all provisional, keep them in config, not code)
```python
L3_K_CEIL=50, L3_VALID_SESSIONS=5,
L3_RSI_FLOOR_UP=40, L3_RSI_FLOOR_OTHER=50,
L3_VALLEY_WEEKS=26,
L3_PB_LOOKBACK=30,                          # same as L2_PB_LOOKBACK; used only to find the start of the pullback for the RSI check
L3_W_TURNED=2, L3_W_TURNING=1, L3_W_STRONG=1, L3_W_RSI=1, L3_W_MONTHLY=1,
L3_MIN_WEEKS=54,
```
The old `L3_*` values listed under "Retired" are deleted; these are the only `L3_*` values after the build.
The monthly stoch uses the same settings as L1-R1 (§2, Stoch(14,3,3), completed months only). The weekly stoch is Stoch(14,3,3), RSI is RSI14 and
the MACD line is MACD(12,26,9) (§3), all computed on the weekly series **including the in-progress bar**.

## Exact logic

Evaluated every night for every ticker with `L1 == PASS` and at least `L3_MIN_WEEKS` completed weekly bars. For any other ticker,
`l3_eval = False`, every other new L3 output is null and the status is Monitored (see L3-R5). `t` is the latest session.
Series notation: `x[-1]` is the in-progress weekly bar (Monday open through today's close), `x[-2]` is the last completed weekly bar ("prev").
On the last session of a week the in-progress bar equals the completed bar.

### L3-R1: anchor (weekly stoch)
```
tier_at(s):  # evaluate the weekly series as it stood at the close of session s (in-progress bar through s)
    Kn, Kp = K[-1], K[-2];   Dn, Dp = D[-1], D[-2]
    turned  = Kn > Kp and Kp <= L3_K_CEIL
    turning = (Kn - Dn) > (Kp - Dp) and Kn <= Kp and Kp <= L3_K_CEIL     # turned and turning cannot both be true
    return TURNED / TURNING / NONE, turn_level = Kp, gap_level = (Kp - Dp)

candidate sessions: s = t - a for a in 0..L3_VALID_SESSIONS-1 (ages 0..4, today included), eligible when
    a == 0 (today, live)  OR  s is the last session of its week (a banked turn, §2)

a candidate with tier TURNED or TURNING is valid today when ALL of:
    K_now(t) <= L3_K_CEIL                                   # %K has not gone above 50
    TURNED:   K_now(t) >= turn_level_s                       # %K has not fallen back below the level it turned from
    TURNING:  (K_now(t) - D_now(t)) >= gap_level_s           # the K−D gap has not fallen below last week's gap, as stored on s

l3_tier     = TURNED if any valid TURNED candidate, else TURNING if any valid TURNING candidate, else NONE
l3_tier_age = smallest age among the valid candidates of the chosen tier (0 = fired today)
l3_banked   = the chosen candidate's session s is the last session of its week
l3_provisional = (l3_tier != NONE) and today is not the last session of the week and l3_tier_age == 0     # live tick, may vanish by Friday
```
- Only a turn banked on a weekly close is remembered for later days. A live tick on any other day counts for that day only (about 1 in 5 intraweek ticks vanish by Friday).
- A TURNING anchor upgrades to TURNED as soon as today's live bar has %K above last week's %K (today's `tier_at(t)` returns TURNED).
- `turn_level` and `gap_level` are fixed on the firing session `s` (the same way `cancel_level` is fixed in the L2 note); they are not recomputed on later days.
- Sessions are counted in trading days. A holiday-shortened week is still one bar.

### L3-R2: StrongTurned (bonus, TURNED only)
```
valley(x, s):   # on the weekly series as it stood at session s, considering only the last L3_VALLEY_WEEKS bars
    bar i is a valley when  x[i] < x[i-1]  and  x[i] <= x[i+1]
    the in-progress bar (x[-1]) is never a valley; the last completed bar (x[-2]) uses the in-progress bar as its right neighbour
    valley_now = x at the latest valley;  valley_prev = x at the valley before it   (None if either does not exist)

s* = the most recent session among the valid TURNED candidates
l3_strong = (l3_tier == TURNED) and valley_now_K and valley_prev_K both exist (evaluated on the series as of s*) and valley_now_K > valley_prev_K
```
A missing previous valley means `l3_strong = False`. StrongTurned never blocks a status; it only adds a point.

### L3-R3: RSI regime (weekly RSI14)
```
macd_line  = EMA12(wclose) - EMA26(wclose)                          # weekly, in-progress bar included; the MACD line, not the histogram
rsi_floor  = L3_RSI_FLOOR_UP (40) if macd_line > 0 else L3_RSI_FLOOR_OTHER (50)       # exactly 0 uses 50

u*         = the most recent session in t-L3_PB_LOOKBACK+1 .. t whose daily Close equals the highest close of that window   # the pullback's reference high
pb_start   = the weekly bar that contains u*
rsi_pb_min = min(weekly RSI14 over the bars from pb_start through the in-progress bar)
rsi_held   = rsi_pb_min >= rsi_floor
rsi_hl     = valley_now_RSI > valley_prev_RSI      # same valley rule as L3-R2, applied to the weekly RSI series as of today; False if either valley is missing
l3_rsi_regime = rsi_held and rsi_hl
```
There is no RSI cap and no "RSI is rising" test in the new L3 (those belonged to the retired L3). The weekly RSI is a required part of both Qualified and Developing.

### L3-R4: monthly stoch confirmation
```
mo_ok = monthly K and D are computable (about 18 completed months, as in L1-R1)
        and ( mo_K[-1] > mo_K[-2]                                              # up
              or (mo_K[-1] - mo_D[-1]) > (mo_K[-2] - mo_D[-2]) )               # not up, but the K−D gap is narrowing (turning)
```
Completed months only (the same series as L1-R1). Not computable means `mo_ok = False` (log `mo_computable`). The level is not tested; only the direction.

### L3-R5: score and status (drives `status`)
```
base  = L3_W_TURNED (2) if l3_tier == TURNED, L3_W_TURNING (1) if TURNING, else l3_score = null
l3_score = base + (L3_W_STRONG if l3_strong) + (L3_W_RSI if l3_rsi_regime) + (L3_W_MONTHLY if mo_ok)       # 1..5, logged for every evaluable ticker with an anchor

confirmed = (l2_state == CONFIRMED)                                               # the new L2
if L1 != PASS or not l3_eval or not confirmed:          status = Monitored
elif l3_tier == TURNED  and l3_rsi_regime and mo_ok:    status = Qualified        # score 4, or 5 with StrongTurned
elif l3_tier == TURNING and l3_rsi_regime and mo_ok:    status = Developing       # score 3
else:                                                    status = Monitored
label = null
flags: keep the L1 ones exactly as today (L1_FAILED, L1_BREAKDOWN when the L1-R1 cut applies, NOT_EVALUABLE when L1 is not evaluable). No other flags.
```
- Qualified and Developing each need the anchor **and both confirmations**. There is no "either/or" and no minimum-score shortcut. The score is a ranking and a log value.
- A TURNED anchor with only one confirmation, or a TURNING anchor with one or none, is Monitored. The score is still logged so these near misses stay visible.
- The new L2 must be CONFIRMED on the same night. If the L2 touch or the pullback memory lapses, the name drops to Monitored even if the anchor is still valid.
- `status` replaces the old combine step entirely (§7 of the master spec).

### L3-R6: daily stoch (log only)
Compute the daily Stoch(14,3,3) on completed sessions (§3) and log `d_K, d_D, d_K_prev, d_D_prev, d_cross_up` where `d_cross_up = (d_K > d_D) and (d_K_prev <= d_D_prev)`.
It does not feed the score, the status or any gate. It is kept for entry-timing review (the daily is often already far ahead once the weekly turn is
confirmed, so a daily gate would make Qualified rare).

## Log additions (§9)
Append-only, one row per ticker per EOD. New columns (names without the S prefix; the new L2 columns are those of the L2 note with `l2s_` → `l2_`):
`l3_eval, l3_tier, l3_tier_age, l3_banked, l3_provisional, l3_turn_level, l3_gap_level, l3_strong, l3_kvalley_now, l3_kvalley_prev,
wk_macd, l3_rsi_floor, l3_rsi_pb_min, l3_rsi_held, l3_rsivalley_now, l3_rsivalley_prev, l3_rsi_hl, l3_rsi_regime,
mo_K_prev, mo_D_prev, mo_computable, l3_mo_ok, l3_score, d_K, d_D, d_K_prev, d_D_prev, d_cross_up`.
- `l3_turn_level` and `l3_gap_level` are those of the chosen candidate (null when there is none).
- Existing columns that stay as they are: `status, label` (now written by the new chain), `l1_*`, `mo_K, mo_D`, `wk_*`, the back-fill columns. Columns of retired logic stay but are no longer written.

## Unit-test fixtures (implementation checks only; feed the values directly into the functions, no price data needed)
The new L2 fixtures 1 to 10 in the L2 change note still apply (with the renamed names). Its fixture 11 (no effect on status) is replaced by fixture 16 below.

| # | Check | Inputs | Expected |
|---|---|---|---|
| 1 | TURNED | K_prev 18, K_now 23 (live, today) | TURNED, turn_level 18 |
| 2 | The 50 ceiling | (a) K_prev 45, K_now 50 (b) K_prev 51, K_now 60 (c) K_prev 48, K_now 55 | (a) TURNED (exactly 50 is allowed). (b) NONE (K_prev above 50). (c) NONE (K_now above 50 ends it) |
| 3 | TURNING | K_prev 30, D_prev 40. (a) K_now 29, D_now 36 (b) K_now 30, D_now 36 (c) K_now 29, D_now 41 | (a) gap −10 → −7: TURNING, gap_level −10. (b) K equal, gap −10 → −6: TURNING. (c) gap −10 → −12: NONE |
| 4 | Banked memory | TURNED true on a Friday (turn_level 18). Following Mon, Tue, Wed, Thu: tier false that day, K_now stays at 18 or above and 50 or below. Next Friday: same | Mon–Thu: TURNED, ages 1–4. Next Friday: age 5, NONE |
| 5 | Unbanked tick | TURNED true only on a Wednesday (not the last session of the week); Thursday: tier false | Wednesday: TURNED (provisional). Thursday: NONE (no memory) |
| 6 | Exit on a fall | Banked TURNED, turn_level 18. A later day K_now = 17.9 | NONE. K_now = 18.0 → still TURNED |
| 7 | Exit above 50 | Banked TURNING, a later day K_now = 50.5 | NONE |
| 8 | Upgrade | Banked TURNING on a Friday; Monday K_now above last Friday's K | Monday: TURNED, age 0 (live) |
| 9 | Valley and StrongTurned | Weekly K, oldest to newest (last value in progress): (a) 60, 35, 15, 28, 20, 26 (b) 60, 35, 20, 28, 15, 22 (c) 60, 35, 20, 26 | (a) valleys 15 then 20: TURNED, strong True. (b) valleys 20 then 15: strong False (lower low). (c) one valley only: strong False |
| 10 | RSI floor from the MACD line | macd_line 0.8 / 0.0 / −0.1 | floor 40 / 50 / 50 |
| 11 | RSI held | RSI over the pullback window: 58, 47, 44, 52 | floor 40: held True. Floor 50: held False (minimum 44) |
| 12 | RSI higher lows | Weekly RSI (a) 62, 48, 41, 55, 46, 53 (b) 62, 48, 46, 55, 41, 53 | (a) valleys 41 then 46: True. (b) valleys 46 then 41: False |
| 13 | Monthly | (a) K 44 prev 38 (b) K 30, D 40; prev K 35, D 40 (c) K 34, D 40; prev K 36, D 45 (d) not enough months | (a) True (up). (b) False (K down, gap −10 vs −5, widening). (c) True (K down, gap −6 vs −9, narrowing). (d) False, `mo_computable` False |
| 14 | Status table | L1 PASS and `l2_state` CONFIRMED in each row. Rows: TURNED, regime True, monthly True, strong False / strong True / TURNED, regime True, monthly False / TURNED, regime False, monthly True / TURNING, regime True, monthly True / TURNING, regime True, monthly False | Qualified score 4 / Qualified score 5 / Monitored score 3 / Monitored score 3 / Developing score 3 / Monitored score 2 |
| 15 | Gates | Row 1 of fixture 14 with (a) `l2_state` CANCELLED (b) L1 FAIL (c) L1 NOT_EVALUABLE | Monitored in all three. (b) flags `L1_FAILED`, (c) flag `NOT_EVALUABLE` and `l3_eval` False. `label` null in all |
| 16 | Old logic gone, history kept | After the build: (a) read the log table (b) run one nightly cycle (c) load the existing dashboard | (a) the retired columns (`armed`, `l2_signal`, `score`, `stoch_pts` and so on) and any `_old` renames still exist with their earlier values. (b) the run completes with no error; new rows have null in retired columns and `rule_version = Rnd2-L3`. (c) the dashboard loads without an error or crash (blank or odd text is fine) |

## Known limits (do not "fix" without asking)
- Do not add the daily stoch as a score or gate, a weekly MACD cross or slope point, an RSI cap, or the earlier `RSI_now > RSI_low_prev` check. They were considered and left out.
- Do not change any of the numbers above. They are provisional and will be retuned from the live log, not in code.
- Valley rules use the one-bar-each-side definition above for both the stoch and the RSI. A missing previous valley fails closed (StrongTurned False, RSI higher lows False).
- `MACD_HIST_STEADY_DECLINE` keeps being computed and logged; whether it is shown is decided in the UI part.

## Definition of done
1. The new L2 and the new L3 are computed nightly, config-driven, with the new log columns written (append-only) and `rule_version = Rnd2-L3`. `status` is written by the new chain.
2. The fixtures pass: the L2 note's fixtures 1 to 10 and fixtures 1 to 16 above. Report any that do not. Do not adjust a fixture to make it pass.
3. The retired logic is removed from the code, no `L2S` / `L3S` / "shadow" names remain, and no log column was dropped.
4. The nightly job was not paused, the queue and stored status were not reset, and the existing dashboard still loads without an error.
5. The nightly job code runs end to end on a small fixture dataset, and the existing dashboard code loads without error. (Live counts per status, `l2_state` and `l3_tier` are read from the log after the first real nightly run, not by Claude Code.)

---

## Build decisions (added at build time, 2026-11-30; the note above is otherwise verbatim)

**The L2 case:** the new L2 was already in the code as the earlier shadow build, so it was renamed and used. Its logic is
unchanged (checked old against new on 4,000 synthetic cases).

**Agreed with Satwik:**
- **Log storage.** No append-only table and no back-fill job exist; log values ride in each result row (`results/*.json`) and
  a new row replaces the old one. Storage is unchanged. New rows keep the retired keys as null and write the new columns.
  Earlier values survive only in git history and in rows not yet re-evaluated. No back-fill job was built.
  **Fixture 16(a) is not met as written.**
- **`rule_version` was not built** (as in the L1 and L2 parts). **DoD 1 and fixture 16(b) are not met on that point.**
- **Valley window.** The last 26 weekly bars (in-progress included) are cut out and the rule applied inside them, so neither
  the oldest of them nor the in-progress bar can be a valley.
- **Week end, today.** Today ends its week only if it is a Friday. Past sessions are read from the data. On a Thursday before
  a holiday Friday that night logs `l3_banked` False and `l3_provisional` True; status is not affected.

**Collisions:** `l2_state`, `l2_age` and `l3_score` (the old score was stored under that name, not `score`) now belong to the
new logic, inside `diagnostics`. The old row-level keys are written as `l2_state_old`, `l2_age_old`, `l3_score_old` (null).
`l3_provisional` was listed in the note but never stored, so nothing was renamed. `l2_prox_any3`, `l2_cross_any3` and
`l2_signal` were never stored either.

**Choices made without asking (tell Claude to change any):**
- **`wk_*` columns.** Only `wk_ema21` was ever stored under a `wk_` name. The weekly K and RSI readings are still written in
  `l3_detail` (`k_now, k_prev, rsi_now, rsi_prev`) for L1-pass rows; `stoch_pts` and `rsi_pts` there are null.
- **Monthly at exactly 18 months.** Computable means the latest completed month has K and D (as in L1-R1). With no previous
  D, only the "K up" test can pass.
- **K valleys** (`l3_kvalley_*`) are logged only for a TURNED anchor, as of its session.
- **No anchor:** `l3_tier` is `NONE`; age, banked, turn and gap levels are null; strong and provisional are False.
- **Config names.** The weekly and daily indicator periods are `WEEKLY_STOCH`, `WEEKLY_RSI_N`, `WEEKLY_MACD`, `DAILY_STOCH`,
  so the only `L3_*` names are the note's. `L2_ATR_N` stays; the old `L2_MIN_SESSIONS` (60) was replaced by the new one (260).
- **Dashboard.** The row subtext keeps only the Trend check; the Daily and Weekly parts are blank (also for rows stored by
  the previous build), so Qualified and Developing rows have no subtext. The MACD TURNING badge shows as before. `app.py` is
  unchanged; its unused flattening-badge CSS is left for the UI part.
- **No queue or status reset**, and the nightly job was not touched.
