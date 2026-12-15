"""Local manager workflows. Keep this journal out of model and artist exports."""
from __future__ import annotations

from . import discovery, followup, intake, intelligence, laboratory, portal

LABELS = {"commitment":"Commitment", "opportunity":"Opportunity", "insight":"Insight",
          "experiment":"Experiment", "variant":"Variant", "bulletin":"Portal item"}
COMMANDS = {"discover":discovery, "inbox":followup, "scout":intake, "intelligence":intelligence, "lab":laboratory, "portal":portal}


def extend(kinds, schemas, field, choice):
    for module in (followup, intelligence, laboratory, portal):
        for kind, schema in module.schemas(field, choice).items():
            kinds[kind] = LABELS[kind]
            schemas[kind] = schema


def validate(b, kind, row, old, today, patch):
    if kind in ("commitment","opportunity"):
        followup.validate(b,kind,row,old,today,patch=patch)
    elif kind == "insight":
        intelligence.validate(b,kind,row,old,today)
    elif kind in ("experiment","variant"):
        laboratory.validate(b,kind,row,old,today)
    elif kind == "bulletin":
        portal.validate(b,kind,row,old,today)


def boards(book, today):
    return {**followup.board(book,today), "intelligence":intelligence.board(book,today),
            "experiments":laboratory.board(book,today), "portal":portal.board(book,today)}


def contribute(s, book, today, add):
    s.update(boards(book,today))
    for kind,area in (("commitment","Follow-through"),("opportunity","Opportunities")):
        for x in s["opportunities" if kind == "opportunity" else "commitments"]:
            if not x["review_on"]:
                continue
            add(area,x["name"],x["recommendation"],x["review_on"],x["owner"],kind,x["id"],
                high=x["urgent"],rank=1 if x["urgent"] else 3,reason=x["status"])
    for x in s.get("experiments",[]):
        if x["stage"]!="closed":
            add("Campaign lab","Review "+x["name"],x["recommendation"],x["due"],x["owner"],
                "experiment",x["id"],rank=4,reason=x["status"])
    for x in s.get("intelligence",{}).get("insights",[]):
        if x["status"] in {"Archived","Superseded"}:
            continue
        if x["review_on"] or x["status"]=="Conflict":
            add("Intelligence","Revisit "+x["name"],x["recommendation"],x["review_on"],
                book.act.decider,"insight",x["id"],rank=4,reason=x["status"],high=x["status"]=="Conflict")
