"""Shared test setup. Short Bursts fetches QQQ for its market regime (src/setups/short_bursts/regime.py),
so any test that runs the registered setups would otherwise reach for Tiingo. Every test starts with
that fetch stubbed to fail (regime unknown, graded as not weak) and a clean cache; a test that needs
a regime sets `regime.fetch_prices` itself."""

import pytest

from src.providers.tiingo_provider import TiingoError
from src.setups.short_bursts import regime


def _no_qqq(ticker, start_date):
    raise TiingoError(f"{ticker}: QQQ is not fetched in tests")


@pytest.fixture(autouse=True)
def _short_bursts_regime_is_offline(monkeypatch):
    regime.reset_cache()
    monkeypatch.setattr(regime, "fetch_prices", _no_qqq)
    yield
    regime.reset_cache()
