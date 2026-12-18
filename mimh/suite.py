"""The Florra suite contract: how the harness sits behind Agent Relay.

Agent Relay is the front door. People and agents hand work over as cards there. The harness is
the back office behind it: desks, approvals, retrieval, guardrails, evaluations and logs. Other
parts (the Research Brain, Groundwork, Florra Scroll, the Phone Lab) stay separate apps. They meet
the harness only through files on disk that the manager points it at:

  suite.json    acts/_suite/suite.json      which components exist, where, what is on, who reads what
  cards         <relay>/inbox/*.json        work handed to the harness (read, never edited)
                <relay>/outbox/*.json       the harness's answers, one new file per answer
  relay state   acts/_suite/relay.json      each card's progress, so a stopped run resumes
  audit         acts/_suite/audit.jsonl     who did what to which item, hash-chained, never content

Nothing here opens a network connection, installs anything or writes private content to a log.
The real Agent Relay file format is not verified yet. The card below is the harness's own
contract; an adapter maps Relay's cards onto it once Relay's format is confirmed.

People and access: suite.json can name people and their roles. A note or card says who may read
it. These are local labels for a trusted computer, not logins: anyone with the files can read
them. They keep the right material in front of the right person; they do not stop a determined
reader (see SECURITY.md).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path

from .act import acts_dir

SUITE_DIR = "_suite"
AUDIT_FILE = "audit.jsonl"
AUDIT_HEAD = "audit.head"       # line count and last hash, rewritten with every audit line
AUDIT_LOCK = "audit.lock"
CONFIG_FILE = "suite.json"
RELAY_STATE = "relay.json"
CARD_VERSION = 1

# What each component is and how it meets the harness. "status" in suite.json is what the person
# who runs the component says about it; the harness never upgrades it on its own.
COMPONENTS = {
    "agent_relay": {"label": "Agent Relay", "role": "front door: task cards and manual handoffs",
                    "interface": "a folder with inbox/ and outbox/ of card files"},
    "research_brain": {"label": "Research Brain", "role": "linked research notes with sources",
                       "interface": "a folder of Markdown notes with front matter, read-only"},
    "groundwork": {"label": "Groundwork", "role": "local-first business studio",
                   "interface": "planned: cards through Agent Relay"},
    "florra_scroll": {"label": "Florra Scroll", "role": "prototype feed with simulated DMs",
                      "interface": "planned: cards through Agent Relay; no real DMs"},
    "phone_lab": {"label": "Phone Lab", "role": "phones for clips and accounts",
                  "interface": "paused: publishing is off"},
}
STATUSES = ("not set up", "planned", "in progress", "paused", "set up")

CARD_KINDS = ("research_handoff", "task", "approval_request", "result")
CARD_STATUSES = ("queued", "in_progress", "blocked", "done", "failed")
CARD_FIELDS = ("v", "id", "kind", "title", "owner", "status", "next_step", "date", "from", "to",
               "access", "payload", "created")
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{2,63}")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._'-]{0,63}")
SHA_RE = re.compile(r"[0-9a-f]{64}")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MAX_DETAIL = 160
EVERYONE = "everyone"
MANAGER = "manager"
AGENTS = "agents"
RESERVED_NAMES = {EVERYONE, MANAGER, AGENTS}   # labels with a meaning of their own; never a person's name
# C0 and C1 controls, line and paragraph separators, and the Unicode bidi controls: a card or a printed line
# that holds one can redraw or reorder what the manager reads in a terminal.
CTRL_RE = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


def suite_dir(acts: Path | None = None) -> Path:
    return Path(acts or acts_dir()) / SUITE_DIR


def _fsync_dir(d: Path) -> None:
    try:                                    # so a rename survives a power cut; not possible on Windows
        fd = os.open(d, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_json(p: Path, data) -> Path:
    """Write a whole file or nothing: a temporary file, flushed to disk, then renamed over the old one."""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    body = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()
    try:
        with open(tmp, "wb") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    _fsync_dir(p.parent)
    return p


def printable(text) -> str:
    """One line for a terminal: whitespace runs become one space, control and bidi characters are dropped."""
    return CTRL_RE.sub("", " ".join(str(text if text is not None else "").split()))


# ---------------------------------------------------------------- config


def load_config(acts: Path | None = None) -> dict:
    """suite.json, or the empty default. A damaged file raises; it is never silently replaced."""
    p = suite_dir(acts) / CONFIG_FILE
    if not p.exists():
        return {"v": 1, "components": {}, "modules": [], "people": {}}
    data = json.loads(p.read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{p}: not a settings object")
    for k, default in (("components", {}), ("modules", []), ("people", {})):
        data.setdefault(k, default)
    return data


def save_config(cfg: dict, acts: Path | None = None) -> Path:
    for key, c in (cfg.get("components") or {}).items():
        if key not in COMPONENTS:
            raise ValueError(f"Unknown component {key!r}. Known: {', '.join(COMPONENTS)}")
        if c.get("status", "not set up") not in STATUSES:
            raise ValueError(f"{key}: status must be one of {', '.join(STATUSES)}")
        for k in c:
            if re.search(r"key|token|secret|password", k, re.I):
                raise ValueError(f"{key}: {k} looks like a credential. Keep it in the Keychain or environment")
    people = cfg.get("people") or {}
    all_roles = {norm(r) for p in people.values() if isinstance(p, dict)
                 for r in (p.get("roles") or []) if isinstance(r, str)}
    seen = set()
    for name, p in people.items():
        if not NAME_RE.fullmatch(name) or norm(name) in RESERVED_NAMES:
            raise ValueError(f"person {name!r}: a short name, and not {', '.join(sorted(RESERVED_NAMES))}")
        if norm(name) in all_roles:
            raise ValueError(f"person {name!r}: that's also a role name. Give the person their own name")
        if norm(name) in seen:
            raise ValueError(f"person {name!r} is listed twice")
        seen.add(norm(name))
        roles = p.get("roles", []) if isinstance(p, dict) else None
        if not isinstance(roles, list) or not all(isinstance(r, str) and NAME_RE.fullmatch(r) for r in roles):
            raise ValueError(f"person {name!r}: roles is a list of short names")
    return _write_json(suite_dir(acts) / CONFIG_FILE, cfg)


def component_path(name: str, acts: Path | None = None) -> Path | None:
    c = (load_config(acts).get("components") or {}).get(name) or {}
    return Path(c["path"]).expanduser() if c.get("path") else None


# ---------------------------------------------------------------- access (labels, not logins)


def norm(label) -> str:
    """One way to compare a person, role or access label: trimmed, case-folded."""
    return str(label or "").strip().lower()


def is_everyone(label) -> bool:
    return norm(label) == EVERYONE


def person(name: str, acts: Path | None = None) -> dict | None:
    """The suite.json entry for a person, matched without case, or None if they aren't named there."""
    people = load_config(acts).get("people") or {}
    for k, v in people.items():
        if norm(k) == norm(name):
            return v if isinstance(v, dict) else {}
    return None


def unknown_person_note(name: str, acts: Path | None = None) -> str:
    """A warning when a --as/--by/--to name isn't in suite.json, else ''. Unknown names see only `everyone`."""
    if person(name, acts) is not None:
        return ""
    known = sorted((load_config(acts).get("people") or {}).keys())
    listed = f" (known: {', '.join(known[:8])}{', ...' if len(known) > 8 else ''})" if known else ""
    return (f"{name} isn't in suite.json{listed}. They see only notes marked everyone. "
            "Add them with: python3 -m mimh setup")


def may_read(user: str, access, acts: Path | None = None) -> bool:
    """Whether a named person may see an item whose access list is `access`.

    The list holds person names, role names, or "everyone". People are the ones named in suite.json:
    anyone else sees only "everyone" items, whatever name they give. Someone with the manager role
    sees everything, including items with an empty or missing list (manager only)."""
    if isinstance(access, str):
        access = [access]
    allowed = {norm(a) for a in (access or [])}
    if EVERYONE in allowed:
        return True
    entry = person(user, acts)
    if entry is None:
        return False
    roles = {norm(r) for r in entry.get("roles", []) if isinstance(r, str)}
    if MANAGER in roles:
        return True
    return bool(allowed & {norm(user), *roles})


# ---------------------------------------------------------------- cards


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_card(card: dict) -> list[str]:
    """Problems with a card, or []. A card is metadata only: content lives in files it points at."""
    if not isinstance(card, dict):
        return ["not a card object"]
    out = []
    if card.get("v") != CARD_VERSION:
        out.append(f"v must be {CARD_VERSION}")
    if not ID_RE.fullmatch(str(card.get("id", ""))):
        out.append("id: 3-64 letters, digits, dot, dash or underscore")
    if card.get("kind") not in CARD_KINDS:
        out.append(f"kind must be one of {', '.join(CARD_KINDS)}")
    if card.get("status") not in CARD_STATUSES:
        out.append(f"status must be one of {', '.join(CARD_STATUSES)}")
    for k in ("title", "owner"):
        v = card.get(k)
        if not isinstance(v, str) or not v.strip() or len(v) > 200 or "\n" in v:
            out.append(f"{k}: one line, 1-200 characters")
    for k in ("next_step", "from", "to"):
        v = card.get(k)
        if v is not None and (not isinstance(v, str) or len(v) > 200 or "\n" in v):
            out.append(f"{k}: one line, up to 200 characters")
    if card.get("date") and not DATE_RE.fullmatch(str(card["date"])):
        out.append("date: YYYY-MM-DD, or leave it out")
    acc = card.get("access")
    if acc is not None and (not isinstance(acc, list) or not all(isinstance(a, str) and NAME_RE.fullmatch(a) for a in acc)):
        out.append("access: a list of person or role names, or everyone")
    extra = set(card) - set(CARD_FIELDS)
    if extra:
        out.append(f"unknown fields: {printable(', '.join(sorted(map(str, extra))))[:120]}")
    payload = card.get("payload")
    if payload is not None:
        if not isinstance(payload, dict) or set(payload) - {"path", "sha256"}:
            out.append("payload: {path, sha256} only")
        else:
            p = str(payload.get("path", ""))
            if not p or p.startswith(("/", "~", "\\")) or ".." in Path(p).parts:
                out.append("payload.path: relative to the handoff folder, no .. or absolute paths")
            if not SHA_RE.fullmatch(str(payload.get("sha256", ""))):
                out.append("payload.sha256: 64 lowercase hex characters")
    if card.get("kind") == "research_handoff" and payload is None:
        out.append("a research handoff needs a payload: the pack's manifest path and sha256")
    for k in sorted(set(card) & set(CARD_FIELDS)):
        v = card[k]
        vals = v if isinstance(v, list) else list(v.values()) if isinstance(v, dict) else [v]
        if any(isinstance(x, str) and CTRL_RE.search(x) for x in vals):
            out.append(f"{k}: no control or text-direction characters")
    return out


def card_digest(card: dict) -> str:
    """A card's identity for replay: the same card read twice is the same work."""
    body = {k: card.get(k) for k in CARD_FIELDS if k not in ("status", "next_step")}
    return digest(json.dumps(body, sort_keys=True, separators=(",", ":")).encode())


# ---------------------------------------------------------------- relay state (resumable)


def load_relay_state(acts: Path | None = None) -> dict:
    """{card_digest: {"id", "status", "attempts", "last_error", "next_try", "result", "updated"}}.

    A damaged file raises a ValueError that says so. It is never silently replaced."""
    p = suite_dir(acts) / RELAY_STATE
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict) or not all(isinstance(e, dict) and isinstance(e.get("id"), str)
                                             and isinstance(e.get("status"), str) for e in data.values()):
        raise ValueError(f"{p}: damaged. Move it aside to start over; nothing was changed")
    return data


def save_relay_state(state: dict, acts: Path | None = None) -> Path:
    return _write_json(suite_dir(acts) / RELAY_STATE, state)


# ---------------------------------------------------------------- audit
#
# audit.jsonl is a hash chain: each line holds the hash of the line before it. audit.head is a second,
# small file rewritten with every line: how many lines there are and the last one's hash. Together they
# catch an edited, reordered or removed line, a trail cut short, and a careless rewrite. They do not stop
# someone who can write to acts/_suite/: such a person can rewrite both files consistently. There is no key.


ZERO = "0" * 64


def _line_hash(prev: str, entry: dict) -> str:
    return digest((prev + json.dumps(entry, sort_keys=True, separators=(",", ":"))).encode())


@contextmanager
def _locked(p: Path):
    """An exclusive lock held across reading the chain's end and appending, so two writers never fork it."""
    try:
        import fcntl
    except ImportError:                                 # Windows
        fcntl = None
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:                                           # lock the first byte, waiting up to a minute
            import msvcrt
            deadline = time.monotonic() + 60
            while True:
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise ValueError(f"{p}: another process has held the audit lock for a minute") from None
                    time.sleep(0.05)
        yield
    finally:
        if fcntl is None:
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        os.close(fd)                                    # closing also releases the flock


def _damaged(d: Path, line, why: str) -> ValueError:
    return ValueError(f"audit trail damaged at line {line} ({why}). See it with python3 -m mimh relay audit, then move "
                      f"{d / AUDIT_FILE} and {d / AUDIT_HEAD} aside (keep them) to start a new chain. Nothing was written")


def _read_head(d: Path) -> dict | None:
    hp = d / AUDIT_HEAD
    if not hp.exists():
        return None
    try:
        h = json.loads(hp.read_text(encoding="utf-8"))
        if not (isinstance(h, dict) and isinstance(h.get("lines"), int) and h["lines"] >= 0
                and isinstance(h.get("hash"), str) and SHA_RE.fullmatch(h["hash"])):
            raise ValueError
    except (ValueError, OSError):
        raise ValueError(f"{hp}: damaged. See the trail with python3 -m mimh relay audit, then move {d / AUDIT_FILE} "
                         f"and {hp} aside (keep them) to start a new chain. Nothing was written") from None
    return h


def _parse_line(raw: bytes):
    """An audit line as a dict with a usable prev and hash, or None."""
    try:
        e = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(e, dict) or not SHA_RE.fullmatch(str(e.get("hash", ""))) \
            or not SHA_RE.fullmatch(str(e.get("prev", ""))):
        return None
    return e


def _lines(p: Path) -> list[bytes]:
    """The trail's lines. A last line without its newline is kept, so it shows as damaged."""
    raw = p.read_bytes().split(b"\n")
    if raw and raw[-1] == b"":
        raw.pop()
    return raw


def _head_problem(hashes: list[str], head: dict | None) -> str:
    """Why the trail disagrees with its head record, or ''. Lines after the recorded head are allowed: the
    head of the newest line may not have been written yet when a process stopped."""
    if head is None or head["lines"] == 0:
        return ""
    if len(hashes) < head["lines"]:
        return f"{head['lines'] - len(hashes)} line(s) missing since the last recorded head ({head['lines']} recorded)"
    if hashes[head["lines"] - 1] != head["hash"]:
        return f"line {head['lines']} differs from the last recorded head"
    return ""


def _chain_end(d: Path) -> tuple[str, int]:
    """(last hash, line count), after checking the end of the trail and its head. Damage raises ValueError."""
    p = d / AUDIT_FILE
    head = _read_head(d)
    if not p.exists() or p.stat().st_size == 0:
        if head and head["lines"]:
            raise _damaged(d, 1, f"{AUDIT_FILE} is gone or empty, {AUDIT_HEAD} records {head['lines']} lines")
        return ZERO, 0
    size = p.stat().st_size
    with open(p, "rb") as f:
        f.seek(max(0, size - 8192))
        tail = f.read()
    last = _parse_line(tail[:-1].rsplit(b"\n", 1)[-1]) if tail.endswith(b"\n") else None
    if last and head and last["hash"] == head["hash"]:
        return last["hash"], head["lines"]                          # the usual case: no full read
    if last and head and last["prev"] == head["hash"]:
        return last["hash"], head["lines"] + 1                      # the head of the last line was never written
    lines = _lines(p)
    if last is None:
        why = "a blank line" if not lines[-1].strip() else "an incomplete or unreadable line"
        raise _damaged(d, len(lines), why)
    problem = _head_problem([(_parse_line(x) or {}).get("hash", "") for x in lines], head)
    if problem:
        raise _damaged(d, min(len(lines) + 1, head["lines"]), problem)
    return last["hash"], len(lines)


def check_audit(acts: Path | None = None) -> None:
    """Raise a ValueError that says what to do if the next audit line can't be written. Writes nothing."""
    d = suite_dir(acts)
    with _locked(d / AUDIT_LOCK):
        _chain_end(d)


def audit(action: str, ref: str, *, actor: str, acts: Path | None = None, ok: bool = True,
          sha256: str = "", detail: str = "") -> dict:
    """Append one line to the audit trail: who did what to which item.

    Never content. `detail` is a short reason (one line, 160 characters); `sha256` fingerprints
    whatever was handled, so a later check can prove it without storing it. A damaged end of the
    trail raises a ValueError that says how to start a new chain; nothing is appended past damage."""
    for name, v in (("action", action), ("ref", ref), ("actor", actor)):
        if not isinstance(v, str) or not v.strip() or len(v) > 120 or CTRL_RE.search(v):
            raise ValueError(f"audit {name}: one short line")
    if sha256 and not SHA_RE.fullmatch(sha256):
        raise ValueError("audit sha256: 64 lowercase hex characters")
    detail = printable(detail or "")
    if len(detail) > MAX_DETAIL:
        raise ValueError("audit detail: keep it under 160 characters; never put content here")
    d = suite_dir(acts)
    d.mkdir(parents=True, exist_ok=True)
    p = d / AUDIT_FILE
    with _locked(d / AUDIT_LOCK):
        prev, n = _chain_end(d)
        entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "actor": actor, "action": action, "ref": ref,
                 "ok": bool(ok), "sha256": sha256, "detail": detail, "prev": prev}
        entry["hash"] = _line_hash(prev, entry)
        line = (json.dumps(entry, sort_keys=True) + "\n").encode()
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0),
                     0o600)
        try:
            if os.write(fd, line) != len(line):                    # one write on an append-only descriptor
                raise OSError(f"{p}: the audit line was not written whole")
            os.fsync(fd)
        finally:
            os.close(fd)
        _write_json(d / AUDIT_HEAD, {"v": 1, "lines": n + 1, "hash": entry["hash"]})
    return entry


def verify_audit(acts: Path | None = None) -> dict:
    """Walk the chain, then compare it with the head record.

    Any edited, removed or reordered line breaks the chain from that point on; lines cut from the end, or
    a last line that differs from the head, are caught by the head. Someone who rewrites both files is not
    caught: this is a check against accidents and careless edits, not a signature."""
    d = suite_dir(acts)
    p = d / AUDIT_FILE
    try:
        head = _read_head(d)
    except ValueError:
        n = len(_lines(p)) if p.exists() else 0
        return {"ok": False, "lines": n, "broken_at": max(n, 1), "reason": f"{AUDIT_HEAD} is damaged"}
    lines = _lines(p) if p.exists() else []
    prev, hashes = ZERO, []
    for n, raw in enumerate(lines, 1):
        e = _parse_line(raw)
        if e is None:
            return {"ok": False, "lines": n, "broken_at": n, "reason": "an unreadable line"}
        h = e.pop("hash")
        if e.get("prev") != prev or _line_hash(prev, e) != h:
            return {"ok": False, "lines": n, "broken_at": n, "reason": "edited, removed or reordered"}
        prev = h
        hashes.append(h)
    problem = _head_problem(hashes, head)
    if problem:
        return {"ok": False, "lines": len(lines), "broken_at": min(len(lines) + 1, head["lines"]), "reason": problem}
    return {"ok": True, "lines": len(lines), "broken_at": None}


def read_audit(acts: Path | None = None, limit: int = 200) -> list[dict]:
    """The last `limit` lines. An unreadable line is reported in its place (action "unreadable"), never raised."""
    p = suite_dir(acts) / AUDIT_FILE
    if not p.exists():
        return []
    lines = _lines(p)
    start = max(0, len(lines) - max(0, limit))
    out = []
    blank = {"ts": "", "actor": "", "action": "", "ref": "", "ok": False, "sha256": "", "detail": ""}
    for i, raw in enumerate(lines[start:], start + 1):
        try:
            e = json.loads(raw)
        except (ValueError, RecursionError):
            e = None
        if not isinstance(e, dict):
            e = {"action": "unreadable", "ref": f"line {i}", "detail": "not a readable audit line: skipped",
                 "unreadable": True}
        out.append({**blank, **e})
    return out
