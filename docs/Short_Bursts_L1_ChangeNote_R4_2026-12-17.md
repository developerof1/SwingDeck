# Short Bursts - L1 R4 change note (2026-12-17)

**Change (Satwik):** the Short Bursts Stochastic goes from (14,3,3) to **(7,3,3)** - K period 14 -> 7, smoothing unchanged.
One config value: `SB_STOCH` in `src/setups/short_bursts/gates.py`. It feeds the daily K and the weekly K/D, so both
timeframes move together. Every threshold (weekly D < 50, daily K < 50, turn rise >= 2.0, decel 0.5 / 1.0) is unchanged.
Momentum Continuation is untouched (it has its own stochastic call). This note supersedes every "Stochastic (14,3,3)"
in the earlier Short Bursts notes and the L1 spec; those stay as the historical record.

**Why:** HOOD, 2026-12-16, was MONITORED on the turn gate alone. Satwik's chart (7,3,3) showed daily K 13.71 / 4.32 / 6.43
(a +2.11 rise); the engine's (14,3,3) K was 44.49 / 32.47 / 23.44 (-9.02), so no daily turn.

**Verification (replay on Yahoo bars, not Tiingo - no key locally; the 14,3,3 run reproduced the stored row exactly):**

| HOOD, session 2026-12-16 | 14,3,3 (before) | 7,3,3 (after) |
|---|---|---|
| daily K (12/14, 12/15, 12/16) | 44.49, 32.47, 23.44 | 13.71, 4.32, 6.43 |
| daily dK now / prior, turn | -9.02 / -12.02, none | +2.11 / -9.39, rise |
| weekly K (3 completed weeks), turn | 5.13, 7.58, 10.35, rise | 6.27, 10.84, 16.10, rise |
| weekly D | 7.69 | 11.07 |
| turn_ok / L1 | False / FAIL (turn) | True (both) / PASS, tier A, Path A |

Margin note: the daily rise is +2.113 against the +2.0 threshold.

**Not run / owed:** before/after counts across the universe (needs Tiingo history); L2 is unaffected (no stochastic).
**Queue reset later the same day** (Satwik, 0918612, covering R4 and the MC R5 change): all 258 tickers were re-queued with UTC night_key 2026-12-18, so rows are rebuilt as the queue drains; the dashboard mixes old and new rows until then.
The thresholds were set against (14,3,3); a 7-period stochastic is more volatile, so more names will pass the K/D and turn
gates - worth reviewing after the queue drains.
