"""The model call: what goes into the request, what is accepted back, and what may reach a public log.
Every call goes to a fake HTTP function or a fake client; no test talks to a model."""

import base64
import json
import os
import shutil
import struct
import traceback
from types import SimpleNamespace

import pytest
import requests

from ai import contracts
from ai.pipeline import inference

SETUP = "some_setup"  # the pipeline must work for any setup folder
KEY = "sk-or-v1-0123456789abcdef0123456789abcdef"
MODEL = {
    "api": "openai", "model": "vendor/vision-model", "base_url": "https://example.test/api/v1/",
    "temperature": 0, "max_tokens": 4000, "timeout_seconds": 300, "retries": 2, "backoff_seconds": 30,
}
CLAUDE = {
    "api": "anthropic", "model": "claude-haiku-5-5", "effort": "medium",
    "max_tokens": 16000, "timeout_seconds": 120, "retries": 2, "backoff_seconds": 30,
}


def put(path, content, newline="\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = content if isinstance(content, bytes) else content.replace("\n", newline).encode("utf-8")
    with open(path, "wb") as f:
        f.write(data)


def add_example(root, name, narrative="Because the chart shows it.", newline="\n", setup=SETUP):
    folder = os.path.join(root, setup, "examples", name)
    for tf in contracts.TIMEFRAMES:
        put(os.path.join(folder, f"{tf}.png"), f"{name}-{tf}".encode())
    put(os.path.join(folder, "rationale.txt"), f"{narrative}\nSecond line.\n", newline)
    return folder


def make_coaching(root, newline="\n"):
    put(os.path.join(root, "preamble.md"), "PREAMBLE", newline)
    put(os.path.join(root, "output_format.md"), "FORMAT", newline)
    put(os.path.join(root, SETUP, "task.md"), "TASK line one\nTASK line two", newline)
    return root


@pytest.fixture
def root(tmp_path):
    return make_coaching(str(tmp_path / "coaching"))


@pytest.fixture
def images(tmp_path):
    paths = {}
    for tf in contracts.TIMEFRAMES:
        paths[tf] = str(tmp_path / "shots" / f"{tf}.png")
        put(paths[tf], f"subject-{tf}".encode())
    return paths


@pytest.fixture
def coaching(root):
    add_example(root, "AAA_1")
    add_example(root, "BBB_1")
    return inference.load_coaching(SETUP, 2, root)


def verdict(**changes):
    reply = {
        "ticker": "ALB", "verdict": "YES", "confidence": "high", "attention": True, "turn_stage": "hooked",
        "exhaustion_signals": {k: "read" for k in ("daily", "4h")},
        "strongest_signal": "4H hook", "rationale": "Selling is fading.",
        "timeframe_reads": {tf: "read" for tf in contracts.TIMEFRAMES},
    }
    reply.update(changes)
    return {k: v for k, v in reply.items() if v is not None}


class Response:
    def __init__(self, status, body):
        self.status_code = status
        self.text = body if isinstance(body, str) else json.dumps(body)


def reply(content, finish="stop"):
    content = content if isinstance(content, (str, list)) or content is None else json.dumps(content)
    return Response(200, {"choices": [{"message": {"content": content}, "finish_reason": finish}]})


class FakePost:
    """Answers with each outcome in turn, repeating the last; an exception is raised instead of returned."""

    def __init__(self, *outcomes):
        self.outcomes, self.calls, self.sleeps = list(outcomes), [], []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        outcome = self.outcomes[min(len(self.calls), len(self.outcomes)) - 1]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def run(post, coaching, images, ticker="ALB", key=KEY):
    return inference.review(ticker, images, coaching, MODEL, key, post=post, sleep=post.sleeps.append)


def failure(post, coaching, images, **kwargs):
    with pytest.raises(contracts.InferenceError) as caught:
        run(post, coaching, images, **kwargs)
    return caught.value


def data_url(raw: bytes):
    return "data:image/png;base64," + base64.b64encode(raw).decode()


# --- coaching --------------------------------------------------------------------------------


def test_system_prompt_is_in_spec_order_with_the_rulebook_last(root):
    assert inference.load_coaching(SETUP, 0, root).system_prompt == "PREAMBLE\n\nTASK line one\nTASK line two\n\nFORMAT"
    put(os.path.join(root, SETUP, "rulebook.md"), "RULEBOOK")
    assert inference.load_coaching(SETUP, 0, root).system_prompt.endswith("FORMAT\n\nRULEBOOK")


def test_a_setup_may_override_the_output_format(root):
    assert inference.load_coaching(SETUP, 0, root).shared_format
    put(os.path.join(root, SETUP, "output_format.md"), "OWN FORMAT")
    own = inference.load_coaching(SETUP, 0, root)
    assert own.system_prompt.endswith("OWN FORMAT") and not own.shared_format


def test_a_setup_without_a_task_is_refused(root):
    with pytest.raises(FileNotFoundError):
        inference.load_coaching("no_such_setup", 6, root)


def test_examples_are_sent_in_folder_order_and_capped(root):
    for name in ("E_1", "C_1", "A_1", "D_1", "B_1"):
        add_example(root, name)
    picked = inference.load_coaching(SETUP, 4, root)
    assert [e.name for e in picked.examples] == ["A_1", "B_1", "C_1", "D_1"]
    assert picked.blockers == []
    assert picked.examples[0].ticker == "A"
    assert picked.examples[0].narrative == "Because the chart shows it.\nSecond line."


def test_stubs_only_fill_the_gap_and_block_live_calls(root):
    add_example(root, "stub_1")
    add_example(root, "stub_2")
    add_example(root, "ZZZ_1")
    mixed = inference.load_coaching(SETUP, 2, root)
    assert [e.name for e in mixed.examples] == ["ZZZ_1", "stub_1"]
    assert mixed.blockers == ["1 of the 2 selected examples are stubs", "1 real labeled example(s), 2 configured"]
    add_example(root, "YYY_1")
    assert inference.load_coaching(SETUP, 2, root).blockers == []  # the stubs are still there, but not selected


def test_a_stub_line_marks_a_renamed_folder(root):
    folder = add_example(root, "AAA_1")
    put(os.path.join(folder, "rationale.txt"), "STUB: not real\nwords")
    assert inference.load_coaching(SETUP, 1, root).examples[0].stub


def test_fewer_real_examples_than_configured_blocks(root):
    add_example(root, "AAA_1")
    assert inference.load_coaching(SETUP, 6, root).blockers == ["1 real labeled example(s), 6 configured"]


@pytest.mark.parametrize("damage", [
    lambda folder: [os.remove(os.path.join(folder, f"{tf}.png")) for tf in contracts.TIMEFRAMES],
    lambda folder: os.remove(os.path.join(folder, "rationale.txt")),
    lambda folder: os.rename(os.path.join(folder, "4h.png"), os.path.join(folder, "4H.png")),
    lambda folder: put(os.path.join(folder, "rationale.txt"), "\n"),
    lambda folder: put(os.path.join(folder, "rationale.txt"), "VERDICT: YES\nwords"),
    lambda folder: put(os.path.join(folder, "rationale.txt"), "Daily: basing.\n verdict : no\n"),
    lambda folder: put(os.path.join(folder, "rationale.txt"), b"words\n\x97 not utf-8"),
])
def test_an_unusable_example_folder_blocks_instead_of_vanishing(root, damage):
    add_example(root, "AAA_1")
    damage(add_example(root, "BBB_1"))
    loaded = inference.load_coaching(SETUP, 1, root)
    assert [e.name for e in loaded.examples] == ["AAA_1"]
    assert len(loaded.blockers) == 1 and "BBB_1" in loaded.blockers[0]


def test_hash_is_stable_across_machines_and_tracks_everything_but_the_ticker(tmp_path, images):
    def build(name, newline="\n"):
        base = make_coaching(str(tmp_path / name), newline)
        add_example(base, "AAA_1", newline=newline)
        return base

    first = build("one")
    original = inference.load_coaching(SETUP, 1, first).hash
    assert len(original) == inference.HASH_CHARS
    assert inference.load_coaching(SETUP, 1, first).hash == original
    assert inference.load_coaching(SETUP, 1, build("two", "\r\n")).hash == original  # other path, CRLF

    for path, content in [
        (os.path.join(SETUP, "task.md"), "another task"),
        ("preamble.md", "another preamble"),
        (os.path.join(SETUP, "rulebook.md"), "a rule"),
        (os.path.join(SETUP, "examples", "AAA_1", "daily.png"), b"another image"),
        (os.path.join(SETUP, "examples", "AAA_1", "rationale.txt"), "another reading"),
    ]:
        base = str(tmp_path / "changed")
        shutil.copytree(first, base)
        put(os.path.join(base, path), content)
        assert inference.load_coaching(SETUP, 1, base).hash != original, path
        shutil.rmtree(base)


def test_shipped_coaching_loads_with_stubs_and_blocks_live_calls():
    config = contracts.load_config()
    for setup in config["setups"]:
        shipped = inference.load_coaching(setup, config["examples"])
        assert len(shipped.examples) == config["examples"]
        real = [e for e in shipped.examples if not e.stub]
        assert bool(shipped.blockers) == (len(real) < config["examples"])


# --- the request -----------------------------------------------------------------------------


def test_messages_put_the_static_prefix_first_and_this_tickers_charts_last(coaching, images):
    system, user = inference.build_messages(coaching, "ALB", images)
    assert (system["role"], user["role"]) == ("system", "user")
    assert system["content"] == coaching.system_prompt

    content = user["content"]
    urls = [p["image_url"]["url"] for p in content if p["type"] == "image_url"]
    expected = [f"{name}-{tf}".encode() for name in ("AAA_1", "BBB_1") for tf in contracts.TIMEFRAMES]
    expected += [f"subject-{tf}".encode() for tf in contracts.TIMEFRAMES]
    assert urls == [data_url(raw) for raw in expected]
    assert [p["text"] for p in content[-9:] if p["type"] == "text"] == [
        "Now assess this stock: ALB.", "ALB - weekly chart:", "ALB - daily chart:", "ALB - 4h chart:",
        "ALB - 1h chart:",
    ]
    other = inference.build_messages(coaching, "NVDA", images)[1]["content"]
    assert other[:-9] == content[:-9]


def test_an_example_may_be_one_chart_while_the_judged_ticker_has_all_four(root, images):
    folder = add_example(root, "AAA_1")
    for tf in contracts.TIMEFRAMES:
        if tf != "4h":
            os.remove(os.path.join(folder, f"{tf}.png"))
    loaded = inference.load_coaching(SETUP, 1, root)
    assert loaded.blockers == []
    content = inference.build_messages(loaded, "ALB", images)[1]["content"]
    urls = [p["image_url"]["url"] for p in content if p["type"] == "image_url"]
    assert urls == [data_url(b"AAA_1-4h")] + [data_url(f"subject-{tf}".encode()) for tf in contracts.TIMEFRAMES]
    assert [p["text"] for p in content[:2]] == ["Chart-reading example 1 of 1: AAA.", "AAA - 4h chart:"]


def test_request_carries_only_model_messages_and_settings(coaching, images):
    post = FakePost(reply(verdict()))
    run(post, coaching, images, key=f" {KEY}\n")
    url, kwargs = post.calls[0]
    assert url == "https://example.test/api/v1/chat/completions"
    assert kwargs["headers"] == {"Authorization": f"Bearer {KEY}"}
    assert kwargs["timeout"] == 300 and kwargs["stream"] is True
    assert set(kwargs["json"]) == {"model", "messages", "temperature", "max_tokens", "stream"}
    assert kwargs["json"]["model"] == "vendor/vision-model"
    assert kwargs["json"]["messages"] == inference.build_messages(coaching, "ALB", images)


def test_pipeline_code_names_no_setup():
    folder = os.path.dirname(inference.__file__)
    setups = [n for n in os.listdir(contracts.COACHING_DIR) if os.path.isdir(os.path.join(contracts.COACHING_DIR, n))]
    for module in ("inference.py", "verdict_logger.py"):
        with open(os.path.join(folder, module), encoding="utf-8") as f:
            source = f.read().lower()
        assert not [s for s in [*setups, "short burst", "momentum"] if s in source]


# --- the reply -------------------------------------------------------------------------------


@pytest.mark.parametrize("wrap", [
    "{}",
    "```json\n{}\n```",
    "```\n{}\n```",
    "<thought>Weighing {{the}} 4H.</thought>```json\n{}\n```",
    "<think>\nmaybe {{\"verdict\": \"NO\"}}\n</think>\n\n{}",
    "thinking with a stray {{brace</think>{}",
    "Here is my assessment:\n{}\n",
])
def test_wrapped_replies_are_read(coaching, images, wrap):
    post = FakePost(reply(wrap.format(json.dumps(verdict()))))
    assert run(post, coaching, images) == verdict()
    assert len(post.calls) == 1


def test_harmless_variation_is_normalized_and_extra_fields_kept(coaching, images):
    sloppy = verdict(
        ticker="NYSE:alb", verdict=" yes ", confidence="High", turn_stage="Hooked", extra="kept",
        timeframe_reads={"Weekly": "w", "Daily": "d", "4H": "f", "1H": "o"},
    )
    result = run(FakePost(reply(sloppy)), coaching, images)
    assert (result["ticker"], result["verdict"], result["confidence"], result["turn_stage"]) == (
        "ALB", "YES", "high", "hooked",
    )
    assert result["timeframe_reads"] == {"weekly": "w", "daily": "d", "4h": "f", "1h": "o"}
    assert result["extra"] == "kept"


def test_reply_content_given_as_parts_is_read(coaching, images):
    post = FakePost(reply([{"type": "text", "text": json.dumps(verdict())}]))
    assert run(post, coaching, images)["verdict"] == "YES"


def test_line_separators_in_model_text_cannot_break_the_log(coaching, images, tmp_path):
    result = run(FakePost(reply(verdict(rationale="one\u2028two\u2029three\x85four \ud800"))), coaching, images)
    path = str(tmp_path / "history.jsonl")
    record = contracts.verdict_record(
        SETUP, "ALB", "2026-12-01", result, reviewed_at="t", captured_at="t", model="m", coaching_hash="h",
    )
    contracts.append_record(path, record)
    assert contracts.read_records(path) == [record]
    assert result["rationale"] == "one two three four ?"


@pytest.mark.parametrize("field", list(verdict()))
def test_every_field_of_the_shared_format_is_required(coaching, images, field):
    error = failure(FakePost(reply(verdict(**{field: None}))), coaching, images)
    assert error.reason == contracts.ERROR_PARSE and field in error.detail


@pytest.mark.parametrize("changes, named", [
    ({"verdict": "YES or NO"}, "verdict"),
    ({"verdict": "MAYBE"}, "verdict"),
    ({"confidence": "very high"}, "confidence"),
    ({"attention": "true"}, "attention"),
    ({"attention": 1}, "attention"),
    ({"turn_stage": "turning"}, "turn_stage"),
    ({"rationale": "  "}, "rationale"),
    ({"ticker": "AAA"}, "ticker"),  # an example's ticker: the model read the wrong chart
    ({"exhaustion_signals": {"daily": "read"}}, "4h"),
    ({"timeframe_reads": {"weekly": "w", "daily": "d", "4h": "f"}}, "1h"),
    ({"timeframe_reads": "all weak"}, "timeframe_reads"),
])
def test_values_outside_the_format_are_parse_errors(coaching, images, changes, named):
    post = FakePost(reply(verdict(**changes)))
    error = failure(post, coaching, images)
    assert error.reason == contracts.ERROR_PARSE and named in error.detail
    assert len(post.calls) == 3


@pytest.mark.parametrize("content", ["", None, "no json here", '{"verdict": "YES",', "[1, 2]", "{} and {}"])
def test_unreadable_replies_are_retried_then_parse_errors(coaching, images, content):
    post = FakePost(reply(content, finish="length"))
    error = failure(post, coaching, images)
    assert error.reason == contracts.ERROR_PARSE and "finish_reason=length" in error.detail
    assert len(post.calls) == 3 and post.sleeps == [30, 60]


def test_an_overridden_format_only_requires_the_common_fields(root, images):
    put(os.path.join(root, SETUP, "output_format.md"), "OWN FORMAT")
    own = inference.load_coaching(SETUP, 0, root)
    minimal = {"verdict": "no", "confidence": "low", "attention": False, "rationale": "Still falling."}
    result = run(FakePost(reply({**minimal, "turn_stage": "their own scale"})), own, images)
    assert result == {**minimal, "verdict": "NO", "turn_stage": "their own scale"}
    for field in minimal:
        partial = {k: v for k, v in minimal.items() if k != field}
        assert field in failure(FakePost(reply(partial)), own, images).detail
    assert "ticker" in failure(FakePost(reply({**minimal, "ticker": "NVDA"})), own, images).detail


@pytest.mark.parametrize("outcome, shown", [
    (requests.ConnectionError("refused"), "ConnectionError: refused"),
    (requests.Timeout("timed out"), "Timeout: timed out"),
    (TimeoutError("socket"), "TimeoutError"),
    (Response(500, "<html>bad gateway</html>"), "HTTP 500: <html>bad gateway</html>"),
    (Response(401, {"error": {"code": 401, "message": "No auth"}}), "HTTP 401: 401 No auth"),
    (Response(404, {"detail": "Not Found"}), "HTTP 404"),
    (Response(200, {"error": {"code": 429, "message": "Provider returned error",
                              "metadata": {"raw": "rate limited"}}}), "429 Provider returned error rate limited"),
    (Response(503, [{"error": {"code": 503, "message": "high demand"}}]), "HTTP 503: 503 high demand"),
    (Response(200, [{"error": "quota"}]), "HTTP 200: quota"),
    (Response(200, {"choices": [{"error": {"message": "upstream died"}, "message": {"content": "{"}}]}),
     "upstream died"),
    (Response(200, {"choices": []}), "without a reply"),
    (Response(200, "not json"), "without a reply: not json"),
])
def test_failed_calls_are_retried_with_backoff_then_api_errors(coaching, images, outcome, shown):
    post = FakePost(outcome)
    error = failure(post, coaching, images)
    assert error.reason == contracts.ERROR_API and shown in error.detail
    assert len(post.calls) == 3 and post.sleeps == [30, 60]


def test_a_retry_that_succeeds_returns_the_verdict(coaching, images):
    post = FakePost(requests.Timeout("slow"), reply("oops"), reply(verdict()))
    assert run(post, coaching, images)["verdict"] == "YES"
    assert len(post.calls) == 3 and post.sleeps == [30, 60]


def test_the_last_failure_decides_the_reason(coaching, images):
    post = FakePost(Response(500, "x"), Response(500, "x"), reply("oops"))
    assert failure(post, coaching, images).reason == contracts.ERROR_PARSE


# --- what may reach a public log --------------------------------------------------------------


@pytest.mark.parametrize("secret", [
    KEY,
    "sk-or-v1-abc...xyz9",
    "AIzaSyD-1234567890abcdefghijk",
    "nvapi-AbCdEf0123456789",
    "user_2abcDEF456ghiJKL",
    "org-Ab12Cd34Ef56",
    "proj_Ab12Cd34Ef56",
    "projects/123456789012",
    "project_number:123456789012",
    "123456789012",
    "someone@example.com",
    "1f0e8c2a-7b3d-4e5f-9a10-2b3c4d5e6f70",
])
def test_keys_and_account_ids_never_reach_the_error(coaching, images, caplog, secret):
    body = {"error": {"code": 429, "message": f"Quota exceeded for account '{secret}', retry later",
                      "metadata": {"raw": f"consumer {secret} is over limit"}}}
    for outcome in (Response(429, body), requests.ConnectionError(f"failed for {secret}"), reply(f"oh {secret} no")):
        error = failure(FakePost(outcome), coaching, images)
        shown = error.detail + str(error) + "".join(traceback.format_exception(error)) + caplog.text
        assert secret not in shown
        assert error.__context__ is None and error.__cause__ is None


@pytest.mark.parametrize("named", [
    "account 'Zx81Qp0Lm'", "for account Zx81Qp0Lm", '"user_id": "Zx81Qp0Lm"', "consumer Zx81Qp0Lm",
    "organization=Zx81Qp0Lm", "project `my-swing-project`",
])
def test_a_short_id_is_hidden_when_it_is_named_as_an_account(coaching, images, named):
    error = failure(FakePost(Response(403, f"denied: {named}.")), coaching, images)
    assert "Zx81Qp0Lm" not in error.detail and "swing" not in error.detail


def test_an_ordinary_provider_message_stays_readable(coaching, images):
    message = "google/gemma-4-31b-it:free is temporarily rate-limited upstream. Retry shortly, or add your own key."
    error = failure(FakePost(Response(429, {"error": {"code": 429, "message": message}})), coaching, images)
    assert error.detail == f"HTTP 429: 429 {message}"


def test_the_api_key_is_hidden_whatever_it_looks_like(coaching, images):
    error = failure(FakePost(Response(401, "bad key plainkey1")), coaching, images, key="plainkey1")
    assert "plainkey1" not in error.detail and inference.REDACTED in error.detail


def test_details_are_short_single_lines(coaching, images):
    error = failure(FakePost(Response(500, "word\n" * 100_000)), coaching, images)
    assert len(error.detail) == inference.DETAIL_CHARS and "\n" not in error.detail
    echoed = failure(FakePost(Response(400, "bad image " + "QUJD1234" * 200_000)), coaching, images)
    assert "QUJD1234" not in echoed.detail


# --- a streamed reply -------------------------------------------------------------------------


class Stream:
    """A reply that arrives as server-sent events, read with iter_lines() as requests gives them."""

    status_code = 200

    def __init__(self, *chunks, done=True):
        events = [": keep-alive", ""] + [f"data: {json.dumps(c, ensure_ascii=False)}" for c in chunks]
        self.lines = [line.encode("utf-8") for line in events + (["data: [DONE]"] if done else [])]

    def iter_lines(self):
        return iter(self.lines)

    @property
    def text(self):
        raise AssertionError("a streamed reply must be read line by line")


def piece(content, finish=None):
    return {"choices": [{"delta": {"content": content}, "finish_reason": finish}]}


def test_a_streamed_reply_is_put_back_together(coaching, images):
    text = "<thought>the 4H</thought>" + json.dumps(verdict(rationale="Fading \u2013 slowly."), ensure_ascii=False)
    post = FakePost(Stream(piece(text[:40]), piece(text[40:]), piece("", "stop")))
    assert run(post, coaching, images)["rationale"] == "Fading \u2013 slowly."


@pytest.mark.parametrize("outcome, shown", [
    (Stream(piece("{"), done=False), "without a finish reason"),
    (Stream(piece("{"), {"error": {"code": 503, "message": "high demand"}}), "503 high demand"),
    (Stream([{"error": {"code": 503, "message": "wrapped in a list"}}]), "503 wrapped in a list"),
])
def test_a_broken_stream_is_an_api_error(coaching, images, outcome, shown):
    error = failure(FakePost(outcome), coaching, images)
    assert error.reason == contracts.ERROR_API and shown in error.detail


def test_a_stream_that_never_ends_is_cut_off(coaching, images, monkeypatch):
    ticks = iter(range(0, 10_000, 200))
    monkeypatch.setattr(inference.time, "monotonic", lambda: next(ticks))
    error = failure(FakePost(Stream(*[piece("x")] * 5)), coaching, images)
    assert error.reason == contracts.ERROR_API and "not finished after 300 seconds" in error.detail


# --- the Anthropic model ----------------------------------------------------------------------


def message(*blocks, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(**b) for b in blocks])


def answer(text=None, stop="end_turn"):
    text = json.dumps(verdict()) if text is None else text
    return message({"type": "thinking", "thinking": ""}, {"type": "text", "text": text}, stop=stop)


class FakeClient:
    """client.messages.stream(...) answering with each outcome in turn, repeating the last."""

    def __init__(self, *outcomes):
        self.outcomes, self.calls, self.sleeps, self.messages = list(outcomes), [], [], self

    def stream(self, **body):
        self.calls.append(body)
        outcome = self.outcomes[min(len(self.calls), len(self.outcomes)) - 1]
        if isinstance(outcome, BaseException):
            raise outcome

        class Manager:
            def __enter__(self):
                return SimpleNamespace(get_final_message=lambda: outcome)

            def __exit__(self, *exc):
                return False

        return Manager()


def run_claude(client, coaching, images):
    return inference.review("ALB", images, coaching, CLAUDE, KEY, client=client, sleep=client.sleeps.append)


def test_claude_gets_the_same_prompt_and_images_and_no_temperature(coaching, images):
    client = FakeClient(answer())
    assert run_claude(client, coaching, images) == verdict()
    body = client.calls[0]
    assert set(body) == {"model", "max_tokens", "system", "messages", "output_config"}
    assert (body["model"], body["max_tokens"], body["output_config"]) == (
        "claude-haiku-5-5", 16000, {"effort": "medium"},
    )
    system, user = inference.build_messages(coaching, "ALB", images)
    assert body["system"] == system["content"]
    (turn,) = body["messages"]
    assert turn["role"] == "user" and len(turn["content"]) == len(user["content"])
    for ours, theirs in zip(user["content"], turn["content"]):
        if ours["type"] == "text":
            assert theirs == ours
        else:
            source = theirs["source"]
            assert (theirs["type"], source["type"], source["media_type"]) == ("image", "base64", "image/png")
            assert ours["image_url"]["url"].endswith("," + source["data"])


@pytest.mark.parametrize("outcome, reason, shown", [
    (answer(stop="refusal"), contracts.ERROR_API, "refusal"),
    (answer("not json", stop="max_tokens"), contracts.ERROR_PARSE, "finish_reason=max_tokens"),
    (ConnectionError(f"failed with {KEY}"), contracts.ERROR_API, "ConnectionError: failed with"),
])
def test_claude_failures_are_retried_and_redacted(coaching, images, outcome, reason, shown):
    client = FakeClient(outcome)
    with pytest.raises(contracts.InferenceError) as caught:
        run_claude(client, coaching, images)
    assert caught.value.reason == reason and shown in caught.value.detail
    assert KEY not in caught.value.detail
    assert len(client.calls) == 3 and client.sleeps == [30, 60]


def test_the_real_sdk_accepts_the_request_and_reads_the_reply(coaching, images, monkeypatch):
    """The installed package, with its network replaced: nothing leaves this process."""
    anthropic = pytest.importorskip("anthropic")
    httpx2 = pytest.importorskip("httpx2")
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    sent = []
    events = [
        ("message_start", {"message": {"id": "msg_1", "type": "message", "role": "assistant",
                                       "model": CLAUDE["model"], "content": [], "stop_reason": None,
                                       "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}}),
        ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": json.dumps(verdict())}}),
        ("content_block_stop", {"index": 0}),
        ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None},
                           "usage": {"output_tokens": 5}}),
        ("message_stop", {}),
    ]
    body = "".join(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n" for name, data in events)

    def handler(request):
        sent.append(request)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())

    client = anthropic.Anthropic(
        api_key="test-key", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(handler))
    )
    assert inference.review("ALB", images, coaching, CLAUDE, "test-key", client=client) == verdict()
    request = json.loads(sent[0].content)
    assert request["stream"] is True and request["output_config"] == {"effort": "medium"}
    assert "temperature" not in request

    built = inference.anthropic_client("test-key", 120)
    assert built.max_retries == 0 and built.timeout == 120


def test_an_unknown_api_is_refused(coaching, images):
    with pytest.raises(ValueError, match="unknown api"):
        inference.review("ALB", images, coaching, {**MODEL, "api": "other"}, KEY)


# --- pacing and the shipped settings ----------------------------------------------------------


def test_requests_to_a_paced_model_are_kept_apart(coaching, images):
    now, waits = [0.0], []

    def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    pacer = inference.Pacer(60, sleep=sleep, clock=lambda: now[0])
    post = FakePost(reply(verdict()))
    for _ in range(3):
        inference.review("ALB", images, coaching, MODEL, KEY, post=post, pacer=pacer)
        now[0] += 10
    assert waits == [50, 50]
    now[0] += 100
    inference.review("ALB", images, coaching, MODEL, KEY, post=post, pacer=pacer)
    assert waits == [50, 50]


def test_the_shipped_models_are_gemma_then_haiku():
    config = contracts.load_config()
    primary, backup = config["primary"], config["backup"]
    assert (primary["api"], primary["model"], primary["api_key_env"]) == ("openai", "gemma-4-31b-it", "GEMINI_API_KEY")
    assert (backup["api"], backup["model"], backup["api_key_env"]) == (
        "anthropic", "claude-haiku-5-5", "ANTHROPIC_API_KEY",
    )
    assert "temperature" not in backup and primary["retries"] == 2
    assert primary["min_seconds_between_requests"] >= 60 and config["live_calls"] is False
    shared = inference.load_coaching(config["setups"][0], 0).system_prompt
    assert all(f"- {stage}: " in shared for stage in contracts.TURN_STAGES)


# --- example images ----------------------------------------------------------------------------


def png_head(width, height):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height)


@pytest.mark.parametrize("content, problem", [
    (png_head(1280, 800), None),
    (png_head(2560, 1600), "2560x1600"),
    (png_head(800, 2001), "800x2001"),
    (b"\xff\xd8\xff\xe0 jpeg", "JPEG"),
])
def test_an_example_image_a_model_would_refuse_blocks(root, content, problem):
    put(os.path.join(add_example(root, "AAA_1"), "daily.png"), content)
    blockers = inference.load_coaching(SETUP, 1, root).blockers
    if problem is None:
        assert blockers == []
    else:
        assert any("daily.png" in b and problem in b for b in blockers)
