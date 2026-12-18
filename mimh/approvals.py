"""Local manager review. A decision and an approved piece of copy are different records.

The legacy approvals file remains readable. An SQLite writer lock serializes
read-modify-replace across processes. Hashes guard consistency, not identity.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager

from . import ticket_review
from .ticket_review import fingerprint

BACKLOG_LIMIT = 10
LETTERS = "abcd"
YES = {"y","yes","approve","approved","ok"}
NO = {"n","no","reject","rejected","kill"}
DRAFT_FIELDS = {"content":("title","channel","type","body","media_url"),
                "email_draft":("to","subject","body"),
                "bounty":("title","body","listing"),
                "invoice":("to","subject","body","number"),
                "fan_campaign":("title","body","agent_text","email_body","data","audience","counts",
                                "audience_sha256","campaign")}
TERMS_LIMIT = 200


def _now():
    return time.strftime("%Y-%m-%d %H:%M")


def _slugged(act,row):
    return {"act":act.slug,"kind":row["kind"],
            **{k:row.get(k,"") for k in DRAFT_FIELDS[row["kind"]]}}


def _signature(act,row):
    parts=[_slugged(act,row),row.get("review_key"),row.get("source")]
    if row.get("manager_terms"):
        parts.append(row["manager_terms"])   # the manager's own money words, bound to this exact copy
    return fingerprint(parts)


def _identity(row):
    """Retries with another run ID, title, spacing or provenance do not create another draft.

    A chat reply carries `ref`, the message it answers. Two requests that get the same reply text
    ("Got it. I passed this to Dana.") stay two drafts; the same message read twice stays one."""
    if row["kind"]=="bounty":
        return fingerprint(["bounty",row.get("listing")])
    if row["kind"]=="invoice":
        return fingerprint(["invoice",row.get("number"),row.get("to"),row.get("body")])
    if row["kind"]=="fan_campaign":
        return fingerprint(["fan_campaign",row.get("campaign")])   # one draft per signal
    keys=("channel","type","body","media_url") if row["kind"]=="content" else ("to","subject","body")
    parts=[row["kind"],*[" ".join(str(row.get(k,"")).split()).casefold() for k in keys]]
    if row.get("ref"):
        parts.append(row["ref"])
    return fingerprint(parts)


def _manager_terms(act,row,problems,kind):
    """Money words the manager set themselves (a campaign budget) pass the outreach rule. Nothing else does."""
    terms=row.get("manager_terms")
    if not terms or not any("deal terms" in x for x in problems):
        return problems
    if (row["kind"]!="email_draft" or not isinstance(terms,str) or len(terms)>TERMS_LIMIT or
            re.search(r"[\r\n\x00]",terms) or terms not in row["body"]):
        raise ValueError("The manager's budget line doesn't match this draft")
    rest=act.lint(row["subject"]+"\n"+row["body"].replace(terms,""),kind=kind)
    if any("deal terms" in x for x in rest):
        return problems
    return [x for x in problems if "deal terms" not in x]


def _problems(act,row):
    if row["kind"]=="bounty":
        from .bounty import check_listing
        return check_listing(act,row)
    if row["kind"]=="invoice":
        from .money import check_invoice_draft
        return check_invoice_draft(act,row)
    if row["kind"]=="fan_campaign":
        from .fans import check_campaign
        return check_campaign(act,row)
    if row["kind"]=="email_draft":
        if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[a-z]{2,}",row["to"],re.I):
            raise ValueError("Use one address from a verified page or thread")
        if not row["source"].strip():
            raise ValueError("Give the source of the address")
        if act.no_contact(row["to"]):
            raise ValueError("Address on the do-not-contact list")
        from .outreach import is_under18
        if is_under18(act,row.get("creator") or "",row["to"]):
            raise ValueError("Flagged under 18. No email goes to this creator or address")
        kind,subject="email",row["subject"]
    else:
        if act.channels and row["channel"] not in act.channels:
            raise ValueError("The channel must be listed in the artist's settings")
        kind,subject=row["type"],row["title"]
        if kind not in ("post","story","reply","ad","email"):
            raise ValueError("Unknown content type")
        if not row["channel"].strip():
            raise ValueError("A channel is required")
        if row["channel"].strip().casefold() in {"email","email list"}:
            kind="email"
    if not subject.strip() or not row["body"].strip() or re.search(r"[\r\n\x00]",subject):
        raise ValueError("Provide a single-line title or subject and a nonempty body")
    problems=_manager_terms(act,row,act.lint(subject+"\n"+row["body"],kind=kind),kind)
    if any(x.startswith("BLOCK") for x in problems):
        reason=next((name for name in ("deal terms","fake signal","paying for playlist","guarantee","tour or ticket",
                                       "Spark Ads","AI wording")
                     if any(name in x for x in problems)), "artist policy")
        raise ValueError(f"Blocked by the house rules ({reason}). Review the proposed text.")
    return problems


class ApprovalQueue:
    """Methods for LocalStore. None are advertised as answer or handoff tools to a model."""

    def _approval_rows(self):
        p=self.dir/"approvals.jsonl"
        if p.is_symlink():
            raise ValueError("Linked approval files are not supported")
        if not p.exists():
            return []
        try:
            rows=[json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
            if len({r["id"] for r in rows})!=len(rows):
                raise ValueError("Duplicate approval codes")
            if any(r.get("act",self.act.slug)!=self.act.slug for r in rows):
                raise ValueError("Approval belongs to another artist")
        except (json.JSONDecodeError,KeyError,TypeError) as exc:
            raise ValueError("Check approvals.jsonl. No records were rewritten.") from exc
        return rows

    @contextmanager
    def _review_lock(self):
        from .exports import write_private
        lock=self.dir/".review.sqlite3"
        if lock.is_symlink() or self.dir.is_symlink() or self.home.is_symlink():
            raise ValueError("Linked approval storage is not allowed")
        with closing(sqlite3.connect(lock,timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            rows=self._approval_rows()
            before=fingerprint(rows)
            yield rows
            if fingerprint(rows)!=before:
                if fingerprint(self._approval_rows())!=before:
                    raise ValueError("Approvals changed during review. Reload and check again.")
                write_private(self.dir/"approvals.jsonl","".join(
                    json.dumps(r,ensure_ascii=False)+"\n" for r in rows))

    def approvals(self,status="pending"):
        return [r for r in self._approval_rows() if status is None or r["status"]==status]

    def _insert(self,rows,kind,run_id,agent,**payload):
        aid=f"{kind[0]}{uuid.uuid4().hex[:7]}"
        while any(r["id"]==aid for r in rows):
            aid=f"{kind[0]}{uuid.uuid4().hex[:7]}"
        row={"id":aid,"kind":kind,"act":self.act.slug,"run":run_id,"agent":agent,
             "created":_now(),"status":"pending",**payload}
        rows.append(row)
        return row

    def _add_approval(self,kind,run_id,agent,**payload):
        if kind!="decision":
            raise ValueError("Use the draft queue for content and email")
        with self._review_lock() as rows:
            for r in rows:
                if r["kind"]==kind and r["run"]==run_id and r["status"]=="pending":
                    return r["id"]
            return self._insert(rows,kind,run_id,agent,**payload)["id"]

    def _add_relay_decision(self,card_id,digest,agent,call,version=""):
        """One decision per version of an Agent Relay card: (code, status, codes it replaced).

        The run ID carries the card's digest, so two different cards that reuse an id never share a decision.
        `version` orders the versions of one card (its `created` time, else the file's time). Only a newer
        version replaces a pending decision on an older one, so the decider never answers a question that has
        since changed, and a yes never lands on a different request. A version seen before keeps its row,
        whatever happened to it: a withdrawn question never comes back, even if relay progress is lost."""
        run_id=f"relay-{card_id}-{digest[:12]}"
        with self._review_lock() as rows:
            for r in rows:
                if r["kind"]=="decision" and r.get("relay_card")==card_id and r.get("relay_digest")==digest:
                    return r["id"],r["status"],[]
            siblings=[r for r in rows if r["kind"]=="decision" and r.get("relay_card")==card_id]
            newer=[r for r in siblings if str(r.get("relay_version",""))>str(version)]
            row=self._insert(rows,"decision",run_id,agent,call=call,relay_card=card_id,relay_digest=digest,
                             relay_version=str(version))
            if newer:      # an older version arrived late: it never becomes a question
                row.update(status="superseded",superseded_at=_now(),superseded_by=max(
                    newer,key=lambda r:str(r.get("relay_version","")))["id"])
                return row["id"],"superseded",[]
            replaced=[]
            for r in siblings:
                if r["status"]=="pending":
                    r.update(status="superseded",superseded_at=_now(),superseded_by=row["id"])
                    replaced.append(r["id"])
            return row["id"],"pending",replaced

    def _draft(self,rows,kind,run_id,agent,payload):
        proposed={"kind":kind,**payload}
        warnings=_problems(self.act,proposed)
        key=_identity(proposed)
        for r in rows:
            if r["kind"]!=kind:
                continue
            if _identity(r)==key and r["status"]!="superseded":
                # A fresh ticket decision can propose the same public words after a count
                # correction. An approval tied to the old evidence cannot authorize it.
                # Respect prior rejection or requested changes even if the numbers change.
                if proposed.get("review_key") and proposed["review_key"] != r.get("review_key"):
                    if r["status"] == "approved":
                        continue
                    if r["status"] == "pending":
                        raise ValueError(f"Review the matching pending draft {r['id']} first.")
                return r,False
            if proposed.get("media_url") and r.get("media_url")==proposed["media_url"]:
                raise ValueError("Media already reviewed or in the queue")
        if kind=="content" and sum(r["kind"]=="content" and r["status"]=="pending" for r in rows)>=BACKLOG_LIMIT:
            raise ValueError("The backlog rule limits pending content to ten items")
        row=self._insert(rows,kind,run_id,agent,lint=warnings,**payload)
        row["payload_sha256"]=_signature(self.act,row)
        return row,True

    def _submit(self,kind,run_id,persona,payload):
        try:
            with self._review_lock() as rows:
                row,added=self._draft(rows,kind,run_id,self.act.name(persona) if persona else None,payload)
        except (TypeError,ValueError,AttributeError) as exc:
            return "refused: "+str(exc)
        if not added:
            return f"already recorded as {row['id']} ({row['status']}). No duplicate created."
        warning=" ".join(row["lint"])
        return f"queued for {self.act.decider} as {row['id']} (needs approval). Nothing sent. {warning}".strip()

    def queue_content(self,*,run_id,persona,title,channel,body,media_url="",kind="post"):
        return self._submit("content",run_id,persona,dict(title=title[:120],channel=channel,body=body,
                                                           media_url=media_url,type=kind))

    def draft_email(self,*,run_id,persona,to,subject,body,source):
        return self._submit("email_draft",run_id,persona,dict(to=to.strip(),subject=subject,body=body,source=source))

    def draft_creator_email(self,*,run_id,to,subject,body,source,creator,campaign,terms=""):
        """A creator email written by code at the manager's command. Only this path carries their budget words."""
        payload=dict(to=to.strip(),subject=subject,body=body,source=source,creator=creator,campaign=campaign,
                     channel="ugc")
        if terms:
            payload["manager_terms"]=terms
        return self._submit("email_draft",run_id,"marketing",payload)

    def draft_rights_email(self,*,to,subject,body,source,case,purpose,items=()):
        """A rights note written by code at the manager's command: to their lawyer about one case, or to the
        rights admin about a batch. A newer draft for the same case and purpose replaces a pending one."""
        payload=dict(to=to.strip(),subject=subject,body=body,source=source,case=case,purpose=purpose,
                     channel="rights")
        if items:
            payload["items"]=list(items)
        try:
            with self._review_lock() as rows:
                row,added=self._draft(rows,"email_draft","rights","Rights desk",payload)
                if added:
                    for r in rows:
                        if (r is not row and r.get("channel")=="rights" and r.get("case")==case and
                                r.get("purpose")==purpose and r["status"]=="pending"):
                            r.update(status="superseded",superseded_at=_now(),superseded_by=row["id"])
        except (TypeError,ValueError,AttributeError) as exc:
            return None,"refused: "+str(exc)
        if not added:
            return row,f"already recorded as {row['id']} ({row['status']}). No duplicate created."
        return row,f"queued for {self.act.decider} as {row['id']} (needs approval). Nothing sent."

    def queue_bounty(self,*,run_id,song,title,body,listing,terms):
        """One listing for the manager's yes. One pending bounty per song."""
        with self._review_lock() as rows:
            if any(r["kind"]=="bounty" and r.get("song")==song and r["status"]=="pending" for r in rows):
                raise ValueError(f"A bounty for {song} is already waiting on {self.act.decider}")
            row,added=self._draft(rows,"bounty",run_id,self.act.name("marketing"),
                                  dict(song=song,title=title,body=body,listing=listing,terms=terms))
        return row,added

    def queue_fan_campaign(self,*,run_id,payload):
        """One fan campaign, written by code from one signal. The same signal again finds the same draft."""
        with self._review_lock() as rows:
            return self._draft(rows,"fan_campaign",run_id,None,payload)

    def file_review(self,card):
        """One active card per artist. Any materially changed inputs require new review."""
        with self._review_lock() as rows:
            ticket_review.require_current(self.act,card)
            existing = None
            for r in rows:
                is_ticket = r.get("workflow") == ticket_review.WORKFLOW
                if is_ticket and r.get("key") == card["key"] and r["status"] != "superseded":
                    existing = r
                elif r["status"] == "pending" and (is_ticket or (
                        r.get("review_key") and r["review_key"] != card["key"])):
                    r.update(status="superseded",superseded_at=_now())
            if existing:
                return existing
            call={"question":card["question"],"options":card["options"],"pick":0,
                  "unblocks":card["recommendation"],"cost":"No spending or outreach","card":card}
            return self._insert(rows,"decision","local-"+card["key"][:16],self.act.name("chief"),
                                call=call,key=card["key"],workflow=ticket_review.WORKFLOW)

    def _check_copy(self,row):
        if row.get("payload_sha256") and row["payload_sha256"]!=_signature(self.act,row):
            raise ValueError("Draft changed. Review a new copy before approval.")
        if row.get("review_key"):
            card=ticket_review.choose(self.act)
            if row["review_key"]!=card["key"] or any(
                    row.get(k)!=v for k,v in ticket_review.proposed(card).items()):
                raise ValueError("Ticket evidence changed. Refresh the show brief before approval.")
        _problems(self.act,row)

    def record_answer(self,item_id,answer,*,by):
        """Only an explicit local answer can approve the exact reviewed draft."""
        if not isinstance(answer,str) or not answer.strip() or not isinstance(by,str) or not by.strip():
            raise ValueError("Answer and decision maker required")
        with self._review_lock() as rows:
            hit=next((r for r in rows if r["id"]==item_id),None)
            if not hit:
                raise KeyError(f"no approval item {item_id!r}")
            if hit["status"]!="pending":
                raise ValueError(f"{item_id} was already answered or replaced ({hit['status']})")
            ans=answer.strip()
            if hit["kind"]=="decision":
                opts=hit["call"]["options"]
                if hit.get("workflow")==ticket_review.WORKFLOW:
                    if ans.lower() not in ("a","b"):
                        raise ValueError("Choose a or b. This decision cannot approve a post.")
                    if ans.lower()=="a":
                        card=ticket_review.require_current(self.act,hit["call"]["card"])
                        if opts!=card["options"] or hit["key"]!=card["key"]:
                            raise ValueError("Decision changed. Review the current show brief.")
                        if card["channel"]:
                            draft,_=self._draft(rows,"content",hit["run"],self.act.name("marketing"),
                                                ticket_review.proposed(card))
                            hit["draft"]=draft["id"]
                if ans[:1].lower() in LETTERS and (len(ans)==1 or not ans[1].isalpha()) and not ans[1:].startswith(") "):
                    i=LETTERS.index(ans[0].lower())
                    if i>=len(opts):
                        raise ValueError("Choose one of the offered options or write an answer")
                    ans=f"{LETTERS[i]}) {opts[i]}"+ans[1:]
                hit["status"]="decided"
            elif hit["kind"] in DRAFT_FIELDS:
                low=ans.casefold()
                hit["status"]="approved" if low in YES else "rejected" if low in NO else "changes"
                if hit["status"]=="approved":
                    self._check_copy(hit)
                    hit["payload_sha256"]=_signature(self.act,hit)
                    hit["approved_sha256"]=hit["payload_sha256"]
            else:
                raise ValueError("Unsupported approval kind")
            hit.update(answer=ans,original_answer=answer,decided_by=by,decided_at=_now())
            return hit

    def handoff(self,item_id):
        """Write a local copy of approved content for a person. No transport exists here."""
        from .exports import write_private
        if not re.fullmatch(r"[cebif][a-f0-9]{5,16}",item_id):
            raise ValueError("Choose a draft code, not a decision")
        with self._review_lock() as rows:
            row=next((r for r in rows if r["id"]==item_id),None)
            if (not row or row["kind"] not in DRAFT_FIELDS or row["status"]!="approved" or
                    row.get("answer","").casefold() not in YES or not row.get("decided_by")):
                raise ValueError("This draft needs explicit human approval")
            self._check_copy(row)
            if row.get("approved_sha256")!=_signature(self.act,row):
                raise ValueError("No matching review of this exact copy. Review a fresh draft.")
            path=self.act.root/"handoffs"/(item_id+".json")
            if path.parent.is_symlink() or path.is_symlink():
                raise ValueError("Linked handoff files are not allowed")
            payload={"mode":"manual-only","code":item_id,**_slugged(self.act,row)}
            body=json.dumps(payload,indent=2,ensure_ascii=False)+"\n"
            if path.exists():
                if path.read_text(encoding="utf-8")!=body:
                    raise ValueError("A different handoff already exists. Inspect it locally.")
                return path
            return write_private(path,body)

    def mark_resumed(self,run_id):
        with self._review_lock() as rows:
            for r in rows:
                if r["kind"]=="decision" and r["run"]==run_id and r["status"]=="decided":
                    r["resumed"]=True
