"""Explicit, once-only roster refresh. Model activity is an opt-in per invocation."""
from __future__ import annotations

from .act import Act


def run(args, main):
    if args.act:
        raise ValueError("Use refresh for the roster or -a SLUG pull for one artist")
    failed = []
    def step(params):
        try:
            if not main(params):
                return
        except Exception as exc:
            print(f"Step failed ({type(exc).__name__})")
        failed.append(" ".join(params))

    active = [a for a in Act.all() if a.daily]
    for a in active:
        prefix = ["-a",a.slug]
        if args.youtube:
            if (a.sources.get("youtube") or {}).get("videos"):
                step(prefix+["pull","--no-calls","--only","youtube"]+(["--react"] if args.with_agents else []))
            continue
        step(prefix+["calls","scan"]+(["--thread"] if args.with_agents else []))
        step(prefix+["pull","--no-calls"]+(["--react"] if args.with_agents else []))
        if args.with_agents:
            step(prefix+["sync"])
        step(prefix+["batch"])
    step(["dashboard"])
    for problem in failed:
        print(f"Check command · mimh {problem}")
    return 1 if failed else 0
