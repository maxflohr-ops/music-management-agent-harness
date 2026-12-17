"""The Android line: the florra chat by plain text, through an Android phone that holds Florra's SIM.

Same flow as the Mac version in imessage.py and the Sendblue line. An artist texts a request that
starts with "florra", the manager says yes, then the link changes and the exact approved reply goes
out, here as an ordinary SMS from the SIM's own number. The phone runs the free, open-source
SMS Gateway for Android app (sms-gate.app) with its Local Server on, on the home Wi-Fi.

One-to-one only. A text to several numbers goes out as separate texts, never as a group thread,
so groups are refused. Each artist texts Florra's number directly, and the manager texts it too.

How it listens: it asks the phone for new texts (GET /inbox, Local Server mode only). No webhook,
no web server on the Mac, no certificate, no background job. Run `android scan` once, or
`android watch` while its window is open. The free cloud relay isn't used: it can't list texts, and
its webhooks would need an address reachable from the internet.

Who counts:
  - Requests: a listed artist (sources.android.dms), texting the line one-to-one, whose message
    starts with the trigger word.
  - Answers: only the manager's own numbers (sources.android.approve_from), "yes CODE" or
    "no CODE", texted to the line. The phone's inbox holds only texts it received, so Florra's own
    sends are never read back.

Sends: each reply carries an ID made from the act and the request. The phone refuses a second
message with the same ID (409), so a retry never doubles a reply. When the outcome is unclear, the
request stays in "sending" until the phone's own record (GET /messages/{id}) settles it.

The phone's address, username and password stay out of act.json: SMSGATE_URL, SMSGATE_USERNAME and
SMSGATE_PASSWORD in the environment, or on a Mac in the login Keychain (service "mimh-android") via
`mimh android login`. Plain http is allowed only to a private address on your own network.

  mimh android login [--url http://192.168.1.50:8080]   save the phone's address and login in the Keychain
  mimh android check                                     is the phone reachable, and does the login work?
  mimh -a <act> android setup --line +1… --dm +1… --approve-from +1… [--send] [--sim 1]
  mimh -a <act> android scan | watch [--every 20] | status
  mimh -a <act> android answer CODE yes|no
  mimh -a <act> android send CODE         retry an approved reply that the phone couldn't send
  mimh -a <act> android check CODE        an interrupted send: did it go out? Marks it sent or failed
"""
from __future__ import annotations

import base64
import errno
import hashlib
import ipaddress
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
from .sendblue import _iso, _parse

KEYCHAIN = "mimh-android"
DEFAULTS = {"line": "", "dms": [], "allow": [], "approve_from": [], "trigger": "florra", "send": False,
            "sign": "— Florra", "channel": "Florra text line", "sim": None}
LOGIN = re.compile(r"^[^\s\"'\\]{3,200}$")
OVERLAP = timedelta(hours=2)      # re-read this much before the newest text, for texts the network held back
SETTLE = timedelta(minutes=2)     # how long a send the phone has no record of waits before it counts as failed
SEEN_LIMIT = 3000
PAGE = 100
MAX_PAGES = 20
TRIES = 5                         # new IDs for one reply after the phone reports a failure
WAIT = 15                         # seconds a send waits for the phone to report it sent
POLL = 2
DONE = {"SENT", "DELIVERED"}
FAILED = {"FAILED", "CANCELLED"}
NO_GROUPS = ("The Android line handles one-to-one texts only. A text to several numbers goes out as separate "
             "texts, not a group thread, so groups aren't offered. Use --dm with the artist's number")
NO_IN_CHAT = ("The artist's thread with Florra has only the artist in it. Your yes comes from your own number, "
              "texted to Florra. Leave out --approve-in-chat")


# ---- the phone's API ------------------------------------------------------------------

class GatewayError(OSError):
    """The phone said no, or couldn't be reached before anything left. Safe to try again."""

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
    msg = body.get("message") or body.get("error") or ""
    return f": {str(msg)[:200]}" if msg else ""


def _never_left(exc) -> bool:
    """A failure before the request leaves: no address, refused, no route on the Wi-Fi, or a bad certificate."""
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, (socket.gaierror, ConnectionRefusedError, ssl.SSLError)):
        return True
    return isinstance(reason, OSError) and reason.errno in (errno.EHOSTUNREACH, errno.ENETUNREACH,
                                                             getattr(errno, "EHOSTDOWN", -1))


def check_url(url: str) -> str:
    """The phone's address, cleaned. Plain http only to a private address on your own network."""
    url = str(url or "").strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("The phone's address looks like http://192.168.1.50:8080. Copy it from the app's "
                         "Local Server card")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("Give the phone's address on its own, without a login or anything after it")
    if parts.scheme == "http":
        try:
            ip = ipaddress.ip_address(parts.hostname)
        except ValueError:
            ip = None
        if ip is None or not (ip.is_private or ip.is_loopback or ip.is_link_local):
            raise ValueError("Plain http only goes to a private address on your own Wi-Fi, like 192.168.1.50. "
                             "The login would travel unencrypted anywhere else")
    return url


class Client:
    """Just the calls the Android line needs, on the standard library."""

    def __init__(self, url, username, password, timeout=15):
        self.base = check_url(url)
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self.auth, self.timeout = f"Basic {token}", timeout

    def _call(self, method, path, *, query=None, body=None, send=False):
        url = self.base + path + ("?" + urlencode(query) if query else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urlrequest.Request(url, data=data, method=method)
        req.add_header("Authorization", self.auth)
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "mimh-android/1")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urlerror.HTTPError as exc:
            detail = _detail(exc.read())
            if send and (exc.code >= 500 or redirected(exc)):
                raise OutcomeUnknown(f"the phone answered {exc.code}{detail}") from exc
            if redirected(exc):
                raise GatewayError(f"{self.base} answered with a redirect ({exc.code}). It wasn't followed, so the "
                                   "login stayed here. Check the phone's address", exc.code) from exc
            if exc.code in (401, 403):
                raise GatewayError(f"The phone refused the username and password ({exc.code}). "
                                   "Run `mimh android login`", exc.code) from exc
            if exc.code == 501:
                raise GatewayError("That server can't list received texts. Turn on Local Server in the app "
                                   "and use the phone's own address", 501) from exc
            raise GatewayError(f"The phone refused it ({exc.code}{detail})", exc.code) from exc
        except (urlerror.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if send and not _never_left(exc):
                raise OutcomeUnknown(f"no answer from the phone ({reason})") from exc
            raise GatewayError(f"Can't reach the phone at {self.base} ({reason}). Check that the app's Local "
                               "Server is on and the phone is on this Wi-Fi") from exc
        try:
            return json.loads(raw.decode("utf-8") or "null")
        except ValueError:
            if send:
                return {}   # a 2xx means the phone took it, even with a body we can't read
            raise GatewayError("The phone sent back something that isn't JSON")

    def inbox(self, **query):
        try:
            rows = self._call("GET", "/inbox", query={k: v for k, v in query.items() if v not in (None, "")})
        except GatewayError as exc:
            if exc.status == 404:
                raise GatewayError("This version of the app can't list received texts. Install the newest one "
                                   "from its releases page", 404) from exc
            raise
        if not isinstance(rows, list):
            raise GatewayError("The phone's inbox answer isn't a list. Update the app")
        return [r for r in rows if isinstance(r, dict)]

    def send(self, number, text, msg_id="", sim=None):
        body = {"textMessage": {"text": text}, "phoneNumbers": [number], "withDeliveryReport": True}
        if msg_id:
            body["id"] = msg_id
        if sim:
            body["simNumber"] = int(sim)
        out = self._call("POST", "/messages", body=body, send=True)
        return out if isinstance(out, dict) else {}

    def get_message(self, msg_id):
        out = self._call("GET", "/messages/" + quote(msg_id, safe=""))
        return out if isinstance(out, dict) else {}

    def health(self):
        out = self._call("GET", "/health")
        return out if isinstance(out, dict) else {}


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
    url = os.environ.get("SMSGATE_URL") or _keychain("url")
    username = os.environ.get("SMSGATE_USERNAME") or _keychain("username")
    password = os.environ.get("SMSGATE_PASSWORD") or _keychain("password")
    if not url or not username or not password:
        raise PermissionError("No phone login. Run `mimh android login` on the Mac, or set SMSGATE_URL, "
                              "SMSGATE_USERNAME and SMSGATE_PASSWORD")
    return url, username, password


def connect() -> Client:
    return Client(*credentials())


CLIENT = connect   # tests replace this; nothing else should


def login(url="") -> str:
    """Check the phone's address and login, then keep them in the login Keychain. Never in a file."""
    if sys.platform != "darwin":
        raise OSError("login keeps the phone's login in the Mac's Keychain. Elsewhere, set SMSGATE_URL, "
                      "SMSGATE_USERNAME and SMSGATE_PASSWORD")
    import getpass
    url = url or input("The phone's address, from the app's Local Server card (like http://192.168.1.50:8080): ")
    url = check_url(url)
    username = input("Username from the app [sms]: ").strip() or "sms"
    password = getpass.getpass("Password from the app (typing stays hidden): ").strip()
    if not LOGIN.fullmatch(username) or not LOGIN.fullmatch(password):
        raise ValueError("Those don't look like the app's username and password. Copy both from its Local Server card")
    Client(url, username, password).inbox(limit=1)
    for account, value in (("url", url), ("username", username), ("password", password)):
        # Through security's own prompt on stdin, so the password never shows in the process list.
        p = subprocess.run(["security", "-i"], text=True, capture_output=True, timeout=30,
                           input=f'add-generic-password -U -s {KEYCHAIN} -a {account} -w "{value}"\n')
        if p.returncode or _keychain(account) != value:
            raise OSError(p.stderr.strip() or "The Keychain didn't keep the login. Set SMSGATE_URL, "
                          "SMSGATE_USERNAME and SMSGATE_PASSWORD in the environment instead")
    return url


def phone_check(client) -> dict:
    """Is the phone there, and does the login work? Asks for one text at most and shows none."""
    try:
        health = client.health()
    except GatewayError as exc:
        if exc.status != 500:   # the app answers 500 when its own health check fails
            raise
        health = {"status": "fail"}
    client.inbox(limit=1)
    return {"status": str(health.get("status") or "unknown"), "version": str(health.get("version") or "")}


# ---- settings -----------------------------------------------------------------------

def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def dm_key(number: str) -> str:
    return f"android;dm;{number}"


def _split(chat: str) -> str:
    parts = str(chat).split(";", 2)
    if len(parts) != 3 or parts[0] != "android" or parts[1] != "dm" or not parts[2]:
        raise GatewayError(f"Not an Android line thread: {chat!r}")
    return parts[2]


def gateway_id(slug: str, key: str, attempt: int = 1) -> str:
    """The phone's message ID for one card or reply: the same every time, so a repeat is refused."""
    digest = hashlib.sha256(f"{slug}\n{key}".encode()).hexdigest()[:24]
    return f"mimh-{digest}" + (f"-{attempt}" if attempt > 1 else "")


def config(act, *, require=True) -> dict:
    raw = (act.sources or {}).get("android") or {}
    if not isinstance(raw, dict):
        raise ValueError("sources.android in act.json must be an object")
    if raw.get("groups"):
        raise ValueError(NO_GROUPS)
    if raw.get("approve_in_chat"):
        raise ValueError(NO_IN_CHAT)
    cfg = {**DEFAULTS, **{k: v for k, v in raw.items() if k in DEFAULTS}}
    cfg["line"] = norm_handle(cfg["line"])
    cfg["dms"] = list(dict.fromkeys(norm_handle(x) for x in cfg["dms"] or [] if norm_handle(x)))
    cfg["members"] = im._members(cfg["allow"])
    cfg["approvers"] = {norm_handle(x) for x in cfg["approve_from"] or [] if norm_handle(x)}
    cfg["send"] = cfg["send"] is True
    cfg["approve_in_chat"] = False
    trigger = str(cfg["trigger"] or "").strip()
    if not re.fullmatch(r"[A-Za-z][\w-]{1,30}", trigger):
        raise ValueError("Choose a one-word trigger, like florra")
    cfg["trigger"] = trigger
    if cfg["sim"] not in (None, 1, 2, 3):
        raise ValueError("sim is the phone's SIM slot: 1, 2 or 3")
    cfg["chats"] = [dm_key(n) for n in cfg["dms"]]
    # Your one-to-one thread with Florra: where requests reach you, your yes lands and notes go.
    cfg["approve_chat"] = dm_key(sorted(cfg["approvers"])[0]) if cfg["approvers"] else ""
    cfg["key"] = cfg["command"] = cfg["state"] = "android"
    if require:
        if not cfg["line"]:
            raise ValueError(f"No Android line for {act.act}. Run `mimh -a {act.slug} android setup --line +1…` first")
        if not cfg["chats"]:
            raise ValueError("Add the artist's number with --dm")
        if not cfg["members"]:
            raise ValueError("List who can make requests (sources.android.allow). An empty list is not allowed")
        if not cfg["approvers"]:
            raise ValueError("Add your own number with --approve-from. Only that number can say yes")
        if cfg["approvers"] & set(cfg["members"]):
            raise ValueError("Your number can't also be on the list of people who make requests")
        if cfg["line"] in cfg["approvers"] | set(cfg["members"]):
            raise ValueError("Florra's own number can't make requests or approve them")
        if any(n not in cfg["members"] for n in cfg["dms"]):
            raise ValueError("A one-to-one thread must be with someone you allowed to make requests")
    return cfg


def _state(res) -> str:
    return str((res or {}).get("state") or "").upper()


def _why(res) -> str:
    for r in (res or {}).get("recipients") or []:
        if isinstance(r, dict) and r.get("error"):
            return str(r["error"])[:200]
    return _state(res).lower() or "no reason given"


def _wait(client, msg_id, res):
    """Give the phone a moment to report the text sent. Still queued after that: outcome unknown."""
    deadline = time.monotonic() + WAIT
    while _state(res) not in DONE | FAILED and time.monotonic() < deadline:
        time.sleep(POLL)
        try:
            res = client.get_message(msg_id)
        except GatewayError:
            break
    if _state(res) in DONE:
        return res
    if _state(res) in FAILED:
        raise GatewayError(f"The phone couldn't send it ({_why(res)})")
    raise OutcomeUnknown("the phone has it queued and hasn't reported it sent yet")


def _wire(act, cfg, client):
    """Route the shared flow's sends through the phone, from Florra's SIM."""
    def send(chat, text, key=""):
        number = _split(chat)
        if not key:   # a note to you: no ID, nothing to settle later
            res = client.send(number, text, sim=cfg["sim"])
            if _state(res) in FAILED:
                raise GatewayError(f"The phone couldn't send it ({_why(res)})")
            return res
        for attempt in range(1, TRIES + 1):
            msg_id = gateway_id(act.slug, key, attempt)
            try:
                res = client.send(number, text, msg_id=msg_id, sim=cfg["sim"])
            except GatewayError as exc:
                if exc.status != 409:
                    raise
                # The phone already has this ID from an earlier try. Never send it again: go by its record,
                # and only a reported failure moves on to a new ID.
                res = client.get_message(msg_id)
                if _state(res) in FAILED:
                    continue
            return _wait(client, msg_id, res)
        raise GatewayError(f"The phone failed this text {TRIES} times. Check its signal and the SIM's plan")
    cfg["sender"] = send
    return cfg


# ---- reading the phone ----------------------------------------------------------------

def _when(m):
    return _parse(m.get("createdAt") or m.get("created_at") or "")


def _inbox(client, since):
    """Every text received since `since`, newest first, a page at a time. Repeats are dropped by ID later."""
    for page in range(MAX_PAGES):
        rows = client.inbox(type="SMS", limit=PAGE, offset=page * PAGE, **{"from": _iso(since)})
        yield from rows
        if len(rows) < PAGE:
            return


def _begin(box, rows, now):
    """Start from now: whatever the phone already holds counts as read, so history is never a request."""
    newest = max([w for w in (_when(m) for m in rows) if w] + [now])
    box.state["start"] = box.state["watermark"] = _iso(newest)
    box.state["seen"] = [str(m.get("id")) for m in rows if m.get("id")][-SEEN_LIMIT:]


def _settle(client, act, req):
    """The phone's own record of this reply: sent, failed, still queued, or missing (it never got there)."""
    latest = None
    for attempt in range(1, TRIES + 1):
        msg_id = gateway_id(act.slug, f"{req['code']}-reply", attempt)
        try:
            res = client.get_message(msg_id)
        except GatewayError as exc:
            if exc.status == 404:
                break
            raise
        latest = (msg_id, res)
    if latest is None:
        return "missing", "", {}
    state = _state(latest[1])
    return ("sent" if state in DONE else "failed" if state in FAILED else "queued"), latest[0], latest[1]


def _began(req):
    try:
        return datetime.strptime(req.get("sending", ""), "%Y-%m-%d %H:%M").astimezone(timezone.utc)
    except ValueError:
        return None


def _resolve(act, cfg, client, req, out=None):
    """Settle one interrupted send from the phone's record. Never sends anything itself."""
    outcome, msg_id, res = _settle(client, act, req)
    code = req["code"]
    if outcome == "sent":
        req.update(status="sent", sent=im._now(), confirmed="phone", gateway_id=msg_id)
        req.pop("note", None)
        if out is not None:
            out["confirmed"].append(req)
        im._notify(cfg, f"Done: {code} sent" + (" and the link is updated." if req.get("link") else "."))
        return req
    began = _began(req)
    lost = outcome == "missing" and began is not None and _now_utc() - began >= SETTLE
    if outcome == "failed" or lost:
        why = (f"The phone couldn't send it ({_why(res)})" if outcome == "failed"
               else "The phone has no record of it")
        req.update(status="send_failed", error=f"{why}. Safe to send again")
        req.pop("note", None)
        if out is not None:
            out["failed"].append(req)
        im._notify(cfg, f"{why}: {code}. Run `mimh -a {act.slug} android send {code}` to try again.")
        return req
    req["note"] = ("The phone has it queued. Check again in a minute" if outcome == "queued"
                   else "Too soon to tell. Check again in a couple of minutes")
    return req


# ---- the pass -----------------------------------------------------------------------

def scan(act, client=None) -> dict:
    """One pass over new texts to Florra's number, oldest first: requests, then the manager's answers."""
    act = im._fresh(act)
    cfg = config(act)
    client = client or CLIENT()
    _wire(act, cfg, client)
    out = {"requests": [], "answers": [], "ignored": 0, "problems": [], "started": False,
           "confirmed": [], "failed": []}
    with im._locked(act, "android") as box:
        st = box.state
        if not st.get("start"):
            now = _now_utc()
            _begin(box, list(_inbox(client, now - OVERLAP)), now)
            out["started"] = True
            return out
        mark = _parse(st["watermark"]) or _parse(st["start"])
        seen = set(st.setdefault("seen", []))
        fresh = {}
        for m in _inbox(client, mark - OVERLAP):
            rid = str(m.get("id") or "")
            if rid and rid not in seen:
                fresh[rid] = m
        for rid, m in sorted(fresh.items(), key=lambda kv: (_when(kv[1]) or mark, kv[0])):
            seen.add(rid)
            st["seen"].append(rid)
            when = _when(m)
            if when and when > (_parse(st["watermark"]) or mark):
                st["watermark"] = _iso(when)
            _one(act, cfg, box, m, rid, when, out)
        st["seen"] = st["seen"][-SEEN_LIMIT:]
        for req in list(box.requests.values()):
            if req.get("status") == "sending":
                try:
                    _resolve(act, cfg, client, req, out)
                except OSError:
                    continue
    return out


def _one(act, cfg, box, m, rid, when, out):
    text = str(m.get("contentPreview") or "").strip()
    who = norm_handle(m.get("sender") or "")
    sim = m.get("simNumber")
    if (not text or str(m.get("type") or "SMS").upper() != "SMS" or when is None or not who
            or who == cfg["line"] or (cfg["sim"] and sim not in (None, cfg["sim"]))):
        out["ignored"] += 1
        return
    if who in cfg["approvers"]:
        a = ANSWER.match(text)
        code = a.group(2).lower() if a else ""
        if code not in box.requests:
            out["ignored"] += 1
            return
        try:
            out["answers"].append(im._answer(act, cfg, box, code, a.group(1), via="text"))
        except (ValueError, KeyError, OSError) as exc:
            out["problems"].append(f"{code}: {exc}")
            im._notify(cfg, f"Couldn't do {code}: {exc}")
        return
    chat = dm_key(who)
    if chat not in cfg["chats"] or who not in cfg["members"]:
        out["ignored"] += 1
        return
    hit = re.match(rf"^\s*{re.escape(cfg['trigger'])}\b[\s,:;.!-]*", text, re.I)
    if not hit or not text[hit.end():].strip():
        out["ignored"] += 1
        return
    out["requests"].append(im._request(act, cfg, box, {"rowid": rid, "chat": chat}, who, text[hit.end():].strip()))


# ---- commands -----------------------------------------------------------------------

def answer(act, code, verdict, client=None):
    act = im._fresh(act)
    cfg = _wire(act, config(act), client or CLIENT())
    with im._locked(act, "android") as box:
        return im._answer(act, cfg, box, code.strip().lower(), verdict, via="mac")


def send(act, code, client=None):
    act = im._fresh(act)
    cfg = _wire(act, config(act), client or CLIENT())
    with im._locked(act, "android") as box:
        if code not in box.requests:
            raise KeyError(f"no Android line request {code!r}")
        return im._deliver(act, cfg, box, code)


def check(act, code, client=None):
    """Settle an interrupted send from the phone's own record: sent, or failed and safe to retry."""
    act = im._fresh(act)
    client = client or CLIENT()
    cfg = _wire(act, config(act), client)
    with im._locked(act, "android") as box:
        req = box.requests.get(code)
        if not req:
            raise KeyError(f"no Android line request {code!r}")
        if req["status"] != "sending":
            return req
        return _resolve(act, cfg, client, req)


def status(act) -> list[dict]:
    with im._locked(act, "android") as box:
        return sorted(box.requests.values(), key=lambda r: r.get("created", ""), reverse=True)


def setup(act, *, line, dm=(), approve_from=(), trigger="florra", send=False, sim=None, group="",
          approve_in_chat=False, client=None):
    """Save the line's settings in act.json and start listening from now, never from history."""
    from .exports import write_private
    if group:
        raise ValueError(NO_GROUPS)
    if approve_in_chat:
        raise ValueError(NO_IN_CHAT)
    line = norm_handle(line)
    if not line:
        raise ValueError("Give Florra's number, the SIM in the Android phone: --line +1…")
    dms = list(dict.fromkeys(norm_handle(x) for x in ([dm] if isinstance(dm, str) else dm) if norm_handle(x)))
    if not dms:
        raise ValueError("Add the artist's number with --dm")
    approvers = sorted({norm_handle(x) for x in approve_from if norm_handle(x)})
    if not approvers:
        raise ValueError("Add your own number with --approve-from. Only that number can say yes")
    path = act.root / "act.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    sources = data.setdefault("sources", {})
    old = {k: v for k, v in (sources.get("android") or {}).items() if k not in ("groups", "approve_in_chat")}
    names = im._members(old.get("allow"))
    allow_out = [{"id": m, "name": names[m]} if names.get(m) else m for m in dms]
    sources["android"] = {**old, "line": line, "dms": dms, "allow": allow_out, "approve_from": approvers,
                          "trigger": trigger, "send": bool(send), "sign": old.get("sign", DEFAULTS["sign"]),
                          "channel": old.get("channel", DEFAULTS["channel"]), "sim": sim}
    channel = sources["android"]["channel"]
    if data.get("channels") and channel not in data["channels"]:
        data["channels"].append(channel)
    act.sources, act.channels = data["sources"], data.get("channels", [])
    config(act)   # refuse unsafe settings before anything is written
    client = client or CLIENT()
    now = _now_utc()
    held = list(_inbox(client, now - OVERLAP))   # also proves the phone answers before anything is saved
    write_private(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    with im._locked(act, "android") as box:
        _begin(box, held, now)
    return sources["android"]


# ---- the command line ---------------------------------------------------------------

ACTIONS = ["login", "setup", "scan", "watch", "status", "answer", "send", "check"]


def register(sub):
    p = sub.add_parser("android", help="the florra chat by plain text, through an Android phone with Florra's SIM")
    p.add_argument("action", choices=ACTIONS)
    p.add_argument("code", nargs="?", default="")
    p.add_argument("verdict", nargs="?", default="")
    p.add_argument("--url", default="", help="for login: the phone's address from the app, like http://192.168.1.50:8080")
    p.add_argument("--line", default="", help="Florra's own number, the SIM in the Android phone")
    p.add_argument("--dm", action="append", default=[], help="the artist's number; they text Florra one-to-one (repeat)")
    p.add_argument("--approve-from", action="append", default=[], help="your own number; only it can say yes")
    p.add_argument("--trigger", default="florra")
    p.add_argument("--send", action="store_true", help="send approved replies and your notes from the phone")
    p.add_argument("--sim", type=int, choices=[1, 2, 3], default=None, help="the SIM slot, on a phone with two")
    p.add_argument("--group", default="", help="not available: group texts aren't supported on this line")
    p.add_argument("--approve-in-chat", action="store_true", help="not available on this line")
    p.add_argument("--every", type=int, default=20, help="seconds between passes for watch")


def _print_pass(res):
    im._print_pass(res)
    for r in res.get("confirmed", []):
        print(f"{r['code']:<9} sent (confirmed by the phone)")
    for r in res.get("failed", []):
        print(f"{r['code']:<9} send_failed ({r.get('error', '')})")


def run(act, args):
    if args.action == "login":
        url = login(args.url)
        print(f"Saved. The phone's address ({url}), username and password are in this Mac's Keychain, "
              "not in any file.")
        return 0
    if args.action == "check" and not args.code:
        r = phone_check(CLIENT())
        print(f"The phone answers and the login works. App status: {r['status']}"
              + (f", version {r['version']}." if r["version"] else "."))
        return 0
    if args.action == "setup":
        s = setup(act, line=args.line, dm=args.dm, approve_from=args.approve_from, trigger=args.trigger,
                  send=args.send, sim=args.sim, group=args.group, approve_in_chat=args.approve_in_chat)
        print(f"{act.act}: Florra's text line {s['line']} listens for “{s['trigger']} …” from "
              f"{', '.join(s['dms'])}, each in their own thread. "
              + ("Replies send after your yes." if s["send"]
                 else "Sending is off: approved replies become handoff files."))
        cfg = _wire(act, config(act), CLIENT())
        im._notify(cfg, f"Florra's text line is on for {act.act}. Their texts that start with “{s['trigger']}” "
                        "come through here. Reply yes or no with the code.")
        return 0
    if args.action == "scan":
        _print_pass(scan(act))
        return 0
    if args.action == "watch":
        every = max(10, args.every)
        print(f"Watching Florra's text line for {act.act} every {every}s. Ctrl-C stops.")
        try:
            while True:
                try:
                    _print_pass(scan(act))
                except OSError as exc:   # the phone asleep or off the Wi-Fi: try again next pass
                    print(f"problem: {exc}", file=sys.stderr)
                time.sleep(every)
        except KeyboardInterrupt:
            return 0
    if args.action == "status":
        rows = status(act)
        if not rows:
            print("No Android line requests yet.")
        for r in rows:
            change = f" · {r['link']['label']} → {r['link']['url']}" if r.get("link") else ""
            print(f"{r['code']:<9} {r['status']:<11} {r['created']}  {r['name']}: {im._clip(r['request'], 70)}{change}")
        return 0
    if args.action in ("answer", "send", "check"):
        if not args.code or (args.action == "answer" and not args.verdict):
            raise ValueError("Use: android answer CODE yes|no" if args.action == "answer" else f"Use: android {args.action} CODE")
        code = args.code.strip().lower()
        r = (answer(act, code, args.verdict) if args.action == "answer"
             else send(act, code) if args.action == "send" else check(act, code))
        print(f"{r['code']}: {r['status']}" + (f" ({r['error']})" if r.get("error") else "")
              + (f" · {r['note']}" if r.get("note") and r["status"] == "sending" else ""))
        return 0 if r["status"] in ("sent", "declined", "handoff") else 1
    return 2
