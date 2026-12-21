"""R4 (2026-12-17): Short Bursts Stochastic is (7,3,3). HOOD's 2026-12-16 K values are the note's fixture."""

from src.setups.short_bursts.gates import SB_STOCH_D_SMOOTH, SB_STOCH_DAILY_PERIOD, SB_STOCH_K_SMOOTH
from src.setups.short_bursts.rules_engine import turn_fields


def test_daily_stoch_config_is_7_3_3():
    # (the weekly period went back to 14 in L1L2 R4, 2026-12-20: see test_short_bursts_l1l2_r4.py)
    assert (SB_STOCH_DAILY_PERIOD, SB_STOCH_K_SMOOTH, SB_STOCH_D_SMOOTH) == (7, 3, 3)


def test_hood_7_3_3_turns_on_both_timeframes():
    t = turn_fields(6.434, 4.32, 13.708, 16.102, 10.84, 6.266)
    assert t["sb_daily_turn_type"] == "rise" and t["sb_weekly_turn_type"] == "rise"
    assert t["sb_turn_ok"] is True and t["sb_turn_source"] == "both"


def test_hood_14_3_3_had_no_daily_turn():
    t = turn_fields(23.443, 32.466, 44.49, 10.349, 7.576, 5.135)
    assert t["sb_daily_turn_type"] == "none" and t["sb_weekly_turn_type"] == "rise"
    assert t["sb_turn_ok"] is False
