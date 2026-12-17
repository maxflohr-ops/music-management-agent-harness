"""The Florra line: the florra group chat on its own iMessage number, through Sendblue.

Same flow as the Mac version in imessage.py. An artist texts a request that starts with
"florra", the manager says yes, then the link changes and the exact approved reply goes out.
The difference is the number. Here the harness has its own line at Sendblue (sendblue.com),
a real member of the group with the artist and the manager. Nothing runs through the
manager's Apple ID, the Messages database or Full Disk Access, and the Mac can be any computer.

How it listens: it asks Sendblue for new messages to the line (GET /api/v2/messages). No web
server, no webhook, no background job. Run `sendblue scan` once, or `sendblue watch`.

Who counts:
  - Requests: a listed member (sources.sendblue.allow) in a listed group, or in their listed
    one-to-one thread with the line, whose message starts with the trigger word.
  - Answers: only the manager's own numbers (sources.sendblue.approve_from), "yes CODE" or
    "no CODE", texted to the line one-to-one, or with approve_in_chat, in the request's own group.
  The line's own posts are outbound and never read back, so they can't approve anything.

Sendblue's keys stay out of act.json: SENDBLUE_API_KEY_ID and SENDBLUE_API_SECRET_KEY in the
environment, or on a Mac in the login Keychain (service "mimh-sendblue") via `mimh sendblue login`.

  mimh sendblue login                      save the two API keys in the Mac's Keychain
  mimh -a <act> sendblue groups --line +1…  group threads the line is in: ID, name, members. Never text
  mimh -a <act> sendblue setup --line +1… --group ID --allow +1… --approve-from +1… [--approve-in-chat] [--send]
  mimh -a <act> sendblue setup --line +1… --dm +1… --approve-from +1… [--send]
  mimh -a <act> sendblue scan | watch [--every 20] | status
  mimh -a <act> sendblue answer CODE yes|no
  mimh -a <act> sendblue send CODE         retry an approved reply whose send failed
  mimh -a <act> sendblue check CODE        an interrupted send: did it go out? Marks it sent or failed
"""
from __future__ import annotations

import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import quote, urlencode, urlsplit

from . import imessage as im
from .imessage import ANSWER, OutcomeUnknown, norm_handle
from .net import redirected, urlopen

API = "https://api.sendblue.co"
KEYCHAIN = "mimh-sendblue"
DEFAULTS = {"line": "", "groups": [], "dms": [], "allow": [], "approve_from": [], "approve_in_chat": False,
            "trigger": "florra", "send": False, "sign": "— Florra", "channel": "Florra line"}
GROUP_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+=/-]{2,200}$")
SECRET = re.compile(r"^[A-Za-z0-9._~+/=-]{8,400}$")
OVERLAP = timedelta(minutes=10)   # re-read this much before the last message, for late arrivals
SEEN_LIMIT = 3000
PAGE = 100
MAX_PAGES = 20
SETTLE = timedelta(minutes=3)     # how long an unconfirmed send waits before `check` calls it failed


# ---- the API ----------------------------------------------------------------------

class SendblueError(OSError):
    """Sendblue said no, or couldn't be reached before anything left. Safe to try again."""

    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


def _detail(raw) -> str:
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    msg = body.get("error_message") or body.get("message") or body.get("error") or ""
    return f": {str(msg)[:200]}" if msg else ""


def _never_left(exc) -> bool:
    """A failure that happens before the request leaves: no address, refused, or a bad certificate."""
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, (socket.gaierror, ConnectionRefusedError, ssl.SSLError))


class Client:
    """Just the calls the Florra line needs, on the standard library."""

    def __init__(self, key_id, secret, base=API, timeout=20):
        parts = urlsplit(base)
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError("SENDBLUE_API_BASE must be an https address")
        self.key_id, self.secret, self.base, self.timeout = key_id, secret, base.rstrip("/"), timeout

    def _call(self, method, path, *, query=None, body=None, idem="", send=False):
        url = self.base + path + ("?" + urlencode(query) if query else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urlrequest.Request(url, data=data, method=method)
        req.add_header("sb-api-key-id", self.key_id)
        req.add_header("sb-api-secret-key", self.secret)
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "mimh-sendblue/1")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if idem:
            req.add_header("Idempotency-Key", idem)
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urlerror.HTTPError as exc:
            detail = _detail(exc.read())
            if send and (exc.code >= 500 or redirected(exc)):
                raise OutcomeUnknown(f"Sendblue answered {exc.code}{detail}") from exc
            if redirected(exc):
                raise SendblueError(f"Sendblue answered with a redirect ({exc.code}). It wasn't followed, so the "
                                    "keys stayed here", exc.code) from exc
            if exc.code in (401, 403):
                raise SendblueError(f"Sendblue refused the keys ({exc.code}{detail}). Run `mimh sendblue login`",
                                    exc.code) from exc
            raise SendblueError(f"Sendblue refused it ({exc.code}{detail})", exc.code) from exc
        except (urlerror.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if send and not _never_left(exc):
                raise OutcomeUnknown(f"no answer from Sendblue ({reason})") from exc
            raise SendblueError(f"Can't reach Sendblue ({reason})") from exc
        try:
            out = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            if send:
                return {}   # a 2xx means it was accepted, even with a body we can't read
            raise SendblueError("Sendblue sent back something that isn't JSON")
        return out if isinstance(out, dict) else {"data": out}

    def list_messages(self, **query):
        return self._call("GET", "/api/v2/messages", query={k: v for k, v in query.items() if v not in (None, "")})

    def send_message(self, number, from_number, content, idem=""):
        return self._call("POST", "/api/send-message", idem=idem, send=True,
                          body={"number": number, "from_number": from_number, "content": content})

    def send_group_message(self, group_id, from_number, content, idem=""):
        return self._call("POST", "/api/send-group-message", idem=idem, send=True,
                          body={"group_id": group_id, "from_number": from_number, "content": content})

    def get_group(self, group_id):
        return self._call("GET", "/api/v2/groups/" + quote(group_id, safe=""))


def _keychain(account) -> str:
    if sys.platform != "darwin":
        return ""
    try:
        p = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-a", account, "-w"],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def credentials():
    key_id = os.environ.get("SENDBLUE_API_KEY_ID") or _keychain("api-key-id")
    secret = os.environ.get("SENDBLUE_API_SECRET_KEY") or _keychain("api-secret-key")
    if not key_id or not secret:
        raise PermissionError("No Sendblue keys. Run `mimh sendblue login` on the Mac, or set "
                              "SENDBLUE_API_KEY_ID and SENDBLUE_API_SECRET_KEY")
    return key_id, secret


def connect() -> Client:
    key_id, secret = credentials()
    return Client(key_id, secret, base=os.environ.get("SENDBLUE_API_BASE") or API)


CLIENT = connect   # tests replace this; nothing else should


def login() -> None:
    """Check two keys against Sendblue, then keep them in the login Keychain. Never in a file."""
    if sys.platform != "darwin":
        raise OSError("login keeps the keys in the Mac's Keychain. Elsewhere, set "
                      "SENDBLUE_API_KEY_ID and SENDBLUE_API_SECRET_KEY")
    import getpass
    key_id = input("Sendblue API key ID: ").strip()
    secret = getpass.getpass("Sendblue API secret (typing stays hidden): ").strip()
    if not SECRET.fullmatch(key_id) or not SECRET.fullmatch(secret):
        raise ValueError("Those don't look like Sendblue keys. Copy both from Sendblue → API keys")
    Client(key_id, secret, base=os.environ.get("SENDBLUE_API_BASE") or API).list_messages(limit=1)
    for account, value in (("api-key-id", key_id), ("api-secret-key", secret)):
        # Through security's own prompt on stdin, so the secret never shows in the process list.
        p = subprocess.run(["security", "-i"], text=True, capture_output=True, timeout=30,
                           input=f'add-generic-password -U -s {KEYCHAIN} -a {account} -w "{value}"\n')
        if p.returncode or _keychain(account) != value:
            raise OSError(p.stderr.strip() or "The Keychain didn't keep the key. Set SENDBLUE_API_KEY_ID and "
                          "SENDBLUE_API_SECRET_KEY in the environment instead")


# ---- time ---------------------------------------------------------------------------

STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)(?:\.(\d+))?(Z|[+-]\d{2}:?\d{2})?$")


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse(value):
    """Sendblue's ISO times (with Z, offsets, any fraction) as aware UTC. None when unreadable."""
    m = STAMP.match(str(value or "").strip())
    if not m:
        return None
    day, clock, frac, zone = m.groups()
    if len(clock) == 5:
        clock += ":00"
    text = f"{day}T{clock}" + (f".{(frac + '000000')[:6]}" if frac else "")
    zone = zone or "Z"
    if zone == "Z":
        zone = "+00:00"
    elif ":" not in zone:
        zone = zone[:3] + ":" + zone[3:]
    try:
        return datetime.fromisoformat(text + zone).astimezone(timezone.utc)
    except ValueError:
        return None


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{when.microsecond // 1000:03d}Z"


def _when(m):
    for k in ("date_created", "dateCreated", "created_at", "createdAt", "date_sent", "dateSent"):
        if m.get(k):
            return _parse(m[k])
    return None


# ---- settings -----------------------------------------------------------------------

def group_key(group_id: str) -> str:
    return f"sendblue;group;{group_id}"


def dm_key(number: str) -> str:
    return f"sendblue;dm;{number}"


def _split(chat: str):
    parts = str(chat).split(";", 2)
    if len(parts) != 3 or parts[0] != "sendblue" or parts[1] not in ("group", "dm") or not parts[2]:
        raise SendblueError(f"Not a Florra line chat: {chat!r}")
    return parts[1], parts[2]


def config(act, *, require=True) -> dict:
    raw = (act.sources or {}).get("sendblue") or {}
    if not isinstance(raw, dict):
        raise ValueError("sources.sendblue in act.json must be an object")
    cfg = {**DEFAULTS, **{k: v for k, v in raw.items() if k in DEFAULTS}}
    cfg["line"] = norm_handle(cfg["line"])
    groups = [g for g in cfg["groups"] or [] if isinstance(g, str)]
    bad = [g for g in groups if not GROUP_ID.fullmatch(g)]
    if bad:
        raise ValueError(f"Not a Sendblue group ID: {bad[0]!r}. Run `sendblue groups` to find it")
    dms = list(dict.fromkeys(norm_handle(x) for x in cfg["dms"] or [] if norm_handle(x)))
    cfg["groups"], cfg["dms"] = groups, dms
    cfg["members"] = im._members(cfg["allow"])
    cfg["approvers"] = {norm_handle(x) for x in cfg["approve_from"] or [] if norm_handle(x)}
    cfg["send"] = cfg["send"] is True
    cfg["approve_in_chat"] = cfg["approve_in_chat"] is True
    trigger = str(cfg["trigger"] or "").strip()
    if not re.fullmatch(r"[A-Za-z][\w-]{1,30}", trigger):
        raise ValueError("Choose a one-word trigger, like florra")
    cfg["trigger"] = trigger
    cfg["chats"] = [group_key(g) for g in groups] + [dm_key(n) for n in dms]
    # Your one-to-one thread with the line: where requests reach you, your yes lands and notes go.
    cfg["approve_chat"] = dm_key(sorted(cfg["approvers"])[0]) if cfg["approvers"] else ""
    cfg["key"], cfg["command"] = "sendblue", "sendblue"
    if require:
        if not cfg["line"]:
            raise ValueError(f"No Florra line for {act.act}. Run `mimh -a {act.slug} sendblue setup --line +1…` first")
        if not cfg["chats"]:
            raise ValueError("Choose the chat: --group ID from `sendblue groups`, or --dm and the artist's number")
        if not cfg["members"]:
            raise ValueError("List who can make requests (sources.sendblue.allow). An empty list is not allowed")
        if not cfg["approvers"]:
            raise ValueError("Add your own number with --approve-from. Only that number can say yes")
        if cfg["approvers"] & set(cfg["members"]):
            raise ValueError("Your number can't also be on the list of people who make requests")
        if cfg["line"] in cfg["approvers"] | set(cfg["members"]):
            raise ValueError("The Florra line can't make requests or approve them")
        if any(n not in cfg["members"] for n in dms):
            raise ValueError("A one-to-one thread must be with someone you allowed to make requests")
        if cfg["approve_in_chat"] and dms:
            raise ValueError("A one-to-one thread with the line has only the artist in it. Answer from your own "
                             "thread (leave out --approve-in-chat), or use a group")
    return cfg


def _wire(act, cfg, client, attempt=1):
    """Route the shared flow's sends through Sendblue, from the line.

    `attempt` goes into the Idempotency-Key after a failed send, or Sendblue would answer a retry
    with the first try's saved result and send nothing."""
    def send(chat, text, key=""):
        kind, value = _split(chat)
        idem = (f"mimh-{act.slug}-{key}"[:110] + (f"-{attempt}" if attempt > 1 else "")) if key else ""
        if kind == "group":
            res = client.send_group_message(value, cfg["line"], text, idem=idem)
        else:
            res = client.send_message(value, cfg["line"], text, idem=idem)
        status = str((res or {}).get("status") or "").upper()
        if status in ("ERROR", "DECLINED", "FAILED"):
            why = (res or {}).get("error_message") or (res or {}).get("error_reason") or status
            raise SendblueError(f"Sendblue didn't send it: {str(why)[:200]}")
        return res
    cfg["sender"] = send
    return cfg


# ---- reading the line ---------------------------------------------------------------

def _pages(client, limit_pages=MAX_PAGES, **query):
    offset = 0
    for _ in range(limit_pages):
        res = client.list_messages(limit=PAGE, offset=offset, **query)
        rows = [r for r in res.get("data") or [] if isinstance(r, dict)]
        yield from rows
        page = res.get("pagination") or {}
        if not rows or not page.get("hasMore"):
            return
        offset += len(rows)


def _outbound(m) -> bool:
    v = m.get("is_outbound")
    return v is True or str(v).lower() == "true"


def _sender(m) -> str:
    return norm_handle(m.get("from_number") or m.get("number") or "")


def group_threads(client, line: str, days=30) -> list[dict]:
    """Group threads the line has had messages in: ID, name, members and last activity. Never text."""
    line = norm_handle(line)
    since = _iso(_now_utc() - timedelta(days=days))
    seen = {}
    for m in _pages(client, 5, is_outbound="false", created_at_gte=since,
                    order_by="createdAt", order_direction="desc"):
        gid = str(m.get("group_id") or "").strip()
        if not gid or (line and norm_handle(m.get("sendblue_number") or line) != line):
            continue
        g = seen.setdefault(gid, {"id": gid, "name": "", "members": [], "last": ""})
        g["name"] = g["name"] or str(m.get("group_display_name") or "")
        for p in m.get("participants") or []:
            h = norm_handle(p.get("number") if isinstance(p, dict) else p)
            if h and h != line and h not in g["members"]:
                g["members"].append(h)
        when = _when(m)
        if when and _iso(when) > g["last"]:
            g["last"] = _iso(when)
    return sorted(seen.values(), key=lambda g: g["last"], reverse=True)


def _handles_in(value) -> set:
    """Every phone number or iMessage email in a group answer, whatever its shape."""
    found = set()
    if isinstance(value, dict):
        for v in value.values():
            found |= _handles_in(v)
    elif isinstance(value, list):
        for v in value:
            found |= _handles_in(v)
    elif isinstance(value, str):
        v = value.strip()
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", v) or re.fullmatch(r"(?:tel:)?\+?[\d\s().-]{10,20}", v):
            h = norm_handle(v.replace("tel:", ""))
            if h:
                found.add(h)
    return found


def _sent_copy(client, req):
    """The line's own message with this exact reply in this chat, sent since the send began."""
    kind, value = _split(req["chat"])
    q = {"group_id": value} if kind == "group" else {"number": value}
    began = None
    if req.get("sending"):
        try:
            began = datetime.strptime(req["sending"], "%Y-%m-%d %H:%M").astimezone(timezone.utc) - timedelta(minutes=2)
        except ValueError:
            began = None
    for m in _pages(client, 3, is_outbound="true", order_by="createdAt", order_direction="desc", **q):
        when = _when(m)
        if began and when and when < began:
            return None
        if _outbound(m) and str(m.get("content") or "").strip() == str(req.get("reply") or "").strip():
            return m
    return None


# ---- the pass -----------------------------------------------------------------------

def scan(act, client=None) -> dict:
    """One pass over new messages to the line, oldest first: requests, then the manager's answers."""
    act = im._fresh(act)
    cfg = config(act)
    client = client or CLIENT()
    _wire(act, cfg, client)
    out = {"requests": [], "answers": [], "ignored": 0, "problems": [], "started": False, "confirmed": []}
    with im._locked(act, "sendblue") as box:
        st = box.state
        if not st.get("start"):
            st["start"] = st["watermark"] = _iso(_now_utc())
            st["seen"] = []
            out["started"] = True
            return out
        start, mark = _parse(st["start"]), _parse(st["watermark"]) or _parse(st["start"])
        seen = set(st.setdefault("seen", []))
        rows = list(_pages(client, is_outbound="false", created_at_gte=_iso(mark - OVERLAP),
                           order_by="createdAt", order_direction="asc"))
        rows.sort(key=lambda m: _when(m) or start)
        for m in rows:
            handle = str(m.get("message_handle") or "").strip()
            if not handle or handle in seen:
                continue
            seen.add(handle)
            st["seen"].append(handle)
            when = _when(m)
            if when and when > (_parse(st["watermark"]) or start):
                st["watermark"] = _iso(when)
            _one(act, cfg, box, m, handle, when, start, out)
        st["seen"] = st["seen"][-SEEN_LIMIT:]
        # A send that was cut off: when Sendblue shows the exact reply went out, it's sent.
        for code, req in box.requests.items():
            if req.get("status") == "sending":
                try:
                    hit = _sent_copy(client, req)
                except OSError:
                    continue
                if hit and str(hit.get("status") or "").upper() not in ("ERROR", "DECLINED", "FAILED"):
                    req.update(status="sent", sent=im._now(), confirmed="sendblue")
                    out["confirmed"].append(req)
    return out


def _one(act, cfg, box, m, handle, when, start, out):
    text = str(m.get("content") or "").strip()
    line = norm_handle(m.get("sendblue_number") or "")
    who = _sender(m)
    if (not text or _outbound(m) or (line and line != cfg["line"]) or not who or who == cfg["line"]
            or when is None or when <= start):
        out["ignored"] += 1
        return
    gid = str(m.get("group_id") or "").strip()
    chat = group_key(gid) if gid else dm_key(who)
    if who in cfg["approvers"]:
        a = ANSWER.match(text)
        code = a.group(2).lower() if a else ""
        req = box.requests.get(code)
        in_own_thread = not gid and chat == dm_key(who)
        in_its_chat = cfg["approve_in_chat"] and req is not None and chat == req.get("chat")
        if not req or not (in_own_thread or in_its_chat):
            out["ignored"] += 1
            return
        try:
            out["answers"].append(im._answer(act, cfg, box, code, a.group(1), via="chat" if in_its_chat else "text"))
        except (ValueError, KeyError, OSError) as exc:
            out["problems"].append(f"{code}: {exc}")
            im._notify(cfg, f"Couldn't do {code}: {exc}")
        return
    if chat not in cfg["chats"] or who not in cfg["members"]:
        out["ignored"] += 1
        return
    hit = re.match(rf"^\s*{re.escape(cfg['trigger'])}\b[\s,:;.!-]*", text, re.I)
    if not hit or not text[hit.end():].strip():
        out["ignored"] += 1
        return
    out["requests"].append(im._request(act, cfg, box, {"rowid": handle, "chat": chat}, who, text[hit.end():].strip()))


# ---- commands -----------------------------------------------------------------------

def answer(act, code, verdict, client=None):
    act = im._fresh(act)
    cfg = _wire(act, config(act), client or CLIENT())
    with im._locked(act, "sendblue") as box:
        return im._answer(act, cfg, box, code.strip().lower(), verdict, via="mac")


def send(act, code, client=None):
    act = im._fresh(act)
    cfg, client = config(act), client or CLIENT()
    with im._locked(act, "sendblue") as box:
        if code not in box.requests:
            raise KeyError(f"no Florra line request {code!r}")
        req = box.requests[code]
        if req["status"] == "send_failed":
            req["attempt"] = req.get("attempt", 1) + 1   # a fresh Idempotency-Key for the retry
        _wire(act, cfg, client, attempt=req.get("attempt", 1))
        return im._deliver(act, cfg, box, code)


def check(act, code, client=None):
    """Settle an interrupted send from Sendblue's own record: sent, or failed and safe to retry."""
    act = im._fresh(act)
    client = client or CLIENT()
    with im._locked(act, "sendblue") as box:
        req = box.requests.get(code)
        if not req:
            raise KeyError(f"no Florra line request {code!r}")
        if req["status"] != "sending":
            return req
        hit = _sent_copy(client, req)
        if hit and str(hit.get("status") or "").upper() not in ("ERROR", "DECLINED", "FAILED"):
            req.update(status="sent", sent=im._now(), confirmed="sendblue")
            return req
        try:
            began = datetime.strptime(req.get("sending", ""), "%Y-%m-%d %H:%M").astimezone(timezone.utc)
        except ValueError:
            began = None
        if hit or (began and _now_utc() - began >= SETTLE):
            req.update(status="send_failed", error="Sendblue has no record of it going out. Safe to send again")
            return req
        req["note"] = "Too soon to tell. Check again in a few minutes"
        return req


def status(act) -> list[dict]:
    with im._locked(act, "sendblue") as box:
        return sorted(box.requests.values(), key=lambda r: r.get("created", ""), reverse=True)


def setup(act, *, line, group="", dm="", allow=(), approve_from=(), approve_in_chat=False,
          trigger="florra", send=False, client=None):
    """Save the line's settings in act.json and start listening from now, never from history."""
    from .exports import write_private
    line = norm_handle(line)
    if not line:
        raise ValueError("Give the Florra line's number: --line +1…")
    members = [norm_handle(x) for x in allow if norm_handle(x)]
    dm = norm_handle(dm) if dm else ""
    if dm and not members:
        members = [dm]
    if not group and not dm:
        raise ValueError("Choose the chat: --group ID from `sendblue groups`, or --dm and the artist's number")
    if group and not GROUP_ID.fullmatch(group):
        raise ValueError("That isn't a Sendblue group ID. Run `sendblue groups` to find it")
    if not members:
        raise ValueError("Add at least one person who can make requests with --allow")
    approvers = sorted({norm_handle(x) for x in approve_from if norm_handle(x)})
    if not approvers:
        raise ValueError("Add your own number with --approve-from. Only that number can say yes")
    client = client or CLIENT()
    if group:
        try:
            info = client.get_group(group)
        except SendblueError as exc:
            if exc.status in (400, 404):
                raise ValueError("Sendblue doesn't know that group. Add the line to the group from your iPhone, "
                                 "send one message there, then run `sendblue groups`") from exc
            raise
        found = _handles_in(info)
        missing = [m for m in members if found and m not in found]
        if missing:
            raise ValueError(f"{missing[0]} isn't in that group. Pick the group with them in it")
    path = act.root / "act.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    sources = data.setdefault("sources", {})
    old = sources.get("sendblue") or {}
    names = im._members(old.get("allow"))
    allow_out = [{"id": m, "name": names[m]} if names.get(m) else m for m in dict.fromkeys(members)]
    sources["sendblue"] = {**old, "line": line, "groups": [group] if group else [], "dms": [dm] if dm else [],
                           "allow": allow_out, "approve_from": approvers, "approve_in_chat": bool(approve_in_chat),
                           "trigger": trigger, "send": bool(send), "sign": old.get("sign", DEFAULTS["sign"]),
                           "channel": old.get("channel", DEFAULTS["channel"])}
    channel = sources["sendblue"]["channel"]
    if data.get("channels") and channel not in data["channels"]:
        data["channels"].append(channel)
    act.sources, act.channels = data["sources"], data.get("channels", [])
    config(act)   # refuse unsafe settings before anything is written
    write_private(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    # Start from now. Whatever the line already holds counts as seen, even if Sendblue's clock runs
    # a little ahead of this computer's, so history is never read as a new request or answer.
    now = _now_utc()
    held = [str(m.get("message_handle") or "") for m in
            _pages(client, 5, is_outbound="false", created_at_gte=_iso(now - OVERLAP),
                   order_by="createdAt", order_direction="desc")]
    with im._locked(act, "sendblue") as box:
        box.state["start"] = box.state["watermark"] = _iso(now)
        box.state["seen"] = [h for h in held if h][-SEEN_LIMIT:]
    return sources["sendblue"]


# ---- the command line ---------------------------------------------------------------

ACTIONS = ["login", "groups", "setup", "scan", "watch", "status", "answer", "send", "check"]


def register(sub):
    p = sub.add_parser("sendblue", help="the florra group chat on its own iMessage line, through Sendblue")
    p.add_argument("action", choices=ACTIONS)
    p.add_argument("code", nargs="?", default="")
    p.add_argument("verdict", nargs="?", default="")
    p.add_argument("--line", default="", help="the Florra line's own number at Sendblue")
    p.add_argument("--group", default="", help="the group ID, from `sendblue groups`")
    p.add_argument("--dm", default="", help="or the artist's number, for their one-to-one thread with the line")
    p.add_argument("--allow", action="append", default=[], help="a member who can make requests (repeat)")
    p.add_argument("--approve-from", action="append", default=[], help="your own number; only it can say yes")
    p.add_argument("--approve-in-chat", action="store_true", help="post each request in the group and take your yes there")
    p.add_argument("--trigger", default="florra")
    p.add_argument("--send", action="store_true", help="send approved replies and your notes from the line")
    p.add_argument("--every", type=int, default=20, help="seconds between passes for watch")
    p.add_argument("--days", type=int, default=30, help="how far back `groups` looks")


def _print_pass(res):
    im._print_pass(res)
    for r in res.get("confirmed", []):
        print(f"{r['code']:<9} sent (confirmed with Sendblue)")


def run(act, args):
    if args.action == "login":
        login()
        print("Saved. The Florra line's keys are in this Mac's Keychain, not in any file.")
        return 0
    if args.action == "groups":
        line = args.line or config(act, require=False)["line"]
        if not line:
            raise ValueError("Use: sendblue groups --line +1… (the Florra line's number)")
        rows = group_threads(CLIENT(), line, days=args.days)
        if not rows:
            print("No group threads yet. Add the line to the group from your iPhone and send one message there.")
        for g in rows:
            print(f"{g['id']}\n  {g['name'] or '(no name)'} · {', '.join(g['members']) or '-'} · last {g['last'] or '-'}")
        return 0
    if args.action == "setup":
        s = setup(act, line=args.line, group=args.group, dm=args.dm, allow=args.allow,
                  approve_from=args.approve_from, approve_in_chat=args.approve_in_chat,
                  trigger=args.trigger, send=args.send)
        where = s["groups"][0] if s["groups"] else f"their thread with the line ({s['dms'][0]})"
        print(f"{act.act}: the Florra line {s['line']} listens to {where} for “{s['trigger']} …” from "
              f"{', '.join(x if isinstance(x, str) else x.get('id', '') for x in s['allow'])}. "
              + ("Replies send after your yes" + (", given right in the group." if s["approve_in_chat"] else ".")
                 if s["send"] else "Sending is off: approved replies become handoff files."))
        cfg = _wire(act, config(act), CLIENT())
        im._notify(cfg, f"Florra line is on for {act.act}. Their texts that start with “{s['trigger']}” "
                        "come through here. Reply yes or no with the code.")
        return 0
    if args.action == "scan":
        _print_pass(scan(act))
        return 0
    if args.action == "watch":
        every = max(10, args.every)
        print(f"Watching the Florra line for {act.act} every {every}s. Ctrl-C stops.")
        try:
            while True:
                try:
                    _print_pass(scan(act))
                except OSError as exc:   # Sendblue busy or the network down: try again next pass
                    print(f"problem: {exc}", file=sys.stderr)
                time.sleep(every)
        except KeyboardInterrupt:
            return 0
    if args.action == "status":
        rows = status(act)
        if not rows:
            print("No Florra line requests yet.")
        for r in rows:
            change = f" · {r['link']['label']} → {r['link']['url']}" if r.get("link") else ""
            print(f"{r['code']:<9} {r['status']:<11} {r['created']}  {r['name']}: {im._clip(r['request'], 70)}{change}")
        return 0
    if args.action in ("answer", "send", "check"):
        if not args.code or (args.action == "answer" and not args.verdict):
            raise ValueError("Use: sendblue answer CODE yes|no" if args.action == "answer" else f"Use: sendblue {args.action} CODE")
        code = args.code.strip().lower()
        r = (answer(act, code, args.verdict) if args.action == "answer"
             else send(act, code) if args.action == "send" else check(act, code))
        print(f"{r['code']}: {r['status']}" + (f" ({r['error']})" if r.get("error") else "")
              + (f" · {r['note']}" if r.get("note") and r["status"] == "sending" else ""))
        return 0 if r["status"] in ("sent", "declined", "handoff") else 1
    return 2
