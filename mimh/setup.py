"""Coworker onboarding: `mimh doctor`, `mimh setup` and `mimh demo`.

  doctor   checks this computer and the suite: each item is ok, warn, missing or skipped, with a
           one-line fix and whether the fix needs your consent or your access. Read only.
  setup    guided setup: which optional modules, where each suite component's folder is, who has
           which role, and an optional first profile. `--plan` lists every change and every consent
           and changes nothing. `--answers FILE` runs it with no questions.
  demo     builds the fictional roster and a fictional suite in a new folder.

None of these installs software, signs in, connects a service or sends anything. Install commands,
macOS permissions and Keychain logins are printed as manual steps for a person to run. Credentials
are checked by name only: an environment variable is set or not, a Keychain item exists or not.
Their values are never read here.
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

from . import suite as S
from .act import SLUG_RE, Act, acts_dir

OK, WARN, MISSING, SKIPPED = "ok", "warn", "missing", "skipped"
ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
PROJECT = "music-industry-management-harness"
CREDENTIAL_KEY = re.compile(r"key|token|secret|passw|credential|auth|cookie|session", re.I)
CREDENTIAL_VALUE = re.compile(          # a token shape anywhere in a value, with a real body after its prefix
    r"(?<![A-Za-z0-9])(sk-ant-[A-Za-z0-9_-]{8,}|sk[-_](live|test|proj)[-_][A-Za-z0-9]{8,}|sk-[A-Za-z0-9]{32,}"
    r"|xox[abposr]-\d{6,}-|ghp_[A-Za-z0-9]{8,}|github_pat_[A-Za-z0-9_]{8,}|shpat_[0-9a-f]{20,}"
    r"|AIza[0-9A-Za-z_-]{30,}|AKIA[0-9A-Z]{12}|-----BEGIN)")
MAX_NOTES = 20000    # stop counting Brain notes after this many files


def _in_source_checkout() -> bool:
    """True only beside this project's own pyproject.toml. A wheel install has no examples, and a stray
    examples/ folder elsewhere in site-packages is never run."""
    try:
        return f'name = "{PROJECT}"' in (ROOT / "pyproject.toml").read_text()
    except OSError:
        return False

# ---------------------------------------------------------------- the optional modules
# "status" is what this copy of the harness does for the module. "checks" are what doctor looks at.
# "manual" steps are printed for a person; nothing here runs them. Commands use PROFILE for the
# profile ID the person chooses.

CRED = "cred"
PULLS = "Only if you pull from it: set these in your shell's environment"
SHOPIFY_CONNECT = ("Shopify: run python3 -m mimh -a PROFILE shopify connect. It asks for your store address and the "
                   "Admin API access token from your Shopify app, checks them with Shopify and keeps the token in the "
                   "Mac's Keychain. Or use Connect Shopify in the local editor")
SHOPIFY_FIX = "Run" + SHOPIFY_CONNECT[len("Shopify: run"):]
VENV = ("install", "python3 -m venv .venv")
PIP_UP = ("install", ".venv/bin/python3 -m pip install --upgrade pip")
RECHECK = ("check", "then run: .venv/bin/python3 -m mimh doctor. Doctor checks the Python that runs it, so use "
                    ".venv's Python to see what you installed there")
MODULES = {
    "editor": {
        "label": "Local editor", "status": "implemented and tested", "doc": "README.md#start-a-private-roster",
        "does": "the desk in your browser, with forms and Add profile",
        "checks": [("pkg", "playwright", "Playwright for Python"), ("chromium",)],
        "manual": [VENV, PIP_UP,
                   ("install", '.venv/bin/python3 -m pip install -e ".[browser]"'),
                   ("install", ".venv/bin/python3 -m playwright install chromium"), RECHECK],
        "consent": "Downloads Playwright and a Chromium browser, a few hundred MB. The editor itself needs no account.",
    },
    "agents": {
        "label": "Cloud agent runs", "status": "implemented and tested (offline, with test doubles)",
        "doc": "docs/agents.md",
        "does": "opt-in model runs for Reid, Nova and Penny; every result waits for your yes",
        "checks": [("pkg", "anthropic", "Anthropic SDK"),
                   (CRED, "Model key", ("ANTHROPIC_API_KEY",), None, False,
                    "Set ANTHROPIC_API_KEY in your own shell's environment. Never in a file in this folder"),
                   (CRED, "Model routes key (text jobs, optional)", ("HYPERBOLIC_API_KEY",), None, True,
                    "Only for model routes (docs/models.md): set HYPERBOLIC_API_KEY in your environment")],
        "manual": [VENV, PIP_UP, ("install", '.venv/bin/python3 -m pip install -e ".[agents]"'), RECHECK,
                   ("credential", "Set ANTHROPIC_API_KEY in your own shell's environment. Never in a file in this folder"),
                   ("account", "Check your model provider's retention and billing settings before the first run")],
        "consent": "Sends the chosen artist's context to a model provider and costs money per run. Off until you start a run.",
    },
    "imessage": {
        "label": "Mac chat (your number)", "status": "implemented and tested (with test doubles)", "macos": True,
        "doc": "docs/imessage.md", "does": "the artist texts florra, you text yes, the harness replies",
        "checks": [("messages",), ("tool", "osascript", "osascript, to send replies")],
        "manual": [("permission", "System Settings → Privacy & Security → Full Disk Access: turn on the app that "
                                  "runs mimh, such as Terminal"),
                   ("setup", "python3 -m mimh -a PROFILE imessage setup --dm +15551234567 --approve-from +15557654321"),
                   ("permission", "The first reply makes macOS ask whether Terminal may control Messages. Choose OK. "
                                  "Add --send to setup only when you want replies to go out")],
        "consent": "Lets the app that runs the harness read this Mac's Messages database. It reads only the chats you list. "
                   "Sending stays off until you add --send.",
    },
    "florra_line": {
        "label": "Florra's own line", "status": "implemented and tested (with test doubles)", "macos": True,
        "doc": "docs/florra-line.md", "does": "the same chat from Florra's own Apple ID, in a Florra account on the Mac",
        "checks": [("messages",), ("tool", "osascript", "osascript, to send replies")],
        "manual": [("account", "Make Florra's Apple ID at account.apple.com and add a Florra user in System Settings → "
                               "Users & Groups"),
                   ("permission", "In the Florra account: Full Disk Access for Terminal. Run doctor there too"),
                   ("setup", "Logged in as Florra: python3 -m mimh -a PROFILE line setup --group auto --allow "
                             "+15551234567 --approve-from +15557654321")],
        "consent": "Florra's Mac account reads its own Messages. You create and sign in to the Apple ID yourself.",
    },
    "sendblue": {
        "label": "Sendblue line", "status": "implemented and tested (with test doubles)", "doc": "docs/sendblue.md",
        "does": "the chat on a hosted iMessage number, from any computer",
        "checks": [(CRED, "Sendblue keys", ("SENDBLUE_API_KEY_ID", "SENDBLUE_API_SECRET_KEY"),
                    ("mimh-sendblue", ("api-key-id", "api-secret-key")), False,
                    "python3 -m mimh sendblue login, or set SENDBLUE_API_KEY_ID and SENDBLUE_API_SECRET_KEY")],
        "manual": [("account", "Sign up at sendblue.com and check its current plans; your own number is a paid plan"),
                   ("credential", "python3 -m mimh sendblue login (on a Mac it keeps the keys in the Keychain), or set "
                                  "SENDBLUE_API_KEY_ID and SENDBLUE_API_SECRET_KEY"),
                   ("setup", "python3 -m mimh -a PROFILE sendblue setup --line +15559990000 --dm +15551234567 "
                             "--approve-from +15557654321")],
        "consent": "Messages pass through Sendblue's servers. A paid plan may apply.",
    },
    "android_line": {
        "label": "Android line", "status": "implemented and tested (with test doubles; not checked on a real phone)",
        "doc": "docs/android-line.md", "does": "plain texts from Florra's SIM in an Android phone, one-to-one",
        "checks": [(CRED, "Phone login", ("SMSGATE_URL", "SMSGATE_USERNAME", "SMSGATE_PASSWORD"),
                    ("mimh-android", ("url", "username", "password")), False,
                    "python3 -m mimh android login --url http://PHONE-ADDRESS:8080, or set the three SMSGATE_ variables")],
        "manual": [("install", "On the phone: install the SMS Gateway app from its releases page and turn on Local "
                               "Server (docs/android-line.md)"),
                   ("credential", "python3 -m mimh android login --url http://PHONE-ADDRESS:8080"),
                   ("setup", "python3 -m mimh android check")],
        "consent": "The phone texts from Florra's SIM on your Wi-Fi. Its address and login stay in the Keychain or "
                   "the environment.",
    },
    "email_send": {
        "label": "Email and bounty sending", "status": "implemented and tested (with test doubles)",
        "doc": "docs/outreach.md#sending-after-your-yes", "does": "send an approved email, or list an approved bounty",
        "checks": [(CRED, "Email password", ("MIMH_SMTP_PASSWORD",), ("mimh-smtp", "SMTP_USER"), False,
                    "MIMH_SMTP_PASSWORD in the environment, or on the Mac: security add-generic-password -s "
                    "mimh-smtp -a YOUR-MAIL-USER -w (type it at the prompt)"),
                   (CRED, "Bounty Sounds token (optional)", ("BOUNTY_SOUNDS_TOKEN",),
                    ("mimh-bounty-sounds", ("token",)), True,
                    "Only for bounties: set BOUNTY_SOUNDS_TOKEN to a fresh sign-in token")],
        "manual": [("setup", "In the profile's act.json set sources.email from, host and user. Leave send false "
                             "until you're ready"),
                   ("credential", "MIMH_SMTP_PASSWORD in the environment, or on the Mac: security "
                                  "add-generic-password -s mimh-smtp -a you@yourcompany.com -w (type it at the prompt)")],
        "consent": "Sends only what you approved, from your own mail account, at most 25 emails a day by default.",
    },
    "fans": {
        "label": "Fans desk", "status": "implemented and tested", "doc": "docs/fans.md",
        "does": "your own opted-in fan list; one approved campaign to each fan's agent, or by email",
        "checks": [],
        "manual": [("setup", "python3 -m mimh -a PROFILE fans import signups.csv --source \"capture page export\""),
                   ("setup", "Before sending: sources.fans in act.json (send, unsubscribe_url, postal_address). "
                             "Email uses the email sending settings")],
        "consent": "Uses only fans who opted in. Nothing goes out before your yes.",
    },
    "tour": {
        "label": "Tour desk", "status": "implemented and tested", "doc": "docs/tour.md",
        "does": "RSVPs and sign-ups against capacity; Bandsintown checked against your show records",
        "checks": [(CRED, "Bandsintown app ID (optional, for tour fetch)", ("BANDSINTOWN_APP_ID",), None, True,
                    "Only if Bandsintown gave you access: export BANDSINTOWN_APP_ID=... CSV exports work without it")],
        "manual": [("setup", "Save Bandsintown and sign-up CSV exports as docs/tour.md describes"),
                   ("credential", "Optional, only if Bandsintown gave you access: export BANDSINTOWN_APP_ID=...")],
        "consent": "Read only. CSV exports need no account.",
    },
    "money": {
        "label": "Money desk", "status": "implemented and tested", "doc": "docs/money.md",
        "does": "invoices, fronted costs against approvals, and the 1099 payee list",
        "checks": [],
        "manual": [("setup", "python3 -m mimh money issuer ID --name \"Your Company LLC\" --prefix ABC"),
                   ("setup", "Write your payment details yourself in acts/_money/remittance/ID.txt. Setup never asks "
                             "for them"),
                   ("setup", "python3 -m mimh -a PROFILE money profile --commission 15 --issuer ID")],
        "consent": "Drafts invoices. It never pays or moves money.",
    },
    "rights": {
        "label": "Rights desk", "status": "implemented and tested", "doc": "docs/rights.md",
        "does": "unlicensed use, sample clearance and mis-tagged audio",
        "checks": [],
        "manual": [("setup", "python3 -m mimh -a PROFILE rights contact lawyer lawyer@example.com --name \"...\" "
                             "--source \"engagement letter\"")],
        "consent": "Logs cases and drafts notes for your review. It never files a claim.",
    },
    "sources": {
        "label": "Data pulls", "status": "implemented and tested (with test doubles)", "doc": "docs/sources.md",
        "does": "Chartex, Soundcharts, YouTube and Shopify numbers, when you run pull",
        "checks": [(CRED, "Chartex", ("CHARTEX_APP_ID", "CHARTEX_APP_TOKEN"), None, True, PULLS),
                   (CRED, "Soundcharts", ("SOUNDCHARTS_APP_ID", "SOUNDCHARTS_API_KEY"), None, True, PULLS),
                   (CRED, "YouTube", ("YOUTUBE_API_KEY",), None, True, PULLS),
                   ("shopify",)],
        "manual": [("credential", "Chartex, Soundcharts and YouTube: set the variables for the services you use "
                                  "in your shell's environment"),
                   ("connect", SHOPIFY_CONNECT),
                   ("check", "then python3 -m mimh -a PROFILE pull")],
        "consent": "Reads your own accounts' numbers over the network, only when you run pull.",
    },
    "relay": {
        "label": "Agent Relay handoffs", "status": "implemented and tested on made-up cards; Relay's own format not verified",
        "doc": "docs/relay.md", "does": "read task cards from the Relay folder's inbox/ and answer in outbox/",
        "checks": [("command", ("relay",), "the relay command")],
        "manual": [("setup", "Give setup the Agent Relay folder that has inbox/ and outbox/, or make one with: "
                             "python3 -m mimh relay init PATH", "agent_relay"),
                   ("setup", "Agent Relay's own card format isn't verified yet. Cards follow the harness contract "
                             "in docs/suite.md")],
        "consent": "Reads cards and writes answers as files. There is no live agent connection.",
    },
    "research_handoff": {
        "label": "Research handoff", "status": "implemented and tested on made-up notes; your Brain's format not verified",
        "doc": "docs/research-handoff.md", "does": "Research Brain notes handed over with source links, dates and access labels",
        "checks": [("command", ("research",), "the research handoff command")],
        "manual": [("setup", "Give setup your Research Brain folder. The harness reads it and never edits it", "research_brain"),
                   ("setup", "Name people and roles in setup, so a note reaches only the people it's for")],
        "consent": "Reads the notes you point it at, on this computer. No note text goes to the audit log.",
    },
    "control_room": {
        "label": "Control room", "status": "implemented and tested", "doc": "docs/control.md",
        "does": "one view of tasks, handoffs, blockers and approvals, and offline evals",
        "checks": [("command", ("control",), "the control room command")],
        "manual": [],
        "consent": "Local view only.",
    },
}
COMPONENT_DEFAULT = {"agent_relay": "in progress", "research_brain": "in progress", "groundwork": "in progress",
                     "florra_scroll": "in progress", "phone_lab": "paused"}


# ---------------------------------------------------------------- what doctor looks at


def _keychain_has(service: str, account: str) -> bool:
    """Whether a Keychain item exists. Without -w or -g, `security` never prints the secret."""
    try:
        p = subprocess.run(["security", "find-generic-password", "-s", service, "-a", account],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0


def _can_open(path: Path) -> str:
    """'ok', 'absent' or 'denied'. Opens the file read-only and reads nothing."""
    try:
        if not path.is_file():
            return "absent"
        with open(path, "rb"):
            pass
    except OSError:
        return "denied"
    return "ok"


@dataclass
class Probe:
    """Everything doctor asks of the computer, so a test can stand in for a Mac."""
    platform: str = field(default_factory=lambda: sys.platform)
    version: tuple = field(default_factory=lambda: tuple(sys.version_info[:3]))
    env: Mapping = field(default_factory=lambda: os.environ)
    home: Path = field(default_factory=Path.home)
    which: Callable = shutil.which
    keychain: Callable = _keychain_has
    can_open: Callable = _can_open
    find_spec: Callable = importlib.util.find_spec
    executable: str = field(default_factory=lambda: sys.executable)


def _check(cid, group, label, status, detail="", fix="", needs="", module=""):
    return {"id": cid, "group": group, "module": module, "label": label, "status": status,
            "detail": detail, "fix": fix if status in (WARN, MISSING) else "", "needs": needs if status in (WARN, MISSING) else ""}


def _writable_root(p: Path):
    q = p
    while not q.exists() and q != q.parent:
        q = q.parent
    return q, q.is_dir() and os.access(q, os.W_OK | os.X_OK)


def core_checks(probe: Probe, acts: Path) -> list:
    out = []
    v = ".".join(map(str, probe.version))
    out.append(_check("core.python", "core", "Python 3.9 or later", OK if tuple(probe.version[:2]) >= (3, 9) else MISSING,
                      f"Python {v}", "Install Python 3.9 or later from python.org, then run doctor again",
                      "consent: installs software"))
    bad = []
    for name in ("mimh.cli", "mimh.suite", "mimh.desk", "mimh.vault", "mimh.approvals"):
        try:
            importlib.import_module(name)
        except Exception as exc:                       # noqa: BLE001 (any import failure is the finding)
            bad.append(f"{name} ({type(exc).__name__})")
    ui = Path(__file__).parent / "ui"
    if not any(ui.glob("*.css")) or not any(ui.glob("*.js")):
        bad.append("mimh/ui files")
    from . import __version__
    out.append(_check("core.package", "core", "The harness package", MISSING if bad else OK,
                      ("can't load " + ", ".join(bad)) if bad else f"mimh {__version__}",
                      "Download and unpack the project again, then run from its folder"))
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo("America/Los_Angeles")
        tz = (OK, "time zone database found")
    except Exception:                                   # noqa: BLE001
        tz = (MISSING, "no time zone database")
    out.append(_check("core.tz", "core", "Time zone database", *tz,
                      fix="On Linux install the tzdata package; macOS includes it", needs="consent: installs software"))
    base, writable = _writable_root(acts)
    out.append(_check("core.data_root", "core", "Data root is writable", OK if writable else MISSING,
                      f"{acts}" + ("" if base == acts else f" (will be created inside {base})"),
                      "Run from a folder you can write to, or set MIMH_ACTS to a private folder of yours",
                      "access: a folder you own"))
    git = probe.which("git")
    out.append(_check("core.git", "core", "git (optional)", OK if git else WARN, "found" if git else "not found",
                      "Only needed to contribute changes; macOS offers it with xcode-select --install",
                      "consent: installs software"))
    demo_ok = _in_source_checkout() and (EXAMPLES / "demo.py").is_file()
    out.append(_check("core.demo", "core", "Fictional demo files", OK if demo_ok else WARN,
                      "examples/demo.py found" if demo_ok else "not in this copy (a wheel install has no examples)",
                      "Use the full source download for python3 -m mimh demo"))
    return out


def _chromium_dir(probe: Probe) -> Path | None:
    custom = probe.env.get("PLAYWRIGHT_BROWSERS_PATH", "")
    if custom == "0":
        spec = probe.find_spec("playwright")
        return Path(spec.origin).parent / "driver" / "package" / ".local-browsers" if spec and spec.origin else None
    if custom:
        return Path(custom).expanduser()
    if probe.platform == "darwin":
        return probe.home / "Library" / "Caches" / "ms-playwright"
    if probe.platform.startswith("win"):
        return probe.home / "AppData" / "Local" / "ms-playwright"
    return probe.home / ".cache" / "ms-playwright"


def smtp_users(probe: Probe, acts: Path) -> list:
    """The mail accounts named in settings: the Keychain item for the email password is per account."""
    users = {probe.env.get("MIMH_SMTP_USER", "").strip()}
    try:
        for a in Act.all(acts):
            users.add(str(((a.sources or {}).get("email") or {}).get("user") or "").strip())
    except (ValueError, OSError):
        pass
    return sorted(u for u in users if u)


def _cred_check(mid, label, envs, keychain, optional, fix, probe: Probe, acts: Path):
    cid = f"{mid}.{re.sub(r'[^a-z0-9]+', '_', label.lower()).strip('_')}"
    names = " and ".join(envs)
    if all(str(probe.env.get(e, "")).strip() for e in envs):
        return _check(cid, "module", label, OK, f"{names}: set (value not read)", module=mid)
    found_in = ""
    if keychain and probe.platform == "darwin":
        service, accounts = keychain
        if accounts == "SMTP_USER":
            accounts = tuple(smtp_users(probe, acts))
            if not accounts:
                accounts = ()
        if accounts and all(probe.keychain(service, acc) for acc in accounts):
            found_in = f"Keychain item {service}: found (value not read)"
    if found_in:
        return _check(cid, "module", label, OK, found_in, module=mid)
    where = f"{names} not set" + (f"; no Keychain item {keychain[0]}" if keychain and probe.platform == "darwin" else "")
    return _check(cid, "module", label, WARN if optional else MISSING, where, fix,
                  "access: " + ("an account or key you hold" if not optional else "only if you use it"), mid)


def _shopify_check(mid, probe: Probe, acts: Path):
    """Which profiles have a Shopify store and a token for it. Token values are never read."""
    from .sources.shopify import KEYCHAIN, env_name
    shops = {}
    try:
        folders = sorted(p for p in Path(acts).iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))
    except OSError:
        folders = []
    for f in folders:
        try:
            data = json.loads((f / "act.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        shop = str(((data.get("sources") or {}).get("shopify") or {}).get("shop") or "").strip()
        if shop:
            shops[str(data.get("slug") or f.name)] = shop
    if not shops:
        return _check(f"{mid}.shopify", "module", "Shopify", WARN, "not connected",
                      SHOPIFY_FIX, "access: only if you use it", mid)
    shared = str(probe.env.get("SHOPIFY_ADMIN_TOKEN", "")).strip()
    shared_shop = str(probe.env.get("MIMH_SHOPIFY_SHOP", "")).strip().casefold()
    missing = [slug for slug, shop in shops.items()
               if not str(probe.env.get(env_name(slug), "")).strip()
               and not (probe.platform == "darwin" and probe.keychain(KEYCHAIN, slug))
               and not (shared and shared_shop == shop.casefold())]
    if not missing:
        return _check(f"{mid}.shopify", "module", "Shopify", OK,
                      f"{len(shops)} profile(s) connected (token values not read)", module=mid)
    return _check(f"{mid}.shopify", "module", "Shopify", WARN,
                  f"no token for {', '.join(missing[:5])}" + (" and more" if len(missing) > 5 else ""),
                  SHOPIFY_FIX.replace("PROFILE", missing[0]), "access: only if you use it", mid)


def module_checks(mid: str, probe: Probe, acts: Path, commands=None) -> list:
    m = MODULES[mid]
    out = []
    if m.get("macos") and probe.platform != "darwin":
        return [_check(f"{mid}.platform", "module", m["label"], SKIPPED, "macOS only; this computer isn't a Mac",
                       module=mid)]
    for spec in m["checks"]:
        kind = spec[0]
        if kind == "pkg":
            found = probe.find_spec(spec[1]) is not None
            pip = next(st[1] for st in m["manual"] if st[0] == "install" and "pip install -e" in st[1])
            out.append(_check(f"{mid}.{spec[1]}", "module", spec[2], OK if found else MISSING,
                              "installed" if found else "not installed in the Python running doctor",
                              f"{VENV[1]} (once), then {pip}, then .venv/bin/python3 -m mimh doctor",
                              "consent: downloads software", mid))
        elif kind == "chromium":
            d = _chromium_dir(probe)
            found = bool(d and d.is_dir() and any(d.glob("chromium*")))
            out.append(_check(f"{mid}.chromium", "module", "Chromium for Playwright", OK if found else MISSING,
                              f"found in {d}" if found else f"not found in {d}",
                              ".venv/bin/python3 -m playwright install chromium", "consent: downloads a browser", mid))
        elif kind == "tool":
            found = probe.which(spec[1])
            out.append(_check(f"{mid}.{spec[1]}", "module", spec[2], OK if found else MISSING,
                              "found" if found else "not found", "Use a Mac with macOS's built-in osascript",
                              module=mid))
        elif kind == "messages":
            db = probe.home / "Library" / "Messages" / "chat.db"
            state = probe.can_open(db)
            out.append(_check(f"{mid}.messages", "module", "Messages database readable",
                              {"ok": OK, "absent": MISSING, "denied": MISSING}[state],
                              {"ok": "readable in this Mac account (nothing was read)",
                               "absent": "no Messages database in this Mac account",
                               "denied": "macOS refused: no Full Disk Access"}[state],
                              "Sign in to Messages in this Mac account" if state == "absent" else
                              "System Settings → Privacy & Security → Full Disk Access: turn on Terminal",
                              "access: Full Disk Access, which you grant", mid))
        elif kind == CRED:
            out.append(_cred_check(mid, *spec[1:6], probe, acts))
        elif kind == "shopify":
            out.append(_shopify_check(mid, probe, acts))
        elif kind == "command":
            if commands is None:
                continue
            found = next((c for c in spec[1] if c in commands), "")
            out.append(_check(f"{mid}.command", "module", spec[2], OK if found else WARN,
                              f"python3 -m mimh {found}" if found else "not in this copy of the harness yet",
                              "Use a newer harness release", module=mid))
    if m.get("macos") and probe.platform == "darwin" and not probe.which("security"):
        out.append(_check(f"{mid}.security", "module", "Keychain tool", WARN, "security not found",
                          "Use macOS's built-in security tool", module=mid))
    if not out:
        out.append(_check(f"{mid}.ready", "module", m["label"], OK, "nothing to install; works offline", module=mid))
    return out


def _count_notes(path: Path) -> int:
    n = 0
    for _dir, _dirs, files in os.walk(path):
        n += sum(1 for f in files if f.lower().endswith(".md"))
        if n >= MAX_NOTES:
            break
    return n


def suite_checks(acts: Path) -> list:
    out = []
    cfg_path = S.suite_dir(acts) / S.CONFIG_FILE
    try:
        cfg = S.load_config(acts)
    except (ValueError, OSError) as exc:
        return [_check("suite.config", "suite", "suite.json", MISSING, f"can't be read: {type(exc).__name__}",
                       f"Move {cfg_path} aside and run setup again. Nothing was changed")]
    out.append(_check("suite.config", "suite", "suite.json", OK if cfg_path.exists() else SKIPPED,
                      str(cfg_path) if cfg_path.exists() else "no suite settings yet: python3 -m mimh setup"))
    for key, info in S.COMPONENTS.items():
        c = (cfg.get("components") or {}).get(key)
        label = info["label"]
        if not c:
            out.append(_check(f"suite.{key}", "suite", label, SKIPPED, "not in suite.json"))
            continue
        status = c.get("status", "not set up")
        raw = c.get("path")
        if not raw:
            out.append(_check(f"suite.{key}", "suite", label, MISSING if status == "set up" else SKIPPED,
                              f"{status}; no folder given", "python3 -m mimh setup, and give its folder",
                              "access: a folder you choose"))
            continue
        p = Path(raw).expanduser()
        if not p.is_dir():
            out.append(_check(f"suite.{key}", "suite", label, MISSING if status == "set up" else WARN,
                              f"{status}; {p} is not a folder", "Check the path, or run setup to change it",
                              "access: a folder you choose"))
            continue
        if key == "agent_relay":
            shape = [d for d in ("inbox", "outbox") if not (p / d).is_dir()]
            out.append(_check(f"suite.{key}", "suite", label, WARN if shape else OK,
                              f"{status}; " + (f"no {' or '.join(d + '/' for d in shape)} in {p}" if shape
                                               else f"inbox/ and outbox/ found in {p}"),
                              "Point setup at the Relay folder that has inbox/ and outbox/"))
        elif key == "research_brain":
            n = _count_notes(p)
            out.append(_check(f"suite.{key}", "suite", label, OK if n else WARN,
                              f"{status}; {n}{'+' if n >= MAX_NOTES else ''} Markdown note{'' if n == 1 else 's'} in {p} "
                              "(counted, not read)",
                              "Point setup at the folder that holds the Brain's .md notes"))
        else:
            out.append(_check(f"suite.{key}", "suite", label, OK, f"{status}; folder found: {p}"))
    chain = S.verify_audit(acts)
    out.append(_check("suite.audit", "suite", "Audit trail", OK if chain["ok"] else MISSING,
                      f"{chain['lines']} entries, chain intact" if chain["ok"] else f"chain broken at line {chain['broken_at']}",
                      "Restore audit.jsonl from your backup. To start a new chain, move the old file aside and keep it"))
    try:
        S.load_relay_state(acts)
        out.append(_check("suite.relay_state", "suite", "Relay progress file", OK, "readable or not started"))
    except (ValueError, OSError):
        out.append(_check("suite.relay_state", "suite", "Relay progress file", WARN, "damaged",
                          f"Move {S.suite_dir(acts) / S.RELAY_STATE} aside; cards are read again from the start"))
    return out


def doctor(probe: Probe | None = None, acts: Path | None = None, *, every=False, commands=None) -> dict:
    """Every check, plus which modules were checked. Read only."""
    probe = probe or Probe()
    acts = Path(acts or acts_dir())
    checks = core_checks(probe, acts)
    try:
        chosen = set(S.load_config(acts).get("modules") or [])
    except (ValueError, OSError):
        chosen = set()
    for mid, m in MODULES.items():
        if chosen and not every and mid not in chosen:
            checks.append(_check(f"{mid}.chosen", "module", m["label"], SKIPPED, "not chosen in setup", module=mid))
            continue
        checks.extend(module_checks(mid, probe, acts, commands))
    checks.extend(suite_checks(acts))
    core_ok = not any(c["status"] == MISSING for c in checks if c["group"] == "core")
    return {"core_ok": core_ok, "data_root": str(acts), "modules_chosen": sorted(chosen), "checks": checks,
            "python": str(probe.executable), "changed": "nothing: doctor only reads"}


def render_doctor(res: dict) -> str:
    lines = []
    last = None
    for c in res["checks"]:
        head = {"core": "Core", "suite": "Suite"}.get(c["group"]) or \
            f"Optional: {MODULES[c['module']]['label']} ({c['module']})"
        if head != last:
            lines.append(("" if last is None else "\n") + head)
            last = head
        lines.append(f"  {c['status']:<8} {c['label']}" + (f": {c['detail']}" if c["detail"] else ""))
        if c["fix"]:
            lines.append(f"           fix: {c['fix']}" + (f"  [needs your {c['needs']}]" if c["needs"] else ""))
    missing = sum(1 for c in res["checks"] if c["status"] == MISSING and c["group"] != "core")
    if not res["modules_chosen"]:
        lines.append("\nNo modules chosen yet, so every optional module is listed. Most people need only a few: "
                     "python3 -m mimh setup --plan")
    lines.append(f"\nDoctor checked the Python that runs it ({res.get('python') or 'this one'}). After an install "
                 "into .venv, run: .venv/bin/python3 -m mimh doctor")
    lines.append(f"Core {'is ready' if res['core_ok'] else 'needs a fix'} · {missing} optional or suite item(s) "
                 "missing · nothing was installed, changed or sent.")
    return "\n".join(lines)


# ---------------------------------------------------------------- setup


def _scan_credentials(obj, where="answers", names=False):
    """Refuse a field named like a credential, or a value that looks like a key. Under `people` the keys
    are people's names (Mickey, Keyon), so only their values are checked there."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not names and CREDENTIAL_KEY.search(str(k)):
                raise ValueError(f"{where}.{k} looks like a credential. Keep it in the Keychain or your environment; "
                                 "setup never stores one")
            if CREDENTIAL_VALUE.search(str(k)):
                raise ValueError(f"{where}: a name that looks like a key or token. Setup never stores one; remove it")
            _scan_credentials(v, f"{where}.{k}", names=(where == "answers" and k == "people"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _scan_credentials(v, f"{where}[{i}]")
    elif isinstance(obj, str) and CREDENTIAL_VALUE.search(obj):
        raise ValueError(f"{where} looks like a key or token. Setup never stores one; remove it")


def _clean_path(value, where):
    if not isinstance(value, str) or not value.strip() or "\n" in value or len(value) > 500:
        raise ValueError(f"{where}: one full folder path")
    v = value.strip()
    if not (v.startswith("/") or v.startswith("~")):
        raise ValueError(f"{where}: give the full path, like ~/Relay or /Users/you/Relay")
    return v


def check_answers(answers) -> dict:
    """Answers in a fixed shape, or a ValueError that says what's wrong. Never guesses a path."""
    if not isinstance(answers, dict):
        raise ValueError("answers: a JSON object")
    _scan_credentials(answers)
    extra = set(answers) - {"modules", "components", "people", "profile"}
    if extra:
        raise ValueError(f"answers: unknown fields {', '.join(sorted(extra))}")
    out = {}
    if "modules" in answers:
        mods = answers["modules"]
        if not isinstance(mods, list) or not all(isinstance(m, str) for m in mods):
            raise ValueError("modules: a list of module names")
        unknown = sorted(set(mods) - set(MODULES))
        if unknown:
            raise ValueError(f"modules: unknown {', '.join(unknown)}. Known: {', '.join(MODULES)}")
        out["modules"] = sorted(set(mods))
    if "components" in answers:
        comps = answers["components"]
        if not isinstance(comps, dict):
            raise ValueError("components: an object of component settings")
        out["components"] = {}
        for key, c in comps.items():
            if key not in S.COMPONENTS:
                raise ValueError(f"components: unknown {key!r}. Known: {', '.join(S.COMPONENTS)}")
            if not isinstance(c, dict) or set(c) - {"path", "status"}:
                raise ValueError(f"components.{key}: only path and status")
            row = {}
            if c.get("path"):
                row["path"] = _clean_path(c["path"], f"components.{key}.path")
            if "status" in c:                  # left out: plan() keeps the saved status, or uses the default
                if c["status"] not in S.STATUSES:
                    raise ValueError(f"components.{key}.status: one of {', '.join(S.STATUSES)}")
                row["status"] = c["status"]
            out["components"][key] = row
    if "people" in answers:
        ppl = answers["people"]
        if not isinstance(ppl, dict):
            raise ValueError("people: an object of name → roles")
        out["people"] = {}
        for name, p in ppl.items():
            roles = p.get("roles") if isinstance(p, dict) else p
            if isinstance(p, dict) and set(p) - {"roles"}:
                raise ValueError(f"people.{name}: only roles")
            if not S.NAME_RE.fullmatch(str(name)) or str(name).lower() == S.EVERYONE:
                raise ValueError(f"people: {name!r} should be a short name, and not {S.EVERYONE!r}")
            if not isinstance(roles, list) or not all(isinstance(r, str) and S.NAME_RE.fullmatch(r) for r in roles):
                raise ValueError(f"people.{name}: roles is a list of short names, like [\"manager\"]")
            out["people"][name] = {"roles": sorted(set(roles))}
    if answers.get("profile"):
        p = answers["profile"]
        if not isinstance(p, dict) or set(p) - {"slug", "name", "decider", "type", "email"}:
            raise ValueError("profile: slug, name, decider, type and email only")
        slug = str(p.get("slug", ""))
        if slug in {"vault", "workspace"} or not SLUG_RE.fullmatch(slug):
            raise ValueError("profile.slug: lowercase letters, numbers and dashes, like riverside")
        if not str(p.get("name", "")).strip() or not str(p.get("decider", "")).strip():
            raise ValueError("profile: add both a display name and a decision maker")
        if p.get("type", "artist") not in ("artist", "creator", "group"):
            raise ValueError("profile.type: artist, creator or group")
        out["profile"] = {"slug": slug, "name": str(p["name"]).strip(), "decider": str(p["decider"]).strip(),
                          "type": p.get("type", "artist"), "email": str(p.get("email", "")).strip()}
    return out


def plan(answers: dict, acts: Path | None = None, platform: str | None = None) -> dict:
    """What setup would do: the new suite.json, a line per change, the manual steps and consents."""
    acts = Path(acts or acts_dir())
    platform = platform or sys.platform
    a = check_answers(answers)
    old = S.load_config(acts)
    new = copy.deepcopy(old)
    new.setdefault("v", 1)
    changes = []
    if "modules" in a:
        before = set(old.get("modules") or [])
        for m in a["modules"]:
            if m not in before:
                changes.append(f"turn on {m} ({MODULES[m]['label']})")
        for m in sorted(before - set(a["modules"])):
            changes.append(f"turn off {m}")
        new["modules"] = a["modules"]
    for key, row in (a.get("components") or {}).items():
        was = (old.get("components") or {}).get(key) or {}
        merged = {**was, **row}
        merged.setdefault("status", COMPONENT_DEFAULT[key])     # only a new component gets the default
        if merged["status"] == "set up" and not merged.get("path"):
            raise ValueError(f"components.{key}: give its folder, or choose another status")
        if merged != was:
            changes.append(f"{S.COMPONENTS[key]['label']}: " + ", ".join(
                f"{k} {merged[k]}" for k in ("path", "status") if merged.get(k) != was.get(k)))
        new.setdefault("components", {})[key] = merged
    for name, row in (a.get("people") or {}).items():
        was = (old.get("people") or {}).get(name) or {}
        merged = {**was, **row}
        if merged != was:
            changes.append(f"{'update' if was else 'add'} {name}: {', '.join(row['roles']) or 'no roles'}")
        new.setdefault("people", {})[name] = merged
    profile = a.get("profile")
    profile_action = ""
    if profile:
        exists = (acts / profile["slug"]).exists()
        profile_action = "exists" if exists else "create"
        changes.append(f"profile {profile['slug']}: " + ("already there, left alone" if exists
                       else f"create {profile['name']} ({profile['type']}), decided by {profile['decider']}"))
    warnings = []
    for key, row in (a.get("components") or {}).items():
        if row.get("path") and not Path(row["path"]).expanduser().is_dir():
            warnings.append(f"{S.COMPONENTS[key]['label']}: {row['path']} is not a folder on this computer yet")
    mods = new.get("modules") or []
    manual, consents = [], []
    for m in mods:
        spec = MODULES[m]
        if spec.get("macos") and platform != "darwin":
            manual.append({"module": m, "kind": "note", "step": f"{spec['label']} runs on macOS only"})
            continue
        given = {k for k, c in (new.get("components") or {}).items() if c.get("path")}
        for st in spec["manual"]:
            if len(st) >= 3 and st[2] in given:
                continue
            step = st[1].replace("-a PROFILE", f"-a {profile['slug']}") if profile else st[1]
            if st == RECHECK or any(x["step"] == step for x in manual):   # the .venv steps are shared
                continue
            manual.append({"module": m, "kind": st[0], "step": step})
        consents.append({"module": m, "label": spec["label"], "consent": spec["consent"]})
    installs = [i for i, x in enumerate(manual) if x["kind"] == "install" and ".venv" in x["step"]]
    if installs:                                # one doctor check, after the last install into .venv
        manual.insert(installs[-1] + 1, {"module": manual[installs[-1]]["module"], "kind": RECHECK[0],
                                         "step": RECHECK[1]})
    write = new != old
    return {"data_root": str(acts), "config": new, "write_config": write, "changes": changes,
            "profile": profile, "profile_action": profile_action, "warnings": warnings,
            "manual": manual, "consents": consents, "creates_root": not acts.exists()}


def apply(p: dict, acts: Path | None = None) -> list:
    """Write what the plan says. Idempotent: the same answers again change nothing."""
    acts = Path(acts or acts_dir())
    done = []
    if p["creates_root"] and (p["write_config"] or p["profile_action"] == "create"):
        acts.mkdir(mode=0o700, parents=True, exist_ok=True)
        done.append(f"made the private data root {acts}")
    if p["write_config"]:
        path = S.save_config(p["config"], acts)
        cfg = p["config"]
        S.audit("setup.save", "suite.json", actor="setup", acts=acts,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                detail=f"{len(cfg.get('modules') or [])} modules, {len(cfg.get('components') or {})} components, "
                       f"{len(cfg.get('people') or {})} people")
        done.append(f"saved {path}")
    if p["profile_action"] == "create":
        from .act import new_act
        pr = p["profile"]
        x = new_act(pr["slug"], pr["name"], pr["decider"], pr["email"], base=acts, talent=pr["type"])
        S.audit("setup.profile", pr["slug"], actor="setup", acts=acts, detail="new profile")
        done.append(f"made profile {x.slug} at {x.root}")
    return done


def render_plan(p: dict, *, dry=True) -> str:
    out = [f"Data root: {p['data_root']}" + (" (will be created, private)" if p["creates_root"] else "")]
    out.append("\nChanges" + (" (none made: this is the plan)" if dry else ""))
    out += [f"  - {c}" for c in p["changes"]] or ["  - nothing: setup already matches these answers"]
    lines = int(p["write_config"]) + int(p["profile_action"] == "create")
    if lines:
        out.append(f"  - {lines} line{'s' if lines > 1 else ''} in the audit trail ({S.SUITE_DIR}/{S.AUDIT_FILE}), "
                   "signed \"setup\": what was saved and when, never content")
    for w in p["warnings"]:
        out.append(f"  warn: {w}")
    if p["consents"]:
        out.append("\nWhat you agree to by turning these on")
        out += [f"  - {c['label']}: {c['consent']}" for c in p["consents"]]
    if p["manual"]:
        out.append("\nManual steps that remain (setup runs none of them)")
        out += [f"  [ ] {m['module']} · {m['kind']}: {m['step']}" for m in p["manual"]]
    out.append("\nSetup installs nothing, signs in nowhere, connects nothing and sends nothing.")
    return "\n".join(out)


def _ask_choice(ask, prompt, choices, default):
    for _ in range(3):
        v = ask(f"{prompt} [{', '.join(choices)}] ({default}): ").strip() or default
        if v in choices:
            return v
        print(f"  choose one of: {', '.join(choices)}")
    return default


def interview(ask: Callable | None = None, acts: Path | None = None, platform: str | None = None) -> dict:
    """The questions, in order. Enter keeps what's there. Returns answers for plan()."""
    ask = ask or input
    acts = Path(acts or acts_dir())
    platform = platform or sys.platform
    old = S.load_config(acts)
    print(f"Setting up the Florra suite in {acts}.\nNothing is installed, connected or sent. Press Enter to keep "
          "the answer in brackets.\n\nOptional modules")
    mods = []
    for mid, m in MODULES.items():
        on = mid in (old.get("modules") or [])
        mac = " (macOS only)" if m.get("macos") else ""
        v = ask(f"  {m['label']}{mac}: {m['does']}. Turn on? [{'Y/n' if on else 'y/N'}] ").strip().lower()
        if (v[:1] == "y") or (not v and on):
            mods.append(mid)
    print("\nSuite components. Give each folder's full path, or press Enter to skip. Paths are never guessed.")
    comps = {}
    for key, info in S.COMPONENTS.items():
        was = (old.get("components") or {}).get(key) or {}
        path = ask(f"  {info['label']} ({info['role']}) folder [{was.get('path', '')}]: ").strip() or was.get("path", "")
        for _ in range(2):
            try:
                path = _clean_path(path, info["label"]) if path else ""
                break
            except ValueError as exc:
                print(f"  {exc}")
                path = ask(f"  {info['label']} folder: ").strip()
        else:
            path = ""
        status = _ask_choice(ask, f"  {info['label']} status", S.STATUSES,
                             was.get("status") or COMPONENT_DEFAULT[key])
        if status == "set up" and not path:
            print("  no folder given, so it stays 'not set up'")
            status = "not set up"
        if path or was or status != COMPONENT_DEFAULT[key]:
            comps[key] = {**({"path": path} if path else {}), "status": status}
    print("\nPeople and roles. These are labels that keep each note in front of the right person, not logins. "
          "Press Enter for coworker.")
    people = {n: {"roles": list(p.get("roles", []))} for n, p in (old.get("people") or {}).items()}
    if people:
        print("  already listed: " + "; ".join(f"{n} ({', '.join(p['roles'])})" for n, p in people.items()))
    while True:
        name = ask("  name (Enter to finish): ").strip()
        if not name:
            break
        roles = [r.strip() for r in ask(f"  roles for {name}, comma separated. A manager sees every note, including "
                                        "manager-only ones (coworker): ").split(",") if r.strip()]
        people[name] = {"roles": roles or ["coworker"]}
    answers = {"modules": mods, "components": comps, "people": people}
    slug = ask("\nFirst profile ID, like riverside (Enter to skip): ").strip()
    if slug:
        answers["profile"] = {"slug": slug, "name": ask("  display name: ").strip(),
                              "decider": ask("  decision maker: ").strip(),
                              "type": _ask_choice(ask, "  type", ("artist", "creator", "group"), "artist")}
    return answers


# ---------------------------------------------------------------- demo


def _copy_tree(src: Path, dest: Path) -> list:
    """Copy folders and plain files. Links are skipped, so nothing outside the fixture comes along."""
    skipped = []
    dest.mkdir(parents=True, exist_ok=False)
    for dirpath, dirs, files in os.walk(src):
        here = Path(dirpath)
        rel = here.relative_to(src)
        for d in list(dirs):
            if (here / d).is_symlink():
                skipped.append(str(rel / d))
                dirs.remove(d)
            else:
                (dest / rel / d).mkdir()
        for f in files:
            if (here / f).is_symlink() or not (here / f).is_file():
                skipped.append(str(rel / f))
                continue
            shutil.copyfile(here / f, dest / rel / f)
    return skipped


def demo(out: Path | None = None, *, examples: Path = EXAMPLES, suite_src: Path | None = None) -> dict:
    """The fictional roster plus a fictional suite, all inside `out`. Never the real data root."""
    demo_py = Path(examples) / "demo.py"
    if not demo_py.is_file() or (Path(examples) == EXAMPLES and not _in_source_checkout()):
        raise FileNotFoundError("The fictional demo ships with the source download. Unpack it and run "
                                "python3 -m mimh demo from that folder")
    if out is None:
        out = Path(tempfile.mkdtemp(prefix="mimh-demo-"))
    out = Path(out).expanduser()
    if out.is_symlink() or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        raise ValueError(f"{out}: choose a new or empty folder. The demo never writes over existing files")
    out.mkdir(parents=True, exist_ok=True)
    roster = out / "roster"
    roster.mkdir()
    before = os.environ.get("MIMH_ACTS")
    os.environ["MIMH_ACTS"] = str(roster)    # anything that asks for the data root gets the demo's
    try:
        spec = importlib.util.spec_from_file_location("mimh_fictional_demo", demo_py)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        acts = mod.build_demo(roster)
        src = Path(suite_src) if suite_src is not None else Path(examples) / "suite"
        comps = {k: {"status": v} for k, v in COMPONENT_DEFAULT.items()}
        skipped, notes = [], []
        if src.is_dir() and not src.is_symlink():
            skipped = _copy_tree(src, out / "suite")
            for key, sub in (("agent_relay", "relay"), ("research_brain", "brain")):
                if (out / "suite" / sub).is_dir():
                    comps[key]["path"] = str(out / "suite" / sub)
        else:
            notes.append("No examples/suite in this copy, so the demo suite has no Relay or Brain folders")
        cfg = {"v": 1, "demo": True, "components": comps,
               "modules": ["control_room", "fans", "money", "relay", "research_handoff", "rights", "tour"],
               "people": {"Dana": {"roles": ["manager"]}, "Sam": {"roles": ["research"]},
                          "Lee": {"roles": ["coworker"]}}}     # the names docs/research-handoff.md uses
        S.save_config(cfg, roster)
        S.audit("demo.setup", "suite.json", actor="demo", acts=roster, detail="fictional demo suite")
    finally:
        if before is None:
            os.environ.pop("MIMH_ACTS", None)
        else:
            os.environ["MIMH_ACTS"] = before
    (out / ".fictional-demo").write_text("Demo data only. Every name, number and note here is made up.\n")
    return {"folder": str(out), "roster": str(roster / "roster.html"), "vault": str(roster / "Vault"),
            "suite": str(out / "suite") if (out / "suite").is_dir() else "", "acts": [a.slug for a in acts],
            "people": cfg["people"], "skipped": skipped, "notes": notes}


# ---------------------------------------------------------------- command line


def register(sub):
    d = sub.add_parser("doctor", help="check this computer and the suite: what's ready, what's missing, how to fix it")
    d.add_argument("--json", action="store_true")
    d.add_argument("--all", action="store_true", help="check every optional module, chosen or not")
    s = sub.add_parser("setup", help="guided setup of modules, suite folders and people; --plan changes nothing")
    s.add_argument("--plan", action="store_true", help="list every change and consent, and change nothing")
    s.add_argument("--answers", help="a JSON file of answers, for setup with no questions")
    s.add_argument("--json", action="store_true", help="print the plan as JSON")
    m = sub.add_parser("demo", help="build the fictional roster and a fictional suite in a new folder")
    m.add_argument("--out", help="a new or empty folder (default: a new temporary folder)")


def read_answers(path: str) -> dict:
    """The answers file, or a ValueError that names it."""
    try:
        text = Path(path).expanduser().read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path}: can't be read ({type(exc).__name__})") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: not valid JSON (line {exc.lineno}, column {exc.colno})") from None


def offer_shopify(p: dict, ask=input) -> bool:
    """After setup writes, with the data pulls on and a profile named: offer to connect its Shopify store.
    Setup itself connects nothing; this asks first and runs only on a yes."""
    slug = ((p.get("profile") or {}).get("slug") or "") if isinstance(p.get("profile"), dict) else ""
    if not slug or "sources" not in ((p.get("config") or {}).get("modules") or []):
        return False
    try:
        yes = ask(f"\nConnect a Shopify store for {slug} now? It asks for your store address and token. [y/N] ")
    except (EOFError, KeyboardInterrupt):
        return False
    if str(yes).strip().lower()[:1] != "y":
        print(f"Later: python3 -m mimh -a {slug} shopify connect")
        return False
    import argparse
    from .act import Act
    from .sources import shopify
    return shopify.run(Act.load(slug), argparse.Namespace(action="connect", shop=None, no_check=False)) == 0


def run(a, commands=None) -> int:
    if a.cmd == "doctor":
        res = doctor(every=a.all, commands=commands)
        print(json.dumps(res, indent=2) if a.json else render_doctor(res))
        return 0 if res["core_ok"] else 1
    if a.cmd == "setup":
        # With --json, stdout carries one JSON object and nothing else. Questions and notes go to stderr.
        talk = contextlib.redirect_stdout(sys.stderr) if a.json else contextlib.nullcontext()
        with talk:
            if a.answers:
                answers = read_answers(a.answers)
            else:
                try:
                    answers = interview()
                except (EOFError, KeyboardInterrupt):
                    print("\nStopped. Nothing was changed.")
                    return 1
            p = plan(answers)
            if not a.json:
                print(render_plan(p, dry=a.plan))
            elif not a.answers and not a.plan:
                print(render_plan(p))            # the person reads the plan before saying yes
            done, ok = [], True
            if not a.plan and not a.answers and (p["write_config"] or p["profile_action"] == "create"):
                try:
                    ok = input("\nWrite these changes? [y/N] ").strip().lower()[:1] == "y"
                except (EOFError, KeyboardInterrupt):
                    ok = False
                if not ok:
                    print("Nothing was changed.")
            if ok and not a.plan:
                done = apply(p)
                if not a.json:
                    for line in done:
                        print(line)
                    if not a.answers:
                        offer_shopify(p)
                    print("Next: python3 -m mimh doctor")
        if a.json:
            out = dict(p)
            if not a.plan:
                out.update(done=done, written=bool(ok and done), next="python3 -m mimh doctor")
            print(json.dumps(out, indent=2))
        return 0 if ok else 1
    if a.cmd == "demo":
        res = demo(Path(a.out) if a.out else None)
        print(f"Fictional demo in {res['folder']}\n  desk:  {res['roster']}\n  vault: {res['vault']}")
        if res["suite"]:
            print(f"  suite: {res['suite']} (relay/ and brain/ copies)")
        for n in res["notes"]:
            print(f"  note: {n}")
        for s in res["skipped"]:
            print(f"  skipped a link: {s}")
        people = ", ".join(f"{n} ({', '.join(p['roles'])})" for n, p in res["people"].items())
        print(f"  people: {people}" if people else "")
        print(f"\nTry it, in this Terminal window:\n  export MIMH_ACTS=\"{Path(res['folder']) / 'roster'}\"\n"
              f"  python3 -m mimh doctor\n  open \"{res['roster']}\"\n"
              "Then walk a research handoff with docs/research-handoff.md.\n"
              "Your own data root was not touched. Run `unset MIMH_ACTS`, or open a new window, to go back to it.")
        return 0
    raise ValueError(f"unknown onboarding command {a.cmd}")
