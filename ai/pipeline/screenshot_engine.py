"""Screenshots of Yahoo Finance charts for the AI review (spec 2.2): weekly, daily, 4h and 1h, each a
1280x800 chart-only PNG with EMA 21/50/200, volume, Stochastic 7,3,3 and MACD 12,26,9.

How a chart is set up (the only way found that works on a GitHub runner): the studies are preset in
Yahoo's saved layout (`myChartLayout` in localStorage) before the page loads, the interval is picked
from Yahoo's own dropdown, and the number of candles is set through the chart engine. A PNG is written
only after the chart passes the checks below, so a wrong chart never reaches the model. There is no
retry here: a failed name is tried again by the next hourly run.

Yahoo's page is not an API. If captures start failing, suspect a change to its chart page first.

usage: python -m ai.pipeline.screenshot_engine OUTDIR TICKER[,TICKER]
"""

import json
import os
import re
import struct
import sys

from ai import contracts

CHART_URL = "https://finance.yahoo.com/chart/{symbol}"
VIEWPORT = {"width": 1586, "height": 959}  # the window size at which Yahoo's chart element is CHART_SIZE
CHART_SIZE = (1280, 800)

# Watchlist symbol -> Yahoo symbol. RUT follows the Tiingo override (src/providers/tiingo_provider.py):
# the screen evaluates it on IWM, so the review looks at the same series (and the index has no volume).
YAHOO_SYMBOL_OVERRIDES = {"RUT": "IWM"}

# (periodicity, interval, timeUnit) as Yahoo's layout stores them, and the label in its interval dropdown.
INTERVALS = {
    "weekly": ((1, "week", None), "1 week"),
    "daily": ((1, "day", None), "1 day"),
    "4h": ((4, 60, "minute"), "4 hours"),
    "1h": ((2, 30, "minute"), "1 hour"),
}
PRESET_TIMEFRAME = "daily"  # the page loads on this one; the others are picked from the dropdown

EMAS = ((21, "#00bcd4"), (50, "#8d5524"), (200, "#ff0000"))  # period, line color: turquoise, brown, red
SHOT_TRIES = 2  # per chart, inside one run
ZWNJ = "\u200c"  # ChartIQ wraps study names in zero-width non-joiners

# Waits in milliseconds. The chart draws to a canvas and gives no "ready" event.
AFTER_LOAD_MS, MENU_OPEN_MS, AFTER_INTERVAL_MS, AFTER_ZOOM_MS, BEFORE_SHOT_MS = 4000, 700, 6000, 1500, 300

HIDE_CSS = ".right-rail-button, .stx_chart_controls, .stx-zoom-in, .stx-zoom-out, .stx-btn-panel {display:none !important}"

# Shows the newest `bars` candles and reports what the chart engine now holds.
ZOOM_JS = """bars => {
    const stx = [...document.querySelectorAll('*')].find(e => e.stx && e.stx.chart).stx;
    stx.setCandleWidth(stx.chart.width / bars, stx.chart);
    stx.chart.scroll = bars;
    stx.draw();
    return {
        bars: stx.chart.dataSegment.filter(Boolean).length,
        total: stx.chart.dataSet.length,
        studies: Object.keys(stx.layout.studies || {}),
    };
}"""


def _short(exc: Exception) -> str:
    return " ".join(str(exc).split())[:300]  # Playwright errors carry a long call log


def yahoo_symbol(ticker: str) -> str:
    """Yahoo writes share classes with a hyphen (BF.B -> BF-B)."""
    return YAHOO_SYMBOL_OVERRIDES.get(ticker) or re.sub(r"\.([A-Z])$", r"-\1", ticker)


def _study(name: str, label: str | None, inputs: dict, outputs: dict, *, on_price: bool = False, extra=None):
    """One entry of the layout's `studies`. A study that is not `on_price` gets a panel of its own."""
    key = f"{ZWNJ}{name}{ZWNJ} ({label})" if label else f"{ZWNJ}{name}{ZWNJ}"
    return key, {
        "type": name,
        "inputs": {**inputs, "id": key, "display": key},
        "outputs": outputs,
        "panel": "chart" if on_price else key,
        "parameters": {"chartName": "chart", "editMode": True, **(extra or {})},
        "disabled": False,
    }


def studies() -> dict:
    emas = [
        _study(
            "ma", f"{period},ema,0", {"Period": period, "Field": "field", "Type": "exponential", "Offset": 0},
            {"MA": color}, on_price=True,
        )
        for period, color in EMAS
    ]
    return dict([
        _study(
            "vol undr", None, {"Series": "series"},
            {"Up Volume": "#0dbd6eee", "Down Volume": "#ff5547ee"}, on_price=True,
        ),
        *emas,
        _study(
            "macd", "12,26,9", {"Fast MA Period": 12, "Slow MA Period": 26, "Signal Period": 9},
            {"MACD": "auto", "Signal": "#FF0000", "Increasing Bar": "#00DD00", "Decreasing Bar": "#FF0000"},
        ),
        _study(
            "Stochastics", "7,y,3,3",
            {"Field": "field", "%K Periods": 7, "Fast": False, "%K Smoothing Periods": 3, "%D Periods": 3},
            {"%K": "auto", "%D": "#FF0000"},
            extra={
                "studyOverZonesEnabled": True,
                "studyOverBoughtValue": 80, "studyOverBoughtColor": "auto",
                "studyOverSoldValue": 20, "studyOverSoldColor": "auto",
            },
        ),
    ])


def chart_layout(symbol: str) -> dict:
    """The saved layout Yahoo's chart page starts from."""
    periodicity, interval, unit = INTERVALS[PRESET_TIMEFRAME][0]
    chart_studies = studies()
    lower = [key for key, study in chart_studies.items() if study["panel"] == key]
    panels = {
        "chart": {
            "percent": 0.62, "display": symbol, "chartName": "chart", "index": 0,
            "yAxis": {"name": "chart", "position": None},
            "yaxisLHS": [], "yaxisRHS": ["chart", f"{ZWNJ}vol undr{ZWNJ}"],
        }
    }
    for index, key in enumerate(lower, 1):
        panels[key] = {
            "percent": 0.38 / len(lower), "display": key, "chartName": "chart", "index": index,
            "yAxis": {"name": key, "position": None}, "yaxisLHS": [], "yaxisRHS": [key],
        }
    return {
        "interval": interval, "periodicity": periodicity, "timeUnit": unit, "candleWidth": 8,
        "volumeUnderlay": True, "adj": True, "crosshair": False, "chartType": "candle", "extended": False,
        "marketSessions": {}, "aggregationType": "ohlc", "chartScale": "linear",
        "studies": chart_studies, "panels": panels, "setSpan": {},
        "symbols": [{
            "symbol": symbol,
            "symbolObject": {"symbol": symbol, "quoteType": "EQUITY", "exchangeTimeZone": "America/New_York"},
            "periodicity": periodicity, "interval": interval, "timeUnit": unit, "setSpan": {},
        }],
        "range": {}, "dontSaveRangeToLayout": True,
        "headsUp": {"static": True, "dynamic": False, "floating": False},
    }


def verify_chart(timeframe: str, wanted_bars: int, saved_layout: dict, window: dict) -> None:
    """Raises ValueError unless the chart is on the right interval, has every study and shows the
    wanted number of candles (all it has, for a recent listing)."""
    expected = list(INTERVALS[timeframe][0][:2])
    actual = [saved_layout.get("periodicity"), saved_layout.get("interval")]
    if actual != expected:
        raise ValueError(f"interval is {actual}, wanted {expected}")
    loaded = {key.replace(ZWNJ, "") for key in window["studies"]}
    missing = sorted({key.replace(ZWNJ, "") for key in studies()} - loaded)
    if missing:
        raise ValueError(f"studies missing from the chart: {', '.join(missing)}")
    if window["total"] < 1:
        raise ValueError("chart has no candles")
    want = min(wanted_bars, window["total"])
    if window["bars"] != want:
        raise ValueError(f"window shows {window['bars']} candles, wanted {want}")


def verify_png(png: bytes) -> None:
    """Raises ValueError unless the image is CHART_SIZE (width and height sit at bytes 16-24 of a PNG)."""
    size = struct.unpack(">II", png[16:24])
    if size != CHART_SIZE:
        raise ValueError(f"chart size {size[0]}x{size[1]}, wanted {CHART_SIZE[0]}x{CHART_SIZE[1]}")


class ScreenshotEngine:
    """Owns the Playwright browser. Use as a context manager, one for all the names in a run. A chart
    that fails is tried once more, and a browser that has died (a heavy chart page can crash it) is
    replaced, so one bad chart cannot take the rest of the run with it."""

    def __init__(self, bars: dict[str, int]):
        """`bars`: candles shown per timeframe (config key `bars`)."""
        self._bars = {timeframe: int(bars[timeframe]) for timeframe in contracts.TIMEFRAMES}
        self._playwright = None
        self._browser = None
        self._open = False

    def _start(self) -> None:
        from playwright.sync_api import sync_playwright  # here so the module imports without Playwright

        self._playwright = sync_playwright().start()
        try:
            self._browser = self._playwright.chromium.launch(headless=True)
        except BaseException:
            self._playwright.stop()
            self._playwright = None
            raise

    def _stop(self) -> None:
        """Closing a browser that has crashed raises; that must not fail a run whose work is done."""
        for owner, method in ((self._browser, "close"), (self._playwright, "stop")):
            if owner is not None:
                try:
                    getattr(owner, method)()
                except Exception as exc:  # noqa: BLE001
                    print(f"Browser {method} failed: {type(exc).__name__}")
        self._browser = self._playwright = None

    def __enter__(self) -> "ScreenshotEngine":
        self._start()
        self._open = True
        return self

    def __exit__(self, *exc) -> None:
        self._open = False
        self._stop()

    def capture(self, ticker: str, out_dir: str) -> dict[str, str]:
        """{timeframe: PNG path} for all of contracts.TIMEFRAMES, written into `out_dir`. Raises
        contracts.ScreenshotError at the first timeframe that cannot be captured correctly."""
        if not self._open:
            raise RuntimeError("ScreenshotEngine must be used as a context manager")
        paths = {}
        for timeframe in contracts.TIMEFRAMES:
            try:
                png = self._shoot_retrying(yahoo_symbol(ticker), timeframe)
                os.makedirs(out_dir, exist_ok=True)
                path = os.path.join(out_dir, f"{ticker}_{timeframe}.png")
                with open(path, "wb") as f:
                    f.write(png)
            except Exception as exc:
                raise contracts.ScreenshotError(f"{ticker} {timeframe}: {_short(exc)}") from exc
            paths[timeframe] = path
        return paths

    def _shoot_retrying(self, symbol: str, timeframe: str) -> bytes:
        for attempt in range(1, SHOT_TRIES + 1):
            try:
                if self._browser is None or not self._browser.is_connected():
                    self._stop()
                    self._start()
                return self._shoot(symbol, timeframe)
            except Exception as exc:
                if attempt == SHOT_TRIES:
                    raise
                print(f"{symbol} {timeframe}: try {attempt} failed ({_short(exc)}); trying again")

    def _shoot(self, symbol: str, timeframe: str) -> bytes:
        """One verified chart image, from a fresh browser context so no layout carries over."""
        context = self._browser.new_context(viewport=VIEWPORT, locale="en-US", timezone_id="America/New_York")
        try:
            layout = json.dumps(json.dumps(chart_layout(symbol)))  # a JS string literal holding the JSON
            context.add_init_script(
                f"if (location.hostname === 'finance.yahoo.com') localStorage.setItem('myChartLayout', {layout});"
            )
            page = context.new_page()
            response = page.goto(CHART_URL.format(symbol=symbol), wait_until="domcontentloaded", timeout=60000)
            if response is not None and response.status >= 400:
                raise ValueError(f"Yahoo returned HTTP {response.status}")
            page.wait_for_selector("button[aria-label='Chart Type Selector']", timeout=30000)
            page.wait_for_timeout(AFTER_LOAD_MS)

            interval_button = re.compile(r"^\s*\d+ (min|mins|hour|hours|day|week|month|months)\s*$")
            page.locator("button").filter(has_text=interval_button).first.click(timeout=10000)
            page.wait_for_timeout(MENU_OPEN_MS)
            page.get_by_text(INTERVALS[timeframe][1], exact=True).last.click(timeout=8000)
            page.wait_for_timeout(AFTER_INTERVAL_MS)

            page.add_style_tag(content=HIDE_CSS)
            page.evaluate(ZOOM_JS, self._bars[timeframe])
            page.wait_for_timeout(AFTER_ZOOM_MS)
            window = page.evaluate(ZOOM_JS, self._bars[timeframe])  # re-read after Yahoo has redrawn
            page.mouse.move(0, 0)  # no crosshair or hover box in the picture
            page.wait_for_timeout(BEFORE_SHOT_MS)

            saved = json.loads(page.evaluate("localStorage.getItem('myChartLayout')") or "{}")
            verify_chart(timeframe, self._bars[timeframe], saved, window)
            if page.get_by_text("This chart is not available").is_visible():
                raise ValueError("Yahoo shows 'This chart is not available'")
            png = page.locator("div.chartContainer").screenshot()
            verify_png(png)
            return png
        finally:
            context.close()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m ai.pipeline.screenshot_engine OUTDIR TICKER[,TICKER]", file=sys.stderr)
        return 2
    out_dir, tickers = argv[0], [t.strip().upper() for t in argv[1].split(",") if t.strip()]
    failed = 0
    with ScreenshotEngine(contracts.load_config()["bars"]) as engine:
        for ticker in tickers:
            try:
                for path in engine.capture(ticker, out_dir).values():
                    print(path)
            except contracts.ScreenshotError as exc:
                failed += 1
                print(f"FAILED {exc}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
