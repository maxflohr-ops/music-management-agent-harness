"""Repeatable chief-of-staff evals. No credentials, external network, or live roster."""
import json
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from mimh import Agent, EventLog
from mimh.act import new_act
from mimh.briefing import snapshot
from mimh.cli import main
from mimh.desks import show_add, show_count, show_tick
from mimh.records import local_day, record
from mimh.store import LocalStore
from mimh.ticket_review import choose
from test_core import brain, tool
from test_management import change

SECRET = "PRIVATE-BUYER-NOTE-42"
TOOL = "review_ticket_pace"


def run(act,*args):
    return main(["-a",act.slug,*args])


def booked(act,*,city="Chicago",days=10,age=1,counts=(40,60),announce=True,cap=300,target=250):
    now=local_day(act)
    when=lambda delta:(now+timedelta(days=delta)).isoformat()
    sid=show_add(act,city,when(days),venue="Test venue",cap=cap)["id"]
    if announce:
        show_tick(act,sid,"announce",SECRET+" announcement")
    for i,n in enumerate(counts):
        show_count(act,sid,n,day=when(-age-7*(len(counts)-i-1)),source=SECRET)
    if target:
        record(act,[change("plan","plan-"+sid,show=sid,owner="Sam",target=str(target),ticket="20",costs="100",
                           evidence=SECRET+" budget")])
    return sid


def test_clean_priority_preview_and_one_queue_no_source_leak(act,capsys,monkeypatch):
    monkeypatch.setattr(socket,"create_connection",lambda *a,**k:pytest.fail("no connections allowed"))
    booked(act,city="Oakland",days=3,counts=(150,260))
    show=booked(act,city="Miami",days=15)
    assert run(act,"show-brief","--json")==0
    raw=capsys.readouterr().out
    card=json.loads(raw)["card"]
    assert card["show"]==show and card["state"]=="below"
    assert len(card["facts"])==5 and all(v["ref"] for v in card["facts"])
    assert not card["missing"] and not card["conflicts"]
    assert "about 106" in card["estimate"] and "250" in str(card["facts"])
    assert SECRET not in raw and "unpaid" in card["recommendation"]
    st=LocalStore(act.home,act)
    assert st.approvals()==[]
    for _ in range(2):
        assert run(act,"show-brief","--queue","--json")==0
    assert len(st.approvals())==1 and st.approvals()[0]["call"]["card"]==card
    assert SECRET not in st.batch()
    assert not (act.root/"handoffs").exists() and not (act.home/"outbox").exists()


def test_agent_stops_after_card_drop_later_tool_calls_and_replay(act):
    booked(act)
    follow=tool("ignored","draft_email",to="staff@demo.example",subject="Example",body="Hi",source="private")
    fake=brain([[tool("t1",TOOL),follow]])
    agent=Agent(act.work,act=act,persona="chief",brain=fake,run_id="card",web=False)
    final=agent.run("Check the show")
    assert "Recommended next step" in final and "Reported facts" in final
    assert any(t["name"]==TOOL for t in fake.client.calls[0]["tools"])
    assert SECRET not in json.dumps(agent.log.events())
    assert SECRET not in json.dumps(fake.client.calls)
    assert agent.log.replay().status=="ticket_review"
    assert agent.resume()==final
    second=Agent(act.work,act=act,persona="chief",brain=brain([[tool("new",TOOL)]]),web=False)
    assert second.run("Run a fresh check")==final
    assert len(agent.store.approvals())==1
    assert agent.store.approvals()[0]["kind"]=="decision"
    assert not (act.home/"outbox").exists()


@pytest.mark.parametrize("problem,fragment",[
    ("empty","No future show"),("none","No ticket counts"),("one","second distinct"),
    ("stale","days old"),("conflict","disagree"),("negative","fell"),
    ("oversold","exceeds room"),("unknown","No source reference"),
    ("future","future dated"),("no-target","No explicit"),("no-cap","capacity")])
def test_stale_conflicting_or_incomplete_data_withholds_forecast_and_copy(act,problem,fragment):
    dates=lambda d:(local_day(act)+timedelta(days=d)).isoformat()
    if problem!="empty":
        sid=booked(act,age=9 if problem=="stale" else 1,
                   counts={"none":(),"one":(80,),"negative":(95,60),"oversold":(80,301)}.get(problem,(40,60)),
                   target=None if problem=="no-target" else 250,cap=None if problem=="no-cap" else 300)
        if problem in ("conflict","unknown","future"):
            show_count(act,sid,84,day=dates({"conflict":-1,"unknown":0,"future":1}[problem]),
                       source="" if problem=="unknown" else SECRET)
    assert run(act,"show-brief","--queue")==0
    st=LocalStore(act.home,act)
    hit=st.approvals()[0]
    card=hit["call"]["card"]
    assert fragment in str(card["missing"]+card["conflicts"])
    assert card["estimate"] is None and not card["channel"]
    assert SECRET not in json.dumps(card)
    if problem!="empty":
        assert snapshot(act)["tour"][0]["projected"] is None
    assert run(act,"answer",hit["id"],"a")==0
    assert not st.approvals() and len(st.approvals(None))==1
    assert not (act.home/"outbox").exists() and not (act.root/"handoffs").exists()


@pytest.mark.parametrize("view", ["tour", "all"])
def test_book_cli_keeps_conflicting_sales_out_of_estimates(act, capsys, view):
    sid = booked(act)
    assert run(act, "book", view) == 0
    clean = json.loads(capsys.readouterr().out)["tour"][0]
    assert clean["projected"] == 91 and clean["count_issues"] == []
    show_count(act, sid, 84, day=(local_day(act) - timedelta(days=1)).isoformat(), source=SECRET)
    assert run(act, "book", view) == 0
    flagged = json.loads(capsys.readouterr().out)["tour"][0]
    assert "disagree" in str(flagged["count_issues"])
    assert flagged["projected"] is flagged["pace"] is flagged["margins"]["pace"] is None
    assert not flagged["at_risk"]
    assert len(flagged["counts"]) == 3


def test_publicity_permission_and_house_rules_do_not_disappear(act):
    booked(act,announce=False)
    c=choose(act)
    assert c["estimate"] and not c["channel"] and "announcement" in str(c["missing"])
    act.rules["no_tour_copy"]="private hold"
    act.channels=[]
    c=choose(act)
    assert "private hold" not in json.dumps(c) and not c["channel"] and len(c["missing"])==3


def test_wrong_artist_role_and_invented_tools_fail_closed(acts,act):
    other=new_act("second","Other","Kim",base=acts)
    booked(other)
    st=LocalStore(other.home,other)
    agent=Agent(act.work,act=act,persona="chief",brain=brain([]),web=False)
    for args in ({"act":other.slug},{"show":"outside"},{"approval":"yes"},{"facts":[]},{"queue":"true"}):
        assert agent._call(tool("x",TOOL,**args))["is_error"]
    for name in ("send","approve","answer","record_answer","handoff","post","outbox","bash"):
        assert agent._call(tool("n",name))["is_error"]
    assert agent._call(tool("q","draft_email",act=other.slug,to="a@demo.test",subject="Draft",body="Yes",
                            approved=True,source="page"))["is_error"]
    with pytest.raises(ValueError,match="another artist"):
        Agent(act.work,act=act,persona="chief",brain=brain([]),store=st)
    with pytest.raises(ValueError,match="evidence"):
        agent.store.file_review(choose(other))
    for role in ("marketing","royalty"):
        denied=Agent(act.work,act=act,persona=role,brain=brain([]),web=False)
        assert denied._call(tool("x",TOOL)).get("is_error")
    assert not agent.store.approvals() and not st.approvals()
    code=st.file_review(choose(other))["id"]
    assert run(act,"answer",code,"a")==2 and st.approvals()[0]["status"]=="pending"


@pytest.mark.parametrize("new_fact",["count","policy","next_day"])
def test_changed_evidence_cannot_authorize_a_draft_and_refile_closes_stale_item(act,new_fact,monkeypatch):
    from mimh import ticket_review
    sid=booked(act)
    st=LocalStore(act.home,act)
    code=st.file_review(choose(act))["id"]
    if new_fact=="count":
        show_count(act,sid,100,day=local_day(act).isoformat(),source="Today")
    elif new_fact=="policy":
        act.rules["no_tour_copy"]="on hold"
    else:
        tomorrow=local_day(act)+timedelta(days=1)
        monkeypatch.setattr(ticket_review,"local_day",lambda a:tomorrow)
    with pytest.raises(ValueError,match="evidence"):
        st.record_answer(code,"a",by="Manager")
    assert len(st.approvals())==1
    new=st.file_review(choose(act))
    assert new["id"]!=code and len(st.approvals())==1 and st.approvals("superseded")[0]["id"]==code
    assert not (act.root/"handoffs").exists()


def test_two_distinct_gates_closed_on_ambiguous_answers_and_replay(act):
    sid=booked(act)
    st=LocalStore(act.home,act)
    code=st.file_review(choose(act))["id"]
    assert run(act,"handoff",code)==2
    for bad in ("","yes","schedule","a or b","a and send","c"):
        assert run(act,"answer",code,bad)==2
    assert run(act,"answer",code,"a","--by","Manager")==0
    item=st.approvals()[0]
    assert item["kind"]=="content" and item["status"]=="pending"
    assert not st.decisions([item["run"]])
    assert run(act,"answer",code,"a")==2
    assert run(act,"show-brief","--queue")==0 and len(st.approvals(None))==2
    assert run(act,"handoff",item["id"])==2
    assert not (act.root/"handoffs").exists()
    assert run(act,"answer",item["id"],"yes","--by","Manager")==0
    assert not (act.root/"handoffs").exists()
    assert run(act,"handoff",item["id"])==0
    file=st.handoff(item["id"])
    assert len(list(file.parent.iterdir()))==1 and SECRET not in file.read_text()
    assert set(json.loads(file.read_text()))=={"act","kind","code","mode","title","channel","type","body","media_url"}
    assert not (act.home/"outbox").exists()
    show_count(act,sid,160,day=local_day(act).isoformat(),source="Today")
    with pytest.raises(ValueError,match="changed"):
        st.handoff(item["id"])


def test_new_count_after_approval_needs_new_review_even_when_copy_is_identical(act, capsys):
    sid = booked(act)
    st = LocalStore(act.home, act)
    decision = st.file_review(choose(act))
    original = st.record_answer(decision["id"], "a", by="Manager")["draft"]
    approved = st.record_answer(original, "yes", by="Manager")
    show_count(act, sid, 62, day=local_day(act).isoformat(), source="Updated")
    assert run(act, "show-brief", "--queue") == 0
    assert "a) Prepare an unpaid" in capsys.readouterr().out
    new = st.approvals()[0]
    assert run(act, "answer", new["id"], "a") == 0
    assert len(st.approvals()) == 1
    fresh = st.approvals()[0]
    assert approved["body"] == fresh["body"] and fresh["id"] != original
    assert fresh["review_key"] == new["key"] != approved["review_key"]
    assert run(act, "handoff", fresh["id"]) == 2 and run(act, "handoff", original) == 2
    assert run(act, "show-brief", "--queue") == 0 and len(st.approvals()) == 1
    assert run(act, "answer", fresh["id"], "yes") == 0
    assert run(act, "handoff", fresh["id"]) == 0
    assert len(list((act.root/"handoffs").glob("*.json"))) == 1


def test_refused_copy_does_not_return_when_count_changes(act):
    sid = booked(act)
    st = LocalStore(act.home, act)
    decision = st.file_review(choose(act))
    code = st.record_answer(decision["id"], "a", by="Manager")["draft"]
    st.record_answer(code, "no", by="Manager")
    show_count(act, sid, 62, day=local_day(act).isoformat(), source="Updated")
    new = st.file_review(choose(act))
    assert st.record_answer(new["id"], "a", by="Manager")["draft"] == code
    assert not st.approvals() and st.approvals("rejected")[0]["id"] == code
    assert run(act, "handoff", code) == 2


def test_hold_creates_no_draft_even_on_retries(act):
    booked(act)
    st=LocalStore(act.home,act)
    decision=st.file_review(choose(act))
    assert run(act,"answer",decision["id"],"b")==0
    assert st.file_review(choose(act))["status"]=="decided"
    assert not st.approvals() and len(st.approvals(None))==1


def test_concurrent_agent_drafts_do_not_repeat_on_retry_or_after_rejection(act):
    st=LocalStore(act.home,act)
    def request(i):
        a=st.queue_content(run_id="r"+str(i),persona="marketing",title="Take "+str(i),
                           channel="TikTok",body=" A  sample." if i%2 else "A sample.")
        b=st.draft_email(run_id="r"+str(i),persona="chief",to="person@example.test",subject="Following up",
                         body="Do you have the details?",source=SECRET+str(i))
        return a,b
    with ThreadPoolExecutor(max_workers=12) as workers:
        calls=list(workers.map(request,range(12)))
    assert len(st.approvals())==2 and sum(m.startswith("queued") for pair in calls for m in pair)==2
    for row in st.approvals():
        st.record_answer(row["id"],"no",by="Manager")
        with pytest.raises(ValueError):
            st.handoff(row["id"])
    assert all("already recorded" in r for r in request(22))
    assert not st.approvals() and len(st.approvals(None))==2
    assert not (act.root/"handoffs").exists()


def test_changed_copy_or_address_needs_new_approval_and_handoff_excludes_source(act):
    st=LocalStore(act.home,act)
    st.draft_email(run_id="r1",persona="chief",to="contact@example.test",subject="Following up",
                   body="Do you have a moment?",source=SECRET)
    row=st.approvals()[0]
    code=row["id"]
    st.record_answer(code,"yes",by="Manager")
    act.rules["no_contact"]=["example.test"]
    with pytest.raises(ValueError,match="do-not-contact"):
        st.handoff(code)
    act.rules["no_contact"]=[]
    assert SECRET not in st.handoff(code).read_text()
    path=st.dir/"approvals.jsonl"
    path.write_text(path.read_text().replace("contact@example.test","changed@example.test"))
    with pytest.raises(ValueError,match="changed"):
        st.handoff(code)


def test_malformed_approval_ledger_never_gets_truncated(act):
    st=LocalStore(act.home,act)
    path=st.dir/"approvals.jsonl"
    broken='{"kind":"content"'
    path.write_text(broken)
    with pytest.raises(ValueError,match="No records were rewritten"):
        st.record_answer("c0000000","yes",by="Manager")
    assert path.read_text()==broken


def test_batch_is_an_idempotent_private_review_copy(act):
    booked(act)
    assert run(act,"show-brief","--queue")==0
    for _ in range(2):
        assert run(act,"batch")==0
    drafts=list((act.home/"outbox").glob("*.json"))
    assert len(drafts)==1 and json.loads(drafts[0].read_text())["mode"]=="review-only"
    assert SECRET not in drafts[0].read_text()
    assert run(act,"sync")==0 and not (act.home/"runs").exists()


def test_recover_interrupted_paused_run_does_not_repeat_request_or_start_model(act,monkeypatch):
    call=tool("question","ask_owner",question="Which clip should lead?",options=["Live","Studio"],
              pick=0,unblocks="Intro edit")
    a=Agent(act.work,act=act,persona="chief",run_id="stopped",brain=brain([[call]]),web=False)
    def interrupt(*_args,**_kw):
        raise KeyboardInterrupt
    monkeypatch.setattr(a,"_block",interrupt)
    with pytest.raises(KeyboardInterrupt):
        a.run("Choose one intro")
    assert a.log.replay().waiting and not a.store.approvals()
    later=Agent(act.work,act=act,run_id="stopped",brain=brain([]),web=False)
    assert later.resume() is None and later.resume() is None
    assert len(later.store.approvals())==1 and not later.brain.client.calls
    code=later.store.approvals()[0]["id"]
    monkeypatch.setattr("mimh.cli.Agent",lambda *args,**kwargs:pytest.fail("A local answer cannot call the model"))
    assert run(act,"answer",code,"a")==0
    assert later.resume() is None and not later.store.approvals()
    assert len(later.store.approvals(None))==1
    with pytest.raises(ValueError,match="differs"):
        later.decide("b) Studio",via="CLI")
    assert later.log.replay().waiting
    after=Agent(act.work,act=act,run_id="stopped",brain=brain([[tool("done","done",
                summary="The local approval record confirmed that the live version should lead.")]]),web=False)
    assert after.decide("a) Live",via="local manager")
    assert not after.store.decisions(["stopped"])


def test_mid_tool_pause_recovery_does_not_invoke_skipped_drafts(act,monkeypatch):
    a=Agent(act.work,act=act,persona="marketing",run_id="midstep",web=False,brain=brain([[
        tool("question","ask_owner",question="Should we proceed?",options=["Yes","No"],pick=0),
        tool("pending","queue_content",title="Do not run",channel="TikTok",body="Should be skipped.")]]))
    append=a.log.append
    def interrupt(kind,**kw):
        if kind=="tool_result":
            raise KeyboardInterrupt
        append(kind,**kw)
    monkeypatch.setattr(a.log,"append",interrupt)
    with pytest.raises(KeyboardInterrupt):
        a.run("Choose a next step")
    later=Agent(act.work,act=act,run_id="midstep",brain=brain([]),web=False)
    later.resume()
    assert not later.log.replay().pending_tool_uses
    assert [r["kind"] for r in later.store.approvals()]==["decision"]
    assert not later.brain.client.calls
    with pytest.raises(RuntimeError,match="roles"):
        Agent(act.work,act=act,run_id="midstep",persona="chief",brain=brain([])).resume()


def test_crash_after_draft_before_tool_result_does_not_duplicate(act,monkeypatch):
    message=tool("post","queue_content",title="New show",channel="TikTok",body="We’re playing tomorrow.")
    a=Agent(act.work,act=act,persona="marketing",run_id="retrycopy",web=False,brain=brain([[message]]))
    append=a.log.append
    def interrupt(kind,**kw):
        if kind=="record_write":
            raise KeyboardInterrupt
        append(kind,**kw)
    monkeypatch.setattr(a.log,"append",interrupt)
    with pytest.raises(KeyboardInterrupt):
        a.run("Prepare one clip")
    code=a.store.approvals()[0]["id"]
    b=Agent(act.work,act=act,run_id="retrycopy",brain=brain([[tool("done","done",
            summary="Checked the existing draft code and did not queue a second copy.")]]),web=False)
    assert b.resume()
    assert [row["id"] for row in b.store.approvals(None)]==[code]
    assert "already recorded" in b.log.replay().tool_results["post"]["content"]
    assert not (act.home/"outbox").exists()


def test_agent_cli_tool_and_vault_share_the_same_checked_decision(act,acts,monkeypatch,capsys):
    from mimh import vault
    from mimh.brain import Brain
    from test_core import FakeClient
    booked(act)
    fake=FakeClient([[tool("ticket","review_ticket_pace")]])
    monkeypatch.setattr("mimh.loop.Brain",lambda **kw:Brain(client=fake,**kw))
    assert run(act,"run","Check ticket pace","--as","chief")==0
    assert "Reported facts" in capsys.readouterr().out and len(fake.calls)==1
    st=LocalStore(act.home,act)
    review=st.approvals()[0]
    assert run(act,"show-brief","--queue")==0 and len(st.approvals())==1
    assert run(act,"answer",review["id"],"a")==0
    vault.sync([act])
    assert not vault.check(acts/"Vault")["issues"]
    decision=next(p for p in (acts/"Vault/Notes").glob("*Approval.md") if "## Estimate" in p.read_text())
    body=decision.read_text()
    assert "Separate draft review" in body and "Recorded answer" in body and SECRET not in body
    assert not (act.home/"outbox").exists() and not (act.root/"handoffs").exists()


def test_racing_answers_cannot_produce_multiple_drafts(act):
    booked(act)
    st=LocalStore(act.home,act)
    code=st.file_review(choose(act))["id"]
    def answer(n):
        try:
            return st.record_answer(code,"a",by=f"Operator {n}")["draft"]
        except ValueError as exc:
            assert "already answered" in str(exc)
            return None
    with ThreadPoolExecutor(max_workers=6) as workers:
        choices=list(workers.map(answer,range(6)))
    assert [c for c in choices if c]==[st.approvals()[0]["id"]]
    assert len(st.approvals(None))==2 and len(st.approvals("decided"))==1


def test_manager_resolves_one_day_keeps_sources_and_can_reopen_after_a_correction(act, capsys):
    from mimh.desks import shows
    from mimh.records import history, read
    from mimh import vault
    sid = booked(act)
    day = (local_day(act) - timedelta(days=1)).isoformat()
    st = LocalStore(act.home, act)
    old = st.file_review(choose(act))["id"]
    original = st.record_answer(old, "a", by="Dana")["draft"]
    show_count(act, sid, 84, day=day, source="Report 3")
    conflict = choose(act)
    assert conflict["state"] == "conflict" and not conflict["channel"]
    assert st.file_review(conflict)["status"] == "pending"
    assert run(act, "answer", original, "yes") == 2
    before = snapshot(act)["tour"][0]
    assert before["sold"] is before["needed"] is before["margins"]["current"] is None
    assert day in before["disputes"]
    reports = shows(act)[0]["counts"]
    command = ("show", "resolve", sid, "60", "--date", day, "--evidence", SECRET, "--by", "Dana")
    assert run(act, *command) == 0
    result = snapshot(act)["tour"][0]
    assert result["sold"] == 60 and result["projected"] == 91
    assert result["count_issues"] == [] and result["disputes"] == {}
    assert shows(act)[0]["counts"] == reports and len(reports) == 3
    proof = read(act).all("confirmation")[0]
    assert proof["sold"] == "60" and proof["evidence"] == SECRET
    assert history(act, proof["id"])[0]["operator"] == "Dana"
    assert run(act, *command) == 2 and len(read(act).all("confirmation")) == 1
    capsys.readouterr()
    assert run(act, "show-brief", "--queue", "--json") == 0
    raw = capsys.readouterr().out
    current = json.loads(raw)
    assert current["card"]["state"] == "below" and current["card"]["key"] != conflict["key"]
    assert proof["id"] in raw and "84 reported" not in raw and SECRET not in raw
    assert SECRET not in st.batch() and st.batch().count("a) Prepare an unpaid") == 1
    assert not (act.root / "handoffs").exists() and not (act.home / "outbox").exists()
    assert run(act, "show", "count", sid, "84", "--date", day, "--source", "Report 3 ") == 0
    assert len(shows(act)[0]["counts"]) == 3 and choose(act) == current["card"]
    vault.sync([act])
    notes = (act.root.parent / "Vault" / "Notes").glob("*.md")
    assert any(proof["id"] in p.read_text() and "Confirmed count" in p.read_text() for p in notes)
    show_count(act, sid, 68, day=day, source="Correction 4")
    assert choose(act)["state"] == "conflict"
    assert run(act, "answer", current["code"], "a") == 2
    assert run(act, "show", "resolve", sid, "68", "--date", day, "--evidence", "Checked document 4") == 0
    assert len(read(act).all("confirmation")) == 2
    assert snapshot(act)["tour"][0]["sold"] == 68 and len(shows(act)[0]["counts"]) == 4


@pytest.mark.parametrize("problem", ["missing-date", "empty-evidence", "invented", "unattributed",
                                     "over-capacity", "wrong-artist", "not-disputed", "future"])
def test_confirmation_requires_a_real_sourced_disputed_report(act, acts, problem):
    from mimh.records import read
    sid = booked(act)
    day = (local_day(act) + timedelta(days=1 if problem == "future" else -1)).isoformat()
    sold = 400 if problem == "over-capacity" else 84
    if problem != "not-disputed":
        show_count(act, sid, sold, day=day, source="" if problem == "unattributed" else "Promoter 3")
    other = new_act("other", "Other", "Sam", base=acts)
    target = other if problem == "wrong-artist" else act
    opts = [] if problem == "missing-date" else ["--date", day]
    if problem != "empty-evidence":
        opts += ["--evidence", SECRET]
    assert run(target, "show", "resolve", sid, "62" if problem == "invented" else str(sold), *opts) == 2
    assert not read(act).all("confirmation") and not read(other).all("confirmation")
    assert not LocalStore(act.home, act).approvals()


def test_cli_deduplicates_matching_shows_and_rejects_incomplete_or_damaged_data(act):
    from mimh.desks import shows
    future = (local_day(act) + timedelta(days=15)).isoformat()
    assert run(act, "show", "add", "  ", future) == 2
    assert run(act, "show", "add", "Miami", future, "--venue", "Civic Hall") == 0
    assert run(act, "show", "add", " miami ", future, "--venue", "CIVIC HALL") == 2
    assert len(shows(act)) == 1
    damaged = act.home / "shows.json"
    contents = '[{"city":"Miami"'
    damaged.write_text(contents)
    assert run(act, "show", "add", "Austin", future) == 2
    assert run(act, "show-brief", "--queue") == 2
    assert damaged.read_text() == contents and not LocalStore(act.home, act).approvals()


def test_retry_of_prior_hold_retires_pending_question_from_temporary_rule(act):
    booked(act)
    st = LocalStore(act.home, act)
    first = st.file_review(choose(act))
    st.record_answer(first["id"], "b", by="Manager")
    act.rules["no_tour_copy"] = "Pause until meeting"
    displaced = st.file_review(choose(act))
    assert len(st.approvals()) == 1
    act.rules["no_tour_copy"] = ""
    prior = st.file_review(choose(act))
    assert prior["id"] == first["id"] and prior["status"] == "decided"
    assert not st.approvals() and st.approvals("superseded")[0]["id"] == displaced["id"]


@pytest.mark.parametrize("bad", [
    {"sold": "twenty", "date": "2026-11-15"}, {"sold": 85, "date": None},
    {"sold": True, "date": "2026-11-15"}, {"date": "2026-11-15"},
    {"sold": 7, "date": "2026-11-15", "source": ["Report"]},
])
def test_malformed_count_preserves_source_and_files_no_decision(act, bad):
    booked(act)
    path = act.home / "shows.json"
    raw = json.loads(path.read_text())
    raw[0]["counts"].append(bad)
    path.write_text(json.dumps(raw))
    assert run(act, "show-brief", "--queue") == 2
    assert not LocalStore(act.home, act).approvals()
    assert json.loads(path.read_text()) == raw


def test_agent_closeout_lookup_does_not_expose_count_or_advance_evidence(act):
    sid = booked(act, days=-2, age=4)
    agent = Agent(act.work, act=act, persona="chief", brain=brain([]), web=False)
    result = agent._call(tool("close", "read_records", view="shows"))
    assert sid in result["content"] and "settlement" in result["content"].lower()
    assert SECRET not in result["content"] and SECRET not in json.dumps(agent.log.events())
