"""Rights desk: brands using the song with no license, sample clearances, and mis-tagged audio.

  use    A brand or store uses the artist's song in its own ads or promo with no sync license on file.
         One case per brand and song. A repeat sighting or a replay adds evidence, never a new case.
         `rights lawyer CASE` writes an evidence pack and drafts a short note to the manager's lawyer.
         The note states facts and asks the lawyer to advise. It never gives legal advice.
         Status: open, with lawyer, then licensed, removed or closed. A sighting after "removed" reopens it.
  clear  Sample clearance requests in and out: who, which song, the terms and fee asked, the deadline, the
         status (asked, countered, agreed, papered, refused) and the license template that papers it.
         Flags an agreed clearance not yet papered, a released track using a sample before it's cleared,
         and a passed deadline.
  tag    Videos and sounds that use the song but credit someone else, or aren't linked to the official
         sound. One case per platform and sound or video ID. Views riding on them are added up.
         `rights admin` drafts one batch request to the label or distributor's rights admin. A later report
         that the sound is linked to the official one resolves the case.

Nothing here sends. Drafts wait in the approvals queue for the manager's yes, then go out with `send`, or to
a person. Code writes every draft, never a model. State lives in the act's private .mimh folder, out of reach
of the agents' file tools. Agents read case summaries only (read_records rights): no links, evidence files,
contacts, sources, terms or fees. Text from CSVs, links and pasted captions is stored as data, never acted on.
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

from .bounty import _https
from .outreach import EMAIL_RE, _write, count, poss
from .records import local_day
from .ticket_review import fingerprint

FILE = "rights.json"
PACKS = "rights"
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
USE_STATUS = ("open", "with-lawyer", "licensed", "removed", "closed")
CLEAR_STATUS = ("asked", "countered", "agreed", "papered", "refused")
DECIDED = ("agreed", "papered", "refused")        # a change to one of these needs --evidence
ISSUES = ("wrong-credit", "untagged", "wrong-claim")
CONTACTS = {"lawyer": "lawyer", "admin": "rights admin"}
BATCH_LIMIT = 50


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def _text(value, limit=200, name="text", strict=True) -> str:
    """One clean line. Control and invisible formatting characters go; long text is refused or cut."""
    v = "".join("" if unicodedata.category(ch) == "Cf" else
                " " if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else ch for ch in str(value or ""))
    v = " ".join(v.split())
    if len(v) > limit:
        if strict:
            raise ValueError(f"Keep {name} under {limit} characters")
        v = v[:limit].rstrip()
    return v


def _key(value) -> str:
    return " ".join(str(value or "").split()).casefold()


def _day(value, name, today=None) -> str:
    v = str(value or "").strip()
    try:
        if not DAY.fullmatch(v):
            raise ValueError
        d = date.fromisoformat(v)
    except ValueError:
        raise ValueError(f"Give the {name} as YYYY-MM-DD") from None
    if today and d > today:
        raise ValueError(f"The {name} {v} is in the future")
    return v


def _url(value, required=False) -> str:
    v = str(value or "").strip()
    if not v:
        if required:
            raise ValueError("Give the link where you saw it with --url")
        return ""
    if len(v) > 500 or re.search(r"\s", v) or not _https(v):
        raise ValueError(f"{_text(v, 60, strict=False)!r} is not one https:// link")
    return v


def _token(value, name) -> str:
    v = str(value or "").strip()
    if not TOKEN.fullmatch(v):
        raise ValueError(f"The {name} {_text(v, 40, strict=False)!r} isn't an ID: letters, digits, - and _")
    return v


def _file(path, strict=True) -> str:
    """A private evidence file, kept as an absolute path. It is never shown to an agent or sent."""
    return _text(str(Path(path).expanduser().absolute()) if path else "", 400, "the evidence path", strict)


def _plural(n, word) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _views(n) -> str:
    return "views unknown" if n is None else f"{n:,} view{'' if n == 1 else 's'}"


def _youtube(platform) -> bool:
    return _key(platform).startswith("youtube")


# ---------------- the private file ----------------

def _path(act) -> Path:
    return act.home / FILE


def load(act) -> dict:
    p = _path(act)
    if p.is_symlink():
        raise ValueError("Linked rights files are not allowed")
    blank = {"sightings": [], "clearances": [], "events": [], "contacts": {}}
    if not p.exists():
        return blank
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError
        for k, v in blank.items():
            data.setdefault(k, v)
            if type(data[k]) is not type(v):
                raise ValueError
    except (ValueError, OSError):
        raise ValueError(f"Check {FILE} in the act's .mimh folder. Nothing was changed.") from None
    return data


def _save(act, data) -> None:
    _write(_path(act), data)


def _add(data, row) -> tuple:
    """One sighting, unless the same one is there. A replay fills in a missing file, source or note only."""
    extra = ("evidence", "source", "note", "by")
    sid = "s" + fingerprint({k: v for k, v in row.items() if k not in extra})[:12]
    hit = next((s for s in data["sightings"] if s["id"] == sid), None)
    if hit:
        for k in extra:
            if row.get(k) and not hit.get(k):
                hit[k] = row[k]
        return hit, False
    row = {"id": sid, **row, "logged": _now()}
    data["sightings"].append(row)
    return row, True


# ---------------- sightings ----------------

def use_id(act, brand, song) -> str:
    return "use-" + fingerprint([act.slug, "use", _key(brand), _key(song)])[:12]


def tag_id(act, platform, item) -> str:
    # The platform is a typed label ("TikTok", "tiktok"). IDs can be case-sensitive (YouTube's are).
    return "tag-" + fingerprint([act.slug, "tag", _key(platform), item])[:12]


def log_use(act, brand, song, *, url, platform="", seen="", paid=None, views=None, evidence="", note="",
            source="", by="") -> tuple:
    """A brand or store using the song in its own ads or promo. Returns (sighting, added)."""
    today = local_day(act)
    brand, song = _text(brand, 120, "the brand"), _text(song, 120, "the song")
    if not brand or not song:
        raise ValueError("Name the brand and the song")
    if paid not in (None, True, False):
        raise ValueError("Paid is yes, no or unknown")
    row = {"type": "use", "case": use_id(act, brand, song), "brand": brand, "song": song,
           "platform": _text(platform, 40, "the platform"), "url": _url(url, required=True),
           "seen": _day(seen, "date seen", today) if seen else today.isoformat(), "paid": paid,
           "views": count(views), "evidence": _file(evidence),
           "note": _text(note, 300, "the note"), "source": _text(source, 200, "the source"), "by": by}
    data = load(act)
    row, added = _add(data, row)
    _save(act, data)
    return row, added


def _tag_row(act, item, song, *, platform, url, credited, issue, views, seen, linked, source, evidence, today,
             strict=True):
    platform = _text(platform or "TikTok", 40, "the platform", strict)
    item = _token(item, "sound or video ID")
    credited = _text(credited, 160, "the credited name", strict)
    issue = issue or ("untagged" if not credited else "wrong-credit")
    if issue not in ISSUES:
        raise ValueError(f"Choose the issue from {', '.join(ISSUES)}")
    row = {"type": "tag", "case": tag_id(act, platform, item), "platform": platform, "item": item,
           "song": _text(song, 120, "the song", strict), "credited": "" if linked else credited,
           "issue": "" if linked else issue, "url": _url(url), "views": views,
           "seen": _day(seen, "date seen", today) if seen else today.isoformat(), "linked": bool(linked),
           "source": _text(source, 200, "the source", strict),
           "evidence": _file(evidence, strict)}
    if not linked and not row["song"]:
        raise ValueError("Name the song this sound or video uses")
    return row


def log_tag(act, item, song="", *, platform="TikTok", url="", credited="", issue="", views=None, seen="",
            linked=False, source="", evidence="", by="") -> tuple:
    """A sound or video credited wrong, or (linked=True) a report that it's now linked to the official sound."""
    today = local_day(act)
    row = _tag_row(act, item, song, platform=platform, url=url, credited=credited, issue=issue,
                   views=count(views), seen=seen, linked=linked, source=source, evidence=evidence, today=today)
    row["by"] = by
    data = load(act)
    if linked:
        if not row["source"] and not row["evidence"]:
            raise ValueError("Say where the report came from with --source, like \"distributor email 12/20\"")
        if not any(s["type"] == "tag" and s["case"] == row["case"] and not s["linked"] for s in data["sightings"]):
            raise KeyError(f"No mis-tag case for {row['platform']} {row['item']}. Log the mis-tag first")
    row, added = _add(data, row)
    _save(act, data)
    return row, added


def import_tags(act, text, *, source, song="", platform="", seen="") -> dict:
    """A sounds export (Chartex, a sheet): one mis-tag sighting per row. Columns are matched loosely.
    Rows credited to the act itself are the official sound and are skipped. Cells are data only."""
    source = _text(source, 200, "the source")
    if not source:
        raise ValueError("Name where the CSV came from with --source")
    today = local_day(act)
    seen = _day(seen, "date seen", today) if seen else today.isoformat()     # one bad date fails the file, loudly
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    if not rows:
        return {"added": 0, "repeat": 0, "official": 0, "skipped": 0}
    head = [_key(h) for h in rows[0]]

    def col(*pats, avoid=None):
        return next((i for i, h in enumerate(head) if any(re.search(p, h) for p in pats)
                     and not (avoid and re.search(avoid, h))), None)
    item = col(r"\b(sound|video|music|audio|clip)[ _-]?id\b")
    ci = {"item": item if item is not None else col(r"^id$"),
          "credited": col(r"author|credit|owner|uploader|channel|claimant"),
          "artist": col(r"\bartist"),
          "name": col(r"sound name|sound title|^title$|^name$|^sound$"),
          "views": col(r"\bviews?\b|\bplays?\b", avoid=r"\d|change|growth|daily|delta|%|median|avg|average|per "),
          "url": col(r"url|link"), "platform": col(r"platform"), "song": col(r"\bsong\b")}
    if ci["item"] is None:
        raise ValueError("No ID column (sound id, video id or id)")
    if ci["song"] is None and not _text(song, 120, "the song"):
        raise ValueError("Name the song with --song, or add a song column")
    data = load(act)
    out = {"added": 0, "repeat": 0, "official": 0, "skipped": 0}
    for r in rows[1:]:
        def get(k, r=r):
            return r[ci[k]].strip() if ci[k] is not None and ci[k] < len(r) else ""
        credited = get("credited") or get("artist") or get("name")
        if credited and _key(credited) == _key(act.act):
            out["official"] += 1
            continue
        try:
            views = count(get("views").replace(" ", "")) if get("views") else None
        except ValueError:
            views = None                            # an unreadable count stays unknown
        try:
            url = _url(get("url"))
        except ValueError:
            url = ""
        try:
            row = _tag_row(act, get("item"), get("song") or song, platform=get("platform") or platform,
                           url=url, credited=credited, issue="", views=views, seen=seen, linked=False,
                           source=source, evidence="", today=today, strict=False)
        except ValueError:
            out["skipped"] += 1
            continue
        _, added = _add(data, row)
        out["added" if added else "repeat"] += 1
    _save(act, data)
    return out


# ---------------- clearances ----------------

def clear_id(act, direction, who, song, sample) -> str:
    return "clr-" + fingerprint([act.slug, "clear", direction, _key(who), _key(song), _key(sample)])[:12]


def clearance(act, ref, song="", *, direction="", sample=None, terms=None, fee=None, deadline=None, status=None,
              template=None, released=None, evidence="", by="") -> tuple:
    """Open a clearance (ref = who, with song and direction) or change one (ref = its ID). Returns (row, what)."""
    data = load(act)
    evidence = _text(evidence, 300, "the evidence")
    changes = {"sample": None if sample is None else _text(sample, 160, "the sample"),
               "terms": None if terms is None else _text(terms, 200, "the terms"),
               "fee": None if fee is None else _text(fee, 120, "the fee"),
               "deadline": _day(deadline, "deadline") if deadline else None,
               "released": _day(released, "release date") if released else None,
               "template": None if template is None else _text(template, 160, "the template"),
               "status": None if status is None else str(status).strip().lower()}
    if changes["status"] is not None and changes["status"] not in CLEAR_STATUS:
        raise ValueError(f"Choose the status from {', '.join(CLEAR_STATUS)}")
    if not song:
        row = _find(data["clearances"], ref)
        what = "updated"
    else:
        if direction not in ("in", "out"):
            raise ValueError("Say --direction out (the artist samples someone) or in (someone samples the artist)")
        who, song = _text(ref, 120, "who"), _text(song, 120, "the song")
        if not who or not song:
            raise ValueError("Name who and the song")
        cid = clear_id(act, direction, who, song, changes["sample"] or "")
        row = next((c for c in data["clearances"] if c["id"] == cid), None)
        what = "updated"
        if row is None:
            row = {"id": cid, "direction": direction, "who": who, "song": song, "sample": "", "terms": "",
                   "fee": "", "deadline": "", "released": "", "template": "", "status": "asked",
                   "opened": _now(), "history": []}
            data["clearances"].append(row)
            what = "opened"
    diff = {k: [row.get(k, ""), v] for k, v in changes.items() if v is not None and v != row.get(k, "")}
    if not diff and what == "updated":
        return row, "no change"
    after = {**row, **{k: v[1] for k, v in diff.items()}}
    if "status" in diff and after["status"] in DECIDED and not evidence:
        raise ValueError(f"Say what shows it's {after['status']} with --evidence, like \"signed license 1/5\"")
    if after["status"] == "papered" and not after["template"]:
        raise ValueError("Name the license template that papers it with --template")
    row.update(after)
    row["history"].append({"at": _now(), "by": by, "changes": diff, "evidence": evidence})
    _save(act, data)
    return row, what


def _clear_view(c, today, releases) -> dict:
    st, day = c["status"], today.isoformat()
    released = c.get("released") or (releases.get(_key(c["song"]), "") if c["direction"] == "out" else "")
    flags, due = [], ""
    if st == "agreed":
        flags.append("Agreed but not papered yet.")
    if released and released <= day and st not in ("agreed", "papered"):
        whose = "The track using the sample" if c["direction"] == "out" else "Their track"
        flags.append(f"{whose} came out {released} " + ("though the clearance was refused." if st == "refused"
                                                          else "before the sample was cleared."))
    if c.get("deadline") and c["deadline"] < day and st in ("asked", "countered"):
        flags.append(f"The deadline {c['deadline']} passed.")
    if st in ("asked", "countered"):
        due = min([d for d in (c.get("deadline"), released) if d] or [""])
    return {**c, "released": released, "flags": flags, "due": due}


# ---------------- contacts ----------------

def set_contact(act, role, email, *, name="", source="") -> dict:
    """The lawyer or the rights admin. An address needs where it was read: never a guess."""
    if role not in CONTACTS:
        raise ValueError("Save a lawyer or an admin contact")
    email = str(email or "").strip()
    if not EMAIL_RE.fullmatch(email):
        raise ValueError(f"{_text(email, 60, strict=False)!r} is not one email address")
    source = _text(source, 200, "the source")
    if not source:
        raise ValueError("An email needs a source: where you read it. Never a guess.")
    if act.no_contact(email):
        raise ValueError("Address on the do-not-contact list")
    data = load(act)
    data["contacts"][role] = {"email": email, "name": _text(name, 80, "the name"), "source": source, "set": _now()}
    _save(act, data)
    return data["contacts"][role]


# ---------------- cases, derived on every read ----------------

def _drafts(act) -> tuple:
    """Rights drafts in the approvals queue, and when each one went out."""
    from .store import LocalStore
    rows = [r for r in LocalStore(act.home, act).approvals(None) if r.get("channel") == "rights"]
    if not rows:
        return [], {}
    from .send import state
    return rows, {code: req for code, req in state(act).items() if req.get("status") in ("sent", "handoff")}


def _delivery(row, sent) -> str:
    req = sent.get(row["id"]) or {}
    return {"sent": "sent", "handoff": "handed off"}.get(req.get("status"), row["status"])


def _use_case(rows, events, notes, sent):
    rows.sort(key=lambda s: (s["seen"], s["logged"]))
    latest = {}
    for s in rows:
        latest[s["url"]] = s                    # the newest reading of each post
    posts = sorted(latest.values(), key=lambda s: (s["seen"], s["logged"]))
    known = [s["views"] for s in posts if s["views"] is not None]
    cid = rows[0]["case"]
    trail = [(e["at"], 1, dict(e)) for e in events]
    note = notes[-1] if notes else None
    for n in notes:
        req = sent.get(n["id"]) or {}
        if req.get("status") == "sent":
            trail.append((req.get("sent") or "", 0, {"status": "with-lawyer", "at": req.get("sent") or "",
                                                     "evidence": f"note {n['id']} sent", "by": "send"}))
    # Times are to the minute. In the same minute a status you set comes after a sent note, so yours stands.
    trail = [e for _, _, e in sorted(trail, key=lambda t: t[:2])]
    status, last, missing = "open", None, []
    for e in trail:
        status, last = e["status"], e
    if status == "removed" and any(s["seen"] > last["at"][:10] for s in rows):
        status = "open"
        missing.append(f"Seen again after it was marked removed on {last['at'][:10]}.")
    paid = sum(s["paid"] is True for s in posts)
    unknown = sum(s["paid"] is None for s in posts)
    if not any(s.get("evidence") for s in rows):
        missing.append("No screenshot or evidence file saved.")
    if len(known) < len(posts):
        missing.append(f"Views unknown on {_plural(len(posts) - len(known), 'post')}.")
    if unknown:
        missing.append(f"Paid or organic unknown on {_plural(unknown, 'post')}.")
    return {"id": cid, "type": "use", "brand": rows[0]["brand"], "song": rows[0]["song"],
            "platforms": list(dict.fromkeys(s["platform"] for s in posts if s["platform"])),
            "sightings": rows, "posts": posts, "paid": paid, "organic": sum(s["paid"] is False for s in posts),
            "views": sum(known) if known else None, "first_seen": rows[0]["seen"], "last_seen": rows[-1]["seen"],
            "status": status, "status_by": last, "missing": missing,
            "note": {"code": note["id"], "status": _delivery(note, sent)} if note else None}


def _tag_case(rows, batches, sent):
    rows.sort(key=lambda s: (s["seen"], s["logged"]))
    mis = [s for s in rows if not s["linked"]]
    newest = mis[-1]
    songs = list(dict.fromkeys(s["song"] for s in mis if s["song"]))
    views = next((s["views"] for s in reversed(mis) if s["views"] is not None), None)
    url = next((s["url"] for s in reversed(rows) if s["url"]), "")
    missing = []
    if len(songs) > 1:
        missing.append("The sightings name different songs: " + ", ".join(songs) + ".")
    if views is None:
        missing.append("Views unknown.")
    if not url:
        missing.append("No link saved.")
    issue = newest["issue"] or "wrong-credit"
    batch = next((b for b in reversed(batches) if rows[0]["case"] in b.get("items", [])), None)
    resolved = rows[-1]["linked"]
    return {"id": rows[0]["case"], "type": "tag", "platform": rows[0]["platform"], "item": rows[0]["item"],
            "song": songs[0] if songs else "", "credited": newest["credited"], "issue": issue,
            "action": _action(rows[0]["platform"], issue), "url": url, "views": views, "sightings": rows,
            "first_seen": rows[0]["seen"], "last_seen": rows[-1]["seen"],
            "status": "resolved" if resolved else "open",
            "resolution": {k: rows[-1][k] for k in ("seen", "source")} if resolved else None,
            "missing": [] if resolved else missing,
            "batch": {"code": batch["id"], "status": _delivery(batch, sent)} if batch else None}


def _action(platform, issue) -> str:
    if _youtube(platform):
        return "dispute the claim" if issue == "wrong-claim" else "claim it"
    return {"untagged": "map it to the official sound",
            "wrong-claim": "release the claim and link it to the official sound"}.get(issue,
                                                                                    "re-link it to the official sound")


def cases(act, data=None, today=None) -> dict:
    """Every case, recomputed from the sightings, events and drafts. Nothing derived is stored."""
    data = load(act) if data is None else data
    today = today or local_day(act)
    drafts, sent = _drafts(act) if (data["sightings"] or data["clearances"]) else ([], {})
    live = [r for r in drafts if r["status"] != "superseded"]
    notes, batches = defaultdict(list), [r for r in live if r.get("purpose") == "admin"]
    for r in live:
        if r.get("purpose") == "lawyer":
            notes[r["case"]].append(r)
    events = defaultdict(list)
    for e in data["events"]:
        events[e["case"]].append(e)
    grouped = defaultdict(list)
    for s in data["sightings"]:
        grouped[s["type"], s["case"]].append(s)
    use = [_use_case(rows, events[cid], notes[cid], sent) for (kind, cid), rows in grouped.items() if kind == "use"]
    tag = [_tag_case(rows, batches, sent) for (kind, cid), rows in grouped.items()
           if kind == "tag" and any(not s["linked"] for s in rows)]
    releases = {_key(r.get("title")): str(r.get("date") or "") for r in act.releases or []
                if DAY.fullmatch(str(r.get("date") or ""))}
    clear = [_clear_view(c, today, releases) for c in data["clearances"]]
    return {"use": use, "tag": tag, "clear": clear}


def _find(rows, ref):
    ref = str(ref or "").strip().lower()
    hits = [c for c in rows if c["id"] == ref] or (
        [c for c in rows if c["id"].startswith(ref)] if len(ref) >= 8 else [])
    if len(hits) != 1:
        raise KeyError(f"no case {ref!r}" if not hits else f"{ref!r} matches more than one case. Give more of the ID")
    return hits[0]


def set_status(act, ref, status, evidence, by="") -> dict:
    """Move an unlicensed-use case: open, with-lawyer, licensed, removed or closed. Needs what shows it."""
    status = str(status or "").strip().lower().replace(" ", "-")
    if status not in USE_STATUS:
        raise ValueError(f"Choose the status from {', '.join(USE_STATUS)}")
    evidence = _text(evidence, 300, "the evidence")
    if not evidence:
        raise ValueError("Say what shows it with --evidence, like \"ad taken down, checked 12/20\"")
    data = load(act)
    case = _find(cases(act, data)["use"], ref)
    if case["status"] == status:
        return case
    data["events"].append({"case": case["id"], "status": status, "evidence": evidence, "by": by, "at": _now()})
    _save(act, data)
    return _find(cases(act, data)["use"], case["id"])


# ---------------- what goes to the lawyer and the rights admin ----------------

def _post(s) -> str:
    kind = {True: "paid ad", False: "organic post"}.get(s["paid"], "paid or organic unknown")
    return " · ".join([s["seen"], s["platform"] or "platform unknown", kind, _views(s["views"])])


def lawyer_note(act, case, contact) -> tuple:
    """Facts, the evidence, and a request for advice. No conclusions, no deal terms."""
    sender = act.decider.split()[0]
    hi = f"Hi {contact['name'].split()[0]}," if contact.get("name") else "Hi,"
    where = (" on " + " and ".join(case["platforms"])) if case["platforms"] else ""
    paid = ", including paid ads" if case["paid"] else ""
    lines = [f"- {_post(s)} · {s['url']}" for s in case["posts"]]
    shots = sum(1 for s in case["posts"] if s.get("evidence") or any(
        x.get("evidence") and x["url"] == s["url"] for x in case["sightings"]))
    body = [hi, "",
            f"{case['brand']} is using \"{case['song']}\" by {act.act} in its own promotion{where}{paid}. "
            "We have no record of a sync license for this use.", "",
            "What we've seen:", *lines]
    if case["views"] is not None and len(case["posts"]) > 1:
        body.append(f"That's at least {case['views']:,} views in all.")
    if shots:
        kept = ("a screenshot" if len(case["posts"]) == 1 else "screenshots of each one"
                if shots == len(case["posts"]) else "a screenshot of one of these" if shots == 1
                else f"screenshots of {shots} of these")
        body += ["", f"We have {kept} and can send {'it' if kept.startswith('a ') else 'them'}."]
    body += ["", "Could you advise on next steps? We'd like your view on a cease-and-desist versus asking for a "
                 "license fee, and what you need from us.", "", sender]
    subject = f"\"{case['song']}\" by {act.act}: {case['brand']} using it with no license on file"
    return subject, "\n".join(body)


def _pack_cell(value) -> str:
    return str(value).replace("|", "\\|") if value not in (None, "") else "-"


def write_pack(act, case, today) -> Path:
    """The evidence pack for one case, beside the act's handoffs. It lists the private evidence files."""
    from .exports import write_private
    folder = act.root / PACKS
    if folder.is_symlink():
        raise ValueError("Linked rights folders are not allowed")
    lines = [f"# Evidence pack: {case['brand']} using \"{case['song']}\" by {act.act}", "",
             f"Case {case['id']} · {case['status'].replace('-', ' ')} · prepared {today.isoformat()}", "",
             "We have no record of a sync license for this use.", "",
             "| Seen | Platform | Paid or organic | Views | Link | Evidence file |",
             "| --- | --- | --- | --- | --- | --- |"]
    for s in case["sightings"]:
        kind = {True: "paid ad", False: "organic"}.get(s["paid"], "unknown")
        found = "" if not s.get("evidence") else s["evidence"] + ("" if Path(s["evidence"]).is_file() else
                                                                    " (not found)")
        views = f"{s['views']:,}" if s["views"] is not None else ""
        lines.append("| " + " | ".join(_pack_cell(x) for x in (s["seen"], s["platform"], kind, views,
                                                                 s["url"], found)) + " |")
    if case["missing"]:
        lines += ["", "## Missing", *[f"- {m}" for m in case["missing"]]]
    return write_private(folder / f"{case['id']}.md", "\n".join(lines) + "\n")


def draft_lawyer(act, ref) -> dict:
    """Evidence pack plus a note to the manager's lawyer, queued for the manager's yes."""
    from .store import LocalStore
    data = load(act)
    today = local_day(act)
    case = _find(cases(act, data, today)["use"], ref)
    if case["status"] in ("licensed", "removed", "closed"):
        raise ValueError(f"{case['id']} is {case['status']}. Reopen it with rights status before drafting")
    contact = data["contacts"].get("lawyer")
    if not contact:
        raise ValueError(f"Save the lawyer's email first: mimh -a {act.slug} rights contact lawyer EMAIL "
                         "--name NAME --source \"where you read it\"")
    pack = write_pack(act, case, today)
    subject, body = lawyer_note(act, case, contact)
    row, msg = LocalStore(act.home, act).draft_rights_email(to=contact["email"], subject=subject, body=body,
                                                           source=contact["source"], case=case["id"],
                                                           purpose="lawyer")
    return {"case": case["id"], "code": row["id"] if row else None, "message": msg, "pack": pack}


def admin_batch(act, tags, contact) -> tuple:
    sender = act.decider.split()[0]
    hi = f"Hi {contact['name'].split()[0]}," if contact.get("name") else "Hi,"
    take = tags[:BATCH_LIMIT]

    def line(c):
        what = "video" if _youtube(c["platform"]) else "sound"
        credit = f"credited to \"{c['credited']}\"" if c["credited"] else "not credited to anyone"
        return (f"- {c['platform']} {what} {c['item']} · \"{c['song']}\" · {credit} · {_views(c['views'])} · "
                f"{c['action']}" + (f" · {c['url']}" if c["url"] else ""))
    sounds = [line(c) for c in take if not _youtube(c["platform"])]
    videos = [line(c) for c in take if _youtube(c["platform"])]
    these, are, them = ("This use", "is", "it") if len(take) == 1 else (f"These {len(take):,} uses", "are", "them")
    body = [hi, "",
            f"{these} of {poss(act.act)} music {are} credited to someone else or not linked to the official sound. "
            f"Could you claim, map or re-link {them}?"]
    if sounds:
        body += ["", "Sounds:", *sounds]
    if videos:
        body += ["", "YouTube:", *videos]
    from .outreach import campaigns
    official = []
    for song in dict.fromkeys(c["song"] for c in take):
        link = (campaigns(act).get(song) or {}).get("sound_url")
        if link:
            official.append(f"Official sound for \"{song}\": {link}")
    if official:
        body += ["", *official]
    known = [c["views"] for c in take if c["views"] is not None]
    if known:
        body += ["", f"About {sum(known):,} views ride on these."]
    if len(tags) > len(take):
        body.append(f"There are {len(tags) - len(take):,} more. We'll send them next.")
    body += ["", "Let us know if you need anything from us, like the ISRCs.", "", sender]
    subject = f"{act.act}: {_plural(len(take), 'mis-credited use')} to claim or re-link"
    return subject, "\n".join(body), [c["id"] for c in take]


def draft_admin(act) -> dict:
    """One batch request to the label or distributor's rights admin, biggest views first."""
    from .store import LocalStore
    data = load(act)
    tags = [c for c in cases(act, data)["tag"] if c["status"] == "open"]
    if not tags:
        raise ValueError("No open mis-tag cases to send")
    contact = data["contacts"].get("admin")
    if not contact:
        raise ValueError(f"Save the rights admin's email first: mimh -a {act.slug} rights contact admin EMAIL "
                         "--name NAME --source \"where you read it\"")
    tags.sort(key=lambda c: (-(c["views"] or -1), c["platform"].casefold(), c["item"]))
    subject, body, items = admin_batch(act, tags, contact)
    row, msg = LocalStore(act.home, act).draft_rights_email(to=contact["email"], subject=subject, body=body,
                                                           source=contact["source"], case="tag-batch",
                                                           purpose="admin", items=items)
    return {"code": row["id"] if row else None, "message": msg, "items": len(items), "open": len(tags)}


# ---------------- what the brief, the desk and the agents see ----------------

def _use_line(c) -> str:
    bits = [c["brand"], _plural(len(c["posts"]), "post")]
    if c["paid"]:
        bits.append(f"{c['paid']} paid")
    bits.append(_views(c["views"]))
    return " · ".join(bits)


def brief_items(act, today) -> list:
    """Open cases for the daily brief, one line each. Titles name songs only, never a counterparty."""
    if not _path(act).exists():
        return []
    data = load(act)
    all_ = cases(act, data, today)
    out = []
    for c in all_["use"]:
        if c["status"] not in ("open", "with-lawyer"):
            continue
        waiting = c["status"] == "with-lawyer"
        if waiting:
            step = "With the lawyer."
        elif c["note"] and c["note"]["status"] == "pending":
            step = f"The lawyer note {c['note']['code']} waits on your yes."
        else:
            step = f"Draft the lawyer note: mimh -a {act.slug} rights lawyer {c['id']}"
        lines = [f"{_post(s)} · {s['url']}" for s in c["posts"]]
        out.append({"title": f"Unlicensed use of {c['song']}", "detail": f"{_use_line(c)}. {step}", "due": "",
                    "id": c["id"], "high": bool(c["paid"]) and not waiting, "rank": 5 if waiting else 1,
                    "reason": "Unlicensed use", "card": {"lines": lines, "missing": c["missing"]}})
    tags = [c for c in all_["tag"] if c["status"] == "open"]
    if tags:
        known = [c["views"] for c in tags if c["views"] is not None]
        pending = {c["batch"]["code"] for c in tags if c["batch"] and c["batch"]["status"] == "pending"}
        step = (f"The batch {', '.join(sorted(pending))} waits on your yes." if pending else
                f"Draft the request: mimh -a {act.slug} rights admin")
        lines = [f"{c['platform']} {c['item']} · {c['song']} · {c['credited'] or 'no credit'} · {_views(c['views'])}"
                 for c in sorted(tags, key=lambda c: -(c["views"] or 0))[:20]]
        out.append({"title": f"Claim mis-tagged audio · {_plural(len(tags), 'item')}",
                    "detail": (f"About {sum(known):,} views ride on audio credited to someone else. " if known else
                               "Audio credited to someone else. ") + step,
                    "due": "", "id": "tags", "high": False, "rank": 3, "reason": "Mis-tagged audio",
                    "card": {"lines": lines, "missing": [f"{c['platform']} {c['item']}: {m}" for c in tags
                                                         for m in c["missing"]][:10]}})
    for c in all_["clear"]:
        if c["status"] in ("papered", "refused") and not c["flags"]:
            continue
        side = "Their use of" if c["direction"] == "in" else "A sample in"
        if any("came out" in f for f in c["flags"]):
            title, high, rank = f"Sample not cleared before release · {c['song']}", True, 1
        elif any("deadline" in f for f in c["flags"]):
            title, high, rank = f"Clearance deadline passed · {c['song']}", True, 1
        elif c["status"] == "agreed":
            title, high, rank = f"Paper the agreed clearance · {c['song']}", False, 2
        else:
            title, high, rank = f"Sample clearance · {c['song']}", False, 3
        detail = f"{side} {c['song']} · {c['who']} · {c['status']}" + (f" · deadline {c['deadline']}"
                                                                         if c["deadline"] else "")
        out.append({"title": title, "detail": detail, "due": c["due"], "id": c["id"], "high": high,
                    "rank": rank, "reason": "Sample clearance", "card": {"lines": c["flags"], "missing": []}})
    return out


def agent_view(act) -> list:
    """Case summaries an agent may read: no links, evidence files, contacts, sources, terms or fees."""
    if not _path(act).exists():
        return []
    all_ = cases(act)
    out = [{"id": c["id"], "type": "unlicensed use", "brand": c["brand"], "song": c["song"],
            "status": c["status"], "posts": len(c["posts"]), "paid_posts": c["paid"], "views": c["views"],
            "last_seen": c["last_seen"]} for c in all_["use"]]
    out += [{"id": c["id"], "type": "mis-tagged audio", "platform": c["platform"], "item": c["item"],
             "song": c["song"], "credited": c["credited"], "status": c["status"], "views": c["views"],
             "last_seen": c["last_seen"]} for c in all_["tag"]]
    out += [{"id": c["id"], "type": "sample clearance", "direction": c["direction"], "who": c["who"],
             "song": c["song"], "status": c["status"], "deadline": c["deadline"], "flags": c["flags"]}
            for c in all_["clear"]]
    return out


# ---------------- the command line ----------------

ACTIONS = ("list", "show", "use", "tag", "import", "clear", "contact", "lawyer", "admin", "status")


def register(sub):
    r = sub.add_parser("rights", help="rights desk: unlicensed use, sample clearance and mis-tagged audio")
    r.add_argument("action", nargs="?", choices=ACTIONS, default="list")
    r.add_argument("args", nargs="*", help="use BRAND SONG | tag ID [SONG] | import CSV | clear WHO SONG or ID | "
                                           "contact lawyer|admin EMAIL | lawyer CASE | admin | status CASE STATUS | "
                                           "show CASE")
    for f in ("url", "platform", "seen", "views", "evidence", "note", "source", "credited", "song", "sample",
              "terms", "fee", "deadline", "template", "released", "name"):
        r.add_argument("--" + f, default=None)
    r.add_argument("--issue", choices=ISSUES)
    r.add_argument("--direction", choices=["in", "out"], default="")
    r.add_argument("--status", dest="clear_status", choices=CLEAR_STATUS, help="clear: the clearance status")
    paid = r.add_mutually_exclusive_group()
    paid.add_argument("--paid", dest="paid", action="store_const", const=True, help="use: a paid ad")
    paid.add_argument("--organic", dest="paid", action="store_const", const=False, help="use: an organic post")
    r.set_defaults(paid=None)
    r.add_argument("--linked", action="store_true", help="tag: the sound is now linked to the official one")
    r.add_argument("--all", action="store_true", help="list: closed and resolved cases too")


def _need(args, n, usage):
    if len(args) not in (n if isinstance(n, tuple) else (n,)):
        raise ValueError("Use rights " + usage)


def _print_case(c):
    if c["type"] == "use":
        print(f"{c['id']}  {c['status'].replace('-', ' '):<12} \"{c['song']}\" · {_use_line(c)}"
              + (f" · note {c['note']['code']} {c['note']['status']}" if c["note"] else ""))
    else:
        credit = c["credited"] or "no credit"
        print(f"{c['id']}  {c['status']:<12} {c['platform']} {c['item']} · \"{c['song']}\" · {credit} · "
              f"{_views(c['views'])}" + (f" · batch {c['batch']['code']} {c['batch']['status']}" if c["batch"] else ""))


def _show(act, ref):
    data = load(act)
    all_ = cases(act, data)
    rows = all_["use"] + all_["tag"]
    if str(ref).startswith("clr-"):
        c = _find(all_["clear"], ref)
        print(f"{c['id']} · sample clearance ({c['direction']}) · {c['who']} · \"{c['song']}\" · {c['status']}")
        for k in ("sample", "terms", "fee", "deadline", "released", "template"):
            if c.get(k):
                print(f"  {k}: {c[k]}")
        for f in c["flags"]:
            print(f"  FLAG: {f}")
        for h in c["history"]:
            print(f"  {h['at']} {h['by']}: " + ", ".join(f"{k} {v[0] or '-'} → {v[1]}" for k, v in h["changes"].items())
                  + (f" ({h['evidence']})" if h["evidence"] else ""))
        return
    c = _find(rows, ref)
    _print_case(c)
    for s in c["sightings"]:
        if c["type"] == "use":
            what = _post(s)
        elif s["linked"]:
            what = f"{s['seen']} · linked to the official sound"
        else:
            what = f"{s['seen']} · credited {s['credited'] or 'to no one'} · {s['issue']} · {_views(s['views'])}"
        extra = [x for x in (s["url"], s.get("evidence") and "file " + s["evidence"], s.get("source")) if x]
        print(f"  {what}" + (" · " + " · ".join(extra) if extra else ""))
    if c["type"] == "use" and c["status_by"]:
        e = c["status_by"]
        print(f"  status {e['status'].replace('-', ' ')} since {e['at']}: {e['evidence']}")
    if c["type"] == "tag":
        print(f"  ask: {c['action']}")
    for m in c["missing"]:
        print(f"  missing: {m}")


def run(act, a) -> int:
    args, by = a.args, act.decider
    if a.action == "use":
        _need(args, 2, "use BRAND SONG --url LINK [--platform --seen --paid|--organic --views --evidence FILE]")
        row, added = log_use(act, args[0], args[1], url=a.url, platform=a.platform or "", seen=a.seen, paid=a.paid,
                             views=a.views, evidence=a.evidence, note=a.note, source=a.source, by=by)
        print(f"{'sighting added' if added else 'already recorded, no duplicate'} to {row['case']}")
        _print_case(_find(cases(act)["use"], row["case"]))
    elif a.action == "tag":
        _need(args, (1, 2), "tag ID SONG --platform P --credited NAME [--url --views --seen], or tag ID --linked "
                            "--source WHERE")
        row, added = log_tag(act, args[0], args[1] if len(args) > 1 else (a.song or ""),
                             platform=a.platform or "TikTok", url=a.url, credited=a.credited, issue=a.issue,
                             views=a.views, seen=a.seen, linked=a.linked, source=a.source, evidence=a.evidence, by=by)
        print(f"{'report added' if added else 'already recorded, no duplicate'} to {row['case']}")
        _print_case(next(c for c in cases(act)["tag"] if c["id"] == row["case"]))
    elif a.action == "import":
        _need(args, 1, "import CSV --source WHERE [--song --platform --seen]")
        path = Path(args[0]).expanduser()
        from .management import load_file
        named = re.search(r"\d{4}-\d{2}-\d{2}", path.name)
        res = import_tags(act, load_file(path), source=a.source, song=a.song or "", platform=a.platform or "",
                          seen=a.seen or (named.group(0) if named else ""))
        print(f"{res['added']} sightings added, {res['repeat']} already recorded, {res['official']} official "
              f"sound rows left out, {res['skipped']} rows without a usable ID or song")
    elif a.action == "clear":
        _need(args, (1, 2), "clear WHO SONG --direction in|out [--terms --fee --deadline], or clear ID --status S")
        row, what = clearance(act, args[0], args[1] if len(args) > 1 else "", direction=a.direction,
                              sample=a.sample, terms=a.terms, fee=a.fee, deadline=a.deadline, status=a.clear_status,
                              template=a.template, released=a.released, evidence=a.evidence or "", by=by)
        view = next(c for c in cases(act)["clear"] if c["id"] == row["id"])
        print(f"{row['id']}  {what} · {row['who']} · \"{row['song']}\" · {row['status']}"
              + "".join(f"\n  FLAG: {f}" for f in view["flags"]))
    elif a.action == "contact":
        _need(args, 2, "contact lawyer|admin EMAIL --name NAME --source WHERE")
        c = set_contact(act, args[0], args[1], name=a.name or "", source=a.source or "")
        print(f"{CONTACTS[args[0]]}: {c['name'] or c['email']} saved")
    elif a.action == "lawyer":
        _need(args, 1, "lawyer CASE")
        res = draft_lawyer(act, args[0])
        print(f"evidence pack: {res['pack']}\n{res['message']}")
        if res["code"]:
            print(f"Read it with `mimh -a {act.slug} batch`, answer {res['code']} yes, then "
                  f"`mimh -a {act.slug} send {res['code']}`.")
        return 0 if res["code"] else 2
    elif a.action == "admin":
        _need(args, 0, "admin")
        res = draft_admin(act)
        print(f"{res['items']} of {res['open']} open items in the batch. {res['message']}")
        return 0 if res["code"] else 2
    elif a.action == "status":
        _need(args, 2, "status CASE open|with-lawyer|licensed|removed|closed --evidence WHAT")
        c = set_status(act, args[0], args[1], a.evidence or "", by=by)
        _print_case(c)
    elif a.action == "show":
        _need(args, 1, "show CASE")
        _show(act, args[0])
    else:
        all_ = cases(act)
        shown = 0
        for c in all_["use"] + all_["tag"]:
            if a.all or c["status"] in ("open", "with-lawyer"):
                _print_case(c)
                shown += 1
        for c in all_["clear"]:
            if a.all or c["status"] not in ("papered", "refused") or c["flags"]:
                print(f"{c['id']}  {c['status']:<12} {c['direction']} · {c['who']} · \"{c['song']}\""
                      + (f" · deadline {c['deadline']}" if c["deadline"] else "")
                      + "".join(f"\n  FLAG: {f}" for f in c["flags"]))
                shown += 1
        tags = [c for c in all_["tag"] if c["status"] == "open"]
        if tags:
            known = sum(c["views"] or 0 for c in tags)
            print(f"Mis-tagged: {_plural(len(tags), 'open item')}, about {known:,} views ride on them.")
        if not shown:
            print("No open rights cases.")
    return 0
