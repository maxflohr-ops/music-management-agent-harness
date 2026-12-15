"""The brain: one job, turn messages into the next move. No tools run here.

Failures are made cheap: transient API errors (429, 5xx, overloaded, network)
retry with capped exponential backoff + jitter, and each attempt is logged.
Prompt caching is applied to the system prompt, the tool list and the rolling
conversation tail, so long loops pay for each token roughly once.
"""
from __future__ import annotations

import copy
import random
import time
from dataclasses import dataclass

DEFAULT_MODEL = "claude-opus-5-5"

# USD per million tokens (platform.claude.com pricing, read Dec 11 2026), web search per search.
PRICES = {"claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_read": 0.20, "cache_write": 5.0}}
SEARCH_PRICE = 0.01


def cost_of(usage: dict, model: str = DEFAULT_MODEL) -> float:
    p = PRICES.get(model, PRICES[DEFAULT_MODEL])
    tok = sum(usage.get(k, 0) * p[k] for k in ("input", "output", "cache_read", "cache_write")) / 1e6
    return tok + usage.get("searches", 0) * SEARCH_PRICE


@dataclass
class Turn:
    content: list[dict]
    stop_reason: str
    usage: dict


def _with_cache_tail(messages: list[dict]) -> list[dict]:
    msgs = copy.deepcopy(messages)
    for m in reversed(msgs):
        if m["role"] == "user":
            if isinstance(m["content"], str):
                m["content"] = [{"type": "text", "text": m["content"]}]
            if m["content"]:
                m["content"][-1]["cache_control"] = {"type": "ephemeral"}
            break
    return msgs


class Brain:
    def __init__(self, model: str = DEFAULT_MODEL, max_tokens: int = 8000,
                 max_retries: int = 6, log=None, client=None):
        if client is None:
            try:
                import anthropic
            except ImportError:
                raise ValueError('Agent runs need the optional SDK. Install with pip install -e ".[agents]"') from None
            client = anthropic.Anthropic(max_retries=0)  # we own retries so they're logged
        self.client = client
        self.model = model
        self.max_tokens = max_tokens
        self.max_retries = max_retries
        self.log = log

    def _transient(self, e: Exception) -> bool:
        status = getattr(e, "status_code", None)
        if status in (408, 409, 429, 500, 502, 503, 504, 529):
            return True
        name = type(e).__name__
        return name in ("APIConnectionError", "APITimeoutError", "InternalServerError",
                        "RateLimitError", "OverloadedError")

    def think(self, system: str, messages: list[dict], tools: list[dict]) -> Turn:
        sys_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        tools = copy.deepcopy(tools)
        if tools:
            tools[-1]["cache_control"] = {"type": "ephemeral"}
        delay = 1.0
        for attempt in range(self.max_retries + 1):
            try:
                kw = {"tools": tools} if tools else {}
                resp = self.client.messages.create(
                    model=self.model, max_tokens=self.max_tokens, system=sys_blocks,
                    messages=_with_cache_tail(messages), **kw)
                content = [b.model_dump(exclude_none=True) if hasattr(b, "model_dump") else b
                           for b in resp.content]
                u = resp.usage
                usage = {"input": getattr(u, "input_tokens", 0) or 0,
                         "output": getattr(u, "output_tokens", 0) or 0,
                         "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
                         "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0,
                         "searches": sum(1 for b in content if b.get("type") == "server_tool_use"
                                         and b.get("name") == "web_search")}
                return Turn(content, resp.stop_reason, usage)
            except Exception as e:  # noqa: BLE001
                if attempt >= self.max_retries or not self._transient(e):
                    raise
                wait = min(delay, 60) * (0.5 + random.random())
                if self.log:
                    self.log.append("retry", attempt=attempt + 1, error=type(e).__name__, wait=round(wait, 2))
                time.sleep(wait)
                delay *= 2
        raise RuntimeError("unreachable")
