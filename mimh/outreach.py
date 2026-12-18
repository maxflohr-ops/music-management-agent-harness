"""UGC creator outreach: who the song goes to, and one email each in the manager's own format.

  targets   creators already posting in the song's lane, ranked by median views. Nova adds them
            (add_creator_target), or the manager does (`ugc add`, or a creators CSV with `ugc import`).
  campaign  per song: the post window, the sound and Spotify links, the label line, the hook, and an
            optional budget in the manager's own words.
  draft     one email per target, written by code, never a model: why them, the paid ask and window,
            organic with no ads, their rate for 1, 3 and 5, an 18+ check, the links. Queued for a yes.
  rates     replies logged as a rate table: 1 / 3 / 5, and whether they confirmed 18+.

House rules that hold here:
  - An email address needs a source: where it was read. Never a guess.
  - Creators name their own rate. Money appears only as the budget the manager set on the campaign.
  - A creator flagged under 18 gets no email at all, and an existing draft is held at send time.
  - No Spark Ads codes, no fees from an agent, no AI wording in what the creator reads.

Nothing here sends. An approved email goes out through `mimh -a <act> send <code>` (see send.py).
State lives in the act's private .mimh folder, out of reach of the agents' file tools.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import time
import uuid
from pathlib import Path

EMAIL_RE = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[a-z]{2,}", re.I)
HANDLE_RE = re.compile(r"[\w.\-]{1,60}")
COUNT_RE = re.compile(r"^\s*([\d.,]+)\s*([kmb]?)\s*$", re.I)
TEXT_LIMIT = 200


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write(p: Path, data) -> None:
    from .exports import write_private
    if p.parent.is_symlink():
        raise ValueError("Linked outreach folders are not allowed")
    write_private(p, json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def _line(value, name, limit=TEXT_LIMIT) -> str:
    v = " ".join(str(value or "").split())
    if len(v) > limit:
        raise ValueError(f"Keep {name} under {limit} characters")
    return v


def handle_key(handle: str) -> str:
    h = str(handle or "").strip().lstrip("@").lower()
    if not HANDLE_RE.fullmatch(h):
        raise ValueError(f"{handle!r} is not a creator handle")
    return "@" + h


def count(value):
    """'88K' → 88000, '1.2M' → 1200000, '' → None."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    m = COUNT_RE.match(str(value))
    if not m:
        raise ValueError(f"{value!r} is not a count, like 88K or 1.2M")
    n = float(m.group(1).replace(",", ""))
    return int(n * {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}[m.group(2).lower()])


# ---------------- creators ----------------

def _creators_path(act) -> Path:
    return act.home / "creators.json"


def creators(act) -> list:
    return _read(_creators_path(act), [])


def address_key(email: str) -> str:
    """An address as the under-18 list keeps it: hashed, so a flag can block it without keeping it."""
    return hashlib.sha256(str(email or "").strip().lower().encode()).hexdigest()


def under18_flags(act) -> tuple:
    """(handles, address keys) flagged under 18, here, in the fan page tracker and in the fan list. A flag on
    any reaches the others, so the same person under another handle or address is still covered."""
    from .fans import under18_keys
    from .sources import fan_pages
    rows, pages = creators(act), fan_pages.manual(act)
    fan_handles, fan_keys = under18_keys(act)
    handles = ({r["handle"] for r in rows if r.get("under18")} | {p["handle"] for p in pages if p.get("under18")}
               | fan_handles)
    keys = {k for p in pages if p.get("under18") for k in p.get("email_sha256") or []} | fan_keys
    keys |= {address_key(r["email"]) for r in rows if r.get("under18") and r.get("email")}
    while True:     # a flagged handle flags its address, and a flagged address its other handles
        more_k = {address_key(r["email"]) for r in rows if r["handle"] in handles and r.get("email")} - keys
        more_h = {r["handle"] for r in rows if r.get("email") and address_key(r["email"]) in keys} - handles
        if not (more_k or more_h):
            return handles, keys
        keys, handles = keys | more_k, handles | more_h


def is_under18(act, handle: str = "", email: str = "", flags=None) -> bool:
    handles, keys = flags or under18_flags(act)
    h = "@" + str(handle or "").strip().lstrip("@").lower()
    return (h != "@" and h in handles) or bool(str(email or "").strip() and address_key(email) in keys)


def add_creator(act, handle: str, *, lane: str = "", platform: str = "TikTok", median_views=None, followers=None,
                email: str = "", source: str = "", under18: bool = False, added_by: str = "", note: str = "") -> dict:
    """One creator target. An email needs where it was read (a bio, a media kit): never a guess.
    An under-18 flag sticks: nothing here can take it off. A handle or address flagged anywhere (here or in
    the fan page tracker) comes in flagged, so it never becomes a target."""
    email = (email or "").strip()
    if email and not EMAIL_RE.fullmatch(email):
        raise ValueError(f"{email!r} is not one email address")
    if email and not str(source or "").strip():
        raise ValueError("An email needs a source: where you read it. Never a guess.")
    key = handle_key(handle)
    under18 = under18 or is_under18(act, key, email)
    rows = creators(act)
    row = next((r for r in rows if r["handle"] == key), None)
    if row is None:
        row = {"id": f"u{uuid.uuid4().hex[:6]}", "handle": key, "status": "target", "added": _now()}
        rows.append(row)
    upd = {"lane": _line(lane, "the lane", 80), "platform": _line(platform, "the platform", 40),
           "median_views": count(median_views), "followers": count(followers), "email": email,
           "email_source": _line(source, "the source") if email else "", "added_by": _line(added_by, "who added it", 60),
           "note": _line(note, "the note")}
    row.update({k: v for k, v in upd.items() if v not in (None, "")})
    row["contact"] = "email" if row.get("email") else "DM only"
    row["under18"] = bool(under18 or row.get("under18"))
    _write(_creators_path(act), rows)
    return row


def import_creators(act, text: str, source: str) -> int:
    """A creators CSV (Modash, Chartex creators, a sheet): handle, platform, followers, median views, email, lane.
    Every email in it is recorded with `source`, the file you exported."""
    if not str(source or "").strip():
        raise ValueError("Name where the CSV came from with --source")
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    if not rows:
        return 0
    head = [h.strip().lower() for h in rows[0]]

    def col(*pats):
        return next((i for i, h in enumerate(head) if any(re.search(p, h) for p in pats)), None)
    hi = col(r"handle|user ?name|account|creator")
    if hi is None:
        raise ValueError("No handle column (handle, username, account or creator)")
    ci = {"platform": col(r"platform"), "followers": col(r"follower"), "median_views": col(r"median"),
          "email": col(r"e-?mail"), "lane": col(r"lane|niche|category|content|topic")}
    n = 0
    for r in rows[1:]:
        if hi >= len(r) or not r[hi].strip():
            continue

        def get(k, r=r):
            return r[ci[k]].strip() if ci[k] is not None and ci[k] < len(r) else ""
        em = get("email") if EMAIL_RE.fullmatch(get("email") or "x") else ""
        add_creator(act, r[hi], lane=get("lane"), platform=get("platform") or "TikTok",
                    median_views=get("median_views") or None, followers=get("followers") or None,
                    email=em, source=source if em else "", added_by="import")
        n += 1
    return n


def targets(act) -> list:
    """Creators to email, best first: median views (followers only when there is no median), never under-18s,
    by handle or by address, wherever the flag was set."""
    def reach(r):
        return r["median_views"] if r.get("median_views") is not None else (r.get("followers") or 0) * 0.05
    flags = under18_flags(act)
    return sorted([r for r in creators(act) if not r.get("under18") and not is_under18(act, r["handle"],
                                                                                        r.get("email"), flags)],
                  key=lambda r: -(reach(r) or 0))


def log_rate(act, handle: str, rates: dict, *, age_ok: bool = False, source: str = "") -> dict:
    """A creator's reply: their own rate for 1, 3 and 5, and whether they confirmed 18+."""
    if not str(source or "").strip():
        raise ValueError("Name the reply the rates came from with --source")
    rows = creators(act)
    key = handle_key(handle)
    row = next((r for r in rows if r["handle"] == key), None)
    if not row:
        raise KeyError(f"no creator {key}")
    clean = {}
    for k, v in rates.items():
        try:
            clean[str(k)] = float(str(v).replace("$", "").replace(",", "").strip())
        except ValueError:
            raise ValueError(f"{v!r} is not an amount") from None
    row.update(rates=clean, age_ok=bool(age_ok), rate_source=_line(source, "the source"), status="rate back",
               rate_at=_now())
    _write(_creators_path(act), rows)
    return row


# ---------------- campaigns ----------------

CAMPAIGN_FIELDS = ("window", "sound_url", "spotify_url", "out", "label", "hook", "ask", "budget", "sender", "role",
                   "disclosure")


def _campaigns_path(act) -> Path:
    return act.home / "ugc_campaigns.json"


def campaigns(act) -> dict:
    return _read(_campaigns_path(act), {})


def set_campaign(act, song: str, **fields) -> dict:
    """Per song: window ("Jun 6-10"), sound_url, spotify_url, out ("Friday"), label, hook, ask ("edits"),
    budget (the manager's own words, like "$150 per edit"), sender, role, disclosure."""
    song = _line(song, "the song", 120)
    if not song:
        raise ValueError("Name the song")
    unknown = set(fields) - set(CAMPAIGN_FIELDS)
    if unknown:
        raise ValueError(f"Unknown campaign field {sorted(unknown)[0]}")
    allc = campaigns(act)
    c = dict(allc.get(song, {"song": song}))
    c.update({k: _line(v, k.replace("_", " ")) for k, v in fields.items() if v not in (None, "")})
    for k in ("sound_url", "spotify_url"):
        if c.get(k) and not str(c[k]).startswith("https://"):
            raise ValueError(f"{k.replace('_', ' ')} must be an https:// link")
    if c.get("budget"):
        blocks = [p for p in act.lint(c["budget"], kind="post") if p.startswith("BLOCK")]
        if blocks:
            raise ValueError("The budget line breaks a house rule: " + "; ".join(blocks))
    allc[song] = c
    _write(_campaigns_path(act), allc)
    return c


def poss(name: str) -> str:
    """Atlas Choir's, Harbor Lights'."""
    return name + ("'" if name.rstrip().lower().endswith("s") else "'s")


def _singular(ask: str) -> str:
    a = ask.strip()
    return a[:-1] if a.endswith("s") and not a.endswith("ss") else a


def compose(act, campaign: dict, creator: dict) -> tuple:
    """The email, exactly in the manager's format. Code, not a model, so it never drifts.
    Returns (subject, body, budget): budget is the manager's own money words, or ""."""
    o = {"role": "manager", "ask": "edits", "out": "now", "disclosure": "Tag each one #ad.",
         **{k: v for k, v in campaign.items() if v not in (None, "")}}
    missing = [k for k in ("window", "sound_url", "spotify_url") if not o.get(k)]
    if missing:
        raise ValueError(f"The {campaign.get('song')} campaign needs {', '.join(m.replace('_', ' ') for m in missing)}: "
                         f"mimh -a {act.slug} ugc campaign \"{campaign.get('song')}\" --window ... --sound ... --spotify ...")
    lane = (creator.get("lane") or "").strip()
    if not lane:
        raise ValueError(f"{creator['handle']} has no lane: what they post is the first line of the email")
    sender = (o.get("sender") or act.decider).split()[0]
    song, ask = campaign["song"], o["ask"]
    verb = "are" if lane.lower().endswith("s") and not lane.lower().endswith("ss") else "is"
    label = f" ({o['label']})" if o.get("label") else ""
    hook = f" {o['hook'].strip()}" if o.get("hook") else ""
    disclosure = f" {o['disclosure'].strip()}" if o.get("disclosure") else ""
    budget = o.get("budget", "").strip()
    rate = f"What's your rate for 1 {_singular(ask)}, 3, and 5?"
    if budget:
        rate += f" For reference, our budget is {budget.rstrip('.')}."
    subject = f"Paid {ask}: {song} by {act.act}"
    body = "\n".join([
        "Hey,", "",
        f"I'm {sender}, {poss(act.act)} {o['role']}. Your {lane} {verb} exactly what we want for {poss(act.act)} new "
        f"single \"{song}\"{label}, out {o['out']}.{hook}", "",
        f"Paid {ask} with the sound, posted {o['window']}. Post from your own account, no paid boosting.{disclosure}", "",
        f"{rate} Please also confirm you're 18+. We need that for paid posts.", "",
        f"Sound: {o['sound_url']}",
        f"Spotify: {o['spotify_url']}", "",
        sender])
    return subject, body, budget.rstrip(".")


def draft_ugc(act, song: str, top: int = 10, run_id: str = "ugc") -> dict:
    """One email per target, queued for the decider's yes. Returns what was queued, sent to the DM list, skipped."""
    from .store import LocalStore
    camp = campaigns(act).get(song)
    if not camp:
        raise KeyError(f"no campaign for {song!r}: mimh -a {act.slug} ugc campaign \"{song}\" --window ... "
                       "--sound ... --spotify ...")
    st = LocalStore(act.home, act)
    already = {(r.get("creator"), r.get("campaign")) for r in st.approvals(None) if r["kind"] == "email_draft"}
    out = {"queued": [], "dm": [], "skipped": []}
    status = {}
    for c in targets(act):
        if len(out["queued"]) >= top:
            break
        if (c["handle"], song) in already:
            continue
        if not c.get("email"):
            out["dm"].append(c["handle"])
            status[c["handle"]] = "DM queue"
            continue
        subject, body, budget = compose(act, camp, c)
        msg = st.draft_creator_email(run_id=run_id, to=c["email"], subject=subject, body=body,
                                     source=c.get("email_source") or "", creator=c["handle"], campaign=song,
                                     terms=budget)
        m = re.match(r"queued for .* as (\w+) ", msg + " ")
        if m:
            out["queued"].append({"handle": c["handle"], "item": m.group(1)})
            status[c["handle"]] = "draft ready"
        else:
            out["skipped"].append({"handle": c["handle"], "why": msg})
    if status:
        rows = creators(act)
        for r in rows:
            if r["handle"] in status and r.get("status") in ("target", "DM queue"):
                r["status"] = status[r["handle"]]
        _write(_creators_path(act), rows)
    return out


def creator_board(act) -> list:
    """Every creator with where they stand: target, draft ready, approved, sent, rate back, DM queue, under-18."""
    from .store import LocalStore
    from .send import state
    drafts = {}
    for r in LocalStore(act.home, act).approvals(None):
        if r["kind"] == "email_draft" and r.get("creator"):
            drafts[r["creator"]] = r
    sent = state(act)
    flags = under18_flags(act)
    out = []
    for c in creators(act):
        item = drafts.get(c["handle"])
        board = c.get("status", "target")
        if c.get("under18") or is_under18(act, c["handle"], c.get("email"), flags):
            board = "UNDER-18 FLAG"
        elif board != "rate back" and item:
            delivery = (sent.get(item["id"]) or {}).get("status")
            board = ("sent" if delivery == "sent" else "approved, to send" if item["status"] == "approved"
                     else "draft ready" if item["status"] == "pending" else item["status"])
        out.append({**c, "board": board, "item": item["id"] if item else ""})
    return out


# ---------------- the command line ----------------

def register(sub):
    u = sub.add_parser("ugc", help="UGC creator outreach: campaign, add, import, draft, rate, list")
    u.add_argument("action", choices=["campaign", "add", "import", "draft", "rate", "list"])
    u.add_argument("target", nargs="?", default="", help="the song, a creator handle or a CSV file")
    u.add_argument("rates", nargs="*", help="rate: 1=120 3=300 5=450")
    for f in ("window", "sound", "spotify", "out", "label", "hook", "ask", "budget", "sender", "role", "disclosure",
              "lane", "platform", "median-views", "followers", "email", "source", "note"):
        u.add_argument("--" + f, default="")
    u.add_argument("--under18", action="store_true", help="flag a creator under 18: they get no email")
    u.add_argument("--age-ok", action="store_true", help="the creator confirmed they're 18+")
    u.add_argument("--top", type=int, default=10)


def run(act, a) -> int:
    if a.action == "campaign":
        c = set_campaign(act, a.target, window=a.window, sound_url=a.sound, spotify_url=a.spotify, out=a.out,
                         label=a.label, hook=a.hook, ask=a.ask, budget=a.budget, sender=a.sender, role=a.role,
                         disclosure=a.disclosure)
        print(f"campaign {c['song']}: " + ", ".join(f"{k} {c[k]}" for k in CAMPAIGN_FIELDS if c.get(k)))
    elif a.action == "add":
        r = add_creator(act, a.target, lane=a.lane, platform=a.platform or "TikTok", median_views=a.median_views,
                        followers=a.followers, email=a.email, source=a.source, under18=a.under18,
                        added_by=act.decider, note=a.note)
        print(f"{r['handle']} · {r['contact']}" + (" · UNDER-18 FLAG: no email" if r["under18"] else ""))
    elif a.action == "import":
        n = import_creators(act, Path(a.target).expanduser().read_text(encoding="utf-8", errors="replace"), a.source)
        print(f"{n} creators imported")
    elif a.action == "draft":
        res = draft_ugc(act, a.target, a.top)
        for q in res["queued"]:
            print(f"{q['item']}  email to {q['handle']}, waiting on {act.decider}")
        for h in res["dm"]:
            print(f"DM list  {h} (no published email; a person messages them)")
        for s in res["skipped"]:
            print(f"skipped  {s['handle']}: {s['why']}")
        print(f"{len(res['queued'])} emails queued. Nothing sent. Answer each code, then `mimh -a {act.slug} send CODE`.")
    elif a.action == "rate":
        rates = dict(x.split("=", 1) for x in a.rates if "=" in x)
        if not rates or len(rates) != len(a.rates):
            raise ValueError("Give rates like 1=120 3=300 5=450")
        r = log_rate(act, a.target, rates, age_ok=a.age_ok, source=a.source)
        print(f"{r['handle']}: " + ", ".join(f"{k} for {v:g}" for k, v in r["rates"].items())
              + (" · 18+ confirmed" if r["age_ok"] else " · 18+ not confirmed yet"))
    else:
        rows = creator_board(act)
        for r in rows:
            views = f"{r['median_views']:,}" if r.get("median_views") is not None else "-"
            print(f"{r['handle']:<24} {r['board']:<18} {views:>9} median  {r.get('lane', '')[:30]:<30} "
                  f"{r.get('email') or 'DM only'}" + (f"  {r['item']}" if r.get("item") else ""))
        if not rows:
            print("No creators yet. Nova adds them in a marketing run, or use `ugc add`.")
    return 0
