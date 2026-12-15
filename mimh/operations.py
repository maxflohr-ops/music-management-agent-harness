"""Narrow, human-operated bridge to existing act workflows. It never resumes a model."""
from __future__ import annotations

from datetime import date

from .briefing import snapshot
from .desks import people_touch, release_tick, show_add, show_count, show_tick, travel_book
from .records import clean, local_day
from .store import LocalStore
from .threads import close_item, confirm_item


def complete(act, doc, *, by):
    if doc.get("format") != "mimh-operation-1" or doc.get("act") != act.slug:
        raise ValueError("Wrong act or format")
    data = doc.get("fields")
    if not isinstance(data,dict):
        raise ValueError("Missing form fields")
    data = {k:clean(v,k,600) for k,v in data.items()}
    s = snapshot(act,journal=False)
    if type(doc.get("revision")) is not int or doc["revision"] != s["revision"]:
        raise ValueError("This desk is out of date. Reload before saving.")
    now = local_day(act).isoformat()
    if doc.get("action")=="review-tickets":
        if not doc.get("fingerprint") or doc["fingerprint"]!=s["ticket_review"]["key"] or data:
            raise ValueError("Ticket evidence changed. Refresh the show brief before review.")
        LocalStore(act.home,act).file_review(s["ticket_review"])
        return
    if doc.get("action") == "confirm-count":
        from .count_review import confirm
        if not doc.get("fingerprint") or set(data) != {"show", "date", "sold", "evidence"}:
            raise ValueError("Review both reports and enter a confirmation reference")
        confirm(act, data["show"], data["date"], data["sold"], data["evidence"],
                basis=doc["fingerprint"], by=by, revision=doc["revision"])
        return
    if doc.get("action") == "new-show":
        if not data.get("city") or not data.get("date"):
            raise ValueError("Add city and show date")
        date.fromisoformat(data["date"])
        if any((row["city"].casefold(),row["date"],row["venue"].casefold()) ==
               (data["city"].casefold(),data["date"],data.get("venue","").casefold()) for row in s["tour"]):
            raise ValueError("Show already on the books")
        show_add(act,data["city"],data["date"],data.get("venue",""),int(data["cap"]) if data.get("cap") else None)
        return
    if doc.get("action") == "count":
        if not data.get("source") or not data.get("date") or data["date"] > now:
            raise ValueError("Provide a count source and date through today")
        row = next((t for t in s["tour"] if t["id"] == data.get("id")),None)
        if not row or data["date"] > row["date"]:
            raise ValueError("Check show and count dates")
        sold = int(data["sold"])
        if any(x["date"] == data["date"] and x["sold"] == sold and x["source"]==data["source"]
               for x in row["counts"]):
            raise ValueError("Count already logged")
        show_count(act,row["id"],sold,day=data["date"],source=data["source"])
        return
    ref = doc.get("fingerprint")
    row = next((q for q in s["queue"] if ref and q.get("fingerprint") == ref),None)
    if not row:
        raise ValueError("This item has changed or already closed. Refresh before acting.")
    if row.get("approval"):
        if doc.get("action") != "answer":
            raise ValueError("Choose a specific answer for this approval")
        st = LocalStore(act.home,act)
        st.record_answer(row["approval"]["id"],data["answer"],by=by)
        return
    item = row["legacy"]
    action = item["action"]
    if action != doc.get("action") and not (action == "call" and doc.get("action") == "confirm" and item.get("assignable")):
        raise ValueError("Choose an operation that matches this item")
    evidence = data.get("evidence","")
    if len(evidence) < 8:
        raise ValueError("Add the confirmation reference (at least eight characters)")
    if action == "show":
        show_tick(act,item["show"],item["step"],evidence)
    elif action == "release":
        release_tick(act,item["title"],item["step"],evidence)
    elif action == "travel":
        travel_book(act,item["id"],evidence)
    elif action == "call":
        if doc.get("action") == "confirm":
            confirm_item(act,item["id"],owner=data.get("owner",""),due=data.get("due",""),evidence=evidence)
        else:
            close_item(act,item["id"],evidence)
    elif action == "touch":
        people_touch(act,item["name"],note=evidence,day=now)
    else:
        raise ValueError("Unknown operation")
