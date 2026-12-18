"""A date-aware, explainable work list. No model scores, hidden dismissals or external calls."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import date, timedelta

from .boards import (COUNT_STALE_DAYS, DECISION_STAGES, cashflow, days_left, deal_board,
                     goal_board, receivables)
from .desks import SHOW_STEPS, advance_board, people_board, release_board, schedule, show_board, travel
from .post_mutes import reviews as mute_reviews
from .records import cash, history, local_day, read
from .rights import brief_items as rights_items
from .sources import day_of as _date, load, signal_board
from .store import LocalStore
from .threads import items
from .ticket_review import choose, reviewed_tour

HORIZON = 7
DEADLINES = {"usage_end":"Check end of usage", "paid_until":"Confirm paid media stops",
             "exclusive_end":"Check exclusivity expiry", "notice":"Review option or notice"}
BUCKETS = ("Urgent", "Today", "This week", "Review", "Later")


def _priority(days, high):
    if high or (days is not None and days < 0):
        return 0
    if days is None:
        return 3
    return 1 if days == 0 else 2 if days <= HORIZON else 4


def sort_key(r):
    return (r["priority"], r["rank"], r["days"] if r["days"] is not None else 999999,
            r["act"].casefold(), r["title"].casefold(), r["id"])


def _business(s, b, today, add):
    seen_pairs = set()
    for d in s["deals"]:
        rid, name = d["id"], d["name"]
        if d["stage"] in ("passed", "cancelled"):
            continue
        for conflict in d["conflicts"]:
            key = tuple(sorted([rid, conflict["id"]]))
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            other = b.get("deal", conflict["id"])
            pending = [a for a in (d, other) if a["stage"] in DECISION_STAGES]
            primary = pending[0] if pending else d
            if not pending and all(x["end"] and (x["exclusive_end"] or x["end"]) < today.isoformat()
                                   for x in (d, other)):
                continue
            add("Deals", f"Check {d['category'].lower()} exclusivity",
                f"{d['partner']} and {other['partner']} may overlap. Compare territories, dates and exceptions before agreeing.",
                primary["due"] if pending else "", primary["owner"], "deal", primary["id"],
                high=True, rank=0, reason="Potential conflict", related=other["id"] if primary == d else rid)
        if d["stage"] in DECISION_STAGES or (d["stage"] == "contracted" and d["next"]):
            add("Deals", d["next"] or f"Review {name}", f"{name} · {d['partner']} · {d['stage']}",
                d["due"], d["owner"], "deal", rid, rank=3)
        if d["gaps"] and d["stage"] != "complete":
            add("Deals", f"Review terms for {name}", ". ".join(d["gaps"]), "", d["owner"], "deal", rid,
                high=d["ai"] == "requested" or bool(d["interest"]), rank=2, reason="Check terms")
        for r in d["reminders"]:
            add("Deals", f"{DEADLINES[r['key']]} · {name}", d["usage"] or d["partner"], r["due"],
                d["owner"], "deal", rid, rank=1, milestone=r["key"])
        if d["unbilled"]:
            gap = d["unbilled"]
            add("Money", ("Reconcile excess billing" if gap < 0 else "Confirm billing schedule") + f" · {name}",
                f"{cash(abs(gap), d['currency'])} " + ("above the signed fee" if gap < 0 else "of the signed fee is unbilled"),
                "", d["owner"], "deal", rid, high=gap < 0, rank=3)
    for x in b.all("delivery"):
        if x["stage"] in ("delivered", "cancelled"):
            continue
        deal = b.get("deal", x["deal"])
        hold = deal["stage"] in ("passed", "cancelled")
        add("Deals", ("Resolve cancelled work · " if hold else "") + x["name"],
            f"{deal['partner']} · {deal['name']} · {x['stage']}", x["due"], x["owner"], "delivery", x["id"],
            rank=2, high=hold, reason="Deliverable")
    for r in s["invoices"]:
        if not r["remaining"]:
            continue
        label = {"disputed":"Review dispute", "fronted":"Check reimbursement"}.get(r["stage"],
                 "Follow up" if r["late"] else "Check payment" if r["due"] else "Set a due date")
        add("Money", f"{label} · {r['counterparty']}",
            f"{cash(r['remaining'],r['currency'])} open · {r['entry']}", r["due"],
            r["owner"], "invoice", r["id"], high=r["stage"]=="disputed", rank=2,
            reason="Disputed" if r["stage"]=="disputed" else "Receivable")
    for x in b.all("expense"):
        if x["stage"] == "committed":
            add("Money", "Check expense · " + x["name"], f"{cash(x['amount'], x['currency'])} · {x['partner']}",
                x["due"], x["owner"], "expense", x["id"], rank=2)
    for x in b.all("right"):
        if x["stage"] == "not-applicable" or (x["stage"] == "verified" and not x["due"]):
            continue
        title = "Recheck" if x["stage"] == "verified" else "Check"
        add("Rights", f"{title} {x['check']} · {x['name']}", f"{x['isrc']} · {x['scope'] or x['stage']}",
            x["due"], x["owner"], "right", x["id"], high=x["stage"]=="issue", rank=1)
    for g in s["goals"]:
        if g["stage"] != "active":
            continue
        action = {"needs data":"Log first result", "refresh":"Refresh results", "target reached":"Review the win",
                  "behind":"Review campaign pace"}.get(g["status"], "Review results")
        if g["over"]:
            action = "Check budget overrun"
        add("Campaigns", f"{action} · {g['name']}", f"{g['metric']} · {g['status']}", g["due"],
            g["owner"], "goal", g["id"], high=g["over"], rank=4)
    for x in b.all("task"):
        if x["stage"] in ("open", "waiting"):
            add("Tasks", x["name"], x["notes"] or x["stage"], x["due"], x["owner"], "task", x["id"],
                high=x["priority"] == "high", rank=4)


def _road(s, act, today, add):
    for r in release_board(act, today):
        if not r["date"]:
            add("Releases", "Set a release date · " + r["title"], r["note"], tab="music")
        for x in r["steps"]:
            if x["status"] != "done":
                add("Releases", f"{r['title']} · {x['label'].split(' (')[0]}",
                    f"Release {r['date']} · {x['key']}", x["due"], tab="music", rank=4,
                    legacy={"action":"release", "title":r["title"], "step":x["key"]})
    for show in advance_board(act, today):
        for x in show["steps"]:
            if x["status"] != "done":
                add("Live", f"{show['city']} · {x['label'].split(' (')[0]}",
                    f"Show {show['date']} · {show['id']}", x["due"], tab="tour", rank=5,
                    legacy={"action":"show", "show":show["id"], "step":x["key"]})
    for show in show_board(act, today):
        if not show["closed"]:
            due = (date.fromisoformat(show["date"]) + timedelta(days=14)).isoformat()
            add("Live", f"Close out {show['city']}", "Still required · " + " · ".join(show["open"]), due, tab="tour",
                rank=4, show=show["id"],
                legacy={"action":"show","show":show["id"],
                        "step":next(k for k,v in SHOW_STEPS if v in show["open"])})
    for leg in travel(act):
        if leg["status"] != "booked" and leg["date"] >= today.isoformat():
            add("Live", f"Book {leg['leg']}", f"{leg['mode']} · {leg['id']}", leg["date"], tab="tour",
                legacy={"action":"travel","id":leg["id"]})
    for t in s["tour"]:
        if t["past"]:
            continue
        if t.get("unreachable"):
            add("Live", f"Review costs in {t['city']}", "This budget cannot break even at the current capacity."
                if t["cap"] else "Check door terms and costs. There is no modeled break-even.",
                t["date"], t["plan"]["owner"], "plan", t["plan"]["id"], high=True, rank=2, show=t["id"])
        if t.get("count_issues"):
            add("Live","Check ticket inputs · "+t["city"]," ".join(t["count_issues"]),t["date"],
                tab="tour",show=t["id"],reason="Ticket inputs")
        elif t["age"] is None or t["age"] > COUNT_STALE_DAYS or (t["delta"] or 0) < 0:
            add("Live", "Request a count · " + t["city"],
                "Count fell. Reconcile returns." if (t["delta"] or 0) < 0 else
                f"Last report {t['count_date'] or 'missing'}. Check with the promoter.",
                tab="tour", show=t["id"], reason="Ticket count")
        elif t["at_risk"]:
            add("Live", "Check ticket pace · " + t["city"],
                f"Latest pace suggests {t['projected']:,} against {t['target']:,} targeted. Review the local plan.",
                t["date"], tab="tour", show=t["id"], high=t["days"] <= HORIZON, rank=4)


def _team(s, act, today, add):
    store = LocalStore(act.home, act)
    approvals=store.approvals(None)
    selected=next((r for r in reversed(approvals) if r.get("key")==s["ticket_review"]["key"] and
                   r["status"]!="superseded"),None)
    if selected:
        s["ticket_status"]={k:selected[k] for k in ("id","status","answer","draft") if k in selected}
        draft=next((r for r in approvals if r["id"]==selected.get("draft")),None)
        if draft:
            s["ticket_status"]["draft_status"]=draft["status"]
    for x in approvals:
        if x["status"]!="pending":
            continue
        what = (x.get("call") or {}).get("question") or x.get("title") or x.get("subject") or "Review draft"
        add("Approvals", what, f"{x['kind'].replace('_', ' ')} · queued {x['created']} · {x['id']}",
            tab="outreach", high=x["kind"] == "decision", rank=3, approval=x, reason="Decision" if x["kind"] == "decision" else "Draft")
    for x in items(act):
        if x["status"] != "open" or x["kind"] not in ("action", "open_question"):
            continue
        confirm = x.get("due_basis") == "confirm" or (x.get("due") and not _date(x["due"]))
        add("Calls", x["what"], f"{x['transcript']} · line {x.get('line', '?')} · “{x['quote']}”",
            "" if confirm else x.get("due"), x.get("owner"), tab="overview", rank=4,
            reason=f"Confirm {x['due']}" if confirm else "From a call", legacy={"action":"call","id":x["id"],"assignable":x["kind"]=="action"})
    for p in people_board(act,today):
        due = date.fromisoformat(p["last_touch"]) + timedelta(days=p["cadence_days"])
        add("People", f"Check in with {p['person']}", f"{p['org']} · last contact {p['last_touch']}",
            due.isoformat(), tab="money", rank=6, legacy={"action":"touch", "name":p["person"]})
    for source in s["sources"]:
        if source["status"] != "current":
            add("Data", f"Refresh {source['source']}", source["error"] or "Last refresh is too old to act on.",
                tab="overview", rank=6, reason="Source check")


def snapshot(act, *, stamp=None, journal=True):
    stamp = time.time() if stamp is None else stamp
    today = local_day(act, stamp)
    b = read(act)
    invoices = receivables(b,today)
    snaps = load(act.home)
    signals, sources = signal_board(snaps,today,stamp)
    kpis = [{**v,"source":s["label"]} for s in snaps.values() if s.get("ok")
            for k,v in s.get("kpis",{}).items() if k in {"spotify-monthly-listeners","revenue","yt_per_hour","orders"}]
    s = {"slug":act.slug, "act":act.act, "owner":act.decider, "today":today.isoformat(),
         "timezone":act.timezone, "revision":b.revision, "deals":deal_board(b,today,invoices),
         "tour":reviewed_tour(b,today), "goals":goal_board(b,today), "cash":cashflow(b,today,invoices),
         "invoices":invoices, "records":b.data, "signals":signals, "sources":sources, "kpis":kpis,
         "activity":history(act) if journal else [], "focus":act.focus, "queue":[],
         "schedule":schedule(act,today)}

    def add(area, title, detail, due="", owner="", kind="", rid="", *, high=False, rank=5, reason="", **more):
        days = days_left(due,today)
        priority = _priority(days,high)
        if "legacy" in more or "approval" in more:
            ref = [act.slug,area,title,detail,due,owner,more]
            more["fingerprint"] = hashlib.sha256(json.dumps(ref,sort_keys=True).encode()).hexdigest()
        s["queue"].append({"act":act.act, "slug":act.slug, "owner":owner or act.decider, "area":area,
                           "title":title, "detail":detail, "due":due or "", "days":days, "kind":kind,
                           "id":rid, "rank":rank, "priority":priority, "bucket":BUCKETS[priority],
                           "reason":reason or area, **more})

    s["ticket_review"]=choose(act,today=today,tour=s["tour"])
    _business(s,b,today,add)
    _road(s,act,today,add)
    from . import tour as tour_desk
    try:
        tour_desk.contribute(s,act,today,add)
    except (ValueError, OSError) as err:
        add("Data", "Check tour files", str(err), high=True, reason="Source check")
    _team(s,act,today,add)
    from .workflows import contribute
    contribute(s,b,today,add)
    try:
        cases = mute_reviews(act, snaps, stamp)
    except ValueError as err:
        add("Data", "Check post reports", str(err), high=True, reason="Source check")
    else:
        for card in cases:
            if card["state"] == "open":
                add("Rights", f"Check muted audio on {card['platform']}", card["recommendation"],
                    kind="mute", rid=card["id"], high=True, rank=1, reason="Muted post", card=card)
    try:
        rights = rights_items(act, today)
    except ValueError as err:
        add("Data", "Check the rights file", str(err), high=True, reason="Source check")
    else:
        for r in rights:
            add("Rights", r["title"], r["detail"], r["due"], "", "rights", r["id"], high=r["high"], rank=r["rank"],
                reason=r["reason"], card=r["card"])
    s["queue"].sort(key=sort_key)
    return s


def queue(acts, *, owner="", area="", days=None, stamp=None):
    rows = [r for a in acts for r in snapshot(a,stamp=stamp,journal=False)["queue"]]
    if owner:
        rows = [r for r in rows if r["owner"].casefold() == owner.casefold()]
    if area:
        rows = [r for r in rows if r["area"].casefold() == area.casefold()]
    if days is not None:
        rows = [r for r in rows if r["priority"] == 0 or (r["days"] is not None and r["days"] <= days)]
    return sorted(rows,key=sort_key)


def agent_priorities(act):
    """Only counts by area and urgency. Never include manager notes, amounts or deals in the model input."""
    totals = {}
    for row in queue([act]):
        key = row["area"], row["bucket"]
        totals[key] = totals.get(key,0) + 1
    return [{"area":k[0], "when":k[1], "items":v} for k,v in totals.items()]


def describe(r):
    ref = f" [{r['kind']} {r['id']}]" if r["id"] else ""
    if r["kind"] == "mute":
        ref = f" [{r['id']}]"
    lines = [f"{r['bucket']:<10} {r['due'] or 'undated':<10}  {r['act']} · {r['owner']} · {r['area']}",
             r["title"], r["detail"] + ref]
    if r["kind"] == "mute":
        card = r["card"]
        for heading, facts in (("Playback evidence", card["facts"]), ("Other records for " + r["act"], card["context"])):
            if facts:
                lines.append(heading)
                for x in facts:
                    when = "imported " + x["imported"] if "imported" in x else x["at"][:10]
                    lines.append(f"{x['fact']} [{x['ref']} · {when}]")
        if card["missing"]:
            lines.extend(["Missing evidence", *card["missing"]])
    if r["kind"] == "rights":
        lines.extend(r["card"]["lines"])
        if r["card"]["missing"]:
            lines.extend(["Missing evidence", *r["card"]["missing"]])
    return "\n  ".join(lines)
