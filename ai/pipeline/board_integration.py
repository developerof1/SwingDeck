"""What a verdict does to the board (spec 2.5). V1 only flags, and flagging needs no work here: the
dashboard reads ai/logs/dashboard.jsonl, which verdict_logger has already written. Auto-demote is the
one other behaviour the spec names; it is not built, so asking for it stops the run before any model
call rather than silently flagging."""

FLAG = "flag"


def check_behavior(behavior: str) -> None:
    if behavior != FLAG:
        raise ValueError(f"ai.behavior {behavior!r} is not built; V1 supports only {FLAG!r}")
