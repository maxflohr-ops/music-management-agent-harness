"""In-house fan data: who signed up, what they agreed to hear about, and one approved message to each.

  mimh -a <act> fans import FILE --source "capture page export 2026-12-16" [--consent shows,presales,merch]
                                 [--double-opt-in]
  mimh -a <act> fans add NAME --city C --email E --email-source S --consent shows [--confirmed] [--agent URL]
  mimh -a <act> fans list | stats
  mimh -a <act> fans optout WHO           an email, agent link, @handle or fan ID. Permanent.
  mimh -a <act> fans under18 WHO          taken off, and refused from then on
  mimh -a <act> fans card [--out FILE]    the artist's agent card, to host at /.well-known/agent-card.json
  mimh -a <act> fans trigger show|presale|merch|demand ...   one campaign draft, waiting on your yes
  mimh -a <act> fans campaigns            each campaign and where its messages stand
  mimh -a <act> fans send CODE            after your yes: one message per fan, to their agent or by email
  mimh -a <act> fans settle CODE FAN sent|not-sent

The list is first-party: the artist's own capture page exports, or fans added by hand. A texting export
only counts for fans who also gave an email. It lives in acts/<slug>/fans/, beside act.json and outside
work/, so agents never read it.
Agents see counts by city and interest through read_records (view "fans"), with counts under 3 blurred.

House rules that hold here:
  - Only opted-in fans, and only for what they agreed to: shows, presales or merch. Email also needs a
    confirmed double opt-in. Phone numbers are never kept.
  - An opt-out is permanent. It keeps a hash of the email and agent link, and wins over any later import.
  - Under-18s are refused and can't be added again. The flag reaches UGC outreach too, and theirs reaches here.
  - A trigger writes ONE campaign: the exact text, the data for fans' agents, who it goes to and how many.
    Code writes it, never a model. It's signed from the artist's team, never as the artist.
  - Nothing goes out without the manager's yes on that exact campaign. Sending is off unless
    sources.fans.send is true. Each fan gets at most one message per campaign: agent-to-agent when the fan
    gave an agent, by email when the agent can't take it. An unclear send is held for a person's check.
  - Nobody on the act's do-not-contact list (rules.no_contact) gets a fan message.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
import time
import unicodedata
import uuid
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path

from .outreach import EMAIL_RE, address_key, poss
from .ticket_review import fingerprint

FOLDER = "fans"
CONSENTS = ("shows", "presales", "merch")
LABELS = {"shows": "show", "presales": "presale", "merch": "merch"}
KINDS = {"new_show": "shows", "presale": "presales", "merch_drop": "merch",
         "over_cap": "shows", "no_show_city": "shows", "low_interest": "shows"}
TYPES = {"new_show": "show_announcement", "presale": "presale", "merch_drop": "merch_drop",
         "over_cap": "show_demand", "no_show_city": "show_demand", "low_interest": "show_reminder"}
ALIASES = {"show": "new_show", "merch": "merch_drop", "drop": "merch_drop", "presales": "presale"}
DEFAULTS = {"send": False, "signup_url": "", "unsubscribe_url": "", "postal_address": "", "sign": "",
            "agent_url": "", "nearby": {}, "triggers": {}, "min_audience": 1, "per_minute": 20,
            "max_per_day": 300}
FINAL = ("sent", "sending", "declined")     # one message per fan per campaign
MAX_IMPORT = 10 * 1024 * 1024
MAX_ROWS = 100_000
SMALL = 3                                   # agents see counts under this as "under 3"
SHOW_ID = re.compile(r"s[a-f0-9]{5,8}")
CODE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
DIGEST = re.compile(r"[a-f0-9]{64}")


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def _today(act) -> str:
    from .records import local_day
    return local_day(act).isoformat()


def _line(value, name, limit=120) -> str:
    v = " ".join(str(value or "").split())
    if len(v) > limit:
        raise ValueError(f"Keep {name} under {limit} characters")
    return v


def _https(url: str) -> bool:
    from .bounty import _https as https
    return https(url)


def _iso(value, name) -> str:
    v = str(value or "").strip()
    try:
        if date.fromisoformat(v).isoformat() == v:
            return v
    except ValueError:
        pass
    raise ValueError(f"Use YYYY-MM-DD for {name}")


def _city_key(name) -> str:
    """'Montréal, QC' -> 'montreal'. The same as the tour desk's city_key, for when that desk isn't here."""
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", s.split(",")[0])


def _place(name) -> str:
    """How two city names are matched, here and on the tour desk: its city_key. A name with no Latin
    letters keeps its own spelling, so two such cities never match each other."""
    try:
        from .tour import city_key
    except ImportError:
        city_key = _city_key
    return city_key(name) or " ".join(str(name or "").split()).casefold()


def _letters(value) -> str:
    s = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def check_sign(act, sign, where="sources.fans.sign") -> str:
    """A sign-off that names the artist must also say team or management. Fans never hear from the artist."""
    sign = str(sign or "")
    name = _letters(act.act)
    named = (name and name in _letters(sign)) or act.act.casefold() in sign.casefold()
    if not sign.strip() or (named and not re.search(r"\b(team|management)\b", sign, re.I)):
        raise ValueError(f"Sign fan messages from the artist's team, not as the artist ({where})")
    return sign


# ---------------- settings ----------------

def settings(act) -> dict:
    """sources.fans in act.json. Nothing secret belongs there."""
    from .send import SECRET_WORDS
    raw = (act.sources or {}).get("fans") or {}
    if not isinstance(raw, dict):
        raise ValueError("sources.fans in act.json must be an object")
    leaked = sorted(k for k in raw if SECRET_WORDS.search(k))
    if leaked:
        raise ValueError(f"Take {leaked[0]!r} out of act.json. Keys and passwords never go in a settings file")
    cfg = {**DEFAULTS, **{k: v for k, v in raw.items() if k in DEFAULTS}}
    cfg["send"] = cfg["send"] is True
    for k in ("signup_url", "unsubscribe_url", "agent_url"):
        cfg[k] = str(cfg[k] or "").strip()
        if cfg[k] and not _https(cfg[k]):
            raise ValueError(f"sources.fans.{k} must be an https:// link")
    cfg["postal_address"] = _line(cfg["postal_address"], "the postal address", 200)
    cfg["sign"] = check_sign(act, _line(cfg["sign"], "the sign-off", 80) or f"{poss(act.act)} team")
    if not isinstance(cfg["nearby"], dict) or any(not isinstance(v, list) for v in cfg["nearby"].values()):
        raise ValueError('sources.fans.nearby maps a city to a list of cities, like {"Chicago": ["Evanston"]}')
    near = {}                                     # {city key: {nearby city key: the name as written}}
    for k, v in cfg["nearby"].items():
        names = near.setdefault(_place(_line(k, "a city", 80)), {})
        for c in v:
            c = _line(c, "a city", 80)
            if c:
                names.setdefault(_place(c), c)
    cfg["nearby"] = near
    if not isinstance(cfg["triggers"], dict) or set(cfg["triggers"]) - set(KINDS):
        raise ValueError(f"sources.fans.triggers turns these on or off: {', '.join(KINDS)}")
    cfg["triggers"] = {k: cfg["triggers"].get(k, True) is not False for k in KINDS}
    try:
        cfg["min_audience"] = max(1, int(cfg["min_audience"]))
        cfg["per_minute"] = min(600, max(1, int(cfg["per_minute"])))
        cfg["max_per_day"] = max(1, int(cfg["max_per_day"]))
    except (TypeError, ValueError):
        raise ValueError("sources.fans min_audience, per_minute and max_per_day must be numbers") from None
    return cfg


# ---------------- the store ----------------

def folder(act) -> Path:
    root = Path(act.root)
    f = root / FOLDER
    for p in (root, f, f / "campaigns"):
        if p.is_symlink():
            raise ValueError("The fans folder must not be a link")
    return f


def _read_json(path: Path, default, kind, what):
    if path.is_symlink():
        raise ValueError(f"fans/{path.name} must be a file, not a link")
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise ValueError(f"Check fans/{path.name}. It could not be read, so nothing was changed.") from err
    if not isinstance(data, kind):
        raise ValueError(f"Check fans/{path.name}. Expected {what}.")
    return data


def _suppressed(f: Path) -> dict:
    s = _read_json(f / "suppressed.json", {}, dict, "an object")
    for k in ("optout", "under18", "under18_handles"):
        if not isinstance(s.setdefault(k, {}), dict):
            raise ValueError("Check fans/suppressed.json. Expected opt-outs and flags.")
    return s


class _Book:
    def __init__(self, act, f: Path):
        self.act, self.folder = act, f
        self.fans = _read_json(f / "fans.json", [], list, "a list of fans")
        if any(not isinstance(x, dict) or not isinstance(x.get("id"), str) for x in self.fans):
            raise ValueError("Check fans/fans.json. Each fan needs an ID.")
        self.supp = _suppressed(f)
        self._before = fingerprint([self.fans, self.supp])

    def save(self):
        from .exports import write_private
        if fingerprint([self.fans, self.supp]) != self._before:
            write_private(self.folder / "suppressed.json", json.dumps(self.supp, indent=1) + "\n")
            write_private(self.folder / "fans.json", json.dumps(self.fans, indent=1, ensure_ascii=False) + "\n")
            self._before = fingerprint([self.fans, self.supp])

    def by_id(self, fid):
        return next((x for x in self.fans if x["id"] == fid), None)

    def campaign(self, code):
        p = self.folder / "campaigns" / f"{code}.json"
        c = _read_json(p, None, dict, "a campaign")
        if c is None:
            raise KeyError(f"no fan campaign {code!r} in fans/campaigns")
        return c

    def save_campaign(self, c):
        from .exports import write_private
        write_private(self.folder / "campaigns" / f"{c['code']}.json", json.dumps(c, indent=1, ensure_ascii=False) + "\n")


@contextmanager
def _locked(act):
    """One writer at a time, across processes. Opt-outs made during a send are seen by its next message."""
    f = folder(act)
    (f / "campaigns").mkdir(mode=0o700, parents=True, exist_ok=True)
    f.chmod(0o700)
    with closing(sqlite3.connect(f / ".lock.sqlite3", timeout=30)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        book = _Book(act, f)
        yield book
        book.save()


def _agent_key(url: str) -> str:
    return hashlib.sha256(("agent:" + url).encode()).hexdigest()


def _keys(fan: dict) -> set:
    return ({address_key(fan["email"])} if fan.get("email") else set()) | (
        {_agent_key(fan["agent"])} if fan.get("agent") else set())


def _blocked(book, keys, handle="", flags=None) -> str:
    """Why this person can't be on the list: an opt-out, or an under-18 flag here, in UGC outreach or in
    the fan page tracker (flags is outreach.under18_flags)."""
    if any(k in book.supp["optout"] for k in keys):
        return "opted out"
    if any(k in book.supp["under18"] for k in keys) or (handle and handle in book.supp["under18_handles"]):
        return "under 18"
    if flags is not None:
        handles, hashed = flags
        if (handle and handle in handles) or any(k in hashed for k in keys):
            return "under 18"
    return ""


def _no_contact(act, fan) -> bool:
    """The fan's email or agent link is on the act's do-not-contact list (rules.no_contact)."""
    return any(act.no_contact(v) for v in (fan.get("email"), fan.get("agent")) if v)


def under18_keys(act) -> tuple:
    """(handles, address hashes) flagged under 18 here, for UGC outreach. Read without the lock: every
    write replaces the file whole."""
    if not act.root:
        return set(), set()
    s = _suppressed(folder(act))
    return set(s["under18_handles"]), set(s["under18"])


def _handle(value) -> str:
    h = str(value or "").strip().lstrip("@").lower()
    if not h:
        return ""
    if not re.fullmatch(r"[\w.\-]{1,60}", h):
        raise ValueError(f"{value!r} is not a handle")
    return "@" + h


def _city(value) -> str:
    c = _line(value, "the city", 80)
    return c.title() if c and (c.islower() or c.isupper()) else c


def _email(value) -> str:
    e = str(value or "").strip()
    if e and (len(e) > 254 or not EMAIL_RE.fullmatch(e)):
        raise ValueError(f"{e[:60]!r} is not one email address")
    return e


def _consents(value) -> list:
    """'shows; presales' → ['presales', 'shows']. Yes, all, news or updates mean all three."""
    out = set()
    for tok in re.split(r"[;,|/]+", str(value or "").lower()):
        t = tok.strip()
        if not t:
            continue
        if re.fullmatch(r"all|everything|yes|y|true|1|news|updates?|newsletter|opted[ -]?in|subscribed", t):
            out |= set(CONSENTS)
        if re.search(r"pre-?sale", t):
            out.add("presales")
        elif re.search(r"show|tour|ticket|concert|live", t):
            out.add("shows")
        if re.search(r"merch|store|shop|drop", t):
            out.add("merch")
    return sorted(out)


def _upsert(book, row: dict, today: str, flags) -> str:
    """Add a fan or update the one with the same email or agent link. Returns added, updated, or why not."""
    keys = _keys(row)
    if not keys:
        return "no email or agent link"
    why = _blocked(book, keys, row.get("handle", ""), flags)
    if why:
        return why
    hits = [x for x in book.fans if _keys(x) & keys]
    if len(hits) > 1:
        return "matches two different fans"
    if not hits and not row.get("consent"):
        return "no consent"
    fan = hits[0] if hits else None
    if fan is None:
        fid = f"f{uuid.uuid4().hex[:8]}"
        while book.by_id(fid):
            fid = f"f{uuid.uuid4().hex[:8]}"
        fan = {"id": fid, "joined": {"source": row["via"], "date": row.get("consent_date") or today},
               "consent": {"kinds": [], "date": "", "source": ""}, "interests": []}
        book.fans.append(fan)
    for k in ("name", "handle", "city", "country"):
        if row.get(k):
            fan[k] = row[k]
    fan["interests"] = sorted(set(fan.get("interests") or []) | set(row.get("interests") or []))[:20]
    if row.get("email") and row["email"].casefold() != (fan.get("email") or "").casefold():
        fan.update(email=row["email"], email_source=row["via"], email_confirmed="")
    if row.get("email") and row.get("confirmed") and not fan.get("email_confirmed"):
        fan["email_confirmed"] = row["confirmed"]
    if row.get("agent") and row["agent"] != fan.get("agent"):
        fan.update(agent=row["agent"], agent_added=today)
    when = row.get("consent_date") or today
    if row.get("consent") and when >= (fan["consent"].get("date") or ""):
        fan["consent"] = {"kinds": row["consent"], "date": when, "source": row["via"]}
    fan["updated"] = today
    return "updated" if hits else "added"


def _flag(book, keys, handle, today, kind):
    for k in keys:
        book.supp[kind].setdefault(k, today)
    if kind == "under18" and handle:
        book.supp["under18_handles"].setdefault(handle, today)
    book.fans = [x for x in book.fans if not (_keys(x) & keys) and not (handle and x.get("handle") == handle)]


# ---------------- import and add ----------------

FIELDS = (("phone", r"phone|mobile|\bcell|\bsms\b|\btext"),      # texts aren't email or agent consent: ignored
          ("minor", r"under ?18|\bminor\b"), ("dob", r"birth|\bdob\b|bday"), ("age", r"^age\b"),
          ("ignored", r"confirm.*\b(sent|requested|request|pending)\b|\b(sent|requested|request|pending)\b.*confirm"),
          ("confirmed", r"confirm|double|verified"),
          ("status", r"^status$|unsubscri|opted? ?out|^subscribed\??$"),
          ("consent_date", r"(consent|opt(ed)?[ _-]?in|subscri\w*|sign(ed)?[ _-]?up|joined|created)[ _-]?(date|at|on|time)$"
                           r"|^(signed[ _-]?up|joined|created|date)$"),
          ("consent", r"consent|opt(ed)?[ _-]?in|\blists?\b|topics?|subscriptions?|updates"
                      r"|accepts? (email )?marketing|email marketing"),          # Shopify: Accepts Email Marketing
          ("agent", r"\bagent\b|a2a"), ("email", r"e-?mail"),
          ("handle", r"handle|user ?name|instagram|tiktok"), ("name", r"name"),
          ("city", r"\bcity\b|town"), ("location", r"location|metro|market|region"), ("country", r"country"),
          ("interests", r"interest|\btags?\b|favou?rite|genre"))


def _columns(header: list) -> dict:
    cols = {}
    for i, h in enumerate(header):
        h = " ".join(h.strip().lower().replace("_", " ").split())
        for name, pat in FIELDS:
            if re.search(pat, h):
                cols.setdefault(name, i)
                cols.setdefault("_header_" + name, h)
                break
    return cols


def _truthy(v) -> bool:
    return str(v or "").strip().lower() in ("y", "yes", "true", "1", "x", "confirmed", "verified", "double opt-in")


def _opted_out(value: str, header: str) -> bool:
    """A status cell that says the fan left: "unsubscribed", true under an Unsubscribed column, no under Subscribed."""
    v = value.strip().lower()
    if re.search(r"unsub|opt(ed)?[ -]?out", header):
        return _truthy(v) or bool(_a_date(v))
    if re.match(r"subscribed", header):
        return v in ("no", "n", "false", "0")
    return bool(re.search(r"unsub|opt(ed)?[ -]?out|\bstop|complain", v))


def _a_date(v) -> str:
    """A date from an export cell: 2026-11-02, 2026-11-02T10:00:00Z or 11/02/2026."""
    s = str(v or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s) or None
    if m:
        y, mo, d = m.groups()
    else:
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
        if not m:
            return ""
        mo, d, y = m.groups()
    try:
        return date(int(y), int(mo), int(d)).isoformat()
    except ValueError:
        return ""


BLANK = ("-", "n/a", "na", "none", "null")       # an age cell left blank in other words
CONFIRMED_DATE = r"\bconfirmed\b|\bverified\b|double[ _-]?opt|confirmation (date|time)"   # a date here is the confirmation


def _said_no(value) -> str:
    """A consent cell that says no. "unsubscribed" (or opted out, STOP) is a permanent opt-out; "no", "false"
    or "not subscribed" withdraws consent. Anything else is ""."""
    v = " ".join(str(value or "").lower().replace("_", " ").split())
    if re.search(r"unsub|opt(ed)?[ -]?out|\bstop\b", v):
        return "unsubscribed"
    if re.fullmatch(r"no|n|false|0|none|declined?|revoked|withdrawn|no consent|(not|never|non)[ -]?(subscribed|opted[ -]?in)", v):
        return "no"
    return ""


def _years(born: date, t: date) -> int:
    return t.year - born.year - ((t.month, t.day) < (born.month, born.day))


def _verdict(ages) -> str:
    """"minor" when every reading is under 18, "" when none is, "unclear" otherwise or with no reading."""
    ages = list(ages)
    if not ages:
        return "unclear"
    if all(a < 18 for a in ages):
        return "minor"
    return "" if all(a >= 18 for a in ages) else "unclear"


def _born(value: str, t: date) -> str:
    """A birth date or birth year: 2011, 2011-03-14, 14.03.2011, 03/14/2011, 14/03/2011, March 14, 2011."""
    s = " ".join(value.split())
    if re.fullmatch(r"\d{4}", s):
        y = int(s)
        return _verdict([t.year - y - 1, t.year - y]) if 1900 <= y <= t.year else "unclear"
    days = []
    m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:$|[T ])", s)
    if m:
        days.append(tuple(int(x) for x in m.groups()))
    m = re.fullmatch(r"(\d{1,2})([-/.])(\d{1,2})\2(\d{4})", s)
    if m:
        a, sep, b, y = int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))
        days += [(y, b, a)] if sep == "." else [(y, a, b), (y, b, a)]     # 14.03.2011 is day first
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
        try:
            d = datetime.strptime(s, fmt).date()
            days.append((d.year, d.month, d.day))
        except ValueError:
            pass
    ages = []
    for y, mo, d in days:
        try:
            b = date(y, mo, d)
        except ValueError:
            continue
        if b <= t:
            ages.append(_years(b, t))
    return _verdict(ages)


def _age_text(value: str, t: date) -> str:
    """An age cell: 16, "16 yrs", "13-17", "18+", "under 18", or a birth year or date written there."""
    s = " ".join(value.lower().split())
    m = re.fullmatch(r"(\d{1,3}) ?(y|yo|y/o|yrs?|years?|years? old)?\.?", s)
    if m:
        n = int(m.group(1))
        return _verdict([n]) if n <= 120 else "unclear"
    m = re.fullmatch(r"(\d{1,3}) ?(?:-|–|—|to) ?(\d{1,3})(?: ?(?:yrs?|years?))?", s)
    if m:
        return _verdict(range(min(map(int, m.groups())), max(map(int, m.groups())) + 1))
    m = re.fullmatch(r"(\d{1,3}) ?\+|(?:over|above) (\d{1,3})", s)
    if m:
        return "" if int(m.group(1) or m.group(2)) >= 18 else "unclear"
    m = re.fullmatch(r"(?:under|below|<) ?(\d{1,3})", s)
    if m:
        return "minor" if int(m.group(1)) <= 18 else "unclear"
    return _born(value, t)


def _age(cell, cols, today: str) -> str:
    """"minor" (refused), "" (an adult, or no age given) or "unclear" (an age or birth cell we can't read)."""
    if "minor" in cols and _truthy(cell("minor")):
        return "minor"
    t = date.fromisoformat(today)
    age, dob = (v if v.lower() not in BLANK else "" for v in (cell("age"), cell("dob")))
    said = ([_age_text(age, t)] if age else []) + ([_born(dob, t)] if dob else [])
    return "minor" if "minor" in said else ("unclear" if "unclear" in said else "")


def import_csv(act, text: str, source: str, *, consent: str = "", double_opt_in: bool = False) -> dict:
    """A sign-up export from the artist's own capture page or texting community. Rows marked unsubscribed
    become permanent opt-outs. Under-18 rows are flagged and dropped. Phone numbers are never kept."""
    from .outreach import under18_flags
    source = _line(source, "the source", 120)
    if not source:
        raise ValueError("Name the export with --source, like \"capture page export 2026-12-16\"")
    if len(text) > MAX_IMPORT:
        raise ValueError("Split exports over 10 MB")
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    if len(rows) > MAX_ROWS + 1:
        raise ValueError(f"Split exports over {MAX_ROWS:,} rows")
    if not rows:
        return {"added": 0, "updated": 0, "withdrawn": 0, "opted_out": 0, "under18": 0, "skipped": {}}
    cols = _columns(rows[0])
    if "email" not in cols and "agent" not in cols:
        raise ValueError("No email or agent column in that export")
    default = _consents(consent)
    if consent and not default:
        raise ValueError("--consent takes shows, presales, merch or all")
    if "consent" in cols:
        default = []                    # the export's own consent column decides, never --consent
    dated = bool(re.search(CONFIRMED_DATE, cols.get("_header_confirmed", "")))
    today = _today(act)
    flags = under18_flags(act)
    out = {"added": 0, "updated": 0, "withdrawn": 0, "opted_out": 0, "under18": 0, "skipped": {}}

    def skip(why):
        out["skipped"][why] = out["skipped"].get(why, 0) + 1

    with _locked(act) as book:
        for r in rows[1:]:
            def cell(k, r=r):
                i = cols.get(k)
                return r[i].strip() if i is not None and i < len(r) else ""
            if not any(c.strip() for c in r):
                continue
            try:
                email = _email(cell("email"))
            except ValueError:
                email = ""
            agent = ""
            if cell("agent"):
                from .a2a import endpoint
                try:
                    agent = endpoint(cell("agent"))
                except ValueError:
                    skip("agent link left out (not a public https link); the rest of the row was read")
            try:
                handle = _handle(cell("handle"))
            except ValueError:
                handle = ""
            keys = _keys({"email": email, "agent": agent})
            status = cell("status").lower()
            if status and _opted_out(status, cols.get("_header_status", "")):
                if keys:
                    _flag(book, keys, "", today, "optout")
                    out["opted_out"] += 1
                continue
            if re.search(r"bounce|clean|invalid", status):
                skip("bounced or invalid address")
                continue
            age = _age(cell, cols, today)
            if age == "minor":
                _flag(book, keys, handle, today, "under18")
                out["under18"] += 1
                continue
            if age == "unclear":
                skip("age or birth date can't be read, so the row was left out")
                continue
            said = _said_no(cell("consent"))
            if said == "unsubscribed":                 # an explicit unsubscribe: a permanent opt-out
                if keys:
                    _flag(book, keys, "", today, "optout")
                    out["opted_out"] += 1
                continue
            if said == "no":                           # consent withdrawn: kept off every campaign
                hits = [x for x in book.fans if _keys(x) & keys] if keys else []
                when = _a_date(cell("consent_date")) or today
                for x in hits:
                    x["consent"] = {"kinds": [], "date": max(when, (x.get("consent") or {}).get("date") or ""),
                                    "source": source}
                    x["updated"] = today
                out["withdrawn"] += len(hits)
                if not hits:
                    skip("no consent")
                continue
            try:
                loc = cell("location").split(",")[0] if cell("location") else ""
                confirmed = ""
                v = cell("confirmed")
                if email and (double_opt_in or _truthy(v) or (dated and _a_date(v))):
                    confirmed = (_a_date(v) if dated else "") or _a_date(cell("consent_date")) or today
                row = {"email": email, "agent": agent, "handle": handle,
                       "name": _line(cell("name"), "a name", 80), "city": _city(cell("city") or loc),
                       "country": _line(cell("country"), "a country", 60),
                       "interests": [t for t in (_line(x, "an interest", 40).lower()
                                                 for x in re.split(r"[;,|]", cell("interests"))) if t][:20],
                       "consent": _consents(cell("consent")) if cell("consent") else default,
                       "consent_date": _a_date(cell("consent_date")), "confirmed": confirmed, "via": source}
            except ValueError as exc:                  # one bad cell never stops the rest of the export
                skip(f"{exc}, so the row was left out")
                continue
            res = _upsert(book, row, today, flags)
            if res in ("added", "updated"):
                out[res] += 1
            else:
                skip(res)
    return out


def add_fan(act, *, name="", handle="", city="", country="", interests="", email="", email_source="",
            consent="", confirmed=False, agent="") -> dict:
    """One fan by hand, or an update to one: a new agent link, a confirmed email. Returns the fan."""
    from .a2a import endpoint
    from .outreach import under18_flags
    email = _email(email)
    if email and not _line(email_source, "the source"):
        raise ValueError("An email needs --email-source: where the fan gave it. Never a guess.")
    kinds = _consents(consent)
    if consent and not kinds:
        raise ValueError("--consent takes shows, presales, merch or all")
    today = _today(act)
    row = {"email": email, "agent": endpoint(agent) if agent else "", "handle": _handle(handle),
           "name": _line(name, "the name", 80), "city": _city(city), "country": _line(country, "the country", 60),
           "interests": [t.strip().lower() for t in re.split(r"[;,|]", interests or "") if t.strip()][:20],
           "consent": kinds, "consent_date": today, "confirmed": today if (email and confirmed) else "",
           "via": _line(email_source, "the source") or "added by hand"}
    with _locked(act) as book:
        res = _upsert(book, row, today, under18_flags(act))
        if res not in ("added", "updated"):
            raise ValueError({"no consent": "Say what they opted into with --consent shows, presales, merch or all",
                              "opted out": "That fan opted out. An opt-out is permanent",
                              "under 18": "Flagged under 18. They can't be added"}.get(res, f"Not added: {res}"))
        return dict(next(x for x in book.fans if _keys(x) & _keys(row)))


def _find(book, who: str) -> tuple:
    """Fans matching an ID, email, agent link or @handle, and the hash keys `who` names by itself."""
    w = str(who or "").strip()
    if not w:
        raise ValueError("Name the fan: an email, agent link, @handle or fan ID")
    if re.fullmatch(r"f[a-f0-9]{8}", w):
        return [x for x in book.fans if x["id"] == w], set(), ""
    if "://" in w:
        from .a2a import endpoint
        url = endpoint(w)
        return [x for x in book.fans if x.get("agent") == url], {_agent_key(url)}, ""
    if "@" in w.lstrip("@"):
        e = _email(w)
        return [x for x in book.fans if (x.get("email") or "").casefold() == e.casefold()], {address_key(e)}, ""
    h = _handle(w)
    return [x for x in book.fans if x.get("handle") == h], set(), h


def optout(act, who: str) -> dict:
    """Permanent. The fan is removed; a hash of their email and agent link stays so no import brings them back."""
    with _locked(act) as book:
        hits, keys, _ = _find(book, who)
        for x in hits:
            keys |= _keys(x)
        if not keys:
            raise KeyError(f"No fan matches {who!r}. Give their email, agent link, @handle or fan ID")
        _flag(book, keys, "", _today(act), "optout")
        return {"removed": len(hits), "keys": len(keys)}


def flag_under18(act, who: str) -> dict:
    """The fan is removed and refused from then on, here and in UGC outreach. Only hashes and the handle stay."""
    with _locked(act) as book:
        hits, keys, handle = _find(book, who)
        for x in hits:
            keys |= _keys(x)
            handle = handle or x.get("handle", "")
        if not keys and not handle:
            raise KeyError(f"No fan matches {who!r}. Give their email, agent link, @handle or fan ID")
        _flag(book, keys, handle, _today(act), "under18")
        return {"removed": len(hits)}


def fans(act) -> list:
    """Every fan on the list. Read without the lock (writes replace the file whole), so a look changes nothing."""
    rows = _read_json(folder(act) / "fans.json", [], list, "a list of fans")
    if any(not isinstance(x, dict) or not isinstance(x.get("id"), str) for x in rows):
        raise ValueError("Check fans/fans.json. Each fan needs an ID.")
    return rows


# ---------------- counts ----------------

def reach(fan: dict) -> str:
    if fan.get("agent"):
        return "agent"
    return "email" if fan.get("email") and fan.get("email_confirmed") else "unconfirmed"


def stats(act) -> dict:
    """Counts only, of fans opted into something: by city, interest, consent and how each fan is reached."""
    rows = [x for x in fans(act) if (x.get("consent") or {}).get("kinds")]     # withdrawn fans aren't counted
    out = {"fans": len(rows), "reach": {"agent": 0, "email": 0, "unconfirmed": 0}, "cities": {}, "interests": {},
           "consent": {k: 0 for k in CONSENTS}}
    for x in rows:
        out["reach"][reach(x)] += 1
        city = x.get("city") or "Unknown"
        out["cities"][city] = out["cities"].get(city, 0) + 1
        for t in x.get("interests") or []:
            out["interests"][t] = out["interests"].get(t, 0) + 1
        for k in (x.get("consent") or {}).get("kinds") or []:
            out["consent"][k] = out["consent"].get(k, 0) + 1
    for k in ("cities", "interests"):
        out[k] = dict(sorted(out[k].items(), key=lambda kv: (-kv[1], kv[0])))
    return out


def by_city(act) -> dict:
    """{city: fans}, most first, for the tour desk's demand map. Only show demand counts: a fan with a city,
    opted into show news and reachable by their agent or a confirmed email."""
    out = {}
    for x in fans(act):
        if x.get("city") and "shows" in ((x.get("consent") or {}).get("kinds") or []) and reach(x) != "unconfirmed":
            out[x["city"]] = out.get(x["city"], 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


CONTACT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"                 # an email
                     r"|(?:https?://|www\.)\S+"                       # a link
                     r"|\b[\w-]+(?:\.[\w-]+)*\.[a-z]{2,24}\b\S*"      # a bare site name
                     r"|(?<![\w@])@[\w.]+"                            # a handle
                     r"|\+?\d[\d ().-]{6,}\d", re.I)                  # a phone number


def _shown(name) -> str:
    """A city or interest as an agent sees it: anything like an email, link, handle or phone number taken out."""
    return " ".join(CONTACT.sub(" ", str(name)).split())[:60]


def _blur(n):
    return n if n >= SMALL else f"under {SMALL}"


def _fold(counts: dict) -> dict:
    """Names with fewer than 3 fans are counted together as "other", so no one fan's free text reaches an agent."""
    named = {}
    for k, n in counts.items():
        k = _shown(k)
        named[k] = named.get(k, 0) + n
    out = {k: n for k, n in named.items() if k and n >= SMALL}
    other = sum(n for k, n in named.items() if not k or n < SMALL)
    if other:
        out["other"] = _blur(other)
    return out


def agent_view(act) -> dict:
    """What an agent may read: counts by city, interest and consent. Under 3 shows as "under 3", and a city or
    interest with under 3 fans is folded into "other"."""
    s = stats(act)
    return {"fans": _blur(s["fans"]), "reach": {k: _blur(v) for k, v in s["reach"].items()},
            "consent": {k: _blur(v) for k, v in s["consent"].items()},
            "cities": _fold(s["cities"]), "interests": _fold(s["interests"]),
            "note": "Counts of opted-in fans only. Cities and interests with under 3 fans are counted together "
                    "as \"other\". No names, emails or agent links."}


# ---------------- triggers: a signal becomes one campaign draft ----------------

def _signal(act, raw) -> dict:
    """A trigger's input, checked: a show, presale, merch drop, or a tour demand signal."""
    if not isinstance(raw, dict):
        raise ValueError("A signal is an object with a kind")
    kind = str(raw.get("kind") or "").strip().lower().replace("-", "_")
    kind = ALIASES.get(kind, kind)
    if kind not in KINDS:
        raise ValueError(f"Unknown signal {kind!r}. Use one of {', '.join(KINDS)}")
    s = {"kind": kind}
    show = str(raw.get("show") or "").strip()
    if SHOW_ID.fullmatch(show):
        from .desks import shows
        hit = next((r for r in shows(act) if r["id"] == show), None)
        if hit:
            s.update(show=show, city=hit["city"], date=hit["date"], venue=hit.get("venue") or "",
                     tickets_url=hit.get("tickets") or "")
    for k, limit in (("city", 80), ("venue", 120), ("item", 120), ("starts", 40), ("interest", 40)):
        if raw.get(k) not in (None, ""):
            s[k] = _line(raw[k], k, limit)
    if s.get("city"):
        s["city"] = _city(s["city"])
    if raw.get("date"):
        s["date"] = _iso(raw["date"], "the date")
    for k, alt in (("tickets_url", "tickets"), ("url", "")):
        v = str(raw.get(k) or (raw.get(alt) if alt else "") or "").strip()
        if v:
            if not _https(v):
                raise ValueError(f"{k.replace('_', ' ')} must be an https:// link")
            s[k] = v
    figure = str(raw.get("figure") or "").strip().lower()
    if figure in ("rsvps", "signups"):
        s["figure"] = figure
    elif raw.get("rsvps") not in (None, ""):
        s["figure"] = "rsvps"
    code = str(raw.get("presale_code") or raw.get("code") or "").strip()
    if code:
        if not CODE_RE.fullmatch(code):
            raise ValueError("A presale code is letters, numbers, - or _, up to 40")
        s["presale_code"] = code
    if kind != "merch_drop" and not s.get("city"):
        raise ValueError(f"A {kind.replace('_', ' ')} signal needs a city")
    if kind in ("new_show", "presale") and not s.get("date"):
        raise ValueError("A show or presale needs its date")
    if kind == "presale" and not s.get("tickets_url"):
        raise ValueError("A presale needs the ticket link")
    if kind == "merch_drop" and not (s.get("item") and s.get("url")):
        raise ValueError("A merch drop needs the item and its https link")
    return s


def _audience(book, cfg, s, flags) -> list:
    need = KINDS[s["kind"]]
    cities = None
    if s["kind"] != "merch_drop":
        key = _place(s["city"])
        cities = {key} | set(cfg["nearby"].get(key, {}))
    out = []
    for x in book.fans:
        if _blocked(book, _keys(x), x.get("handle", ""), flags) or _no_contact(book.act, x):
            continue
        if need not in ((x.get("consent") or {}).get("kinds") or []):
            continue
        if cities is not None and (not x.get("city") or _place(x["city"]) not in cities):
            continue
        if s.get("interest") and s["interest"].lower() not in (x.get("interests") or []):
            continue
        channel = reach(x)
        if channel != "unconfirmed":
            out.append([x["id"], channel])
    return out


def _when(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a %b} {d.day}"


def compose(act, cfg, s) -> tuple:
    """(title, body, agent_text, email_body, data). Code writes every word; a model never does."""
    a, k = act.act, s["kind"]
    city, at = s.get("city", ""), f" at {s['venue']}" if s.get("venue") else ""
    on = f" on {_when(s['date'])}" if s.get("date") else ""
    tix = f" Tickets: {s['tickets_url']}" if s.get("tickets_url") else ""
    if k == "new_show":
        title, text = f"{a} in {city}, {_when(s['date'])}", f"{a} plays{at} in {city}{on}.{tix}"
    elif k == "presale":
        starts = f" starts {s['starts']}" if s.get("starts") else " is open"
        code = f" Code: {s['presale_code']}." if s.get("presale_code") else ""
        title, text = f"Presale: {a} in {city}", f"The presale for {a}{at} in {city}{on}{starts}.{code}{tix}"
    elif k == "merch_drop":
        out = f" {_when(s['date'])}" if s.get("date") else " now"
        title, text = f"New from {a}: {s['item']}", f"{s['item']} is out{out}. Shop: {s['url']}"
    elif k == "over_cap":
        title = f"{a} in {city}"
        did = {"rsvps": "RSVPed", "signups": "signed up"}.get(s.get("figure", ""))
        lead = f"More of you in {city} {did} for {a}{at}{on}" if did else f"More fans in {city} want to see {a}{at}{on}"
        text = f"{lead} than the room holds. We're looking at options and will share any news with you here."
    elif k == "no_show_city":
        if not cfg["signup_url"]:
            raise ValueError("A no-show-city message points fans to sign up: set sources.fans.signup_url")
        title = f"{a} and {city}"
        text = (f"There's no {a} show in {city} yet. If you'd go, add your city at {cfg['signup_url']} so the "
                "team can count you.")
    else:
        title = f"{a} in {city}" + (f", {_when(s['date'])}" if s.get("date") else "")
        text = f"{a} plays{at} in {city}{on}. Tickets are still available.{tix}"
    body = f"{text}\n\n— {cfg['sign']}"
    need = KINDS[k]
    signup, unsub = cfg["signup_url"], cfg["unsubscribe_url"]
    stop = unsub or signup
    agent_text = body + (f"\n\nTo stop these, unsubscribe at {stop}." if stop else "")
    footer = [f"You're getting this because you signed up for {a} {LABELS[need]} news"
              + (f" at {signup}" if signup else "") + ".",
              f"To stop, unsubscribe at {unsub}." if unsub else "To stop, reply and we'll take you off the list."]
    if cfg["postal_address"]:
        footer.append(cfg["postal_address"])
    email_body = body + "\n\n--\n" + "\n".join(footer)
    data = {"type": TYPES[k], "artist": a, "from": cfg["sign"], "consent": need, **{
        x: s[x] for x in ("city", "date", "venue", "tickets_url", "presale_code", "starts", "item", "url")
        if s.get(x)}}
    if k in ("over_cap", "no_show_city"):
        data["signal"] = k
    if stop:
        data["unsubscribe"] = stop
    return title, body, agent_text, email_body, data


def check_campaign(act, row) -> list:
    """The approval check for a fan campaign: its shape, then the house rules on every word sent."""
    for k in ("title", "body", "agent_text", "email_body", "audience", "campaign"):
        if not isinstance(row.get(k), str):
            raise ValueError("A fan campaign needs its title, text, audience and campaign")
    if not row["title"].strip() or re.search(r"[\r\n\x00]", row["title"]) or not row["body"].strip():
        raise ValueError("Provide a single-line title and a nonempty message")
    if not (row["agent_text"].startswith(row["body"]) and row["email_body"].startswith(row["body"])):
        raise ValueError("The agent and email versions must carry the same message")
    data, counts = row.get("data"), row.get("counts")
    if not isinstance(data, dict) or data.get("type") not in TYPES.values():
        raise ValueError("A fan campaign needs its structured data")
    check_sign(act, data.get("from") if isinstance(data.get("from"), str) else "", "the campaign's sign-off")
    if (not isinstance(counts, dict) or any(type(counts.get(k)) is not int for k in ("fans", "agent", "email"))
            or not DIGEST.fullmatch(str(row.get("audience_sha256") or ""))):
        raise ValueError("A fan campaign needs its recipient counts and audience digest")
    values = " ".join(str(v) for v in data.values())
    problems = act.lint("\n".join([row["title"], row["agent_text"], row["email_body"], values]), kind="reply")
    blocks = [p for p in problems if p.startswith("BLOCK")]
    if blocks:
        raise ValueError("Blocked by the house rules: " + "; ".join(b[7:] for b in blocks))
    return problems


def draft(act, signal, *, source="manager") -> dict:
    """One signal becomes one campaign draft for the manager's yes. The same signal again finds the same one."""
    from .outreach import under18_flags
    from .store import LocalStore
    cfg = settings(act)
    s = _signal(act, signal)
    label = s["kind"].replace("_", " ") + (f" · {s['city']}" if s.get("city") else f" · {s.get('item')}")
    if not cfg["triggers"][s["kind"]]:
        return {"status": "skipped", "signal": label, "why": f"{s['kind']} is off in sources.fans.triggers"}
    key = fingerprint(["fans", s["kind"], _place(s.get("city", "")), s.get("date", ""), s.get("venue", "").casefold(),
                       s.get("item", "").casefold(), s.get("interest", ""),
                       *(s.get(x, "") for x in ("presale_code", "tickets_url", "starts", "url"))])[:16]
    near = sorted(cfg["nearby"].get(_place(s["city"]), {}).values()) if s.get("city") else []
    where = (f" in {s['city']}" + (f" or nearby ({', '.join(near)})" if near else "")) if s.get("city") else ""
    with _locked(act) as book:
        people = _audience(book, cfg, s, under18_flags(act))
        n_agent = sum(1 for _, c in people if c == "agent")
        n_email = len(people) - n_agent
        if len(people) < cfg["min_audience"]:
            return {"status": "skipped", "signal": label,
                    "why": f"{len(people)} reachable fans{where} opted into {LABELS[KINDS[s['kind']]]} news"
                           + (f"; the minimum is {cfg['min_audience']}" if people else "")}
        if n_email and not cfg["postal_address"]:
            raise ValueError("Set sources.fans.postal_address. Every marketing email carries a mailing address")
        if n_agent and not (cfg["unsubscribe_url"] or cfg["signup_url"]):
            raise ValueError("Set sources.fans.unsubscribe_url or signup_url so a fan's agent can opt out")
        title, body, agent_text, email_body, data = compose(act, cfg, s)
        audience = (f"Fans{where} who opted into {LABELS[KINDS[s['kind']]]} news"
                    + (f" and like {s['interest']}" if s.get("interest") else ""))
        payload = {"title": title, "body": body, "agent_text": agent_text, "email_body": email_body, "data": data,
                   "audience": audience, "counts": {"fans": len(people), "agent": n_agent, "email": n_email},
                   "audience_sha256": fingerprint(sorted(fid for fid, _ in people)), "campaign": key,
                   "trigger": s["kind"], "source": f"fans: {_line(source, 'the source', 80) or 'manager'}"}
        row, added = LocalStore(act.home, act).queue_fan_campaign(run_id=f"fans-{key}", payload=payload)
        path = book.folder / "campaigns" / f"{row['id']}.json"
        if added or not path.exists():
            book.save_campaign({"code": row["id"], "campaign": key, "signal": s, "created": _now(),
                                "recipients": people, "sends": {}})
    return {"status": "queued" if added else "exists", "signal": label, "code": row["id"], "title": row["title"],
            "approval": row["status"], "counts": row["counts"], "audience": row["audience"]}


def demand_signals(act) -> list:
    """The tour desk's demand signals, when that desk is installed."""
    try:
        from . import tour
        return list(tour.demand_signals(act))
    except (ImportError, AttributeError):
        raise ValueError("No tour desk here to read demand from. Pass --signals FILE, a JSON list of signals") from None


def draft_all(act, signals, *, source="manager") -> list:
    """Each signal in a list becomes its own campaign, or says why not."""
    if not isinstance(signals, list):
        raise ValueError("Signals come as a JSON list")
    out = []
    for raw in signals:
        try:
            out.append(draft(act, raw, source=source))
        except (ValueError, KeyError) as exc:
            kind = raw.get("kind") if isinstance(raw, dict) else "?"
            out.append({"status": "skipped", "signal": str(kind), "why": str(exc)})
    return out


# ---------------- sending, after the yes ----------------

def _sent_today(f: Path, day: str) -> int:
    n = 0
    for p in (f / "campaigns").glob("*.json"):
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        n += sum(1 for d in (c.get("sends") or {}).values() if d.get("day") == day and d.get("status") in FINAL)
    return n


def _ineligible(book, fan, need, flags) -> str:
    if not fan:
        return "no longer on the list (opted out or removed)"
    why = _blocked(book, _keys(fan), fan.get("handle", ""), flags)
    if why:
        return why
    if _no_contact(book.act, fan):
        return "on the do-not-contact list (rules.no_contact)"
    if need not in ((fan.get("consent") or {}).get("kinds") or []):
        return f"no longer opted into {LABELS[need]} news"
    if reach(fan) == "unconfirmed":
        return "no agent and no confirmed email"
    return ""


class _Mail:
    """The email path `send` uses: sources.email for the server, the password from the environment or Keychain."""

    def __init__(self, act):
        self.act, self.cfg, self.secret, self.error = act, None, "", ""

    def ready(self) -> bool:
        if self.cfg or self.error:
            return not self.error
        from . import send as mail
        try:
            cfg = mail.config(self.act, "email")
            if not EMAIL_RE.fullmatch(cfg["from"]) or not cfg["host"] or not cfg["user"]:
                raise ValueError("email isn't set up: sources.email needs from, host and user")
            self.secret, self.cfg = mail.smtp_password(cfg["user"]), cfg
        except (ValueError, PermissionError) as exc:
            self.error = str(exc)[:200]
        return not self.error

    def send(self, code, fan, msg) -> dict:
        from email.message import EmailMessage
        from email.utils import formataddr, formatdate
        from . import send as mail
        m = EmailMessage()
        m["From"] = formataddr((msg["data"]["from"], self.cfg["from"]))      # as approved, never a later setting
        m["To"] = fan["email"]
        m["Subject"] = msg["title"]
        m["Date"] = formatdate(localtime=True)
        m["Message-ID"] = f"<mimh.fans.{self.act.slug}.{code}.{fan['id']}@{self.cfg['from'].rsplit('@', 1)[-1]}>"
        unsub = msg["data"].get("unsubscribe", "")
        m["List-Unsubscribe"] = ", ".join(f"<{u}>" for u in (f"mailto:{self.cfg['from']}?subject=unsubscribe",
                                                             unsub if _https(unsub) else "") if u)
        m.set_content(msg["email_body"])
        mail.MAILER(self.cfg, self.secret, m)
        return {"message_id": m["Message-ID"]}


def send_campaign(act, code: str, *, sleep=time.sleep) -> dict:
    """Deliver one approved campaign: at most one message per fan, rate-limited, recorded before and after.

    Sending off (the default): the approved copy is written to handoffs/CODE.json and nothing goes out."""
    from . import a2a
    from .imessage import OutcomeUnknown
    from .outreach import under18_flags
    from .store import LocalStore
    code = str(code or "").strip().lower()
    st = LocalStore(act.home, act)
    row = next((r for r in st.approvals(None) if r["id"] == code and r["kind"] == "fan_campaign"), None)
    if not row:
        raise KeyError(f"no fan campaign {code!r}")
    path = st.handoff(code)          # the yes, the exact approved copy and the house rules, checked again
    msg = json.loads(Path(path).read_text(encoding="utf-8"))
    cfg = settings(act)
    with _locked(act) as book:
        camp = book.campaign(code)
        ids = [fid for fid, _ in camp["recipients"]]
        if fingerprint(sorted(ids)) != msg["audience_sha256"]:
            raise ValueError("The audience differs from the one you approved. Nothing was sent")
        if not cfg["send"]:
            camp["handoff"] = _now()
            book.save_campaign(camp)
            return {"status": "handoff", "handoff": str(path), **tally(camp)}
    need = msg["data"]["consent"]
    flags = under18_flags(act)
    mail, cards = _Mail(act), {}
    gap = 60.0 / cfg["per_minute"]
    stopped, just_sent = "", False

    def record(fid, **update):
        with _locked(act) as b:
            c = b.campaign(code)
            c["sends"].setdefault(fid, {}).update(update)
            b.save_campaign(c)

    def to_email(fid, why_agent) -> bool:
        """Their agent didn't take it, so nothing arrived. Email instead, if they still qualify for email."""
        with _locked(act) as b:
            fan = b.by_id(fid)
            why = _ineligible(b, fan and {**fan, "agent": ""}, need, flags)
            if not why and not mail.ready():
                why = mail.error
            c = b.campaign(code)
            c["sends"][fid].update({"status": "failed", "error": f"agent: {why_agent}. No email: {why}", "done": _now()}
                                   if why else {"status": "sending", "channel": "email", "agent_error": why_agent,
                                                "at": _now()})
            b.save_campaign(c)
            return not why

    for fid in ids:
        if just_sent:
            sleep(gap)                                 # the rate limit; never while holding the lock
        just_sent = False
        with _locked(act) as book:
            camp = book.campaign(code)
            if (camp["sends"].get(fid) or {}).get("status") in FINAL:
                continue
            day = _today(act)
            if _sent_today(book.folder, day) >= cfg["max_per_day"]:
                stopped = f"{cfg['max_per_day']} messages already went out today (sources.fans.max_per_day)"
                break
            fan = book.by_id(fid)
            why = _ineligible(book, fan, need, flags)
            if why:
                camp["sends"][fid] = {"status": "held", "why": why, "checked": _now()}
                book.save_campaign(camp)
                continue
            fan = dict(fan)
            channel = "agent" if fan.get("agent") else "email"
            if channel == "email" and not mail.ready():
                camp["sends"][fid] = {"status": "failed", "channel": "email", "error": mail.error, "checked": _now()}
                book.save_campaign(camp)
                continue
            camp["sends"][fid] = {"status": "sending", "channel": channel, "at": _now(), "day": day}
            book.save_campaign(camp)
        just_sent = True
        try:
            if channel == "agent":
                mid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"mimh-fans:{act.slug}:{code}:{fid}"))
                try:
                    res = a2a.deliver(fan["agent"], msg["agent_text"], msg["data"], mid, cards)
                    record(fid, status="sent" if res["delivered"] else "declined", state=res["state"],
                           message_id=mid, done=_now())
                    continue
                except a2a.AgentRefused as exc:
                    if not to_email(fid, str(exc)[:200]):
                        continue
            record(fid, done=_now(), status="sent", **mail.send(code, fan, msg))
        except OutcomeUnknown as exc:
            record(fid, error=str(exc)[:300])         # stays "sending": nothing repeats it without a check
        except (OSError, ValueError) as exc:
            record(fid, status="failed", error=str(exc)[:300], done=_now())
    with _locked(act) as book:
        camp = book.campaign(code)
    return {"status": "stopped" if stopped else "done", "note": stopped, **tally(camp)}


def tally(camp: dict) -> dict:
    out = {"recipients": len(camp.get("recipients") or []), "sent": 0, "declined": 0, "held": 0, "failed": 0,
           "unclear": 0, "agent": 0, "email": 0}
    for d in (camp.get("sends") or {}).values():
        s = d.get("status")
        out["unclear" if s == "sending" else s] = out.get("unclear" if s == "sending" else s, 0) + 1
        if s == "sent":
            out[d.get("channel", "email")] += 1
    out["waiting"] = out["recipients"] - sum(out[k] for k in ("sent", "declined", "held", "failed", "unclear"))
    return out


def settle(act, code: str, fid: str, outcome: str) -> dict:
    """An unclear send, after a person checked: did the fan get it?"""
    outcome = str(outcome or "").strip().lower()
    if outcome not in ("sent", "not-sent"):
        raise ValueError("Say sent or not-sent")
    with _locked(act) as book:
        camp = book.campaign(code)
        d = camp["sends"].get(fid)
        if not d or d.get("status") != "sending":
            raise ValueError(f"{fid} isn't waiting on a check in {code}")
        if outcome == "sent":
            d.update(status="sent", confirmed="manager", done=_now())
        else:
            d.update(status="failed", error="checked: it didn't arrive. `fans send` tries again", done=_now())
        book.save_campaign(camp)
        return d


def campaigns(act) -> list:
    from .store import LocalStore
    rows = {r["id"]: r for r in LocalStore(act.home, act).approvals(None) if r["kind"] == "fan_campaign"}
    out = []
    with _locked(act) as book:
        for p in sorted((book.folder / "campaigns").glob("*.json")):
            c = book.campaign(p.stem)
            r = rows.get(c["code"], {})
            out.append({"code": c["code"], "title": r.get("title", "?"), "approval": r.get("status", "missing"),
                        "created": c.get("created", ""), **tally(c)})
    return sorted(out, key=lambda x: x["created"], reverse=True)


# ---------------- the command line ----------------

def register(sub):
    f = sub.add_parser("fans", help="in-house fan list and fan campaigns: import, add, list, stats, optout, under18, "
                                    "card, trigger, campaigns, send, settle")
    f.add_argument("action", choices=["import", "add", "list", "stats", "optout", "under18", "card", "trigger",
                                      "campaigns", "send", "settle"])
    f.add_argument("target", nargs="?", default="", help="a file, a fan, a signal kind or a campaign code")
    f.add_argument("rest", nargs="*", help="settle: FAN sent|not-sent")
    for o in ("source", "consent", "name", "handle", "city", "country", "interests", "email", "email-source", "agent",
              "out", "date", "venue", "tickets", "code", "starts", "item", "url", "show", "interest", "signals"):
        f.add_argument("--" + o, default="")
    f.add_argument("--double-opt-in", action="store_true", help="every email in this export confirmed by double opt-in")
    f.add_argument("--confirmed", action="store_true", help="this fan confirmed their email (double opt-in)")


def _mask(email: str) -> str:
    if not email:
        return ""
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


def run(act, a) -> int:
    if a.action == "import":
        path = Path(a.target).expanduser()
        if path.stat().st_size > MAX_IMPORT:
            raise ValueError("Split exports over 10 MB")
        res = import_csv(act, path.read_text(encoding="utf-8", errors="replace"), a.source,
                         consent=a.consent, double_opt_in=a.double_opt_in)
        print(f"{res['added']} added, {res['updated']} updated, {res['withdrawn']} withdrew consent, "
              f"{res['opted_out']} opt-outs recorded, {res['under18']} under 18 taken off")
        for why, n in res["skipped"].items():
            print(f"skipped {n}: {why}")
    elif a.action == "add":
        x = add_fan(act, name=a.target or a.name, handle=a.handle, city=a.city, country=a.country,
                    interests=a.interests, email=a.email, email_source=a.email_source, consent=a.consent,
                    confirmed=a.confirmed, agent=a.agent)
        print(f"{x['id']} · {x.get('city') or 'no city'} · {', '.join(x['consent']['kinds'])} · reached by {reach(x)}")
    elif a.action == "list":
        rows = fans(act)
        for x in rows:
            print(f"{x['id']}  {(x.get('name') or x.get('handle') or '-')[:22]:<22} {(x.get('city') or '-')[:18]:<18} "
                  f"{','.join(x['consent']['kinds']):<22} {reach(x):<11} {_mask(x.get('email', ''))}")
        print(f"{len(rows)} fan{'s' * (len(rows) != 1)}." if rows else f"No fans yet: mimh -a {act.slug} fans import FILE --source ...")
    elif a.action == "stats":
        s = stats(act)
        r = s["reach"]
        print(f"{s['fans']} fans: {r['agent']} agent-to-agent, {r['email']} by email, "
              f"{r['unconfirmed']} waiting on email confirmation")
        print("Opted into: " + " · ".join(f"{k} {v}" for k, v in s["consent"].items()))
        print("Cities: " + (" · ".join(f"{k} {v}" for k, v in list(s["cities"].items())[:15]) or "none"))
        print("Interests: " + (" · ".join(f"{k} {v}" for k, v in list(s["interests"].items())[:15]) or "none"))
    elif a.action in ("optout", "under18"):
        if a.action == "optout":
            res = optout(act, a.target)
            print(f"Opted out for good. {res['removed']} fan record(s) removed; their email and agent link stay blocked.")
        else:
            res = flag_under18(act, a.target)
            print(f"Flagged under 18. {res['removed']} fan record(s) removed. They can't be added, here or in outreach.")
    elif a.action == "card":
        from .a2a import artist_card
        from .exports import write_private
        card = artist_card(act, settings(act))
        out = Path(a.out).expanduser() if a.out else folder(act) / "agent-card.json"
        write_private(out, json.dumps(card, indent=2, ensure_ascii=False) + "\n", suffix=".json")
        print(f"{out}\nHost it at https://<the artist's site>/.well-known/agent-card.json. It names no fan.")
    elif a.action == "trigger":
        kind = (a.target or "").strip().lower()
        if kind == "demand":
            signals = json.loads(Path(a.signals).expanduser().read_text(encoding="utf-8")) if a.signals \
                else demand_signals(act)
            results = draft_all(act, signals, source="tour demand")
        else:
            sig = {"kind": kind, "city": a.city, "date": a.date, "venue": a.venue, "tickets_url": a.tickets,
                   "presale_code": a.code, "starts": a.starts, "item": a.item, "url": a.url, "show": a.show,
                   "interest": a.interest}
            results = [draft(act, {k: v for k, v in sig.items() if v})]
        for r in results:
            if r["status"] in ("queued", "exists"):
                c = r["counts"]
                print(f"{r['code']}  {r['title']} · {c['fans']} fan{'s' * (c['fans'] != 1)} ({c['agent']} agent-to-agent, "
                      f"{c['email']} by email)"
                      + (f" · already drafted ({r['approval']})" if r["status"] == "exists" else
                         f" · waiting on {act.decider}"))
            else:
                print(f"skipped  {r['signal']}: {r['why']}")
        print(f"Nothing sent. Read it with `mimh -a {act.slug} batch`, answer the code, then "
              f"`mimh -a {act.slug} fans send CODE`.")
    elif a.action == "campaigns":
        rows = campaigns(act)
        for c in rows:
            print(f"{c['code']}  {c['approval']:<9} {c['title'][:40]:<40} {c['recipients']} fan{'s' * (c['recipients'] != 1)}: {c['sent']} sent "
                  f"({c['agent']} agent, {c['email']} email), {c['declined']} declined, {c['held']} held, "
                  f"{c['failed']} failed, {c['unclear']} unclear, {c['waiting']} waiting")
        if not rows:
            print("No fan campaigns yet.")
    elif a.action == "send":
        res = send_campaign(act, a.target)
        if res["status"] == "handoff":
            print(f"Sending is off (sources.fans.send), so nothing went out. The approved message: {res['handoff']}")
            return 0
        print(f"{res['sent']} sent ({res['agent']} agent-to-agent, {res['email']} by email), {res['declined']} declined "
              f"by their agent, {res['held']} held, {res['failed']} failed, {res['waiting']} waiting.")
        if res["unclear"]:
            print(f"{res['unclear']} unclear: they may have arrived. Check, then "
                  f"`mimh -a {act.slug} fans settle {a.target} FAN sent` or `not-sent`.")
        if res["note"]:
            print(res["note"] + ". Run it again tomorrow for the rest.")
        return 0 if not (res["unclear"] or res["failed"]) else 2
    else:
        if len(a.rest) != 2:
            raise ValueError("Use fans settle CODE FAN sent|not-sent")
        d = settle(act, a.target.lower(), a.rest[0], a.rest[1])
        print(f"{a.rest[0]} in {a.target}: {d['status']}")
    return 0
