"""Project business records into a single network of portable Markdown files.

Business facts flow out to the vault, never back into the financial or approval
records. Human text has its own space below each managed block.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote

from . import calls, royalties, threads
from .briefing import snapshot
from .desks import people_board, release_board, travel
from .exports import artist_update
from .records import cash
from .sources import day_of
from .vault_files import digest, ident
from .vault_schema import CATEGORIES, link

RECORD_CATEGORIES = {"task":"Actions","right":"Rights","deal":"Deals","delivery":"Deliverables",
                     "invoice":"Receivables","expense":"Expenses","goal":"Campaigns","review":"Decisions"}
PLURAL = {"People":"Person","Companies":"Company","Places":"Place","Recordings":"Recording"}
WEEK_TAIL = ("\n\n## My notes\n\n### What changed this week?\n\n\n### Which trade-off needs a decision?\n\n"
             "\n### Who owns the next step?\n\n")


def text(value):
    """Flatten record text. Only the generator creates links, embeds, headings and HTML."""
    s=escape(" ".join(str(value).split()),quote=False)
    return (s.replace("[","&#91;").replace("]","&#93;").replace("\x60","&#96;")
             .replace("*","&#42;").replace("_","&#95;").replace("\\","&#92;"))


def join(*values):
    return " · ".join(str(v) for v in values if v is not None and v!="")


def section(title, rows):
    entries = [f"- {row}" for row in rows if row]
    return ["## "+title,"\n".join(entries)] if entries else []


def dates(props):
    return {k:v for k,v in props.items() if v is not None and v!="" and v!=[]}


def money(value,currency):
    return cash(value,currency) if value is not None and value!="" else "Not recorded"


def moment(value):
    d = day_of(value)
    return d.isoformat() if d else ""


class ArtistNotes:
    def __init__(self,files,act,stamp,*,quotes=False):
        self.f=files
        self.a=act
        self.slug=act.slug
        self.stamp=stamp
        self.quotes=quotes
        self.s=snapshot(act,stamp=stamp,journal=False)
        self.today=date.fromisoformat(self.s["today"])
        self.monday=self.today-timedelta(days=self.today.weekday())
        self.artist=link(files.name(self.uid("artist"),"References",act.act))
        self.refs={}
        self.record_names={}
        self.activities=defaultdict(list)
        self.actions={}
        self.clips={}
        self.weeks=self.ref_name("week",self.monday.isoformat(),
                                 join(self.monday.isoformat(),act.act,"Weekly review"))

    def uid(self,key):
        return self.slug+"/"+key

    def ref_name(self,kind,rid,title,folder="Notes"):
        name=self.f.name(self.uid(kind+"/"+rid),folder,title)
        self.record_names[kind,rid]=link(name)
        return link(name)

    def write(self,kind,rid,category,content,props=None,*,folder="Notes",title=None,tail=None):
        name=self.record_names.get((kind,rid))
        if not name:
            name=self.ref_name(kind,rid,title,folder)
        fields=dates({"categories":[link(category)],"artist":[self.artist],**(props or {})})
        for k in ("date","due","start","end","last"):
            if k in fields:
                self.f.day(fields[k])
        body="\n\n".join([join(self.artist,link(category))]+[x for x in content if x])
        target=self.f.note(self.uid(kind+"/"+rid),folder,name[2:-2],fields,body,slug=self.slug,
                           **({"tail":tail} if tail is not None else {}))
        self.activities[category].append(target)
        return target

    def entity(self,category,title,*,key=None,**params):
        if not title or str(title).casefold()=="unassigned: ask":
            return ""
        if category=="People" and ident(title)==ident(self.a.act):
            return self.artist
        key=key or ident(title)
        uid=category+"/"+key
        if uid not in self.refs:
            target=self.ref_name("ref",uid,title,"References")
            self.refs[uid]={"category":category,"key":uid,"title":title,"target":target}
        self.refs[uid].update({k:v for k,v in params.items() if v is not None and v!=""})
        return self.refs[uid]["target"]

    def people(self,*names):
        return list(dict.fromkeys(v for v in (self.entity("People",name) for name in names) if v))

    def relationships(self):
        self.manager=self.entity("People",self.a.decider)
        for p in people_board(self.a,self.today):
            org=self.entity("Companies",p["org"])
            self.entity("People",p["person"],org=org,last=p["last_touch"],cadence=p["cadence_days"])

    def render_refs(self):
        for ref in self.refs.values():
            cat=ref["category"]
            fields={k:ref[k] for k in ("org","last","isrc","loc") if ref.get(k)}
            lines=[]
            if ref.get("org"):
                lines.append(ref["org"])
            if ref.get("isrc"):
                lines.append("ISRC · "+text(ref["isrc"]))
            if ref.get("last"):
                lines.append(join("Last contact",self.f.day(ref["last"]),f"Every {ref['cadence']} days"))
            if cat=="People":
                lines.extend(["## Meetings","![[Meetings.base#Person]]","## Actions","![[Actions.base#Person]]"])
            if cat=="Companies":
                lines.extend(["## Deals","![[Deals.base#Company]]"])
            if cat=="Recordings":
                lines.extend(["## Rights checks","![[Rights.base#Related]]"])
            lines.extend(["## Linked notes","![[Backlinks.base]]"])
            self.write("ref",ref["key"],cat,lines,fields,folder="References")

    def campaigns_and_business(self):
        records=self.s["records"]
        # Reserve related filenames first, independent of journal ordering.
        for kind in RECORD_CATEGORIES:
            for rid,x in records[kind].items():
                title=x.get("name") or x.get("entry") or x.get("decision") or rid
                if kind=="right":
                    title=join(title,x["check"].upper(),"Check")
                self.ref_name(kind,rid,join(self.a.act,title))
        for kind,category in RECORD_CATEGORIES.items():
            data={"invoice":"invoices","goal":"goals","deal":"deals"}.get(kind)
            rows=self.s[data] if data else records[kind].values()
            for x in rows:
                rid=x["id"]
                due=x.get("due") or ""
                owner=self.people(x.get("owner"))
                partner=self.entity("Companies",x.get("partner") or x.get("counterparty"))
                linked=self.record_names.get(("deal",x.get("deal")))
                status=x.get("stage")
                props={"people":owner,"due":due,"status":status,"org":partner,"related":linked,
                       "start":x.get("start"),"end":x.get("end"),"currency":x.get("currency"),"date":x.get("date")}
                lines=[join(status," / ".join(owner),partner,linked,self.f.day(due))]
                if kind=="deal":
                    props["type"]=x["kind"]
                    lines.append(join("Gross offer" if status not in ("contracted","complete") else "Agreed fee",
                                      money(x["fee"],x["currency"])))
                    lines.append(text(x["next"]))
                    lines.append(join(text(x["usage"]),text(x["territory"])))
                    lines+=section("Dates", [join(label,self.f.day(x[key])) for key,label in (
                        ("start","Starts"),("end","Ends"),("notice","Notice"),("usage_end","Usage ends"),
                        ("exclusive_end","Exclusivity ends"),("paid_until","Paid media ends")) if x[key]])
                    lines+=section("Potential conflicts",[join(self.record_names["deal",y["id"]],y["territory"])
                                                         for y in x["conflicts"]])
                    lines+=section("Terms to check",[text(gap) for gap in x["gaps"]])
                    lines+=section("Deliverables",[self.record_names["delivery",r["id"]] for r in x["deliveries"]])
                    lines+=section("Billing",[self.record_names["invoice",k] for k,v in records["invoice"].items()
                                               if v["deal"]==rid])
                elif kind=="invoice":
                    cur=x["currency"]
                    props.update(balance=str(x["remaining"]),amount=x["amount"])
                    lines.append(join("Invoiced "+money(x["gross"],cur),"Received "+money(x["paid"],cur),
                                      "Outstanding "+money(x["remaining"],cur)))
                    lines+=section("Receipts",[join(self.f.day(r["date"]),money(r["amount"],cur),
                                                    text(r["reference"])) for r in x["payments"]])
                    if x["commission"] is not None:
                        lines.append("Estimated commission · "+money(x["commission"],cur))
                elif kind=="expense":
                    props["amount"]=x["amount"]
                    lines.append(join(money(x["amount"],x["currency"]),self.f.day(x.get("paid"))))
                elif kind=="delivery":
                    lines.append(join("Sponsored",x["sponsored"],text(x["disclosure"])))
                elif kind=="right":
                    track=self.entity("Recordings",x["name"],key=x["isrc"],isrc=x["isrc"])
                    props.update(isrc=x["isrc"],type=x["check"],related=track)
                    lines.append(join(track,text(x["check"]).upper(),x["isrc"],text(x.get("scope",""))))
                elif kind=="review":
                    lines.append(join(self.f.day(x["date"]),text(x["decision"]),self.f.day(x["deadline"])))
                elif kind=="goal":
                    props.update(metric=x["metric"],result=int(x["total"]) if x["total"] is not None else None,
                                 target=int(x["target"]))
                    lines.append(text(x["hypothesis"]))
                    lines.append(join(text(x["metric"]),f"{x['total']} of {x['target']}" if x["total"] is not None
                                      else "No observation",text(x["status"])))
                    lines+=section("Observations",[join(self.f.day(y["date"]),y["total"],
                                            money(y["spent"],x["currency"]) if y["spent"] else "Spend unknown",
                                            text(y["evidence"])) for y in x["series"]])
                    lines.append(text(x.get("learning","")))
                if x.get("notes"):
                    lines.append(text(x["notes"]))
                lines+=["## Evidence",join(text(x["evidence"]),text(rid))]
                self.write(kind,rid,category,lines,props)

    def releases_and_road(self):
        for rel in release_board(self.a,self.today):
            day=rel.get("date")
            title=rel["title"]
            steps=[join(self.f.day(r["due"]),text(r["label"]),text(r["status"]),text(r["evidence"]))
                   for r in rel["steps"]]
            linked=[r["target"] for r in self.refs.values()
                    if r["category"]=="Recordings" and ident(r["title"])==ident(title)]
            lines=[join(self.f.day(day) or "Date unconfirmed",*linked)]+section("Release plan",steps)
            self.write("release",title,"Releases",lines,{"date":day,"type":text(rel.get("type") or ""),"related":linked},
                       title=join(self.a.act,title,"Release"))
        for s in self.s["tour"]:
            city=self.entity("Places",s["city"])
            venue=self.entity("Places",s.get("venue"),loc=city)
            name=join(s["date"],self.a.act,s["city"],s["venue"])
            lines=[join(self.f.day(s["date"]),venue,city)]
            if s["sold"] is not None:
                lines.append(join(f"{s['sold']} sold",f"Capacity {s['cap']}" if s["cap"] else "",
                                  self.f.day(s["count_date"]),text(s["count_source"])))
            for day, resolution in s.get("confirmed", {}).items():
                lines.append(join("Confirmed count", self.f.day(day), f"{resolution['sold']} sold",
                                  "Journal "+text(resolution["id"])))
            for day in s.get("disputes", {}):
                lines.append(join("Reports disagree",self.f.day(day),"Verify the count in Live shows"))
            plan=s["plan"]
            if plan:
                lines.append(join(f"Break-even at {s['break_even']} tickets" if s["break_even"] is not None
                                  else "No modeled break-even","Net at target "+money(s["margins"]["target"],plan["currency"])))
                lines.append(join("Budget source",text(plan["evidence"])))
            lines+=section("Still open",[join(self.f.day(q["due"]),text(q["title"])) for q in self.s["queue"]
                                           if q.get("legacy",{}).get("show")==s["id"]])
            self.write("show",s["id"],"Shows",lines,{"date":s["date"],"sold":s["sold"],"capacity":s["cap"],
                       "loc":[v for v in (city,venue) if v]},title=name)
        for trip in travel(self.a):
            self.write("trip",trip["id"],"Trips",[join(self.f.day(trip["date"]),text(trip["mode"]),text(trip["status"]))],
                       {"date":trip["date"],"status":text(trip["status"]),"type":text(trip["mode"])},
                       title=join(trip["date"],self.a.act,trip["leg"]))

    def meetings_and_approvals(self):
        from .store import LocalStore
        idx={x["name"]:x for x in calls.index(self.a)}
        by_call=defaultdict(list)
        for x in threads.items(self.a):
            by_call[x["transcript"]].append(x)
        for name in sorted(set(idx)|set(by_call)):
            info=idx.get(name,{})
            grouped=by_call[name]
            day=moment(info.get("date")) or moment(name)
            title=info.get("title") or Path(name).stem
            label=join(day,self.a.act,title)
            clip=self.ref_name("clip",name,join(label,"Source"),"Clippings")
            meeting=self.ref_name("meeting",name,join(label,"Meeting"))
            people=self.people(*(info.get("attendees") or []))
            # Content from a source is separate from a manager's meeting notes.
            evidence=[join("Transcript",text(name),self.f.day(day)),meeting]
            lines=[join(self.f.day(day) or "Meeting date unconfirmed",clip)]
            linked=defaultdict(list)
            for x in grouped:
                category={"action":"Actions","decision":"Decisions","open_question":"Actions"}[x["kind"]]
                owner=self.people(x.get("owner"))
                confirmed=x.get("due_basis")!="confirm"
                due=moment(x.get("due")) if confirmed else ""
                at=f"Line {x['line']}" if x.get("line") else "Check transcript"
                excerpt="Quote in local transcript"
                if self.quotes:
                    matches=threads._lines(self.a,name,x["quote"])
                    if any(not x.get("line") or x["line"]==n for n,_ in matches):
                        excerpt=f"“{text(x['quote'])}”"
                    else:
                        excerpt="Source unavailable or changed. Verify this item."
                evidence.append(join(at,excerpt))
                basis="Date requires confirmation" if not confirmed else self.f.day(due)
                proof=[text(x["what"]),join(" / ".join(owner),basis,text(x["status"])),
                       join(meeting,clip,at)]
                if x.get("evidence"):
                    proof.append(text(x["evidence"]))
                action=self.write("call",x["id"],category,proof,{"people":owner,"due":due,"date":day,
                            "status":x["status"],"related":[meeting,clip],"type":x["kind"].replace("_"," ")},
                            title=join(self.a.act,x["what"]))
                linked[category].append(join(action," / ".join(owner),basis))
            self.write("clip",name,"Clippings",evidence,{"date":day,"source":text(name),"related":meeting},folder="Clippings")
            for category,rows in linked.items():
                lines+=section(category,rows)
            if not grouped:
                lines.append("No reviewed action thread yet.")
            self.write("meeting",name,"Meetings",lines,{"date":day,"people":people,"type":"Call","related":clip},
                       tail="\n\n## My notes\n\n### Context\n\n\n### Next conversation\n\n")
        approvals=LocalStore(self.a.home,self.a).approvals(None)
        for x in approvals:
            name=(x.get("call") or {}).get("question") or x.get("title") or x.get("subject") or x["id"]
            self.ref_name("approval",x["id"],join(self.a.act,name,"Approval"))
        for x in approvals:
            day=moment(x["created"])
            name=(x.get("call") or {}).get("question") or x.get("title") or x.get("subject") or x["id"]
            lines=[text(name),join(self.f.day(day),self.manager,text(x["status"])),join("Approval code",text(x["id"])),
                   "Review and answer in the manager desk. Editing this page cannot approve a draft."]
            related=[]
            card=(x.get("call") or {}).get("card")
            if card:
                show=self.record_names.get(("show",card["show"]))
                if show:
                    related.append(show)
                    lines.append(show)
                lines+=section("Reported facts",[join(text(f["fact"]),text(f["ref"])) for f in card["facts"]])
                lines+=section("Items to check",[text(z) for z in card["conflicts"]+card["missing"]])
                lines+=["## Estimate",text(card["estimate"] or "Withheld pending evidence."),
                        "## Recommendation",text(card["recommendation"])]
            if x.get("answer"):
                lines+=["## Recorded answer",join(self.f.day(moment(x.get("decided_at"))),text(x["answer"]))]
            if x.get("draft") and ("approval",x["draft"]) in self.record_names:
                draft=self.record_names["approval",x["draft"]]
                related.append(draft)
                lines.append(join("Separate draft review",draft))
            self.write("approval",x["id"],"Approvals",lines,{"date":day,"people":self.manager,"status":x["status"],
                       "type":x["kind"].replace("_"," "),"related":related})
            if card and x["status"]=="decided":
                self.activities["Decisions"].append(self.record_names["approval",x["id"]])

    def statements(self):
        for r in royalties.recent(self.a):
            day=moment(r["saved_at"])
            lines=[join(self.f.day(day),f"{r['flagged']} of {r['rows']} lines flagged"),
                   "Reported earnings include adjustments and possible repeats. Check exceptions before treating any total as a payout."]
            for c,v in r["currencies"].items():
                diff="No control total" if v["difference"] is None else "Control difference "+v["difference"]
                lines.append(join(c,"Reported "+v["earnings"],"Unmatched "+v["unmatched"],diff))
            lines+=section("Questions to resolve",[join(text(k),n) for k,n in r["reasons"].items()])
            lines.append(join("Source SHA-256",r["source"]))
            self.write("statement",r["id"],"Statements",lines,
                       {"date":day,"source":r["source"],"rows":r["rows"],"flagged":r["flagged"]},
                       title=join(self.a.act,r["first_period"],r["last_period"],"Statement"))

    def queue_link(self,row):
        refs=self.record_names
        if row["kind"]:
            if row["kind"]=="plan":
                return refs.get(("show",row.get("show")))
            return refs.get((row["kind"],row["id"]))
        if row.get("approval"):
            return refs.get(("approval",row["approval"]["id"]))
        legacy=row.get("legacy",{})
        if legacy:
            k=legacy["action"]
            if k=="touch":
                return self.entity("People",legacy["name"])
            if k=="release":
                return refs.get(("release",legacy["title"]))
            return refs.get(("trip" if k=="travel" else k,legacy.get("id") or legacy.get("show")))
        return refs.get(("show",row.get("show")))

    def review(self):
        start=self.monday.isoformat()
        end=(self.monday+timedelta(days=6)).isoformat()
        lines=[join(self.f.day(start)+" to "+self.f.day(end),"As of "+self.f.day(self.s["today"]),self.manager)]
        priorities=[]
        for row in self.s["queue"]:
            if row["priority"]>2:
                continue
            target=self.queue_link(row)
            who=self.people(row["owner"])
            priorities.append(join(self.f.day(row["due"]) or row["bucket"],text(row["title"])," / ".join(who),target))
        lines+=section("Decisions and deadlines",priorities or ["No pressing items recorded."])
        money_rows=[]
        for cur,c in self.s["cash"].items():
            money_rows.append(join(cur,"Overdue "+money(c["late"],cur),
                                   "Due in 30 days "+money(c["due_in"],cur),
                                   "Committed out "+money(c["due_out"],cur)))
        lines+=section("Money",money_rows)
        lines+=section("Campaigns",[join(self.record_names["goal",g["id"]],text(g["metric"]),
                    f"{g['total']} of {g['target']}" if g["total"] is not None else "Needs data",
                    text(g["status"])) for g in self.s["goals"] if g["stage"]=="active"])
        lines+=section("Signals to check",[join(text(y["title"]),text(y["source"]),self.f.day(y["as_of"]))
                                            for y in self.s["signals"]])
        lines+=section("Meetings",self.activities["Meetings"][-5:])
        lines+=section("Statements",self.activities["Statements"][:3])
        self.write("week",start,"Reviews",lines,{"people":self.manager,"date":start,"start":start,"end":end},
                   tail=WEEK_TAIL)

    def render(self):
        self.relationships()
        self.campaigns_and_business()
        self.releases_and_road()
        self.meetings_and_approvals()
        self.statements()
        self.review()
        self.render_refs()
        card=artist_update(self.a,stamp=self.stamp)
        attachment=f"{self.slug} audience {digest(card)[:10]}.html"
        self.f.starter("Attachments/"+attachment,card)
        group="Creators" if self.a.talent=="creator" else "Artists"
        lines=[join(self.manager,self.weeks),join(text(self.a.genre),text(self.a.audience)),
               f"[Review the dated artist update](../Attachments/{quote(attachment)})"]
        lines+=section("Direction",[text(v) for v in self.a.focus])
        for category in ("Meetings","Decisions","Releases","Recordings","Shows","Deals","Campaigns",
                         "Receivables","Statements","Actions","People"):
            links=self.activities[category]
            if links:
                lines+=section(category,links[:8])
        lines+=["## Live views","![[Actions.base#Artist]]","![[Deals.base#Artist]]",
                "![[Meetings.base#Artist]]","![[Backlinks.base]]"]
        props=dates({"categories":[link("Roster"),link(group)],"type":self.a.talent,"people":self.manager,
                     "genre":text(self.a.genre),"topics":[text(v) for v in self.a.focus]})
        self.f.note(self.uid("artist"),"References",self.a.act,props,"\n\n".join(s for s in lines if s),
                    slug=self.slug)
        return self.artist,self.weeks
