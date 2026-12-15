"""Human reconciliation of inconsistent promoter reports.

All original reports remain in the show file. The journal records a choice for
one day's exact reports. An additional report reopens only that day's dispute.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict

from .records import record


def _basis(act, show, day, reports):
    data = [act.slug, show["id"], show["date"], day, reports]
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _reported(show, day):
    return [c for c in show.get("counts", []) if c["date"] == day]


def validate(book, row, show):
    day = row["date"]
    reports = _reported(show, day)
    if day > show["date"] or len({v["sold"] for v in reports}) < 2:
        raise ValueError("Choose a disputed count date through the show date")
    if row["basis"] != _basis(book.act, show, day, reports):
        raise ValueError("Ticket reports changed. Refresh and compare the counts again.")
    sold = int(row["sold"])
    if not any(v["sold"] == sold and str(v.get("source") or "").strip() for v in reports):
        raise ValueError("Choose a reported count with a source. Log a corrected report first if needed.")
    if show.get("cap") and sold > show["cap"]:
        raise ValueError("The confirmed count must fit within capacity")
    if len(row["evidence"]) < 8:
        raise ValueError("Add a confirmation reference of at least eight characters")
    if any(x["basis"] == row["basis"] for x in book.all("confirmation")):
        raise ValueError("Already confirmed. Add a corrected source report before revising this day.")


def confirm(act, sid, day, sold, evidence, *, by, basis=None, revision=None):
    from .desks import shows
    if not day or not sid or not str(sold).strip():
        raise ValueError("Specify show ID, reported count and --date YYYY-MM-DD")
    show = next((s for s in shows(act) if s["id"] == sid), None)
    if show is None:
        raise ValueError("Choose a show from this artist's file")
    if basis is None:
        basis = _basis(act, show, day, _reported(show, day))
    change = {"kind": "confirmation", "set": {
        "show": sid, "date": day, "sold": sold, "basis": basis, "evidence": evidence}}
    return record(act, [change], by=by, expected=revision)["results"][0]["record"]


def daily_counts(book, show, today):
    """Keep a derived daily series plus a map of current decisions and unresolved dates."""
    reports = defaultdict(list)
    for row in show.get("counts", []):
        if row["date"] <= min(today.isoformat(), show["date"]):
            reports[row["date"]].append(row)
    reviews = {r["basis"]: r for r in book.all("confirmation") if r["show"] == show["id"]}
    daily, confirmed, disputes = [], {}, {}
    for day, rows in sorted(reports.items()):
        choice = rows[-1]
        if len({r["sold"] for r in rows}) > 1:
            basis = _basis(book.act, show, day, rows)
            proof = reviews.get(basis)
            selected = next((r for r in reversed(rows) if proof and str(r["sold"]) == proof["sold"]
                             and str(r.get("source") or "").strip()), None)
            if selected is None:
                disputes[day] = basis
            else:
                confirmed[day] = {"id": proof["id"], "sold": selected["sold"]}
                choice = selected
        daily.append(choice)
    return daily, confirmed, disputes
