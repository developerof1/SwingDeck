"""One stateless vision-model call per ticker, with nothing the screener knows in it (spec 2.1, 2.3).

load_coaching() reads a setup's prompts and labeled examples from ai/coaching/; build_messages() puts that
static part first, so a provider can cache it, and this ticker's four charts last; review() sends it to one
model (a block of ai/config.yaml) and returns the validated verdict JSON. Both kinds of model get the same
prompt and images: `api: openai` is any OpenAI-compatible chat/completions endpoint, `api: anthropic` goes
through Anthropic's SDK. Which model is asked, and when, is the orchestrator's business.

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
import struct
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
MAX_IMAGE_SIDE = 2000  # Anthropic's limit for each image when a request holds more than 20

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


def _image_problem(path: str) -> str | None:
    """Why a model would refuse this example image, if that can be told from its first bytes."""
    with open(path, "rb") as f:
        head = f.read(24)
    if head.startswith(b"\xff\xd8\xff"):
        return "is a JPEG saved as .png"
    if head.startswith(b"\x89PNG\r\n\x1a\n") and len(head) == 24:
        width, height = struct.unpack(">II", head[16:24])
        if max(width, height) > MAX_IMAGE_SIDE:
            return f"is {width}x{height} px; the limit is {MAX_IMAGE_SIDE} px a side"
    return None


def _load_example(folder: str, name: str) -> Example:
    """Raises ValueError saying what is wrong with the folder."""
    present = set(os.listdir(folder))  # exact names: "4H.png" would load on Windows but not on the Linux runner
    images = [f"{tf}.png" for tf in contracts.TIMEFRAMES]
    missing = [n for n in (*images, "rationale.txt") if n not in present]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    for image in images:
        problem = _image_problem(os.path.join(folder, image))
        if problem:
            raise ValueError(f"{image} {problem}")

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


def _read_body(response, timeout: float) -> str:
    """The whole reply as text. A streamed one is read line by line, under one deadline for all of it:
    the request's own timeout only limits the gap between two pieces."""
    if response.status_code != 200 or not hasattr(response, "iter_lines"):
        return response.text
    deadline = time.monotonic() + timeout
    lines = []
    for line in response.iter_lines():
        if time.monotonic() > deadline:
            raise TimeoutError(f"reply not finished after {timeout} seconds")
        lines.append(line.decode("utf-8", "replace") if isinstance(line, bytes) else line)
    return "\n".join(lines)


def _join_stream(raw: str) -> dict:
    """A streamed (server-sent events) reply, put back into the shape of a plain one."""
    parts, finish = [], None
    for line in raw.split("\n"):
        if not line.startswith("data:"):
            continue  # blank lines and keep-alive comments
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            chunk = json.loads(payload)
        except ValueError:
            continue
        if isinstance(chunk, list):
            chunk = chunk[0] if chunk else {}
        if chunk.get("error"):
            return chunk
        for choice in chunk.get("choices") or []:
            if choice.get("error"):
                return {"error": choice["error"]}
            parts.append((choice.get("delta") or {}).get("content") or "")
            finish = choice.get("finish_reason") or finish
    if not finish:
        return {"error": "the stream ended without a finish reason"}
    return {"choices": [{"message": {"content": "".join(parts)}, "finish_reason": finish}]}


def _ask_openai(post, url: str, headers: dict, body: dict, timeout: float) -> tuple[str, str | None]:
    """One POST. Returns the reply's text and finish_reason; raises ERROR_API for anything else."""
    try:
        response = post(url, headers=headers, json=body, timeout=timeout, stream=True)
        status, raw = response.status_code, _read_body(response, timeout)
    except Exception as exc:  # network, timeout, a header requests rejects: the call failed either way
        raise _api_error(f"{type(exc).__name__}: {exc}") from None

    if raw.lstrip().startswith(("data:", ":")):
        data = _join_stream(raw)
    else:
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


def _anthropic_content(content: list[dict]) -> list[dict]:
    """The same text and images, as Anthropic's content blocks."""
    blocks = []
    for part in content:
        if part["type"] == "image_url":
            header, data = part["image_url"]["url"].split(",", 1)
            media_type = header.removeprefix("data:").removesuffix(";base64")
            part = {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}
        blocks.append(part)
    return blocks


def anthropic_client(api_key: str, timeout: float):
    """Imported here so that only a run that needs the backup needs the package."""
    import anthropic

    # No retries inside the SDK: review() counts every try itself.
    return anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=0)


def _ask_anthropic(client, body: dict) -> tuple[str, str | None]:
    """One streamed message. Returns its text and stop_reason; raises ERROR_API for anything else."""
    try:
        with client.messages.stream(**body) as stream:
            message = stream.get_final_message()
    except Exception as exc:  # the SDK's API and connection errors, and anything it fails on
        status = getattr(exc, "status_code", None)
        where = f" HTTP {status}" if status else ""
        raise _api_error(f"{type(exc).__name__}{where}: {exc}") from None
    if message.stop_reason == "refusal":
        raise _api_error("the model declined to answer (stop_reason=refusal)")
    text = "".join(block.text for block in message.content if block.type == "text")
    return text, message.stop_reason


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


class Pacer:
    """Keeps the requests to one model at least `gap` seconds apart, across names, for a model whose free
    limit is counted by the minute."""

    def __init__(self, gap: float, *, sleep=time.sleep, clock=time.monotonic):
        self.gap, self._sleep, self._clock, self._last = gap, sleep, clock, None

    def wait(self) -> None:
        if self._last is not None:
            remaining = self.gap - (self._clock() - self._last)
            if remaining > 0:
                self._sleep(remaining)
        self._last = self._clock()


def review(
    ticker: str, images: dict[str, str], coaching: Coaching, model: dict, api_key: str,
    *, post=requests.post, client=None, sleep=time.sleep, pacer: Pacer | None = None,
) -> dict:
    """The validated verdict JSON for one ticker from one model, `model` being its block in the config. A
    failed call and an unusable reply share one budget of 1 + retries tries; the last failure is raised
    as contracts.InferenceError.

    Does not look at coaching.blockers or live_calls: the caller decides whether a call may be made."""
    api_key = api_key.strip()
    system, user = build_messages(coaching, ticker, images)
    if model["api"] == "anthropic":
        client = client or anthropic_client(api_key, model["timeout_seconds"])
        # No temperature: Claude rejects any value but its own default.
        body = {
            "model": model["model"],
            "max_tokens": model["max_tokens"],
            "system": system["content"],
            "messages": [{"role": "user", "content": _anthropic_content(user["content"])}],
            "output_config": {"effort": model["effort"]},
        }
        ask = lambda: _ask_anthropic(client, body)
    elif model["api"] == "openai":
        url = f"{model['base_url'].rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}
        body = {
            "model": model["model"],
            "messages": [system, user],
            "temperature": model["temperature"],
            "max_tokens": model["max_tokens"],
            "stream": True,
        }
        ask = lambda: _ask_openai(post, url, headers, body, model["timeout_seconds"])
    else:
        raise ValueError(f"unknown api '{model['api']}' in ai/config.yaml (openai or anthropic)")

    tries = 1 + model["retries"]
    for number in range(1, tries + 1):
        if pacer:
            pacer.wait()
        try:
            reply, finish = ask()
            return _parse(reply, finish, ticker, coaching.shared_format)
        except contracts.InferenceError as exc:
            failure = contracts.InferenceError(exc.reason, _redact(exc.detail, api_key))
        log.warning("%s: %s try %d of %d failed (%s)", ticker, model["model"], number, tries, failure)
        if number < tries:
            sleep(model["backoff_seconds"] * 2 ** (number - 1))
    raise failure  # outside the except block, so no unredacted exception is chained to it
