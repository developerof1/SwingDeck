"""One stateless vision-model call per ticker, with nothing the screener knows in it (spec 2.1, 2.3).

load_coaching() reads a setup's prompts and labeled examples from ai/coaching/; build_messages() puts that
static part first, so a provider can cache it, and this ticker's four charts last; review() posts it to any
OpenAI-compatible chat/completions endpoint and returns the validated verdict JSON.

The request is built only from the coaching files, the ticker symbol and its chart images, so the model
never sees a status or a score and cannot anchor on one (spec 1.2). Failure details are committed to a
public repo, so every one of them goes through _redact().

The shared output_format.md fixes the whole reply schema. A setup that brings its own output_format.md
still has to return verdict, confidence, attention and rationale (what the review queue, feedback and
flyout read); its other fields are passed through unchecked.
"""

import base64
import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from itertools import zip_longest

import requests

from ai import contracts

log = logging.getLogger(__name__)

HASH_CHARS = 12
DETAIL_CHARS = 400
REDACT_SCAN_CHARS = 4000  # a provider may echo megabytes of request back; only the start can be shown anyway
REDACTED = "[redacted]"

# Reply fields of the shared output format (spec A3) beyond the four every format must have.
EXHAUSTION_KEYS = ("volume", "candle_structure", "range", "macd", "divergence")

# The words around the examples and the charts. Part of the request, so part of the coaching hash.
EXAMPLE_INTRO = "Labeled example {number} of {total}: {ticker}."
EXAMPLE_ANSWER = "Expected verdict: {verdict}. Rationale: {narrative}"
CHART_LABEL = "{ticker} - {timeframe} chart:"
TICKER_ASK = "Now assess this stock: {ticker}."


@dataclass(frozen=True)
class Example:
    """One labeled case: a folder with a PNG per timeframe and a rationale.txt."""

    name: str  # folder name
    ticker: str
    verdict: str  # one of contracts.VERDICTS
    narrative: str
    images: dict  # timeframe -> PNG path
    stub: bool  # a placeholder, not a case the user labeled


@dataclass(frozen=True)
class Coaching:
    setup_id: str
    system_prompt: str
    examples: list
    hash: str
    blockers: list[str]
    shared_format: bool = True  # False when the setup has its own output_format.md


# --- coaching --------------------------------------------------------------------------------


def _read_text(path: str) -> str:
    # utf-8-sig and universal newlines: a file saved by Notepad or checked out with CRLF hashes the same.
    with open(path, encoding="utf-8-sig") as f:
        return f.read().strip()


def _load_example(folder: str, name: str) -> Example:
    """Raises ValueError saying what is wrong with the folder."""
    present = set(os.listdir(folder))  # exact names: "4H.png" would load on Windows but not on the Linux runner
    images = [f"{tf}.png" for tf in contracts.TIMEFRAMES]
    missing = [n for n in (*images, "rationale.txt") if n not in present]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")

    lines = _read_text(os.path.join(folder, "rationale.txt")).splitlines()
    for number, line in enumerate(lines):
        match = re.fullmatch(r"\s*verdict\s*:\s*(\w+)\s*", line, re.I)
        if match:
            break
    else:
        raise ValueError("rationale.txt has no 'VERDICT: YES' or 'VERDICT: NO' line")
    verdict = match[1].upper()
    narrative = "\n".join(lines[number + 1:]).strip()
    if verdict not in contracts.VERDICTS or not narrative:
        raise ValueError("rationale.txt needs 'VERDICT: YES' or 'VERDICT: NO', then the narrative below it")

    return Example(
        name=name,
        ticker=name.split("_")[0].upper(),
        verdict=verdict,
        narrative=narrative,
        images={tf: os.path.join(folder, f"{tf}.png") for tf in contracts.TIMEFRAMES},
        stub=name.lower().startswith("stub") or any(re.match(r"\s*STUB\b", line) for line in lines),
    )


def _load_examples(examples_dir: str) -> tuple[list[Example], list[str]]:
    """Every usable example folder, by name, and a line for each unusable one."""
    examples, problems = [], []
    if not os.path.isdir(examples_dir):
        return examples, problems
    for name in sorted(os.listdir(examples_dir)):
        folder = os.path.join(examples_dir, name)
        if not os.path.isdir(folder) or name.startswith((".", "_")):
            continue
        try:
            examples.append(_load_example(folder, name))
        except ValueError as exc:
            problems.append(f"example folder '{name}' is unusable: {exc}")
    return examples, problems


def _balanced(examples: list[Example], count: int) -> list[Example]:
    """Up to `count` of them, alternating YES and NO for as long as both last."""
    by_verdict = [[e for e in examples if e.verdict == v] for v in contracts.VERDICTS]
    return [e for pair in zip_longest(*by_verdict) for e in pair if e][:max(count, 0)]


def load_coaching(setup_id: str, example_count: int, coaching_dir: str = contracts.COACHING_DIR) -> Coaching:
    """Raises FileNotFoundError when <setup>/task.md (or a shared prompt file) is missing."""
    setup_dir = os.path.join(coaching_dir, setup_id)
    task = _read_text(os.path.join(setup_dir, "task.md"))
    own_format = os.path.join(setup_dir, "output_format.md")
    shared_format = not os.path.isfile(own_format)
    parts = [
        _read_text(os.path.join(coaching_dir, "preamble.md")),
        task,
        _read_text(os.path.join(coaching_dir, "output_format.md") if shared_format else own_format),
    ]
    rulebook = os.path.join(setup_dir, "rulebook.md")
    if os.path.isfile(rulebook):
        parts.append(_read_text(rulebook))
    system_prompt = "\n\n".join(p for p in parts if p)

    found, blockers = _load_examples(os.path.join(setup_dir, "examples"))
    real = [e for e in found if not e.stub]
    selected = _balanced(real, example_count)
    selected += _balanced([e for e in found if e.stub], example_count - len(selected))  # only to fill the gap

    stubs = sum(e.stub for e in selected)
    if stubs:
        blockers.append(f"{stubs} of the {len(selected)} selected examples are stubs")
    if len(real) < example_count:
        blockers.append(f"{len(real)} real labeled example(s), {example_count} configured")

    shaping = json.dumps([system_prompt, _example_parts(selected), CHART_LABEL, TICKER_ASK], sort_keys=True)
    digest = hashlib.sha256(shaping.encode("utf-8")).hexdigest()[:HASH_CHARS]
    return Coaching(setup_id, system_prompt, selected, digest, blockers, shared_format)


# --- the request -----------------------------------------------------------------------------


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


def _chart_parts(ticker: str, images: dict[str, str]) -> list[dict]:
    parts = []
    for tf in contracts.TIMEFRAMES:
        with open(images[tf], "rb") as f:
            data = base64.b64encode(f.read()).decode("ascii")
        parts.append(_text(CHART_LABEL.format(ticker=ticker, timeframe=tf)))
        parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}})
    return parts


def _example_parts(examples: list[Example]) -> list[dict]:
    parts = []
    for number, example in enumerate(examples, 1):
        parts.append(_text(EXAMPLE_INTRO.format(number=number, total=len(examples), ticker=example.ticker)))
        parts += _chart_parts(example.ticker, example.images)
        parts.append(_text(EXAMPLE_ANSWER.format(verdict=example.verdict, narrative=example.narrative)))
    return parts


def build_messages(coaching: Coaching, ticker: str, images: dict[str, str]) -> list[dict]:
    """OpenAI-compatible messages. Everything before TICKER_ASK is the same for every ticker."""
    content = _example_parts(coaching.examples)
    content.append(_text(TICKER_ASK.format(ticker=ticker)))
    content += _chart_parts(ticker, images)
    return [{"role": "system", "content": coaching.system_prompt}, {"role": "user", "content": content}]


# --- the reply -------------------------------------------------------------------------------


def _redact(detail: str, api_key: str) -> str:
    """Strips the key and anything that looks like a key or account id, then truncates. Errs on the side
    of hiding: a lost request id costs little, a published account id cannot be taken back."""
    if api_key:
        detail = detail.replace(api_key, REDACTED)
    detail = detail[:REDACT_SCAN_CHARS]
    for pattern in (
        r"(?i)\bbearer\s+[^\s\"',}]+",
        r"\b(?:sk|rk|pk|gsk|hf|nvapi)[-_][^\s\"',}]{4,}",  # API keys, masked ones included
        r"\bAIza[^\s\"',}]+",
        r"\b(?:user|org|acct|account|proj|project|cus)(?:_[A-Za-z0-9]{6,}|-(?=[A-Za-z]*\d)[A-Za-z0-9]{6,})",
        r"\b(?:projects?/|project_number:|project:)\s*[\w-]+",
        r"[\w.+-]{1,64}@[\w-]+\.[\w.-]+",
        r"(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{24,}",  # UUIDs and other long opaque ids
        r"\b\d{9,}\b",
    ):
        detail = re.sub(pattern, REDACTED, detail)
    # Whatever is named as an account, project or user: quoted, or bare with a digit in it.
    detail = re.sub(
        r"(?i)\b((?:account|organi[sz]ation|consumer|tenant|project|user)(?:[ _]id)?[\"']?[\s:=]+)"
        r"(?:['\"`][^'\"`]+['\"`]|(?=[\w-]*\d)[\w-]{6,})",
        rf"\1{REDACTED}", detail,
    )
    return " ".join(detail.split())[:DETAIL_CHARS]


def _api_error(detail: str) -> contracts.InferenceError:
    return contracts.InferenceError(contracts.ERROR_API, detail)


def _error_text(error) -> str:
    """The readable part of an OpenAI-style "error" value. OpenRouter puts the upstream reply in metadata.raw."""
    if not isinstance(error, dict):
        return str(error)
    metadata = error.get("metadata")
    raw = metadata.get("raw") if isinstance(metadata, dict) else None
    return " ".join(str(part) for part in (error.get("code"), error.get("message"), raw) if part) or json.dumps(error)


def _ask(post, url: str, headers: dict, body: dict, timeout: float) -> tuple[str, str | None]:
    """One POST. Returns the reply's text and finish_reason; raises ERROR_API for anything else."""
    try:
        response = post(url, headers=headers, json=body, timeout=timeout)
        status, raw = response.status_code, response.text
    except Exception as exc:  # network, timeout, a header requests rejects: the call failed either way
        raise _api_error(f"{type(exc).__name__}: {exc}") from None

    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if isinstance(data, list):  # some providers wrap errors in a list
        data = data[0] if data else None
    error = data.get("error") if isinstance(data, dict) else None
    if status != 200 or error:
        raise _api_error(f"HTTP {status}: {_error_text(error) if error else raw}")

    try:
        choice = data["choices"][0]
        if choice.get("error"):  # OpenRouter reports a mid-generation failure here
            raise _api_error(f"HTTP 200: {_error_text(choice['error'])}")
        content, finish = choice["message"].get("content"), choice.get("finish_reason")
    except (KeyError, IndexError, TypeError, AttributeError):
        raise _api_error(f"HTTP 200 without a reply: {raw}") from None
    if isinstance(content, list):  # content given as parts
        content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return content if isinstance(content, str) else "", finish


def _extract_json(reply: str) -> dict:
    """The one JSON object in a reply, ignoring reasoning blocks, code fences and text around it."""
    reply = re.sub(r"<(thought|thinking|think)>.*?</\1>", "", reply, flags=re.S | re.I)
    reply = re.split(r"</(?:thought|thinking|think)>", reply, flags=re.I)[-1]  # opening tag not sent back
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object")
    return json.loads(reply[start:end + 1])


def _clean_strings(value):
    """Makes model text safe for a JSON-lines file: these three separators are written unescaped and would
    split a record in two when the log is read back, and a lone surrogate cannot be written at all."""
    if isinstance(value, str):
        return re.sub("[\x85\u2028\u2029]", " ", value).encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, dict):
        return {_clean_strings(k): _clean_strings(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean_strings(v) for v in value]
    return value


def _symbol(ticker: str) -> str:
    """"NYSE:BRK.B", "$BRK-B" and "brk.b" are all BRKB."""
    return re.sub(r"[^A-Z0-9]", "", ticker.upper().split(":")[-1])


def _is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate(verdict: dict, ticker: str, shared_format: bool) -> dict:
    """The reply with letter case and the ticker spelling normalized. Raises ValueError naming every field
    that is missing or not allowed; nothing is ever filled in."""
    out = dict(verdict)
    problems = []

    def one_of(field, allowed, normalize):
        value = verdict.get(field)
        normalized = normalize(value.strip()) if isinstance(value, str) else None
        if normalized in allowed:
            out[field] = normalized
        else:
            problems.append(f"{field} must be one of {'/'.join(allowed)}, got {value!r}")

    def need_text(field):
        if not _is_text(verdict.get(field)):
            problems.append(f"{field} is missing")

    one_of("verdict", contracts.VERDICTS, str.upper)
    one_of("confidence", contracts.CONFIDENCES, str.lower)
    if not isinstance(verdict.get("attention"), bool):
        problems.append(f"attention must be true or false, got {verdict.get('attention')!r}")
    need_text("rationale")

    # A reply about another stock (an example's, say) must not be filed under this one.
    named = verdict.get("ticker")
    if named is not None or shared_format:
        if _is_text(named) and _symbol(named) == _symbol(ticker):
            out["ticker"] = ticker
        else:
            problems.append(f"ticker should be {ticker}, got {named!r}")

    if shared_format:
        one_of("turn_stage", contracts.TURN_STAGES, str.lower)
        need_text("strongest_signal")
        for field, keys in (("exhaustion_signals", EXHAUSTION_KEYS), ("timeframe_reads", contracts.TIMEFRAMES)):
            block = verdict.get(field)
            block = {k.lower(): v for k, v in block.items()} if isinstance(block, dict) else {}
            missing = [k for k in keys if not _is_text(block.get(k))]
            if missing:
                problems.append(f"{field} is missing {', '.join(missing)}")
            out[field] = block

    if problems:
        raise ValueError("; ".join(problems))
    return out


def _parse(reply: str, finish: str | None, ticker: str, shared_format: bool) -> dict:
    try:
        return _validate(_clean_strings(_extract_json(reply)), ticker, shared_format)
    except (ValueError, RecursionError) as exc:
        raise contracts.InferenceError(
            contracts.ERROR_PARSE, f"{exc} (finish_reason={finish}) reply: {reply or '(empty)'}"
        ) from None


def review(
    ticker: str, images: dict[str, str], coaching: Coaching, ai_config: dict, api_key: str,
    *, post=requests.post, sleep=time.sleep,
) -> dict:
    """The validated verdict JSON for one ticker. A failed call and an unusable reply share one budget of
    1 + retries tries; the last failure is raised as contracts.InferenceError.

    Does not look at coaching.blockers or live_calls: the caller decides whether a call may be made."""
    settings = ai_config["request"]
    api_key = api_key.strip()
    url = f"{ai_config['base_url'].rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}"}
    body = {
        "model": ai_config["primary_model"],
        "messages": build_messages(coaching, ticker, images),
        "temperature": settings["temperature"],
        "max_tokens": settings["max_tokens"],
    }

    tries = 1 + settings["retries"]
    for number in range(1, tries + 1):
        try:
            reply, finish = _ask(post, url, headers, body, settings["timeout_seconds"])
            return _parse(reply, finish, ticker, coaching.shared_format)
        except contracts.InferenceError as exc:
            failure = contracts.InferenceError(exc.reason, _redact(exc.detail, api_key))
        log.warning("%s: try %d of %d failed (%s)", ticker, number, tries, failure)
        if number < tries:
            sleep(settings["backoff_seconds"] * 2 ** (number - 1))
    raise failure  # outside the except block, so no unredacted exception is chained to it
