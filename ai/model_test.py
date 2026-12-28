"""One-off pre-launch check: one ticker, each configured model asked on its own, nothing logged.

    python -m ai.model_test TICKER --shots DIR

Unlike the orchestrator it asks the backup even when the primary answers, and ignores live_calls.
Replies are printed as GitHub notices, which can be read without a login. Delete before merging,
with .github/workflows/ai_model_test.yml and ai/model_test_ticker.txt.
"""

import argparse
import json
import os
import time

from ai import contracts
from ai.pipeline import inference

NOTICE_CHARS = 3500  # a longer notice is cut off by GitHub


def notice(title: str, text: str) -> None:
    for start in range(0, len(text), NOTICE_CHARS):
        part = text[start:start + NOTICE_CHARS].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"::notice title={title} ({start // NOTICE_CHARS + 1})::{part}", flush=True)


def ask_each(ticker: str, images: dict, coaching, config: dict) -> bool:
    """True when all answered. Sonnet is asked only here, to compare its reading with the live models'."""
    answered = True
    sonnet = {**config["backup"], "model": "claude-sonnet-5-6", "timeout_seconds": 240}
    for model in (config["primary"], config["backup"], sonnet):
        started = time.time()
        try:
            key = os.environ.get(model["api_key_env"], "").strip()
            if not key:
                raise RuntimeError(f"the secret {model['api_key_env']} is empty or missing")
            text = json.dumps(inference.review(ticker, images, coaching, model, key), indent=1)
        except contracts.InferenceError as exc:  # already redacted
            answered, text = False, f"FAILED {exc.reason}: {exc.detail}"
        except Exception as exc:  # noqa: BLE001 - the other model must still be asked
            answered, text = False, f"FAILED {type(exc).__name__}"
        notice(f"{model['model']} {ticker}", f"after {time.time() - started:.0f}s\n{text}")
    return answered


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ticker")
    parser.add_argument("--shots", required=True, help="where the four charts are kept")
    args = parser.parse_args()
    ticker = args.ticker.strip().upper()

    config = contracts.load_config()
    coaching = inference.load_coaching(config["setups"][0], config["examples"])
    if coaching.blockers:
        notice("model test", "blocked: " + "; ".join(coaching.blockers))
        return 1

    from ai.pipeline.screenshot_engine import ScreenshotEngine

    os.makedirs(args.shots, exist_ok=True)
    with ScreenshotEngine(config["bars"]) as engine:
        images = engine.capture(ticker, args.shots)
    notice("model test", f"{ticker}: 4 charts captured, {len(coaching.examples)} examples, coaching {coaching.hash}")
    return 0 if ask_each(ticker, images, coaching, config) else 1


if __name__ == "__main__":
    raise SystemExit(main())
