"""The screenshot engine without a browser or the network: the preset layout, the symbol mapping, the
checks a chart must pass, and the capture flow against a fake page."""

import json
import struct
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from ai import contracts
from ai.pipeline import screenshot_engine as se
from src.providers.tiingo_provider import TIINGO_SYMBOL_OVERRIDES

ROOT = Path(__file__).resolve().parents[1]
BARS = {"weekly": 104, "daily": 63, "4h": 126, "1h": 105}
STUDY_NAMES = [
    "vol undr", "ma (21,ema,0)", "ma (50,ema,0)", "ma (200,ema,0)", "macd (12,26,9)", "Stochastics (7,y,3,3)",
]


def png(width=1280, height=800):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height)


def saved(timeframe):
    periodicity, interval, _ = se.INTERVALS[timeframe][0]
    return {"periodicity": periodicity, "interval": interval}


def window(bars=63, total=500, without=()):
    return {"bars": bars, "total": total, "studies": [k for k in se.studies() if k.replace(se.ZWNJ, "") not in without]}


# --- symbols and layout ----------------------------------------------------------------------


@pytest.mark.parametrize("ticker, symbol", [
    ("NVDA", "NVDA"), ("BF.B", "BF-B"), ("BRK.B", "BRK-B"), ("BRK-B", "BRK-B"), ("RUT", "IWM"),
])
def test_yahoo_symbol(ticker, symbol):
    assert se.yahoo_symbol(ticker) == symbol


def test_every_watchlist_ticker_maps_to_a_url_safe_symbol():
    tickers = {
        entry["ticker"]
        for path in (ROOT / "watchlists").glob("*.json")
        for entry in json.loads(path.read_text(encoding="utf-8"))["tickers"]
    }
    assert tickers
    assert [t for t in tickers if not se.yahoo_symbol(t).replace("-", "").isalnum()] == []


def test_symbol_overrides_match_the_series_the_screen_evaluates():
    for ticker, symbol in TIINGO_SYMBOL_OVERRIDES.items():
        assert se.yahoo_symbol(ticker) == symbol


def test_layout_presets_every_overlay():
    layout = se.chart_layout("NVDA")
    studies = {key.replace(se.ZWNJ, ""): study for key, study in layout["studies"].items()}
    assert list(studies) == STUDY_NAMES
    for period in (21, 50, 200):
        inputs = studies[f"ma ({period},ema,0)"]["inputs"]
        assert (inputs["Period"], inputs["Type"]) == (period, "exponential")
    stochastic = studies["Stochastics (7,y,3,3)"]["inputs"]
    assert [stochastic[k] for k in ("%K Periods", "%K Smoothing Periods", "%D Periods")] == [7, 3, 3]
    macd = studies["macd (12,26,9)"]["inputs"]
    assert [macd[k] for k in ("Fast MA Period", "Slow MA Period", "Signal Period")] == [12, 26, 9]
    # volume and the EMAs sit on the price panel; MACD and stochastic each have their own below it
    assert [k.replace(se.ZWNJ, "") for k in layout["panels"]] == ["chart", "macd (12,26,9)", "Stochastics (7,y,3,3)"]
    assert layout["chartType"] == "candle"
    assert layout["symbols"][0]["symbol"] == "NVDA"


# --- what a chart must pass ------------------------------------------------------------------


@pytest.mark.parametrize("timeframe", contracts.TIMEFRAMES)
def test_a_correct_chart_passes(timeframe):
    se.verify_chart(timeframe, BARS[timeframe], saved(timeframe), window(BARS[timeframe]))


def test_a_recent_listing_may_show_all_the_candles_it_has():
    se.verify_chart("weekly", 104, saved("weekly"), window(bars=30, total=30))


@pytest.mark.parametrize("layout, chart, message", [
    (saved("daily"), window(104), "interval is"),
    ({}, window(104), "interval is"),
    (saved("weekly"), window(104, without=("ma (200,ema,0)",)), r"studies missing.*ma \(200,ema,0\)"),
    (saved("weekly"), window(bars=0, total=0), "no candles"),
    (saved("weekly"), window(bars=80), "shows 80 candles, wanted 104"),
])
def test_a_wrong_chart_is_rejected(layout, chart, message):
    with pytest.raises(ValueError, match=message):
        se.verify_chart("weekly", 104, layout, chart)


def test_image_size():
    se.verify_png(png())
    with pytest.raises(ValueError, match="1280x741"):
        se.verify_png(png(height=741))


# --- the capture flow ------------------------------------------------------------------------


class FakeBrowser:
    """A page that behaves like Yahoo's for the calls the engine makes. `broken` is a timeframe whose
    chart loses candles."""

    def __init__(self, broken=None, unavailable=False, image=None):
        self.broken, self.unavailable, self.image = broken, unavailable, image or png()
        self.contexts, self.urls, self.picked = [], [], []

    def is_connected(self):
        return True

    def close(self):
        pass

    def new_context(self, **kwargs):
        context, page = MagicMock(), MagicMock()
        context.new_page.return_value = page
        state = {"timeframe": se.PRESET_TIMEFRAME}
        labels = {label: timeframe for timeframe, (_, label) in se.INTERVALS.items()}

        def get_by_text(text, exact=False):
            found = MagicMock()
            if text in labels:
                state["timeframe"] = labels[text]
                self.picked.append(text)
            found.is_visible.return_value = self.unavailable
            return found

        def evaluate(script, arg=None):
            if script == se.ZOOM_JS:
                return window(bars=arg - 1 if state["timeframe"] == self.broken else arg)
            return json.dumps(saved(state["timeframe"]))

        def goto(url, **kwargs):
            self.urls.append(url)
            return types.SimpleNamespace(status=200)

        page.goto.side_effect = goto
        page.get_by_text.side_effect = get_by_text
        page.evaluate.side_effect = evaluate
        page.locator.return_value.screenshot.return_value = self.image
        self.contexts.append(context)
        return context


def engine_with(browser):
    engine = se.ScreenshotEngine(BARS)
    engine._browser, engine._open = browser, True
    return engine


def test_capture_returns_the_four_charts_in_order(tmp_path):
    browser = FakeBrowser()
    out = tmp_path / "shots"
    paths = engine_with(browser).capture("BF.B", str(out))
    assert list(paths) == list(contracts.TIMEFRAMES)
    assert [Path(p).name for p in paths.values()] == [f"BF.B_{t}.png" for t in contracts.TIMEFRAMES]
    assert all(Path(p).parent == out and Path(p).read_bytes() == png() for p in paths.values())
    assert browser.urls == ["https://finance.yahoo.com/chart/BF-B"] * 4
    assert browser.picked == ["1 week", "1 day", "4 hours", "1 hour"]
    assert all(context.close.called for context in browser.contexts)


def test_a_failed_chart_is_tried_once_more_then_raises(tmp_path):
    browser = FakeBrowser(broken="4h")
    with pytest.raises(contracts.ScreenshotError, match="NVDA 4h: window shows 125 candles, wanted 126"):
        engine_with(browser).capture("NVDA", str(tmp_path))
    assert len(browser.contexts) == 4  # weekly, daily, two tries at 4h; 1h is not attempted
    assert all(context.close.called for context in browser.contexts)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["NVDA_daily.png", "NVDA_weekly.png"]


@pytest.mark.parametrize("browser, message", [
    (FakeBrowser(unavailable=True), "This chart is not available"),
    (FakeBrowser(image=png(width=900)), "chart size 900x800"),
])
def test_a_chart_that_is_not_right_is_never_written(tmp_path, browser, message):
    with pytest.raises(contracts.ScreenshotError, match=message):
        engine_with(browser).capture("NVDA", str(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_browser_errors_become_a_short_screenshot_error(tmp_path):
    browser = MagicMock()
    browser.new_context.side_effect = TimeoutError("Timeout 30000ms exceeded.\nCall log:\n" + "waiting\n" * 200)
    with pytest.raises(contracts.ScreenshotError, match="NVDA weekly: Timeout 30000ms exceeded. Call log:") as caught:
        engine_with(browser).capture("NVDA", str(tmp_path))
    assert len(str(caught.value)) < 350 and "\n" not in str(caught.value)


def test_a_chart_that_fails_once_is_captured_on_the_second_try(tmp_path):
    browser = FakeBrowser()
    real, calls = browser.new_context, []

    def flaky(**kwargs):
        calls.append(1)
        if len(calls) == 4:  # the first try at the 1h chart
            raise TimeoutError("Target crashed")
        return real(**kwargs)

    browser.new_context = flaky
    assert list(engine_with(browser).capture("NVDA", str(tmp_path))) == list(contracts.TIMEFRAMES)
    assert len(calls) == 5


def test_a_browser_that_has_died_is_replaced_and_its_failing_close_is_ignored(tmp_path, monkeypatch):
    dead = MagicMock()
    dead.is_connected.return_value = False
    dead.close.side_effect = RuntimeError("Connection closed while reading from the driver")
    engine = engine_with(dead)
    fresh = FakeBrowser()
    monkeypatch.setattr(engine, "_start", lambda: setattr(engine, "_browser", fresh))
    assert len(engine.capture("NVDA", str(tmp_path))) == 4
    assert len(fresh.contexts) == 4 and not dead.new_context.called


def test_capture_needs_the_context_manager(tmp_path):
    with pytest.raises(RuntimeError, match="context manager"):
        se.ScreenshotEngine(BARS).capture("NVDA", str(tmp_path))


def test_every_timeframe_needs_a_candle_count():
    with pytest.raises(KeyError):
        se.ScreenshotEngine({"weekly": 104})


def test_the_engine_owns_the_browser(monkeypatch):
    playwright = MagicMock()
    sync_api = types.SimpleNamespace(sync_playwright=lambda: types.SimpleNamespace(start=lambda: playwright))
    monkeypatch.setitem(sys.modules, "playwright", types.SimpleNamespace(sync_api=sync_api))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sync_api)
    with se.ScreenshotEngine(BARS):
        playwright.chromium.launch.assert_called_once_with(headless=True)
        assert not playwright.stop.called
    playwright.chromium.launch.return_value.close.assert_called_once()
    playwright.stop.assert_called_once()


def test_importing_the_module_does_not_load_playwright():
    code = "import sys, ai.pipeline.screenshot_engine; assert 'playwright' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)
