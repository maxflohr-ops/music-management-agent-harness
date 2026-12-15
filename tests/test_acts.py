"""Acts: the same agent team for any artist, house rules in code, never mixing records."""
import json

import pytest

from mimh import Agent
from mimh.act import Act, new_act
from mimh.cli import main
from mimh.store import LocalStore
from test_core import brain, tool


def test_music_house_rules(act):
    L = act.lint
    assert any("fake signal" in x for x in L("buy 10k streams for the drop"))
    assert any("fake signal" in x for x in L("we found a stream farm"))
    assert any("pay-for-play" in x for x in L("we could pay for playlist placement"))
    assert any("guarantee" in x for x in L("guaranteed to go viral"))
    assert any("banned phrase" in x for x in L("not an industry plant"))
    assert any("platinum" in x for x in L("our platinum single"))
    assert any("WARN" in x for x in L("good vibes only"))
    assert any("deal terms" in x for x in L("happy to do a 50/50 at 20% of net", kind="email"))
    assert not any("deal terms" in x for x in L("20% off the tour tee this weekend #merch #tee #sale"))
    assert any("disclosure" in x for x in L("new drop with our partner #a #b #c", kind="ad"))
    assert L("Night Swim is out Friday #indiepop #newmusic #nightswim") == []
    act.rules["no_tour_copy"] = "spring run canceled"
    assert any("tour" in x for x in L("tickets on sale now"))


def test_personas_carry_the_act_and_nothing_private(act):
    for role in ("marketing", "chief", "royalty"):
        p = act.common() + act.persona(role)
        assert "Harbor Lights" in p and "Dana Reyes" in p and "You are an AI" in p
        assert "Florra" not in p            # the vendor never appears in an act's prompts
    assert "Juno" in act.persona("marketing") and "Penny" in act.persona("royalty")
    assert "never sign in, file, register" in act.persona("royalty")
    with pytest.raises(ValueError):
        new_act("Bad Slug!", "x", "y")


def test_marketing_queues_for_the_decider_and_rules_hold(act):
    a = Agent(act.work, brain=brain([
        [tool("q1", "queue_content", title="Drop day", channel="TikTok",
              body="Night Swim is out Friday #indiepop #newmusic #nightswim")],
        [tool("q2", "queue_content", title="Bad", channel="TikTok", body="buy streams for night swim")],
        [tool("q3", "queue_content", title="Wrong", channel="Billboard", body="hi")],
        [tool("e", "draft_email", to="ar@oldlabel.example", subject="hi", body="hi", source="their site")],
        [tool("e2", "draft_email", to="curator@blog.example", subject="Night Swim", body="we can offer 15% of the backend",
              source="https://blog.example/contact")],
        [tool("d", "done", summary="queued one TikTok post for Dana; the others were refused by the house rules")],
    ]), act=act, persona="marketing")
    assert a.run("queue drop-day posts")
    st = LocalStore(act.home, act)
    q = st.approvals()
    assert len(q) == 1 and q[0]["agent"] == "Juno"
    res = [e["result"]["content"] for e in a.log.events() if e["kind"] == "tool_result"]
    assert "house rules" in res[1] and "channel must be" in res[2] and "do-not-contact" in res[3] and "deal terms" in res[4]
    tools = {t["name"] for t in a.brain.client.calls[0]["tools"] if "name" in t}
    assert {"queue_content", "ask_owner", "read_records", "read_metrics"} <= tools
    assert "add_thread_item" not in tools


def test_roles_get_the_right_tools(act):
    def tools_for(role):
        a = Agent(act.work, brain=brain([]), act=act, persona=role)
        return {t["name"] for t in a.tools if "name" in t}
    assert {"add_thread_item", "add_todo", "draft_email"} <= tools_for("chief")
    r = tools_for("royalty")
    assert {"read_metrics", "add_todo", "browse"} <= r and not r & {"draft_email", "queue_content"}
    with pytest.raises(ValueError):
        Agent(act.work, brain=brain([]), persona="chief")          # roles belong to an act


def test_ask_owner_batch_answer_resumes(act):
    a = Agent(act.work, brain=brain([[
        tool("ask", "ask_owner", question="Which single leads January?", options=["Night Swim", "Low Tide"],
             pick=0, unblocks="the January plan"),
        tool("after", "bash", command="echo leaked > leaked.txt")]]), act=act, persona="chief", run_id="jan")
    assert a.run("plan January") is None
    assert not (act.work / "leaked.txt").exists()                  # nothing runs past a pause
    st = LocalStore(act.home, act)
    item = st.approvals()[0]
    text = st.batch()
    assert item["id"] in text and "a) Night Swim  ← pick" in text and "Ava, Harbor Lights's AI approvals agent" in text
    assert st.decisions(["jan"]) == {}
    assert st.record_answer(item["id"], "b", by="Dana by text")["answer"] == "b) Low Tide"
    a2 = Agent(act.work, brain=brain([[tool("d", "done", summary="January plan built around Low Tide, two drafts queued")]]),
               act=act, run_id="jan", trigger="Chained")
    assert a2.decide(st.decisions(["jan"])["jan"]["answer"], via="Ava").startswith("January plan")
    assert "Dana Reyes decided" in json.dumps(a2.brain.client.calls[0]["messages"][-1])


def test_acts_never_share_records(acts, act):
    other = new_act("north-star", "North Star", "Lee Park", base=acts)
    LocalStore(act.home, act).queue_content(run_id="r", persona="marketing", title="x", channel="TikTok",
                                            body="out now #a #b #c")
    assert LocalStore(other.home, other).approvals() == []
    a = Agent(other.work, brain=brain([]), act=other, run_id="x")
    a.log.append("run_start", task="t", config={"act": "harbor-lights"})
    with pytest.raises(RuntimeError):
        a._adopt_client(a.log.replay())


def test_cli_batch_answer_acts_and_cap(act, capsys):
    st = LocalStore(act.home, act)
    st.queue_content(run_id="r", persona="marketing", title="x", channel="TikTok", body="out now #a #b #c")
    assert main(["-a", act.slug, "batch"]) == 0
    drafts = list((act.home / "outbox").glob("*email_draft*"))
    assert len(drafts) == 1 and json.loads(drafts[0].read_text())["to"] == "dana@harbormgmt.example"
    assert main(["-a", act.slug, "answer", st.approvals()[0]["id"], "yes"]) == 0
    assert "person posts" in capsys.readouterr().out
    assert main(["acts"]) == 0 and "Harbor Lights" in capsys.readouterr().out
    from mimh.log import EventLog
    log = EventLog(act.home / "runs", "big")
    log.append("run_start", task="t", config={"model": "claude-opus-5-5", "act": act.slug})
    log.append("assistant", content=[{"type": "text", "text": "x"}], stop_reason="end_turn",
               usage={"input": 6_000_000, "output": 0, "cache_read": 0, "cache_write": 0, "searches": 0})
    assert main(["-a", act.slug, "run", "anything", "--as", "marketing"]) == 2
    assert "monthly cap" in capsys.readouterr().out
