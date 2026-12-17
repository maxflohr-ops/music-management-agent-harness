"""The florra group chat: the artist texts a request, the manager says yes, then it happens.

The harness reads the macOS Messages database read-only, and only two kinds of chat:

  - the artist's chat listed in act.json under sources.imessage.groups: a group chat, or the
    one-to-one thread with the artist when it's just the two of you
  - the manager's own text-yourself thread (sources.imessage.approve_from), for yes or no

A group message counts only when a listed member (sources.imessage.allow) sends it and it
starts with the trigger word, "florra" by default. Everything else in the chat is ignored.

Each request becomes an ordinary reply draft in the approvals queue, so the house rules,
duplicate checks and exact-copy hashes apply. A link request ("florra update my spotify link
to https://...") also stages a change to the act's links, the buttons on the private
dashboard. Nothing changes and nothing is sent until the manager answers. They text
themselves "yes CODE" or "no CODE", or run `mimh -a <act> imessage answer CODE yes`.

On yes, the link change is applied and the exact approved reply goes to the group, signed.
Sending is off unless sources.imessage.send is true. With it off, an approved reply becomes a
manual handoff file instead, as everywhere else in the harness. This module never schedules
itself: run `imessage scan` once, or `imessage watch` while you want it listening.

  mimh -a <act> imessage groups          group chats on this Mac, to find the one to use
  mimh -a <act> imessage setup --dm +15551234567 --approve-from +15557654321 [--send]
  mimh -a <act> imessage setup --group ID --allow +15551234567 --approve-from +15557654321 [--send]
  mimh -a <act> imessage scan            one pass: new requests, then answers
  mimh -a <act> imessage watch           scan every 20 seconds until stopped
  mimh -a <act> imessage status          every request and where it stands
  mimh -a <act> imessage answer CODE yes|no
  mimh -a <act> imessage send CODE       retry an approved reply whose send failed
"""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

from .approvals import NO, YES

DEFAULT_DB = "~/Library/Messages/chat.db"
DEFAULTS = {"groups": [], "allow": [], "approve_from": [], "approve_chat": "", "approve_in_chat": False,
            "trigger": "florra", "send": False, "sign": "— Florra", "channel": "iMessage group", "db": ""}
# Two ways to run the same flow on a Mac. "imessage" runs in the manager's own Mac account and
# replies from their number. "line" runs in a separate Mac account signed in to Florra's own Apple ID
# (an address, or a number from a SIM registered on an iPhone), so replies come from Florra and the
# manager's texts arrive like anyone else's. Each keeps its own settings, state and codes.
MODES = {"imessage": {"file": "imessage", "state": "imessage", "channel": "iMessage group", "own_line": False},
         "line": {"file": "florra_line", "state": "line", "channel": "Florra line", "own_line": True}}
GROUP_ID = re.compile(r"^(iMessage|SMS|any);[+-];[^\s;]{3,120}$")   # ;+; a group, ;-; a one-to-one thread
ANSWER = re.compile(r"^\s*(yes|y|no|n)\s+(c[a-f0-9]{5,16})\s*[.!]?\s*$", re.I)
URL = re.compile(r"https?://[^\s<>\"'“”‘’]+", re.I)
LINK_WORDS = re.compile(r"\b(link|url|update|change|swap|replace|set|point|add|new)\b", re.I)
REQUEST_LIMIT = 500
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)

# Hosts that name a link on their own. The longest match wins.
PLATFORMS = (("open.spotify.com", "Spotify"), ("spotify.com", "Spotify"), ("spotify.link", "Spotify"),
             ("music.apple.com", "Apple Music"), ("youtube.com", "YouTube"), ("youtu.be", "YouTube"),
             ("instagram.com", "Instagram"), ("tiktok.com", "TikTok"), ("soundcloud.com", "SoundCloud"),
             ("bandcamp.com", "Bandcamp"), ("linktr.ee", "Linktree"), ("twitch.tv", "Twitch"),
             ("x.com", "X"), ("twitter.com", "X"), ("bandsintown.com", "Tickets"), ("laylo.com", "Laylo"),
             ("myshopify.com", "Merch"), ("tidal.com", "Tidal"), ("deezer.com", "Deezer"))
# Words in the request that name a link when the host does not.
WORD_LABELS = (("pre-save", "Pre-save"), ("presave", "Pre-save"), ("merch", "Merch"), ("store", "Merch"),
               ("shop", "Merch"), ("tickets", "Tickets"), ("tour", "Tickets"), ("newsletter", "Newsletter"),
               ("website", "Website"), ("site", "Website"), ("press kit", "Press kit"), ("epk", "Press kit"))

SEND_SCRIPT = ('on run argv\n'
               '  tell application "Messages" to send (item 1 of argv) to chat id (item 2 of argv)\n'
               'end run\n')


def osascript_send(chat_id: str, text: str) -> None:
    """Send one message to one existing chat. Text and chat travel as arguments, never as script."""
    if sys.platform != "darwin":
        raise OSError("Sending needs Messages on a Mac")
    try:
        p = subprocess.run(["osascript", "-", text, chat_id], input=SEND_SCRIPT, text=True,
                           capture_output=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        # Messages may have taken it before osascript was stopped: unknown, never "failed, send again".
        raise OutcomeUnknown(f"Messages didn't answer within {exc.timeout:g} seconds") from exc
    if p.returncode:
        raise OSError(p.stderr.strip() or f"Messages refused the send (osascript exit {p.returncode})")


SENDER = osascript_send   # tests replace this; nothing else should


class OutcomeUnknown(OSError):
    """The send may have gone out or not, such as a timeout after the request left. Never retried blindly."""


def _send(cfg, chat, text, key=""):
    """Every message goes through here: Messages on this Mac, or the line the settings wire in (sendblue.py).

    `key` names the message (a request's card or its reply) so a line that supports idempotency
    can drop a repeat of the same one."""
    send = cfg.get("sender")
    if send is None:
        return SENDER(chat, text)
    return send(chat, text, key=key)


# ---- settings ----------------------------------------------------------------------

def norm_handle(value) -> str:
    """One spelling per person: emails lowercased, phone numbers as +digits (10 digits read as US)."""
    h = str(value or "").strip().lower()
    if len(h) > 2 and h[1] == ":" and h[0] in "ep":
        h = h[2:]
    if "@" in h:
        return h
    digits = re.sub(r"\D", "", h)
    if len(digits) == 10:
        digits = "1" + digits
    return "+" + digits if digits else ""


def _members(entries) -> dict:
    out = {}
    for e in entries or []:
        handle, name = (e.get("id"), e.get("name", "")) if isinstance(e, dict) else (e, "")
        h = norm_handle(handle)
        if h:
            out[h] = str(name or "").strip()
    return out


def config(act, *, require=True, mode="imessage") -> dict:
    m = MODES[mode]
    raw = (act.sources or {}).get(m["file"]) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"sources.{m['file']} in act.json must be an object")
    cfg = {**DEFAULTS, "channel": m["channel"], **{k: v for k, v in raw.items() if k in DEFAULTS}}
    cfg.update(mode=mode, own_line=m["own_line"], state=m["state"], key=mode, command=mode)
    cfg["groups"] = [g for g in cfg["groups"] if isinstance(g, str)]
    cfg["members"] = _members(cfg["allow"])
    cfg["approvers"] = {norm_handle(x) for x in cfg["approve_from"] or [] if norm_handle(x)}
    cfg["send"] = cfg["send"] is True
    cfg["approve_in_chat"] = cfg["approve_in_chat"] is True
    trigger = str(cfg["trigger"] or "").strip()
    if not re.fullmatch(r"[A-Za-z][\w-]{1,30}", trigger):
        raise ValueError("Choose a one-word trigger, like florra")
    cfg["trigger"] = trigger
    if require:
        if not cfg["groups"]:
            raise ValueError(f"No group chat set for {act.act}. Run `mimh -a {act.slug} {mode} setup` first")
        bad = [g for g in cfg["groups"] if not GROUP_ID.fullmatch(g)]
        if bad:
            raise ValueError(f"Not a chat ID: {bad[0]!r}. They look like iMessage;+;chat123... or iMessage;-;+15551234567")
        if not cfg["members"]:
            raise ValueError("List who can make requests (sources.imessage.allow). An empty list is not allowed")
        if cfg["send"] and not cfg["approve_in_chat"] and not (cfg["approvers"] and cfg["approve_chat"]):
            raise ValueError("Sending needs a place for your yes: --approve-in-chat, or --approve-from for your own thread")
        if cfg["approve_chat"] and cfg["approve_chat"] in cfg["groups"]:
            raise ValueError("Your approval thread can't also be the artist's chat")
        if cfg["own_line"]:
            _own_line_rules(cfg["approvers"], set(cfg["members"]), cfg["approve_in_chat"],
                            any(";-;" in g for g in cfg["groups"]))
    return cfg


def _own_line_rules(approvers, members, approve_in_chat, one_to_one):
    """On Florra's own line your yes is a text from your number, so it has to be known and kept apart."""
    if not approvers:
        raise ValueError("Add your own number with --approve-from. On Florra's line only it can say yes")
    if approvers & members:
        raise ValueError("Your number can't also be on the list of people who make requests")
    if approve_in_chat and one_to_one:
        raise ValueError("A one-to-one thread with Florra has only the artist in it. Answer from your own "
                         "thread with Florra (leave out --approve-in-chat), or use a group")


# ---- reading Messages --------------------------------------------------------------

def _connect(cfg) -> sqlite3.Connection:
    path = Path(cfg.get("db") or DEFAULT_DB).expanduser()
    try:
        found = path.is_file()
    except PermissionError as exc:
        raise PermissionError("Can't read Messages. Give the app that runs mimh Full Disk Access "
                              "(System Settings → Privacy & Security → Full Disk Access)") from exc
    if not found:
        raise FileNotFoundError(f"No Messages database at {path}. This needs the Mac signed in to Messages")
    try:
        con = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        con.execute("SELECT 1 FROM message LIMIT 1")
    except sqlite3.DatabaseError as exc:
        raise PermissionError("Can't read Messages. Give the app that runs mimh Full Disk Access "
                              "(System Settings → Privacy & Security → Full Disk Access)") from exc
    return con


def attributed_text(blob) -> str | None:
    """Newer macOS keeps the text only in attributedBody. Pull the NSString out of it."""
    if not blob:
        return None
    b = bytes(blob)
    i = b.find(b"NSString")
    if i < 0:
        return None
    i += len(b"NSString")
    while i < len(b) and b[i] != 0x2B:
        i += 1
    i += 1
    if i >= len(b):
        return None
    n = b[i]
    i += 1
    if n == 0x81:
        n, i = b[i], i + 1
    elif n == 0x82:
        n, i = int.from_bytes(b[i:i + 2], "little"), i + 2
    elif n == 0x83:
        n, i = int.from_bytes(b[i:i + 3], "little"), i + 3
    if i + n > len(b):
        return None
    return b[i:i + n].decode("utf-8", "replace")


def _apple_time(value) -> str:
    if not value:
        return ""
    v = float(value)
    seconds = v / 1e9 if v > 1e12 else v
    return (APPLE_EPOCH + timedelta(seconds=seconds)).astimezone().strftime("%Y-%m-%d %H:%M")


def _rows(con, after: int, cfg) -> list:
    groups = cfg["groups"]
    marks = ",".join("?" * len(groups))
    where = f"c.guid IN ({marks})"
    params = [after, *groups]
    if cfg["approve_chat"]:
        where += " OR c.guid = ?"
        params.append(cfg["approve_chat"])
    return con.execute(f"""
        SELECT m.ROWID AS rowid, m.text, m.attributedBody, m.is_from_me, h.id AS handle,
               c.guid AS chat, c.style AS style
        FROM message m
        JOIN chat_message_join cmj ON cmj.message_id = m.ROWID
        JOIN chat c ON c.ROWID = cmj.chat_id
        LEFT JOIN handle h ON h.ROWID = m.handle_id
        WHERE m.ROWID > ? AND ({where})
        ORDER BY m.ROWID""", params).fetchall()


def _account_handles(con) -> set:
    """The addresses this Mac account's Messages sends as, from its own rows. Empty when it doesn't say."""
    found = set()
    for sql in ("SELECT DISTINCT account_login FROM chat WHERE account_login IS NOT NULL",
                "SELECT DISTINCT account FROM message WHERE is_from_me = 1 AND account IS NOT NULL"):
        try:
            found |= {norm_handle(r[0]) for r in con.execute(sql) if r[0]}
        except sqlite3.OperationalError:
            continue
    return {h for h in found if h}


def _not_your_account(con, approvers) -> None:
    """Florra's line must run in Florra's Mac account. In yours it would text as you and never hear your yes."""
    if _account_handles(con) & set(approvers):
        raise PermissionError("Messages in this Mac account is signed in as you. Log in to the Florra account "
                              "and run Florra's line there")


def _latest(con) -> int:
    return int(con.execute("SELECT COALESCE(MAX(ROWID), 0) FROM message").fetchone()[0])


def group_chats(cfg) -> list[dict]:
    """Group chats on this Mac: ID, name, members and last activity. Never message text."""
    with closing(_connect(cfg)) as con:
        chats = con.execute("""
            SELECT c.ROWID AS id, c.guid, c.display_name,
                   (SELECT MAX(m.date) FROM message m JOIN chat_message_join j ON j.message_id = m.ROWID
                    WHERE j.chat_id = c.ROWID) AS last
            FROM chat c WHERE c.style = 43 ORDER BY last DESC LIMIT 25""").fetchall()
        out = []
        for c in chats:
            people = [r[0] for r in con.execute(
                "SELECT h.id FROM handle h JOIN chat_handle_join j ON j.handle_id = h.ROWID WHERE j.chat_id = ?",
                (c["id"],))]
            out.append({"id": c["guid"], "name": c["display_name"] or "", "members": people,
                        "last": _apple_time(c["last"])})
        return out


def _own_thread(con, approvers) -> str:
    """The manager's text-yourself thread: a one-to-one chat whose only member is one of their handles."""
    for c in con.execute("SELECT ROWID AS id, guid FROM chat WHERE style = 45 ORDER BY ROWID DESC"):
        people = {norm_handle(r[0]) for r in con.execute(
            "SELECT h.id FROM handle h JOIN chat_handle_join j ON j.handle_id = h.ROWID WHERE j.chat_id = ?",
            (c["id"],))}
        if people and people <= approvers:
            return c["guid"]
    return ""


# ---- local state -------------------------------------------------------------------

@contextmanager
def _locked(act, name="imessage"):
    """One writer at a time. State lives next to the approvals queue, outside any shared folder."""
    from .exports import write_private
    folder = act.home / name
    for p in (act.work, act.home, folder):
        if p.is_symlink():
            raise ValueError("Linked iMessage state folders are not allowed")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "state.json"
    with closing(sqlite3.connect(folder / ".lock.sqlite3", timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if path.is_symlink():
            raise ValueError("Linked iMessage state files are not allowed")
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        state.setdefault("watermark", None)
        state.setdefault("requests", {})
        before = json.dumps(state, sort_keys=True)

        def save():
            write_private(path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")

        state_box = _Box(state, save)
        yield state_box
        if json.dumps(state, sort_keys=True) != before:
            save()


class _Box:
    def __init__(self, state, save):
        self.state, self.save = state, save

    @property
    def requests(self):
        return self.state["requests"]


def _now():
    return time.strftime("%Y-%m-%d %H:%M")


# ---- understanding a request -------------------------------------------------------

def _label(act, text: str, url: str) -> str:
    low = text.casefold()
    known = sorted({str(l.get("label", "")).strip() for l in act.links or [] if l.get("label")}, key=len, reverse=True)
    for name in known:
        if name and re.search(r"\b" + re.escape(name.casefold()) + r"\b", low):
            return name
    host = (urlsplit(url).hostname or "").lower()
    hits = [(h, name) for h, name in PLATFORMS if host == h or host.endswith("." + h)]
    if hits:
        return max(hits, key=lambda x: len(x[0]))[1]
    for word, name in WORD_LABELS:
        if re.search(r"\b" + re.escape(word) + r"\b", low):
            return name
    return host[4:] if host.startswith("www.") else host


def _check_url(url: str) -> str:
    """Only plain https links with a real host. The reason when not."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "that link doesn't parse"
    if parts.scheme.lower() != "https":
        return "only https links can go in the file"
    if parts.username or parts.password:
        return "the link carries a login"
    host = parts.hostname or ""
    if "." not in host or host.endswith("."):
        return "the link has no real website in it"
    if len(url) > 400:
        return "the link is too long"
    return ""


def understand(act, request: str) -> dict:
    """A link change when the request names one https link and asks for it; a note for everything else."""
    urls = [u.rstrip(".,;:!?)]}") for u in URL.findall(request)]
    if len(urls) == 1 and LINK_WORDS.search(URL.sub(" ", request)) and not re.search(r"\b(remove|delete|drop)\b", request, re.I):
        url = urls[0]
        problem = _check_url(url)
        if not problem:
            label = _label(act, URL.sub(" ", request), url)
            previous = next((l.get("url", "") for l in act.links or []
                             if str(l.get("label", "")).casefold() == label.casefold()), "")
            if previous == url:
                return {"kind": "note", "why": f"your {label} link is already {url}"}
            return {"kind": "link", "link": {"label": label, "url": url, "previous": previous}}
        return {"kind": "note", "why": problem}
    if len(urls) > 1:
        return {"kind": "note", "why": "more than one link"}
    return {"kind": "note", "why": ""}


def _first_name(name: str) -> str:
    return (name or "").strip().split(" ")[0] or "your manager"


def reply_text(act, cfg, plan) -> str:
    if plan["kind"] == "link":
        link = plan["link"]
        body = f"Saved your new {link['label']} link: {link['url']}"
        if link["previous"]:
            body += f" (was {link['previous']})"
    else:
        body = f"Got it. I passed this to {_first_name(act.decider)}."
        if plan.get("why"):
            body = f"Got it. I passed this to {_first_name(act.decider)} ({plan['why']})."
    sign = str(cfg.get("sign") or "").strip()
    return f"{body} {sign}".strip() if sign else body


# ---- the pass ----------------------------------------------------------------------

def _fresh(act):
    """Reread act.json, so a long watch never works from links or rules that changed on disk."""
    from .act import Act
    return Act.load(act.slug, base=act.root.parent)


def scan(act, mode="imessage") -> dict:
    """One pass over new messages, oldest first: group requests and the manager's answers."""
    act = _fresh(act)
    cfg = config(act, mode=mode)
    out = {"requests": [], "answers": [], "ignored": 0, "problems": [], "started": False}
    with closing(_connect(cfg)) as con, _locked(act, cfg["state"]) as box:
        if cfg["own_line"]:
            _not_your_account(con, cfg["approvers"])
        if box.state["watermark"] is None:
            box.state["watermark"] = _latest(con)
            out["started"] = True
            return out
        for r in _rows(con, int(box.state["watermark"]), cfg):
            box.state["watermark"] = max(int(box.state["watermark"]), int(r["rowid"]))
            text = (r["text"] or attributed_text(r["attributedBody"]) or "").strip()
            if not text:
                out["ignored"] += 1
                continue
            if r["is_from_me"] and cfg["own_line"]:
                out["ignored"] += 1   # Florra's own posts, cards and replies: never a request or an answer
                continue
            if r["is_from_me"]:
                # Only your own Apple ID writes these rows. In the artist's chat, with in-chat approval
                # on, a message that is exactly "yes CODE" or "no CODE" is your answer. The harness's own
                # posts never are, so its echoes can't approve anything.
                a = ANSWER.match(text) if cfg["approve_in_chat"] and r["chat"] in cfg["groups"] else None
                code = a.group(2).lower() if a else ""
                if code in box.requests and box.requests[code].get("chat") == r["chat"]:
                    try:
                        out["answers"].append(_answer(act, cfg, box, code, a.group(1), via="chat"))
                    except (ValueError, KeyError, OSError) as exc:
                        out["problems"].append(f"{code}: {exc}")
                        _notify(cfg, f"Couldn't do {code}: {exc}")
                else:
                    out["ignored"] += 1
                continue
            if not r["handle"]:
                out["ignored"] += 1
                continue
            who = norm_handle(r["handle"])
            if r["chat"] in cfg["groups"]:
                if cfg["own_line"] and who in cfg["approvers"]:
                    # On Florra's own line your texts arrive like anyone's. In the request's own chat, with
                    # in-chat approval on, exactly "yes CODE" or "no CODE" from your number is your answer.
                    a = ANSWER.match(text) if cfg["approve_in_chat"] else None
                    code = a.group(2).lower() if a else ""
                    if code in box.requests and box.requests[code].get("chat") == r["chat"]:
                        try:
                            out["answers"].append(_answer(act, cfg, box, code, a.group(1), via="chat"))
                        except (ValueError, KeyError, OSError) as exc:
                            out["problems"].append(f"{code}: {exc}")
                            _notify(cfg, f"Couldn't do {code}: {exc}")
                    else:
                        out["ignored"] += 1
                    continue
                if who not in cfg["members"]:
                    out["ignored"] += 1
                    continue
                m = re.match(rf"^\s*{re.escape(cfg['trigger'])}\b[\s,:;.!-]*", text, re.I)
                if not m or not text[m.end():].strip():
                    out["ignored"] += 1
                    continue
                out["requests"].append(_request(act, cfg, box, r, who, text[m.end():].strip()))
            elif r["chat"] == cfg["approve_chat"] and who in cfg["approvers"]:
                a = ANSWER.match(text)
                if not a or a.group(2).lower() not in box.requests:
                    out["ignored"] += 1
                    continue
                code, verdict = a.group(2).lower(), a.group(1)
                try:
                    out["answers"].append(_answer(act, cfg, box, code, verdict, via="text"))
                except (ValueError, KeyError, OSError) as exc:
                    out["problems"].append(f"{code}: {exc}")
                    _notify(cfg, f"Couldn't do {code}: {exc}")
            else:
                out["ignored"] += 1
    return out


def _request(act, cfg, box, r, who, request) -> dict:
    from .store import LocalStore
    rowid = r["rowid"]   # Messages' row number, or a Sendblue message handle
    for code, req in box.requests.items():
        if req.get("rowid") == rowid and req.get("chat") == r["chat"]:
            return req   # already handled on an earlier pass
    request = request[:REQUEST_LIMIT]
    plan = understand(act, request)
    if plan["kind"] == "link":
        for req in box.requests.values():
            if req.get("chat") == r["chat"] and req["status"] == "waiting" and req.get("link") == plan["link"]:
                return req   # the same link change asked again while the first waits: one card
    body = reply_text(act, cfg, plan)
    sender = cfg["members"].get(who) or (act.act if len(cfg["members"]) == 1 else who)
    st = LocalStore(act.home, act)
    # `ref` names this one message, so a second request with the same reply text is its own draft.
    payload = dict(title=f"Reply to {sender} by text"[:120], channel=cfg["channel"], body=body,
                   media_url="", type="reply", ref=f"{cfg.get('key', 'imessage')}:{r['chat']}:{rowid}")
    try:
        with st._review_lock() as rows:
            row, added = st._draft(rows, "content", f"{cfg.get('key', 'imessage')}-{rowid}", act.name("chief"), payload)
    except ValueError as exc:
        _notify(cfg, f"{act.act} · {sender} asked “{_clip(request)}”. "
                     f"No reply was drafted: {exc}")
        if cfg["approve_in_chat"] and cfg["send"]:
            _post(cfg, r["chat"], f"Got it. {_first_name(act.decider)} will handle this one.")
        return {"code": "", "rowid": rowid, "chat": r["chat"], "status": "refused", "reason": str(exc)}
    code = row["id"]
    if not added:
        if code in box.requests:
            return box.requests[code]
        if row["status"] != "pending":
            _notify(cfg, f"{act.act} · {sender} asked “{_clip(request)}”. That reply was "
                         f"already {row['status']} as {code}. Nothing new was queued.")
            return {"code": code, "rowid": rowid, "chat": r["chat"], "status": "duplicate"}
    req = {"code": code, "rowid": rowid, "chat": r["chat"], "from": who, "name": sender,
           "request": request, "kind": plan["kind"], "link": plan.get("link"), "reply": body,
           "status": "waiting", "created": _now()}
    box.requests[code] = req
    change = ""
    if plan["kind"] == "link":
        link = plan["link"]
        change = (f"Change: {link['label']} link → {link['url']}"
                  + (f" (was {link['previous']})" if link["previous"] else " (new)"))
    if cfg["approve_in_chat"] and cfg["send"]:
        lines = [f"Got it · {code}"] + ([change] if change else []) + [
            f"Reply once approved: “{body}”",
            f"{_first_name(act.decider)}: text “yes {code}” to do it, or “no {code}”."]
        try:
            _send(cfg, r["chat"], "\n".join(lines), key=f"{code}-card")
            req["card"] = _now()
        except (OSError, subprocess.SubprocessError) as exc:
            req["card_error"] = str(exc)[:300]
            print(f"mimh imessage · could not post the request in the chat: {exc}", file=sys.stderr)
        return req
    lines = [f"{act.act} · {code}", f"{sender}: “{_clip(request)}”"] + ([change] if change else [])
    lines += [f"Reply: “{body}”", f"Text back “yes {code}” to do it, or “no {code}”."]
    _notify(cfg, "\n".join(lines))
    return req


def _post(cfg, chat, text):
    """A fixed holding line in the artist's chat. Failures never stop a pass."""
    try:
        _send(cfg, chat, text)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"mimh imessage · could not post in the chat: {exc}", file=sys.stderr)


def _clip(text, n=240):
    t = " ".join(str(text).split())
    return t if len(t) <= n else t[:n - 1] + "…"


def _notify(cfg, text):
    """A note to the manager's own thread. Only when sending is on; failures never stop a pass."""
    if not (cfg["send"] and cfg["approve_chat"]):
        return
    try:
        _send(cfg, cfg["approve_chat"], text)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"mimh imessage · could not text you: {exc}", file=sys.stderr)


def _apply_link(act, link):
    """Change one link in act.json. Refuse if it moved since the request; keep every other key."""
    from .exports import write_private
    path = act.root / "act.json"
    if path.is_symlink():
        raise ValueError("Linked act.json is not allowed")
    data = json.loads(path.read_text(encoding="utf-8"))
    links = [dict(l) for l in data.get("links") or []]
    current = next((l for l in links if str(l.get("label", "")).casefold() == link["label"].casefold()), None)
    if (current or {}).get("url", "") != link["previous"]:
        raise ValueError(f"The {link['label']} link changed since this request. Ask again for a fresh one")
    if current:
        current["url"] = link["url"]
    else:
        links.append({"label": link["label"], "url": link["url"]})
    data["links"] = links
    write_private(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    act.links = links


def _answer(act, cfg, box, code, verdict, *, via):
    from .store import LocalStore
    req = box.requests.get(code)
    if not req:
        raise KeyError(f"no group chat request {code!r}")
    if req["status"] != "waiting":
        raise ValueError(f"{code} was already answered ({req['status']})")
    v = verdict.strip().casefold()
    if v in {"y"}:
        v = "yes"
    if v in {"n"}:
        v = "no"
    if v not in YES and v not in NO:
        raise ValueError("Answer yes or no")
    st = LocalStore(act.home, act)
    if v in NO:
        st.record_answer(code, "no", by=act.decider)
        req.update(status="declined", answered=_now(), via=via)
        box.save()
        _notify(cfg, f"Okay, dropped {code}. Nothing changed or sent.")
        return req
    if req.get("link"):
        # Check before approving, so a stale request never leaves an approved draft behind.
        current = next((l.get("url", "") for l in act.links or []
                        if str(l.get("label", "")).casefold() == req["link"]["label"].casefold()), "")
        if current != req["link"]["previous"]:
            raise ValueError(f"The {req['link']['label']} link changed since this request. Ask again for a fresh one")
    st.record_answer(code, "yes", by=act.decider)
    if req.get("link"):
        _apply_link(act, req["link"])
        req["link_applied"] = _now()
    req.update(status="approved", answered=_now(), via=via)
    box.save()
    return _deliver(act, cfg, box, code)


def _deliver(act, cfg, box, code):
    """Send the exact approved copy once. With sending off, write the manual handoff instead."""
    from .store import LocalStore
    req = box.requests[code]
    if req["status"] == "sending":
        by_hand = "" if cfg.get("sender") else ". If it isn't there, paste the reply in yourself"
        raise ValueError(f"{code} may already be in the chat. Check it before sending again{by_hand}")
    if req["status"] not in ("approved", "send_failed"):
        raise ValueError(f"{code} is {req['status']}, not waiting to send")
    path = LocalStore(act.home, act).handoff(code)   # checks approval and the exact approved text
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("channel") != cfg["channel"] or payload.get("type") != "reply":
        raise ValueError("That approval isn't a reply for this chat")
    if not cfg["send"]:
        req.update(status="handoff", handoff=str(path))
        box.save()
        return req
    req.update(status="sending", sending=_now())
    box.save()
    try:
        _send(cfg, req["chat"], payload["body"], key=f"{code}-reply")
    except OutcomeUnknown as exc:
        # It may be in the chat already. Stay in "sending", so nothing repeats it without a check.
        req.update(error=str(exc)[:300])
        box.save()
        _notify(cfg, f"Approved {code}, but I can't tell whether the reply went out: {exc}. "
                     f"Check the chat before sending again.")
        return req
    except (OSError, subprocess.SubprocessError) as exc:
        req.update(status="send_failed", error=str(exc)[:300])
        box.save()
        _notify(cfg, f"Approved {code}, but the reply didn't send: {exc}. "
                     f"Run `mimh -a {act.slug} {cfg.get('command', 'imessage')} send {code}` to try again.")
        return req
    req.update(status="sent", sent=_now())
    box.save()
    _notify(cfg, f"Done: {code} sent" + (" and the link is updated." if req.get("link") else "."))
    return req


# ---- commands ----------------------------------------------------------------------

def answer(act, code, verdict, mode="imessage"):
    act = _fresh(act)
    cfg = config(act, mode=mode)
    with _locked(act, cfg["state"]) as box:
        return _answer(act, cfg, box, code.strip().lower(), verdict, via="mac")


def send(act, code, mode="imessage"):
    act = _fresh(act)
    cfg = config(act, mode=mode)
    with _locked(act, cfg["state"]) as box:
        if code not in box.requests:
            raise KeyError(f"no group chat request {code!r}")
        return _deliver(act, cfg, box, code)


def status(act, mode="imessage") -> list[dict]:
    with _locked(act, MODES[mode]["state"]) as box:
        return sorted(box.requests.values(), key=lambda r: r.get("created", ""), reverse=True)


def _thread_with(con, handle) -> str:
    """The one-to-one thread with one person, if there is exactly one."""
    hits = []
    for c in con.execute("SELECT ROWID AS id, guid FROM chat WHERE style = 45"):
        people = {norm_handle(r[0]) for r in con.execute(
            "SELECT h.id FROM handle h JOIN chat_handle_join j ON j.handle_id = h.ROWID WHERE j.chat_id = ?",
            (c["id"],))}
        if people == {handle}:
            hits.append(c["guid"])
    return hits[0] if len(hits) == 1 else ""


def _group_with(con, members) -> str:
    """The one group chat that has every listed member in it. Refuses none, and more than one."""
    hits = []
    for c in con.execute("SELECT ROWID AS id, guid, display_name FROM chat WHERE style = 43 ORDER BY ROWID"):
        people = {norm_handle(r[0]) for r in con.execute(
            "SELECT h.id FROM handle h JOIN chat_handle_join j ON j.handle_id = h.ROWID WHERE j.chat_id = ?",
            (c["id"],))}
        if members and members <= people:
            hits.append(c)
    if not hits:
        raise ValueError(f"No group chat with {', '.join(sorted(members))} on this Mac yet. Make the group on "
                         "your iPhone, send one message there, then run setup again")
    if len(hits) > 1:
        names = "; ".join(f"{c['display_name'] or '(no name)'} {c['guid']}" for c in hits)
        raise ValueError(f"More than one group has them: {names}. Pass the one you mean with --group")
    return hits[0]["guid"]


def ping_messages() -> None:
    """Ask Messages for its name, so macOS asks about controlling it now. Sends nothing."""
    if sys.platform != "darwin":
        return
    p = subprocess.run(["osascript", "-e", 'tell application "Messages" to get name'], text=True,
                       capture_output=True, timeout=60)
    if p.returncode:
        raise PermissionError("Allow Terminal to control Messages (System Settings → Privacy & Security → "
                              "Automation), then run setup again")


PING = ping_messages


def setup(act, *, group="", allow=(), approve_from=(), trigger="florra", send=False, db="", dm="",
          approve_in_chat=False, mode="imessage"):
    """Save the chat settings in act.json and start listening from now, never from history.

    Use a group chat (--group), or the one-to-one thread with the artist (--dm) when the artist and
    the manager are the only two people, since Messages has no two-person group."""
    from .exports import write_private
    members = [norm_handle(x) for x in allow if norm_handle(x)]
    if dm and not members:
        members = [norm_handle(dm)]
    if not group and not dm:
        raise ValueError("Choose the chat: --group ID from `imessage groups`, or --dm and the artist's number")
    if group and group != "auto" and not GROUP_ID.fullmatch(group):
        raise ValueError("Chat IDs look like iMessage;+;chat123... Run `imessage groups` to find it, or use --group auto")
    if not members:
        raise ValueError("Add at least one person who can make requests with --allow")
    approvers = {norm_handle(x) for x in approve_from if norm_handle(x)}
    m = MODES[mode]
    if m["own_line"]:
        _own_line_rules(approvers, set(members), approve_in_chat, bool(dm) or ";-;" in group)
    if send and not approvers and not approve_in_chat:
        raise ValueError("Sending needs a place for your yes: --approve-in-chat, or --approve-from for your own thread")
    probe = {**DEFAULTS, "db": db}
    with closing(_connect(probe)) as con:
        if m["own_line"]:
            _not_your_account(con, approvers)
        if dm:
            group = _thread_with(con, norm_handle(dm))
            if not group:
                raise ValueError("No single text thread with that number on this Mac. Text them once, then run setup again")
        elif group == "auto":
            group = _group_with(con, set(members))
        hit = con.execute("SELECT ROWID, style FROM chat WHERE guid = ?", (group,)).fetchone()
        if not hit:
            raise ValueError("That chat isn't on this Mac. Run `imessage groups` to find it")
        if hit[1] == 45:
            people = {norm_handle(r[0]) for r in con.execute(
                "SELECT h.id FROM handle h JOIN chat_handle_join j ON j.handle_id = h.ROWID WHERE j.chat_id = ?",
                (hit[0],))}
            if not people or not people <= set(members):
                raise ValueError("A one-to-one thread must be with someone you allowed to make requests")
        elif hit[1] != 43:
            raise ValueError("That isn't a group chat or a text thread")
        own = _own_thread(con, approvers) if approvers else ""
        if own and own == group:
            raise ValueError("Your approval thread can't also be the artist's chat")
        if m["own_line"] and not own:
            raise ValueError("Text Florra once from your phone (any message), then run setup again")
        if approvers and not own and not approve_in_chat:
            raise ValueError("Text yourself once from your phone (any message), then run setup again")
        start = _latest(con)
    path = act.root / "act.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    sources = data.setdefault("sources", {})
    old = sources.get(m["file"]) or {}
    names = _members(old.get("allow"))
    allow = [{"id": m, "name": names[m]} if names.get(m) else m for m in dict.fromkeys(members)]
    sources[m["file"]] = {**old, "groups": [group], "allow": allow,
                           "approve_from": sorted(approvers), "approve_chat": own,
                           "approve_in_chat": bool(approve_in_chat),
                           "trigger": trigger, "send": bool(send), "sign": old.get("sign", DEFAULTS["sign"]),
                           "channel": old.get("channel", m["channel"]), "db": db}
    channel = sources[m["file"]]["channel"]
    if data.get("channels") and channel not in data["channels"]:
        data["channels"].append(channel)
    write_private(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    act.sources, act.channels = data["sources"], data.get("channels", [])
    config(act, mode=mode)
    with _locked(act, m["state"]) as box:
        box.state["watermark"] = start
    return sources[m["file"]]


def register(sub):
    for name, help_text in (
            ("imessage", "the florra group chat: requests by text, your yes, then it happens"),
            ("line", "Florra's own line: the same chat, run in the Mac account signed in to Florra's Apple ID")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("action", choices=["groups", "setup", "scan", "watch", "status", "answer", "send"])
        p.add_argument("code", nargs="?", default="")
        p.add_argument("verdict", nargs="?", default="")
        p.add_argument("--group", default="", help="the group chat ID from `groups`, or auto: the one group with everyone in --allow")
        p.add_argument("--dm", default="", help="or the artist's number, to use the one-to-one thread with them")
        p.add_argument("--allow", action="append", default=[], help="a member who can make requests (repeat)")
        p.add_argument("--approve-from", action="append", default=[], help="your own number or Apple ID email")
        p.add_argument("--trigger", default="florra")
        p.add_argument("--send", action="store_true", help="send approved replies and your notes by Messages")
        p.add_argument("--approve-in-chat", action="store_true",
                       help="post each request in the artist's chat and take your yes or no there")
        p.add_argument("--db", default="", help="a different Messages database (testing)")
        p.add_argument("--every", type=int, default=20, help="seconds between passes for watch")


def _print_pass(res):
    if res["started"]:
        print("Listening from now. Earlier messages are left alone.")
    for r in res["requests"]:
        print(f"{r.get('code') or '-':<9} {r['status']:<9} {r.get('kind', '')} {_clip(r.get('request', r.get('reason', '')), 80)}")
    for r in res["answers"]:
        print(f"{r['code']:<9} {r['status']}")
    for p in res["problems"]:
        print(f"problem: {p}")


def run(act, args):
    mode = "line" if getattr(args, "cmd", "") == "line" else "imessage"
    if args.action == "groups":
        cfg = {**DEFAULTS, "db": args.db or config(act, require=False, mode=mode).get("db", "")}
        for g in group_chats(cfg):
            print(f"{g['id']}\n  {g['name'] or '(no name)'} · {', '.join(g['members'])} · last {g['last'] or '-'}")
        return 0
    if args.action == "setup":
        if args.send:
            PING()
        s = setup(act, group=args.group, allow=args.allow, approve_from=args.approve_from,
                  trigger=args.trigger, send=args.send, db=args.db, dm=args.dm,
                  approve_in_chat=args.approve_in_chat, mode=mode)
        print(f"{act.act}: listening to {s['groups'][0]} for “{s['trigger']} …” from "
              f"{', '.join(x if isinstance(x, str) else x.get('id', '') for x in s['allow'])}. "
              + ("Replies send after your yes" + (", given right in that chat." if s["approve_in_chat"] else ".")
                 if s["send"] else "Sending is off: approved replies become handoff files."))
        # A first note to your own thread, so macOS asks about controlling Messages while you're at the Mac.
        _notify(config(act, mode=mode),
                (f"Florra here, on for {act.act}. " if mode == "line" else f"florra chat is on for {act.act}. ")
                + f"Their texts that start with “{s['trigger']}” come here first. Reply yes or no with the code.")
        return 0
    if args.action == "scan":
        _print_pass(scan(act, mode))
        return 0
    if args.action == "watch":
        every = max(5, args.every)
        from . import accounting
        # Not on Florra's line: that Mac account's Messages isn't the one the desk reads, or sends from.
        desk = mode == "imessage" and accounting.configured(act.root.parent)
        print(f"Watching {act.act}'s group chat every {every}s"
              + (", and @accounting tags" if desk else "") + ". Ctrl-C stops.")
        try:
            while True:
                try:
                    _print_pass(scan(act, mode))
                except (sqlite3.OperationalError, OSError) as exc:   # Messages busy or asleep: try again
                    print(f"problem: {exc}", file=sys.stderr)
                if desk:
                    try:
                        accounting.print_pass(accounting.scan(act.root.parent))
                    except (sqlite3.OperationalError, OSError, ValueError) as exc:
                        print(f"accounting problem: {exc}", file=sys.stderr)
                time.sleep(every)
        except KeyboardInterrupt:
            return 0
    if args.action == "status":
        rows = status(act, mode)
        if not rows:
            print("No group chat requests yet.")
        for r in rows:
            change = f" · {r['link']['label']} → {r['link']['url']}" if r.get("link") else ""
            print(f"{r['code']:<9} {r['status']:<11} {r['created']}  {r['name']}: {_clip(r['request'], 70)}{change}")
        return 0
    if args.action == "answer":
        if not args.code or not args.verdict:
            raise ValueError("Use: imessage answer CODE yes|no")
        r = answer(act, args.code, args.verdict, mode)
        print(f"{r['code']}: {r['status']}" + (f" ({r['error']})" if r.get("error") else ""))
        return 0 if r["status"] in ("sent", "declined", "handoff") else 1
    if args.action == "send":
        if not args.code:
            raise ValueError("Use: imessage send CODE")
        r = send(act, args.code.strip().lower(), mode)
        print(f"{r['code']}: {r['status']}" + (f" ({r['error']})" if r.get("error") else ""))
        return 0 if r["status"] in ("sent", "handoff") else 1
    return 2
