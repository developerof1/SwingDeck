# SwingDeck AI Master Spec

> Living document. Part 1 is the high-level architecture overview. Part 2 sections are populated individually as each subsection is designed in its own chat.

---

## Part 1 — High-Level Design & Architecture

### 1.1 Why AI is Being Added

SwingDeck's algo is a deterministic, rules-based scanner — it screens a watchlist nightly against oversold/exhaustion conditions (L1 gate → L2 confirmation → scoring/status). It works, but it cannot see what a chart shows visually: whether selling has actually dried up, whether a stochastic turn is a genuine reversal or a failed rally, whether a falling knife is decelerating. These are judgments Satwik makes manually by looking at multi-timeframe charts (daily, weekly, 4H, 1H).

The AI layer adds **visual chart judgment** on top of the algo. It is a hybrid — the algo stays the deterministic scanner, the AI is a coached visual layer that reviews what the algo surfaces.

### 1.2 Scope: Flag-Only AI Review

The AI layer starts narrow:

- **Reviews every Primed name.** The AI reviews every name the algo marks **Primed**. It receives that name's chart images across four timeframes (weekly, daily, 4H, 1H).
- **Flag-only (V1).** The AI verdict is stored and displayed as a visual indicator (badge count on the setup header + flyout panel with AI narrative). The AI does **not** auto-demote in V1 — this is a shadow period to build trust in the AI's judgment. Flipping from flag-only to auto-demote is a config change in orchestration, not a prompt or architecture change.
- **Blind assessment.** The AI does not receive the algo's determination. It receives only chart images and a visual question. The orchestration layer compares the AI verdict and the algo result independently, preventing anchoring bias.
- **L1 AI is deferred.** L1 shadow-mode AI will be added after the L2 AI's chart judgment has been proven reliable. Purpose: catch L1 false positives (names that passed the L1 gate but shouldn't have). Future: L1 + L2 AI could also review algo misses.

### 1.3 V1 → V2 → V3 Roadmap

```
V1 — Screenshot + Frontier Model (prove signal)
  Playwright screenshots Yahoo Finance charts → base64 PNG → frontier multimodal API
  Purpose: does AI visual read add signal to the algo?

V2 — Add Intraday Data (extend the algo)
  If V1 proves useful, add an intraday data source (1H/4H bars)
  Extend the algo to operate on sub-daily timeframes directly
  Reduces what AI needs to cover visually

V3 — Programmatic Charts (replace screenshots)
  Python-generated charts replace browser screenshots
  Consistent styling, no browser automation dependency
  Built only after V1/V2 reveal which visual features matter
```

### 1.4 Multi-Setup Architecture

The AI pipeline is **shared infrastructure** across all setups (Short Bursts, Momentum Continuation, future setups). The only thing that changes per setup is the **coaching config** — the system prompt and few-shot example set that teach the model what to look for in that setup's context.

#### Code structure

```
swingdeck/
├── ai/                              ← AI pipeline (lives in existing SwingDeck repo)
│   ├── pipeline/                    ← Shared modules (all setups use these)
│   │   ├── screenshot_engine.py     ← Playwright: open chart, add indicators, snap
│   │   ├── inference.py             ← API call to frontier model, parse response
│   │   ├── verdict_logger.py        ← Write verdict + rationale to audit log
│   │   └── board_integration.py     ← Feed verdict back into SwingDeck statuses
│   │
│   ├── coaching/                    ← Per-setup coaching configs
│   │   ├── short_bursts/
│   │   │   ├── system_prompt.md     ← Rulebook for seller-exhaustion judgment
│   │   │   └── examples/            ← Labeled chart PNGs + rationale
│   │   │       ├── AAP_fail.png
│   │   │       ├── AGCO_fail.png
│   │   │       └── ...
│   │   ├── momentum_continuation/
│   │   │   ├── system_prompt.md
│   │   │   └── examples/
│   │   └── <future_setup>/
│   │       ├── system_prompt.md
│   │       └── examples/
│   │
│   ├── orchestrator.py              ← Nightly loop: iterate setups, load config, run pipeline
│   └── config.yaml                  ← Setup registry, model settings, timeframes
│
├── (existing SwingDeck code)
```

#### Orchestrator call flow

The AI evaluation runs **inline within each hourly batch**, not as a separate post-run step. The existing algo processes ~45 watchlist names per hour across the overnight run. Any names that land in Primed during that batch are immediately handed to the AI pipeline before the batch closes.

```
Existing hourly algo batch runs → evaluates chunk of names → writes statuses
  ↓
  For each setup in config.yaml:
    1. Collect names that became Primed in this batch for this setup
    2. If any exist:
       a. Load that setup's coaching config (system prompt + few-shot set)
       b. Screenshot pipeline: open Yahoo Finance, add indicators, snap 4 timeframes per name
       c. AI inference: one API call per ticker (system prompt + few-shot + 4 images)
       d. Verdict logger: write verdict + rationale to audit log per name
       e. Board integration: flag AI attention on dashboard (V1: flag-only, no demotion)
  ↓
Next hourly batch
```

**Why inline, not post-run:** The full watchlist takes all night to evaluate (~45 names/hour, capped by Tiingo limits, with GitHub Actions scheduler variability). If the AI waited for all Primed names to accumulate, verdicts would arrive a day late. Running AI per-batch means every Primed name is reviewed within the same hour it surfaces.

**Stateless API calls:** The full payload (system prompt + few-shot examples + 4 timeframe images) is sent every single call. No session management, no memory, no conversational continuity — each ticker evaluation is independent. Provider-side prompt caching may reduce cost automatically, but the architecture does not depend on it.

**One call per ticker:** All 4 timeframe images are bundled in a single API call per ticker. Tickers are not batched together (token limits, response quality, reliability). A batch with 3 Primed names = 3 sequential API calls, each with the full prompt payload + that ticker's 4 images.

Adding a new setup (e.g., the future reversal setup) requires only:
1. Create a new folder under `coaching/` with that setup's system prompt and labeled examples
2. Add the setup name to `config.yaml`

No changes to the shared pipeline code.

#### Architecture diagram

```
┌─────────────────────────────────────────────────────────────┐
│                   Nightly Orchestrator                       │
│         (loops through setups from config.yaml)             │
└───────────────────────┬─────────────────────────────────────┘
                        │
          ┌─────────────┼─────────────┐
          ▼             ▼             ▼
   ┌─────────────┐ ┌──────────────┐ ┌──────────────┐
   │Short Bursts │ │Momentum Cont.│ │Future Setup  │
   │  coaching/  │ │  coaching/   │ │  coaching/   │
   │  config     │ │  config      │ │  config      │
   └──────┬──────┘ └──────┬───────┘ └──────┬───────┘
          │               │               │
          └───────────────┼───────────────┘
                          ▼
          ┌───────────────────────────────┐
          │     Get Primed Names          │  ← from SwingDeck board
          │     (for current setup)       │
          └───────────────┬───────────────┘
                          ▼
          ┌───────────────────────────────┐
          │   Screenshot Pipeline         │  SHARED
          │   (Playwright → Yahoo Finance │
          │    → 4 timeframes → base64)   │
          └───────────────┬───────────────┘
                          ▼
          ┌───────────────────────────────┐
          │   AI Inference Module         │  SHARED
          │   (coaching config loaded     │  (config determines
          │    + ticker images → verdict) │   what AI looks for)
          └───────────────┬───────────────┘
                          ▼
          ┌───────────────────────────────┐
          │   Verdict Log + Board Update  │  SHARED
          │   (audit trail + demotion)    │
          └───────────────────────────────┘
```

### 1.5 V1 Technical Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Chart source | Yahoo Finance Advanced Charts | No login, supports stochastic/MA/RSI/MACD/volume; free; supports 4H and 1H intervals |
| Browser automation | Playwright (Python) | Headless browser, targets chart element by CSS selector |
| Image format | PNG, base64-encoded, 1280×800px chart-only | Sent inline in the vision API call; no file hosting needed |
| Screenshot retention | Ephemeral | Deleted after processing; verdicts + rationale retained in audit log |
| Model | Qwen2.5-VL-72B via OpenRouter (V1) | Best-in-class candlestick chart comprehension (NDR 32.1% on E2A-Bench for Qwen2.5-VL family); open-weight; available free on OpenRouter; few-shot coaching teaches the specific criteria |
| API gateway | OpenRouter | Unified API gateway (OpenAI-compatible); free tier (50 req/day, 1,000/day with $10 purchase); enables V2 model-layer failover with zero code change |
| Coaching method | System prompt + ~6 few-shot labeled examples | Full payload sent every call (stateless); provider-side caching may reduce cost |
| API call structure | One call per ticker, 4 images bundled | Not batched across tickers (token limits, reliability, response quality) |
| Blind assessment | AI never sees algo's determination | Prevents anchoring bias; orchestration compares independently |
| V1 behavior | Flag-only (no auto-demote) | Shadow period to build trust; config flip to auto-demote later |
| Code location | `swingdeck/ai/` folder in existing repo | Single repo; AI pipeline is part of SwingDeck, not a separate project |
| Hosting | GitHub Actions runner directly | Separate job after algo batch; Playwright runs natively on the runner; free for public repos |
| Estimated cost | ~$5-15/month | 5-10 names × 4 timeframes per night |
| Timeframes | Weekly, Daily, 4H, 1H | Weekly/Daily = context; 4H = primary evaluation; 1H = supporting detail |
| Provider fallback | Provider-layer only (V1) | OpenRouter auto-retries across providers hosting the same model (on by default). If all providers for Qwen are down, batch logs skipped tickers. Model-layer failover (Gemma 4 26B fallback) is a V2 config addition. Algo still runs independently regardless. |

### 1.6 Feedback Loop & Coaching Evolution

The AI will make mistakes. The coaching set must improve over time without growing unboundedly.

**Correction log.** When a verdict is wrong (AI passed a name that should have been demoted, or demoted one that should have stood), the correction is logged: ticker, date, AI verdict, correct verdict, one-line rationale. This log is the raw feedback store.

**Tiered few-shot set (fixed cap).** The few-shot example set stays at a fixed size (e.g., 6-8 examples). When a correction is a stronger teaching moment than an existing example, it replaces the weakest one. The prompt doesn't grow — the examples get sharper over time. Survival of the fittest.

**Rule distillation.** When multiple corrections reveal the same pattern (e.g., "AI keeps passing names with daily K above 50 and weekly K falling"), that pattern is distilled into a concise rule in the system prompt. One sentence replaces several examples and prevents the class of error permanently.

**Outcome-based scoring.** The audit log tracks every AI verdict. Cross-referencing against the +5% / 10-session metric after the fact surfaces systematic blind spots — which types of charts the AI misjudges — and tells you exactly where to focus coaching updates.

**Dashboard feedback UX (V1).** Each verdict in the flyout has thumbs-up and thumbs-down buttons. Clicking either opens a feedback panel with a multi-line text field, a submit button to commit the note, and a close button to cancel. Both correct and incorrect verdicts are logged — thumbs-up builds the confidence baseline, thumbs-down captures mistakes. See §2.5 for full UX spec. Periodically, the strongest corrections are promoted into the few-shot set or distilled into system prompt rules. The interaction is natural; the prompt engineering happens in the background.

### 1.7 What Success Looks Like

The AI layer is scored against the same metric as the algo: **does the name reach +5% within 10 sessions?**

- Names the AI lets through (pass) should hit the +5% target at a higher rate than the algo alone.
- Names the AI demotes should have been correct demotions — i.e., they should *not* have hit +5% within 10 sessions.
- The shadow/audit log captures both outcomes for scoring.

---

## Part 2 — Detailed Design

> Each section below is populated from its own design chat. Placeholder until then.

### 2.1 System Prompt & Few-Shot Coaching Set

`Status: Complete (examples pending upload)`

The system prompt is structured in three sections that are concatenated before each API call:

#### Section A1 — Shared Preamble (all setups)

```
You are a chart analyst. You will receive stock chart images across
multiple timeframes. Your job is to answer a specific visual question
about each chart — the question is defined in the setup-specific
instructions below.

What you receive per stock:
- Chart images (daily, weekly, and potentially 4-hour and 1-hour)
- Each chart shows price candles, volume, key moving averages,
  stochastic oscillator, and MACD

Return your assessment in the format specified in the setup-specific
instructions below.

The setup-specific instructions below tell you exactly what visual
question you are answering.
```

**Design rationale:** A1 does not mention SwingDeck, statuses, demotion, or board actions. The AI is simply a chart analyst answering a visual question. All board logic lives in orchestration.

#### Section A2 — Setup Task Frame (per-setup)

Each setup has its own A2 that defines the visual question the AI is answering. For Short Bursts:

```
Your question for each stock: Is seller exhaustion forming, and are the
oscillators showing early signs of turning up?

You are reading four timeframes. Each has a specific role:

Weekly and Daily — Context frames
These tell you whether the environment supports a turn. You are looking for:
- Daily stochastic in or near oversold territory
- Range compression or volume fade on the daily suggesting selling
  pressure is thinning
- On the weekly: is selling still accelerating — steepening slope,
  expanding range, increasing volume on down weeks — with no
  deceleration? That's a flag. A stock in a sustained downtrend that
  is showing deceleration is exactly what this setup looks for.

4-Hour — Primary evaluation frame
This is where the early signal lives. You are looking for:
- Stochastic K and D lines converging, flattening, or beginning to hook up
- Volume declining on down moves
- Candle range narrowing or showing lower-wick rejection
- MACD histogram decelerating (bars getting shorter)
- Also note if you see a bullish divergence — price making a lower low
  while the stochastic or MACD makes a higher low. This is a strong
  supporting signal for an emerging turn, though not required for a
  YES verdict.

1-Hour — Supporting detail
The earliest but noisiest signal. Use it to confirm or add nuance to
the 4H read — for example, has the 1H stochastic already crossed up
while the 4H K and D are still converging? That sequence suggests the
turn is propagating upward through the timeframes.

What YES means: Selling pressure is visibly fading, and the 4H
stochastic is showing early signs of turning — with the weekly not
still accelerating down.

What NO means: Any of these: weekly selling still accelerating with no
deceleration; no visible exhaustion on daily or 4H; 4H stochastic
still pointing down with no convergence; or the timeframes contradict
each other.
```

**Key design decisions in A2:**
- **Timeframe hierarchy:** Weekly & Daily = context frames; 4H = primary evaluation frame; 1H = supporting detail
- **SB downtrend tolerance:** SB catches oversold snaps IN downtrends. Only weekly disqualifier is selling still *accelerating* with no deceleration.
- **Turn propagation:** 1H stochastic crosses up → 4H converging → daily follows = turn propagating upward through timeframes. The example sentence teaches the AI this nuance.
- **Bullish divergence:** Price making lower low while oscillator makes higher low. Strong supporting signal, explicitly called out, but not required for YES.

#### Section A3 — Output Format (all setups)

Appended after A2 in every API call. Defines the JSON response schema and the `attention` trigger criteria so the model knows both *what to look for* (A2) and *how to respond* (A3).

```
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

When to set attention to true:
- YES verdict with high confidence (strong, clean setup worth reviewing promptly)
- NO verdict where the rejection is borderline — signals are mixed and
  the user may disagree with your read
- Any case where you see something unusual that doesn't fit the normal
  pattern (e.g., bullish divergence on multiple timeframes simultaneously)

When attention is false:
- Clear-cut YES or NO where the chart is unambiguous
- Low-confidence YES where the signal is too weak to act on anyway
```

**Design rationale:** A3 is setup-agnostic (like A1). Every setup shares the same output schema and `attention` rules. The setup-specific visual question stays in A2. The full prompt concatenation order is: A1 (preamble) → A2 (setup task frame) → A3 (output format) → B (visual rulebook, empty in V1) → C (few-shot examples).

#### Section B — Visual Rulebook

**Starts empty for V1.** Frontier models already know chart patterns from training. The few-shot examples in Section C carry the initial teaching load. Section B grows from the feedback loop (§1.6): when corrections reveal a recurring pattern, that pattern is distilled into a concise rule here. This is a V2+ item.

#### Section C — Few-Shot Coaching Set

**Structure:** ~6 labeled examples (3 YES, 3 NO), each consisting of:
- 4 chart images (weekly, daily, 4H, 1H) for one ticker at one point in time
- The expected verdict (YES or NO)
- A narrative explaining what the charts show and why

**Source:** Satwik's live-case reviews. The founding examples (AAP, AGCO, ALB from the live-case review doc, plus 3 YES cases TBD) will be uploaded with their narratives.

**Maintenance:** Fixed-cap set. When a correction is a stronger teaching moment than an existing example, it replaces the weakest one. The prompt doesn't grow — the examples get sharper over time (survival of the fittest, per §1.6).

**File location:** `ai/coaching/short_bursts/examples/` — each example is a folder with 4 PNGs + a rationale text file.

#### Output JSON Schema

The AI returns one JSON object per ticker:

```json
{
  "ticker": "SYMBOL",
  "verdict": "YES or NO",
  "confidence": "high / medium / low",
  "attention": true/false,
  "turn_stage": "oversold_no_decel / decelerating / converging / hooked / crossed",
  "exhaustion_signals": {
    "volume": "declining on down moves / no change / increasing",
    "candle_structure": "one-line read",
    "range": "compressing / stable / expanding",
    "macd": "histogram decelerating / flattening / expanding; lines converging / crossed",
    "divergence": "bullish divergence on 4H stochastic / none"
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
```

**Field notes:**
- `attention`: true when the AI sees something the user should review (e.g., YES with high confidence, or a borderline case worth watching). Drives the review queue (§2.5).
- `turn_stage`: ordered progression — `oversold_no_decel` → `decelerating` → `converging` → `hooked` → `crossed`. Captures where in the turn lifecycle the ticker sits.
- `strongest_signal`: identifies which timeframe and pattern was most decisive. Useful for the feedback loop.
- `rationale`: the narrative shown in the dashboard flyout (§2.5). AI constructs this from the structured fields.

#### Model Configuration

```yaml
ai:
  gateway: openrouter
  base_url: https://openrouter.ai/api/v1
  api_key_env: OPENROUTER_API_KEY
  primary_model: qwen/qwen2.5-vl-72b-instruct
```

Model selection is resolved — see §2.3 for the full rationale. The adapter layer targets OpenRouter's OpenAI-compatible API.

### 2.2 Screenshot Pipeline (Playwright)

`Status: Complete`

#### Chart Source

Yahoo Finance Advanced Charts. Confirmed: supports 4H and 1H intervals (not just daily/weekly).

#### Timeframes (per ticker)

4 screenshots taken in sequence: **Weekly → Daily → 4-Hour → 1-Hour**

#### Screenshot Specifications

| Setting | Value |
|---|---|
| Resolution | 1280×800px |
| Capture area | Chart element only (not full page) |
| Format | PNG, base64-encoded |
| Retention | Ephemeral — deleted after AI processing |

#### Chart Overlay Configuration (uniform across all 4 timeframes)

| Overlay | Setting |
|---|---|
| Candle type | Candlestick |
| Volume | Shown |
| EMA 21 | Shown |
| EMA 50 | Shown |
| EMA 200 | Shown |
| Stochastic | (7, 3, 3) — uniform across all timeframes for AI charts |
| MACD | (12, 26, 9) — standard |

**Note on stochastic settings:** The algo uses different stochastic periods per timeframe (daily 7,3,3 / weekly 14,3,3). For AI chart screenshots, uniform (7,3,3) is used across all four timeframes so the AI sees consistent indicator behavior. This is intentional — the AI is reading visual patterns, not replicating the algo's numeric gates.

#### Playwright Implementation

- **Headless mode:** Required for server/CI environments
- **Navigation:** Open Yahoo Finance Advanced Charts URL for each ticker
- **Indicator setup:** Programmatically add/configure overlays via Yahoo Finance's chart controls
- **Timeframe switching:** Switch interval selector for each of the 4 timeframes, wait for chart render, then screenshot
- **Element targeting:** CSS selector targeting the chart container element (not full page)
- **Wait strategy:** Wait for chart data to fully render before capturing (network idle or chart-specific selector)
- **Output:** 4 base64-encoded PNG strings per ticker, labeled by timeframe

### 2.3 AI Inference Module

`Status: Complete`

#### API Call Structure

**Stateless, full-payload design.** Every API call sends the complete payload:
1. System prompt (A1 preamble + A2 setup task frame)
2. Few-shot examples (Section C images + narratives)
3. 4 timeframe images for the current ticker

No session management, no memory, no conversational continuity. Each ticker evaluation is fully independent.

**One call per ticker.** All 4 timeframe images are bundled in a single API call. Tickers are NOT batched together — each ticker gets its own call with the full prompt payload. Reasons: token limit safety, response quality (model focuses on one ticker), reliability (one failure doesn't lose the whole batch).

**Sequential within a batch.** If a batch has 3 Primed names, that's 3 sequential API calls. Each includes the full system prompt + few-shot + that ticker's 4 images.

#### Model Selection

**Decision: Qwen2.5-VL-72B via OpenRouter (V1 primary). Gemma 4 26B-A4B via OpenRouter (V2 failover).**

**Why these models:** Research evaluated 20+ VLMs against the E2A-Bench financial chart reasoning benchmark (969 queries, candlestick chart comprehension + action reliability). Key findings:

| Model | NDR (Net Decision Reliability) | Notes |
|---|---|---|
| Qwen2.5-VL-3B | 32.1% | Best overall; Qwen family dominates chart comprehension |
| Qwen2.5-VL-7B | 25.0% | Strong at larger size |
| Gemma-4-31B | 22.5% | Best non-Qwen open-weight model |
| Gemini-3.1-Flash | 16.0% | Proprietary; showed severe bullish bias in independent audit |
| GPT-5.5 | 12.8% | Proprietary; worst among frontier models tested |

Independent audits (GitHub gist roman-rr benchmark, Zenodo April 2026) confirmed that no tested VLM reliably predicts direction — but SwingDeck doesn't need prediction. It needs chart *comprehension* (read and describe trend, pattern, volume behavior), which is where Qwen2.5-VL excels.

The 72B variant is used in V1 because it's available free on OpenRouter and offers the strongest reasoning at scale. If cost becomes a factor at scale, Qwen2.5-VL-7B is a strong paid alternative with 25.0% NDR.

**Why OpenRouter as gateway:**
- Unified OpenAI-compatible API — single integration point for both models
- Provider-layer failover is automatic and on by default (retries across different providers hosting the same model on 429/5xx errors)
- Model-layer failover (V2) is a one-line config addition: `models: ["qwen/qwen2.5-vl-72b", "google/gemma-4-26b"]`
- Free tier: 50 req/day (1,000/day with $10 one-time purchase) — well within SwingDeck's ~5-10 calls/night volume
- No per-token markup; 5.5% fee applies only on credit purchases for paid models

**Why not direct-to-provider (Google AI Studio):**
- Google AI Studio offers 3,000 free Gemma calls/day, but only for Gemma — no Qwen access
- Going direct to both Google AI Studio (Gemma) and Alibaba DashScope (Qwen) would require two separate API integrations and custom failover code
- OpenRouter consolidates both behind one API and handles failover natively

#### Model Configuration

```yaml
ai:
  gateway: openrouter
  base_url: https://openrouter.ai/api/v1
  api_key_env: OPENROUTER_API_KEY
  primary_model: qwen/qwen2.5-vl-72b-instruct
  # V2: uncomment to enable model-layer failover
  # fallback_models:
  #   - google/gemma-4-26b-it
```

OpenRouter uses the OpenAI-compatible API format, so the adapter layer is minimal. Switching models = change config. Adding failover = uncomment the fallback_models list.

#### Response Parsing

The AI response is parsed into the JSON schema defined in §2.1. If the response doesn't parse cleanly, the call is retried (see error handling below). The structured fields are written to the audit log; the `rationale` field is surfaced in the dashboard flyout.

#### Error Handling

Four scenarios, in order of severity:

| Scenario | Handling |
|---|---|
| **API call fails** (network error, timeout, 5xx) | Retry up to 2 times with exponential backoff. After 3rd failure, log the ticker as skipped with error reason. Move to next ticker. |
| **Response doesn't parse** (malformed JSON, missing required fields) | Retry up to 2 times. After 3rd failure, log as skipped with "parse_error". Move to next ticker. |
| **Provider is down** (all calls in a batch fail) | Log the entire batch as skipped. The algo still runs independently — AI being down doesn't block the algo pipeline. No fallback to a secondary provider in V1. |
| **Screenshot fails** (Playwright error for a specific ticker) | Log ticker as skipped with "screenshot_error". Move to next ticker. Don't retry screenshots — if the chart didn't load, it likely won't on retry. |

**No provider fallback in V1.** If the primary provider is down or unreachable, the batch logs all tickers as skipped. The algo pipeline continues unaffected.

#### Prompt Caching Strategy

**Decision: Rely on implicit prefix caching (no code-level markers needed).**

SwingDeck's payload is a textbook prefix-caching case: every ticker call sends the same system prompt + ~6 few-shot example images as a static prefix, with only the 4 new ticker images changing per call. This means the provider can cache the prefix and serve it from cache on subsequent calls within the same batch.

**Qwen2.5-VL-72B via OpenRouter (V1):**

- The Parasail provider (primary host for Qwen2.5-VL-72B on OpenRouter) offers **automatic prefix caching** — cache reads at ~$0.40/M vs $0.80/M input (0.5x multiplier)
- Qwen2.5-VL is NOT listed in OpenRouter's explicit caching docs (only newer Qwen3.x models like qwen3-max, qwen-plus support `cache_control: { "type": "ephemeral" }` markers)
- Alibaba's DashScope native caching supports only qwen3-vl-plus and qwen3-vl-flash for VL models — Qwen2.5-VL is not supported there either
- **Result:** Caching is implicit and automatic. No `cache_control` markers in the code. The provider detects repeated prefixes and caches them transparently

**Gemma 4 26B via OpenRouter (V2 failover):**

- Gemma is an open-weight model hosted by third-party providers on OpenRouter — each provider has its own caching behavior
- Google dropped explicit caching for Gemini 4 models (implicit only); Gemma models on OpenRouter inherit whatever caching the hosting provider offers
- **Result:** Same as Qwen — implicit, provider-dependent, no code-level markers

**Payload ordering requirement (enforced in `inference.py`):**

```
Content blocks in this order (critical for cache hits):
  1. System prompt (A1 preamble + A2 setup task frame)     ← STATIC PREFIX
  2. Few-shot examples (Section C images + narratives)      ← STATIC PREFIX
  3. 4 timeframe images for the current ticker              ← VARIABLE (changes per call)
```

This ordering is already specified in the API Call Structure above. The static prefix (steps 1-2) is identical across all ticker calls within a batch, so the provider caches it after the first call. Subsequent calls in the same batch pay only for the cache read + the 4 new ticker images.

**What this means for V1 cost:**

- First call in a batch: full price (cache write)
- Subsequent calls: ~0.5x on the cached prefix portion + full price on the 4 new images
- With a typical batch of 3-5 Primed names, 60-80% of calls benefit from the cached prefix
- No action required from the developer — caching is transparent at the provider layer

**OpenRouter Response Caching (separate mechanism):**

OpenRouter also offers exact-match response caching at the gateway layer (zero billing on cache hits). This won't help SwingDeck because each ticker has different images, so no two calls are identical. Mentioned for completeness — no action needed.

**V2+ consideration:** If OpenRouter adds explicit caching support for Qwen2.5-VL (or SwingDeck upgrades to a Qwen3-VL model), adding `cache_control` markers to the system prompt and few-shot blocks would guarantee cache hits and reduce the read multiplier from 0.5x to potentially 0.1x (Alibaba's explicit cache read rate). This is a one-line code change per content block — no architectural change.

### 2.4 Verdict Schema & Audit Log

`Status: Complete`

#### Verdict JSON Schema

See §2.1 for the full JSON schema. Each API call returns one JSON object per ticker with: `ticker`, `verdict`, `confidence`, `attention`, `turn_stage`, `exhaustion_signals` (5 sub-fields), `strongest_signal`, `rationale`, `timeframe_reads` (4 sub-fields).

#### Audit Log Storage

**Format:** JSON lines (one JSON object per line per verdict).

**Two log files:**
- **`ai/logs/history.jsonl`** — append-only, never truncated. Every verdict ever produced. This is what §1.6 (feedback loop) and §1.7 (outcome scoring) read from — you can't score patterns or cross-reference against price data if you've dropped the records.
- **`ai/logs/dashboard.jsonl`** — rolling window of **3 verdicts per ticker per setup.** When a 4th verdict arrives, the oldest is dropped — unless it has `attention: true` and has not been dismissed (see Review Queue in §2.5). This is what the flyout reads from.

**File location:** `ai/logs/` within the repo, committed alongside the codebase.

#### Retention Exception: Review Queue

Verdicts with `attention: true` are exempt from the rolling window. They persist in the audit log until the user manually dismisses them from the Review Queue (§2.5). Once dismissed (`dismissed: true`), they re-enter the normal rolling window and can be dropped by newer verdicts.

This solves the "eyes off dashboard" problem: if the user is away for several days, flagged verdicts accumulate in the queue and are waiting when they return.

#### Fields for Scoring (§1.6 Feedback Loop)

The audit log captures everything needed to score the AI against the +5%/10-session metric:
- `verdict` + `confidence` → what the AI said
- `ticker` + date → cross-reference against price data to check if +5% was reached within 10 sessions
- `strongest_signal` + `turn_stage` → surface which visual patterns the AI reads well vs. poorly
- `attention` → track whether the AI's "pay attention" flag correlates with actual moves

### 2.5 Board Integration

`Status: Complete`

#### V1 Behavior: Flag-Only

The AI does **not** auto-demote names in V1. Instead:

1. **Badge on setup header** — Visible whenever **any** AI verdict exists for that setup (YES, NO, attention, no attention, even errors). The badge is the entry point to the entire AI layer. The count inside the badge shows the review queue count (`attention === true && dismissed === false`), but the badge itself renders even at zero (e.g., "🔶 0" or just "🔶"). Without the badge always visible, there would be no way to reach unflagged verdicts for feedback.

2. **Flyout panel (one flyout, two tabs)** — Clicking the badge opens a flyout with two tabs:
   - **Review Queue** — verdicts where `attention === true && dismissed === false`. The priority view: what needs the user's eyes.
   - **All Verdicts** — everything from the rolling window (§2.4): YES, NO, flagged, unflagged, errors. This is where wrong NOs get caught and overall AI behavior is monitored.

   Clicking a specific ticker's flag opens the same flyout, filtered/scrolled to that ticker, showing its rolling window (last 3 verdicts per §2.4). The flyout reads from the audit log, so even if a ticker has cycled off the board, its AI verdict history is accessible.

3. **Review Queue persistence** — Names stay in the review queue until the user manually dismisses them. This persists across days — if the user is on vacation, flagged names accumulate and are waiting when they return.

#### Flyout Design (V1)

Each verdict entry in the flyout shows **date + narrative**, stacked chronologically (newest first), plus the feedback buttons (§2.5 Feedback UX below):

```
12/5 — Selling pressure is visibly fading on the 4H. Volume has declined
       on the last three down moves. Stochastic K and D are converging at
       the 25 level. Weekly is in a downtrend but decelerating — slope has
       flattened and range is compressing. The 1H stochastic has already
       crossed up, suggesting the turn is propagating upward.
       [👍] [👎]

12/3 — No exhaustion visible. 4H stochastic still pointing straight down
       with no convergence. Volume is steady on down moves. Weekly selling
       is still accelerating.
       [👍] [👎]
```

**Design rationale:** Structured fields (exhaustion_signals, turn_stage, etc.) stay in the audit log for the feedback loop and debugging. The flyout surfaces only the narrative because that's what matters for a quick visual review — the AI has already synthesized the structured data into the rationale. Prevents overcrowding. Can be upgraded in V2+.

#### Feedback UX (Verdict Correction)

Each verdict in the flyout has **thumbs-up** and **thumbs-down** buttons. Clicking either opens a feedback panel:

- **Multi-line text field** — for short explanations (e.g., "weekly was still accelerating, this shouldn't have passed" or "4H stochastic hook was textbook, good call")
- **Submit button** — commits the feedback to the corrections log. No auto-save on click; the note must be explicitly submitted to prevent accidental half-written entries
- **Close button** — closes the feedback panel without saving (X in the corner of the panel)

**What gets logged:** Ticker, date, original AI verdict, feedback direction (👍 or 👎), and the user's note. This feeds the corrections log described in §1.6.

**Why both directions:** During the shadow period, knowing when the AI got it *right* is as important as catching mistakes. Thumbs-up entries build the confidence baseline for the eventual flag-only → auto-demote config flip (§2.5 Future). Outcome scoring (§1.7) is richer when it can compare AI-confirmed-correct vs AI-confirmed-wrong patterns.

#### Dimmed Row Access

A queue reset dims rows but does not remove them from the board. **AI verdicts for dimmed rows remain accessible.** Clicking a dimmed ticker's flag opens the flyout filtered to that ticker, showing its rolling window of verdicts. The badge remains visible. Verdicts clear only when the row is overwritten by a fresh evaluation — the AI layer mirrors board behavior exactly.

#### Dismissal

Clicking "dismiss" on a review queue item sets `dismissed: true`. The verdict re-enters the normal rolling window (§2.4) and can be dropped by newer verdicts. The ticker disappears from the review queue and the badge count decrements.

#### Future: Auto-Demote

Flipping from flag-only to auto-demote is a config change in orchestration:
```yaml
ai:
  behavior: flag  # V1: flag-only → change to "demote" when ready
```
No changes to the prompt, the AI's output schema, or the inference module. The board integration layer reads this config and either flags or demotes based on the setting.

### 2.6 Orchestration & Hosting

`Status: Complete`

#### Single Repo Architecture

The AI pipeline lives under `ai/` in the existing SwingDeck repo. No separate repository. Rationale: the AI is part of SwingDeck's ecosystem, shares config and data structures, and deploys together.

#### Pipeline Sequence

```
Algo hourly batch runs → evaluates chunk of names → writes statuses
  ↓
  AI pipeline (inline, same batch):
    1. Collect names that became Primed in this batch
    2. For each setup with Primed names:
       a. Load coaching config from ai/coaching/<setup>/
       b. For each Primed ticker:
          i.   Screenshot: Playwright → Yahoo Finance → 4 timeframes → base64 PNGs
          ii.  Inference: full prompt payload + 4 images → API call → parse verdict
          iii. Log: write verdict to audit log
          iv.  Flag: update dashboard indicator (badge count, review queue)
       c. Clean up ephemeral screenshots
  ↓
Next hourly batch
```

#### Execution Model

- **Inline per-batch:** AI runs within each hourly batch, not as a post-run step. Every Primed name is reviewed within the same hour it surfaces.
- **Sequential per ticker:** One API call per ticker, processed in sequence. No parallelism in V1.
- **Algo independence:** If the AI pipeline fails (provider down, all screenshots fail), the algo continues unaffected. AI failure never blocks the algo.

#### Hosting

**Decision: GitHub Actions runner directly, as a separate job after the algo batch completes.**

The algo already runs in GitHub Actions. The AI pipeline runs as a second job (`ai_review`) in the same workflow: algo batch finishes and commits → AI job starts, installs Playwright, runs screenshots + API calls → writes verdicts back to the repo. No Codespaces, no external VM — the GitHub Actions runner itself supports Playwright natively.

**Why GitHub Actions runner directly:**
- **Simplest option.** The runner already has the environment needed — Playwright runs natively on GitHub Actions runners without any additional infrastructure.
- **Free for public repos.** No core-hour limits, no personal access tokens, no additional billing.
- **No terms conflict.** GitHub's terms prohibit using Codespaces as a serverless application, which is effectively what ephemeral spin-up/tear-down would be. Running directly on the Actions runner avoids this entirely.
- **Algo independence preserved.** The AI runs as a separate job with its own concurrency group, so AI work never delays the next algo batch. If the AI job fails, the algo continues unaffected.

**Verdict persistence:** Verdicts are committed to the repo (`ai/logs/`) by the Actions job. The repo is the durable store — no external database or persistent VM needed.

---

## Appendix

### A. Resolved Items (from strategy discussion)

All items from the original open list have been resolved:

- ✅ Timeframes: Weekly, Daily, 4H, 1H — all four used (§2.2)
- ✅ Verdict schema and rationale format — full JSON schema defined (§2.1, §2.4)
- ✅ Few-shot set composition and maintenance — ~6 examples, fixed-cap, survival of the fittest (§2.1)
- ✅ Shadow/audit log fields for scoring — verdict, confidence, turn_stage, strongest_signal all logged (§2.4)
- ✅ Promotion criteria — V1 is flag-only, no promotion or demotion; L1 shadow deferred (§1.2, §2.5)
- ✅ Cost and runtime — $5-15/month estimated, inline per-batch execution (§1.5, §2.6)
- ✅ Consistency — stateless full-payload calls, one ticker per call (§2.3)

### A2. Pre-Implementation Design Backlog

These items must be resolved in their own design pass **before** the spec goes to Claude Code. Nothing here is left for CC to decide.

1. ~~**Prompt caching strategy**~~ — resolved: implicit prefix caching via the Parasail provider on OpenRouter (0.5x read multiplier). No code-level cache markers needed — the stateless payload ordering (system prompt → few-shot → ticker images) already maximizes cache hits. See §2.3 for full details.
- ~~**Model selection**~~ — resolved: Qwen2.5-VL-72B via OpenRouter (V1 primary), based on E2A-Bench financial chart comprehension benchmarks. Gemma 4 26B-A4B as V2 failover. See §2.3 for full rationale.

#### Resolved from this backlog

- ~~**Algo feed trigger**~~ — resolved: AI runs inline after each hourly algo batch, picking up names the algo marked Primed in that batch. No early-trigger mechanism for V1; the time-edge problem (signal arriving ~1 day late because daily gates must confirm first) is accepted as a structural limitation of the completed-bars-only design, mitigated by manual 4H visual confirmation before entry.
- ~~**Hosting decision**~~ — resolved: GitHub Actions runner directly (§2.6). Originally Codespaces, revised after review confirmed Actions runners support Playwright natively and Codespaces adds unnecessary complexity.

### A3. V2+ Backlog

Future enhancements, explicitly not in V1 scope:

1. **Section B — Visual Rulebook** — starts empty; grows from feedback loop (§1.6) as corrections reveal recurring patterns that become distilled rules
2. **Auto-demote** — config flip from flag-only to auto-demote (§2.5); requires trust in AI judgment built during the shadow period
3. **Model-layer failover via OpenRouter** — add `fallback_models: ["google/gemma-4-26b-it"]` to config; OpenRouter handles failover natively. V1 has provider-layer failover only (automatic retries across providers hosting Qwen). Model-layer failover (fall through to Gemma if all Qwen providers are down) is a one-line config change.
4. **L1 AI shadow mode** — AI reviews all names (not just Primed) to catch L1 false positives
5. **Programmatic charts (V3)** — Python-generated charts replace Playwright screenshots

### B. Reference Documents

- `claude/Short_Bursts_AI_Strategy_Switchover_Note_2026-12-21.md` — Strategy note (why AI, conclusions, proposed L2 behavior)
- `claude/Short_Bursts_L1_Spec.md` — Short Bursts algo spec (current)
- `claude/Short_Bursts_Live_Case_Review_2026-12-10.md` — Live case reviews (AAP, AGCO, ALB) used as few-shot coaching examples
- `claude/Momentum_Continuation_V2_MASTER_SPEC_v3.md` — Momentum Continuation algo spec (for future AI coaching config)
