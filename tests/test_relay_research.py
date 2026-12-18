"""Agent Relay as the front door and the Research Brain behind it: a verifiable research handoff on fixtures.

Everything here is fictional and local: examples/suite/brain is a made-up Phone Lab study, and every
relay folder is a fresh temporary one. No network, no real Brain, no real Relay."""
import datetime as dt
import json
import shutil
from pathlib import Path

import pytest

from mimh import relay as RL, research as R, suite as S
from mimh.cli import main

from test_core import brain as fake_brain, tool

FIX = Path(__file__).resolve().parent.parent / "examples" / "suite"
TODAY = dt.date(2026, 12, 17)
PEOPLE = {"Dana": {"roles": ["manager", "research"]}, "Sam": {"roles": ["research"]}, "Lee": {"roles": ["coworker"]}}
WINDOWS, HOOKS = "phone-lab/posting-windows.md", "phone-lab/audio-hooks.md"
WARMUP, QUESTIONS, CAPTIONS = "phone-lab/device-warmup.md", "phone-lab/open-questions.md", "phone-lab/caption-length.md"


@pytest.fixture
def lab(tmp_path):
    """A copy of the fictional Brain, a fresh relay folder and a suite with three made-up people."""
    brain = tmp_path / "brain"
    shutil.copytree(FIX / "brain", brain)
    acts = tmp_path / "acts"
    S.save_config({"people": PEOPLE}, acts)
    relay = tmp_path / "relay"
    RL.init(relay)
    return {"brain": brain, "acts": acts, "relay": relay, "tmp": tmp_path}


def snapshot(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def make_pack(lab, name="pl-001", notes=(WINDOWS, HOOKS), to="Sam", by="Dana", copy=True):
    return R.pack(lab["brain"], name, list(notes), to=to, by=by, relay=lab["relay"], copy=copy,
                  acts=lab["acts"], today=TODAY)


def scan(lab, person="Sam", **kw):
    kw.setdefault("brain", lab["brain"])
    return RL.scan(lab["relay"], person, acts=lab["acts"], today=TODAY, now=kw.pop("now", 1_000_000.0), **kw)


def drop(lab, card: dict, name=None) -> Path:
    p = lab["relay"] / "inbox" / (name or f"{card['id']}.json")
    p.write_text(json.dumps(card))
    return p


def audit_text(acts) -> str:
    return (S.suite_dir(acts) / S.AUDIT_FILE).read_text()


# ---------------------------------------------------------------- the Brain, read-only


def test_fixture_brain_is_indexed_with_gaps_and_stale_reads_flagged(lab):
    before = snapshot(lab["brain"])
    rows = {r["path"]: r for r in R.index(lab["brain"], today=TODAY)}
    assert len(rows) == 7
    assert rows[WINDOWS]["flags"] == [] and len(rows[WINDOWS]["sources"]) == 2
    assert rows[WINDOWS]["access"] == ["research", "agents"] and rows[WINDOWS]["links"] == 2
    assert rows[HOOKS]["flags"] == ["retrieved 2026-06-01, 199 days ago (over 90)"]
    assert rows[QUESTIONS]["flags"] == ["no source link", "no source date"]
    assert rows["phone-lab/test-budget.md"]["flags"] == ["no source date"]
    assert R.index(lab["brain"], today=TODAY, days=365)[0]["flags"] == []           # the window is a setting
    assert {r["path"] for r in R.index(lab["brain"], today=TODAY, person="Lee", acts=lab["acts"])} == {
        HOOKS, "phone-lab/overview.md"}
    assert snapshot(lab["brain"]) == before                                          # nothing written


def test_front_matter_subset_and_odd_notes(lab):
    meta, body, problems = R.parse_front_matter(
        "---\ntitle: \"Quoted: title\"\nsources:\n  - https://example.org/a\n  - https://example.org/b\n"
        "access: [Sam, research]\n# a comment\nthis line is not yaml\n---\n# Heading\nText")
    assert meta["title"] == "Quoted: title" and meta["sources"] == ["https://example.org/a", "https://example.org/b"]
    assert meta["access"] == ["Sam", "research"] and problems == ["front matter line 8 not understood"]
    assert body.strip().startswith("# Heading")
    n = R.parse_note("x/plain.md", b"# Just a heading\n\nNo front matter. See [[other|the other one]].")
    assert n.title == "Just a heading" and n.access == [] and n.links == ["other"]
    assert "no access list: manager only" in R.flags(n, today=TODAY)
    # hidden folders, links and non-Markdown files are not read
    (lab["brain"] / ".obsidian").mkdir()
    (lab["brain"] / ".obsidian" / "secret.md").write_text("---\naccess: [everyone]\n---\nhidden")
    (lab["brain"] / "linked.md").symlink_to(lab["brain"] / WINDOWS)
    (lab["brain"] / "notes.txt").write_text("not a note")
    assert len(R.load_brain(lab["brain"])) == 7


def test_ask_is_source_grounded_and_scoped_to_what_the_person_may_read(lab, capsys):
    sam = R.ask(lab["brain"], "evening posting window", "Sam", acts=lab["acts"], today=TODAY)
    assert sam[0]["path"] == WINDOWS and sam[0]["sources"][0].startswith("https://example.com/")
    assert sam[0]["source_date"] == "2026-11-20" and "evening window" in sam[0]["snippet"]
    # plain questions find the note: post / posts / posting meet, question words don't count
    assert R.ask(lab["brain"], "when should we post?", "Sam", acts=lab["acts"], today=TODAY)[0]["path"] == WINDOWS
    # Lee (coworker) may read only the `everyone` notes: the research note isn't ranked, counted or named
    lee = R.ask(lab["brain"], "evening posting window", "Lee", acts=lab["acts"], today=TODAY)
    assert WINDOWS not in {h["path"] for h in lee}
    assert WARMUP not in {h["path"] for h in R.ask(lab["brain"], "three days ordinary browsing warm-up", "Lee",
                                                    acts=lab["acts"], today=TODAY)}
    assert R.ask(lab["brain"], "ordinary browsing", "Lee", acts=lab["acts"], today=TODAY) == []
    assert R.ask(lab["brain"], "ordinary browsing", "Dana", acts=lab["acts"], today=TODAY)[0]["path"] == WARMUP
    # an unsourced note never answers, even for someone who may read it
    assert QUESTIONS not in {h["path"] for h in R.ask(lab["brain"], "replies comments reach", "Sam",
                                                       acts=lab["acts"], today=TODAY)}
    # a stale note still answers, with the warning beside it
    hook = R.ask(lab["brain"], "sound first two seconds", "Lee", acts=lab["acts"], today=TODAY)[0]
    assert hook["path"] == HOOKS and "199 days ago" in R.cite([hook])
    S.save_config({"people": PEOPLE, "components": {"research_brain": {"path": str(lab["brain"])}}}, lab["acts"])
    import os
    os.environ["MIMH_ACTS"] = str(lab["acts"])
    try:
        assert main(["research", "ask", "ordinary browsing", "--as", "Lee"]) == 0
        assert capsys.readouterr().out.strip() == "no sourced note"
        assert main(["research", "ask", "evening window", "--as", "Sam", "--today", "2026-12-17"]) == 0
        out = capsys.readouterr().out
        assert "Posting windows for test accounts" in out and "https://example.com/reports/posting-windows" in out
    finally:
        del os.environ["MIMH_ACTS"]


def test_agents_see_only_notes_open_to_agents_or_everyone(lab):
    hits = R.agent_search(lab["brain"], "evening window captions replies warm-up sound")
    paths = {h["path"] for h in hits}
    assert WINDOWS in paths and HOOKS in paths
    assert not paths & {WARMUP, CAPTIONS, QUESTIONS}     # manager-only, research-only, and unsourced


# ---------------------------------------------------------------- packs


def test_a_pack_is_one_card_plus_a_manifest_and_never_overwrites(lab):
    before = snapshot(lab["brain"])
    out = make_pack(lab)
    folder = lab["relay"] / "packs" / "pl-001"
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["to"] == "Sam" and manifest["by"] == "Dana" and manifest["copied"] is True
    assert [n["path"] for n in manifest["notes"]] == [WINDOWS, HOOKS]
    assert manifest["notes"][0]["sha256"] == S.digest((lab["brain"] / WINDOWS).read_bytes())
    assert (folder / "notes" / WINDOWS).read_bytes() == (lab["brain"] / WINDOWS).read_bytes()
    cards = list((lab["relay"] / "inbox").iterdir())
    assert [c.name for c in cards] == ["pl-001.json"]
    card = json.loads(cards[0].read_text())
    assert S.validate_card(card) == [] and card["kind"] == "research_handoff"
    assert card["payload"] == {"path": "packs/pl-001/manifest.json", "sha256": out["sha256"]}
    assert out["sha256"] == S.digest((folder / "manifest.json").read_bytes())
    with pytest.raises(ValueError, match="already exists"):
        make_pack(lab)
    assert snapshot(lab["brain"]) == before


def test_a_pack_refuses_notes_the_receiver_may_not_read(lab):
    with pytest.raises(ValueError, match="Lee may not read phone-lab/posting-windows.md"):
        make_pack(lab, to="Lee")
    with pytest.raises(ValueError, match="not found, or not yours"):
        make_pack(lab, notes=(WARMUP,), by="Sam", to="Dana")
    with pytest.raises(ValueError, match="relative"):
        make_pack(lab, notes=("../escape.md",))
    assert list((lab["relay"] / "inbox").iterdir()) == [] and not (lab["relay"] / "packs").exists()


# ---------------------------------------------------------------- verify


def verify(lab, person="Sam", **kw):
    card = json.loads((lab["relay"] / "inbox" / "pl-001.json").read_text())
    return R.verify_card(card, lab["relay"], person, acts=lab["acts"], today=TODAY, **kw)


def test_verify_passes_a_fresh_pack_and_warns_on_a_stale_note(lab):
    make_pack(lab, notes=(WINDOWS,))
    assert verify(lab)["status"] == "verified"
    shutil.rmtree(lab["relay"] / "packs")
    (lab["relay"] / "inbox" / "pl-001.json").unlink()
    make_pack(lab)
    res = verify(lab)
    assert res["status"] == "verified with warnings"
    stale = next(r for r in res["notes"] if r["path"] == HOOKS)
    assert stale["status"] == "warning" and "199 days ago" in stale["reasons"][0]


def test_a_tampered_note_fails(lab):
    make_pack(lab)
    copy = lab["relay"] / "packs" / "pl-001" / "notes" / WINDOWS
    copy.write_text(copy.read_text().replace("1.4 times", "4 times"))
    res = verify(lab)
    assert res["status"] == "failed" and not res["transient"]
    bad = next(r for r in res["notes"] if r["path"] == WINDOWS)
    assert "sha256 does not match (copy)" in bad["reasons"][0]
    # without copies, the Brain itself is the reference: a note edited after packing fails too
    shutil.rmtree(lab["relay"] / "packs")
    (lab["relay"] / "inbox" / "pl-001.json").unlink()
    make_pack(lab, copy=False)
    assert verify(lab, brain=lab["brain"])["status"] == "verified with warnings"
    note = lab["brain"] / WINDOWS
    note.write_text(note.read_text() + "\nedited later\n")
    assert verify(lab, brain=lab["brain"])["status"] == "failed"


def test_a_tampered_manifest_or_card_fails(lab):
    make_pack(lab)
    m = lab["relay"] / "packs" / "pl-001" / "manifest.json"
    data = json.loads(m.read_text())
    data["to"] = "Lee"
    m.write_text(json.dumps(data))
    res = verify(lab)
    assert res["status"] == "failed" and res["problems"] == ["manifest sha256 does not match the card"]


def test_the_receiver_without_access_fails_without_the_note_being_named(lab):
    make_pack(lab)
    res = verify(lab, person="Lee")
    assert res["status"] == "failed"
    hidden = next(r for r in res["notes"] if r["n"] == 1)
    # one reason for "missing" and "may not read", so verify can't be used to learn what the Brain holds
    assert hidden["path"] == "" and hidden["title"] == "" and hidden["reasons"] == [R.NOT_READABLE]
    assert "Posting windows" not in json.dumps(res)
    assert res["warnings"] == ["pack is addressed to Sam, checked as Lee"] and res["problems"] == []


def test_a_missing_file_is_transient_not_a_failure_of_the_pack(lab):
    make_pack(lab, copy=False)
    res = verify(lab)                                    # no copies and no Brain to check against
    assert res["status"] == "failed" and res["transient"]
    (lab["relay"] / "packs" / "pl-001" / "manifest.json").rename(lab["tmp"] / "aside.json")
    res = verify(lab, brain=lab["brain"])
    assert res["transient"] and res["problems"] == ["manifest not found yet"]


def test_verify_from_the_command_line_audits_ids_and_hashes_only(lab, monkeypatch, capsys):
    monkeypatch.setenv("MIMH_ACTS", str(lab["acts"]))
    make_pack(lab)
    card = lab["relay"] / "inbox" / "pl-001.json"
    assert main(["research", "verify", str(card), "--as", "Sam", "--today", "2026-12-17"]) == 0
    out = capsys.readouterr().out
    assert "VERIFIED WITH WARNINGS" in out and "199 days ago" in out
    assert main(["research", "verify", str(card), "--as", "Lee", "--today", "2026-12-17"]) == 2
    assert "note 1 (not shown)" in capsys.readouterr().out
    assert S.verify_audit(lab["acts"])["ok"]


# ---------------------------------------------------------------- relay folders


def test_relay_init_only_in_a_new_or_empty_folder(tmp_path, capsys):
    assert len(RL.init(tmp_path / "new")) == 2
    assert RL.init(tmp_path / "new") == []                 # already set up: nothing to do
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / ".DS_Store").write_bytes(b"")
    assert len(RL.init(empty)) == 2
    theirs = tmp_path / "theirs"
    theirs.mkdir()
    (theirs / "board.json").write_text("{}")
    with pytest.raises(ValueError, match="other files"):
        RL.init(theirs)
    assert [p.name for p in theirs.iterdir()] == ["board.json"]
    assert main(["relay", "init", str(theirs)]) == 2
    assert "may be Agent Relay's own folder" in capsys.readouterr().err


# ---------------------------------------------------------------- relay scan


def test_scan_verifies_a_handoff_and_answers_once_in_the_outbox(lab):
    make_pack(lab)
    inbox_before = snapshot(lab["relay"] / "inbox")
    rep = scan(lab)
    assert rep["done"] == [("pl-001", "verified with warnings (2 notes, 1 warned)")]
    assert snapshot(lab["relay"] / "inbox") == inbox_before           # never edited or deleted
    out = list((lab["relay"] / "outbox").iterdir())
    assert len(out) == 1
    res = json.loads(out[0].read_text())
    assert S.validate_card(res) == [] and res["kind"] == "result" and res["status"] == "done"
    assert res["to"] == "Dana" and "Posting windows" not in out[0].read_text()
    again = scan(lab)
    assert again["already"] == 1 and not again["done"] and len(list((lab["relay"] / "outbox").iterdir())) == 1
    st = RL.status(lab["acts"])
    assert st[0]["status"] == "done" and st[0]["attempts"] == 1


def test_permanent_problems_fail_at_once(lab):
    make_pack(lab)
    copy = lab["relay"] / "packs" / "pl-001" / "notes" / HOOKS
    copy.write_text("tampered")
    (lab["relay"] / "inbox" / "broken.json").write_text("{not json")
    drop(lab, {"v": 1, "id": "bad-kind", "kind": "send_email", "title": "x", "owner": "Dana", "status": "queued"})
    rep = scan(lab)
    ids = sorted(c for c, _ in rep["failed"])
    assert ids[:2] == ["bad-kind", "pl-001"] and ids[2].startswith("unreadable-") and not rep["retrying"]
    assert all(e["attempts"] == 1 and e["status"] == "failed" for e in S.load_relay_state(lab["acts"]).values())
    results = [json.loads(p.read_text()) for p in (lab["relay"] / "outbox").iterdir()]
    assert len(results) == 3 and all(r["status"] == "failed" and S.validate_card(r) == [] for r in results)
    assert scan(lab)["already"] == 3


def test_a_transient_miss_is_retried_with_backoff_and_resumes(lab):
    make_pack(lab)
    manifest = lab["relay"] / "packs" / "pl-001" / "manifest.json"
    manifest.rename(lab["tmp"] / "syncing.json")                     # the card arrived before its pack
    t = 1_000_000.0
    rep = scan(lab, now=t)
    assert rep["retrying"] == [("pl-001", "1m", "manifest not found yet")]
    entry = next(iter(S.load_relay_state(lab["acts"]).values()))
    assert entry["status"] == "queued" and entry["attempts"] == 1 and entry["next_try"] == t + 60
    assert list((lab["relay"] / "outbox").iterdir()) == []
    assert scan(lab, now=t + 30)["waiting"]                          # not before its time
    (lab["tmp"] / "syncing.json").rename(manifest)                    # the sync finishes
    rep = scan(lab, now=t + 61)
    assert rep["done"] and next(iter(S.load_relay_state(lab["acts"]).values()))["attempts"] == 2


def test_five_transient_failures_block_until_the_manager_retries(lab, monkeypatch, capsys):
    make_pack(lab)
    manifest = lab["relay"] / "packs" / "pl-001" / "manifest.json"
    manifest.rename(lab["tmp"] / "aside.json")
    t, waits = 1_000_000.0, []
    for _ in range(4):
        rep = scan(lab, now=t)
        waits.append(rep["retrying"][0][1])
        t = next(iter(S.load_relay_state(lab["acts"]).values()))["next_try"]
    assert waits == ["1m", "5m", "30m", "2h"]
    rep = scan(lab, now=t)
    assert rep["blocked"] and "blocked after 5 tries" in rep["blocked"][0][1]
    blocked = json.loads(next((lab["relay"] / "outbox").iterdir()).read_text())
    assert blocked["status"] == "blocked" and "relay retry pl-001" in blocked["next_step"]
    assert scan(lab, now=t + 99_999)["already"] == 1                 # stays blocked on its own
    monkeypatch.setenv("MIMH_ACTS", str(lab["acts"]))
    assert main(["relay", "retry", "nope"]) == 2
    (lab["tmp"] / "aside.json").rename(manifest)                      # the manager fixes the cause
    assert main(["relay", "retry", "pl-001", "--by", "Dana"]) == 0
    rep = scan(lab, now=t + 100_000)
    assert rep["done"] and len(list((lab["relay"] / "outbox").iterdir())) == 2
    assert main(["relay", "retry", "pl-001"]) == 2                    # done is not blocked
    assert "not blocked" in capsys.readouterr().err


def test_an_interrupted_scan_reuses_its_result_instead_of_writing_another(lab):
    make_pack(lab)
    scan(lab)
    (S.suite_dir(lab["acts"]) / S.RELAY_STATE).unlink()               # crash before state was saved
    rep = scan(lab)
    assert rep["done"] and len(list((lab["relay"] / "outbox").iterdir())) == 1


def test_approval_requests_queue_for_the_manager_and_nothing_runs(act, acts, capsys):
    relay = acts.parent / "relay"
    RL.init(relay)
    card = {"v": 1, "id": "ap-001", "kind": "approval_request", "status": "queued", "owner": "Dana",
            "title": "Approve the Phone Lab round two budget", "next_step": "a person orders the phones",
            "from": "Lee", "to": "Dana"}
    (relay / "inbox" / "ap-001.json").write_text(json.dumps(card))
    rep = RL.scan(relay, "Dana", acts=acts, now=1_000_000.0)          # no act: blocked, not guessed
    assert rep["blocked"] and "needs an act" in rep["blocked"][0][1]
    assert RL.retry("ap-001", by="Dana", acts=acts) == 1
    rep = RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_100.0)
    aid = rep["done"][0][1].split()[-1]
    from mimh.store import LocalStore
    row = next(r for r in LocalStore(act.home, act).approvals() if r["id"] == aid)
    # The run id carries the card's digest, so another card reusing the id never shares this decision.
    assert row["kind"] == "decision" and row["relay_card"] == "ap-001" and row["run"].startswith("relay-ap-001-")
    assert row["call"]["options"] == ["Yes, as the card asks", "No"] and row["call"]["pick"] is None
    assert main(["-a", "harbor-lights", "answer", aid, "a", "--resume"]) == 0
    assert "Nothing runs from it" in capsys.readouterr().out
    assert not list((act.work / ".mimh").rglob("relay-ap-001*"))      # no agent run was started or resumed
    assert RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_200.0)["already"] == 1


def test_tasks_are_recorded_for_the_control_room_and_other_cards_are_left_alone(lab):
    drop(lab, {"v": 1, "id": "task-001", "kind": "task", "status": "queued", "owner": "Sam",
               "title": "Draft round two questions", "to": "Sam", "date": "2026-12-20", "next_step": "list five"})
    drop(lab, {"v": 1, "id": "task-lee", "kind": "task", "status": "queued", "owner": "Lee",
               "title": "Lee's own task", "to": "Lee"})
    drop(lab, {"v": 1, "id": "res-elsewhere", "kind": "result", "status": "done", "owner": "Lee", "title": "An answer"})
    (lab["relay"] / "inbox" / "notes.txt").write_text("not a card")
    (lab["relay"] / "inbox" / "link.json").symlink_to(lab["relay"] / "inbox" / "task-001.json")
    rep = scan(lab)
    assert rep["done"] == [("task-001", "recorded for Sam")]
    assert "task-lee" not in json.dumps(rep) and rep["already"] == 0   # Lee's card: not counted or named
    reasons = {why for _, why in rep["skipped"]}
    assert reasons == {"a link: not followed", "not a .json card", "a result card: nothing to do"}
    entry = next(iter(S.load_relay_state(lab["acts"]).values()))
    assert entry["handoff"] == {"title": "Draft round two questions", "owner": "Sam", "to": "Sam",
                                "date": "2026-12-20", "next_step": "list five"}
    assert RL.scan(lab["relay"], "Lee", acts=lab["acts"], now=1_000_100.0)["done"] == [("task-lee", "recorded for Lee")]


def test_the_audit_holds_ids_and_hashes_never_content(lab, monkeypatch, capsys):
    make_pack(lab)
    scan(lab)
    text = audit_text(lab["acts"])
    for note in (WINDOWS, HOOKS):
        n = R.read_note(lab["brain"], note)
        assert n.title not in text and n.sources[0] not in text and "fictional" not in text
    assert "posting-windows" not in text and "1.4 times" not in text
    for line in text.splitlines():
        e = json.loads(line)
        assert set(e) == {"ts", "actor", "action", "ref", "ok", "sha256", "detail", "prev", "hash"}
        assert len(e["detail"]) <= 160
    monkeypatch.setenv("MIMH_ACTS", str(lab["acts"]))
    assert main(["relay", "audit"]) == 0
    assert "audit chain: intact" in capsys.readouterr().out


def test_the_agent_tool_cites_open_notes_only_and_logs_ids(act, acts):
    shared = acts.parent / "brain"
    shutil.copytree(FIX / "brain", shared)
    from mimh import Agent
    no_brain = Agent(act.work, brain=fake_brain([]), act=act, persona="marketing")
    assert "search_research" not in {t["name"] for t in no_brain.tools}    # no Brain set: no tool
    S.save_config({"components": {"research_brain": {"path": str(shared), "status": "in progress"}}}, acts)
    a = Agent(act.work, brain=fake_brain([
        [tool("s", "search_research", query="evening window warm-up captions replies")],
        [tool("d", "done", summary="Cited the posting windows note with its source and dates.",
              not_checked="whether the fictional sample holds")]]), act=act, persona="marketing")
    assert "search_research" in {t["name"] for t in a.tools}
    a.run("what does the research say about posting times?")
    res = next(e["result"]["content"] for e in a.log.events() if e["kind"] == "tool_result")
    assert "Posting windows for test accounts" in res and "https://example.com/reports/posting-windows" in res
    assert "retrieved: 2026-12-12" in res
    for hidden in ("Device warm-up", "Caption length", "Open questions"):
        assert hidden not in res
    logged = next(e for e in a.log.events() if e["kind"] == "research_search")
    assert logged["notes"] and all(set(n) == {"id", "sha256"} for n in logged["notes"])
    text = audit_text(acts)
    assert R.note_id(WINDOWS) in text and "Posting windows" not in text and "agent:" in text
