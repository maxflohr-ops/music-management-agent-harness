"""A2A: one message to a fan's own AI agent, and the artist's own agent card.

Agent2Agent (A2A) protocol 1.0 (a2a-protocol.org/latest/specification). Many agents still run 0.3,
so its JSON-RPC shape is read too.

  their side  A fan gives the link to their agent or to its card. We read the card at
              /.well-known/agent-card.json over https only: no redirects, no proxy, 20 seconds for the whole
              request (10 for any one read), 64 KB at most. We take
              its JSON-RPC address and send one message. It has a text part a person can read and a data
              part with the announcement as JSON. The message ID comes from the campaign and the fan, so a
              repeat is the same message.
  our side    artist_card() is a static card the manager hosts on the artist's own site. It tells a fan's
              agent where to sign up. No server runs on the Mac.

What a fan's agent sends back is untrusted data. Only its task state is kept, and only one of the
spec's own state names (a2a.proto TaskState: TASK_STATE_CANCELED has one L). A state the spec doesn't name
counts as not taken. Its text, task ID and anything else it says are dropped.

Every address is checked before anything is sent. It must be https, carry no login, and resolve to a
public internet address. Private, loopback and link-local networks are refused, also when an IPv6 address
carries one (IPv4-mapped, IPv4-compatible, NAT64 64:ff9b::/96 or 6to4). The connection goes to the
address that was checked: the name is looked up once.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import re
import socket
import threading
import time
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import urlsplit, urlunsplit

from .imessage import OutcomeUnknown
from .net import _Stay, redirected

CARD_PATH = "/.well-known/agent-card.json"
VERSION = "1.0"
MAX_BYTES = 64 * 1024
TIMEOUT = 10             # seconds for any one read
DEADLINE = 20            # seconds for a whole request: connect, send and the full answer
URL_LIMIT = 400
USER_AGENT = "mimh-fans/1"
LOOPBACK_OK = False      # tests point a loopback fake agent here; nothing else should
LOCAL_NAMES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet", ".corp")

STATES = ("TASK_STATE_UNSPECIFIED", "TASK_STATE_SUBMITTED", "TASK_STATE_WORKING", "TASK_STATE_COMPLETED",
          "TASK_STATE_FAILED", "TASK_STATE_CANCELED", "TASK_STATE_INPUT_REQUIRED", "TASK_STATE_REJECTED",
          "TASK_STATE_AUTH_REQUIRED")
OLD_STATES = {s.replace("TASK_STATE_", "").lower().replace("_", "-"): s for s in STATES}   # 0.3: "input-required"
OLD_STATES["unknown"] = "TASK_STATE_UNSPECIFIED"
UNKNOWN = "TASK_STATE_UNSPECIFIED"                     # no state the spec names: not taken
DECLINED = {"TASK_STATE_REJECTED"}                     # their agent said no: no email either
NOT_TAKEN = {"TASK_STATE_FAILED", "TASK_STATE_CANCELED", "TASK_STATE_AUTH_REQUIRED"}   # it never took it


class AgentRefused(OSError):
    """Their agent can't be reached, or turned the message down before taking it. Nothing arrived, so the
    fan's email can be used instead."""


class _TooLong(ValueError):
    pass


class _Late(OSError):
    """The whole request ran past DEADLINE."""


# ---------------- addresses ----------------

NAT64 = ipaddress.ip_network("64:ff9b::/96")
COMPATIBLE = ipaddress.ip_network("::/96")


def _carried(a):
    """The IPv4 address an IPv6 address carries: IPv4-mapped, 6to4, NAT64 or IPv4-compatible. None if none."""
    if a.ipv4_mapped or a.sixtofour:
        return a.ipv4_mapped or a.sixtofour
    if a in NAT64 or a in COMPATIBLE:
        return ipaddress.IPv4Address(int(a) & 0xFFFFFFFF)
    return None


def _global(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if a.version == 6:
        a = _carried(a) or a
    return a.is_global and not a.is_multicast


def _parts(url: str):
    """The link's parts, once it passes: https, a host, no login, not a private or local name."""
    try:
        p = urlsplit(url)
        p.port
    except ValueError:
        raise ValueError("That isn't a link") from None
    host = (p.hostname or "").lower()
    if p.username or p.password:
        raise ValueError("Leave the login out of an agent link")
    if LOOPBACK_OK and host == "127.0.0.1" and p.scheme in ("http", "https"):
        return p
    if p.scheme != "https":
        raise ValueError("A fan's agent needs an https:// link")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not host or host == "localhost" or host.endswith(LOCAL_NAMES) or "." not in host:
            raise ValueError("A fan's agent needs a public internet address") from None
        return p
    if not _global(host):
        raise ValueError("A fan's agent can't be on a private or local network address")
    return p


def endpoint(value) -> str:
    """A fan's agent as stored: the link to its card. A site link gets the well-known card path."""
    url = str(value or "").strip()
    if not url or len(url) > URL_LIMIT or re.search(r"\s", url):
        raise ValueError("Give the https link to the fan's agent or to its agent card")
    p = _parts(url)
    host = p.hostname.lower()
    host = f"[{host}]" if ":" in host else host
    netloc = host + (f":{p.port}" if p.port else "")
    path = p.path if p.path.lower().endswith(".json") else p.path.rstrip("/") + CARD_PATH
    return urlunsplit((p.scheme, netloc, path, p.query, ""))


def _guard(url: str) -> str:
    """Right before a request: the link still passes, and every address its host resolves to is public.
    Returns the address to connect to, so the connection goes where the check looked."""
    try:
        p = _parts(url)
    except ValueError as exc:
        raise AgentRefused(str(exc)) from None
    host = p.hostname
    if LOOPBACK_OK and host == "127.0.0.1":
        return host
    try:
        infos = socket.getaddrinfo(host, p.port or 443, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        raise AgentRefused(f"can't find {host}") from None
    if not infos or any(not _global(i[4][0]) for i in infos):
        raise AgentRefused(f"{host} points at a private network address. It wasn't contacted")
    return infos[0][4][0]


def _read(resp) -> bytes:
    raw = resp.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise _TooLong("the answer was too long to read")
    return raw


def _cut(state) -> None:
    """The deadline passed: end the connection, which wakes a read that is still waiting."""
    state["late"] = True
    dup = state["dup"]
    if dup is not None:
        try:
            dup.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def _opener(ip: str, state):
    """urllib, connecting to `ip` (no second DNS lookup), with no proxy and no redirect. TLS still checks the
    certificate against the link's host name."""
    def connect(address, timeout=None, source_address=None):
        left = state["end"] - time.monotonic()
        if left <= 0:
            raise _Late(f"no full answer within {DEADLINE} seconds")
        t = timeout if isinstance(timeout, (int, float)) else TIMEOUT
        sock = socket.create_connection((ip, address[1]), min(t, left), source_address)
        state["dup"] = sock.dup()                  # one handle _cut can shut, before and after TLS wraps it
        if state["late"]:
            sock.close()
            raise _Late(f"no full answer within {DEADLINE} seconds")
        return sock

    def pinned(cls):
        class Pinned(cls):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self._create_connection = connect
        return Pinned

    class Https(urlrequest.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(pinned(http.client.HTTPSConnection), req, context=self._context)

    class Http(urlrequest.HTTPHandler):            # only the tests' loopback fake (LOOPBACK_OK) is plain http
        def http_open(self, req):
            return self.do_open(pinned(http.client.HTTPConnection), req)

    return urlrequest.build_opener(urlrequest.ProxyHandler({}), _Stay(), Https(), Http())


def _open(req, ip: str) -> bytes:
    """One request to the checked address `ip`, with DEADLINE seconds for all of it. Returns the answer's
    bytes. Raises HTTPError for a status that isn't 2xx, _TooLong, _Late or another OSError."""
    state = {"end": time.monotonic() + DEADLINE, "late": False, "dup": None}
    timer = threading.Timer(DEADLINE, _cut, (state,))
    timer.daemon = True
    timer.start()
    try:
        with _opener(ip, state).open(req, timeout=TIMEOUT) as resp:
            raw = _read(resp)
    except urlerror.HTTPError:
        raise
    except (OSError, http.client.HTTPException) as exc:
        if state["late"]:
            raise _Late(f"no full answer within {DEADLINE} seconds") from None
        if isinstance(exc, OSError):
            raise
        raise OSError(f"a broken answer ({type(exc).__name__})") from None
    finally:
        timer.cancel()
        if state["dup"] is not None:
            state["dup"].close()
    if state["late"]:
        raise _Late(f"no full answer within {DEADLINE} seconds")
    return raw


def _never_left(exc) -> bool:
    from .sendblue import _never_left as never_left
    return never_left(exc)


# ---------------- their card ----------------

def fetch_card(url: str) -> dict:
    """Read a fan's agent card. Any failure here happens before anything is sent."""
    ip = _guard(url)
    req = urlrequest.Request(url, method="GET")
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", USER_AGENT)
    try:
        raw = _open(req, ip)
    except urlerror.HTTPError as exc:
        why = "a redirect, not followed" if redirected(exc) else str(exc.code)
        raise AgentRefused(f"their agent card didn't load ({why})") from None
    except _TooLong:
        raise AgentRefused("their agent card is over 64 KB") from None
    except (urlerror.URLError, OSError) as exc:
        raise AgentRefused(f"their agent card didn't load ({getattr(exc, 'reason', exc)})") from None
    try:
        card = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise AgentRefused("their agent card isn't JSON") from None
    if not isinstance(card, dict):
        raise AgentRefused("their agent card isn't a JSON object")
    return card


def interface(card: dict) -> tuple:
    """(url, version, tenant): the card's JSON-RPC address. 1.0 lists supportedInterfaces in order of
    preference. 0.3 has url and preferredTransport, plus additionalInterfaces."""
    if card.get("securityRequirements") or card.get("security"):
        raise AgentRefused("their agent asks for a sign-in we don't have")
    found = None
    for i in card.get("supportedInterfaces") or []:
        if (isinstance(i, dict) and str(i.get("protocolBinding") or "").upper() == "JSONRPC"
                and isinstance(i.get("url"), str)):
            ver = "0.3" if str(i.get("protocolVersion") or VERSION).startswith("0.") else VERSION
            tenant = i.get("tenant") if isinstance(i.get("tenant"), str) and len(i["tenant"]) <= 100 else ""
            found = (i["url"], ver, tenant)
            break
    if not found and isinstance(card.get("url"), str) and str(card.get("preferredTransport") or "JSONRPC").upper() == "JSONRPC":
        found = (card["url"], "0.3", "")
    if not found:
        for i in card.get("additionalInterfaces") or []:
            if isinstance(i, dict) and str(i.get("transport") or "").upper() == "JSONRPC" and isinstance(i.get("url"), str):
                found = (i["url"], "0.3", "")
                break
    if not found:
        raise AgentRefused("their agent card lists no JSON-RPC address")
    try:
        _parts(found[0])
    except ValueError as exc:
        raise AgentRefused(f"their agent's address won't do: {exc}") from None
    return found


# ---------------- the message ----------------

def request(version: str, message_id: str, text: str, data: dict, tenant: str = "") -> dict:
    """The JSON-RPC body. 1.0: SendMessage, ROLE_USER, parts without kind. 0.3: message/send, kinds."""
    if version == VERSION:
        msg = {"messageId": message_id, "role": "ROLE_USER",
               "parts": [{"text": text}, {"data": data, "mediaType": "application/json"}]}
        params = {"message": msg, "configuration": {"acceptedOutputModes": ["text/plain"], "returnImmediately": True}}
        if tenant:
            params["tenant"] = tenant
        method = "SendMessage"
    else:
        msg = {"kind": "message", "messageId": message_id, "role": "user",
               "parts": [{"kind": "text", "text": text}, {"kind": "data", "data": data}]}
        params = {"message": msg, "configuration": {"acceptedOutputModes": ["text/plain"], "blocking": False}}
        method = "message/send"
    return {"jsonrpc": "2.0", "id": message_id, "method": method, "params": params}


def _state(value) -> str:
    s = str(value or "")
    if s in STATES:
        return s
    return OLD_STATES.get(s.lower(), "TASK_STATE_UNSPECIFIED")


def outcome(raw: bytes) -> dict:
    """What their agent answered, reduced to a state name. A JSON-RPC error means it didn't take the message."""
    try:
        body = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise OutcomeUnknown("their agent's answer isn't JSON") from None
    if not isinstance(body, dict):
        raise OutcomeUnknown("their agent's answer isn't a JSON object")
    if body.get("error") is not None and body.get("result") is None:
        err = body["error"]
        code = err.get("code") if isinstance(err, dict) else None
        code = code if isinstance(code, int) and not isinstance(code, bool) else "?"
        raise AgentRefused(f"their agent answered with error {code}")
    res = body.get("result")
    if not isinstance(res, dict):
        raise OutcomeUnknown("their agent's answer has no result")
    if isinstance(res.get("message"), dict) or res.get("kind") == "message":
        state = "MESSAGE"                          # a direct reply: it took the message
    else:
        task = res.get("task") if isinstance(res.get("task"), dict) else res
        status = task.get("status") if isinstance(task.get("status"), dict) else {}
        state = _state(status.get("state"))
    if state == UNKNOWN:
        raise AgentRefused("their agent answered with no task state the A2A spec names, so it counts as not taken")
    if state in NOT_TAKEN:
        raise AgentRefused(f"their agent didn't take it ({state})")
    return {"state": state, "delivered": state not in DECLINED}


def deliver(card_url: str, text: str, data: dict, message_id: str, cards: dict | None = None) -> dict:
    """Send one message to a fan's agent. Returns {"state", "delivered"}.

    Raises AgentRefused when nothing arrived, or the answer names no state the spec has (email may be used
    instead, where the fan still qualifies for it), and OutcomeUnknown when it may have arrived (a timeout
    or the deadline after the request left, a server error, a redirect). The second is never retried
    without a person's check."""
    cards = {} if cards is None else cards
    if card_url not in cards:
        cards[card_url] = fetch_card(card_url)
    url, version, tenant = interface(cards[card_url])
    ip = _guard(url)
    body = json.dumps(request(version, message_id, text, data, tenant)).encode("utf-8")
    req = urlrequest.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("A2A-Version", VERSION if version == VERSION else "0.3")
    try:
        raw = _open(req, ip)
    except urlerror.HTTPError as exc:
        if exc.code >= 500 or redirected(exc):
            raise OutcomeUnknown(f"their agent answered {exc.code}") from None
        raise AgentRefused(f"their agent refused it ({exc.code})") from None
    except _TooLong:
        raise OutcomeUnknown("their agent's answer was too long to read") from None
    except (urlerror.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if _never_left(exc):
            raise AgentRefused(f"couldn't reach their agent ({reason})") from None
        raise OutcomeUnknown(f"no answer from their agent ({reason})") from None
    return outcome(raw)


# ---------------- our card ----------------

def artist_card(act, cfg: dict) -> dict:
    """The artist's agent card, as plain JSON to host at https://<artist site>/.well-known/agent-card.json.

    It describes the artist's team and how a fan's agent signs up. supportedInterfaces stays empty unless
    sources.fans.agent_url names an endpoint the team runs: nothing here answers A2A calls."""
    signup, unsub = cfg.get("signup_url") or "", cfg.get("unsubscribe_url") or ""
    if not signup:
        raise ValueError("Set sources.fans.signup_url first: the card tells a fan's agent where to sign up")
    team = cfg["sign"]
    stop = f"Unsubscribe at {unsub}" if unsub else f"Change or stop updates at {signup}"
    skill = {
        "id": "fan-updates",
        "name": "Shows, presales and merch drops",
        "description": (f"Updates from {team}, only for fans who signed up at {signup}. Give your agent card "
                        "link in the agent field there to get them agent-to-agent; otherwise they come by email. "
                        "Each update is one message: a text part and a JSON data part whose type is "
                        "show_announcement, presale, merch_drop, show_demand or show_reminder. "
                        f"{stop}."),
        "tags": ["music", "shows", "presales", "merch", "fan updates"],
        "examples": [f"Sign me up for {act.act} show news near me"],
        "inputModes": ["text/plain"],
        "outputModes": ["text/plain", "application/json"],
    }
    card = {
        "name": f"{act.act} updates",
        "description": (f"Official updates from {team}: new shows, presales and merch drops, sent only to fans "
                        "who signed up. Messages come from the artist's team."),
        "supportedInterfaces": [],
        "provider": {"organization": act.team or team, "url": signup},
        "version": "1.0.0",
        "documentationUrl": signup,
        "capabilities": {"streaming": False, "pushNotifications": False},
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain", "application/json"],
        "skills": [skill],
    }
    if cfg.get("agent_url"):
        card["supportedInterfaces"] = [{"url": cfg["agent_url"], "protocolBinding": "JSONRPC",
                                        "protocolVersion": VERSION}]
    return card
