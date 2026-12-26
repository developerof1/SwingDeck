"""Stage 1A spike (throwaway): capture Yahoo/ChartIQ charts with a preset layout.
usage: python capture.py OUTDIR TICKER[,TICKER] [TF[,TF]]"""
import json, re, sys, time, os
from playwright.sync_api import sync_playwright

Z = "\u200c"  # ChartIQ wraps study names in zero-width non-joiners
TIMEFRAMES = {  # periodicity, interval, timeUnit
    "weekly": (1, "week", None), "daily": (1, "day", None),
    "4h": (4, 60, "minute"), "1h": (2, 30, "minute")}
CANDLE_WIDTH = 8
BARS = {"weekly": 104, "daily": 63, "4h": 126, "1h": 105}  # candles shown per timeframe
ZOOM_JS = """bars => {
    const stx = [...document.querySelectorAll('*')].find(e => e.stx && e.stx.chart).stx;
    stx.setCandleWidth(stx.chart.width / bars, stx.chart);
    stx.chart.scroll = bars;
    stx.draw();
    const seg = stx.chart.dataSegment.filter(Boolean);
    const day = d => d.DT.toISOString().slice(0, 10);
    return {bars: seg.length, total: stx.chart.dataSet.length, from: day(seg[0]), to: day(seg[seg.length - 1])};
}"""
MENU = {"weekly": "1 week", "daily": "1 day", "4h": "4 hours", "1h": "1 hour"}
EXPECTED = {"weekly": [1, "week"], "daily": [1, "day"], "4h": [4, 60], "1h": [2, 30]}

def study(name, label, type_, inputs, outputs, panel=None, extra=None):
    key = f"{Z}{name}{Z} ({label})" if label else f"{Z}{name}{Z}"
    return key, {"type": type_, "inputs": {**inputs, "id": key, "display": key}, "outputs": outputs,
                 "panel": panel or key, "parameters": {"chartName": "chart", "editMode": True, **(extra or {})},
                 "disabled": False}

def layout(ticker, tf):
    periodicity, interval, unit = TIMEFRAMES["daily"]
    studies = dict([
        study("vol undr", None, "vol undr", {"Series": "series"},
              {"Up Volume": "#0dbd6eee", "Down Volume": "#ff5547ee"}, panel="chart"),
        *[study("ma", f"{n},ema,0", "ma", {"Period": n, "Field": "field", "Type": "exponential", "Offset": 0},
                {"MA": color}, panel="chart") for n, color in ((21, "#1f77ff"), (50, "#ff9900"), (200, "#8e24aa"))],
        study("macd", "12,26,9", "macd", {"Fast MA Period": 12, "Slow MA Period": 26, "Signal Period": 9},
              {"MACD": "auto", "Signal": "#FF0000", "Increasing Bar": "#00DD00", "Decreasing Bar": "#FF0000"}),
        study("Stochastics", "7,y,3,3", "Stochastics",
              {"Field": "field", "%K Periods": 7, "Fast": False, "%K Smoothing Periods": 3, "%D Periods": 3},
              {"%K": "auto", "%D": "#FF0000"}, extra={"studyOverZonesEnabled": True, "studyOverBoughtValue": 80,
              "studyOverBoughtColor": "auto", "studyOverSoldValue": 20, "studyOverSoldColor": "auto"}),
    ])
    panels, lower = {}, [k for k, s in studies.items() if s["panel"] == k]
    panels["chart"] = {"percent": 0.62, "display": ticker, "chartName": "chart", "index": 0,
                       "yAxis": {"name": "chart", "position": None}, "yaxisLHS": [],
                       "yaxisRHS": ["chart", f"{Z}vol undr{Z}"]}
    for i, k in enumerate(lower, 1):
        panels[k] = {"percent": 0.38 / len(lower), "display": k, "chartName": "chart", "index": i,
                     "yAxis": {"name": k, "position": None}, "yaxisLHS": [], "yaxisRHS": [k]}
    return {"interval": interval, "periodicity": periodicity, "timeUnit": unit, "candleWidth": CANDLE_WIDTH,
            "volumeUnderlay": True, "adj": True, "crosshair": False, "chartType": "candle", "extended": False,
            "marketSessions": {}, "aggregationType": "ohlc", "chartScale": "linear", "studies": studies,
            "panels": panels, "setSpan": {},
            "symbols": [{"symbol": ticker, "symbolObject": {"symbol": ticker, "quoteType": "EQUITY",
                         "exchangeTimeZone": "America/New_York"}, "periodicity": periodicity, "interval": interval,
                         "timeUnit": unit, "setSpan": {}}], "range": {}, "dontSaveRangeToLayout": True,
            "headsUp": {"static": True, "dynamic": False, "floating": False}}

def capture(browser, ticker, tf, out):
    t = time.time()
    rec = {"ticker": ticker, "tf": tf, "ok": False}
    ctx = browser.new_context(viewport={"width": 1586, "height": 959}, locale="en-US", timezone_id="America/New_York")
    try:
        value = json.dumps(json.dumps(layout(ticker, tf)))
        ctx.add_init_script(f"if (location.hostname==='finance.yahoo.com') localStorage.setItem('myChartLayout', {value});")
        page = ctx.new_page()
        statuses = []
        errors = []
        page.on("response", lambda r: errors.append(f"{r.status} {r.url.split('?')[0][8:90]}")
                if r.status >= 400 and "yahoo" in r.url.split("/")[2] else None)
        page.on("response", lambda r: statuses.append((r.status, r.url)) if r.status in (401, 403, 429) and "yahoo" in r.url else None)
        r = page.goto(f"https://finance.yahoo.com/chart/{ticker}", wait_until="domcontentloaded", timeout=60000)
        rec["status"] = r.status
        rec["landed"] = page.url
        page.wait_for_selector("button[aria-label='Chart Type Selector']", timeout=30000)
        feeds = []
        def feed(resp):
            if "/v8/finance/chart/" in resp.url:
                try:
                    res = resp.json()["chart"]["result"][0]
                    q = dict(x.split("=", 1) for x in resp.url.split("?", 1)[1].split("&") if "=" in x)
                    ts = res.get("timestamp") or []
                    feeds.append({"interval": q.get("interval"), "bars": len(ts), "from": ts[0] if ts else None,
                                  "to": ts[-1] if ts else None, "close": res["indicators"]["quote"][0].get("close")})
                except Exception as exc:
                    feeds.append({"error": str(exc)[:100]})
        page.on("response", feed)
        page.wait_for_timeout(4000)
        page.locator("button").filter(has_text=re.compile(r"^\s*\d+ (min|mins|hour|hours|day|week|month|months)\s*$")).first.click(timeout=10000)
        page.wait_for_timeout(700)
        page.get_by_text(MENU[tf], exact=True).last.click(timeout=8000)
        page.wait_for_timeout(6000)
        saved = json.loads(page.evaluate("localStorage.getItem('myChartLayout')") or "{}")
        rec["studies"] = sorted(k.replace(Z, "") for k in saved.get("studies", {}))
        rec["saved_interval"] = [saved.get("periodicity"), saved.get("interval")]
        rec["elements"] = page.evaluate("""() => [...document.querySelectorAll('canvas, [class*=chartContainer], [class*=stx], .chartArea, [data-testid*=chart]')]
            .map(e => { const b = e.getBoundingClientRect(); return [e.tagName, (e.className||'').toString().slice(0,60), e.getAttribute('data-testid'), Math.round(b.x), Math.round(b.y), Math.round(b.width), Math.round(b.height)] })
            .filter(a => a[5] > 500 && a[6] > 300)""")
        page.add_style_tag(content=".right-rail-button, .stx_chart_controls, .stx-zoom-in, .stx-zoom-out, .stx-btn-panel {display:none !important}")
        if BARS:
            page.evaluate(ZOOM_JS, BARS[tf])
            page.wait_for_timeout(1500)
            rec["window"] = page.evaluate(ZOOM_JS, BARS[tf])  # re-read after Yahoo has redrawn
            want = min(BARS[tf], rec["window"]["total"])  # a recent listing has fewer candles than the window
            if rec["window"]["bars"] != want:
                raise RuntimeError(f"window shows {rec['window']['bars']} candles, wanted {want}")
        page.mouse.move(0, 0)
        page.wait_for_timeout(300)
        chart = page.locator("div.chartContainer")
        box = chart.bounding_box()
        rec["size"] = [round(box["width"]), round(box["height"])]
        rec["text"] = " ".join(chart.inner_text().split())[:600].replace(Z, "")
        chart.screenshot(path=os.path.join(out, f"{ticker}_{tf}.png"))
        json.dump(feeds, open(os.path.join(out, f"{ticker}_{tf}_feeds.json"), "w"))
        rec["feeds"] = [[f.get("interval"), f.get("bars"), f.get("from")] for f in feeds]
        saved = json.loads(page.evaluate("localStorage.getItem('myChartLayout')") or "{}")
        rec["saved_interval"] = [saved.get("periodicity"), saved.get("interval")]
        if rec["saved_interval"] != EXPECTED[tf]:
            raise RuntimeError(f"interval is {rec['saved_interval']}, wanted {EXPECTED[tf]}")
        if rec["size"] != [1280, 800]:
            raise RuntimeError(f"chart size {rec['size']}")
        if page.get_by_text("This chart is not available").is_visible():
            raise RuntimeError("Yahoo shows 'This chart is not available'")
        rec["blocked"] = statuses[:5]
        rec["ok"] = True
    except Exception as e:
        rec["error"] = str(e)[:300]
        try:
            page.screenshot(path=os.path.join(out, f"{ticker}_{tf}_fail.png"))
        except Exception:
            pass
    finally:
        rec["http_errors"] = errors[:8]
        ctx.close()
    rec["secs"] = round(time.time() - t, 1)
    return rec

if __name__ == "__main__":
    out, tickers = sys.argv[1], sys.argv[2].split(",")
    tfs = sys.argv[3].split(",") if len(sys.argv) > 3 else list(TIMEFRAMES)
    os.makedirs(out, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for ticker in tickers:
            for tf in tfs:
                rec = capture(browser, ticker, tf, out)
                if not rec["ok"]:  # one retry in a fresh browser; the first outcome stays on the record
                    first = rec
                    time.sleep(20)
                    fresh = p.chromium.launch(headless=True)
                    rec = capture(fresh, ticker, tf, out)
                    fresh.close()
                    rec["first_error"] = first.get("error", "")[:120]
                    rec["first_http_errors"] = first.get("http_errors", [])
                print(json.dumps(rec, ensure_ascii=True), flush=True)
        browser.close()
