# SwingDeck AI: approved amendments

Decisions that change `SwingDeck_AI_Master_SPEC.md`. Where the two disagree, this file wins.

## Build and hosting
- GitHub Actions, not Codespaces.
- The pipeline is setup-agnostic: no pipeline code names a setup. A setup is active when it is listed in
  `ai/config.yaml` and `ai/coaching/<id>/task.md` exists. Only Short Bursts is active.
- One verdict per trading session while a name stays Primed or Developing. Pending names are all such rows in
  `results/*.json` not yet reviewed for their `evaluated_session`, not only the current batch.

## Model
- Gemma 4 31B (`gemma-4-31b-it`, Google's OpenAI-compatible endpoint) is asked first. Claude Haiku 5.5
  (`claude-haiku-5-5`, Anthropic's SDK) is asked only after Gemma's first try and both retries have failed.
  Neither goes through OpenRouter. This replaces the spec's Qwen via OpenRouter and its single-provider rule.
- Both get the same prompt and images. Each record names the model that answered and, when that was Haiku,
  why Gemma did not.
- Both blocks are config (`ai/config.yaml`). Gemma requests stay at least 60 seconds apart (free limit 16K
  tokens a minute). A run starts no new name after `run_minutes`; the next hourly run takes the rest.
- The number of few-shot examples is config.
- Live since 2026-12-28 (`live_calls: true`). No call is made while it is false, or while a setup has fewer
  real labeled examples than configured. The stub folders are deleted.

## Developing names (2026-12-30)
Extends "reviews every Primed name" (spec 1, 2.6).
- Developing names are reviewed too. `groups` in `ai/config.yaml` lists the board groups reviewed, in queue
  order: all Primed names go before any Developing one.
- Each new record carries `status` (`primed`, `developing`, or `other` for a hand-run Monitored name): the
  board group when it was picked. The model is not told it.
- A verdict never changes a status. The prompt, the header badge and the star treat both groups alike.

## Header count and star (2026-12-28)
Replaces the count in spec 2.5 and what puts a verdict in the Review Queue (2.4, 2.5).
- The header badge reads `AI <n>`: the names on the board that carry an AI flag. It adds a star and a second count
  when there are high-conviction names, for example `AI 3 ★ 1`.
- High conviction is a YES at high confidence. Only those enter the Review Queue, get the orange row flag and are
  kept past the rolling window, until dismissed. A starred name can have left the board.
- The model's `attention` field is still asked for and logged, and no longer drives the dashboard.

## Workflows (2026-12-28)
- The AI review is its own workflow, **AI Eval** (`.github/workflows/ai_eval.yml`), not a second job inside
  Daily Eval as spec 2.6 has it. It starts when a refresh succeeds, and can be run by hand;
  `ai_tickers` is now its input.

## Short Bursts judgment (2026-12-27)
Replaces the question and the YES / NO text of spec A2 and part of A3; the wording is in
`ai/coaching/short_bursts/task.md`.
- The question is the outcome: is the stock likely to give a short burst, a rise of 5% or more from the last close
  within 10 trading sessions. A burst that comes only after a clear new low is NO.
- Indicators, volume, seller exhaustion, EMA distance and support, MACD and divergence are tools, weighed together,
  with the model's own knowledge of technical analysis and nothing it remembers about the company.
- The user's conditions are guidance, not rules; the model says where it departs from them. The one automatic NO
  is weekly selling still accelerating: the weekly K falling with no visible slowing, or the weekly MACD
  histogram heading down (below zero still lengthening; above zero visibly shrinking).
- The prompt says how to read lower wicks, narrowing ranges and fading volume on the daily and the 4H.
- `turn_stage` describes the daily stochastic. Seller exhaustion is judged separately on the daily and the 4H, each
  with its reason (`exhaustion_signals` is now `daily` and `4h`). The rationale, the only text the
  dashboard shows, is the judgment in 3-4 sentences, each with its evidence in words and no values (2026-12-28).
- An example is one timeframe chart (more are allowed); the stock being judged still gets all four.
- Captured charts draw the EMAs as 21 turquoise, 50 brown, 200 red, matching the example charts. A yellow
  highlight on an example points to the formation.
- Few-shot examples answer YES or NO per formation (decelerating, hooked, crossed), never for the stock
  (replaces spec Section C's 3 YES and 3 NO verdicts).

- The shared preamble (spec A1) asks about each stock from all four charts together; it is reworded in
  `ai/coaching/preamble.md`.

## Failures
- A failed screenshot or model call is retried in the next hourly run, up to 3 runs per name and session
  (replaces "don't retry screenshots").
- Within a run, a chart that fails is tried once more, and a browser that has crashed is restarted.
- Failed attempts take none of the 3 verdict slots in the rolling window.

## Output
- Output format and `attention` rules are the text in spec A3, stored in `ai/coaching/output_format.md`. A setup
  may override it with its own `output_format.md`.
- The five `turn_stage` values are defined in that file, on the stochastic K and D lines.

## Dashboard
- The indicator is the word **AI** (wide, bold), not 🔶: the header badge reads `AI 2`, a row's button reads `AI`.
  It sits beside the pin; the ticker text is not clickable (that would reload the page and log the user out).
- The flyout is a panel that slides out from the right, not a centred pop-up, 75% of Streamlit's medium width
  (and at most 75% of a narrow screen). Its title is `<Setup> - AI Review`, with a Close button at the top in
  place of the X.
- The feedback panel's commit button is labelled Save: white with dark text. The note's own close button is an X; it and the panel's Close are red with white text.
- In the flyout, YES is green and NO is red. Each verdict's header line also names the model that gave it,
  small and muted at the right, just above the narrative (failed reviews show none).
- Rows carry no status dot. The Primed, Developing and Other monitored headings carry it instead (all setups).
- Badge and flyout follow the selected watchlist.
- The note is required for thumbs down and optional for thumbs up. Feedback does not dismiss.
- A full `ai/logs/history.jsonl` is kept (also in spec 2.4).

## Write ownership
- Actions writes `ai/logs/` on `main`. The app writes dismissals and feedback to the `user-data` branch
  through `src/user_store.py`.
