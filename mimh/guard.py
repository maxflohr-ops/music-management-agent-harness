"""Guards: no duplicate runs, no stale waiting files,
no verify command that only proves a file exists."""
from __future__ import annotations

import hashlib
import re
import shlex
import time
from pathlib import Path

from .log import EventLog, list_runs

REPEAT_WINDOW_H = 6   # the same task again within this many hours is a duplicate


def fingerprint(task: str, persona: str | None = None, client: str | None = None) -> str:
    norm = re.sub(r"\s+", " ", task.strip().lower())
    return hashlib.sha256(f"{client or ''}|{persona or ''}|{norm}".encode()).hexdigest()[:16]


def _parked(log: EventLog) -> str | None:
    for e in log.events():
        if e["kind"] == "decision" and re.search(r"\bpark", str(e.get("answer", "")), re.I):
            return str(e["answer"])
    return None


def find_repeat(home: Path, fp: str, *, window_h: float = REPEAT_WINDOW_H, now: float | None = None,
                skip: str | None = None) -> dict | None:
    """An earlier run of the same task that this one would duplicate, or None.

    Blocks when that run is still open or waiting on the manager, ended within the window,
    or was parked by the manager (a park stands until they reopen it, whatever the date)."""
    now = now or time.time()
    hit = None
    for p in list_runs(Path(home) / "runs"):
        if p.stem == skip:
            continue
        log = EventLog(p.parent, p.stem)
        ev = log.events()
        if not ev or ev[0].get("kind") != "run_start":
            continue
        cfg = ev[0].get("config", {})
        have = cfg.get("fingerprint") or fingerprint(ev[0].get("task", ""), cfg.get("persona"), cfg.get("client"))
        if have != fp:   # older runs carry no fingerprint: work it out from the task
            continue
        r = log.replay()
        parked = _parked(log)
        if parked:
            why = f"the manager parked it ({parked})"
        elif not r.finished and r.waiting:
            why = "it is waiting on the manager"
        elif not r.finished:
            why = "it is still open"
        elif now - ev[-1]["ts"] < window_h * 3600:
            why = f"it ended {int((now - ev[-1]['ts']) // 60)} min ago ({r.status})"
        else:
            continue
        hit = {"run": p.stem, "why": why, "status": r.status or ("waiting_on_manager" if r.waiting else "open")}
    return hit


def sweep_waiting(home: Path) -> list[str]:
    """Remove waiting/<run>.md files for runs no longer waiting. Returns the run ids cleared."""
    home = Path(home)
    cleared = []
    for f in sorted((home / "waiting").glob("*.md")) if (home / "waiting").exists() else []:
        log = EventLog(home / "runs", f.stem)
        r = log.replay()
        if not log.path.exists() or r.finished or not r.waiting:
            f.unlink()
            cleared.append(f.stem)
    return cleared


_EXIST_ONLY = re.compile(r"^(test|\[)\s+(-[sefdr]\s+\S+)(\s+\])?$|^ls(\s+-\w+)*(\s+\S+)*$|^true$|^:$")


def weak_verify(cmd: str | None) -> bool:
    """True when every clause of the verify command only checks that files exist."""
    if not cmd or not cmd.strip():
        return False
    parts = [c.strip() for c in re.split(r"&&|\|\||;", cmd) if c.strip()]
    for c in parts:
        c = re.sub(r"\s*>\s*/dev/null(\s+2>&1)?$|\s*2>&1$", "", c).strip()
        try:
            shlex.split(c)
        except ValueError:
            return False
        if not _EXIST_ONLY.match(c):
            return False
    return True
