"""Model routes: which model each desk job runs on, and what a month of it costs.

Agent runs (`mimh run`) call tools, so they stay on Claude through brain.py and are
metered by `mimh report`. The jobs below only read text and write text, so they can
run on any OpenAI-compatible endpoint. Hyperbolic is listed as the low-cost default.

Nothing here sends, posts or pays. Every job returns a draft or a summary for a
person to review. Comment and stream jobs cover accounts and shows you run, with
real audiences only.

Rates are USD per million tokens, read from hyperbolic.ai/inference on 15 December
2026. Prices change, so check them before you rely on a monthly figure. The monthly
volumes are assumptions written next to each job. Change them for your roster.
"""
from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass

RATES_READ = "2026-12-15"
RATES_SOURCE = "https://hyperbolic.ai/inference"
AGENT_MODEL = "claude-opus-5-5"

PROVIDERS = {
    "hyperbolic": {
        "base_url": "https://api.hyperbolic.ai/inference/v1",
        "key_env": "HYPERBOLIC_API_KEY",
        "note": "OpenAI-compatible Chat Completions with streaming. Keys start with sk_live_. "
                "Prepaid credits; personal accounts need the Pro tier (a one-time deposit of $5 or more).",
    },
}

# model: (input, output, cached input), USD per million tokens. All listed as text models.
RATES = {
    "deepseek-v4-flash-0731": (0.06, 0.18, 0.015),
    "glm-5.3-flash": (0.08, 0.28, 0.016),
    "qwen3.8-27b": (0.13, 1.40, 0.044),
    "mimo-v2.6-flash": (0.14, 0.28, 0.0028),
    "deepseek-v4.1-flash": (0.15, 0.60, 0.003),
    "minimax-m3": (0.30, 1.20, 0.06),
    "nemotron-3-ultra-550b-a55b": (0.50, 2.20, 0.10),
    "hy4-preview": (0.834, 2.501, 0.042),
    "step-5-preview": (1.00, 2.70, 0.10),
    "glm-5.3": (1.40, 4.40, 0.26),
    "kimi-k3": (3.00, 15.00, 0.30),
}

# Reasoning is always on for these, which is too slow for a live call.
SLOW_FOR_LIVE = {"glm-5.3"}


@dataclass(frozen=True)
class Job:
    key: str
    label: str
    does: str
    model: str
    calls: int           # per month
    input_tokens: int    # per call
    output_tokens: int   # per call
    assumption: str
    rule: str = ""
    live: bool = False


JOBS = (
    Job("watchers", "Watchers", "Reads Shazam and YouTube views-per-hour snapshots and says what moved.",
        "deepseek-v4-flash-0731", 5760, 3000, 500, "4 artists x 2 watchers, hourly, 30 days",
        "A spike is a signal to investigate. It does not prove why a song is moving."),
    Job("transcripts", "Call transcripts", "Turns a meeting transcript into a draft action thread.",
        "deepseek-v4.1-flash", 60, 15000, 2000, "60 calls a month, about 15k tokens each"),
    Job("phone", "Phone and meeting voice", "The thinking behind a live call or meeting. "
        "Speech and phone numbers are billed by your voice provider.",
        "glm-5.3-flash", 7200, 5000, 100, "20 hours of calls, a reply about every 10 seconds",
        "Say it is an AI when asked. Use a fast model: glm-5.3 reasons on every turn.", live=True),
    Job("research", "Research sweep", "Reads the day's fetched trend pages, charts and news and lists what is worth a look.",
        "deepseek-v4.1-flash", 30, 300000, 10000, "one daily sweep of about 300k tokens",
        "The model cannot browse. The harness fetches the pages and keeps a source and date on every claim."),
    Job("deep_pass", "Weekly ideas pass", "A weekly deeper read that proposes three ideas with their sources.",
        "kimi-k3", 4, 300000, 20000, "one pass a week"),
    Job("stream_chat", "Stream chat", "Reads your own show's chat every 30 seconds and surfaces questions, commands and moments.",
        "glm-5.3-flash", 14400, 2000, 200, "a 4-hour show every day, checked every 30 seconds",
        "Your own channel and real viewers only. Nothing that adds plays, views or streams.", live=True),
    Job("clip_picks", "Clip picks", "Picks clip moments and hooks from a show transcript.",
        "deepseek-v4.1-flash", 30, 48000, 3000, "one 4-hour transcript a day"),
    Job("comment_replies", "Comment replies", "Drafts replies to real comments on accounts you run.",
        "deepseek-v4-flash-0731", 3000, 1500, 100, "3,000 comments a month",
        "Drafts only, approved before anyone posts. No persona or burner accounts, "
        "and no comments posing as fans."),
)
JOB_INDEX = {j.key: j for j in JOBS}


def rate(model: str) -> tuple[float, float, float]:
    if model not in RATES:
        raise ValueError(f"no rate for model {model!r}. Known: {', '.join(sorted(RATES))}")
    return RATES[model]


def monthly_cost(job: Job, model: str | None = None) -> float:
    i, o, _ = rate(model or job.model)
    return job.calls * (job.input_tokens * i + job.output_tokens * o) / 1e6


def check_overrides(overrides: dict | None) -> dict:
    out = {}
    for key, model in (overrides or {}).items():
        if key not in JOB_INDEX:
            raise ValueError(f"no job {key!r}. Jobs: {', '.join(JOB_INDEX)}")
        rate(model)
        if JOB_INDEX[key].live and model in SLOW_FOR_LIVE:
            raise ValueError(f"{model} reasons on every turn and is too slow for {key}. Pick a Flash model.")
        out[key] = model
    return out


def routes(overrides: dict | None = None) -> list[dict]:
    chosen = check_overrides(overrides)
    rows = []
    for j in JOBS:
        m = chosen.get(j.key, j.model)
        rows.append({"job": j.key, "label": j.label, "does": j.does, "model": m, "provider": "hyperbolic",
                     "calls": j.calls, "input_tokens": j.input_tokens, "output_tokens": j.output_tokens,
                     "assumption": j.assumption, "rule": j.rule, "monthly_usd": round(monthly_cost(j, m), 2)})
    return rows


def total(rows: list[dict]) -> float:
    exact = sum(monthly_cost(JOB_INDEX[r["job"]], r["model"]) for r in rows)
    return round(exact, 2)


def cost_of_usage(model: str, usage: dict) -> float | None:
    if model not in RATES:
        return None
    i, o, c = RATES[model]
    cached = int(usage.get("cached_tokens", 0))
    fresh = max(int(usage.get("prompt_tokens", 0)) - cached, 0)
    return (fresh * i + cached * c + int(usage.get("completion_tokens", 0)) * o) / 1e6


def _post(url: str, headers: dict, body: dict, timeout: float) -> dict:
    from .net import urlopen   # never follows a redirect, so the key stays with the base URL
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310 (https base URL from PROVIDERS or the caller)
        return json.loads(resp.read().decode())


class OpenAICompatible:
    """Text in, text out over Chat Completions. No tools, no sending: results are drafts."""

    def __init__(self, provider: str = "hyperbolic", base_url: str | None = None, key: str | None = None,
                 transport=None, timeout: float = 60.0):
        p = PROVIDERS.get(provider, {})
        self.base_url = (base_url or p.get("base_url") or "").rstrip("/")
        if not self.base_url.startswith("https://"):
            raise ValueError("an https base URL is required")
        key_env = p.get("key_env", "MIMH_MODEL_KEY")
        self.key = key or os.environ.get(key_env)
        if not self.key:
            raise ValueError(f"set {key_env} to use {provider}. Nothing was sent.")
        self.transport = transport or _post
        self.timeout = timeout

    def complete(self, job: str, messages: list[dict], model: str | None = None,
                 max_tokens: int | None = None) -> dict:
        if job not in JOB_INDEX:
            raise ValueError(f"no job {job!r}")
        j = JOB_INDEX[job]
        m = model or j.model
        if m in RATES:
            check_overrides({job: m})
        body = {"model": m, "messages": messages, "max_tokens": max_tokens or max(j.output_tokens * 2, 256)}
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        data = self.transport(f"{self.base_url}/chat/completions", headers, body, self.timeout)
        choice = (data.get("choices") or [{}])[0]
        text = (choice.get("message") or {}).get("content") or ""
        raw = data.get("usage") or {}
        usage = {"prompt_tokens": raw.get("prompt_tokens", 0), "completion_tokens": raw.get("completion_tokens", 0),
                 "cached_tokens": (raw.get("prompt_tokens_details") or {}).get("cached_tokens", 0)}
        return {"job": job, "model": m, "text": text, "usage": usage,
                "cost_usd": cost_of_usage(m, usage), "draft": True}


def register(sub) -> None:
    p = sub.add_parser("models", help="model routes for each desk job and their monthly cost (no calls made)")
    p.add_argument("--use", action="append", default=[], metavar="JOB=MODEL",
                   help="price a job on another model, e.g. --use watchers=glm-5.3-flash")
    p.add_argument("--json", action="store_true")


def _parse_use(items: list[str]) -> dict:
    out = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"--use needs JOB=MODEL, got {item!r}")
        k, v = item.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def run(args, act_models: dict | None = None) -> int:
    rows = routes({**(act_models or {}), **_parse_use(args.use)})
    tot = total(rows)
    if args.json:
        print(json.dumps({"rates_read": RATES_READ, "rates_source": RATES_SOURCE, "routes": rows,
                          "monthly_usd": tot, "agent_runs": {"model": AGENT_MODEL, "metered_by": "mimh report"}},
                         indent=2))
        return 0
    print(f"Model routes · Hyperbolic rates read {RATES_READ} ({RATES_SOURCE})")
    print(f"{'job':<16} {'model':<24} {'calls/mo':>9} {'in/call':>8} {'out/call':>9} {'$/month':>9}")
    for r in rows:
        print(f"{r['job']:<16} {r['model']:<24} {r['calls']:>9,} {r['input_tokens']:>8,} "
              f"{r['output_tokens']:>9,} {r['monthly_usd']:>9.2f}")
    print(f"{'total':<16} {'':<24} {'':>9} {'':>8} {'':>9} {tot:>9.2f}")
    print(f"Agent runs (mimh run) use tools and stay on {AGENT_MODEL}. `mimh report` shows their spend.")
    rules = [r for r in rows if r["rule"]]
    if rules:
        print("Rules that travel with each job:")
        for r in rules:
            print(f"  {r['job']}: {r['rule']}")
    print("Volumes are assumptions. Nothing here calls a model, sends, posts or pays.")
    return 0
