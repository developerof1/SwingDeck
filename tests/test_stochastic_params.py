"""stochastic() has no default periods: every caller (SB_STOCH, MC_STOCH, V1_STOCH) states its own."""

import pytest

from src.data_engine import V1_STOCH, stochastic


def test_periods_are_required():
    with pytest.raises(TypeError):
        stochastic(None)


def test_v1_keeps_its_own_14_3_3():
    assert V1_STOCH == (14, 3, 3)
