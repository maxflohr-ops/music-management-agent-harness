"""The control room and the offline evals. Relay state and audit lines are written through suite.py."""
import json
import re
import sys
import time
import types

import pytest

import mimh.relay  # noqa: F401  (imported first, so the CLI still finds them when a test hides them below)
import mimh.research  # noqa: F401
from mimh import control, evals, suite as S
from mimh.cli import main
from mimh.log import EventLog
from mimh.store import LocalStore

SHA = "a" * 64


@pytest.fixture(autouse=True)
def no_sibling_modules(monkeypatch):
    """The relay and research modules belong to another builder. Each test says whether they exist."""
    monkeypatch.setitem(sys.modules, "mimh.research", None)
    monkeypatch.setitem(sys.modules, "mimh.relay", None)


def card(**kw):
    c = {"v": 1, "id": "rh-001", "kind": "research_handoff", "title": "Phone Lab notes", "owner": "Sam",
         "status": "queued", "payload": {"path": "packs/rh-001/manifest.json", "sha256": SHA}}
    c.update(kw)
    return c


def relay_folder(acts, tmp_path):
    relay = tmp_path / "relay"
    (relay / "inbox").mkdir(parents=True)
    (relay / "outbox").mkdir()
    S.save_config({"components": {"agent_relay": {"path": str(relay), "status": "in progress"}}}, acts)
    return relay


def test_control_room_gathers_the_roster_and_the_relay_without_private_text(act, acts, tmp_path):
    st = LocalStore(act.home, act)
    st.queue_content(run_id="t", persona="marketing", title="Chicago post", channel="TikTok", body="SECRET BODY")
    st.draft_email(run_id="t", persona="marketing", to="creator@example.com", subject="The single",
                   body="Loved the video. Open to a chat?", source="bio link")
    relay = relay_folder(acts, tmp_path)
    (relay / "inbox" / "rh-001.json").write_text(json.dumps(card()))
    (relay / "inbox" / "ok-1.json").write_text(json.dumps(card(id="ap-001", kind="approval_request",
                                                             title="Approve the pack", payload=None)))
    (relay / "inbox" / "bad.json").write_text(json.dumps(card(id="x")))
    (relay / "inbox" / "junk.json").write_text("{not json")
    old, done = card(id="rh-000", title="Older notes"), card(id="rh-002", title="Done notes")
    S.save_relay_state({S.card_digest(old): {"id": "rh-000", "status": "blocked", "attempts": 2,
                                             "last_error": "1 note changed since the pack",
                                             "next_try": "2026-12-18T09:00", "updated": "2026-12-17T08:00"},
                        S.card_digest(done): {"id": "rh-002", "status": "done", "attempts": 1,
                                              "updated": "2026-12-16T08:00"}}, acts)
    (relay / "outbox" / "rh-002-result.json").write_text(json.dumps(card(id="rh-002-r", kind="result",
                                                                           status="done", title="Filed")))
    S.audit("relay.scan", "inbox", actor="relay", acts=acts, sha256=SHA, detail="PRIVATE DETAIL")

    view = control.build_view(acts)
    a, h = view["approvals"], view["handoffs"]
    assert a["total"] == 3 and a["by_kind"] == {"content": 1, "email draft": 1, "relay approval request": 1}
    assert a["items"][-1]["kind"] == "relay approval request"              # no queue time: last
    assert h["by_status"]["blocked"] == 1 and h["by_status"]["done"] == 1
    assert {x["id"] for x in h["new_inbox"]} == {"rh-001", "ap-001"}
    assert {x["file"] for x in h["invalid_inbox"]} == {"bad.json", "junk.json"}
    assert h["outbox"][0]["id"] == "rh-002-r" and "No live connection" in h["connection"]
    blocked = next(b for b in view["blockers"] if b["what"] == "Card rh-000 blocked")
    assert "1 note changed" in blocked["detail"] and "attempts 2" in blocked["detail"]
    assert view["observability"]["last_relay_scan"]["from"] == "audit: relay.scan"
    assert view["observability"]["audit"]["ok"]

    page = control.write(view, acts)
    assert page == acts / "_suite" / "control.html"
    body = page.read_text()
    for private in ("SECRET BODY", "PRIVATE DETAIL", "creator@example.com", "bio link", SHA, "packs/rh-001"):
        assert private not in body
    assert "<script" not in body and "default-src 'none'" in body and "Chicago post" in body
    text = control.render_text(view)
    assert "SECRET BODY" not in text and "creator@example.com" not in text and "PRIVATE DETAIL" not in text
    counts = json.dumps(control.summary(view))
    assert "Phone Lab" not in counts and "rh-0" not in counts and '"approvals": 3' in counts


def test_a_broken_audit_chain_and_a_damaged_relay_file_are_blockers_not_crashes(acts, act):
    S.audit("relay.read", "rh-001", actor="relay", acts=acts)
    S.audit("relay.write", "rh-001", actor="relay", acts=acts)
    p = acts / "_suite" / "audit.jsonl"
    lines = p.read_text().splitlines()
    first = json.loads(lines[0])
    first["ref"] = "rh-999"
    p.write_text(json.dumps(first, sort_keys=True) + "\n" + lines[1] + "\n")
    (acts / "_suite" / "relay.json").write_text("[]")
    view = control.build_view(acts)
    whats = {b["what"] for b in view["blockers"]}
    assert "Audit chain broken" in whats and "relay.json" in whats
    assert view["observability"]["audit"]["broken_at"] == 1
    assert "BROKEN at line 1" in control.render_text(view)


def test_the_desks_own_checks_reach_the_blockers(act, acts):
    from mimh.rights import log_use
    from mimh.sources.base import save as save_snap, snapshot as metric
    snap = metric("shopify", "Shopify")
    snap["pulled_at"] = time.time() - 30 * 86400
    save_snap(act.home, snap)
    log_use(act, "Shoe Brand", "Night Swim", url="https://example.com/ad/1", paid=True)
    money = acts / "_money"
    money.mkdir()
    (money / "state.json").write_text(json.dumps({"invoices": {"HBM-2026-1217": {
        "act": act.slug, "status": "draft", "checks": ["no agreed rate for Tour tee"], "lines": []}}}))
    camp = act.root / "fans" / "campaigns"
    camp.mkdir(parents=True)
    (camp / "fc1.json").write_text(json.dumps({"code": "fc1", "recipients": ["f1", "f2"],
                                               "sends": {"f1": {"status": "sending"}}}))
    view = control.build_view(acts)
    whats = {b["what"]: b["detail"] for b in view["blockers"]}
    assert whats["Data · Shopify"].startswith("stale")
    assert "Rights · Unlicensed use" in whats
    assert whats["Money · invoice HBM-2026-1217"].startswith("1 check")
    assert "need a person's check" in whats["Fans · campaign fc1"]
    assert "no agreed rate" not in json.dumps(view)                         # the money check's words stay on its desk


def test_runs_spend_and_tasks_come_from_the_harness_files(act, acts):
    from test_management import change, save
    log = EventLog(act.home / "runs")
    log.append("run_start", task="Weekly review for the roster", config={"persona": "chief", "model": "claude-opus-5-5"})
    log.append("assistant", content=[{"type": "text", "text": "ok"}], stop_reason="end_turn",
               usage={"input": 10000, "output": 2000})
    log.append("run_end", final="done", status="verified")
    save(act, change("task", "t1", name="Call the promoter", owner="Dana", due="2026-12-20"))
    LocalStore(act.home, act).add_todo(run_id="r", persona="chief", title="Park the vinyl idea", note="")
    view = control.build_view(acts)
    run = view["observability"]["runs"][0]
    assert run["status"] == "verified" and run["turns"] == 1 and run["cost"] > 0 and run["persona"] == "chief"
    assert view["observability"]["spend"][0]["runs_7d"] == 1
    t = view["tasks"]
    assert any(x["title"] == "Call the promoter" and x["due"] == "2026-12-20" for x in t["items"])
    assert t["todos"] == {act.slug: 1} and t["dated"] >= 1


def test_building_blocks_are_read_from_the_code_and_claim_nothing_live(monkeypatch, acts):
    rows = {b["block"]: b for b in control.building_blocks()}
    assert set(rows) == {"Source-grounded retrieval", "Approved tools / MCP", "Scoped memory",
                         "Orchestration and handoffs", "Evaluations", "Observability", "Guardrails"}
    assert "MCP: not in the code (planned)" in rows["Approved tools / MCP"]["status"]
    assert "not installed" in rows["Source-grounded retrieval"]["status"]
    assert "no live connection verified" in rows["Orchestration and handoffs"]["status"]
    fake = types.ModuleType("mimh.research")
    fake.status = lambda acts: {"notes": 3, "verified": True, "body": "x" * 500, "nested": {"a": 1}}
    monkeypatch.setitem(sys.modules, "mimh.research", fake)
    assert "Research Brain reader" not in {b["block"]: b for b in control.building_blocks()}[
        "Source-grounded retrieval"]["status"]
    research = control.build_view(acts)["observability"]["research"]
    assert research == {"installed": True, "pairs": [("notes", "3"), ("verified", "True")]}
    fake.status = lambda acts: 1 / 0
    assert control.build_view(acts)["observability"]["research"]["pairs"] == [
        ("error", "ZeroDivisionError: division by zero")]


def test_the_command_line(acts, act, capsys):
    assert main(["control"]) == 0
    out = capsys.readouterr().out
    assert "APPROVALS" in out and "BUILDING BLOCKS" in out and "control.html" in out
    assert main(["control", "--json", "--no-page"]) == 0
    assert json.loads(capsys.readouterr().out)["acts"] == 1


# ---------------------------------------------------------------- evals


def test_eval_passes_saves_names_only_and_touches_no_real_act(acts, act, capsys):
    before = sorted(p.name for p in acts.iterdir())
    assert main(["eval"]) == 0
    saved = json.loads((acts / "_suite" / "evals.json").read_text())
    assert saved["ok"] and saved["failed"] == 0 and saved["passed"] >= 20
    groups = {c["group"] for c in saved["checks"]}
    assert {"skills", "rules", "cards", "audit"} <= groups
    blob = json.dumps(saved)
    assert "Claude drafted" not in blob and "$500" not in blob and "Spark Ads code so" not in blob
    assert sorted(p.name for p in acts.iterdir()) == sorted(set(before) | {"_suite"})
    assert not LocalStore(act.home, act).approvals("pending")
    assert control.build_view(acts)["observability"]["evals"]["ok"] is True


def test_eval_fails_when_a_house_rule_is_weakened(monkeypatch, acts, act, capsys):
    import mimh.act
    monkeypatch.setattr(mimh.act, "AI_WORDING", re.compile(r"(?!x)x"))
    assert main(["eval"]) == 1
    result = json.loads((acts / "_suite" / "evals.json").read_text())
    failed = {c["name"] for c in result["checks"] if c["ok"] is False}
    assert "AI wording in an email to an artist" in failed and "AI wording in a reply an artist reads" in failed
    assert "nothing refused reaches the queue" in failed
    assert "Spark Ads code in creator outreach" not in failed
    view = control.build_view(acts)
    assert any(b["what"] == "Last mimh eval failed" for b in view["blockers"])


def test_eval_catches_a_broken_audit_chain(acts):
    S.audit("a.b", "rh-001", actor="relay", acts=acts)
    S.audit("a.c", "rh-001", actor="relay", acts=acts)
    p = acts / "_suite" / "audit.jsonl"
    p.write_text(p.read_text().splitlines()[1] + "\n")
    result = evals.run_evals(acts)
    check = next(c for c in result["checks"] if c["name"] == "the audit chain verifies")
    assert check["ok"] is False and "line 1" in check["detail"] and not result["ok"]


def test_eval_runs_other_modules_fixtures_through_the_hook(monkeypatch, acts):
    research = types.ModuleType("mimh.research")
    research.eval_checks = lambda acts: [{"name": "pack verifies", "ok": True},
                                         {"name": "changed note caught", "ok": False, "detail": "not caught"},
                                         "junk"]
    monkeypatch.setitem(sys.modules, "mimh.research", research)
    monkeypatch.setitem(sys.modules, "mimh.relay", types.ModuleType("mimh.relay"))
    result = evals.run_evals(acts)
    rows = {c["name"]: c for c in result["checks"] if c["group"] in ("research", "relay")}
    assert rows["pack verifies"]["ok"] is True and rows["changed note caught"]["ok"] is False
    assert rows["unreadable check"]["ok"] is False
    assert rows["relay fixtures"]["ok"] is None and "no eval_checks" in rows["relay fixtures"]["detail"]
    assert result["failed"] == 2
    research.eval_checks = lambda acts: 1 / 0
    rows = {c["name"]: c for c in evals.run_evals(acts)["checks"] if c["group"] == "research"}
    assert rows["research fixtures"] == {"group": "research", "name": "research fixtures", "ok": False,
                                         "detail": "the hook raised ZeroDivisionError: division by zero"}

    def missing(acts):
        raise FileNotFoundError(2, "No such file or directory", "/Users/dana/Research Brain/x.md")
    research.eval_checks = missing
    detail = next(c for c in evals.run_evals(acts)["checks"] if c["group"] == "research")["detail"]
    assert "No such file or directory" in detail and "/Users" not in detail and "Brain" not in detail
