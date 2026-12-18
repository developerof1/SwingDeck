"""R5 (2026-12-17): one MC_STOCH for the monthly, weekly and daily stochastic."""

from src.setups.momentum_continuation import gates


def test_mc_stoch_is_7_3_3():
    assert gates.MC_STOCH == (7, 3, 3)


def test_the_three_old_constants_are_gone():
    for name in ("L1_R1_MONTHLY_STOCH", "WEEKLY_STOCH", "DAILY_STOCH"):
        assert not hasattr(gates, name)
