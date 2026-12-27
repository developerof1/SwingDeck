# Labeled examples (few-shot set)

These are sent to the model with every review. Live model calls stay blocked until there are at least as
many real examples here as `examples:` in `ai/config.yaml` (6).

**This repository is public**: everything you put here can be read by anyone.

## Add one

1. Make a folder here named `<TICKER>_<anything>`, for example `AAP_2026-12-10`. The part before the first
   `_` is the ticker the model is told. Do not start the name with `stub`, `_` or `.`.
2. Put the four charts of that ticker at that one point in time in it, with exactly these lower-case names:

   ```
   weekly.png
   daily.png
   4h.png
   1h.png
   ```

   Use real PNG files that look like the ones the pipeline captures (same chart site, indicators and number
   of candles), so the examples match what the model is asked to judge. No side may be over 2000 px.
3. Add `rationale.txt`: the verdict on its own line, then your reasoning in plain words.

   ```
   VERDICT: NO
   Weekly selling is still accelerating: each down week is wider than the last, on rising volume.
   4H stochastic is pointing straight down with no convergence.
   ```

   The verdict is `YES` or `NO`. Everything below that line is sent to the model, so write only what the
   charts show, not what SwingDeck's screener said about the name.

## Which ones are sent

- Real examples always come first. Stubs only fill the gap while there are fewer real ones than configured.
- They alternate YES and NO, each in folder-name order. Aim for half and half (3 and 3).
- With more real examples than configured, the later folder names are left out. To swap a weak example for a
  better one, delete the weak folder.
- A folder with a missing or misnamed file, or no `VERDICT:` line, is skipped and blocks live calls until it
  is fixed or removed.

## Stubs

The `stub_*` folders hold grey placeholder images so the pipeline can be tested before the real examples are
in. A folder counts as a stub when its name starts with `stub` or a line of its `rationale.txt` starts with
`STUB`. Delete them once your own examples are in.
