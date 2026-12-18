"""The harness side of Agent Relay: read handed-over cards, route them, answer in the outbox.

Agent Relay is the front door. A relay folder has two subfolders:

  inbox/    cards handed to the harness, one JSON file each. Read, never edited or deleted.
  outbox/   the harness's answers: one new result card per processed card, never overwritten.

`relay scan --as PERSON` reads each inbox card meant for that person (a regular .json file, 64 KB at
most, checked with suite.validate_card) and routes it by kind:

  research_handoff  research.verify_card as the addressee: hashes, sources, dates, staleness, access
  approval_request  one decision in the act's approvals queue. Nothing runs, before or after the answer
  task              recorded in relay state (status "recorded") as a handoff for the control room
  result            left alone: answers are not work

A card's `to` decides who processes it: the person of that name, or anyone with that role, or anyone
for `everyone`. There is no manager override: the manager's scan leaves cards addressed to others alone.

Progress lives in relay state (acts/_suite/relay.json), keyed by suite.card_digest, so a stopped
scan resumes and a done card is never redone. A file that isn't there yet (a pack still syncing)
is tried again by the first scan after 1m, 5m, 30m and 2h, then the card is blocked until the manager
runs `relay retry`. Nothing runs on its own between scans. A card that isn't valid JSON yet and changed
in the last 2 minutes waits for a later scan. Permanent problems (an invalid card, a hash mismatch, no
access) fail at once. One bad file never stops the scan: links, pipes and sockets are skipped unread,
and an error on one card is recorded for that card. Every step goes to the hash-chained audit with ids,
sha256 and short reasons only.

Agent Relay's own file format is not verified. These cards are the harness's contract; an adapter
maps Relay's cards onto them once Relay's format is confirmed. No live connection exists.
"""
from __future__ import annotations

import datetime as dt
import errno
import json
import os
import shlex
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from . import research, suite

INBOX, OUTBOX = "inbox", "outbox"
MAX_CARD_BYTES = 64 * 1024
BACKOFF = (60, 300, 1800, 7200)          # after transient failure 1, 2, 3 and 4
MAX_TRANSIENT = 5                         # the fifth blocks the card
PARTIAL_GRACE = 120                       # an unparseable card this fresh may still be syncing
FINAL = ("done", "recorded", "failed", "blocked")
STATUSES = ("queued", "done", "recorded", "failed", "blocked")
HARMLESS = {".DS_Store", "Thumbs.db", "desktop.ini"}
MAX_STEP = 200
# Never follow a link and never wait on a pipe: whatever the inbox holds, a scan reads it without blocking.
_O_READ = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts))


def _wait(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}h" if s >= 3600 else f"{s // 60}m" if s >= 60 else f"{s}s"


def _q(x) -> str:
    return shlex.quote(str(x))


def _fit(*steps: str) -> str:
    """The first next step that fits a card whole. A command is never cut in the middle: a shorter form is used."""
    for step in steps:
        step = suite.printable(step)
        if len(step) <= MAX_STEP:
            return step
    return suite.printable(steps[-1])[:MAX_STEP]


# ---------------------------------------------------------------- folders


def init(path) -> list[str]:
    """Make inbox/ and outbox/ in a new or empty folder. A folder with anything else may be Relay's own."""
    p = Path(path).expanduser()
    if p.is_symlink():
        raise ValueError(f"{p} is a link. Use a real, new folder")
    if p.exists():
        if not p.is_dir():
            raise ValueError(f"{p} is a file. Use a new or empty folder")
        other = [c.name for c in p.iterdir()
                 if c.name not in HARMLESS and not (c.name in (INBOX, OUTBOX) and c.is_dir() and not c.is_symlink())]
        if other:
            raise ValueError(f"{p} already holds other files ({len(other)}). It may be Agent Relay's own folder. "
                             "Use a new or empty folder; nothing was changed")
    made = []
    for sub in (INBOX, OUTBOX):
        d = p / sub
        if not d.exists():
            d.mkdir(parents=True)
            made.append(str(d))
    return made


def relay_path(relay=None, acts: Path | None = None) -> Path:
    """The relay folder: --relay, else suite.json's agent_relay path. It must have inbox/ and outbox/."""
    p = Path(relay).expanduser() if relay else suite.component_path("agent_relay", acts)
    if p is None:
        raise ValueError("No relay folder given. Pass --relay PATH, or set agent_relay's path in suite.json")
    for d in (p, p / INBOX, p / OUTBOX):
        if d.is_symlink():
            raise ValueError(f"{d} is a link: not followed")
        if not d.is_dir():
            raise ValueError(f"{d} not found. Set the folder up with: python3 -m mimh relay init {_q(p)}")
    return p


@contextmanager
def _one_scan(acts):
    """One scan at a time per harness, so two scans never write relay state over each other."""
    d = suite.suite_dir(acts)
    d.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:                     # not on macOS or Linux: no lock, one scan at a time by hand
        yield
        return
    with open(d / "relay.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("Another relay scan is running. Try again when it finishes") from None
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


# ---------------------------------------------------------------- routing


def _labels(person: str, acts=None) -> set:
    """What a card's `to` can name to reach this person: their name and, if suite.json lists them, their roles."""
    entry = suite.person(person, acts)
    roles = {suite.norm(r) for r in (entry or {}).get("roles", []) if isinstance(r, str)}
    return {suite.norm(person)} | roles


def for_person(person: str, card: dict, acts=None) -> bool:
    """Whether this person's scan processes the card.

    With `to`: only the person of that name, or anyone with that role, or anyone for `everyone`. No manager
    override: who processes a card is who it is addressed to. Without `to`: whoever its access list lets read
    it. With neither: whoever scans."""
    to = suite.norm(card.get("to"))
    if to:
        return suite.is_everyone(to) or to in _labels(person, acts)
    if card.get("access"):
        return suite.may_read(person, card["access"], acts)
    return True


def _scan_cmds(relay: Path, person: str, act=None, acts=None) -> tuple[str, str]:
    """The command that scans this relay folder again as this person: in full, and with RELAY for a long path."""
    default = suite.component_path("agent_relay", acts)
    base = f"python3 -m mimh{f' -a {_q(act.slug)}' if act else ' -a ACT'} relay scan --as {_q(person)}"
    if default is not None and default.resolve() == relay.resolve():
        return base, base
    return f"{base} --relay {_q(relay.absolute())}", f"{base} --relay RELAY"


def _research(card, relay, person, acts, brain, today, days, fpath):
    # The scanner is the addressee (or holds the addressed role): see for_person. Access is checked as them.
    res = research.verify_card(card, relay, person, brain=brain, acts=acts, today=today, days=days)
    suite.audit("research.verify", card["id"], actor=person, acts=acts, ok=res["status"] != "failed",
                sha256=res["manifest_sha256"], detail=research.summary(res))
    n = len(res["notes"])
    if res["status"] == "failed" and res.get("transient"):
        reason = res["problems"][0] if res["problems"] else next(
            (r["reasons"][0] for r in res["notes"] if r["status"] == "failed"), "a file is not there yet")
        return {"transient": True, "reason": suite.printable(reason)[:120]}
    if res["status"] == "failed":
        reason = suite.printable(res["problems"][0] if res["problems"] else next(
            (f"note {r['n']}: {r['reasons'][0]}" for r in res["notes"] if r["status"] == "failed"), "check failed"))
        return {"status": "failed", "verdict": f"failed ({n} notes)", "reason": reason[:120],
                "next_step": f"The sender rebuilds the pack. Reason: {reason[:120]}"}
    if res["status"] == "verified with warnings":
        warned = sum(1 for r in res["notes"] if r["status"] == "warning")
        cmd = f"python3 -m mimh research verify {_q(fpath)} --as {_q(person)}"
        return {"status": "done", "verdict": f"verified with warnings ({n} notes, {warned} warned)",
                "next_step": _fit(f"Usable. Read the warnings first: {cmd}",
                                  f"Usable. Read the warnings first: python3 -m mimh research verify CARD --as "
                                  f"{_q(person)} (CARD: this card's file in the relay inbox)")}
    return {"status": "done", "verdict": f"verified ({n} notes)",
            "next_step": "Usable. Hashes, sources, dates and access checked"}


def _approval(card, digest, person, acts, act, relay, version=""):
    if act is None:
        retry_cmd = f"python3 -m mimh relay retry {_q(card['id'])}"
        full, short = _scan_cmds(relay, person, None, acts)
        return {"status": "blocked", "verdict": "needs an act", "reason": "approval request without an act",
                "next_step": _fit(f"First {retry_cmd}, then {full} (ACT: the act this request is for)",
                                  f"First {retry_cmd}, then {full}",
                                  f"First {retry_cmd}, then {short} (ACT: the act; RELAY: this relay folder)",
                                  f"First {retry_cmd}, then {short}")}
    from .store import LocalStore
    store = LocalStore(act.home, act)
    call = {"question": card["title"], "options": ["Yes, as the card asks", "No"], "pick": None,
            "unblocks": card.get("next_step") or f"Agent Relay card {card['id']}",
            "cost": "Nothing runs from this answer. A person acts on it"}
    aid, st, replaced = store._add_relay_decision(card["id"], digest, "Agent Relay", call, version=version)
    suite.audit("approvals.queue", card["id"], actor=person, acts=acts,
                detail=f"{'queued' if st == 'pending' else 'already ' + st} as {aid} for {act.slug}"
                       + (f"; replaced {', '.join(replaced)}" if replaced else ""))
    answer = f"python3 -m mimh -a {_q(act.slug)} answer {_q(aid)} yes"
    if st == "superseded":
        return {"status": "done", "verdict": f"replaced by a newer version ({aid} withdrawn)", "approval": aid,
                "next_step": "A newer version of this card holds the question. Nothing runs from this one"}
    if st != "pending":
        return {"status": "done", "verdict": f"already {st} as {aid}", "approval": aid,
                "next_step": f"Already answered ({st}). Nothing runs either way"}
    return {"status": "done", "verdict": f"queued for approval as {aid}", "approval": aid, "replaced": replaced,
            "next_step": _fit(f"Waiting on {act.decider}: {answer} (or no). Nothing runs either way",
                              f"Waiting on the decider: {answer} (or no). Nothing runs either way")}


def _task(card, person, acts):
    suite.audit("relay.task", card["id"], actor=person, acts=acts, detail="recorded as a handoff")
    owner = card.get("owner", "")
    return {"status": "done", "state": "recorded", "verdict": f"recorded for {owner}",
            "handoff": {k: card.get(k) for k in ("title", "owner", "from", "to", "date", "next_step") if card.get(k)},
            "next_step": f"Recorded for the control room. {owner} has it; nothing ran"[:MAX_STEP]}


# ---------------------------------------------------------------- reading files


class _Skip(Exception):
    """A file that isn't a card to read now: a link, a pipe, a socket, a device, or one that went away."""


def _read_file(f: Path, cap: int) -> tuple[bytes, os.stat_result]:
    """At most cap+1 bytes of a regular file. Never follows a link, never waits on a pipe, never reads a device."""
    try:
        st = os.lstat(f)
    except FileNotFoundError:
        raise _Skip("gone before it was read") from None
    if stat.S_ISLNK(st.st_mode):
        raise _Skip("a link: not followed")
    if not stat.S_ISREG(st.st_mode):
        raise _Skip("not a regular file: not read")
    try:
        fd = os.open(f, _O_READ)
    except FileNotFoundError:
        raise _Skip("gone before it was read") from None
    except OSError as exc:
        raise _Skip("a link: not followed" if exc.errno == getattr(errno, "ELOOP", None)
                    else f"could not be opened ({errno.errorcode.get(exc.errno, type(exc).__name__)})") from None
    try:
        st = os.fstat(fd)                   # the file actually opened, in case it was swapped after lstat
        if not stat.S_ISREG(st.st_mode):
            raise _Skip("not a regular file: not read")
        chunks, left = [], cap + 1
        while left > 0:
            chunk = os.read(fd, min(left, 65536))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
    except OSError as exc:
        raise _Skip(f"could not be read ({errno.errorcode.get(exc.errno, type(exc).__name__)})") from None
    finally:
        os.close(fd)
    return b"".join(chunks), st


def _parse_card(raw: bytes) -> tuple[dict | None, list[str], str, bool]:
    """(card or None, problems, the card's own id if usable, whether it may just be half-written)."""
    if len(raw) > MAX_CARD_BYTES:
        return None, [f"card file over {MAX_CARD_BYTES // 1024} KB"], "", False
    try:
        card = json.loads(raw)
    except RecursionError:
        return None, ["not valid JSON: nested too deeply"], "", False
    except ValueError:
        return None, ["not valid JSON"], "", True
    try:
        problems = suite.validate_card(card)
    except RecursionError:
        return None, ["not a card object: nested too deeply"], "", False
    own = card.get("id") if isinstance(card, dict) else ""
    own = own if isinstance(own, str) and suite.ID_RE.fullmatch(own) else ""
    return (card if not problems else None), problems, own, False


# ---------------------------------------------------------------- results


def _result(relay: Path, card: dict | None, cid: str, key: str, status: str, verdict: str, next_step: str,
            person: str, now: float) -> tuple[str, str]:
    """One result card in outbox/. If an interrupted scan already wrote this exact result, reuse it."""
    rid = f"res-{cid[:40]}-{key.replace('raw-', 'r')[:8]}-{status}"
    path = relay / OUTBOX / f"{rid}.json"
    try:
        os.lstat(path)
        there = True
    except FileNotFoundError:
        there = False
    if there:
        try:
            raw, _ = _read_file(path, MAX_CARD_BYTES)
        except _Skip as why:
            raise ValueError(f"outbox/{rid}.json is already there and is {why}: not touched") from None
        return path.name, suite.digest(raw)
    out = {"v": suite.CARD_VERSION, "id": rid, "kind": "result", "status": status, "owner": person,
           "title": suite.printable(f"{cid}: {verdict}")[:200], "next_step": suite.printable(next_step)[:MAX_STEP],
           "from": "harness", "date": dt.date.fromtimestamp(now).isoformat(), "created": _iso(now)}
    if card:
        if card.get("from") or card.get("owner"):
            out["to"] = card.get("from") or card.get("owner")
        if card.get("access"):
            out["access"] = card["access"]
    problems = suite.validate_card(out)
    if problems:
        raise ValueError("result card: " + "; ".join(problems))
    body = (json.dumps(out, indent=2, sort_keys=True) + "\n").encode()
    research._write_new(path, body)
    return path.name, suite.digest(body)


# ---------------------------------------------------------------- scan


def scan(relay, person: str, *, acts: Path | None = None, act=None, brain: Path | None = None,
         now: float | None = None, today: dt.date | None = None, days: int = research.STALE_DAYS) -> dict:
    """Process every inbox card that is for this person and not done yet. Safe to run again.

    One file never stops the scan: a file that isn't a regular file is skipped unread, and an error on one
    card is recorded for that card (or, if even that fails, listed under "errors" and tried again next scan)."""
    person = (person or "").strip()
    if not suite.NAME_RE.fullmatch(person) or suite.norm(person) in suite.RESERVED_NAMES:
        raise ValueError("--as names one person, not everyone, manager or agents")
    if suite.person(person, acts) is None and suite.norm(person) in {
            suite.norm(r) for e in (suite.load_config(acts).get("people") or {}).values() if isinstance(e, dict)
            for r in (e.get("roles") or []) if isinstance(r, str)}:
        raise ValueError(f"--as names one person: {person} is a role in suite.json")
    relay = relay_path(relay, acts)
    now = time.time() if now is None else now
    rep = {"done": [], "failed": [], "blocked": [], "retrying": [], "waiting": [], "skipped": [], "errors": [],
           "already": 0}
    with _one_scan(acts):
        suite.check_audit(acts)             # a damaged trail stops the scan before any card is half done
        state = suite.load_relay_state(acts)

        def skip(fref, why, log=True):
            rep["skipped"].append((fref, why))
            if log:
                suite.audit("relay.skip", fref, actor=person, acts=acts, ok=False, detail=why)

        def one(f: Path, fref: str, ref: list):
            try:
                st = os.lstat(f)
            except FileNotFoundError:
                return skip(fref, "gone before it was read", log=False)
            if stat.S_ISLNK(st.st_mode):
                return skip(fref, "a link: not followed")
            if stat.S_ISDIR(st.st_mode):
                return
            if f.suffix.lower() != ".json":
                return skip(fref, "not a .json card", log=False)
            try:
                raw, st = _read_file(f, MAX_CARD_BYTES)
            except _Skip as why:
                return skip(fref, str(why), log=str(why) != "gone before it was read")
            card, problems, own_id, partial = _parse_card(raw)
            sha = suite.digest(raw)
            if card and card["kind"] != "result" and not for_person(person, card, acts):
                return                      # someone else's card: left as it is, not counted or named
            if card and card["kind"] == "result":
                return rep["skipped"].append((card["id"], "a result card: nothing to do"))
            key = suite.card_digest(card) if card else "raw-" + sha
            entry = state.get(key)
            if entry and entry["status"] in FINAL:
                rep["already"] += 1
                return
            if entry and entry.get("next_try", 0) > now:
                rep["waiting"].append((entry["id"], _iso(entry["next_try"])))
                return
            if partial and abs(now - st.st_mtime) < PARTIAL_GRACE:
                # Probably still being written or synced: no failure, no result yet. A later scan reads it again.
                rep["waiting"].append((fref, _iso(st.st_mtime + PARTIAL_GRACE)))
                suite.audit("relay.wait", fref, actor=person, acts=acts, ok=False, sha256=sha,
                            detail="not valid JSON yet and changed in the last 2 minutes")
                return
            cid = own_id or "unreadable-" + sha[:8]
            ref[0] = cid
            entry = entry or {"id": cid, "kind": card["kind"] if card else "invalid", "file": f.name,
                              "card_sha256": sha, "attempts": 0, "first_seen": _iso(now)}
            entry["attempts"] += 1
            suite.audit("relay.read", cid, actor=person, acts=acts, sha256=sha,
                        detail=f"{entry['kind']} card, attempt {entry['attempts']}")
            try:
                if problems:
                    why = suite.printable(problems[0])[:120]
                    out = {"status": "failed", "verdict": "invalid card", "reason": why,
                           "next_step": f"The sender fixes the card and sends a new one: {why}"}
                elif card["kind"] == "research_handoff":
                    out = _research(card, relay, person, acts, brain, today, days, f.absolute())
                elif card["kind"] == "approval_request":
                    try:
                        out = _approval(card, key, person, acts, act, relay,
                                        version=str(card.get("created") or _iso(st.st_mtime)))
                    except (OSError, research.Transient):
                        raise
                    except Exception as exc:          # the act's approvals, not the card: fix, then retry
                        why = f"approvals queue: {type(exc).__name__}: {suite.printable(exc)[:80]}"
                        out = {"status": "blocked", "verdict": "approvals queue unavailable", "reason": why,
                               "next_step": _fit(f"Fix the act's approvals ({why[:60]}), then python3 -m mimh relay "
                                                 f"retry {_q(cid)}", f"Fix the act's approvals, then: python3 -m mimh relay retry {_q(cid)}")}
                else:
                    out = _task(card, person, acts)
            except (OSError, research.Transient) as exc:
                out = {"transient": True, "reason": f"{type(exc).__name__}: {suite.printable(exc)[:100]}"}
            except Exception as exc:                  # a malformed pack or a harness bug: this card fails, not the scan
                why = f"check failed: {type(exc).__name__}"
                out = {"status": "failed", "verdict": "check failed", "reason": why,
                       "next_step": f"The sender checks the card and its files and sends a new card ({why})"}
            entry["updated"] = _iso(now)
            if out.get("transient"):
                entry["last_error"] = out["reason"]
                if entry["attempts"] >= MAX_TRANSIENT:
                    out = {"status": "blocked", "verdict": f"blocked after {entry['attempts']} tries",
                           "reason": out["reason"],
                           "next_step": _fit(f"Fix the cause ({out['reason'][:80]}), then: python3 -m mimh relay "
                                             f"retry {_q(cid)}", f"Fix the cause, then: python3 -m mimh relay retry {_q(cid)}")}
                else:
                    wait = BACKOFF[entry["attempts"] - 1]
                    entry.update(status="queued", next_try=now + wait)
                    state[key] = entry
                    suite.save_relay_state(state, acts)
                    suite.audit("relay.retry_later", cid, actor=person, acts=acts, ok=False,
                                detail=f"attempt {entry['attempts']}, next scan after {_wait(wait)}: {out['reason'][:80]}")
                    rep["retrying"].append((cid, _wait(wait), out["reason"]))
                    return
            name, rsha = _result(relay, card, cid, key, out["status"], out["verdict"], out["next_step"], person, now)
            entry.update(status=out.get("state", out["status"]), next_try=0, result=name, verdict=out["verdict"])
            if out.get("reason"):
                entry["last_error"] = out["reason"]
            for k in ("handoff", "approval"):
                if out.get(k):
                    entry[k] = out[k]
            for old in out.get("replaced") or ():    # an older version of this card: its question was withdrawn
                for e in state.values():
                    if e.get("approval") == old:
                        e.update(approval_status="superseded", approval_superseded_by=out["approval"])
            state[key] = entry
            suite.save_relay_state(state, acts)
            suite.audit("relay.result", name[:-5], actor=person, acts=acts, ok=out["status"] == "done",
                        sha256=rsha, detail=f"{cid} {out['status']}")
            rep[out["status"]].append((cid, out["verdict"]))

        for f in sorted((relay / INBOX).iterdir()):
            if f.name.startswith(".") or f.name in HARMLESS:
                continue
            fref = "file-" + suite.digest(os.fsencode(f.name))[:12]
            ref = [fref]
            try:
                one(f, fref, ref)
            except Exception as exc:                  # last resort: report it, keep going, try it again next scan
                rep["errors"].append((ref[0], f"{type(exc).__name__}: {suite.printable(exc)[:100]}"))
                try:
                    suite.audit("relay.error", ref[0], actor=person, acts=acts, ok=False,
                                detail=f"not processed ({type(exc).__name__}); tried again next scan")
                except Exception:
                    pass
    return rep


# ---------------------------------------------------------------- status, retry, audit


def status(acts: Path | None = None) -> list[dict]:
    rows = sorted(suite.load_relay_state(acts).values(), key=lambda e: (e.get("updated", ""), e["id"]))
    return [{k: e.get(k) for k in ("id", "kind", "status", "attempts", "next_try", "last_error", "result",
                                   "verdict", "approval", "approval_status", "updated")} for e in rows]


def retry(card_id: str, *, by: str, acts: Path | None = None) -> int:
    """Put a blocked card back in line once the manager has fixed the cause."""
    if not suite.NAME_RE.fullmatch(by or ""):
        raise ValueError("--by names who fixed it")
    with _one_scan(acts):
        state = suite.load_relay_state(acts)
        hits = [e for e in state.values() if e["id"] == card_id]
        if not hits:
            raise ValueError(f"No card {suite.printable(card_id)[:64]!r} in relay state")
        blocked = [e for e in hits if e["status"] == "blocked"]
        if not blocked:
            raise ValueError(f"{suite.printable(card_id)[:64]} is {hits[-1]['status']}, not blocked. Only a blocked card goes back in line; "
                             "a failed card needs a new card from its sender")
        for e in blocked:
            e.update(status="queued", attempts=0, next_try=0, retried=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                     previous_error=e.get("last_error", ""))
        suite.save_relay_state(state, acts)
    suite.audit("relay.retry", card_id, actor=by, acts=acts, detail="blocked card back in line")
    return len(blocked)


# ---------------------------------------------------------------- command line


def register(sub):
    rp = sub.add_parser("relay", help="Agent Relay's inbox and outbox: init, scan, status, retry, audit")
    rs = rp.add_subparsers(dest="relay_cmd", required=True)
    i = rs.add_parser("init", help="make inbox/ and outbox/ in a new or empty folder")
    i.add_argument("path")
    s = rs.add_parser("scan", help="read inbox cards, route them, write one result each to outbox/")
    s.add_argument("--as", dest="person", required=True, help="who is scanning (a name in suite.json)")
    s.add_argument("--relay", help="the relay folder (default: agent_relay in suite.json)")
    s.add_argument("--brain", help="the Research Brain, for packs without copies (default: suite.json)")
    s.add_argument("--days", type=int, default=research.STALE_DAYS)
    s.add_argument("--today", help="YYYY-MM-DD to check staleness as of that day")
    st = rs.add_parser("status", help="every card the harness has seen and where it stands")
    st.add_argument("--json", action="store_true")
    r = rs.add_parser("retry", help="put a blocked card back in line after fixing the cause")
    r.add_argument("card_id")
    r.add_argument("--by", default="manager")
    a = rs.add_parser("audit", help="check the audit chain and show the latest lines")
    a.add_argument("--lines", type=int, default=20)


def _say(*parts) -> str:
    return " ".join(suite.printable(x) for x in parts)


def run(a) -> int:
    cmd = a.relay_cmd
    if cmd == "init":
        made = init(a.path)
        p = Path(a.path).expanduser().absolute()
        print(f"relay folder ready: {suite.printable(p)} ({', '.join(map(suite.printable, made)) if made else 'inbox/ and outbox/ were already there'})\n"
              f"Point the harness at it with --relay {_q(p)}, or set agent_relay's path in suite.json "
              "(python3 -m mimh setup).")
        return 0
    if cmd == "scan":
        from .act import Act
        note = suite.unknown_person_note(a.person.strip())
        if note:
            print(f"warning: {suite.printable(note)}", file=sys.stderr)
        act = Act.load(a.act) if a.act else None
        brain = None
        try:
            if a.brain or suite.component_path("research_brain"):
                brain = research.brain_path(a.brain)
        except research.Transient:
            brain = None
        today = research._today(a)
        rep = scan(a.relay, a.person, act=act, brain=brain, today=today, days=a.days)
        for k in ("done", "failed", "blocked"):
            for cid, verdict in rep[k]:
                print(f"{k:<8} {_say(cid)}: {_say(verdict)}")
        for cid, wait, why in rep["retrying"]:
            print(f"retry    {_say(cid)}: on the next scan after {wait} ({_say(why)})")
        for cid, when in rep["waiting"]:
            print(f"waiting  {_say(cid)}: on the next scan after {when}")
        for ref, why in rep["skipped"]:
            print(f"skipped  {_say(ref)}: {_say(why)}")
        for ref, why in rep["errors"]:
            print(f"error    {_say(ref)}: {_say(why)}. Tried again on the next scan")
        print(f"{sum(len(rep[k]) for k in ('done', 'failed', 'blocked'))} answered, {len(rep['retrying'])} to retry, "
              f"{len(rep['waiting'])} waiting, {rep['already']} already handled"
              + (f", {len(rep['errors'])} not processed" if rep["errors"] else "")
              + ". Nothing was sent, and nothing runs until the next scan.")
        return 2 if rep["failed"] or rep["blocked"] or rep["errors"] else 0
    if cmd == "status":
        rows = status()
        if a.json:
            print(json.dumps(rows, indent=2))
            return 0
        if not rows:
            print("No relay cards seen yet.")
        for r in rows:
            nxt = f" · next scan after {_iso(r['next_try'])}" if r.get("next_try") else ""
            err = f" · {_say(r['last_error'])}" if r.get("last_error") and r["status"] not in ("done", "recorded") else ""
            print(f"{_say(r['status']):<8} {_say(r['id'])} ({_say(r['kind'])}) · attempts {_say(r['attempts'])}{nxt}{err}"
                  + (f" · {_say(r['verdict'])}" if r.get("verdict") else "")
                  + (f" · approval {_say(r['approval_status'])}" if r.get("approval_status") else ""))
        return 0
    if cmd == "retry":
        n = retry(a.card_id, by=a.by)
        print(f"{_say(a.card_id)}: back in line ({n}). The next relay scan tries it again; nothing runs before that.")
        return 0
    if cmd == "audit":
        v = suite.verify_audit()
        print(f"audit chain: {'intact' if v['ok'] else 'BROKEN at line ' + str(v['broken_at'])} ({v['lines']} lines)"
              + (f": {_say(v['reason'])}" if v.get("reason") else ""))
        for e in suite.read_audit(limit=max(1, min(a.lines, 500))):
            print(f"{_say(e['ts'])} {_say(e['actor']):<12} {_say(e['action']):<18} {_say(e['ref']):<28} "
                  f"{'ok ' if e['ok'] else 'NO '}{_say(e['sha256'])[:12]} {_say(e['detail'])}")
        return 0 if v["ok"] else 2
    raise ValueError(f"unknown relay command {cmd}")


# ---------------------------------------------------------------- control room and evals


def control_status(acts: Path | None = None) -> dict:
    """Counts for the control room, by card status. Never titles, people or paths."""
    try:
        relay_path(None, acts)
        folder = "set"
    except ValueError:
        folder = "not set"
    out = {"folder": folder, "cards": 0, **{k: 0 for k in STATUSES}}
    for e in suite.load_relay_state(acts).values():
        st = e.get("status") if e.get("status") in STATUSES else "unknown"
        out["cards"] += 1
        out[st] = out.get(st, 0) + 1
    return out


def eval_checks(acts: Path | None = None) -> list[dict]:
    """Offline checks on made-up cards in a temporary folder. The real relay folder is never read."""
    import tempfile
    out = []

    def check(name, ok, detail=""):
        out.append({"name": name, "ok": bool(ok), "detail": detail})

    def card(cid, kind, **extra):
        c = {"v": suite.CARD_VERSION, "id": cid, "kind": kind, "status": "queued", "title": f"Eval {cid}",
             "owner": "Dana", "from": "Dana", "to": "Sam", "access": ["Dana", "Sam"]}
        c.update(extra)
        return json.dumps(c).encode()

    with tempfile.TemporaryDirectory(prefix="mimh-eval-relay-") as tmp:
        fx = research.eval_fixture(Path(tmp))
        brain, relay, a = fx["brain"], fx["relay"], fx["acts"]
        research.pack(brain, "eval-pack", ["open.md"], to="Sam", by="Dana", relay=relay, copy=True, acts=a)
        (relay / INBOX / "eval-missing.json").write_bytes(
            card("eval-missing", "research_handoff", payload={"path": "packs/none/manifest.json", "sha256": "0" * 64}))
        (relay / INBOX / "eval-ask.json").write_bytes(card("eval-ask", "approval_request"))
        t0 = 1_800_000_000.0
        other = scan(relay, "Dana", acts=a, brain=brain, now=t0 - 1)           # the manager, not the addressee
        check("the manager's scan leaves cards addressed to someone else alone",
              not any(other[k] for k in ("done", "failed", "blocked", "retrying", "errors")) and not suite.load_relay_state(a))
        (relay / INBOX / "eval-broken.json").write_bytes(b"{not json")
        os.utime(relay / INBOX / "eval-broken.json", (t0 - 3600, t0 - 3600))   # not still syncing: it fails
        rep = scan(relay, "Sam", acts=a, brain=brain, now=t0)
        ids = lambda key: {x[0] for x in rep[key]}  # noqa: E731
        check("a good research pack is verified and answered", "eval-pack" in ids("done")
              and any(p.suffix == ".json" for p in (relay / OUTBOX).iterdir()))
        check("a pack that isn't there yet waits for a retry", "eval-missing" in ids("retrying"))
        check("an approval request with no act is held, not run", "eval-ask" in ids("blocked"))
        check("a broken card fails at once", len(rep["failed"]) >= 1, f"{len(rep['failed'])} failed")
        for i, wait in enumerate(BACKOFF):
            rep = scan(relay, "Sam", acts=a, brain=brain, now=t0 + sum(BACKOFF[:i + 1]) + 1)
        st = {e["id"]: e["status"] for e in suite.load_relay_state(a).values()}
        check("a pack still missing after every retry is blocked", st.get("eval-missing") == "blocked",
              st.get("eval-missing", "absent"))
        again = scan(relay, "Sam", acts=a, brain=brain, now=t0 + 99_999)
        check("a second scan does nothing twice", not again["done"], f"{again['already']} already done")
    return out
