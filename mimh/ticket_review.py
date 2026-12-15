"""A chief-of-staff decision from an artist's own ticket records.

This is the same implementation for the desk, local CLI and agent tool. It does
not use a model, read transcripts, copy source text or make external requests.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import date

from .boards import COUNT_STALE_DAYS, tour_plans
from .desks import shows
from .records import local_day, read

WORKFLOW = "ticket-pace-v1"
# House conventions. These are decision thresholds, not industry benchmarks.
NEAR_DAYS = 7
MAX_SPAN = 14
ORGANIC = ("instagram", "tiktok", "youtube shorts", "youtube", "threads", "bluesky")
TOOL = {"name":"review_ticket_pace",
        "description":("For a ticket pace decision, use the current artist's dated sales and budget. "
                       "This files one local manager review and ends the turn. No message, spending or approval. "
                       "Use once without arguments. Do not also ask_owner for this decision."),
        "input_schema":{"type":"object","properties":{},"additionalProperties":False}}


def fingerprint(value):
    raw=json.dumps(value,sort_keys=True,ensure_ascii=False,default=str,separators=(",",":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _id(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}",value):
        raise ValueError("Check the ID in the show or budget file")
    return value


def _city(s):
    name=" ".join(str(s.get("city") or "").split())
    # Only the public city and date may appear in the optional reminder.
    return name if re.fullmatch(r"[^\W\d_][\w .’'-]{0,63}", name) and "_" not in name else ""


def _issues(s,today):
    """Inspect the two distinct dates that drive the forecast. Keep amendments visible."""
    current=today.isoformat()
    days=defaultdict(list)
    conflicts,missing=[],[]
    for i,c in enumerate(s["counts"],1):
        if c["date"] > current:
            conflicts.append(f"Count {i} is future dated. Check the reporting date.")
        else:
            days[c["date"]].append((i,c))
    chosen=sorted(days)[-2:]
    for day in chosen:
        review = s.get("confirmed", {}).get(day)
        if review:
            days[day] = [(i, r) for i, r in days[day] if r["sold"] == review["sold"]
                         and str(r.get("source") or "").strip()]
    if not s["cap"]:
        missing.append("Room capacity is missing.")
    if not s["plan"] or not s["plan"].get("target"):
        missing.append("No explicit sales target in the show budget.")
    if not days:
        missing.append("No ticket counts through today.")
    elif len(days)<2:
        missing.append("Need a second distinct count date.")
    if s["age"] is not None and s["age"]>COUNT_STALE_DAYS:
        missing.append(f"The latest count is {s['age']} days old. Refresh it before forecasting.")
    if len(chosen)==2 and (date.fromisoformat(chosen[1])-date.fromisoformat(chosen[0])).days>MAX_SPAN:
        missing.append(f"The last two reports are more than {MAX_SPAN} days apart.")
    if s["cap"] and s["target"] and s["target"]>s["cap"]:
        conflicts.append("The stated target exceeds room capacity.")
    for day in chosen:
        amounts={r["sold"] for _,r in days[day]}
        if len(amounts)>1:
            conflicts.append(f"Reports disagree on {day}. Verify the right count in the show’s ticket history.")
        if s["cap"] and max(amounts)>s["cap"]:
            conflicts.append(f"The report for {day} exceeds room capacity.")
        if not any(str(r.get("source") or "").strip() for _,r in days[day]):
            missing.append(f"No source reference for {day}.")
    if (s["delta"] or 0)<0:
        conflicts.append("Reported sales fell. Check returns or corrections.")
    return [item for day in chosen for item in days[day]], conflicts, missing


def assess(s,today):
    """Suspend manager-facing forecasts when the evidence needs review."""
    if s["count_date"] in s.get("disputes", {}):
        s.update(sold=None, pct=None, needed=None, count_source="")
        if s.get("margins"):
            s["margins"]["current"] = None
    if s["days"]<=0:
        return
    _,conflicts,missing=_issues(s,today)
    s["count_issues"]=conflicts+missing
    if conflicts or missing:
        s.update(projected=None,pace=None,at_risk=False)
        if s.get("margins"):
            s["margins"]["pace"]=None


def reviewed_tour(book, today):
    """Return the same evidence-qualified figures to every manager-facing view."""
    tour = tour_plans(book, today)
    for show in tour:
        assess(show, today)
    return tour


def _card(act,s,today,announcement):
    counts,conflicts,missing=_issues(s,today)
    sid=_id(s["id"])
    city=_city(s)
    name=city or "Show "+sid
    place=f"{name} · {s['date']}"
    facts=[{"fact":place,"ref":"Show "+sid}]
    if s["cap"]:
        facts.append({"fact":f"{s['cap']:,} capacity","ref":"Show "+sid})
    for n,row in counts:
        ref=f"Show {sid} · count {n}"
        source=bool(str(row.get("source") or "").strip())
        review=s.get("confirmed", {}).get(row["date"])
        if review:
            ref += " · confirmation " + _id(review["id"])
        facts.append({"fact":f"{row['sold']:,} reported sold on {row['date']}",
                      "ref":ref+("" if source else " · no source")})
    plan=s["plan"]
    if plan and plan["target"]:
        facts.append({"fact":f"{s['target']:,} sales target","ref":"Budget "+_id(plan["id"])})
    channel=next((c for c in act.channels if isinstance(c,str) and c.casefold() in ORGANIC),"")
    if conflicts:
        state="conflict"
        next_move="Reconcile the promoter reports before changing the campaign."
    elif missing:
        state="incomplete"
        next_move="Verify the missing ticket data before changing the campaign."
    elif s.get("unreachable"):
        state="budget"
        next_move="Review costs and door terms with the team before allocating more money."
    elif s["at_risk"]:
        state="below"
        next_move="Review one unpaid local reminder with the artist."
    else:
        state="tracking"
        next_move="Keep the current plan and check the next promoter report."
    inference=None
    if not (conflicts or missing) and s["projected"] is not None:
        gap=s["target"]-s["projected"]
        gap_note=f"{gap:,} short of target" if gap>0 else "at or above target"
        inference=(f"At {s['pace']:.1f} tickets per day, the room would reach about {s['projected']:,}, "
                   f"{gap_note}. Straight-line estimate from the last two count dates.")
    if state=="below":
        if not announcement:
            missing.append("The public announcement has no confirmation.")
        if not channel:
            missing.append("No supported organic social channel is listed.")
        if not city:
            missing.append("Check the public city name.")
        if (act.rules or {}).get("no_tour_copy"):
            missing.append("The artist has paused tour copy.")
        if missing:
            next_move="Check publicity permissions and channels before preparing a reminder."
    can_draft=state=="below" and not missing
    question=f"Should we prepare a {name} reminder?" if can_draft else f"What does the {name} show need next?"
    card={"workflow":WORKFLOW,"act":act.slug,"as_of":today.isoformat(),"show":sid,"city":city,
          "date":s["date"],"state":state,"facts":facts,"missing":missing,"conflicts":conflicts,
          "estimate":inference,"recommendation":next_move,"channel":channel if can_draft else "",
          "question":question,
          "options":[f"Prepare an unpaid {channel} reminder for separate review" if can_draft
                     else next_move, "Hold for now"]}
    # Include hidden evidence changes in validity checks without publishing those values.
    card["key"]=fingerprint([card,counts,announcement,(plan or {}).get("evidence"),act.rules])
    risk={"conflict":0,"budget":1,"below":2,"incomplete":3,"tracking":4}[state]
    shortfall=(s["target"]-s["projected"])/s["target"] if state=="below" else 0
    priority=(state=="tracking",s["days"]>NEAR_DAYS,risk,-shortfall,s["date"],sid)
    return priority,card


def choose(act,*,today=None,tour=None):
    """Choose exactly one actionable show. No caller-supplied artist, evidence or ranking."""
    today=today or local_day(act)
    if tour is None:
        tour=reviewed_tour(read(act), today)
    source=shows(act)
    if len({s["id"] for s in source})!=len(source):
        raise ValueError("Check duplicate show IDs before making a recommendation")
    announcements={s["id"]:s.get("steps",{}).get("announce",{}).get("evidence") for s in source}
    results=[_card(act,s,today,announcements.get(s["id"])) for s in tour if s["days"]>0]
    if results:
        return min(results,key=lambda pair:pair[0])[1]
    card={"workflow":WORKFLOW,"act":act.slug,"as_of":today.isoformat(),"show":"","city":"","date":"",
          "state":"empty","facts":[],"missing":["No future show on file."],"conflicts":[],"estimate":None,
          "recommendation":"Enter the next confirmed show and its capacity.","channel":"",
          "question":"Is there a confirmed upcoming show to add?","options":["Check the booking sheet","Hold for now"]}
    card["key"]=fingerprint(card)
    return card


def describe(card, *, include_options=True):
    lines=[card["question"],f"{card['act']} · as of {card['as_of']}","Reported facts"]
    lines.extend(f"- {x['fact']} [{x['ref']}]" for x in card["facts"])
    if not card["facts"]:
        lines.append("- No dated evidence yet.")
    for label,field in (("Conflicts","conflicts"),("Missing or stale","missing")):
        if card[field]:
            lines+=[label,*["- "+v for v in card[field]]]
    lines+=["Estimate",card["estimate"] or "Withheld pending evidence.","Recommended next step",card["recommendation"]]
    if include_options:
        lines += [f"{letter}) {label}" for letter,label in zip("ab", card["options"])]
    return "\n".join(lines)


def require_current(act, card):
    current=choose(act)
    if card!=current:
        raise ValueError("Ticket evidence or priority changed. Refresh the show brief before deciding.")
    return current


def proposed(card):
    if not card.get("channel") or card["state"]!="below" or card["missing"] or card["conflicts"]:
        raise ValueError("This brief does not support a draft")
    day=date.fromisoformat(card["date"])
    label=f"{day.strftime('%B')} {day.day}, {day.year}"
    return {"title":f"Show reminder · {card['city']} · {card['date']}", "type":"post",
            "body":f"{card['city']}, we’re coming to see you on {label}. Who’s coming with you?",
            "media_url":"","channel":card["channel"],"review_key":card["key"]}


def register(sub):
    p=sub.add_parser("show-brief",help="one artist's ticket pace decision, with sources and gaps")
    p.add_argument("--queue",action="store_true",help="file one local decision for human review")
    p.add_argument("--json",action="store_true")
    h=sub.add_parser("handoff",help="write a reviewed copy for manual use only. Never sends.")
    h.add_argument("item",help="approved content or email code")


def run(act,args):
    from .store import LocalStore
    st=LocalStore(act.home,act)
    if args.cmd=="handoff":
        print(st.handoff(args.item))
        return 0
    card=choose(act)
    result={"card":card}
    if args.queue:
        item=st.file_review(card)
        result.update(code=item["id"],status=item["status"])
    if args.json:
        print(json.dumps(result,ensure_ascii=False,indent=2))
    else:
        print(describe(card))
        if args.queue:
            print(f"{result['code']} · {result['status']} · no outbound action")
    return 0
