"""The control room: one view across the roster and the suite. `mimh control`.

  Approvals      everything waiting on the manager, every profile, oldest first, with its age
  Tasks          open follow-ups, to-dos and dated deadlines from the daily brief, and relay task cards
  Handoffs       one row per relay card (kind, title, owner, to, next step, date, status, attempts),
                 new inbox cards, the latest outbox answers
  Blockers       blocked or failed cards, the desks' own check lines, stale data, a broken audit chain
  Observability  recent agent runs and spend, the last relay scan, the audit chain and its last actions,
                 the last `mimh eval`
  Building blocks  where retrieval, tools, memory, handoffs, evaluations, observability and guardrails
                 live, read from the code that is installed

It reads the harness's own files and the relay folder named in suite.json. It writes one private page,
acts/_suite/control.html, outside every act's work folder. It never opens a network connection, never
changes a card or a record, and never says a connection is live: Agent Relay is a folder of files here.

What may show: counts, IDs, statuses, dates, titles the manager or a card wrote, and short reasons.
What never shows: a draft's body or address, a card's payload, an audit line's detail, fan or money detail.
"""
from __future__ import annotations

import html
import importlib
import json
import re
import shlex
import stat
import sys
import time
from pathlib import Path

from . import suite as S
from .act import Act, acts_dir

OUT_FILE = "control.html"
READER = "relay folder reader (no Agent Relay adapter yet)"
HOW_TO_ANSWER = ("How to answer: python3 -m mimh -a ACT answer CODE yes. A draft takes yes or no, a decision a or b. "
                 "An accounting line: python3 -m mimh accounting answer CODE yes. Each item shows its own command")
MAX_CARD = 64 * 1024
LIST = 25
E = html.escape
FOLLOW_AREAS = {"Follow-through", "Calls", "People", "Opportunities"}
RIGHTS_REASONS = {"Unlicensed use", "Mis-tagged audio", "Sample clearance", "Muted post"}


CONTROL_CHARS = dict.fromkeys([*range(32), *range(127, 160)], "?")   # no terminal escapes from a file name or card


def _line(v, n=80) -> str:
    t = S.printable(" ".join(str(v if v is not None else "").split()).translate(CONTROL_CHARS))
    return t if len(t) <= n else t[:n - 1] + "…"


def _age(created: str, now: float) -> str:
    try:
        t = time.mktime(time.strptime(str(created)[:16], "%Y-%m-%d %H:%M"))
    except ValueError:
        return "?"
    s = max(0, now - t)
    return f"{int(s // 86400)}d" if s >= 86400 else f"{int(s // 3600)}h" if s >= 3600 else "under 1h"


def _lines(n: int) -> str:
    return f"{n} line" + ("" if n == 1 else "s")


def _when(v) -> str:
    """A time for a person: an epoch (relay.json's next_try) as local time, a string as written."""
    if isinstance(v, bool) or v in (None, "", 0):
        return ""
    if isinstance(v, (int, float)):
        try:
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(v))
        except (OverflowError, OSError, ValueError):
            return ""
    return _line(v, 30)


def _more(shown: int, total: int) -> str:
    return f"+{total - shown} more" if total > shown else ""


def _optional(name: str):
    """mimh.<name> if it is installed, else None. Another builder owns these modules."""
    try:
        return importlib.import_module(f"mimh.{name}")
    except ImportError:
        return None


def _scalars(data) -> list:
    """What another module reports, cut to short scalar pairs: its numbers and states, never its content."""
    if not isinstance(data, dict):
        return [("status", _line(data, 80))] if isinstance(data, (str, int, float, bool)) else []
    out = []
    for k, v in list(data.items())[:12]:
        if isinstance(v, bool) or isinstance(v, (int, float)) or (isinstance(v, str) and len(v) <= 80):
            out.append((_line(k, 40), _line(v, 80)))
    return out


def _module_status(name: str, acts: Path) -> dict:
    mod = _optional(name)
    if mod is None:
        return {"installed": False, "pairs": []}
    fn = getattr(mod, "control_status", None) or getattr(mod, "status", None)
    if not callable(fn):
        return {"installed": True, "pairs": [("status", "no status() yet")]}
    try:
        return {"installed": True, "pairs": _scalars(fn(acts))}
    except Exception as err:  # its failure shows here; it never stops the control room
        from .evals import short_error
        return {"installed": True, "pairs": [("error", short_error(err, 80))]}


# ---------------------------------------------------------------- approvals


def _approvals(acts, base, now, blockers) -> dict:
    from .store import LocalStore
    items = []
    for a in acts:
        try:
            rows = LocalStore(a.home, a).approvals("pending")
        except (ValueError, OSError) as err:
            blockers.append({"where": a.slug, "what": "Approvals file", "detail": _line(err, 160)})
            continue
        for r in rows:
            what = (r.get("call") or {}).get("question") or r.get("title") or r.get("subject") or "Review draft"
            word, other = ("a", "b") if r["kind"] == "decision" else ("yes", "no")   # a letter, or yes / no
            items.append({"act": a.slug, "id": r["id"], "kind": r["kind"].replace("_", " "), "title": _line(what),
                          "created": r.get("created", ""), "age": _age(r.get("created", ""), now),
                          "answer": f"python3 -m mimh -a {a.slug} answer {r['id']} {word}", "or": other})
    try:
        from .accounting import folder as acc_folder
        p = acc_folder(base) / "state.json"
        rows = json.loads(p.read_text(encoding="utf-8")).get("items", {}).values() if p.is_file() else []
        for r in rows:
            if r.get("status") in ("waiting", "held"):
                code = _line(r.get("code", "?"), 20)
                items.append({"act": r.get("act") or "house", "id": code,
                              "kind": "accounting " + ("hold" if r["status"] == "held" else "line"),
                              "title": _line(r.get("desk") or "Tagged money line"),
                              "created": r.get("created", ""), "age": _age(r.get("created", ""), now),
                              "answer": f"python3 -m mimh accounting answer {code} yes"
                                        + (" --called" if r["status"] == "held" else ""), "or": "no"})
    except (ValueError, OSError, AttributeError) as err:
        blockers.append({"where": "accounting", "what": "Accounting desk file", "detail": _line(err, 160)})
    return {"total": 0, "by_kind": {}, "items": items}


def _count_approvals(approvals) -> None:
    """Oldest first. Relay approval requests carry no queue time, so they come last."""
    items = approvals["items"]
    items.sort(key=lambda x: (x["created"] or "9999", x["act"], x["id"]))
    kinds = {}
    for x in items:
        kinds[x["kind"]] = kinds.get(x["kind"], 0) + 1
    approvals.update(total=len(items), by_kind=dict(sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))))


# ---------------------------------------------------------------- tasks and the desks' checks


def _snapshots(acts, now, blockers) -> dict:
    from .briefing import snapshot
    out = {}
    for a in acts:
        try:
            out[a.slug] = snapshot(a, stamp=now, journal=False)
        except (ValueError, OSError, KeyError, TypeError) as err:
            blockers.append({"where": a.slug, "what": "Couldn't build the brief", "detail": _line(err, 160)})
    return out


def _relay_task_rows(handoffs, now) -> list:
    """Relay task cards the harness recorded, as rows the brief's sort understands."""
    from .briefing import BUCKETS, HORIZON
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    out = []
    for c in handoffs["tasks"]:
        days = None
        if c["date"]:
            try:
                days = int(round((time.mktime(time.strptime(c["date"], "%Y-%m-%d"))
                                  - time.mktime(time.strptime(today, "%Y-%m-%d"))) / 86400))
            except ValueError:
                days = None
        pri = 3 if days is None else 0 if days < 0 else 1 if days == 0 else 2 if days <= HORIZON else 4
        who = c["owner"] + (f" → {c['to']}" if c["to"] else "")
        out.append({"slug": "relay", "act": "relay", "area": "Relay task", "bucket": BUCKETS[pri], "priority": pri,
                    "rank": 99, "days": days, "due": c["date"], "id": c["id"],
                    "title": _line(c["title"] + (f" · {who}" if who else ""))})
    return out


def _tasks(acts, views, relay_rows=()) -> dict:
    from .briefing import BUCKETS, sort_key
    from .store import LocalStore
    rows = [r for v in views.values() for r in v["queue"] if r["area"] not in ("Approvals", "Data")]
    rows += list(relay_rows)
    rows.sort(key=sort_key)
    buckets = {b: 0 for b in BUCKETS}
    for r in rows:
        buckets[r["bucket"]] += 1
    todos = {}
    for a in acts:
        try:
            n = len(LocalStore(a.home, a)._read("todos.jsonl"))
        except (ValueError, OSError):
            n = 0
        if n:
            todos[a.slug] = n
    return {"total": len(rows), "follow_ups": sum(r["area"] in FOLLOW_AREAS for r in rows),
            "dated": sum(bool(r["due"]) for r in rows), "by_bucket": {k: v for k, v in buckets.items() if v},
            "relay": len(relay_rows), "todos": todos, "more": max(0, len(rows) - LIST),
            "items": [{"act": r["slug"], "bucket": r["bucket"], "due": r["due"], "area": r["area"],
                       "title": _line(r["title"])} for r in rows[:LIST]]}


def _desk_checks(acts, views, base, blockers) -> None:
    for a in acts:
        v = views.get(a.slug)
        if not v:
            continue
        td = (v.get("tour_desk") or {}).get("check") or {}
        for sh in td.get("shows", []):
            fixes = [i for i in sh.get("items", []) if i.get("level") == "fix"]
            if fixes:
                blockers.append({"where": a.slug, "what": f"Tour · {_line(sh['city'], 40)} {sh['date']}",
                                 "detail": f"{len(fixes)} Bandsintown fix(es). python3 -m mimh -a {a.slug} tour check"})
        if td.get("loose"):
            blockers.append({"where": a.slug, "what": "Tour · listings with no show",
                             "detail": f"{len(td['loose'])} to check. python3 -m mimh -a {a.slug} tour check"})
        for n in td.get("notes", []):
            blockers.append({"where": a.slug, "what": "Tour · Bandsintown listings", "detail": _line(n, 160)})
        rights = [r for r in v["queue"] if r["area"] == "Rights" and r.get("reason") in RIGHTS_REASONS]
        for r in rights:
            blockers.append({"where": a.slug, "what": f"Rights · {r['reason']}", "detail": _line(r["title"], 120)})
        for r in v["queue"]:
            if r["area"] == "Data" and not r["title"].startswith("Refresh "):
                blockers.append({"where": a.slug, "what": f"Data · {_line(r['title'], 60)}",
                                 "detail": _line(r["detail"], 160)})
        for s in v.get("sources", []):
            if s["status"] != "current":
                when = time.strftime("%Y-%m-%d", time.localtime(s["pulled"])) if s.get("pulled") else "never"
                blockers.append({"where": a.slug, "what": f"Data · {_line(s['source'], 40)}",
                                 "detail": f"{s['status']}, pulled {when}"})
        _fans(a, blockers)
    try:
        from .money import _read as money_state
        st = money_state(base)
        for num, inv in sorted(st.get("invoices", {}).items()):
            if inv.get("status") not in ("void", "paid") and inv.get("checks"):
                blockers.append({"where": inv.get("act", "?"), "what": f"Money · invoice {num}",
                                 "detail": f"{len(inv['checks'])} check(s) on the draft. python3 -m mimh money show {num}"})
    except (ValueError, OSError, AttributeError) as err:
        blockers.append({"where": "money", "what": "Money desk file", "detail": _line(err, 160)})


def _fans(a, blockers) -> None:
    """Approved campaigns not yet sent, and sends held for a person's check. Read without the desk's lock."""
    from . import fans
    from .store import LocalStore
    try:
        d = fans.folder(a) / "campaigns"
        if not d.is_dir():
            return
        rows = {r["id"]: r for r in LocalStore(a.home, a).approvals(None) if r["kind"] == "fan_campaign"}
        for p in sorted(d.glob("*.json")):
            c = fans._read_json(p, None, dict, "a campaign")
            if not c:
                continue
            t, status = fans.tally(c), rows.get(c.get("code"), {}).get("status", "missing")
            if t["unclear"]:
                blockers.append({"where": a.slug, "what": f"Fans · campaign {c.get('code')}",
                                 "detail": f"{t['unclear']} send(s) need a person's check. python3 -m mimh -a {a.slug} fans settle"})
            if status == "approved" and t["waiting"] > 0:
                blockers.append({"where": a.slug, "what": f"Fans · campaign {c.get('code')}",
                                 "detail": f"approved, {t['waiting']} not sent yet. python3 -m mimh -a {a.slug} fans campaigns"})
    except (ValueError, OSError, KeyError, TypeError) as err:
        blockers.append({"where": a.slug, "what": "Fans desk files", "detail": _line(err, 160)})


# ---------------------------------------------------------------- handoffs (Agent Relay)


def _read_card(p: Path):
    """(card or None, why not, sha256 of the bytes). Plain files only, 64 KB at most, read with a limit."""
    try:
        if p.is_symlink() or not p.is_file() or p.stat().st_size > MAX_CARD:
            return None, "skipped: a link, not a plain file, or over 64 KB", ""
        with open(p, "rb") as fh:
            raw = fh.read(MAX_CARD + 1)
    except OSError:
        return None, "can't be read", ""
    sha = S.digest(raw)
    if len(raw) > MAX_CARD:
        return None, "skipped: over 64 KB", sha
    try:
        card = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None, "not readable JSON", sha
    problems = S.validate_card(card)
    return (card, "", sha) if not problems else (None, problems[0], sha)


CARD_META = ("title", "owner", "to", "date", "next_step")
TASK_RECORDED = ("done", "recorded")       # relay.py has written both for a task card it recorded


def _status(entry: dict) -> str:
    st = entry.get("status")
    if st == "recorded" or (entry.get("kind") == "task" and st in TASK_RECORDED):
        return "recorded"
    return st if st in S.CARD_STATUSES else "queued"


def _new_reason(row) -> bool:
    """Show the last reason unless the card is recorded or the next step already says it."""
    return bool(row["reason"]) and row["status"] != "recorded" and row["reason"] not in row["next_step"]


def _safe_file(name) -> str:
    n = str(name or "")
    return n if n.endswith(".json") and n == Path(n).name and not n.startswith(".") else ""


def _card_row(dig, r, inbox_meta, outbox) -> dict:
    """One relay card for the manager: what it is, who has it, what's next. Never its payload."""
    st = _status(r)
    hand = r.get("handoff") if isinstance(r.get("handoff"), dict) else {}
    meta = {**inbox_meta.get(dig, {}), **{k: v for k, v in hand.items() if k in CARD_META and isinstance(v, str)}}
    answer = {}
    res = _safe_file(r.get("result"))
    if res and outbox is not None and st != "recorded":
        card, _why, _sha = _read_card(outbox / res)
        answer = card or {}
    nxt = meta.get("next_step", "") if st == "recorded" else (answer.get("next_step") or meta.get("next_step", ""))
    wait = _when(r.get("next_try"))
    if st == "queued" and wait:
        nxt = f"tried again by the first relay scan someone runs after {wait}"
    return {"id": _line(r.get("id") or dig[:12], 64), "kind": _line(r.get("kind") or meta.get("kind") or "?", 20),
            "title": _line(meta.get("title") or r.get("verdict") or ""), "owner": _line(meta.get("owner", ""), 40),
            "to": _line(meta.get("to", ""), 40), "next_step": _line(nxt or r.get("verdict") or "", 120),
            "date": _line(meta.get("date", ""), 10), "status": st, "attempts": r.get("attempts") or 0,
            "reason": _line(r.get("last_error") or "", 160), "next_try": wait,
            "updated": _line(r.get("updated") or "", 30), "file": _line(r.get("file") or "", 64)}


def _handoffs(base, blockers, approvals) -> dict:
    statuses = list(dict.fromkeys([*S.CARD_STATUSES, "recorded"]))
    out = {"configured": False, "folder": "", "by_status": {k: 0 for k in statuses}, "cards": [], "more": 0, "tasks": [],
           "new_inbox": [], "invalid_inbox": [], "outbox": [], "reader": _module_status("relay", base),
           "connection": "files only: inbox/ and outbox/ in the relay folder. No live connection is checked here."}
    try:
        cfg = S.load_config(base)
    except (ValueError, OSError) as err:
        blockers.append({"where": "suite", "what": "suite.json", "detail": _line(err, 160)})
        cfg = {"components": {}}
    try:
        state = S.load_relay_state(base)
    except (ValueError, OSError) as err:
        blockers.append({"where": "suite", "what": "relay.json", "detail": _line(err, 160)})
        state = {}
    state = {k: v for k, v in state.items() if isinstance(v, dict)}
    seen_sha = {str(r.get("card_sha256") or "") for r in state.values()} | {k[4:] for k in state if k.startswith("raw-")}
    comp = (cfg.get("components") or {}).get("agent_relay") or {}
    folder = Path(comp["path"]).expanduser() if comp.get("path") else None
    inbox_meta, outbox = {}, None
    if folder is not None:
        out["configured"], out["folder"] = True, str(folder)
        if not folder.is_dir() or folder.is_symlink():
            blockers.append({"where": "relay", "what": "Agent Relay folder",
                             "detail": "suite.json names a relay folder that isn't there (or is a link)"})
            folder = None
    if folder is not None:
        inbox, ob = folder / "inbox", folder / "outbox"
        outbox = ob if ob.is_dir() and not ob.is_symlink() else None
        for p in sorted(inbox.glob("*.json")) if inbox.is_dir() and not inbox.is_symlink() else []:
            card, why, sha = _read_card(p)
            if card is None:
                out["invalid_inbox"].append({"file": _line(p.name, 64), "why": _line(why, 120),
                                             "scanned": bool(sha and sha in seen_sha)})
                continue
            dig = S.card_digest(card)
            inbox_meta[dig] = {k: card[k] for k in ("kind", *CARD_META) if isinstance(card.get(k), str)}
            entry = state.get(dig)
            if entry is None:
                out["new_inbox"].append({"id": card["id"], "kind": card["kind"], "title": _line(card["title"]),
                                         "owner": _line(card["owner"], 40), "to": _line(card.get("to") or "", 40),
                                         "date": card.get("date") or ""})
            if card["kind"] == "approval_request" and (entry is None or _status(entry) in ("queued", "in_progress")):
                # Not in an act's queue yet. Once a scan queues it, it is listed from there; blocked is a blocker.
                who = _line(card.get("to") or "NAME", 40)
                approvals["items"].append({"act": "relay", "id": card["id"], "kind": "relay approval request",
                                           "title": _line(card["title"]), "created": "",
                                           "age": "new" if entry is None else "open",
                                           "answer": f"scan it into an act first: python3 -m mimh -a ACT relay scan "
                                                     f"--as {shlex.quote(who)}"})
        for x in out["invalid_inbox"]:
            if not x["scanned"]:       # a scanned one is already a failed card below: one blocker, not two
                blockers.append({"where": "relay", "what": f"Inbox card {x['file']} refused", "detail": x["why"]})
        files = []
        for p in (outbox.glob("*.json") if outbox is not None else []):
            try:
                st = p.lstat()
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):       # links, pipes and files that vanished are left out
                files.append((st.st_mtime, p))
        for mtime, p in sorted(files, key=lambda t: t[0], reverse=True)[:8]:
            card, why, _sha = _read_card(p)
            out["outbox"].append({"file": _line(p.name, 64), "id": card["id"] if card else "", "kind": card["kind"]
                                  if card else "", "status": card["status"] if card else "unreadable",
                                  "title": _line(card["title"]) if card else _line(why, 80),
                                  "written": time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime))})
    rows = sorted(state.items(), key=lambda kv: str(kv[1].get("updated", "")), reverse=True)
    for i, (dig, r) in enumerate(rows):
        st = _status(r)
        out["by_status"][st] += 1
        task = st == "recorded"
        if i >= LIST and st not in ("blocked", "failed") and not task:
            continue
        row = _card_row(dig, r, inbox_meta, outbox)
        if i < LIST:
            out["cards"].append(row)
        if task:
            out["tasks"].append(row)
        if st in ("blocked", "failed"):
            nxt = row["next_step"] if row["next_step"] and row["reason"] not in row["next_step"] else ""
            blockers.append({"where": "relay", "what": f"Card {row['id']} {st}",
                             "detail": (row["reason"] or "no reason recorded")
                             + f" · attempts {row['attempts']}" + (f" · file {row['file']}" if row["file"] else "")
                             + (f" · next: {nxt}" if nxt else "")})
    out["more"] = max(0, len(rows) - LIST)
    return out


# ---------------------------------------------------------------- observability


def _runs(acts) -> tuple:
    from .brain import cost_of
    from .log import EventLog, list_runs
    from .report import cost_report, month_spend
    runs, spend = [], []
    for a in acts:
        root = a.home / "runs"
        if not root.is_dir():
            continue
        for p in list_runs(root)[-8:]:
            log = EventLog(p.parent, p.stem)
            ev = log.events()
            if not ev:
                continue
            r = log.replay()
            runs.append({"act": a.slug, "run": p.stem, "persona": r.config.get("persona") or "plain",
                         "status": r.status or ("waiting" if r.waiting else "open"), "turns": r.turns,
                         "cost": round(cost_of(r.usage, r.config.get("model", "claude-opus-5-5")), 2),
                         "started": time.strftime("%Y-%m-%d %H:%M", time.localtime(ev[0]["ts"])),
                         "task": _line(r.task, 60)})
        week = cost_report(a.home, 7)
        spend.append({"act": a.slug, "runs_7d": sum(v["runs"] for v in week["by"].values()), "cost_7d": week["total"],
                      "month": month_spend(a.home), "cap": float((a.budget or {}).get("per_month", 0) or 0)})
    runs.sort(key=lambda r: r["started"], reverse=True)
    return runs[:12], spend


def _observability(acts, base, blockers) -> dict:
    from . import evals
    runs, spend = _runs(acts)
    try:
        chain = S.verify_audit(base)
        recent = S.read_audit(base, limit=12)
    except (ValueError, OSError) as err:
        chain, recent = {"ok": False, "lines": 0, "broken_at": None}, []
        blockers.append({"where": "suite", "what": "Audit trail", "detail": _line(err, 160)})
    if not chain["ok"]:
        blockers.append({"where": "suite", "what": "Audit chain broken",
                         "detail": f"line {chain['broken_at']} was edited, removed or reordered. Lines before it "
                                   "still verify. Keep the file as it is and check who changed it."})
    shown = [{"ts": _line(e.get("ts"), 30), "actor": _line(e.get("actor"), 40), "action": _line(e.get("action"), 60),
              "ref": _line(e.get("ref"), 64), "ok": e.get("ok") is True} for e in reversed(recent)]
    scans = [e for e in S.read_audit(base, limit=500) if str(e.get("action", "")).startswith("relay.")] if chain["ok"] \
        else []
    try:
        state = S.load_relay_state(base)
    except (ValueError, OSError):
        state = {}
    updated = max((str(r.get("updated") or "") for r in state.values() if isinstance(r, dict)), default="")
    last_scan = ({"when": scans[-1]["ts"], "from": f"audit: {scans[-1]['action']}"} if scans else
                 {"when": updated, "from": "relay.json: newest card update"} if updated else None)
    ev = evals.last(base)
    if ev and not ev.get("ok"):
        failing = [c["name"] for c in ev.get("checks", []) if c.get("ok") is False]
        blockers.append({"where": "evals", "what": "Last mimh eval failed",
                         "detail": _line(", ".join(failing) or "evals.json is damaged. Run python3 -m mimh eval", 160)})
    return {"runs": runs, "spend": spend, "audit": {**chain, "recent": shown}, "last_relay_scan": last_scan,
            "evals": ({k: ev.get(k) for k in ("ran", "passed", "failed", "skipped", "ok")} if ev else None),
            "research": _module_status("research", base)}


# ---------------------------------------------------------------- building blocks, read from the code


def _tests(*names) -> str:
    root = Path(__file__).resolve().parent.parent / "tests"
    if not root.is_dir():
        return "tests not in this install"
    found = [n for n in names if (root / n).is_file()]
    return ", ".join(found) or "none found"


def _mentions_mcp() -> bool:
    here = Path(__file__).resolve().parent
    pat = re.compile(r"\bmcp\b|model context protocol", re.I)
    for p in here.glob("*.py"):
        if p.name != Path(__file__).name and pat.search(p.read_text(encoding="utf-8", errors="replace")):
            return True
    return False


def building_blocks() -> list:
    from .loop import act_tools, role_tool_names
    from .act import ROLES
    sample = Act(slug="control-check", act="Act", decider="the decider")
    tools = role_tool_names()
    every = set().union(*tools.values())
    research, relay = _optional("research"), _optional("relay")
    grounded = {"read_metrics", "read_records", "search_calls"} <= every
    mcp = _mentions_mcp()
    rows = [
        {"block": "Source-grounded retrieval",
         "where": "read_metrics, read_records, search_calls (loop.py): figures with source and date"
                  + ("; mimh.research (Research Brain notes, read-only)" if research else ""),
         "status": ("implemented" if grounded else "missing")
                   + ("" if research else "; Research Brain reader not installed here"),
         "tests": _tests("test_sources.py", "test_research.py")},
        {"block": "Approved tools / MCP",
         "where": "per-role tool lists (loop.act_tools); a skill can't grant a tool",
         "status": "implemented: " + ", ".join(f"{r} {len(act_tools(sample, r))}" for r in ROLES) + " act tools"
                   + ("; MCP: mentioned in the code, check it" if mcp else "; MCP: not in the code (planned)"),
         "tests": _tests("test_skills.py", "test_trust.py")},
        {"block": "Scoped memory",
         "where": "each act's work/.mimh/MEMORY.md (dream.py, the remember tool); suite.json access labels",
         "status": "implemented per act; access labels are labels, not logins",
         "tests": _tests("test_core.py", "test_suite.py")},
        {"block": "Orchestration and handoffs",
         "where": "suite.py cards, relay.json state, audit" + ("; mimh.relay folder reader" if relay else ""),
         "status": "card contract implemented" + ("; relay folder reader installed" if relay else
                                                   "; relay folder reader not installed here")
                   + " (no Agent Relay adapter yet); Agent Relay is files only, no live connection verified",
         "tests": _tests("test_suite.py", "test_relay.py")},
        {"block": "Evaluations",
         "where": "python3 -m mimh eval (evals.py), python3 -m mimh skills check, the pytest suite",
         "status": "implemented, offline", "tests": _tests("test_control.py", "test_skills.py")},
        {"block": "Observability",
         "where": "run logs (log.py), cost report (report.py), audit chain (suite.py), this control room",
         "status": "implemented, local files only", "tests": _tests("test_control.py", "test_suite.py")},
        {"block": "Guardrails",
         "where": "house rules (Act.lint), the approvals queue, guard.py, export path checks",
         "status": "implemented; checked by python3 -m mimh eval", "tests": _tests("test_trust.py", "test_agent_decisions.py")},
    ]
    return rows


# ---------------------------------------------------------------- the view


def components(base, blockers) -> list:
    try:
        cfg = S.load_config(base)
    except (ValueError, OSError):
        return []
    out = []
    for key, meta in S.COMPONENTS.items():
        c = (cfg.get("components") or {}).get(key) or {}
        path = Path(c["path"]).expanduser() if c.get("path") else None
        found = bool(path and path.exists() and not path.is_symlink())
        out.append({"key": key, "label": meta["label"], "status": c.get("status", "not set up"),
                    "path": "set, found" if found else "set, missing" if path else "not set",
                    "interface": meta["interface"]})
        if path and not found and key != "agent_relay":
            blockers.append({"where": "suite", "what": meta["label"], "detail": "suite.json names a folder that isn't there"})
    return out


def build_view(base: Path | None = None, acts: list | None = None, now: float | None = None) -> dict:
    base = Path(base or acts_dir())
    now = time.time() if now is None else now
    acts = Act.all(base) if acts is None else acts
    blockers = []
    approvals = _approvals(acts, base, now, blockers)
    views = _snapshots(acts, now, blockers)
    _desk_checks(acts, views, base, blockers)
    handoffs = _handoffs(base, blockers, approvals)
    tasks = _tasks(acts, views, _relay_task_rows(handoffs, now))
    _count_approvals(approvals)
    comps = components(base, blockers)
    obs = _observability(acts, base, blockers)
    return {"v": 1, "built": time.strftime("%Y-%m-%d %H:%M", time.localtime(now)), "acts": [a.slug for a in acts],
            "approvals": approvals, "tasks": tasks, "handoffs": handoffs, "blockers": blockers,
            "observability": obs, "components": comps, "blocks": building_blocks()}


def summary(view: dict) -> dict:
    """Counts only: safe for a status line in Agent Relay. No titles, IDs or reasons."""
    o = view["observability"]
    return {"v": 1, "built": view["built"], "acts": len(view["acts"]), "approvals": view["approvals"]["total"],
            "approvals_by_kind": view["approvals"]["by_kind"], "tasks": view["tasks"]["total"],
            "tasks_by_bucket": view["tasks"]["by_bucket"], "cards": view["handoffs"]["by_status"],
            "new_inbox": len(view["handoffs"]["new_inbox"]), "blockers": len(view["blockers"]),
            "audit_ok": o["audit"]["ok"], "audit_lines": o["audit"]["lines"],
            "evals_ok": (o["evals"] or {}).get("ok"), "runs_shown": len(o["runs"])}


# ---------------------------------------------------------------- text


def render_text(view: dict) -> str:
    a, t, h, o = view["approvals"], view["tasks"], view["handoffs"], view["observability"]
    L = [f"Control room · {view['built']} · {len(view['acts'])} act(s)", ""]
    L.append(f"APPROVALS  {a['total']} waiting" + (" · " + ", ".join(f"{k} {v}" for k, v in a["by_kind"].items())
                                                   if a["by_kind"] else ""))
    if a["items"]:
        L.append(f"  {HOW_TO_ANSWER}")
    for x in a["items"][:LIST]:
        L.append(f"  {x['age']:>8}  {x['act']:<18} {x['kind']:<22} {x['id']:<10} {x['title']}")
        if x.get("answer"):
            L.append(f"  {'':>8}  answer: {x['answer']}" + (f"   (or {x['or']})" if x.get("or") else ""))
    if _more(LIST, a["total"]):
        L.append(f"  {_more(LIST, a['total'])}")
    L += ["", f"TASKS  {t['total']} open · {t['follow_ups']} follow-ups · {t['dated']} dated"
          + (f" · {t['relay']} from relay cards" if t.get("relay") else "")
          + (" · " + ", ".join(f"{k} {v}" for k, v in t["by_bucket"].items()) if t["by_bucket"] else "")]
    if t["todos"]:
        L.append("  agent to-dos: " + ", ".join(f"{k} {v}" for k, v in t["todos"].items()))
    L += [f"  {x['bucket']:<10} {x['due'] or 'undated':<10} {x['act']:<18} {x['area']:<14} {x['title']}"
          for x in t["items"]]
    if t.get("more"):
        L.append(f"  +{t['more']} more. One act's full list: python3 -m mimh -a ACT brief")
    L += ["", "HANDOFFS  " + " · ".join(f"{k.replace('_', ' ')} {v}" for k, v in h["by_status"].items()),
          f"  {h['connection']}",
          f"  relay folder: {h['folder'] or 'not set in suite.json'} · new inbox cards {len(h['new_inbox'])}"
          f" · refused {len(h['invalid_inbox'])}"]
    L += [f"  new   {x['id']:<16} {x['kind']:<18} {x['title']}" + (f" · to {x['to']}" if x.get("to") else "")
          for x in h["new_inbox"][:LIST]]
    for x in h["cards"]:
        who = x["owner"] + (f" → {x['to']}" if x["to"] else "")
        L.append(f"  card  {x['id']:<16} {x['kind']:<18} {x['status'].replace('_', ' '):<11} {x['title']}")
        L.append(f"        {'':<16} " + " · ".join(v for v in (
            f"owner {who}" if who else "", x["date"], f"attempts {x['attempts']}",
            f"next: {x['next_step']}" if x["next_step"] else "",
            f"last reason: {x['reason']}" if _new_reason(x) else "") if v))
    if h.get("more"):
        L.append(f"  +{h['more']} more cards. All of them: python3 -m mimh relay status")
    L += [f"  out   {x['written']}  {x['id'] or x['file']:<16} {x['status']:<12} {x['title']}" for x in h["outbox"]]
    if h["reader"]["installed"]:
        L.append(f"  {READER}: " + (", ".join(f"{k} {v}" for k, v in h["reader"]["pairs"]) or "installed"))
    L += ["", f"BLOCKERS  {len(view['blockers'])}"]
    L += [f"  {b['where']:<18} {b['what']} · {b['detail']}" for b in view["blockers"]]
    au = o["audit"]
    L += ["", "OBSERVABILITY",
          f"  audit chain: {'verifies' if au['ok'] else 'BROKEN at line ' + str(au['broken_at'])} ({_lines(au['lines'])})",
          "  last relay scan: " + (f"{o['last_relay_scan']['when']} ({o['last_relay_scan']['from']})"
                                   if o["last_relay_scan"] else "none recorded"),
          "  last eval: " + (f"{o['evals']['ran']} · {o['evals']['passed']} passed, {o['evals']['failed']} failed"
                             if o["evals"] else "never run. python3 -m mimh eval"),
          "  research: " + ((", ".join(f"{k} {v}" for k, v in o["research"]["pairs"]) or "installed")
                            if o["research"]["installed"] else "not installed")]
    L += [f"  spend {s['act']:<18} 7 days ${s['cost_7d']:.2f} in {s['runs_7d']} runs · month ${s['month']:.2f}"
          f" of ${s['cap']:.2f}" for s in o["spend"]]
    L += [f"  run   {r['started']}  {r['act']:<18} {r['persona']:<9} {r['status']:<16} turns {r['turns']:<3} "
          f"${r['cost']:.2f}  {r['task']}" for r in o["runs"]]
    L += [f"  audit {e['ts']}  {e['actor']:<12} {e['action']:<20} {e['ref']} {'ok' if e['ok'] else 'NOT OK'}"
          for e in au["recent"]]
    L += ["", "BUILDING BLOCKS"]
    L += [f"  {b['block']:<28} {b['status']}\n  {'':<28} where: {b['where']}\n  {'':<28} tests: {b['tests']}"
          for b in view["blocks"]]
    if view["components"]:
        L += ["", "SUITE COMPONENTS (status as the person running each says)"]
        L += [f"  {c['label']:<16} {c['status']:<12} path {c['path']}" for c in view["components"]]
    return "\n".join(L)


# ---------------------------------------------------------------- the private page


STATUS_CLS = {"queued": "b-mute", "in_progress": "b-warn", "blocked": "b-warn", "done": "b-good", "failed": "b-crit",
              "recorded": "b-good",
              "pass": "b-good", "fail": "b-crit", "ok": "b-good", "not ok": "b-crit", "unreadable": "b-crit"}


def _badge(s) -> str:
    s = str(s)
    return f'<span class="badge {STATUS_CLS.get(s, "b-mute")}">{E(s.replace("_", " "))}</span>'


def render_html(view: dict) -> str:
    from .dashboard import CSS, grid, rows_table, tile
    a, t, h, o = view["approvals"], view["tasks"], view["handoffs"], view["observability"]
    au = o["audit"]
    stuck = h["by_status"]["blocked"] + h["by_status"]["failed"]
    tiles = [tile("Waiting on you", a["total"], "", "approvals across the roster"),
             tile("Open tasks", t["total"], "", f"{t['dated']} dated · {t['follow_ups']} follow-ups"),
             tile("Blockers", len(view["blockers"]), "", f"{stuck} card(s) blocked or failed, plus desks and data"),
             tile("Audit chain", "verifies" if au["ok"] else f"broken at {au['broken_at']}", "", _lines(au["lines"]))]
    more = _more(LIST, a["total"])
    appr = rows_table(f"Approvals · oldest first ({a['total']})", ["Age", "Act", "Kind", "Code", "What", "Answer with"],
                      [[E(x["age"]), E(x["act"]), E(x["kind"]), f"<code>{E(x['id'])}</code>", E(x["title"]),
                        f"<code>{E(x.get('answer', ''))}</code>" + (f" or <code>{E(x['or'])}</code>" if x.get("or")
                                                                   else "")] for x in a["items"][:LIST]]
                      + ([["", "", "", "", E(more), ""]] if more else []), "Nothing is waiting on you.")
    kinds = rows_table("Approvals by kind", ["Kind", "Waiting"],
                       [[E(k), str(v)] for k, v in a["by_kind"].items()], "None.", {1})
    task = rows_table(f"Tasks ({t['total']})", ["When", "Due", "Act", "Area", "What"],
                      [[E(x["bucket"]), E(x["due"] or "undated"), E(x["act"]), E(x["area"]), E(x["title"])]
                       for x in t["items"]]
                      + ([["", "", "", "", E(f"+{t['more']} more. One act's full list: python3 -m mimh -a ACT brief")]]
                         if t.get("more") else []), "No open tasks.")
    todo = rows_table("Agent to-dos by act", ["Act", "Items"], [[E(k), str(v)] for k, v in t["todos"].items()],
                      "No agent to-dos.", {1})
    status = rows_table("Cards by status", ["Status", "Cards"],
                        [[_badge(k), str(v)] for k, v in h["by_status"].items()], "", {1})
    cards = rows_table("Relay cards (relay.json)", ["Status", "Kind", "Card", "Title", "Owner", "To", "Next step",
                                                     "Date", "Attempts", "Last reason"],
                       [[_badge(x["status"]), E(x["kind"].replace("_", " ")), E(x["id"]), E(x["title"] or "–"),
                         E(x["owner"] or "–"), E(x["to"] or "–"), E(x["next_step"] or "–"), E(x["date"] or "–"),
                         str(x["attempts"]), E(x["reason"] if _new_reason(x) else "–")]
                        for x in h["cards"]]
                       + ([[E(f"+{h['more']} more"), "", "", "", "", "", E("python3 -m mimh relay status"), "", "", ""]]
                          if h.get("more") else []), "No cards handled yet.")
    new = rows_table(f"New in the inbox ({len(h['new_inbox'])})", ["Card", "Kind", "Title", "Owner", "To", "Date"],
                     [[E(x["id"]), E(x["kind"].replace("_", " ")), E(x["title"]), E(x["owner"]), E(x.get("to") or "–"),
                       E(x["date"] or "–")] for x in h["new_inbox"][:LIST]],
                     "Nothing new." if h["configured"] else "No relay folder set in suite.json.")
    outbox = rows_table("Latest outbox answers", ["Written", "Card", "Status", "Title"],
                        [[E(x["written"]), E(x["id"] or x["file"]), _badge(x["status"]), E(x["title"])]
                         for x in h["outbox"]], "No answers written yet.")
    block = rows_table(f"Blockers ({len(view['blockers'])})", ["Where", "What", "Detail"],
                       [[E(b["where"]), E(b["what"]), E(b["detail"])] for b in view["blockers"]], "Nothing blocked.")
    runs = rows_table("Recent agent runs", ["Started", "Act", "Agent", "Status", "Turns", "Cost", "Task"],
                      [[E(r["started"]), E(r["act"]), E(r["persona"]), E(r["status"]), str(r["turns"]),
                        f"${r['cost']:.2f}", E(r["task"])] for r in o["runs"]], "No runs yet.", {4, 5})
    spend = rows_table("AI spend (report.py)", ["Act", "Runs, 7 days", "7 days", "Month", "Cap"],
                       [[E(s["act"]), str(s["runs_7d"]), f"${s['cost_7d']:.2f}", f"${s['month']:.2f}",
                         f"${s['cap']:.2f}"] for s in o["spend"]], "No runs yet.", {1, 2, 3, 4})
    trail = rows_table("Last audit actions", ["When", "Actor", "Action", "Item", "OK"],
                       [[E(e["ts"]), E(e["actor"]), E(e["action"]), E(e["ref"]), _badge("ok" if e["ok"] else "not ok")]
                        for e in au["recent"]], "No audit lines yet.")
    scan = o["last_relay_scan"]
    ev = o["evals"]
    facts = rows_table("Checks", ["Check", "State", "Source"], [
        ["Audit chain", _badge("ok" if au["ok"] else "not ok"), E(f"{_lines(au['lines'])} · acts/_suite/audit.jsonl")],
        ["Last relay scan", E(scan["when"] if scan else "none recorded"), E(scan["from"] if scan else "–")],
        ["Last mimh eval", _badge("pass" if ev and ev["ok"] else "fail") if ev else "never run",
         E(f"{ev['ran']} · {ev['passed']} passed, {ev['failed']} failed" if ev else "run python3 -m mimh eval")],
        ["Research", E(", ".join(f"{k} {v}" for k, v in o["research"]["pairs"]) or "installed"
                       if o["research"]["installed"] else "not installed"), "mimh.research control_status()"],
        [E(READER[:1].upper() + READER[1:]), E(", ".join(f"{k} {v}" for k, v in h["reader"]["pairs"]) or "installed"
                                               if h["reader"]["installed"] else "not installed"),
         "mimh.relay control_status()"],
    ], "")
    blocks = rows_table("Building blocks · read from the installed code", ["Block", "Where it lives", "Status", "Tests"],
                        [[E(b["block"]), E(b["where"]), E(b["status"]), E(b["tests"])] for b in view["blocks"]], "")
    comps = rows_table("Suite components · status as each owner says", ["Component", "Status", "Path", "Meets the harness by"],
                       [[E(c["label"]), E(c["status"]), E(c["path"]), E(c["interface"])] for c in view["components"]],
                       "No suite.json yet.")
    body = (f'<header class="top"><div class="brand">Florra · Control room<span class="private">Private · Manager only</span>'
            f'</div><div class="sub">built {E(view["built"])} · {len(view["acts"])} act(s)</div></header>'
            f'<h1>Control room</h1><p class="sub">{E(h["connection"])}</p>{grid(tiles, "g4")}'
            f'<h3 class="sec">Approvals</h3><p class="sub">{E(HOW_TO_ANSWER)}</p>{grid([appr, kinds])}'
            f'<h3 class="sec">Tasks</h3>{grid([task, todo])}'
            f'<h3 class="sec">Handoffs</h3>{grid([status, new])}{cards}{outbox}'
            f'<h3 class="sec">Blockers</h3>{block}'
            f'<h3 class="sec">Observability</h3>{grid([facts, spend])}{grid([runs, trail])}'
            f'<h3 class="sec">Building blocks</h3>{blocks}{comps}')
    policy = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; connect-src 'none'"
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{policy}"><meta name="referrer" content="no-referrer">'
            f'<meta name="robots" content="noindex,nofollow"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Control room · Private</title><style>{CSS}</style></head><body class="viz-root"><main class="wrap">'
            f'{body}<footer>Private to the manager. Counts, codes, statuses, dates and titles only: no draft text, '
            f'payloads or audit details. Rebuild with python3 -m mimh control.</footer></main></body></html>')


def write(view: dict, base: Path | None = None) -> Path:
    from .exports import check_export, write_private
    base = Path(base or acts_dir())
    out = S.suite_dir(base) / OUT_FILE
    check_export(out, base=base)
    return write_private(out, render_html(view), suffix=".html")


# ---------------------------------------------------------------- the command line


def register(sub):
    c = sub.add_parser("control", help="the control room: approvals, tasks, handoffs, blockers and runs across "
                                       "the roster, as text and a private page")
    c.add_argument("--json", action="store_true", help="print counts only, for a status line")
    c.add_argument("--no-page", action="store_true", help="don't write acts/_suite/control.html")
    sub.add_parser("eval", help="offline guardrail evaluations; saves acts/_suite/evals.json")


def run(args) -> int:
    if args.cmd == "eval":
        from . import evals
        return evals.run(args)
    base = acts_dir()
    acts = [Act.load(args.act, base)] if args.act else None
    view = build_view(base, acts)
    page = None if args.no_page else write(view, base)
    if args.json:
        print(json.dumps(summary(view), indent=2, sort_keys=True))
    else:
        print(render_text(view))
    if page:
        print(f"control room: {page}", file=sys.stderr if args.json else sys.stdout)
    return 0
