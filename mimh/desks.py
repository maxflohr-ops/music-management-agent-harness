"""Desks: the parts of management that must be exact, so they are code, not judgment.

  Release war room   a dated countdown per release; a step is done only with evidence
  Metadata check     ISRC / ISWC format and check digit, duplicates, writer splits = 100%
  Tour close-out     per show: settlement, invoice, merch count, merch shipped, paid; evidence on each
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
import uuid
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

# ---- release war room -----------------------------------------------------------------
# (key, label, days relative to release day). House defaults; an act can override with
# releases[].steps = [{"key", "label", "offset"}].
RELEASE_STEPS = [
    ("final_assets", "Finalize masters, artwork and metadata (run `mimh metacheck`)", -28),
    ("press", "Send the press pitch (house target of four weeks)", -28),
    ("delivered", "Deliver to the distributor", -21),
    ("apple_pitch", "Send the Apple Music pitch through the distributor", -21),
    ("presave", "Publish the pre-save link", -14),
    ("spotify_pitch", "Submit Spotify editorial pitch (aim for at least 7 days before release)", -14),
    ("content", "Approve and queue three release clips", -7),
    ("day_one", "Approve release-day posts", -1),
    ("week_one", "Review week-one numbers", 7),
]


def _read_json(p: Path, default):
    if p.is_symlink():
        raise ValueError(f"Linked {p.name} files are not allowed")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as exc:
        raise ValueError(f"Check {p.name}. The file could not be read and was preserved.") from exc


def _write_json(p: Path, data) -> None:
    from .exports import write_private
    write_private(p, json.dumps(data, indent=1, ensure_ascii=False))


def release_board(act, today: date | None = None) -> list[dict]:
    """Every release in act.json with its steps, due dates and status."""
    today = today or date.today()
    state = _read_json(act.home / "releases.json", {})
    out = []
    for rel in act.releases or []:
        title = rel.get("title") or "untitled"
        try:
            day = date.fromisoformat(str(rel.get("date")))
        except ValueError:
            out.append({"title": title, "date": None, "steps": [], "note": "no release date set"})
            continue
        steps = [(s["key"], s["label"], int(s["offset"])) for s in rel.get("steps", [])] or RELEASE_STEPS
        rows = []
        for key, label, off in steps:
            due = day + timedelta(days=off)
            st = (state.get(title) or {}).get(key) or {}
            if st.get("done"):
                status = "done"
            elif due < today:
                status = "overdue"
            elif (due - today).days <= 3:
                status = "due soon"
            else:
                status = "open"
            rows.append({"key": key, "label": label, "due": due.isoformat(), "status": status,
                         "evidence": st.get("evidence", ""), "at": st.get("at", "")})
        out.append({"title": title, "date": day.isoformat(), "days_to_go": (day - today).days,
                    "type": rel.get("type", "release"), "steps": rows})
    return out


def release_tick(act, title: str, key: str, evidence: str) -> dict:
    """Mark a step done. No evidence, no done: a link, a confirmation id, a file path."""
    if len(evidence.strip()) < 8:
        raise ValueError("evidence required: a link, confirmation id or file path that proves the step")
    known = {r.get("title") for r in act.releases or []}
    if title not in known:
        raise KeyError(f"no release {title!r} in act.json; have {sorted(known)}")
    p = act.home / "releases.json"
    state = _read_json(p, {})
    target = next(r for r in act.releases if r.get("title") == title)
    keys = {s["key"] for s in target.get("steps", [])} or {k for k, _, _ in RELEASE_STEPS}
    if key not in keys:
        raise KeyError(f"no step {key!r}; have {sorted(keys)}")
    state.setdefault(title, {})[key] = {"done": True, "evidence": evidence.strip(), "at": time.strftime("%Y-%m-%d %H:%M")}
    _write_json(p, state)
    return state[title][key]


# ---- metadata check -----------------------------------------------------------------------
ISRC_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}\d{7}$")
ISWC_RE = re.compile(r"^T(\d{9})(\d)$")


def iswc_ok(iswc: str) -> bool:
    """ISWC T-123.456.789-C: check digit = (10 - (1 + sum(i * d_i)) mod 10) mod 10."""
    m = ISWC_RE.match(re.sub(r"[\s.\-]", "", iswc.upper()))
    if not m:
        return False
    digits = [int(c) for c in m.group(1)]
    total = 1 + sum((i + 1) * d for i, d in enumerate(digits))
    return (10 - total % 10) % 10 == int(m.group(2))


def metacheck(csv_text: str) -> dict:
    """Check a catalog CSV before delivery. Columns (any case): title, isrc, iswc, writers, splits, release_date.
    writers and splits are ';'-separated and line up: 'A; B' and '50; 50'."""
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")), strict=True)
    problems, seen, rows = [], {}, []
    try:
        fields = [(k or "").lower().strip() for k in (reader.fieldnames or [])]
        if len(fields) != len(set(fields)) or "" in fields:
            problems.append({"row": 1, "title": "header", "level": "BLOCK", "issue": "duplicate or blank header"})
        for i, row in enumerate(reader, 2):
            if None in row:
                problems.append({"row": i, "title": "row", "level": "BLOCK", "issue": "extra column"})
            rows.append({k.strip().lower(): (v or "").strip() for k, v in row.items() if k is not None})
    except csv.Error as e:
        problems.append({"row": reader.line_num, "title": "CSV", "level": "BLOCK", "issue": str(e)})
    if not rows:
        problems.append({"row": 1, "title": "catalog", "level": "BLOCK", "issue": "no recordings"})
    for i, r in enumerate(rows, start=2):
        t = r.get("title") or f"row {i}"
        if not r.get("title"):
            problems.append({"row": i, "title": t, "level": "BLOCK", "issue": "missing title"})
        isrc = re.sub(r"[\s\-]", "", r.get("isrc", "").upper())
        if not isrc:
            problems.append({"row": i, "title": t, "level": "BLOCK", "issue": "no ISRC"})
        elif not ISRC_RE.match(isrc):
            problems.append({"row": i, "title": t, "level": "BLOCK", "issue": f"ISRC {r['isrc']!r} is not CC-XXX-YY-NNNNN"})
        elif isrc in seen:
            problems.append({"row": i, "title": t, "level": "BLOCK", "issue": f"ISRC {isrc} also on row {seen[isrc]}"})
        else:
            seen[isrc] = i
        if r.get("iswc") and not iswc_ok(r["iswc"]):
            problems.append({"row": i, "title": t, "level": "BLOCK", "issue": f"ISWC {r['iswc']!r} fails its check digit"})
        elif not r.get("iswc"):
            problems.append({"row": i, "title": t, "level": "WARN", "issue": "no ISWC yet (ask the publisher or PRO)"})
        writers = [w.strip() for w in r.get("writers", "").split(";") if w.strip()]
        splits = [s.strip().removesuffix("%") for s in r["splits"].split(";")] if r.get("splits") else []
        if writers and (len({w.casefold() for w in writers}) != len(writers)
                        or len(r["writers"].split(";")) != len(writers)):
            problems.append({"row": i, "title": t, "level": "BLOCK", "issue": "duplicate or empty writer. Disambiguate names"})
        if not writers:
            problems.append({"row": i, "title": t, "level": "BLOCK", "issue": "no writers listed"})
        elif splits:
            try:
                vals = [Decimal(s.strip()) for s in splits]
                if any(not val.is_finite() or not 0 < val <= 100 or val.as_tuple().exponent < -12 for val in vals):
                    raise ValueError
            except (InvalidOperation, ValueError):
                problems.append({"row": i, "title": t, "level": "BLOCK", "issue": f"splits {r['splits']!r} are not numbers"})
            else:
                if len(vals) != len(writers):
                    problems.append({"row": i, "title": t, "level": "BLOCK",
                                     "issue": f"{len(writers)} writers but {len(vals)} splits"})
                elif sum(vals) != 100:
                    problems.append({"row": i, "title": t, "level": "BLOCK",
                                     "issue": f"writer splits add to {sum(vals):g}%, not 100%"})
        else:
            problems.append({"row": i, "title": t, "level": "WARN", "issue": "no writer splits (no split sheet on file?)"})
    blocks = sum(p["level"] == "BLOCK" for p in problems)
    return {"songs": len(rows), "blocks": blocks, "warns": len(problems) - blocks, "problems": problems,
            "verdict": "ready to deliver" if not blocks else f"not ready: {blocks} blocking problem(s)"}


# ---- tour close-out -------------------------------------------------------------------------
SHOW_STEPS = [("settlement", "Settlement sheet received and checked"), ("invoice", "Invoice sent to the promoter"),
              ("merch_count", "Merch counted in and out"), ("merch_ship", "Leftover merch shipped or stored"),
              ("paid", "Payment received")]


# Before the show: the advance. (key, label, days relative to show day)
SHOW_ADVANCE = [
    ("announce", "Announce the show and ticket link", -45),
    ("visa", "Check visa and work permit requirements (if crossing a border)", -30),
    ("travel", "Book travel and lodging", -21),
    ("rider", "Confirm rider, set times and load-in with the venue", -14),
    ("merch_arrival", "Get on-site confirmation of merch arrival", -3),
    ("guest_list", "Send the guest list", -2),
]


def advance_board(act, today: date | None = None) -> list[dict]:
    """Upcoming shows with each advance step: done (with evidence), overdue, due soon or open."""
    today = today or date.today()
    out = []
    for r in sorted(shows(act), key=lambda r: r["date"]):
        day = date.fromisoformat(r["date"])
        if day < today:
            continue
        steps = []
        for key, label, off in SHOW_ADVANCE:
            due = day + timedelta(days=off)
            st = r["steps"].get(key)
            status = ("done" if st else "overdue" if due < today else "due soon" if (due - today).days <= 3 else "open")
            steps.append({"key": key, "label": label, "due": due.isoformat(), "status": status,
                          "evidence": (st or {}).get("evidence", "")})
        out.append({"id": r["id"], "city": r["city"], "date": r["date"], "steps": steps})
    return out


def shows(act) -> list[dict]:
    rows = _read_json(act.home / "shows.json", [])
    if not isinstance(rows, list):
        raise ValueError("Check shows.json. Expected a list of shows.")
    seen = set()
    for r in rows:
        if (not isinstance(r, dict) or not all(isinstance(r.get(k), str) and r[k].strip()
                for k in ("id", "city", "date")) or not isinstance(r.get("counts", []), list)
                or not isinstance(r.get("steps", {}), dict)):
            raise ValueError("Check shows.json. Each show needs an ID, date, city and list of reports.")
        if r["id"] in seen:
            raise ValueError("Check duplicate show IDs before making a recommendation")
        seen.add(r["id"])
        if date.fromisoformat(r["date"]).isoformat() != r["date"]:
            raise ValueError("Check shows.json. Use YYYY-MM-DD dates.")
        if r.get("cap") is not None and (type(r["cap"]) is not int or r["cap"] <= 0):
            raise ValueError("Check shows.json. Capacity must be a positive whole number.")
        for count in r.get("counts", []):
            if (not isinstance(count, dict) or type(count.get("sold")) is not int or count["sold"] < 0
                    or not isinstance(count.get("date"), str) or not isinstance(count.get("source", ""), str)
                    or date.fromisoformat(count["date"]).isoformat() != count["date"]):
                raise ValueError("Check shows.json. Every report needs a date and non-negative whole count.")
        if any(not isinstance(step, dict) for step in r.get("steps", {}).values()):
            raise ValueError("Check shows.json. Invalid show step.")
    return rows


def show_add(act, city: str, day: str, venue: str = "", cap: int | None = None, tickets: str = "") -> dict:
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("Use YYYY-MM-DD for the show date")
    if cap is not None and (type(cap) is not int or cap <= 0):
        raise ValueError("Capacity must be a positive whole number")
    city, venue = city.strip(), venue.strip()
    if not city:
        raise ValueError("Provide the show city")
    rows = shows(act)
    key = (city.casefold(), day, venue.casefold())
    if any((r["city"].strip().casefold(), r["date"], r.get("venue", "").strip().casefold()) == key for r in rows):
        raise ValueError("Show already on the books. For two sets, include the set time in the venue label.")
    sid = f"s{uuid.uuid4().hex[:5]}"
    while any(r["id"] == sid for r in rows):
        sid = f"s{uuid.uuid4().hex[:5]}"
    row = {"id": sid, "city": city, "date": day, "venue": venue, "cap": cap, "tickets": tickets, "counts": [], "steps": {}}
    rows.append(row)
    _write_json(act.home / "shows.json", rows)
    return row


def show_tick(act, sid: str, step: str, evidence: str) -> dict:
    keys = [k for k, _ in SHOW_STEPS] + [k for k, _, _ in SHOW_ADVANCE]
    if step not in keys:
        raise KeyError(f"no step {step!r}; have {keys}")
    if len(evidence.strip()) < 8:
        raise ValueError("evidence required: settlement file, invoice number, tracking number, payment reference")
    rows = shows(act)
    hit = next((r for r in rows if r["id"] == sid), None)
    if not hit:
        raise KeyError(f"no show {sid!r}")
    if hit.setdefault("steps", {}).get(step, {}).get("evidence") == evidence.strip():
        return hit
    hit["steps"][step] = {"evidence": evidence.strip(), "at": time.strftime("%Y-%m-%d %H:%M")}
    _write_json(act.home / "shows.json", rows)
    return hit


def show_board(act, today: date | None = None) -> list[dict]:
    today = today or date.today()
    out = []
    for r in shows(act):
        if date.fromisoformat(r["date"]) > today:
            continue                      # close-out starts after the show
        left = [label for k, label in SHOW_STEPS if k not in r["steps"]]   # close-out steps only
        age = (today - date.fromisoformat(r["date"])).days
        out.append({**r, "open": left, "closed": not left, "days_since": age,
                    "flag": "overdue" if left and age > 14 else ("open" if left else "closed")})
    return sorted(out, key=lambda r: r["date"], reverse=True)


# ---- tour rooms: capacity, dated ticket counts, sell-through ------------------------------
def show_count(act, sid: str, sold: int, cap: int | None = None, day: str | None = None, source: str = "") -> dict:
    """Record a ticket count as the promoter sent it. Counts are dated, never overwritten."""
    rows = shows(act)
    hit = next((r for r in rows if r["id"] == sid), None)
    if not hit:
        raise KeyError(f"no show {sid!r}")
    if day and date.fromisoformat(day).isoformat() != day:
        raise ValueError("Use YYYY-MM-DD for the ticket count")
    if type(sold) is not int or sold < 0:
        raise ValueError("Sold count must be a non-negative whole number")
    from .records import local_day
    row = {"date": day or local_day(act).isoformat(), "sold": int(sold), "source": source.strip()}
    if cap is not None and (type(cap) is not int or cap <= 0):
        raise ValueError("Capacity must be a positive whole number")
    repeat = row in hit.setdefault("counts", [])
    if repeat and (cap is None or hit.get("cap") == cap):
        return hit
    if cap is not None:
        hit["cap"] = int(cap)
    if not repeat:
        hit["counts"].append(row)
    hit["counts"].sort(key=lambda c: c["date"])
    _write_json(act.home / "shows.json", rows)
    return hit


def tour_board(act, today: date | None = None, *, book=None) -> list[dict]:
    from .records import local_day, read
    from .count_review import daily_counts
    today = today or local_day(act)
    book = book or read(act)
    out = []
    for r in sorted(shows(act), key=lambda r: r["date"]):
        counts, confirmed, disputes = daily_counts(book, r, today)
        last = counts[-1] if counts else None
        cap = r.get("cap")
        sold = last["sold"] if last else None
        out.append({"id": r["id"], "date": r["date"], "city": r["city"], "venue": r.get("venue", ""), "cap": cap,
                    "sold": sold, "count_date": last["date"] if last else None,
                    "pct": (sold / cap) if cap and sold is not None else None, "tickets": r.get("tickets", ""),
                    "past": date.fromisoformat(r["date"]) < today, "counts": r.get("counts", []),
                    "daily_counts": counts, "confirmed": confirmed, "disputes": disputes})
    return out


# ---- travel legs ---------------------------------------------------------------------------
def travel(act) -> list[dict]:
    return _read_json(act.home / "travel.json", [])


def travel_add(act, day: str, leg: str, mode: str = "flight", detail: str = "") -> dict:
    date.fromisoformat(day)
    rows = travel(act)
    row = {"id": f"t{uuid.uuid4().hex[:5]}", "date": day, "leg": leg, "mode": mode, "detail": detail, "status": "to book"}
    rows.append(row)
    _write_json(act.home / "travel.json", sorted(rows, key=lambda r: r["date"]))
    return row


def travel_book(act, tid: str, evidence: str) -> dict:
    """Booked only with a confirmation: a record locator, booking number or receipt."""
    if len(evidence.strip()) < 5:
        raise ValueError("evidence required: the confirmation number or receipt")
    rows = travel(act)
    hit = next((r for r in rows if r["id"] == tid), None)
    if not hit:
        raise KeyError(f"no travel leg {tid!r}")
    hit.update(status="booked", evidence=evidence.strip())
    _write_json(act.home / "travel.json", rows)
    return hit


# ---- key people: last touch against cadence -------------------------------------------------
def people(act) -> list[dict]:
    return _read_json(act.home / "people.json", [])


def people_touch(act, person: str, org: str = "", cadence_days: int | None = None, day: str | None = None,
                 note: str = "") -> dict:
    rows = people(act)
    hit = next((r for r in rows if r["person"].lower() == person.lower()), None)
    if not hit:
        hit = {"person": person, "org": org, "cadence_days": cadence_days or 30}
        rows.append(hit)
    if org:
        hit["org"] = org
    if cadence_days:
        hit["cadence_days"] = int(cadence_days)
    hit["last_touch"] = day or date.today().isoformat()
    if note:
        hit["note"] = note
    _write_json(act.home / "people.json", rows)
    return hit


def people_board(act, today: date | None = None) -> list[dict]:
    today = today or date.today()
    out = []
    for r in people(act):
        since = (today - date.fromisoformat(r["last_touch"])).days if r.get("last_touch") else None
        late = since is None or since > int(r.get("cadence_days") or 30)
        out.append({**r, "days_since": since, "flag": "overdue" if late else "open"})
    return sorted(out, key=lambda r: -(r["days_since"] if r["days_since"] is not None else 10_000))


# ---- money owed in (the float) ----------------------------------------------------------------
MONEY_STAGES = ("fronted", "invoiced", "disputed", "collected")


def money(act) -> list[dict]:
    """Compatibility view for 0.1 callers. Use boards.receivables for exact calculations."""
    from .boards import receivables
    from .records import local_day, read
    return [{**r, "amount": float(r["gross"]), "balance": float(r["remaining"])}
            for r in receivables(read(act), local_day(act))]


def money_add(act, entry: str, counterparty: str, amount: float, currency: str = "USD", stage: str = "invoiced",
              *, due="", evidence="", reference="", deal="", rate="", excluded="") -> dict:
    from .records import record
    if stage not in MONEY_STAGES or stage == "collected":
        raise ValueError("Start with fronted, invoiced or disputed. Record a receipt to collect.")
    rid = "m" + uuid.uuid4().hex[:10]
    record(act, [{"kind": "invoice", "id": rid, "set": {
        "entry": entry, "counterparty": counterparty, "amount": str(amount), "currency": currency,
        "stage": stage, "due": due or "", "reference": reference or "", "deal": deal or "",
        "rate": str(rate or ""), "excluded": str(excluded or ""), "owner": act.decider,
        "evidence": evidence or "Manual entry · no external reference"}}])
    return next(r for r in money(act) if r["id"] == rid)


def money_stage(act, mid: str, stage: str, evidence: str = "") -> dict:
    from .records import local_day, read, record
    if stage not in MONEY_STAGES:
        raise ValueError(f"stage must be one of {MONEY_STAGES}")
    b = read(act)
    r = next((x for x in money(act) if x["id"] == mid), None)
    if r is None:
        raise KeyError(f"no money entry {mid!r}")
    if r["stage"] in ("collected", "void"):
        raise ValueError("Closed balance. Use a reversal for an incorrect receipt.")
    if stage == "collected":
        if len(evidence.strip()) < 5:
            raise ValueError("collected needs evidence: the payment reference")
        change = {"kind": "receipt", "set": {"invoice": mid, "date": local_day(act).isoformat(),
                  "amount": str(r["remaining"]), "reference": evidence, "evidence": evidence}}
    else:
        change = {"kind": "invoice", "id": mid, "edit": True,
                  "set": {"stage": stage, "evidence": evidence or "Manual change · no external reference"}}
    record(act, [change], expected=b.revision)
    return next(x for x in money(act) if x["id"] == mid)


# ---- one schedule: releases, shows, travel and dated actions ------------------------------------
def schedule(act, today: date | None = None) -> list[dict]:
    from .threads import items as thread_items
    rows = []
    for rel in release_board(act, today):
        if rel.get("date"):
            rows.append({"date": rel["date"], "kind": "release", "title": f"{rel['title']} out", "note": rel.get("type", "")})
        for s in rel.get("steps", []):
            if s["status"] != "done":
                rows.append({"date": s["due"], "kind": "release step", "title": s["label"].split(" (")[0],
                             "note": f"{rel['title']} · {s['status']}"})
    for s in shows(act):
        rows.append({"date": s["date"], "kind": "show", "title": f"{s['city']}" + (f" · {s['venue']}" if s.get("venue") else ""), "note": ""})
    for t in travel(act):
        rows.append({"date": t["date"], "kind": t.get("mode", "travel"), "title": t["leg"], "note": t["status"]})
    for a in thread_items(act):
        if a["kind"] == "action" and a.get("due") and a["status"] == "open" and a.get("due_basis") != "confirm":
            try:
                date.fromisoformat(a["due"])
            except ValueError:
                continue
            rows.append({"date": a["due"], "kind": "action", "title": a["what"], "note": a.get("owner", "")})
    return sorted(rows, key=lambda r: r["date"])
