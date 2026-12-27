# SwingDeck AI: approved amendments

Decisions that change `SwingDeck_AI_Master_SPEC.md`. Where the two disagree, this file wins.

## Build and hosting
- GitHub Actions, not Codespaces.
- The pipeline is setup-agnostic: no pipeline code names a setup. A setup is active when it is listed in
  `ai/config.yaml` and `ai/coaching/<id>/task.md` exists. Only Short Bursts is active.
- One verdict per trading session while a name stays Primed. Pending names are all Primed rows in
  `results/*.json` not yet reviewed for their `evaluated_session`, not only the current batch.

## Model
- Endpoint, model ID and the key's secret name are config (`ai/config.yaml`), for any OpenAI-compatible API.
- The number of few-shot examples is config.
- No live model call until a model passes a chart-judgment test (`live_calls` in the config) and the real
  labeled examples are in (stub examples block live calls).

## Failures
- A failed screenshot or model call is retried in the next hourly run, up to 3 runs per name and session
  (replaces "don't retry screenshots").
- Failed attempts take none of the 3 verdict slots in the rolling window.

## Output
- Output format and `attention` rules are the text in spec A3, stored in `ai/coaching/output_format.md`. A setup
  may override it with its own `output_format.md`.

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
