# Chart-reading examples (few-shot set)

These are sent to the model with every review. They show how you read formations: YES or NO answers whether one
formation is there, never whether the stock is a YES. That verdict is the model's job. Live model calls stay blocked until there are at least as many real examples here as
`examples:` in `ai/config.yaml` (6).

**This repository is public**: everything you put here can be read by anyone.

## Add one

1. Make a folder here named `<TICKER>_<anything>`, for example `AAP_2026-12-10`. The part before the first
   `_` is the ticker the model is told. Do not start the name with `stub`, `_` or `.`.
2. Put a chart of that ticker in it. One chart is enough, named for its timeframe, in exactly these lower-case
   names:

   ```
   weekly.png   daily.png   4h.png   1h.png
   ```

   Use real PNG files that look like the ones the pipeline captures (same chart site, indicators and number
   of candles), so the examples match what the model is asked to judge. No side may be over 2000 px.
3. Add `rationale.txt`: say YES or NO to each formation that the chart shows or nearly shows, with a few words on
   what shows it.

   ```
   Decelerating: YES - K is still falling, by much less each day
   Hooked: NO - K has not moved up
   Crossed: NO
   ```

   This shows the layout only; write what your own chart shows. A NO on a near miss teaches as much as a YES.
   Do not judge the stock: no `VERDICT:` line, and nothing on whether to buy it. Everything in the file is sent to
   the model, so leave out what SwingDeck's screener said about the name.

## Which ones are sent

- Real examples always come first. Stubs only fill the gap while there are fewer real ones than configured.
- They are sent in folder-name order. Choose them so that each formation appears at least once as YES and once as NO.
- With more real examples than configured, the later folder names are left out. To swap a weak example for a
  better one, delete the weak folder.
- A folder with no chart, a misnamed chart, no `rationale.txt`, an empty `rationale.txt` or a `VERDICT:` line is skipped and blocks
  live calls until it is fixed or removed.

## Stubs

The `stub_*` folders hold grey placeholder images so the pipeline can be tested before the real examples are
in. A folder counts as a stub when its name starts with `stub` or a line of its `rationale.txt` starts with
`STUB`. Delete them once your own examples are in.
