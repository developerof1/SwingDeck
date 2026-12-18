"""stochastic() has no default periods: every caller (SB_STOCH, MC_STOCH) states its own."""

import pytest

from src.data_engine import stochastic


def test_periods_are_required():
    with pytest.raises(TypeError):
        stochastic(None)
