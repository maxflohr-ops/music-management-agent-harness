"""Relay and audit hardening: who processes a card, hostile inbox files, approval versions, the audit trail.

Every fixture is fictional and local: a copy of examples/suite/brain, a fresh relay folder, made-up people
(Dana: manager and research, Sam: research, Lee: coworker). No network, no real Relay."""
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from mimh import relay as RL, research as R, suite as S
from mimh.cli import main
from mimh.store import LocalStore

from test_relay_research import HOOKS, PEOPLE, WINDOWS, drop, lab, make_pack, scan  # noqa: F401 (lab is a fixture)

ROOT = Path(__file__).resolve().parent.parent


def task(cid, **extra):
    c = {"v": 1, "id": cid, "kind": "task", "status": "queued", "title": f"Task {cid}", "owner": "Lee"}
    c.update(extra)
    return c


def ask(cid, title, **extra):
    c = {"v": 1, "id": cid, "kind": "approval_request", "status": "queued", "title": title, "owner": "Sam",
         "from": "Sam", "to": "Dana"}
    c.update(extra)
    return c


def state(acts):
    return S.load_relay_state(acts)


def outbox(lab):
    return sorted(p.name for p in (lab["relay"] / "outbox").iterdir())


# ---------------------------------------------------------------- 1, 2, 11: who processes a card


def test_the_managers_scan_leaves_a_card_addressed_to_someone_else_alone(lab):
    make_pack(lab, to="Sam")                                           # card and manifest: to Sam
    drop(lab, task("t-lee", to="Lee"))
    rep = scan(lab, "Dana")                                            # Dana is the manager
    assert not any(rep[k] for k in ("done", "failed", "blocked", "retrying", "waiting", "errors"))
    assert state(lab["acts"]) == {} and outbox(lab) == []
    rep = scan(lab, "Sam", now=1_000_100.0)
    assert rep["done"] == [("pl-001", "verified with warnings (2 notes, 1 warned)")]


def test_to_matches_a_name_or_a_role_and_everyone_means_anyone_however_written(lab):
    drop(lab, task("t-role", to="Research"))                           # a role, any case
    drop(lab, task("t-all", to=" EveryOne "))                          # everyone, any spacing or case
    drop(lab, task("t-name", to="sam "))
    assert {c for c, _ in scan(lab, "Sam")["done"]} == {"t-role", "t-all", "t-name"}
    assert {c for c, _ in scan(lab, "Lee", now=1_000_100.0)["done"]} == set()     # t-all already done once
    dana = {c for c, _ in RL.scan(lab["relay"], "Dana", acts=lab["acts"], now=1_000_200.0)["done"]}
    assert dana == set()                                                # t-role was Sam's: done once, not again


def test_without_to_the_access_list_decides_as_documented(lab):
    drop(lab, task("t-acc", access=["research"]))
    drop(lab, task("t-free"))
    assert {c for c, _ in scan(lab, "Lee")["done"]} == {"t-free"}
    assert {c for c, _ in scan(lab, "Sam", now=1_000_100.0)["done"]} == {"t-acc"}


def test_a_research_handoff_is_verified_as_the_addressee(lab, monkeypatch):
    make_pack(lab, to="Sam")
    seen = []
    real = R.verify_card

    def spy(card, relay, person, **kw):
        seen.append(person)
        return real(card, relay, person, **kw)

    monkeypatch.setattr(R, "verify_card", spy)
    scan(lab, "Dana")
    scan(lab, "Sam", now=1_000_100.0)
    assert seen == ["Sam"]


@pytest.mark.parametrize("who", ["everyone ", "Manager", "agents", "research"])
def test_scan_as_names_one_person_not_a_label_or_role(lab, who):
    with pytest.raises(ValueError, match="names one person"):
        scan(lab, who)


# ---------------------------------------------------------------- 3: hostile inbox files


def test_a_deeply_nested_card_fails_alone_and_later_cards_still_run(lab):
    (lab["relay"] / "inbox" / "a-nested.json").write_bytes(b"[" * 60000)
    drop(lab, task("zz-good", to="Sam"))
    rep = scan(lab)
    assert rep["done"] == [("zz-good", "recorded for Lee")]
    assert [why for _, why in rep["failed"]] == ["invalid card"]
    assert any("nested too deeply" in e.get("last_error", "") for e in state(lab["acts"]).values())


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX only")
def test_a_pipe_named_like_a_card_is_skipped_without_waiting(lab):
    os.mkfifo(lab["relay"] / "inbox" / "a-pipe.json")
    drop(lab, task("zz-good", to="Sam"))
    rep = scan(lab)                                                    # would block forever if it opened the pipe
    assert rep["done"] == [("zz-good", "recorded for Lee")]
    assert [why for _, why in rep["skipped"]] == ["not a regular file: not read"]


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="POSIX only")
def test_a_socket_named_like_a_card_is_skipped(lab, tmp_path):
    s = socket.socket(socket.AF_UNIX)
    try:
        s.bind(str(lab["relay"] / "inbox" / "a-sock.json"))
    except OSError:
        pytest.skip("socket path too long here")
    try:
        drop(lab, task("zz-good", to="Sam"))
        rep = scan(lab)
        assert rep["done"] == [("zz-good", "recorded for Lee")] and rep["skipped"]
    finally:
        s.close()


def test_a_card_that_vanishes_mid_scan_is_skipped_not_fatal(lab, monkeypatch):
    drop(lab, task("a-gone", to="Sam"))
    drop(lab, task("zz-good", to="Sam"))
    real = os.lstat

    def lstat(p, *a, **kw):
        if str(p).endswith("a-gone.json"):
            raise FileNotFoundError(p)
        return real(p, *a, **kw)

    monkeypatch.setattr(os, "lstat", lstat)
    rep = scan(lab)
    assert rep["done"] == [("zz-good", "recorded for Lee")]
    assert [why for _, why in rep["skipped"]] == ["gone before it was read"]


def test_a_manifest_that_breaks_the_checker_fails_that_card_only(lab):
    data = (lab["brain"] / WINDOWS).read_bytes()
    body = json.dumps({"v": 1, "id": "aa-bad", "by": "Dana", "to": 123,
                       "notes": [R.parse_note(WINDOWS, data).meta()]}).encode()
    (lab["relay"] / "packs" / "aa-bad").mkdir(parents=True)
    (lab["relay"] / "packs" / "aa-bad" / "manifest.json").write_bytes(body)
    drop(lab, {"v": 1, "id": "aa-bad", "kind": "research_handoff", "status": "queued", "title": "t", "owner": "Dana",
               "to": "Sam", "payload": {"path": "packs/aa-bad/manifest.json", "sha256": S.digest(body)}})
    make_pack(lab, name="zz-good")
    rep = scan(lab)
    assert [c for c, _ in rep["done"]] == ["zz-good"] and [c for c, _ in rep["failed"]] == ["aa-bad"]
    assert scan(lab, now=1_000_100.0)["already"] == 2                  # state was saved for both


def test_an_unexpected_error_in_a_check_fails_that_card_and_the_scan_goes_on(lab, monkeypatch):
    make_pack(lab, name="aa-boom")
    drop(lab, task("zz-good", to="Sam"))

    def boom(*a, **kw):
        raise AttributeError("'int' object has no attribute 'lower'")

    monkeypatch.setattr(R, "verify_card", boom)
    rep = scan(lab)
    assert rep["failed"] == [("aa-boom", "check failed")] and rep["done"] == [("zz-good", "recorded for Lee")]
    entry = next(e for e in state(lab["acts"]).values() if e["id"] == "aa-boom")
    assert entry["status"] == "failed" and entry["last_error"] == "check failed: AttributeError"


def test_an_error_even_writing_the_result_is_listed_and_tried_again_next_scan(lab, monkeypatch):
    drop(lab, task("aa-first", to="Sam"))
    drop(lab, task("zz-good", to="Sam"))
    real = RL._result

    def flaky(relay, card, cid, *a, **kw):
        if cid == "aa-first":
            raise RuntimeError("disk trouble")
        return real(relay, card, cid, *a, **kw)

    monkeypatch.setattr(RL, "_result", flaky)
    rep = scan(lab)
    assert rep["errors"] == [("aa-first", "RuntimeError: disk trouble")] and rep["done"] == [("zz-good", "recorded for Lee")]
    monkeypatch.setattr(RL, "_result", real)
    assert scan(lab, now=1_000_100.0)["done"] == [("aa-first", "recorded for Lee")]


def test_a_card_over_the_cap_is_read_only_up_to_the_cap(lab, monkeypatch):
    (lab["relay"] / "inbox" / "big.json").write_bytes(b" " * (5 * 1024 * 1024))
    reads = []
    real = os.read

    def counted(fd, n):
        b = real(fd, n)
        reads.append(len(b))
        return b

    monkeypatch.setattr(os, "read", counted)
    rep = scan(lab)
    assert rep["failed"] and sum(reads) <= RL.MAX_CARD_BYTES + 1


# ---------------------------------------------------------------- 4: a card still being written


def test_a_half_written_card_waits_and_an_old_unparseable_one_fails(lab):
    full = json.dumps(task("task-7", to="Sam"))
    p = lab["relay"] / "inbox" / "task-7.json"
    p.write_text(full[: len(full) // 2])
    mtime = p.stat().st_mtime
    rep = scan(lab, now=mtime + 30)
    assert rep["waiting"] and not rep["failed"] and state(lab["acts"]) == {} and outbox(lab) == []
    p.write_text(full)                                                  # the sync finishes
    assert scan(lab, now=p.stat().st_mtime + 31)["done"] == [("task-7", "recorded for Lee")]
    old = lab["relay"] / "inbox" / "junk.json"
    old.write_text("{not json")
    os.utime(old, (mtime - 3600, mtime - 3600))
    rep = scan(lab, now=mtime + 60)
    assert [v for _, v in rep["failed"]] == ["invalid card"]


# ---------------------------------------------------------------- 5: approval requests


def test_two_cards_reusing_an_id_get_separate_decisions_and_a_yes_lands_only_on_the_live_one(act, acts):
    relay = acts.parent / "relay"
    RL.init(relay)
    (relay / "inbox" / "a.json").write_text(json.dumps(ask("ask-1", "Book the van for Chicago")))
    (relay / "inbox" / "b.json").write_text(json.dumps(ask("ask-1", "Pay the promoter deposit")))
    rep = RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_000.0)
    first, second = (v.split()[-1] for _, v in rep["done"])
    assert first != second
    st = LocalStore(act.home, act)
    rows = {r["id"]: r for r in st.approvals(None)}
    assert rows[first]["status"] == "superseded" and rows[first]["superseded_by"] == second
    assert [r["call"]["question"] for r in st.approvals("pending")] == ["Pay the promoter deposit"]
    with pytest.raises(ValueError, match="superseded"):
        st.record_answer(first, "yes", by="Dana")
    hit = st.record_answer(second, "yes", by="Dana")
    assert hit["call"]["question"] == "Pay the promoter deposit" and hit["status"] == "decided"
    old = next(e for e in S.load_relay_state(acts).values() if e.get("approval") == first)
    assert old["approval_status"] == "superseded" and old["approval_superseded_by"] == second


def test_an_edited_approval_card_replaces_the_old_question(act, acts):
    relay = acts.parent / "relay"
    RL.init(relay)
    card = ask("ask-1", "Book the Chicago room for $500?")
    (relay / "inbox" / "ask-1.json").write_text(json.dumps(card))
    RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_000.0)
    card["title"] = "Book the Chicago room for $5,000?"
    (relay / "inbox" / "ask-1.json").write_text(json.dumps(card))
    RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_100.0)
    pending = LocalStore(act.home, act).approvals("pending")
    assert [r["call"]["question"] for r in pending] == ["Book the Chicago room for $5,000?"]
    (S.suite_dir(acts) / S.RELAY_STATE).unlink()                        # state lost: the same card is not asked twice
    RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_200.0)
    assert len(LocalStore(act.home, act).approvals("pending")) == 1


def test_approval_next_steps_are_pasteable_and_in_order(act, acts, tmp_path):
    relay = tmp_path / "my relay"
    RL.init(relay)
    (relay / "inbox" / "ap-001.json").write_text(json.dumps(ask("ap-001", "Approve the budget")))
    RL.scan(relay, "Dana", acts=acts, now=1_000_000.0)                  # no act: blocked
    blocked = json.loads(next((relay / "outbox").iterdir()).read_text())["next_step"]
    retry_at, scan_at = blocked.index("python3 -m mimh relay retry ap-001"), blocked.index("relay scan --as Dana")
    assert retry_at < scan_at and "python3 -m mimh -a ACT relay scan" in blocked and "|" not in blocked
    assert f"--relay '{relay}'" in blocked or "--relay RELAY (ACT: the act; RELAY: this relay folder)" in blocked
    assert RL._scan_cmds(Path("/r/x y"), "Dana", None, acts)[0].endswith("--as Dana --relay '/r/x y'")
    RL.retry("ap-001", by="Dana", acts=acts)
    RL.scan(relay, "Dana", acts=acts, act=act, now=1_000_100.0)
    done = [json.loads(p.read_text()) for p in (relay / "outbox").iterdir() if p.name.endswith("-done.json")][0]
    assert "python3 -m mimh -a harbor-lights answer " in done["next_step"] and " yes (or no)" in done["next_step"]
    assert "|" not in done["next_step"]


# ---------------------------------------------------------------- 6, 7, 8: the audit trail


def test_two_processes_appending_at_once_keep_one_chain(tmp_path):
    code = ("import sys; from pathlib import Path; from mimh import suite as S\n"
            "for i in range(120): S.audit('race.add', f'{sys.argv[1]}-{i}', actor=sys.argv[1], acts=Path(sys.argv[2]))")
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    ps = [subprocess.Popen([sys.executable, "-c", code, f"p{k}", str(tmp_path)], env=env) for k in range(3)]
    assert all(p.wait(timeout=120) == 0 for p in ps)
    assert S.verify_audit(tmp_path) == {"ok": True, "lines": 360, "broken_at": None}
    assert json.loads((S.suite_dir(tmp_path) / S.AUDIT_HEAD).read_text())["lines"] == 360


@pytest.mark.parametrize("tail", ['{"action": "x.two", "act', "\n", "not json\n"])
def test_a_damaged_audit_tail_stops_writes_with_a_clear_message_and_reads_still_work(tmp_path, tail):
    S.audit("x.one", "ref-1", actor="t", acts=tmp_path)
    with open(S.suite_dir(tmp_path) / S.AUDIT_FILE, "a") as f:
        f.write(tail)
    with pytest.raises(ValueError, match=r"audit trail damaged at line 2 .*python3 -m mimh relay audit"):
        S.audit("x.three", "ref-3", actor="t", acts=tmp_path)
    rows = S.read_audit(tmp_path)
    assert rows[0]["action"] == "x.one" and rows[1]["action"] == "unreadable" and rows[1]["ref"] == "line 2"
    assert S.verify_audit(tmp_path)["broken_at"] == 2


def test_a_scan_refuses_to_start_on_a_damaged_audit_trail_and_touches_nothing(lab):
    drop(lab, task("t-1", to="Sam"))
    S.audit("x.one", "ref-1", actor="t", acts=lab["acts"])
    with open(S.suite_dir(lab["acts"]) / S.AUDIT_FILE, "a") as f:
        f.write('{"half": ')
    with pytest.raises(ValueError, match="audit trail damaged"):
        scan(lab)
    assert state(lab["acts"]) == {} and outbox(lab) == []


def test_lines_cut_from_the_end_or_a_rewritten_tail_are_caught_by_the_head(tmp_path):
    for i in range(4):
        S.audit("relay.read", f"card-{i}", actor="Dana", acts=tmp_path, detail=f"step {i}")
    p = S.suite_dir(tmp_path) / S.AUDIT_FILE
    lines = p.read_text().splitlines()
    p.write_text("\n".join(lines[:2]) + "\n")
    v = S.verify_audit(tmp_path)
    assert not v["ok"] and v["broken_at"] == 3 and "missing since the last recorded head" in v["reason"]
    with pytest.raises(ValueError, match="missing since the last recorded head"):
        S.audit("x.y", "ref", actor="t", acts=tmp_path)
    entries = [json.loads(x) for x in lines]                            # rewrite history and re-chain it
    entries[1]["actor"] = "Lee"
    prev, out = S.ZERO, []
    for e in entries:
        e.pop("hash")
        e["prev"] = prev
        e["hash"] = prev = S._line_hash(prev, e)
        out.append(json.dumps(e, sort_keys=True))
    p.write_text("\n".join(out) + "\n")
    v = S.verify_audit(tmp_path)
    assert not v["ok"] and "differs from the last recorded head" in v["reason"]


def test_a_missing_head_write_or_an_old_trail_without_a_head_still_verifies(tmp_path):
    S.audit("a.one", "r-1", actor="t", acts=tmp_path)
    head = S.suite_dir(tmp_path) / S.AUDIT_HEAD
    behind = head.read_text()
    S.audit("a.two", "r-2", actor="t", acts=tmp_path)
    head.write_text(behind)                                             # stopped between the line and its head
    assert S.verify_audit(tmp_path)["ok"]
    S.audit("a.three", "r-3", actor="t", acts=tmp_path)
    assert json.loads(head.read_text())["lines"] == 3
    head.unlink()                                                       # a trail from before the head existed
    assert S.verify_audit(tmp_path)["ok"]
    S.audit("a.four", "r-4", actor="t", acts=tmp_path)
    assert json.loads(head.read_text())["lines"] == 4 and S.verify_audit(tmp_path)["ok"]


# ---------------------------------------------------------------- 9: control characters


@pytest.mark.parametrize("bad", ["\x1b]52;c;Y3VybA==\x07", "a\rb", "x\x9by", "abc\u202edcba", "x\u2066y", "x\x00"])
def test_cards_with_control_or_direction_characters_are_refused(bad):
    base = {"v": 1, "id": "c-1", "kind": "task", "status": "queued", "title": "ok", "owner": "Lee"}
    for field in ("title", "owner", "next_step", "from", "to"):
        assert any("control" in p for p in S.validate_card({**base, field: f"Lee{bad}"})), field
    pay = {**base, "kind": "research_handoff", "payload": {"path": f"packs/x{bad}/m.json", "sha256": "0" * 64}}
    assert any(p.startswith("payload: no control") for p in S.validate_card(pay))


def test_relay_output_never_carries_terminal_escapes(lab, monkeypatch, capsys):
    monkeypatch.setenv("MIMH_ACTS", str(lab["acts"]))
    S.save_relay_state({"d1": {"id": "t-1", "kind": "task", "status": "failed", "attempts": 1,
                               "last_error": "boom\x1b]52;c;eA==\x07\rdone", "verdict": "x\u202ey"}}, lab["acts"])
    (lab["relay"] / "inbox" / "t.json").write_text(json.dumps(task("t-2", to="Sam", title="Hi\x1b[8m")))
    main(["relay", "scan", "--as", "Sam", "--relay", str(lab["relay"])])
    main(["relay", "status"])
    main(["relay", "audit"])
    out = capsys.readouterr()
    for ch in ("\x1b", "\r", "\u202e", "\x07"):
        assert ch not in out.out and ch not in out.err


# ---------------------------------------------------------------- 10: state files


def test_json_state_is_flushed_before_it_replaces_the_old_file(tmp_path, monkeypatch):
    calls = []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (calls.append("fsync"), real_fsync(fd))[1])
    monkeypatch.setattr(os, "replace", lambda a, b: (calls.append("replace"), real_replace(a, b))[1])
    S.save_relay_state({"d1": {"id": "rh-001", "status": "done"}}, tmp_path)
    assert calls[:2] == ["fsync", "replace"]
    assert [p.name for p in S.suite_dir(tmp_path).iterdir()] == [S.RELAY_STATE]   # no temporary file left


@pytest.mark.parametrize("body", ["{not json", '{"d1": "x"}', "[]"])
def test_a_damaged_relay_state_says_so_plainly(tmp_path, body):
    p = S.suite_dir(tmp_path) / S.RELAY_STATE
    p.parent.mkdir(parents=True)
    p.write_text(body)
    with pytest.raises(ValueError, match="damaged. Move it aside") as e:
        S.load_relay_state(tmp_path)
    assert type(e.value) is ValueError and p.read_text() == body


# ---------------------------------------------------------------- 12, 13: command line


def test_scan_warns_about_an_unknown_name_and_retry_lines_say_when(lab, monkeypatch, capsys):
    monkeypatch.setenv("MIMH_ACTS", str(lab["acts"]))
    make_pack(lab)
    (lab["relay"] / "packs" / "pl-001" / "manifest.json").rename(lab["tmp"] / "aside.json")
    drop(lab, task("t-ev", to="everyone"))
    main(["relay", "scan", "--as", "Robin", "--relay", str(lab["relay"])])
    err = capsys.readouterr().err
    assert "Robin isn't in suite.json" in err
    S.save_relay_state({}, lab["acts"])
    main(["relay", "scan", "--as", "Sam", "--relay", str(lab["relay"])])
    out = capsys.readouterr().out
    assert "retry    pl-001: on the next scan after 1m (manifest not found yet)" in out
    assert "nothing runs until the next scan" in out


def test_a_warning_next_step_names_the_full_card_path_and_quotes_the_person(lab):
    S.save_config({"people": {**PEOPLE, "Sam O'Neil": {"roles": ["research"]}}}, lab["acts"])
    make_pack(lab, to="Sam O'Neil")
    scan(lab, "Sam O'Neil")
    step = json.loads(next((lab["relay"] / "outbox").iterdir()).read_text())["next_step"]
    card = (lab["relay"] / "inbox" / "pl-001.json").absolute()
    assert step.startswith("Usable. Read the warnings first: python3 -m mimh research verify ")
    assert str(card) in step and step.endswith("--as 'Sam O'\"'\"'Neil'")


# ---------------------------------------------------------------- 14: task cards end as recorded


def test_task_cards_are_recorded_not_done_in_state_and_counted_for_the_control_room(lab):
    drop(lab, task("task-001", to="Sam"))
    rep = scan(lab)
    assert rep["done"] == [("task-001", "recorded for Lee")]
    entry = next(iter(state(lab["acts"]).values()))
    assert entry["status"] == "recorded"
    assert json.loads(next((lab["relay"] / "outbox").iterdir()).read_text())["status"] == "done"
    assert scan(lab, now=1_000_100.0)["already"] == 1
    counts = RL.control_status(lab["acts"])
    assert counts["recorded"] == 1 and counts["done"] == 0 and counts["cards"] == 1
    assert [r["status"] for r in RL.status(lab["acts"])] == ["recorded"]


def test_the_relay_eval_still_passes(tmp_path):
    rows = RL.eval_checks(tmp_path)
    assert rows and all(r["ok"] for r in rows), [r for r in rows if not r["ok"]]
