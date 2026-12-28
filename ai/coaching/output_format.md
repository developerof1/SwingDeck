Return your assessment as a single JSON object. No markdown fencing,
no commentary outside the JSON.

{
  "ticker": "SYMBOL",
  "verdict": "YES or NO",
  "confidence": "high / medium / low",
  "attention": true or false,
  "turn_stage": "one of: oversold_no_decel | decelerating | converging | hooked | crossed",
  "exhaustion_signals": {
    "daily": "shown or not yet, then why: what in price, volume or the oscillators says so",
    "4h": "shown or not yet, then why"
  },
  "strongest_signal": "which timeframe and pattern drove the verdict",
  "rationale": "Your judgment in 3-4 short sentences. Each states a conclusion, then 'because' and what you saw, naming the chart. Cover whether the selling is finished, how far along the turn is, what stands in the way of a 5% rise, and what would change your verdict. Describe the evidence in words, with no prices or indicator values.",
  "timeframe_reads": {
    "weekly": "one-line read",
    "daily": "one-line read",
    "4h": "one-line read",
    "1h": "one-line read"
  }
}

What each turn_stage means, using the daily stochastic K and D lines:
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