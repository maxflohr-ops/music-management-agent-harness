"""Fixes from the pre-release review of setup, the demo and the control room. Made-up names and folders only."""
import json
import subprocess

import pytest

import mimh.relay  # noqa: F401  (loaded before any test hides it)
from mimh import control, evals, setup as O, suite as S
from mimh.cli import main

SHA = "c" * 64


@pytest.fixture(autouse=True)
def no_subprocess(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError(f"unexpected program run: {a[:1]}")
    monkeypatch.setattr(subprocess, "run", refuse)


def probe(tmp_path, **kw):
    base = dict(platform="linux", version=(3, 9, 18), env={}, home=tmp_path / "home",
                which=lambda n: None, keychain=lambda s, a: False, can_open=lambda p: "absent",
                find_spec=lambda n: None, executable="/opt/py/bin/python3")
    base.update(kw)
    return O.Probe(**base)


# ---------------------------------------------------------------- setup


def test_a_new_person_defaults_to_coworker_and_the_prompt_says_what_manager_means(tmp_path, monkeypatch):
    acts = tmp_path / "acts"
    asked = []

    def ask(prompt=""):
        asked.append(prompt)
        if "name (Enter" in prompt:
            return "Lee" if sum("name (Enter" in p for p in asked) == 1 else ""
        return ""
    answers = O.interview(ask=ask, acts=acts, platform="linux")
    assert answers["people"] == {"Lee": {"roles": ["coworker"]}}
    roles_prompt = next(p for p in asked if "roles for Lee" in p)
    assert "(coworker)" in roles_prompt and "manager sees every note, including manager-only ones" in roles_prompt


def test_answers_without_a_status_keep_the_saved_status(tmp_path):
    acts = tmp_path / "acts"
    relay = tmp_path / "relay"
    relay.mkdir()
    O.apply(O.plan({"components": {"agent_relay": {"path": str(relay), "status": "set up"}}}, acts), acts)
    p = O.plan({"components": {"agent_relay": {"path": str(relay)}}, "people": {"Dana": ["manager"]}}, acts)
    assert p["changes"] == ["add Dana: manager"]
    O.apply(p, acts)
    assert S.load_config(acts)["components"]["agent_relay"]["status"] == "set up"
    # A component setup hasn't seen before still gets its default.
    O.apply(O.plan({"components": {"research_brain": {"path": str(relay)}}}, acts), acts)
    assert S.load_config(acts)["components"]["research_brain"]["status"] == "in progress"
    with pytest.raises(ValueError, match="give its folder"):
        O.plan({"components": {"groundwork": {"status": "set up"}}}, acts)
    # A status alone, for a component whose folder is already saved, is fine.
    O.apply(O.plan({"components": {"agent_relay": {"status": "paused"}}}, acts), acts)
    assert S.load_config(acts)["components"]["agent_relay"] == {"path": str(relay), "status": "paused"}


def test_names_under_people_are_not_read_as_credential_fields():
    out = O.check_answers({"people": {"Mickey": ["research"], "Keyon": ["coworker"]}})
    assert set(out["people"]) == {"Mickey", "Keyon"}
    with pytest.raises(ValueError, match="looks like a credential"):
        O.check_answers({"people": {"Mickey": {"roles": ["research"], "token": "x"}}})
    with pytest.raises(ValueError, match="looks like a credential"):
        O.check_answers({"components": {"agent_relay": {"path": "/r", "secret": "x"}}})


@pytest.mark.parametrize("value", ["dana@example.com " + "sk-" + "ant-api03-FAKEFAKE", "see " + "gh" + "p_FAKEFAKEFAKE",
                                   "note: -----BEGIN PRIVATE KEY-----"])
def test_a_key_anywhere_in_a_value_is_refused(tmp_path, value):
    with pytest.raises(ValueError, match="key or token"):
        O.plan({"profile": {"slug": "riv", "name": "Riv", "decider": "Dana", "email": value}}, tmp_path / "acts")
    assert not (tmp_path / "acts").exists()


def test_a_word_that_only_contains_a_key_prefix_is_fine(tmp_path):
    p = O.plan({"components": {"agent_relay": {"path": "/Users/dana/task-tests/desk-live"}}}, tmp_path / "acts")
    assert p["config"]["components"]["agent_relay"]["path"] == "/Users/dana/task-tests/desk-live"


def test_setup_json_prints_only_json(tmp_path, monkeypatch, capsys):
    acts = tmp_path / "acts"
    monkeypatch.setenv("MIMH_ACTS", str(acts))
    f = tmp_path / "answers.json"
    f.write_text(json.dumps({"people": {"Sam": ["research"]}}))
    assert main(["setup", "--answers", str(f), "--json"]) == 0
    io = capsys.readouterr()
    res = json.loads(io.out)
    assert res["written"] is True and any("saved" in d for d in res["done"]) and res["next"].endswith("doctor")
    assert "Next:" not in io.out
    assert main(["setup", "--answers", str(f), "--json"]) == 0     # nothing new to write: still one JSON object
    res = json.loads(capsys.readouterr().out)
    assert res["written"] is False and res["done"] == []
    assert main(["setup", "--plan", "--answers", str(f), "--json"]) == 0
    assert "done" not in json.loads(capsys.readouterr().out)


def test_a_bad_answers_file_is_named(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MIMH_ACTS", str(tmp_path / "acts"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "answers.json").write_text("{people: Dana}")
    assert main(["setup", "--answers", "answers.json"]) == 2
    assert "answers.json: not valid JSON (line 1, column 2)" in capsys.readouterr().err
    assert main(["setup", "--answers", "missing.json"]) == 2
    assert "missing.json: can't be read" in capsys.readouterr().err
    assert not (tmp_path / "acts").exists()


def test_installs_start_with_a_venv_and_end_with_doctor_from_it(tmp_path):
    p = O.plan({"modules": ["editor", "agents"]}, tmp_path / "acts", platform="linux")
    steps = [m["step"] for m in p["manual"]]
    assert steps[0] == "python3 -m venv .venv"
    assert steps.count("python3 -m venv .venv") == 1                     # shared by both modules
    assert steps.count(".venv/bin/python3 -m pip install --upgrade pip") == 1
    agents = steps.index('.venv/bin/python3 -m pip install -e ".[agents]"')
    assert steps.index("python3 -m venv .venv") < agents
    check = [i for i, s in enumerate(steps) if s.startswith("then run: .venv/bin/python3 -m mimh doctor")]
    last_install = max(i for i, m in enumerate(p["manual"]) if m["kind"] == "install")
    assert check == [last_install + 1] and agents < last_install                 # once, after every install
    assert "Python that runs it" in O.render_plan(p)
    res = O.doctor(probe(tmp_path), tmp_path / "acts")
    fix = next(c for c in res["checks"] if c["id"] == "agents.anthropic")["fix"]
    assert fix.startswith("python3 -m venv .venv") and fix.endswith(".venv/bin/python3 -m mimh doctor")
    text = O.render_doctor(res)
    assert "Doctor checked the Python that runs it (/opt/py/bin/python3)" in text


def test_the_shopify_note_stays_on_shopify(tmp_path):
    res = O.doctor(probe(tmp_path), tmp_path / "acts")
    fixes = {c["label"]: c["fix"] for c in res["checks"] if c["module"] == "sources"}
    assert "MIMH_SHOPIFY_TOKEN_PROFILE" in fixes["Shopify"]
    for other in ("Chartex", "Soundcharts", "YouTube"):
        assert "Shopify" not in fixes[other], other


def test_the_plan_uses_the_profile_id_it_was_given(tmp_path):
    p = O.plan({"modules": ["fans", "money"], "profile": {"slug": "riverside", "name": "Riverside",
                                                          "decider": "Dana"}}, tmp_path / "acts", platform="linux")
    steps = " ".join(m["step"] for m in p["manual"])
    assert "-a riverside fans import" in steps and "-a riverside money profile" in steps
    assert "-a PROFILE" not in steps
    assert "-a PROFILE" in " ".join(m["step"] for m in O.plan({"modules": ["fans"]}, tmp_path / "a2")["manual"])


def test_the_plan_counts_its_audit_lines(tmp_path):
    p = O.plan({"people": {"Dana": ["manager"]}, "profile": {"slug": "riv", "name": "Riv", "decider": "Dana"}},
               tmp_path / "acts")
    assert '2 lines in the audit trail (_suite/audit.jsonl), signed "setup"' in O.render_plan(p)


def test_the_demo_people_match_the_walkthrough(tmp_path, monkeypatch):
    monkeypatch.delenv("MIMH_ACTS", raising=False)
    res = O.demo(tmp_path / "demo", suite_src=tmp_path / "none")
    assert S.load_config(tmp_path / "demo" / "roster")["people"] == {
        "Dana": {"roles": ["manager"]}, "Sam": {"roles": ["research"]}, "Lee": {"roles": ["coworker"]}}
    assert res["people"]["Dana"] == {"roles": ["manager"]}


# ---------------------------------------------------------------- the control room


def relay_setup(acts, tmp_path):
    relay = tmp_path / "relay"
    for sub in ("inbox", "outbox"):
        (relay / sub).mkdir(parents=True)
    cfg = S.load_config(acts)
    cfg["components"]["agent_relay"] = {"path": str(relay), "status": "in progress"}
    cfg["people"] = {"Dana": {"roles": ["manager"]}, "Sam": {"roles": ["research"]}, "Lee": {"roles": ["coworker"]}}
    S.save_config(cfg, acts)
    return relay


def card(cid, kind="task", **kw):
    c = {"v": 1, "id": cid, "kind": kind, "status": "queued", "title": f"Card {cid}", "owner": "Dana"}
    c.update(kw)
    return c


@pytest.mark.parametrize("saved_status", ["done", "recorded"])
def test_a_task_card_is_one_handoff_row_and_a_task(act, acts, tmp_path, saved_status):
    relay = relay_setup(acts, tmp_path)
    t = card("t-100", title="Book the Chicago room", to="Lee", next_step="Lee calls the venue", date="2026-12-20")
    (relay / "inbox" / "t-100.json").write_text(json.dumps(t))
    S.save_relay_state({S.card_digest(t): {
        "id": "t-100", "kind": "task", "status": saved_status, "attempts": 1, "file": "t-100.json",
        "result": "res-t-100-x-done.json", "updated": "2026-12-17T09:00:00-0800",
        "handoff": {"title": "Book the Chicago room", "owner": "Dana", "to": "Lee", "date": "2026-12-20",
                    "next_step": "Lee calls the venue"}}}, acts)
    view = control.build_view(acts)
    row = next(c for c in view["handoffs"]["cards"] if c["id"] == "t-100")
    assert (row["kind"], row["status"], row["title"], row["owner"], row["to"], row["next_step"], row["date"],
            row["attempts"]) == ("task", "recorded", "Book the Chicago room", "Dana", "Lee", "Lee calls the venue",
                                 "2026-12-20", 1)
    assert view["handoffs"]["by_status"]["recorded"] == 1
    task = next(x for x in view["tasks"]["items"] if x["area"] == "Relay task")
    assert task["act"] == "relay" and task["due"] == "2026-12-20" and "Book the Chicago room · Dana → Lee" in task["title"]
    text = control.render_text(view)
    assert "recorded" in text and "next: Lee calls the venue" in text
    html = control.render_html(view)
    assert "Lee calls the venue" in html and "Relay task" in html


def test_card_rows_carry_the_card_and_never_its_payload(act, acts, tmp_path):
    relay = relay_setup(acts, tmp_path)
    rh = card("rh-001", "research_handoff", owner="Dana", to="Sam", date="2026-12-17",
              payload={"path": "packs/rh-001/manifest.json", "sha256": SHA})
    (relay / "inbox" / "rh-001.json").write_text(json.dumps(rh))
    res = card("res-rh-001-x-done", "result", status="done", owner="Sam", next_step="Usable. Hashes checked")
    (relay / "outbox" / "res-rh-001-x-done.json").write_text(json.dumps(res))
    late = card("rh-002", "research_handoff", payload={"path": "packs/rh-002/manifest.json", "sha256": SHA})
    S.save_relay_state({
        S.card_digest(rh): {"id": "rh-001", "kind": "research_handoff", "status": "done", "attempts": 1,
                            "result": "res-rh-001-x-done.json", "updated": "2026-12-17T10:00:00-0800"},
        S.card_digest(late): {"id": "rh-002", "kind": "research_handoff", "status": "queued", "attempts": 1,
                              "next_try": 1_800_000_300.0, "last_error": "FileNotFoundError: manifest",
                              "updated": "2026-12-17T09:00:00-0800"},
        "x" * 64: {"id": "rh-003", "kind": "research_handoff", "status": "done", "result": "../../etc/passwd",
                   "updated": "2026-12-16T09:00:00-0800"}}, acts)
    view = control.build_view(acts, now=1_800_000_000.0)
    rows = {c["id"]: c for c in view["handoffs"]["cards"]}
    assert rows["rh-001"]["to"] == "Sam" and rows["rh-001"]["next_step"] == "Usable. Hashes checked"
    late_row = rows["rh-002"]
    assert "." not in late_row["next_try"] and late_row["next_try"].count(":") == 1     # a local time, not an epoch
    assert "first relay scan someone runs after" in late_row["next_step"]
    assert rows["rh-003"]["next_step"] == ""                                            # an odd result name isn't read
    blob = json.dumps(view) + control.render_text(view) + control.render_html(view)
    assert SHA not in blob and "packs/rh-001" not in blob and "1800000300" not in blob


def test_a_bad_card_is_one_blocker_and_a_blocked_approval_request_is_not_an_approval(act, acts, tmp_path):
    relay = relay_setup(acts, tmp_path)
    raw = json.dumps(card("x")).encode()
    (relay / "inbox" / "bad.json").write_bytes(raw)
    ask = card("ap-1", "approval_request", title="Approve the vinyl run", to="Dana")
    open_ask = card("ap-2", "approval_request", title="Approve the tee run", to="Dana")
    new_ask = card("ap-3", "approval_request", title="Approve the poster", to="Dana")
    for c in (ask, open_ask, new_ask):
        (relay / "inbox" / f"{c['id']}.json").write_text(json.dumps(c))
    S.save_relay_state({
        "raw-" + S.digest(raw): {"id": "unreadable-12345678", "kind": "invalid", "status": "failed", "attempts": 1,
                                 "file": "bad.json", "card_sha256": S.digest(raw), "last_error": "id: 3-64 letters",
                                 "updated": "2026-12-17T09:00:00-0800"},
        S.card_digest(ask): {"id": "ap-1", "kind": "approval_request", "status": "blocked", "attempts": 1,
                             "last_error": "approval request without an act", "updated": "2026-12-17T09:01:00-0800"},
        S.card_digest(open_ask): {"id": "ap-2", "kind": "approval_request", "status": "queued", "attempts": 1,
                                  "updated": "2026-12-17T09:02:00-0800"}}, acts)
    view = control.build_view(acts)
    relay_blockers = [b for b in view["blockers"] if b["where"] == "relay"]
    assert len([b for b in relay_blockers if "bad.json" in b["what"] + b["detail"]]) == 1
    assert any(b["what"] == "Card ap-1 blocked" for b in relay_blockers)
    asks = {x["id"]: x for x in view["approvals"]["items"] if x["act"] == "relay"}
    assert set(asks) == {"ap-2", "ap-3"} and asks["ap-3"]["age"] == "new"
    assert "relay scan --as Dana" in asks["ap-3"]["answer"]


def test_approvals_say_how_to_answer(act, acts):
    from mimh.store import LocalStore
    LocalStore(act.home, act).draft_email(run_id="t", persona="marketing", to="creator@example.com",
                                          subject="The single", body="Open to a chat?", source="bio link")
    view = control.build_view(acts)
    item = view["approvals"]["items"][0]
    assert item["answer"] == f"python3 -m mimh -a harbor-lights answer {item['id']} yes"
    text = control.render_text(view)
    assert "How to answer: python3 -m mimh -a ACT answer CODE yes" in text and item["answer"] + "   (or no)" in text
    assert item["answer"] in control.render_html(view)


def test_long_lists_say_how_many_more(act, acts, tmp_path):
    relay_setup(acts, tmp_path)
    state = {}
    for i in range(30):
        c = card(f"t-{i:03d}", title=f"Task {i}", date="2026-12-20")
        state[S.card_digest(c)] = {"id": c["id"], "kind": "task", "status": "done", "attempts": 1,
                                   "updated": f"2026-12-17T09:{i:02d}:00-0800",
                                   "handoff": {"title": c["title"], "owner": "Dana", "date": "2026-12-20"}}
    S.save_relay_state(state, acts)
    view = control.build_view(acts)
    t, h = view["tasks"], view["handoffs"]
    assert t["relay"] == 30 and t["more"] == t["total"] - len(t["items"]) > 0
    assert len(h["cards"]) == control.LIST and h["more"] == 5
    text = control.render_text(view)
    assert f"+{t['more']} more" in text and "+5 more cards" in text
    assert f"+{t['more']} more" in control.render_html(view)


def test_the_relay_reader_is_not_called_an_adapter(act, acts, tmp_path):
    relay_setup(acts, tmp_path)
    view = control.build_view(acts)
    text, html = control.render_text(view), control.render_html(view)
    assert "relay folder reader (no Agent Relay adapter yet)" in text
    assert "Relay folder reader (no Agent Relay adapter yet)" in html
    blocks = {b["block"]: b for b in control.building_blocks()}
    status = blocks["Orchestration and handoffs"]["status"]
    assert "no Agent Relay adapter yet" in status and "adapter installed" not in status
    assert "adapter installed" not in text + html and "<div>Relay adapter</div>" not in html


def test_a_scanned_task_card_reaches_the_control_room(act, acts, tmp_path):
    """Through the real scan, run by the person the card is addressed to."""
    from mimh import relay as RL
    relay = relay_setup(acts, tmp_path)
    t = card("t-200", title="Hold the Portland date", to="Lee", next_step="Lee emails the promoter")
    (relay / "inbox" / "t-200.json").write_text(json.dumps(t))
    RL.scan(relay, "Lee", acts=acts, now=1_800_000_000.0)
    view = control.build_view(acts)
    row = next(c for c in view["handoffs"]["cards"] if c["id"] == "t-200")
    assert row["status"] == "recorded" and row["title"] == "Hold the Portland date" and row["to"] == "Lee"
    assert row["next_step"] == "Lee emails the promoter"
    assert any("Hold the Portland date" in x["title"] for x in view["tasks"]["items"])


def test_control_text_has_no_terminal_escapes(act, acts, tmp_path):
    relay = relay_setup(acts, tmp_path)
    (relay / "inbox" / "\x1b[31mred.json").write_text("{nope")
    text = control.render_text(control.build_view(acts))
    assert "\x1b" not in text and "?[31mred.json" in text


def test_short_errors_have_no_paths():
    assert evals.short_error(ZeroDivisionError("division by zero")) == "ZeroDivisionError: division by zero"
    assert "/home" not in evals.short_error(ValueError("can't read /home/dana/notes.md now"))
    assert evals.short_error(ValueError("a/b split")) == "ValueError: a/b split"
