"""Private follow-ups and opportunity review. Sources propose changes, never outcomes."""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
CLOSED = {"verified", "cancelled", "won", "passed", "lost"}
NEW = {"email": "commitment", "meeting": "commitment", "deal": "commitment", "opportunity": "opportunity"}
FRESH_DAYS = 7


def schemas(Field, choice):
    common = {
        "owner": Field("Owner", required=True),
        "due": Field("Next check", "date", hint="Required while active."),
        "date": Field("Evidence date", "date", True, hint="Date of the last observation or decision."),
        "deal": Field("Linked deal", "ref:deal"),
        "source": Field("Source alias", hint="Use a short code, without account details."),
        "thread": Field("Thread ID", hint="Stable ID within this source. Leave both blank for manual tracking."),
        "availability": choice("Source availability", "unknown current unavailable", "unknown"),
        "disputed": choice("Conflicting evidence", "no yes", "no", hint="Clear after checking conflicting reports."),
        "notes": Field("Notes", "textarea"),
    }
    return {
        "commitment": {
            "name": Field("Commitment", required=True),
            "partner": Field("Waiting on", required=True),
            "case_name": Field("Case name", hint="Use the same name for related commitments within this profile."),
            "opportunity": Field("Linked opportunity", "ref:opportunity"),
            "stage": choice("Stage", "open waiting replied verified cancelled", "open", required=True),
            "proof": Field("Verification reference", hint="Required to verify the result. Check more than a reply."),
            **common,
        },
        "opportunity": {
            "name": Field("Opportunity", required=True),
            "partner": Field("Organization or partner", required=True),
            "channel": choice("Type", "brand sync live press playlist collab other", "other", required=True),
            "stage": choice("Stage", "lead qualified contacted replied won passed lost", "lead", required=True),
            "market": Field("Market", hint="Venue city or target territory, if known. Use territory codes such as US for brand and sync leads."),
            "category": Field("Product category", hint="For brand and sync leads. Checked against exclusive holds."),
            "hold_check": choice("Exclusive hold check", "unchecked cleared", "unchecked",
                                 hint="Mark cleared, with new evidence, once an active hold is confirmed not to cover this lead."),
            "show_date": Field("Show date", "date", hint="Leave blank if unconfirmed."),
            "rating": choice("Fit rating", "unassessed maybe strong", "unassessed"),
            "deadline": Field("Submission deadline", "date"),
            "contact": Field("Contact or submission route", hint="Verify permission before outreach."),
            "fit": Field("Why this fits", "textarea", hint="Record a specific reason for this artist."),
            "outcome": Field("Outcome and learning", "textarea", hint="Required to close the opportunity."),
            **common,
        },
    }


HELD = {"brand", "sync"}


def _holds(deals, row, today_iso):
    """Active exclusive deals whose category and territory could cover this brand or sync lead.

    Returns (matches, unknown): matches name a category; unknown lists holds that apply in the
    lead's market while the lead's own category is blank. Missing evidence asks for review.
    """
    if row.get("channel") not in HELD or row.get("hold_check") == "cleared":
        return [], []
    partner = " ".join(row["partner"].casefold().split())
    category = " ".join(row.get("category", "").casefold().split())
    market = {m.strip().upper() for m in row.get("market", "").split(",") if m.strip()}
    matches, unknown = [], []
    for d in deals:
        if d["exclusive"] != "yes" or d["stage"] in {"cancelled", "passed"} or not d["category"]:
            continue
        if " ".join(d["partner"].casefold().split()) == partner:
            continue
        end = d["exclusive_end"] or d["end"]
        if end and end < today_iso:
            continue
        territory = {t.strip().upper() for t in d["territory"].split(",") if t.strip()}
        if market and territory and "WORLD" not in territory and market.isdisjoint(territory):
            continue
        hold = {"partner": d["partner"], "category": d["category"], "territory": d["territory"] or "any market",
                "end": end}
        if not category:
            unknown.append(hold)
        elif " ".join(d["category"].casefold().split()) == category:
            matches.append(hold)
    return matches, unknown


def _hold_text(h):
    until = f" through {h['end']}" if h["end"] else " with no end date"
    return f"{h['partner']}’s exclusive {h['category']} hold in {h['territory']}{until}"


def _identity(row):
    return tuple(" ".join(row[key].casefold().split()) for key in ("partner", "name"))


class _Import(dict):
    """Only the reviewed importer can supply the source cursor. No JSON field can set it."""


def validate(book, kind, row, old, today_iso, *, patch=None):
    source, thread = row["source"], row["thread"]
    if (source or thread) and not (TOKEN.fullmatch(source) and TOKEN.fullmatch(thread)):
        raise ValueError("Use a source and thread ID together, each up to 64 letters, digits, _ or -")
    if old.get("source") and (source, thread) != (old["source"], old["thread"]):
        raise ValueError("Keep the original source and thread ID")
    for other in ("commitment", "opportunity"):
        for x in book.all(other):
            if other == kind and x["id"] == row["id"]:
                continue
            if source and (source, thread) == (x["source"], x["thread"]):
                raise ValueError("Source thread is already tracked")
            if kind == other == "opportunity" and _identity(x) == _identity(row):
                raise ValueError("Opportunity already tracked for this partner. Update the existing record.")
    stage = row["stage"]
    if not row["date"] or row["date"] > today_iso or row["date"] < old.get("date", ""):
        raise ValueError("Use a dated observation through today, no earlier than the last evidence")
    if stage not in CLOSED and not row["due"]:
        raise ValueError("Set the next check while this item is active")
    if row["disputed"] == "yes" and stage in {"verified", "won"}:
        raise ValueError("Resolve conflicting evidence before verification")
    if old and (old["stage"] != stage or old["disputed"] != row["disputed"]) and (
            row["evidence"].casefold() == old["evidence"].casefold()):
        raise ValueError("Add a new evidence reference for this decision")
    if kind == "commitment":
        if stage == "verified":
            if len(row["proof"]) < 5 or row["proof"].casefold() in {"unknown", "pending", "later"}:
                raise ValueError("Verification needs specific proof of the result")
            if old and row["proof"].casefold() == old["evidence"].casefold():
                raise ValueError("Verify the result with new proof")
        elif row["proof"]:
            raise ValueError("Only a verified commitment can carry verification proof")
    else:
        if stage in {"qualified", "contacted", "won"} and (not row["contact"] or len(row["fit"]) < 5):
            raise ValueError("Record a contact and the artist fit before qualification or outreach")
        if stage == "qualified" and not isinstance(patch, _Import):
            if row["show_date"] and row["show_date"] < today_iso:
                raise ValueError("The show date has passed. Check for a new date or record the outcome.")
            if book.act.no_contact(row["contact"]) or row["disputed"] == "yes":
                raise ValueError("Check the contact policy and conflicting evidence before qualification")
        if stage in {"qualified", "contacted", "won"} and old.get("stage") != stage:
            matches, unknown = _holds(book.all("deal"), row, today_iso)
            if unknown and not matches:
                raise ValueError("Record the product category and check it against active exclusive holds first")
            if matches:
                raise ValueError("Check " + _hold_text(matches[0]) +
                                 ". Mark the hold check cleared with new evidence if it does not apply.")
        if stage in CLOSED and len(row["outcome"]) < 5:
            raise ValueError("Record the outcome before closing an opportunity")
        if stage not in CLOSED and row["outcome"]:
            raise ValueError("Use notes for an active opportunity")
    if isinstance(patch, _Import):
        row["_inbox"] = patch.cursor
    elif "_inbox" in old:
        row["_inbox"] = old["_inbox"]


def register(sub):
    p = sub.add_parser("inbox", help="review a private, artist-specific JSON export offline")
    p.add_argument("file", type=Path)
    p.add_argument("--partial", action="store_true", help="only update threads with new observations")
    p.add_argument("--commit", metavar="DIGEST", help="apply the exact preview after checking the source")
    p.add_argument("--by", default="local operator")


def _opportunity(act, r, today, deals=()):
    stage = r["stage"]
    if r["contact"] and act.no_contact(r["contact"]):
        return "contact restricted", "Check the artist’s contact restrictions. Hold outreach."
    matches, unknown = _holds(deals, r, today)
    if matches:
        return "exclusive hold", "Check " + _hold_text(matches[0]) + " before any pitch or reply."
    if unknown:
        return "category unknown", "Record the product category and check it against active exclusive holds."
    if stage == "replied":
        return "reply received", "Review the response and record the next decision."
    if stage == "contacted":
        return "awaiting reply", "Check the existing conversation before any follow-up."
    if r["deadline"] and r["deadline"] < today:
        return "deadline passed", "Verify an extension or record why the opportunity closed."
    if not r["contact"]:
        return "missing contact", "Find the authorized contact or submission route."
    if len(r["fit"]) < 5:
        return "fit unverified", "Compare the brief with the artist’s current goals and audience."
    if stage == "qualified":
        return "qualified", "Review the pitch and permissions before any outreach."
    return "review fit", "Check the contact, artist fit and restrictions before qualifying."


def _item(act, kind, r, today, deals=()):
    day = today.isoformat()
    cursor = r.get("_inbox", {})
    checked = cursor.get("checked", "")
    last = datetime.fromisoformat(checked).astimezone(ZoneInfo(act.timezone)).date() if checked else date.fromisoformat(r["date"])
    health = r["availability"]
    if health == "current" and not 0 <= (today - last).days <= FRESH_DAYS:
        health = "stale"
    out = {**r, "source_status": health, "urgent": False, "review_on": ""}
    if kind == "commitment":
        out.setdefault("case_name", "")
        out.setdefault("opportunity", "")
    if r["stage"] in CLOSED:
        return dict(out, status=r["stage"], recommendation="")
    due = r["due"]
    if r.get("deadline") and r["stage"] in ("lead", "qualified"):
        due = min(due, r["deadline"])
    expired = r.get("show_date") and r["show_date"] < day
    if r.get("show_date"):
        due = min(due, r["show_date"])
    if r["disputed"] == "yes":
        status, action = "conflicting evidence", "Reconcile the conflicting reports with the source before proceeding."
    elif health in {"unavailable", "stale"}:
        status, action = "source " + health, "Recheck the source. Keep the item open until the evidence is current."
    elif kind == "opportunity":
        status, action = _opportunity(act, r, day, deals)
    elif r["stage"] == "replied":
        status, action = "reply received", "Read the reply and verify the promised result before closing."
    elif r["stage"] == "waiting":
        status, action = "waiting", "Check the thread with " + r["partner"] + " before following up."
    else:
        status, action = "open", "Confirm the next step with " + r["partner"] + "."
    if expired:
        explanation = "The show date passed. Check for a new date or close the opportunity."
        if r["disputed"] == "yes" or health in {"stale", "unavailable"}:
            action = explanation + " " + action
        else:
            status, action = "show date passed", explanation
    early = r["disputed"] == "yes" or r["stage"] == "replied" or health in {"unavailable", "stale"}
    return dict(out, status=status, recommendation=action,
                review_on=min(day, due) if early else due, urgent=early or due < day)


def board(book, today_date):
    def rows(kind):
        deals = book.all("deal") if kind == "opportunity" else ()
        items = [_item(book.act, kind, r, today_date, deals) for r in book.all(kind)]
        return sorted(items, key=lambda r: (not r["urgent"], r["review_on"] or "z", r["name"], r["id"]))
    commitments = rows("commitment")
    cases = {}
    for item in sorted(commitments, key=lambda r: r["review_on"] or "z"):
        name = " ".join(item["case_name"].split())
        if not name:
            continue
        case = cases.setdefault(name.casefold(), {
            "name": name, "open": 0, "total": 0, "verified": 0, "next_id": "", "ids": [],
        })
        case["ids"].append(item["id"])
        case["total"] += 1
        if item["review_on"]:
            case["open"] += 1
            if not case["next_id"]:
                case["next_id"] = item["id"]
        elif item["stage"] == "verified":
            case["verified"] += 1
    return {"commitments": commitments, "opportunities": rows("opportunity"), "cases": list(cases.values())}


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _at(text):
    if not isinstance(text, str):
        raise ValueError("Use an ISO timestamp with a time zone")
    try:
        at = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        if at.tzinfo is not None:
            return at.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        pass
    raise ValueError("Use an ISO timestamp with a time zone")


def _token(value):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise ValueError("Use short source, thread and reference IDs")
    return value


def _events(act, data, now):
    keys = {"format", "artist", "source", "checked_at", "availability", "events"}
    if not isinstance(data, dict) or set(data) != keys or data["format"] != "mimh-inbox-1":
        raise ValueError("Use a mimh-inbox-1 file with only the documented fields")
    if data["artist"] != act.slug:
        raise ValueError("Wrong artist for this export")
    _token(data["source"])
    checked = _at(data["checked_at"])
    if checked > now:
        raise ValueError("The source check is in the future")
    rows = data["events"]
    if not isinstance(rows, list) or len(rows) > 1000:
        raise ValueError("Use an array of up to 1000 observations")
    if data["availability"] not in ("current", "unavailable") or (data["availability"] != "current" and rows):
        raise ValueError("Choose current or unavailable. An unavailable source cannot supply observations.")
    events = []
    for r in rows:
        if not isinstance(r, dict) or r.get("artist") != act.slug:
            raise ValueError("Check each observation's artist")
        kind = r.get("kind")
        if not isinstance(kind, str) or (kind not in NEW and kind not in ("reply", "conflict")):
            raise ValueError("Unknown observation kind")
        fields = {"artist", "ref", "thread", "kind", "at", "notes"}
        if kind in NEW:
            fields.update(("name", "partner", "due", "owner", "deal"))
            if kind == "opportunity":
                fields.update(("channel", "contact", "fit", "deadline", "market", "show_date", "rating"))
            else:
                fields.update(("waiting", "case_name", "opportunity"))
            if not r.get("name") or not r.get("partner"):
                raise ValueError("New work needs a name and partner")
        if set(r) - fields or type(r.get("waiting", False)) is not bool or any(
                not isinstance(v, str) for k, v in r.items() if k != "waiting"):
            raise ValueError("Check observation fields. Keep message bodies and private metadata out.")
        ref = _token(r.get("ref"))
        _token(r.get("thread"))
        at = _at(r.get("at"))
        if at > checked:
            raise ValueError("Observation postdates the source check")
        events.append((at, ref, r))
    return checked, sorted(events, key=lambda e: (e[0], e[1]))


def _changes(book, data, checked, events, today, partial):
    # A single journal change per thread, even for a long conversation.
    act, source, health = book.act, data["source"], data["availability"]
    zone = ZoneInfo(act.timezone)
    seen, tracked, pending, warnings = {}, {}, {}, []
    leads = {_identity(r) for r in book.all("opportunity")}
    for kind in ("commitment", "opportunity"):
        for row in book.all(kind):
            if row["source"] == source:
                tracked[row["thread"]] = (kind, row)
                seen.update(row.get("_inbox", {}).get("refs", {}))
    checked_iso = checked.isoformat(timespec="microseconds")
    skipped = 0
    for at, ref, event in events:
        event_hash = _digest(event)
        if ref in seen and seen[ref] != event_hash:
            raise ValueError("Conflicting copies of a source reference. Review the original.")
        if ref in seen:
            skipped += 1
            continue
        seen[ref] = event_hash
        thread, action = event["thread"], event["kind"]
        kind, old = tracked.get(thread, (NEW.get(action), {}))
        cursor = old.get("_inbox", {})
        when = at.astimezone(zone).date().isoformat()
        at_iso = at.isoformat(timespec="microseconds")
        if not kind:
            raise ValueError("Match replies and conflicts to a tracked thread first")
        if action in NEW and NEW[action] != kind:
            raise ValueError("Source thread already belongs to a different kind of record")
        if old.get("stage") in CLOSED:
            warnings.append(f"{source}/{ref} needs manual review on a closed record.")
            skipped += 1
            continue
        if checked_iso == cursor.get("checked", "") and old["availability"] != health:
            raise ValueError("Conflicting source availability at the same time")
        if (when < old.get("date", "") or checked_iso < cursor.get("checked", "") or
                at_iso < cursor.get("latest", "")):
            warnings.append(f"{source}/{ref} predates the current evidence. Kept the newer record.")
            skipped += 1
            continue
        if at_iso == cursor.get("latest"):
            raise ValueError("Resolve observations at the same time on one thread")
        if not old and kind == "opportunity":
            if _identity(event) in leads:
                warnings.append(f"{source}/{ref} matches an existing opportunity. Review it there.")
                skipped += 1
                continue
            leads.add(_identity(event))
        if action in NEW and old:
            raise ValueError("A tracked thread needs a reply or conflict, not another opening event")
        if thread not in pending:
            rid = old.get("id") or kind[:2] + "-" + _digest([act.slug, source, thread])[:20]
            pending[thread] = dict(kind=kind, id=rid, edit=bool(old), set=_Import())
        patch = pending[thread]["set"]
        if action in NEW:
            patch.update({k: v for k, v in event.items() if k not in {"artist", "ref", "at", "kind", "waiting"}})
            patch.setdefault("owner", act.decider)
            patch.setdefault("due", today)
            patch["source"] = source
            patch["stage"] = "lead" if kind == "opportunity" else "waiting" if event.get("waiting") else "open"
        else:
            if action == "conflict":
                patch["disputed"] = "yes"
            else:
                patch["stage"] = "replied"
            if event.get("notes"):
                patch["notes"] = (old.get("notes", "") + "\n" + event["notes"]).strip()
        patch.update(date=when, evidence=f"{action} · {source}/{ref} · {at.isoformat()}", availability=health)
        patch.cursor = {"latest": at_iso, "checked": checked_iso, "refs": {**cursor.get("refs", {}), ref: event_hash}}
        tracked[thread] = (kind, {**old, **patch, "_inbox": patch.cursor})

    if partial:
        return list(pending.values()), skipped, warnings
    for thread, (kind, row) in tracked.items():
        if thread in pending or row["stage"] in CLOSED:
            continue
        cursor = row.get("_inbox", {})
        if checked_iso == cursor.get("checked", "") and row["availability"] != health:
            raise ValueError("Conflicting source availability at the same time")
        if checked_iso <= cursor.get("checked", "") or checked.astimezone(zone).date().isoformat() < row["date"]:
            continue
        patch = _Import(availability=health, evidence=f"Source {source} · {health} · {checked.isoformat()}")
        patch.cursor = {**cursor, "checked": checked_iso}
        pending[thread] = dict(kind=kind, id=row["id"], edit=True, set=patch)
    return list(pending.values()), skipped, warnings


def ingest(act, data, *, commit=None, by="local operator", stamp=None, partial=False):
    """Bind confirmation to the artist, current revision, local day, exact feed and proposal."""
    from .records import read, record
    now = datetime.fromtimestamp(time.time() if stamp is None else stamp, timezone.utc)
    today = now.astimezone(ZoneInfo(act.timezone)).date()
    try:
        checked, events = _events(act, data, now)
        book = read(act)
        changes, skipped, warnings = _changes(book, data, checked, events, today.isoformat(), partial)
    except OverflowError as exc:
        raise ValueError("Check the source timestamps") from exc
    if (today - checked.astimezone(ZoneInfo(act.timezone)).date()).days > FRESH_DAYS:
        warnings.append("Source check is over seven days old. Verify current availability.")
    if data["availability"] == "unavailable":
        warnings.append("Source unavailable. Existing records remain open.")
    options = {"by": by, "expected": book.revision, "today": today}
    result = {"act": act.slug, "saved": False, "revision": book.revision, "base": book.revision, "results": []}
    if changes:
        result = record(act, changes, preview=True, **options)
    digest = _digest([today.isoformat(), data, result, partial])
    if commit is not None and changes:
        if commit != digest:
            raise ValueError("The preview changed. Review the export and current journal again.")
        result = record(act, changes, **options)
    return {**result, "digest": digest, "source": data["source"], "availability": data["availability"],
            "checked_at": checked.isoformat(), "warnings": warnings, "skipped": skipped}


def run(act, args):
    from .management import json_file, render
    path = Path(args.file).expanduser()
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Choose a regular, unlinked export")
    try:
        data = json_file(path)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Check the inbox JSON structure, size and duplicate keys") from exc
    print(render(ingest(act, data, commit=args.commit, by=args.by, partial=args.partial)))
    return 0
