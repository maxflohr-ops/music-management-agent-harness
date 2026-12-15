"""Weekly cost report: what each agent spent and what it produced."""
from __future__ import annotations

import json
import time
from collections import defaultdict
from pathlib import Path

from .brain import cost_of
from .log import EventLog, list_runs


def cost_report(home: Path, days: int = 7) -> dict:
    since = time.time() - days * 86400
    by = defaultdict(lambda: {"runs": 0, "cost": 0.0, "verified": 0, "blocked": 0, "failed": 0, "weak": 0, "other": 0,
                              "searches": 0, "tasks": []})
    for p in list_runs(Path(home) / "runs"):
        log = EventLog(p.parent, p.stem)
        ev = log.events()
        if not ev or ev[0]["ts"] < since:
            continue
        r = log.replay()
        who = r.config.get("persona") or "plain"
        b = by[who]
        b["runs"] += 1
        b["cost"] += cost_of(r.usage, r.config.get("model", "claude-opus-5-5"))
        b["searches"] += r.usage.get("searches", 0)
        status = r.status or ("waiting_on_manager" if r.waiting else "open")
        key = {"verified": "verified", "done_unverified": "other", "waiting_on_manager": "blocked",
               "verify_failed": "failed", "out_of_turns": "failed", "over_budget": "failed",
               "verified_weak": "weak"}.get(status, "other")
        b[key] += 1
        b["tasks"].append(f"{status}: {r.task[:70]}")
    total = sum(v["cost"] for v in by.values())
    return {"days": days, "total": round(total, 2), "by": {k: {**v, "cost": round(v["cost"], 2)} for k, v in by.items()}}


def month_spend(home: Path) -> float:
    """What this workspace's runs cost since the 1st of this month (for the monthly cap and the invoice)."""
    t = time.localtime()
    start = time.mktime((t.tm_year, t.tm_mon, 1, 0, 0, 0, 0, 0, -1))
    total = 0.0
    for p in list_runs(Path(home) / "runs"):
        log = EventLog(p.parent, p.stem)
        ev = log.events()
        model = next((e.get("config", {}).get("model") for e in ev if e["kind"] == "run_start"), None)
        total += sum(cost_of(e.get("usage", {}), model) for e in ev
                     if e["kind"] == "assistant" and e["ts"] >= start)
    return round(total, 2)


def write_report(home: Path, days: int = 7, title: str = "Music Industry Management Harness") -> tuple[str, str]:
    d = cost_report(home, days)
    lines = [f"# {title}: last {days} days ({time.strftime('%Y-%m-%d')})", "",
             f"Generated {time.strftime('%Y-%m-%d %H:%M %Z')}, after the latest run.", "",
             f"**Total spent: ${d['total']:.2f}**", "",
             "| Agent | Runs | Spent | Done | Weak check | Waiting on manager | Failed / over budget | Searches |",
             "|---|---|---|---|---|---|---|---|"]
    for who, v in sorted(d["by"].items(), key=lambda kv: -kv[1]["cost"]):
        lines.append(f"| {who} | {v['runs']} | ${v['cost']:.2f} | {v['verified']} | {v['weak']} | {v['blocked']} | {v['failed']} | {v['searches']} |")
    lines += ["", "## Runs"]
    for who, v in d["by"].items():
        lines += [f"### {who}"] + [f"- {t}" for t in v["tasks"]]
    out = Path(home).parent / "reports"
    out.mkdir(exist_ok=True)
    path = out / f"cost-{time.strftime('%Y-%m-%d')}.md"
    path.write_text("\n".join(lines) + "\n")
    top = max(d["by"].items(), key=lambda kv: kv[1]["cost"], default=(None, None))
    line = (f"{title} week: ${d['total']:.2f} across {sum(v['runs'] for v in d['by'].values())} runs"
            + (f"; {top[0]} spent most (${top[1]['cost']:.2f})" if top[0] else ""))
    return str(path), line
