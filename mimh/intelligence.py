"""Dated, source-backed artist memory, derived exclusively for the local manager."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

AREAS = ("audience", "creative", "relationship", "career", "boundary", "campaign")


def schemas(Field, choice):
    return {"insight": {
        "area": choice("Area", " ".join(AREAS), "creative", required=True),
        "name": Field("Topic", required=True, hint="Use the same topic to compare different accounts."),
        "detail": Field("What did you learn?", "textarea", True),
        "action": Field("How should this change a decision?", "textarea"),
        "stage": choice("Confidence", "hypothesis confirmed archived", "hypothesis", required=True),
        "date": Field("Observed on", "date", True),
        "due": Field("Revisit on", "date"),
        "replaces": Field("Replaces an earlier insight", "ref:insight",
                          hint="Only a confirmed insight can replace the same topic."),
    }}


def _key(text):
    return " ".join(text.casefold().split())


def _topic(x):
    return x["area"], _key(x["name"])


def validate(book, kind, row, old, today):
    if row["due"] and row["due"] < row["date"]:
        raise ValueError("Review date must be on or after the observation")
    if old:
        if any(row[k] != old[k] for k in ("area","name","detail","action","replaces")):
            raise ValueError("Keep the original account. Add a new insight to change its meaning.")
        if row["date"] < old["date"] or _key(old["evidence"]) == _key(row["evidence"]):
            raise ValueError("Use a new reference and a date at least as recent as the original")
    if row["replaces"]:
        prior = book.get("insight", row["replaces"])
        if (row["stage"] == "hypothesis" or _topic(prior) != _topic(row)
                or row["date"] < prior["date"] or prior["id"] == row["id"]):
            raise ValueError("Confirm a newer observation of the same topic to replace this insight")
        if _key(prior["evidence"]) == _key(row["evidence"]):
            raise ValueError("Cite a new source for a change in direction")
    for x in book.all(kind):
        if x["id"] == row["id"]:
            continue
        if x["replaces"] == row["id"]:
            raise ValueError("This account was superseded. Record a new observation instead.")
        if _topic(x) == _topic(row) and _key(x["detail"]) == _key(row["detail"]) and (
                _key(x["evidence"]) == _key(row["evidence"])):
            raise ValueError("This observation is already on file")


def _terms(text):
    return {w for w in re.findall(r"[\w]+", text.casefold()) if len(w) > 2 and
            w not in {"and","the","for","with","from","this","that","will","our","not","are","can","new"}}


def board(book, today_date):
    from .threads import items
    prof = book.act
    rows = book.all("insight")
    # Replaced observations remain historical even when the successor is archived.
    retired = {x["replaces"] for x in rows if x["replaces"]}
    active = defaultdict(set)
    for x in rows:
        if x["stage"] == "confirmed" and x["id"] not in retired:
            active[_topic(x)].add((_key(x["detail"]), _key(x["action"])))
    insights = []
    for x in rows:
        due = x["due"]
        if x["id"] in retired:
            status, advice = "Superseded", "Use the later account."
        elif x["stage"] == "archived":
            status, advice = "Archived", "Historical context only."
        elif x["stage"] == "confirmed" and len(active[_topic(x)]) > 1:
            status, advice = "Conflict", "Compare sources and resolve differing accounts before using this."
        elif due and date.fromisoformat(due) <= today_date:
            status, advice = "Recheck", "Reconfirm this observation with the artist before relying on it."
        elif x["stage"] == "hypothesis":
            status, advice = "Hypothesis", "Check the source and ask the artist before treating this as direction."
        else:
            status, advice = "Confirmed", x["action"] or "Use this as context for the next review."
        insights.append({**x,"status":status,"review_on":due,"recommendation":advice})
    insights.sort(key=lambda x:(x["date"],x["id"]), reverse=True)

    lessons = []
    partners = defaultdict(list)
    for kind, closed in (("experiment",{"closed"}),("goal",{"closed"}),
                         ("opportunity",{"won","passed","lost"})):
        for x in book.all(kind):
            if kind == "opportunity":
                partners[_key(x["partner"])].append(x)
            if x["stage"] in closed:
                lessons.append({"kind":kind,"id":x["id"],"name":x["name"],"stage":x["stage"],
                                "lesson":x.get("learning") or x.get("outcome"),"evidence":x["evidence"]})
    relationships = []
    for records in partners.values():
        last = max(records,key=lambda x:x["date"])
        relationships.append({"partner":last["partner"],"last":last["date"],"total":len(records),
                              "contacted":sum(x["stage"]=="contacted" for x in records),
                              "won":sum(x["stage"]=="won" for x in records),
                              "records":[x["id"] for x in records]})
    # Matching supports discovery, never an automatic qualification or a claim of fit.
    related = {}
    for x in book.all("opportunity"):
        terms = _terms(" ".join(x[k] for k in ("partner","name","fit","channel")))
        related[x["id"]] = [i["id"] for i in insights if i["status"] == "Confirmed" and
                             (i["area"]=="boundary" or terms & _terms(i["name"]+" "+i["detail"]))]
    decisions = [{"name":d["what"],"evidence":f"{d['transcript']} · line {d['line']}"}
                 for d in items(prof) if d.get("kind")=="decision" and d.get("line")]
    return {"focus":prof.focus,"audience":prof.audience,"genre":prof.genre,
            "insights":insights,"lessons":lessons,"relationships":relationships,
            "decisions":decisions,"related":related}


def register(sub):
    p = sub.add_parser("intelligence",help="review the selected artist's local decision history and insights")
    p.add_argument("--area",choices=AREAS,help="show only insights for this area")
    p.add_argument("--search",help="filter observations, outcomes, partners and decisions")


def run(act,args):
    from .management import render
    from .records import local_day, read
    b = read(act)
    view = board(b,local_day(act))
    if args.area:
        view = {"insights":[x for x in view["insights"] if x["area"] == args.area]}
    if args.search:
        query = _key(args.search)
        view = {k:[r for r in rows if query in _key(" ".join(str(v) for v in r.values()))]
                for k,rows in view.items() if k in ("insights","relationships","lessons","decisions")}
    print(render({"artist":act.slug,"revision":b.revision,**view}))
    return 0
