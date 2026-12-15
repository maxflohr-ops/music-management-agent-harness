import json
from types import SimpleNamespace as NS

import pytest

from mimh import Agent, Brain, EventLog, dream
import mimh.brain as brain_mod


class FakeClient:
    """Plays a scripted list of model turns. Items may be exceptions to raise."""
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.messages = NS(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        uses = any(b["type"] == "tool_use" for b in item)
        return NS(content=item, stop_reason="tool_use" if uses else "end_turn",
                  usage=NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=80))


def tool(id, name, **inp):
    return {"type": "tool_use", "id": id, "name": name, "input": inp}


def brain(script):
    return Brain(client=FakeClient(script), model="fake")


VERIFY = "python3 -c 'from add import add; assert add(2,3)==5'"


def test_verify_gate_rejects_then_accepts(tmp_path):
    b = brain([
        [tool("t1", "write_file", path="add.py", content="def add(a,b): return a-b\n")],
        [tool("t2", "done", summary="wrote add")],                        # buggy -> rejected
        [tool("t3", "edit_file", path="add.py", old="a-b", new="a+b")],
        [tool("t4", "done", summary="fixed add, verify passes")],         # accepted
    ])
    out = Agent(tmp_path, brain=b, verify_cmd=VERIFY).run("make add() work")
    assert out == "fixed add, verify passes"
    ev = EventLog(tmp_path / ".mimh/runs", next((tmp_path / ".mimh/runs").glob("*.jsonl")).stem).events()
    verifies = [e["ok"] for e in ev if e["kind"] == "verify"]
    assert verifies == [False, True]
    # prompt caching is on system, tools and the conversation tail
    kw = b.client.calls[-1]
    assert kw["system"][0]["cache_control"] and kw["tools"][-1]["cache_control"]
    assert kw["messages"][-1]["content"][-1]["cache_control"]


def test_crash_mid_tools_resumes_without_rerunning(tmp_path, monkeypatch):
    turn = [tool("a", "bash", command="echo hit >> counter.txt"),
            tool("b", "bash", command="echo second > b.txt")]
    a1 = Agent(tmp_path, brain=brain([turn]), verify_cmd="test -f b.txt", run_id="r1")
    real = a1._call
    def crash_on_b(u):
        if u["id"] == "b":
            raise KeyboardInterrupt("power cut")
        return real(u)
    monkeypatch.setattr(a1, "_call", crash_on_b)
    with pytest.raises(KeyboardInterrupt):
        a1.run("two steps")

    # New process, same log. No model call needed to finish the pending tool.
    a2 = Agent(tmp_path, brain=brain([[tool("c", "done", summary="both steps ran once")]]), run_id="r1")
    assert a2.resume() == "both steps ran once"
    assert (tmp_path / "counter.txt").read_text().count("hit") == 1   # tool 'a' NOT re-run
    assert (tmp_path / "b.txt").exists()
    assert len(a2.brain.client.calls) == 1


def test_sandbox_jail_and_env_scrub(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    b = brain([[tool("x", "read_file", path="../../etc/passwd"),
                tool("y", "bash", command="echo key=$ANTHROPIC_API_KEY")],
               [tool("z", "done", summary="checked the jail and the environment scrub by hand")]])
    a = Agent(tmp_path, brain=b)
    a.run("probe")
    res = {e["result"]["tool_use_id"]: e["result"] for e in a.log.events() if e["kind"] == "tool_result"}
    assert res["x"]["is_error"] and "escapes workspace" in res["x"]["content"]
    assert "sk-secret" not in res["y"]["content"]


def test_transient_errors_retry_and_are_logged(tmp_path, monkeypatch):
    monkeypatch.setattr(brain_mod.time, "sleep", lambda s: None)
    err = Exception("overloaded"); err.status_code = 529
    b = brain([err, err, [tool("d", "done", summary="survived two overloads and verified by retry")]])
    a = Agent(tmp_path, brain=b)
    assert a.run("x")
    assert sum(e["kind"] == "retry" for e in a.log.events()) == 2


def test_non_transient_error_raises(tmp_path):
    err = Exception("bad request"); err.status_code = 400
    with pytest.raises(Exception, match="bad request"):
        Agent(tmp_path, brain=brain([err])).run("x")


def test_torn_last_line_is_ignored(tmp_path):
    log = EventLog(tmp_path, "t")
    log.append("run_start", task="hi")
    log.append("user", content="hi")
    with open(log.path, "a") as f:
        f.write('{"kind": "assistant", "cont')   # crash mid-write
    r = log.replay()
    assert r.task == "hi" and len(r.messages) == 1


def test_stuck_loop_gets_a_nudge(tmp_path):
    same = lambda i: [tool(f"s{i}", "bash", command="ls nope")]
    b = brain([same(1), same(2), same(3), [tool("d", "done", summary="changed approach after the nudge and checked by listing again")]])
    a = Agent(tmp_path, brain=b)
    a.run("x")
    assert any(e["kind"] == "stuck" for e in a.log.events())
    last_user = b.client.calls[-1]["messages"][-1]["content"]
    assert any("Change approach" in blk.get("text", "") for blk in last_user)


def test_dreaming_writes_memory_and_gates_skills(tmp_path):
    a = Agent(tmp_path, brain=brain([
        [tool("r", "remember", lesson="tests live in tests/, run with pytest -q")],
        [tool("d", "done", summary="ok")]]), verify_cmd="test 1 -eq 1", run_id="good")
    a.run("task one")
    rid = a.log.run_id
    plan = {"memory": [f"- run tests with pytest -q [{rid}]"],
            "skills": [{"name": "Fix Failing Test", "description": "when a test fails",
                        "body": "1. run\n2. read\n3. fix", "evidence": [rid]},
                       {"name": "guessy", "description": "unproven", "body": "x", "evidence": ["nope"]}]}
    db = brain([[{"type": "text", "text": "here:\n" + json.dumps(plan)}]])
    res = dream(tmp_path / ".mimh", brain=db)
    assert res["skills_live"] == ["fix-failing-test"] and res["skills_proposed"] == ["guessy"]
    assert "pytest -q" in (tmp_path / ".mimh/MEMORY.md").read_text()
    payload = json.loads(db.client.calls[0]["messages"][0]["content"][0]["text"])
    assert payload["notes"][0]["lesson"].startswith("tests live")
    # next run sees the memory and the skill index
    sys_prompt = a.ctx.system_prompt("true")
    assert "pytest -q" in sys_prompt and "fix-failing-test" in sys_prompt
    assert "guessy" not in sys_prompt
    # dreaming twice over the same logs is a no-op
    assert dream(tmp_path / ".mimh", brain=brain([]))["runs"] == 0


def test_hands_boot_in_parallel_with_first_think(tmp_path):
    import time
    seen = {}
    class SlowSetupClient(FakeClient):
        def _create(self, **kw):
            seen.setdefault("first_call", time.time())
            return super()._create(**kw)
    b = Brain(client=SlowSetupClient([[tool("t", "bash", command="cat ready")],
                                      [tool("d", "done", summary="setup was ready")]]), model="fake")
    t0 = time.time()
    a = Agent(tmp_path, brain=b, setup_cmd="sleep 1.5 && echo yes > ready", verify_cmd="test -f ready")
    assert a.run("x")
    assert seen["first_call"] - t0 < 0.5   # model was called before the 1.5s setup finished


def test_web_tools_and_pause_turn_continue_unchanged(tmp_path):
    srv = {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {"query": "night swim release"}}
    res = {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1",
           "content": [{"type": "web_search_result", "url": "https://x.com/a", "title": "A",
                        "encrypted_content": "ENC", "page_age": None}]}
    client = FakeClient([[srv, res], [tool("d", "done", summary="searched the web and read the page itself first")]])
    stops = iter(["pause_turn", "tool_use"])
    orig = client._create
    def create(**kw):
        r = orig(**kw); r.stop_reason = next(stops); return r
    client.messages.create = create
    a = Agent(tmp_path, brain=Brain(client=client, model="fake"))
    assert a.run("research") == "searched the web and read the page itself first"
    names = [t.get("name") for t in client.calls[0]["tools"]]
    assert "web_search" in names and "web_fetch" in names
    second = client.calls[1]["messages"]
    assert second[-1]["role"] == "assistant"                     # paused turn sent back as-is
    assert second[-1]["content"][1]["content"][0]["encrypted_content"] == "ENC"
    assert not any(e["kind"] == "user" and "Keep going" in str(e["content"]) for e in a.log.events())


def test_no_web_flag(tmp_path):
    b = brain([[tool("d", "done", summary="no web this run; checked by reading local files only")]])
    Agent(tmp_path, brain=b, web=False).run("x")
    names = [t.get("name") for t in b.client.calls[0]["tools"]]
    assert "web_search" not in names and "Source first" not in b.client.calls[0]["system"][0]["text"]


def test_budget_stops_the_run_and_cost_is_reported(tmp_path):
    from mimh.brain import cost_of
    assert round(cost_of({"input": 1_000_000, "output": 1_000_000, "cache_read": 1_000_000,
                          "cache_write": 1_000_000, "searches": 10}), 2) == 29.30
    b = brain([[tool("t", "bash", command="echo hi")], [tool("t2", "bash", command="echo again")]])
    a = Agent(tmp_path, brain=b, budget=0.0004)   # fake turns cost 100 in + 20 out = $0.0008 each
    assert a.run("x") is None
    ev = a.log.events()
    assert any(e["kind"] == "over_budget" for e in ev)
    assert [e for e in ev if e["kind"] == "run_end"][-1]["status"] == "over_budget"
    assert len(b.client.calls) == 1
