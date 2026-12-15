"""Regression cases from real failures in the private harness this one came from.
Every real mistake becomes a case; a change that breaks one is not an upgrade."""
import time

import pytest

from mimh import Agent, EventLog
from mimh.cli import main
from mimh.guard import find_repeat, fingerprint, sweep_waiting, weak_verify
from mimh.routes import ROUTES, outcome_for, route
from mimh.store import LocalStore
from test_core import brain, tool

TASK = "Find 3 brand partners for the Night Swim single"


def _ask(act, run_id):
    a = Agent(act.work, brain=brain([[tool("ask", "ask_owner", question="Go ahead with brand partners?",
                                           options=["Time-box it", "Park it with no date"], pick=0,
                                           unblocks="partner drafts")]]), act=act, persona="chief", run_id=run_id)
    assert a.run(TASK) is None
    return a


# The same request came in 3 times in 4 minutes.
def test_case_duplicate_request_refused_while_waiting_and_after_park(act, capsys):
    _ask(act, "bp-1")
    fp = fingerprint(TASK, "chief", act.slug)
    hit = find_repeat(act.home, fp)
    assert hit["run"] == "bp-1" and "waiting on the manager" in hit["why"]
    assert find_repeat(act.home, fingerprint(TASK.upper() + "  ", "chief", act.slug))   # case and spacing don't dodge it
    assert find_repeat(act.home, fingerprint(TASK, "marketing", act.slug)) is None    # another role is another task
    b = brain([[tool("d", "done", summary="parked per the decider, nothing researched, nothing sent", not_checked="nothing")]])
    Agent(act.work, brain=b, act=act, run_id="bp-1").decide("b) Park it with no date", via="Ava")
    assert "parked" in find_repeat(act.home, fp, now=time.time() + 30 * 86400)["why"]   # a park outlasts the window
    assert main(["-a", act.slug, "run", TASK, "--as", "chief"]) == 3
    assert "duplicate: not started" in capsys.readouterr().out
    row = LocalStore(act.home, act)._read("ledger.jsonl")[-1]
    assert row["outcome"] == "No-op" and "bp-1" in row["notes"] + row["summary"]


def test_case_finished_run_is_a_duplicate_only_inside_the_window(tmp_path):
    Agent(tmp_path, brain=brain([[tool("d", "done", summary="made hello.py and ran it, it printed the line",
                                       not_checked="nothing")]])).run("make hello.py")
    fp = fingerprint("make hello.py")
    assert find_repeat(tmp_path / ".mimh", fp)
    assert find_repeat(tmp_path / ".mimh", fp, now=time.time() + 7 * 3600) is None


# A run was answered, but its waiting file stayed.
def test_case_answered_run_clears_its_waiting_file(act):
    _ask(act, "bp-2")
    assert (act.home / "waiting/bp-2.md").exists()
    b = brain([[tool("d", "done", summary="parked per the decider, no research and nothing drafted", not_checked="nothing")]])
    Agent(act.work, brain=b, act=act, run_id="bp-2").decide("b) Park it", via="Ava")
    assert not (act.home / "waiting/bp-2.md").exists()


def test_case_sweep_clears_stale_waiting_files(act):
    (act.home / "waiting").mkdir(parents=True)
    (act.home / "waiting/ghost.md").write_text("WAITING · old")
    _ask(act, "live-one")
    assert sweep_waiting(act.home) == ["ghost"]
    assert (act.home / "waiting/live-one.md").exists()


def test_case_cost_report_is_current_after_every_run(tmp_path):
    Agent(tmp_path, brain=brain([[tool("d", "done", summary="wrote the file and read it back to check its contents",
                                       not_checked="nothing")]])).run("quick task")
    rep = next((tmp_path / "reports").glob("cost-*.md")).read_text()
    assert "quick task" in rep and "after the latest run" in rep


# A verify command only proved a report existed.
@pytest.mark.parametrize("cmd,weak", [
    ("test -s ROLLUP.md", True), ("ls gap-*.md >/dev/null && test -s ROLLUP.md", True), ("true", True),
    ("grep -qi verdict gap-report.md", False), ("pytest -q", False), (None, False)])
def test_case_weak_verify_detected(cmd, weak):
    assert weak_verify(cmd) is weak


def test_case_weak_verify_logs_partial_with_reason(act):
    a = Agent(act.work, brain=brain([[tool("w", "write_file", path="ROLLUP.md", content="anything\n")],
                                     [tool("d", "done", summary="wrote the roll-up", not_checked="nothing")]]),
              act=act, verify_cmd="test -s ROLLUP.md")
    assert a.run("write the royalty roll-up")
    row = LocalStore(act.home, act)._read("ledger.jsonl")[-1]
    assert row["outcome"] == "Partial" and "weak check" in row["evidence"] and "Next: re-check" in row["notes"]


def test_case_done_records_what_was_not_checked(act):
    a = Agent(act.work, brain=brain([[tool("d", "done", summary="fixed the export formatter and ran the empty case",
                                           not_checked="the real browser download path")]]), act=act)
    assert "Not checked: the real browser download path" in a.run("fix the csv export")


def test_case_every_end_status_has_a_route():
    for status in ("verified", "verified_weak", "done_unverified", "waiting_on_manager", "verify_failed",
                   "out_of_turns", "over_budget", "duplicate"):
        assert route(status)
    with pytest.raises(ValueError, match="Unhandled"):
        route("looks_fine")
    assert outcome_for("looks_fine")[0] == "Failed"
    assert outcome_for("verified", evidence="")[0] == "Partial"
    assert {o for o, _ in ROUTES.values()} <= {"Success", "Partial", "Failed", "Blocked", "No-op"}


def test_case_old_runs_without_a_fingerprint_still_count(tmp_path):
    log = EventLog(tmp_path / ".mimh/runs", "old-run")
    log.append("run_start", task=TASK, config={"persona": "chief"})
    log.append("decision", answer="b) Park it with no date", via="Ava")
    hit = find_repeat(tmp_path / ".mimh", fingerprint(TASK, "chief"))
    assert hit and "parked" in hit["why"]
