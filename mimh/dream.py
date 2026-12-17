"""Dreaming: turn yesterday's logs into tomorrow's memory and skills.

Run it nightly (cron / scheduled task). It:
  1. Reads every run log since the last dream, plus `remember` notes.
  2. Compresses each run to the signal: task, outcome, failed verifications,
     tool errors, stuck loops, retries, lessons.
  3. Asks the model to rewrite MEMORY.md (short, deduped, every line cites
     the runs it came from) and to propose skills for procedures that worked.
  4. Gates the output: skills backed by a VERIFIED run go live in skills/;
     everything else waits in skills/_proposed/ for a human yes. A skill named
     like a built-in playbook (mimh/skills/) always waits there too.
The old MEMORY.md is kept in memory_history/, so a bad dream is one copy away
from undone.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from .brain import Brain
from .log import EventLog, list_runs

DREAM_PROMPT = """You maintain the long-term memory of an agent team.
You get the current MEMORY.md and digests of recent runs. Return ONLY a JSON object:
{
  "memory": ["- one line lesson [run-ids]", ...],
  "skills": [{"name": "kebab-name", "description": "when to use, one line",
              "body": "markdown steps", "evidence": ["run-id", ...]}],
  "gotchas": [{"rule": "imperative a skill can follow", "pattern": "one of: Schema drift,
               Identity & aliases, Rate & allocation, Channel & sending, Vocabulary & voice,
               Data hygiene, Tooling limit", "what_broke": "the concrete failure: names,
               values, IDs", "source_runs": ["run-id", ...]}]
}
Rules:
- memory: at most 40 lines. Merge duplicates, drop stale or contradicted lines,
  keep only things a future run could act on (commands, gotchas, conventions).
  Every line ends with the run ids that support it in [brackets].
- call_decisions are what was decided on recorded calls, each with its quote. Keep the ones a future
  run should know (a date, a plan, a constraint, a no) as memory lines citing the call file in
  [brackets], e.g. "- Vinyl sells on pre-order first to size the pressing [2026-12-01-mgmt.txt]".
  Mark them as said on a call, not as checked facts. Drop chit-chat.
- skills: only for a multi-step procedure that actually succeeded. Zero is fine.
  Never invent steps that are not in the digests.
- gotchas: only traps a run actually hit (a failed verify, a tool error, a stuck
  loop), with the runs that hit it. "Be careful with X" is not a rule. Zero is fine.
- Do not store secrets, tokens, personal data or raw file contents."""


def digest(path: Path) -> dict:
    log = EventLog(path.parent, path.stem)
    ev = log.events()
    d = {"run": path.stem, "task": "", "status": "crashed_or_running", "turns": 0,
         "verify_failures": [], "tool_errors": [], "stuck": 0, "retries": 0, "summary": None}
    for e in ev:
        k = e["kind"]
        if k == "run_start":
            d["task"] = e["task"][:500]
        elif k == "assistant":
            d["turns"] += 1
        elif k == "verify" and not e["ok"]:
            d["verify_failures"].append(e["output"][-600:])
        elif k == "tool_result" and e["result"].get("is_error"):
            d["tool_errors"].append(f"{e['name']}: {str(e['result']['content'])[:200]}")
        elif k == "stuck":
            d["stuck"] += 1
        elif k == "retry":
            d["retries"] += 1
        elif k == "run_end":
            d["status"], d["summary"] = e.get("status"), e.get("final")
    d["verify_failures"] = d["verify_failures"][-3:]
    d["tool_errors"] = d["tool_errors"][-8:]
    return d


def _parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("dream returned no JSON")
    return json.loads(m.group(0))


def dream(home: Path, brain: Brain | None = None, *, dry_run: bool = False, store=None, act=None) -> dict:
    home = Path(home)
    state_p = home / "dream_state.json"
    state = json.loads(state_p.read_text()) if state_p.exists() else {"seen": []}
    runs = [p for p in list_runs(home / "runs") if p.stem not in state["seen"]]
    notes_p = home / "notes.jsonl"
    notes = [json.loads(l) for l in notes_p.read_text().splitlines() if l.strip()] if notes_p.exists() else []
    notes = [n for n in notes if n["run"] in {p.stem for p in runs}]
    call_items = []
    if act is not None:
        from .calls import dream_payload
        done = set(state.get("calls_seen", []))
        call_items = [c for c in dream_payload(act) if f"{c['call']}|{c['decision']}" not in done]
    if not runs and not call_items:
        return {"runs": 0, "memory_lines": None, "skills_live": [], "skills_proposed": [], "gotchas_proposed": []}

    digests = [digest(p) for p in runs]
    mem_p = home / "MEMORY.md"
    current = mem_p.read_text() if mem_p.exists() else "(empty)"
    payload = json.dumps({"current_memory": current, "runs": digests, "notes": notes,
                          "call_decisions": call_items}, indent=1)

    brain = brain or Brain(max_tokens=6000)
    turn = brain.think(DREAM_PROMPT, [{"role": "user", "content": payload}], [])
    text = "".join(b.get("text", "") for b in turn.content if b.get("type") == "text")
    out = _parse_json(text)

    verified = {d["run"] for d in digests if d["status"] == "verified"}
    from .context import builtin_names
    builtins = builtin_names()   # a learned skill never goes live under a built-in playbook's name
    live, proposed = [], []
    lines = [l for l in out.get("memory", []) if isinstance(l, str)][:40]
    if not dry_run:
        hist = home / "memory_history"
        hist.mkdir(exist_ok=True)
        if mem_p.exists():
            shutil.copy(mem_p, hist / f"MEMORY-{time.strftime('%Y%m%d-%H%M%S')}.md")
        mem_p.write_text("\n".join(lines) + "\n")
    for s in out.get("skills", []):
        name = re.sub(r"[^a-z0-9-]", "-", str(s.get("name", "")).lower()).strip("-")[:60]
        if not name or not s.get("body"):
            continue
        backed = bool(set(s.get("evidence", [])) & verified) and name not in builtins
        dest = home / "skills" / ("" if backed else "_proposed") / name
        (live if backed else proposed).append(name)
        if not dry_run:
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: {s.get('description', '')}\n"
                f"evidence: {', '.join(s.get('evidence', []))}\n---\n\n{s['body']}\n")
    gotchas = []
    run_ids = {d["run"] for d in digests}
    for g in out.get("gotchas", []):
        src = [r for r in g.get("source_runs", []) if r in run_ids]
        if not src or not g.get("rule"):
            continue   # no source run, no rule
        rec = None
        if store is not None and not dry_run:
            try:
                rec = store.propose_gotcha(rule=g["rule"], pattern=g.get("pattern", ""),
                                            what_broke=g.get("what_broke", ""), source_runs=src)
            except Exception as e:  # noqa: BLE001
                rec = f"error: {e}"[:200]
        gotchas.append({"rule": g["rule"], "record": rec})
    if not dry_run:
        state["seen"] += [p.stem for p in runs]
        state["calls_seen"] = state.get("calls_seen", []) + [f"{c['call']}|{c['decision']}" for c in call_items]
        state["last_dream"] = time.time()
        state_p.write_text(json.dumps(state))
    return {"runs": len(runs), "memory_lines": len(lines), "skills_live": live, "skills_proposed": proposed,
            "gotchas_proposed": gotchas}
