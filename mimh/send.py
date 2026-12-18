"""After a yes: an approved email draft or Bounty Sounds listing goes out, or to a person.

  mimh -a <act> send CODE                    one approved email draft, invoice or bounty listing
  mimh -a <act> send status                  everything sent, handed off, unclear or failed
  mimh -a <act> send settle CODE sent|not-sent   an unclear send: you checked, record what happened

The same model as the florra chat and the Sendblue line:
  - Only an approved item with a matching exact-content digest goes anywhere. `send` first writes the same
    manual handoff file as `mimh handoff` (approvals.py checks the yes and the digest), then sends that file's
    content and nothing else.
  - Both channels are off by default. Off, the handoff file is the result: a person sends or lists it.
      email          sources.email.send true, from, host, user (port 587 STARTTLS, or 465 TLS).
                     The password comes from MIMH_SMTP_PASSWORD or the Mac's Keychain (service mimh-smtp,
                     account = the user). Never act.json.
      Bounty Sounds  sources.bounty_sounds.send true. The token comes from BOUNTY_SOUNDS_TOKEN or the
                     Keychain (service mimh-bounty-sounds, account token). Never act.json.
  - A send is recorded before and after. An outcome that can't be known (a timeout after the request left,
    a server error) stays "sending" and is never retried blindly: check the Sent folder or the site, then
    `send settle`. A refusal before anything left is "send_failed" and safe to try again.
  - At send time the house rules, the do-not-contact list and the creator's under-18 flag are checked again,
    and emails stop at sources.email.max_per_day (25 by default).
  - Bounty Sounds returns a checkout link for the listing fee. It's recorded for a person and never opened.
Agents have no tool that reaches this code.
"""
from __future__ import annotations

import json
import os
import re
import smtplib
import ssl
import subprocess
import sys
import time
from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path

from .imessage import OutcomeUnknown, _locked

STATE = "outbound"
SECRET_WORDS = re.compile(r"pass|secret|token|key|credential", re.I)
EMAIL_DEFAULTS = {"send": False, "from": "", "host": "", "port": 587, "user": "", "max_per_day": 25}
BOUNTY_DEFAULTS = {"send": False, "url": "https://bountysounds.com", "contact_email": ""}
SMTP_KEYCHAIN = "mimh-smtp"
BOUNTY_KEYCHAIN = "mimh-bounty-sounds"
EMAIL_RE = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[a-z]{2,}", re.I)


class SendFailed(OSError):
    """Refused, or never left this computer. Nothing went out, so it's safe to try again."""


def _now():
    return time.strftime("%Y-%m-%d %H:%M")


# ---------------- settings and secrets ----------------

def config(act, channel: str) -> dict:
    key, defaults = {"email": ("email", EMAIL_DEFAULTS), "bounty": ("bounty_sounds", BOUNTY_DEFAULTS)}[channel]
    raw = (act.sources or {}).get(key) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"sources.{key} in act.json must be an object")
    leaked = sorted(k for k in raw if SECRET_WORDS.search(k))
    if leaked:
        raise ValueError(f"Take {leaked[0]!r} out of act.json. Passwords and tokens live in the environment or "
                         "the Mac's Keychain, never in a settings file")
    cfg = {**defaults, **{k: v for k, v in raw.items() if k in defaults}}
    cfg["send"] = cfg["send"] is True
    if channel == "email":
        cfg["host"] = os.environ.get("MIMH_SMTP_HOST") or str(cfg["host"] or "")
        cfg["user"] = os.environ.get("MIMH_SMTP_USER") or str(cfg["user"] or "")
        try:
            cfg["port"] = int(os.environ.get("MIMH_SMTP_PORT") or cfg["port"])
            cfg["max_per_day"] = int(cfg["max_per_day"])
        except (TypeError, ValueError):
            raise ValueError("sources.email port and max_per_day must be numbers") from None
        cfg["from"] = str(cfg["from"] or act.decider_email or "").strip()
        if cfg["send"]:
            if not EMAIL_RE.fullmatch(cfg["from"]):
                raise ValueError("Set sources.email.from to the address emails go out from")
            if not cfg["host"] or not cfg["user"]:
                raise ValueError("Set sources.email.host and sources.email.user (or MIMH_SMTP_HOST and MIMH_SMTP_USER)")
    else:
        cfg["url"] = (os.environ.get("BOUNTY_SOUNDS_URL") or str(cfg["url"] or "")).rstrip("/")
        from .bounty import _https
        if not _https(cfg["url"]):
            raise ValueError("The Bounty Sounds address must be an https:// link")
    return cfg


def _keychain(service: str, account: str) -> str:
    if sys.platform != "darwin" or not account:
        return ""
    try:
        p = subprocess.run(["security", "find-generic-password", "-s", service, "-a", account, "-w"],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def smtp_password(user: str) -> str:
    pw = os.environ.get("MIMH_SMTP_PASSWORD") or _keychain(SMTP_KEYCHAIN, user)
    if not pw:
        raise PermissionError(f"No email password. Set MIMH_SMTP_PASSWORD, or on the Mac run "
                              f"`security add-generic-password -s {SMTP_KEYCHAIN} -a {user} -w` and type it")
    return pw


def bounty_token() -> str:
    token = os.environ.get("BOUNTY_SOUNDS_TOKEN") or _keychain(BOUNTY_KEYCHAIN, "token")
    if not token:
        raise PermissionError("No Bounty Sounds token. Set BOUNTY_SOUNDS_TOKEN to a fresh sign-in token")
    return token


# ---------------- the two transports ----------------

def smtp_mailer(cfg: dict, password: str, msg: EmailMessage) -> None:
    """Sign in with TLS, then hand over one message. Plain-text sign-in is never used."""
    context = ssl.create_default_context()
    try:
        if cfg["port"] == 465:
            server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=30, context=context)
        else:
            server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=30)
            server.starttls(context=context)
        server.login(cfg["user"], password)
    except (smtplib.SMTPException, OSError) as exc:
        raise SendFailed(f"couldn't sign in to {cfg['host']} ({exc})") from exc
    try:
        server.send_message(msg)
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as exc:
        raise SendFailed(f"the mail server refused it ({exc})") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise OutcomeUnknown(f"the mail server stopped answering mid-send ({exc})") from exc
    finally:
        try:
            server.quit()
        except (smtplib.SMTPException, OSError):
            server.close()


MAILER = smtp_mailer        # tests replace these; nothing else should
LISTER = None               # None: bounty.post_listing


# ---------------- state ----------------

def state(act) -> dict:
    with _locked(act, STATE) as box:
        return dict(box.requests)


def _sent_today(box) -> int:
    day = time.strftime("%Y-%m-%d")
    return sum(1 for r in box.requests.values()
               if r.get("channel") == "email" and r["status"] in ("sending", "sent")
               and str(r.get("sending", "")).startswith(day))


def _under18(act, row) -> bool:
    """The creator's handle or the address itself, flagged here or in the fan page tracker."""
    from .outreach import is_under18
    return is_under18(act, row.get("creator") or "", row.get("to") or "")


def deliver(act, code: str) -> dict:
    """Send one approved item once, or hand it to a person. Returns its record."""
    from .store import LocalStore
    code = str(code or "").strip().lower()
    st = LocalStore(act.home, act)
    row = next((r for r in st.approvals(None) if r["id"] == code), None)
    if not row or row["kind"] not in ("email_draft", "bounty", "invoice"):
        raise KeyError(f"no approved email, invoice or bounty {code!r}")
    channel = "bounty" if row["kind"] == "bounty" else "email"
    with _locked(act, STATE) as box:
        req = box.requests.get(code)
        if req and req["status"] in ("sent", "handoff"):
            return req      # a handed-off copy is a person's to send; `send settle CODE not-sent` reopens it
        if req and req["status"] == "sending":
            raise ValueError(f"{code} may already have gone out. Check, then `mimh -a {act.slug} send settle {code} "
                             "sent` or `not-sent`")
        if channel == "email" and _under18(act, row):      # before any handoff copy is written
            req = {"code": code, "channel": channel, "to": row.get("to", ""), **(req or {})}
            req.update(status="held", why=f"{row.get('creator') or 'this address'} is flagged under 18", checked=_now())
            box.requests[code] = req
            return req
        path = st.handoff(code)          # the yes, the exact approved copy, and the house rules, checked again
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        req = {"code": code, "channel": channel, "status": "approved", "handoff": str(path),
               **({"to": payload["to"]} if channel == "email" else {"song": row.get("song", "")}), **(req or {})}
        box.requests[code] = req
        body = payload.get("body", "")
        if row["kind"] == "invoice":
            # The approved copy, with payment details from the manager's own file where the marker is. Refused
            # if the invoice or those details changed after the yes. They never go in the handoff file or a log.
            from .money import folder, remit_body
            body = remit_body(act, payload)
            req.update(number=payload["number"],
                       printable=str(folder(act.root.parent) / "invoices" / f"{payload['number']}.html"))
        cfg = config(act, channel)
        if not cfg["send"]:
            req.update(status="handoff", checked=_now())
            return req
        if channel == "email":
            if _sent_today(box) >= cfg["max_per_day"]:
                req["note"] = f"{cfg['max_per_day']} emails already went out today (sources.email.max_per_day)"
                return req
            secret = smtp_password(cfg["user"])
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = cfg["from"], payload["to"], payload["subject"]
            msg["Date"] = formatdate(localtime=True)
            msg["Message-ID"] = f"<mimh.{act.slug}.{code}@{cfg['from'].rsplit('@', 1)[-1]}>"
            msg.set_content(body)
        else:
            secret = bounty_token()
        req.update(status="sending", sending=_now(), error="")
        box.save()
        try:
            if channel == "email":
                MAILER(cfg, secret, msg)
                result = {"message_id": msg["Message-ID"]}
            else:
                from .bounty import post_listing
                result = (LISTER or post_listing)(cfg["url"], secret, payload["listing"])
        except OutcomeUnknown as exc:
            req.update(error=str(exc)[:300])     # stays "sending": nothing repeats it without a check
            return req
        except (OSError, ValueError) as exc:
            req.update(status="send_failed", error=str(exc)[:300])
            return req
        req.update(status="sent", sent=_now(), **result)
        return req


def settle(act, code: str, outcome: str) -> dict:
    """An unclear send, after a person checked the Sent folder or the site. A handoff that no person sent
    can be reopened the same way, so `send` can send it once the channel is on."""
    outcome = outcome.strip().lower()
    if outcome not in ("sent", "not-sent"):
        raise ValueError("Say sent or not-sent")
    with _locked(act, STATE) as box:
        req = box.requests.get(code)
        if not req:
            raise KeyError(f"nothing sent for {code!r}")
        if req["status"] not in ("sending", "handoff"):
            raise ValueError(f"{code} is {req['status']}, not waiting on a check")
        if outcome == "sent":
            req.update(status="sent", sent=_now(), confirmed="manager")
        else:
            req.update(status="send_failed", error="checked: it didn't go out. Safe to send again")
        return req


def describe(act, req: dict) -> str:
    code, ch = req["code"], req["channel"]
    what = f"the email to {req.get('to')}" if ch == "email" else f"the {req.get('song')} bounty"
    if req.get("number"):
        what = f"invoice {req['number']} to {req.get('to')}"
    s = req["status"]
    if s == "sent" and ch == "bounty":
        return (f"{code}: listed on Bounty Sounds ({req.get('listing_id') or 'confirmed by you'}). A person pays the "
                f"listing fee at {req.get('checkout_url') or 'the checkout on the site'}, then posts the purse there. "
                "The harness never opens it.")
    if s == "sent":
        return f"{code}: sent {what}" + (f" ({req['message_id']})" if req.get("message_id") else "")
    if s == "handoff":
        if req.get("printable"):
            return f"{code}: sending is off, so a person sends {what}: {req['printable']}"
        where = "sends it" if ch == "email" else "lists it at bountysounds.com/list-sound"
        return f"{code}: sending is off, so a person {where}: {req['handoff']}"
    if s == "held":
        return f"{code}: held, nothing sent. {req.get('why', '')}"
    if s == "sending":
        return (f"{code}: can't tell whether {what} went out ({req.get('error') or 'interrupted'}). Check "
                + ("your Sent folder" if ch == "email" else "your Bounty Sounds listings")
                + f", then `mimh -a {act.slug} send settle {code} sent` or `not-sent`.")
    if s == "send_failed":
        return f"{code}: didn't send ({req.get('error', '')}). Nothing went out. Run `send {code}` to try again."
    return f"{code}: approved, not sent. {req.get('note', '')}".strip()


# ---------------- the command line ----------------

def register(sub):
    s = sub.add_parser("send", help="after a yes: send one approved email or list one bounty, or hand it to a person")
    s.add_argument("what", help="an approval code, status, or settle")
    s.add_argument("rest", nargs="*", help="settle: CODE sent|not-sent")


def run(act, a) -> int:
    if a.what == "status":
        rows = sorted(state(act).values(), key=lambda r: r.get("sending") or r.get("checked") or "", reverse=True)
        for r in rows:
            print(describe(act, r))
        if not rows:
            print("Nothing approved has been sent or handed off yet.")
        return 0
    if a.what == "settle":
        if len(a.rest) != 2:
            raise ValueError("Use send settle CODE sent|not-sent")
        print(describe(act, settle(act, a.rest[0].lower(), a.rest[1])))
        return 0
    if a.rest:
        raise ValueError("Send one code at a time")
    req = deliver(act, a.what)
    print(describe(act, req))
    return 0 if req["status"] in ("sent", "handoff") else 2
