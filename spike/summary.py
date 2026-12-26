"""Stage 1A spike (throwaway): pass/fail per capture, printed as one GitHub annotation."""
import json, os, re, sys

def ema(xs, n):
    if len(xs) < n:
        return None
    v = sum(xs[:n]) / n
    for x in xs[n:]:
        v += (x - v) * 2 / (n + 1)
    return v

def check(r, out):
    problems = [] if r["ok"] else [r.get("error", "failed")[:120].replace("\n", " ")]
    text = r.get("text", "")
    for label in ("ma (21,ema,0)", "ma (50,ema,0)", "ma (200,ema,0)", "macd (12,26,9)", "Stochastics (7,y,3,3)", "vol undr"):
        if r["ok"] and label not in text:
            problems.append("missing " + label)
    if r["ok"] and r["tf"] in ("daily", "weekly"):
        feed = "1d" if r["tf"] == "daily" else "1wk"
        feeds = json.load(open(os.path.join(out, f"{r['ticker']}_{r['tf']}_feeds.json")))
        closes = [c for c in [f for f in feeds if f.get("interval") == feed][-1]["close"] if c is not None]
        if feed == "1wk":
            closes = closes[:-1]  # Yahoo repeats the current week as an extra last entry
        for n in (21, 50, 200):
            m = re.search(rf"ma \({n},ema,0\)\s+([\d.]+)", text)
            want = ema(closes, n)
            if m and want and abs(float(m.group(1)) - want) > 0.1:
                problems.append(f"EMA{n} chart {m.group(1)} vs calc {want:.2f}")
    return problems

if __name__ == "__main__":
    out, path = sys.argv[1], sys.argv[2]
    records = [json.loads(line) for line in open(path, encoding="utf-8")]
    lines, passed, first_try, codes = [], 0, 0, {}
    for r in records:
        problems = check(r, out)
        passed += not problems
        retried = "first_error" in r
        first_try += not problems and not retried
        for e in r.get("first_http_errors", []) + r.get("http_errors", []):
            codes[e] = codes.get(e, 0) + 1
        lines.append(f"{r['ticker']} {r['tf']} {'PASS' if not problems else 'FAIL ' + '; '.join(problems)}"
                     f" bars={r.get('window', {}).get('bars')} {r['secs']}s http={r.get('status')}"
                     + (f" | RETRIED, first: {r['first_error'][:70]}".replace("\n", " ") if retried else ""))
    body = "%0A".join(lines)
    print(f"::notice title=spike first try {first_try}/{len(records)}, after retry {passed}/{len(records)}::{body}")
    top = sorted(codes.items(), key=lambda kv: -kv[1])[:12]
    print("::notice title=yahoo http errors::" + ("%0A".join(f"{n}x {e}" for e, n in top) or "none"))
    sys.exit(0 if passed == len(records) == 20 else 1)
