# Momentum Continuation V2 — Change Note, Round 2 (UI part) (2026-11-30) — new row text for all three sections, then the one-shot queue reset

**What this is:** the delta to build. It adds to the existing V2 spec (master spec v3.3). If anything here conflicts with the existing spec, including
Part C (dashboard row copy), this note wins; if it is ambiguous, ask Satwik instead of guessing.

**Prerequisite:** the L3 part of Round 2 is built (the new L2 and L3 are live and `status` is written by the new chain). This note changes only what
the dashboard shows, and then resets the queue. It adds no logic.

**Names on screen:** Trend = L1, Pullback = L2, Strength = L3.

## Scope
- **Only the second line of each row changes** (the line under the ticker and company name). The Part C copy for that line is replaced.
- **Everything else stays:** the ticker line, section headings and counts, status dots, pin icon, row order, dimming, layout, colours, card structure.
- **Gone from the display:** the `STOCH FLATTENING` and `MACD TURNING` badges, the `Daily` and `Weekly (…)` sub-checks, `{n}d to confirm`, `Daily ✓ {n}d ago`,
  and the `/4` score. `MACD_HIST_STEADY_DECLINE` keeps being computed and logged; it is just not shown.
- **No logic, config or log changes.** The log stays append-only.

## Why (short)
Every row should answer one question at a glance: why is this name in this section. So every row shows the same three checks in the same order
(Trend, Pullback, Strength), and Qualified and Developing rows also show what makes up the score. The section a row sits in already says its
status, so the row never repeats it.

## Row format
Line 1 is unchanged. Line 2 is the three checks, then (Qualified and Developing only) the score parts and the score.

**Glyphs**

| Glyph | Meaning |
|---|---|
| ✓ | passed (muted teal-green, as today) |
| ✕ | evaluated and failed (muted orange, as today) |
| ↗ | Strength only: turning, not yet turned. Shown on Developing rows only. Use a neutral or muted amber from the existing palette |
| – | not evaluated (muted gray) |
| `(not enough history yet)` | words in place of a glyph, the existing wording, for Trend or Pullback when there is not enough history |

**The three checks** (always in this order: Trend, Pullback, Strength)
- **Trend** from `l1_state`: PASS ✓, FAIL ✕, NOT_EVALUABLE `Trend (not enough history yet)`.
- **Pullback** from `l2_state`: CONFIRMED ✓; CANCELLED, PULLBACK_NO_SUPPORT or NO_PULLBACK ✕; NOT_EVALUABLE `Pullback (not enough history yet)`.
  Pullback shows its own state even when Trend fails (they resolve independently, as Trend and Daily did).
- **Strength** is evaluated only when Trend ✓ and Pullback ✓; otherwise it shows –. When evaluated: Qualified ✓, Developing ↗, anything else ✕.
  So ✕ on Strength always means "trend and pullback are fine, but the turn is not strong enough yet".

**Score parts** (Qualified and Developing rows only). Show a part only if it earned its point, in this order, using these exact words:
`Stoch +2` (weekly stoch TURNED) or `Stoch +1` (weekly stoch TURNING), `RSI +1` (weekly RSI regime), `Mo ↗ +1` (monthly stoch),
`StrongTurn +1` (only when `l3_strong`). Then ` | Score {l3_score}/5`.
- Under today's rules a Qualified row always shows Stoch +2, RSI +1, Mo ↗ +1 (score 4), plus StrongTurn +1 when it applies (score 5).
  A Developing row always shows Stoch +1, RSI +1, Mo ↗ +1 (score 3). Still build the parts from the logged fields, not hard-coded, so the line stays
  right if the rules are relaxed later.

**Monitored rows:** the three checks only. No score, no parts, no tags (the L2 state tags mentioned in §7 are not shown).

**Examples** (placeholder names)
```
Qualified
  AAA  Company A
  Trend ✓ Pullback ✓ Strength ✓ (Stoch +2, RSI +1, Mo ↗ +1) | Score 4/5
  Trend ✓ Pullback ✓ Strength ✓ (Stoch +2, RSI +1, Mo ↗ +1, StrongTurn +1) | Score 5/5
Developing
  Trend ✓ Pullback ✓ Strength ↗ (Stoch +1, RSI +1, Mo ↗ +1) | Score 3/5
Monitored
  Trend ✓ Pullback ✓ Strength ✕
  Trend ✓ Pullback ✕ Strength –
  Trend ✕ Pullback ✓ Strength –
  Trend ✕ Pullback ✕ Strength –
  Trend (not enough history yet) Pullback (not enough history yet) Strength –
```

**Data each row needs** (all written by the L3 part): `status, l1_state, l2_state, l3_tier, l3_strong, l3_rsi_regime, l3_mo_ok, l3_score`.
If the dashboard reads a stored queue record rather than the log, make sure it has these values. A missing value shows – for that check and never causes an error.

## Queue reset (one shot, the last step of this part)
What we want: once the new row text works, do a full reset of the queue, in one shot.
- Everything Satwik has pinned stays pinned.
- Everything else is wiped and re-evaluated under the new chain, so the dashboard fills up with new-format rows only. No old status and no old-format
  row should remain afterwards. Pinned names get their status and row text from the new chain like every other name.
- The daily log is not part of the reset. It stays as it is.
- Do it once, after the UI change is working, not before. How to do it, and in what order, is up to you; make sure it does not clash with a running nightly job.
- Keep the impact minimal: no logic or config changes, nothing else on the dashboard touched.
- Tell Satwik what ran and what the dashboard shows afterwards.

## Unit-test fixtures (implementation checks only; feed the field values directly, no price data needed)
In every row below `l1_state` and `l2_state` are as shown; unless stated, the other fields are the ones that give the shown status.

| # | Check | Inputs | Expected line 2 |
|---|---|---|---|
| 1 | Qualified, score 4 | PASS, CONFIRMED, tier TURNED, strong False, RSI True, monthly True, score 4 | `Trend ✓ Pullback ✓ Strength ✓ (Stoch +2, RSI +1, Mo ↗ +1) \| Score 4/5` |
| 2 | Qualified, score 5 | as 1 with strong True, score 5 | `Trend ✓ Pullback ✓ Strength ✓ (Stoch +2, RSI +1, Mo ↗ +1, StrongTurn +1) \| Score 5/5` |
| 3 | Developing | PASS, CONFIRMED, tier TURNING, RSI True, monthly True, score 3 | `Trend ✓ Pullback ✓ Strength ↗ (Stoch +1, RSI +1, Mo ↗ +1) \| Score 3/5` |
| 4 | Monitored, strength fails | PASS, CONFIRMED, tier TURNED, RSI False, monthly True | `Trend ✓ Pullback ✓ Strength ✕` |
| 5 | Monitored, no anchor | PASS, CONFIRMED, tier NONE | `Trend ✓ Pullback ✓ Strength ✕` |
| 6 | Monitored, pullback not confirmed | PASS, `l2_state` NO_PULLBACK (repeat with CANCELLED and PULLBACK_NO_SUPPORT) | `Trend ✓ Pullback ✕ Strength –` in all three |
| 7 | Monitored, trend fails | FAIL, CONFIRMED / FAIL, NO_PULLBACK | `Trend ✕ Pullback ✓ Strength –` / `Trend ✕ Pullback ✕ Strength –` |
| 8 | Not enough history | NOT_EVALUABLE, NOT_EVALUABLE | `Trend (not enough history yet) Pullback (not enough history yet) Strength –` |
| 9 | Missing values | status Monitored, `l3_*` fields null, `l2_state` null | no error; the check with a missing value shows – |
| 10 | Old copy gone | render a row of each status | none of `to confirm`, `Daily`, `Weekly`, `FLATTENING`, `MACD TURNING`, `/4` appears anywhere on a row |
| 11 | Reset keeps pins | a stored queue with 2 pinned and 3 unpinned names, old statuses on all five | after the reset the same 2 names are pinned; no name keeps its old status; all 5 carry a status from the new chain |
| 12 | Reset leaves the log | the daily log before and after the reset | no existing log row is removed or changed; no column is dropped |

## Known limits (do not "fix" without asking)
- Do not add a "Qualified" or "Developing" label or badge on the row, a tooltip, or any score breakdown beyond this one line.
- Do not show the daily stoch, the L2 state tags, the MACD, or `l3_provisional`.
- Do not add colours or change the layout. The only new colour choices are the ↗ and the –. If ↗ is not distinct enough from ✓ on the live dashboard,
  Satwik will change it later.

## Definition of done
1. All three sections render the new second line from the fields; the old copy and both badges are gone; the rest of the row looks as before.
2. The fixtures pass. Report any that do not; do not adjust a fixture to make it pass.
3. The queue reset ran once, as the last step: pins kept, nothing else left from the old logic, log untouched.

---

## Build decisions (added at build time, 2026-11-30; the note above is otherwise verbatim)

**Agreed with Satwik:**
- **Log versus reset.** There is no separate daily log (see the L3 part): log values ride in the result rows. The reset
  wipes those rows; the earlier values stay in git history, which is not rewritten. **Fixture 12 and "log untouched"
  (DoD 3) are not met as written.**
- **Strength with no L3 values** shows –. (The question put to Satwik described a ticker passing Trend with under 54
  weeks; with the current config that cannot occur, since L1 needs the same 54 weeks.)
- **First re-evaluation** runs on the job's own schedule (or the dashboard's catch-up trigger). The job is not changed
  and no run is started by hand.

**Choices made without asking (tell Claude to change any):**
- **What the reset keeps.** Each row is cut to `ticker, name, sector, thesis`; errors are cleared. Dropping the rows
  entirely would also drop the company names, which the job reads back from them and re-fetches only 5 per run. So until
  its batch runs, a name shows under Other monitored as `Trend – Pullback – Strength –`, dimmed; a pinned tile shows
  status "Unknown" with its "Pinned as ..." text; the setup section starts collapsed while nothing is Qualified or
  Developing.
- **Colours.** ↗ is a neutral light slate, – a muted gray.
- **Score text.** The point values and `/5` are read from the `L3_W_*` config. A scored row with no stored score would
  show `Score –/5`.
- **Rows stored before this chain** have no pullback value in `diagnostics`, so they show – (this replaces the old
  "(awaiting re-evaluation)" text).
