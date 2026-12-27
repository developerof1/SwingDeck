Return your assessment as a single JSON object. No markdown fencing,
no commentary outside the JSON.

{
  "ticker": "SYMBOL",
  "verdict": "YES or NO",
  "confidence": "high / medium / low",
  "attention": true or false,
  "turn_stage": "one of: oversold_no_decel | decelerating | converging | hooked | crossed",
  "exhaustion_signals": {
    "volume": "declining on down moves / no change / increasing",
    "candle_structure": "one-line read",
    "range": "compressing / stable / expanding",
    "macd": "histogram decelerating / flattening / expanding; lines converging / crossed",
    "divergence": "bullish divergence on [timeframe] [indicator] / none"
  },
  "strongest_signal": "which timeframe and pattern drove the verdict",
  "rationale": "2-3 sentences: what you see across the timeframes",
  "timeframe_reads": {
    "weekly": "one-line context read",
    "daily": "one-line context read",
    "4h": "one-line primary read",
    "1h": "one-line supporting read"
  }
}

What each turn_stage means, using the stochastic K and D lines:
- oversold_no_decel: K and D low and still falling fast
- decelerating: still falling, but more slowly
- converging: K closing in on D from below, not yet turned up
- hooked: K has turned up but is still below D
- crossed: K has crossed above D

When to set attention to true:
- YES verdict with high confidence (strong, clean setup worth reviewing promptly)
- NO verdict where the rejection is borderline — signals are mixed and
  the user may disagree with your read
- Any case where you see something unusual that doesn't fit the normal
  pattern (e.g., bullish divergence on multiple timeframes simultaneously)

When attention is false:
- Clear-cut YES or NO where the chart is unambiguous
- Low-confidence YES where the signal is too weak to act on anyway