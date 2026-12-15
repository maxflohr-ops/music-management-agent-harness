"""Durable, append-only event log. The log IS the agent's state.

Every model turn and every tool result is written (and fsync'd) before the
loop moves on. If the process dies, `replay()` rebuilds the exact message
history, and tool calls that already have a logged result are never re-run.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Replay:
    task: str = ""
    config: dict = field(default_factory=dict)
    messages: list = field(default_factory=list)
    tool_results: dict = field(default_factory=dict)  # tool_use_id -> result block
    pending_tool_uses: list = field(default_factory=list)  # logged calls without results
    finished: bool = False
    final: str | None = None
    status: str | None = None
    waiting: dict | None = None  # the call filed for the manager, until a decision arrives
    hooks: list = field(default_factory=list)
    records: list = field(default_factory=list)
    last_stop: str | None = None
    turns: int = 0
    usage: dict = field(default_factory=lambda: {"input": 0, "output": 0, "cache_read": 0,
                                                 "cache_write": 0, "searches": 0})


class EventLog:
    def __init__(self, root: Path, run_id: str | None = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}", self.run_id):
            raise ValueError("invalid run id")
        self.path = self.root / f"{self.run_id}.jsonl"
        if self.path.is_symlink():
            raise ValueError("linked run log")

    def append(self, kind: str, **data) -> None:
        rec = {"ts": time.time(), "kind": kind, **data}
        line = json.dumps(rec, ensure_ascii=False, default=str)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush()
            os.fsync(f.fileno())

    def events(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    break  # torn final write from a crash: everything before it is good
        return out

    def replay(self) -> Replay:
        r = Replay()

        def add_user(content):
            blocks = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
            if r.messages and r.messages[-1]["role"] == "user":   # keep strict user/assistant turns
                prev = r.messages[-1]["content"]
                prev = [{"type": "text", "text": prev}] if isinstance(prev, str) else prev
                r.messages[-1]["content"] = prev + blocks
            else:
                r.messages.append({"role": "user", "content": blocks})

        for e in self.events():
            k = e["kind"]
            if k == "run_start":
                r.task, r.config = e["task"], e.get("config", {})
            elif k == "user":
                add_user(e["content"])
            elif k == "pause":
                r.waiting = e["call"]
            elif k == "decision":
                r.waiting = None
            elif k == "hook":
                r.hooks.append(e["hook"])
            elif k == "record_write":
                r.records.append(e["record"])
            elif k == "assistant":
                if r.messages and r.messages[-1]["role"] == "assistant":   # pause_turn continuation
                    r.messages[-1]["content"] = list(r.messages[-1]["content"]) + list(e["content"])
                else:
                    r.messages.append({"role": "assistant", "content": e["content"]})
                r.last_stop = e.get("stop_reason")
                r.turns += 1
                u = e.get("usage") or {}
                for key in r.usage:
                    r.usage[key] += u.get(key, 0)
                r.pending_tool_uses = [b for b in e["content"] if b.get("type") == "tool_use"]
            elif k == "tool_result":
                r.tool_results[e["result"]["tool_use_id"]] = e["result"]
            elif k == "tool_results_committed":
                add_user(e["content"])
                r.pending_tool_uses = []
            elif k == "run_end":
                r.finished, r.final, r.status = True, e.get("final"), e.get("status")
        return r


def list_runs(root: Path) -> list[Path]:
    return sorted(Path(root).glob("*.jsonl"))
