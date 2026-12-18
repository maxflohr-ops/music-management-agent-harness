"""Coworker onboarding: doctor, guided setup and the demo. No network, nothing installed.

Platform checks use a fake Probe, so the macOS rows are tested on Linux too."""
import json
import subprocess
from pathlib import Path

import pytest

from mimh import setup as O
from mimh import suite as S
from mimh.act import new_act
from mimh.cli import main

SECRET = "sk-ant-not-a-real-key-0000"
REAL_PROBE = O.Probe


def probe(tmp_path, platform="linux", env=None, keychain=(), messages="ok", tools=("git", "osascript", "security"),
          packages=("playwright",), version=(3, 9, 18)):
    asked = []

    def kc(service, account):
        asked.append((service, account))
        return (service, account) in keychain

    p = REAL_PROBE(platform=platform, version=version, env=dict(env or {}), home=tmp_path / "home",
                which=lambda n: f"/usr/bin/{n}" if n in tools else None, keychain=kc,
                can_open=lambda path: messages, find_spec=lambda n: object() if n in packages else None)
    p.asked = asked
    return p


def by_id(res, cid):
    return next(c for c in res["checks"] if c["id"] == cid)


@pytest.fixture(autouse=True)
def no_subprocess(monkeypatch):
    """Doctor and setup never run a program in these tests: the probe stands in for the computer."""
    def refuse(*a, **k):
        raise AssertionError(f"unexpected program run: {a[:1]}")
    monkeypatch.setattr(subprocess, "run", refuse)


# ---------------------------------------------------------------- doctor


def test_core_is_ready_and_doctor_changes_nothing(tmp_path):
    acts = tmp_path / "acts"
    res = O.doctor(probe(tmp_path), acts)
    assert res["core_ok"]
    for cid in ("core.python", "core.package", "core.tz", "core.data_root", "core.git", "core.demo"):
        assert by_id(res, cid)["status"] == "ok", cid
    assert not acts.exists()                     # read only: not even the data root is made


def test_old_python_and_no_git(tmp_path):
    res = O.doctor(probe(tmp_path, version=(3, 8, 10), tools=()), tmp_path / "acts")
    assert not res["core_ok"]
    py = by_id(res, "core.python")
    assert py["status"] == "missing" and "python.org" in py["fix"] and py["needs"].startswith("consent")
    assert by_id(res, "core.git")["status"] == "warn"


def test_macos_rows_are_skipped_elsewhere_and_checked_on_a_mac(tmp_path):
    linux = O.doctor(probe(tmp_path), tmp_path / "acts")
    assert by_id(linux, "imessage.platform")["status"] == "skipped"
    mac = O.doctor(probe(tmp_path, platform="darwin"), tmp_path / "acts")
    assert by_id(mac, "imessage.messages")["status"] == "ok"
    assert by_id(mac, "imessage.osascript")["status"] == "ok"
    denied = O.doctor(probe(tmp_path, platform="darwin", messages="denied", tools=("git",)), tmp_path / "acts")
    row = by_id(denied, "imessage.messages")
    assert row["status"] == "missing" and "Full Disk Access" in row["fix"] and row["needs"].startswith("access")
    assert by_id(denied, "imessage.osascript")["status"] == "missing"
    assert by_id(denied, "imessage.security")["status"] == "warn"
    absent = O.doctor(probe(tmp_path, platform="darwin", messages="absent"), tmp_path / "acts")
    assert "Sign in to Messages" in by_id(absent, "imessage.messages")["fix"]


def test_credentials_are_checked_by_name_and_never_shown(tmp_path):
    env = {"ANTHROPIC_API_KEY": SECRET, "SENDBLUE_API_KEY_ID": "id-value-123", "SENDBLUE_API_SECRET_KEY": SECRET}
    res = O.doctor(probe(tmp_path, env=env, packages=("playwright", "anthropic")), tmp_path / "acts")
    assert by_id(res, "agents.model_key")["status"] == "ok"
    assert by_id(res, "sendblue.sendblue_keys")["status"] == "ok"
    assert by_id(res, "android_line.phone_login")["status"] == "missing"
    assert by_id(res, "agents.model_routes_key_text_jobs_optional")["status"] == "warn"   # optional: never missing
    shown = json.dumps(res) + O.render_doctor(res)
    assert SECRET not in shown and "id-value-123" not in shown
    assert "value not read" in by_id(res, "agents.model_key")["detail"]


def test_keychain_items_count_on_a_mac_only(tmp_path):
    items = {("mimh-android", "url"), ("mimh-android", "username"), ("mimh-android", "password"),
             ("mimh-sendblue", "api-key-id")}
    mac = probe(tmp_path, platform="darwin", keychain=items)
    res = O.doctor(mac, tmp_path / "acts")
    assert by_id(res, "android_line.phone_login")["status"] == "ok"
    assert "Keychain item mimh-android" in by_id(res, "android_line.phone_login")["detail"]
    assert by_id(res, "sendblue.sendblue_keys")["status"] == "missing"     # half a login is no login
    linux = probe(tmp_path, keychain=items)
    O.doctor(linux, tmp_path / "acts")
    assert linux.asked == []                                               # no Keychain off a Mac


def test_the_email_password_is_looked_up_for_the_mail_user_in_settings(tmp_path):
    acts = tmp_path / "acts"
    a = new_act("riverside", "Riverside", "Dana", base=acts)
    a.sources["email"] = {"user": "dana@riverside.example"}
    (a.root / "act.json").write_text(a.to_json())
    mac = probe(tmp_path, platform="darwin", keychain={("mimh-smtp", "dana@riverside.example")})
    res = O.doctor(mac, acts)
    assert by_id(res, "email_send.email_password")["status"] == "ok"
    assert ("mimh-smtp", "dana@riverside.example") in mac.asked


def test_chromium_is_found_where_playwright_keeps_it(tmp_path):
    res = O.doctor(probe(tmp_path), tmp_path / "acts")
    assert by_id(res, "editor.chromium")["status"] == "missing"
    assert "playwright install chromium" in by_id(res, "editor.chromium")["fix"]
    (tmp_path / "home" / ".cache" / "ms-playwright" / "chromium-1234").mkdir(parents=True)
    assert by_id(O.doctor(probe(tmp_path), tmp_path / "acts"), "editor.chromium")["status"] == "ok"
    (tmp_path / "home" / "Library" / "Caches" / "ms-playwright" / "chromium_headless_shell-9").mkdir(parents=True)
    assert by_id(O.doctor(probe(tmp_path, platform="darwin"), tmp_path / "acts"), "editor.chromium")["status"] == "ok"
    custom = tmp_path / "pw"
    (custom / "chromium-1").mkdir(parents=True)
    res = O.doctor(probe(tmp_path, env={"PLAYWRIGHT_BROWSERS_PATH": str(custom)}), tmp_path / "acts")
    assert by_id(res, "editor.chromium")["status"] == "ok"
    nopkg = O.doctor(probe(tmp_path, packages=()), tmp_path / "acts")
    assert '".[browser]"' in by_id(nopkg, "editor.playwright")["fix"]


def test_chosen_modules_narrow_the_checks_and_all_widens_them(tmp_path):
    acts = tmp_path / "acts"
    S.save_config({"modules": ["tour"]}, acts)
    res = O.doctor(probe(tmp_path), acts)
    assert by_id(res, "sendblue.chosen")["status"] == "skipped"
    assert by_id(res, "tour.bandsintown_app_id_optional_for_tour_fetch")["status"] == "warn"
    wide = O.doctor(probe(tmp_path), acts, every=True)
    assert by_id(wide, "sendblue.sendblue_keys")["status"] == "missing"


def test_module_commands_are_found_when_present(tmp_path):
    res = O.doctor(probe(tmp_path), tmp_path / "acts", commands={"relay", "doctor"})
    assert by_id(res, "relay.command")["status"] == "ok"
    assert by_id(res, "control_room.command")["status"] == "warn"


def test_suite_folders_and_the_audit_chain(tmp_path):
    acts = tmp_path / "acts"
    relay, brain, empty = tmp_path / "relay", tmp_path / "brain", tmp_path / "empty"
    (relay / "inbox").mkdir(parents=True)
    (brain / "deep" / "deeper").mkdir(parents=True)
    (brain / "deep" / "deeper" / "note.md").write_text("private words")
    empty.mkdir()
    S.save_config({"components": {
        "agent_relay": {"path": str(relay), "status": "in progress"},
        "research_brain": {"path": str(brain), "status": "in progress"},
        "groundwork": {"path": str(empty), "status": "in progress"},
        "florra_scroll": {"path": str(tmp_path / "nowhere"), "status": "set up"},
        "phone_lab": {"status": "paused"}}}, acts)
    res = O.doctor(probe(tmp_path), acts)
    assert by_id(res, "suite.agent_relay")["status"] == "warn" and "outbox/" in by_id(res, "suite.agent_relay")["detail"]
    assert by_id(res, "suite.research_brain")["status"] == "ok"
    assert "1 Markdown note " in by_id(res, "suite.research_brain")["detail"]
    assert "private words" not in json.dumps(res)
    assert by_id(res, "suite.groundwork")["status"] == "ok"
    assert by_id(res, "suite.florra_scroll")["status"] == "missing"          # "set up" but the folder is gone
    assert by_id(res, "suite.phone_lab")["status"] == "skipped"
    assert res["core_ok"]                                                    # suite trouble never fails core
    S.audit("setup.save", "suite.json", actor="setup", acts=acts)
    S.audit("setup.save", "suite.json", actor="setup", acts=acts)
    assert by_id(O.doctor(probe(tmp_path), acts), "suite.audit")["status"] == "ok"
    log = S.suite_dir(acts) / S.AUDIT_FILE
    lines = log.read_text().splitlines()
    log.write_text(lines[1] + "\n")
    row = by_id(O.doctor(probe(tmp_path), acts), "suite.audit")
    assert row["status"] == "missing" and "broken at line 1" in row["detail"]


def test_a_damaged_suite_json_is_reported_and_left_alone(tmp_path):
    acts = tmp_path / "acts"
    p = S.suite_dir(acts) / S.CONFIG_FILE
    p.parent.mkdir(parents=True)
    p.write_text("{not json")
    res = O.doctor(probe(tmp_path), acts)
    assert by_id(res, "suite.config")["status"] == "missing"
    assert p.read_text() == "{not json"
    with pytest.raises(ValueError):
        O.plan({"modules": ["tour"]}, acts)


def test_doctor_command_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MIMH_ACTS", str(tmp_path / "acts"))
    monkeypatch.setattr(O, "Probe", lambda: probe(tmp_path))
    assert main(["doctor", "--json"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["core_ok"] and res["changed"].startswith("nothing")
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "Core is ready" in out and "No modules chosen yet" in out
    monkeypatch.setattr(O, "Probe", lambda: probe(tmp_path, version=(3, 8, 0)))
    assert main(["doctor"]) == 1


# ---------------------------------------------------------------- setup

ANSWERS = {"modules": ["fans", "relay", "research_handoff", "sendblue"],
           "components": {"agent_relay": {"path": "~/Relay", "status": "in progress"},
                          "research_brain": {"path": "/Volumes/Vault/Brain", "status": "in progress"},
                          "phone_lab": {"status": "paused"}},
           "people": {"Dana": ["manager"], "Sam": {"roles": ["research"]}},
           "profile": {"slug": "riverside", "name": "Riverside", "decider": "Dana", "type": "group"}}


def test_the_plan_lists_everything_and_changes_nothing(tmp_path):
    acts = tmp_path / "acts"
    p = O.plan(ANSWERS, acts, platform="linux")
    assert not acts.exists()
    text = O.render_plan(p)
    for line in ("turn on sendblue", "Agent Relay: path ~/Relay, status in progress", "add Dana: manager",
                 "profile riverside: create Riverside (group)", "audit trail"):
        assert line in text, line
    assert "Messages pass through Sendblue's servers" in text                # the consent, in plain words
    assert "sendblue · credential: python3 -m mimh sendblue login" in text   # the manual step, never run
    assert "Give setup the Agent Relay folder" not in text                   # already given
    assert "is not a folder on this computer yet" in text
    assert "installs nothing" in text


def test_setup_writes_once_audits_and_is_idempotent(tmp_path):
    acts = tmp_path / "acts"
    done = O.apply(O.plan(ANSWERS, acts), acts)
    assert any("profile riverside" in d for d in done)
    cfg = S.load_config(acts)
    assert cfg["modules"] == ["fans", "relay", "research_handoff", "sendblue"]
    assert cfg["components"]["agent_relay"] == {"path": "~/Relay", "status": "in progress"}
    assert cfg["people"]["Sam"] == {"roles": ["research"]}
    assert S.may_read("Sam", ["research"], acts)
    assert (acts / "riverside" / "act.json").exists()
    assert (acts.stat().st_mode & 0o777) == 0o700
    trail = S.read_audit(acts)
    assert [e["action"] for e in trail] == ["setup.save", "setup.profile"]
    assert all("Riverside" not in e["detail"] and "Relay" not in e["detail"] for e in trail)
    saved = (S.suite_dir(acts) / S.CONFIG_FILE).read_bytes()
    again = O.plan(ANSWERS, acts)
    assert not again["write_config"] and again["profile_action"] == "exists"
    assert O.apply(again, acts) == []
    assert (S.suite_dir(acts) / S.CONFIG_FILE).read_bytes() == saved
    assert len(S.read_audit(acts)) == 2
    assert S.verify_audit(acts)["ok"]


def test_setup_keeps_what_it_was_not_asked_about(tmp_path):
    acts = tmp_path / "acts"
    S.save_config({"components": {"agent_relay": {"path": "/r", "status": "planned", "adapter": "v0"}},
                   "people": {"Lee": {"roles": ["finance"]}}, "relay": {"every": 60}}, acts)
    O.apply(O.plan({"components": {"agent_relay": {"path": "/r2", "status": "in progress"}},
                    "people": {"Dana": ["manager"]}}, acts), acts)
    cfg = S.load_config(acts)
    assert cfg["components"]["agent_relay"] == {"path": "/r2", "status": "in progress", "adapter": "v0"}
    assert cfg["people"]["Lee"] == {"roles": ["finance"]} and cfg["relay"] == {"every": 60}


@pytest.mark.parametrize("answers, problem", [
    ({"components": {"agent_relay": {"path": "/r", "api_key": "x"}}}, "looks like a credential"),
    ({"people": {"Dana": {"roles": ["manager"], "password": "x"}}}, "looks like a credential"),
    ({"components": {"agent_relay": {"path": SECRET}}}, "looks like a key or token"),
    ({"components": {"agent_relay": {"path": "Relay"}}}, "full path"),
    ({"components": {"agent_relay": {"status": "set up"}}}, "give its folder"),
    ({"components": {"agent_relay": {"status": "live"}}}, "status: one of"),
    ({"components": {"mystery": {}}}, "unknown 'mystery'"),
    ({"modules": ["qwen"]}, "unknown qwen"),
    ({"people": {"everyone": ["manager"]}}, "not 'everyone'"),
    ({"profile": {"slug": "Bad Slug", "name": "x", "decider": "y"}}, "profile.slug"),
    ({"surprise": 1}, "unknown fields"),
])
def test_setup_refuses_bad_answers(tmp_path, answers, problem):
    with pytest.raises(ValueError, match=problem):
        O.plan(answers, tmp_path / "acts")
    assert not (tmp_path / "acts").exists()


def test_macos_only_modules_become_a_note_elsewhere(tmp_path):
    p = O.plan({"modules": ["imessage"]}, tmp_path / "acts", platform="linux")
    assert p["manual"] == [{"module": "imessage", "kind": "note", "step": "Mac chat (your number) runs on macOS only"}]
    mac = O.plan({"modules": ["imessage"]}, tmp_path / "acts", platform="darwin")
    assert any("Full Disk Access" in m["step"] for m in mac["manual"])


def test_setup_command_line_plan_then_write(tmp_path, monkeypatch, capsys):
    acts = tmp_path / "acts"
    monkeypatch.setenv("MIMH_ACTS", str(acts))
    f = tmp_path / "answers.json"
    f.write_text(json.dumps(ANSWERS))
    assert main(["setup", "--plan", "--answers", str(f)]) == 0
    assert not acts.exists()
    assert "this is the plan" in capsys.readouterr().out
    assert main(["setup", "--plan", "--json", "--answers", str(f)]) == 0
    assert json.loads(capsys.readouterr().out)["write_config"] is True
    assert main(["setup", "--answers", str(f)]) == 0
    assert (acts / "_suite" / "suite.json").exists() and (acts / "riverside").is_dir()
    f.write_text(json.dumps({"components": {"agent_relay": {"path": "~/R", "token": "x"}}}))
    assert main(["setup", "--answers", str(f)]) == 2
    assert "credential" in capsys.readouterr().err


def test_interactive_setup_asks_then_writes_only_after_yes(tmp_path, monkeypatch, capsys):
    acts = tmp_path / "acts"
    monkeypatch.setenv("MIMH_ACTS", str(acts))
    replies = {"Fans desk": "y", "Agent Relay (front": "~/Relay", "Agent Relay status": "in progress",
               "name (Enter": ["Dana", ""], "roles for Dana": "manager, research", "First profile": ""}
    asked = []

    def fake_input(prompt=""):
        asked.append(prompt)
        if prompt.strip().startswith("Write these changes?"):
            return "y"
        for k, v in replies.items():
            if k in prompt:
                return v.pop(0) if isinstance(v, list) else v
        return ""
    monkeypatch.setattr("builtins.input", fake_input)
    assert main(["setup"]) == 0
    cfg = S.load_config(acts)
    assert cfg["modules"] == ["fans"]
    assert cfg["components"] == {"agent_relay": {"path": "~/Relay", "status": "in progress"}}
    assert cfg["people"] == {"Dana": {"roles": ["manager", "research"]}}
    assert any("never guessed" in p or "Research Brain" in p for p in asked)

    def say_no(prompt=""):
        return "n" if prompt.strip().startswith("Write") else ("y" if "Tour desk" in prompt else "")
    monkeypatch.setattr("builtins.input", say_no)
    assert main(["setup"]) == 1
    assert S.load_config(acts)["modules"] == ["fans"]
    assert "Nothing was changed" in capsys.readouterr().out

    def stop(prompt=""):
        raise EOFError
    monkeypatch.setattr("builtins.input", stop)
    assert main(["setup"]) == 1
    assert S.load_config(acts)["modules"] == ["fans"]


# ---------------------------------------------------------------- demo


def fixture_suite(tmp_path):
    src = tmp_path / "fixture"
    (src / "relay" / "inbox").mkdir(parents=True)
    (src / "relay" / "outbox").mkdir()
    (src / "brain" / "phone-lab").mkdir(parents=True)
    (src / "brain" / "phone-lab" / "Fictional note.md").write_text("---\naccess: [everyone]\n---\nMade up.\n")
    outside = tmp_path / "outside.md"
    outside.write_text("not part of the fixture")
    (src / "brain" / "linked.md").symlink_to(outside)
    return src


def test_demo_builds_the_roster_and_a_suite_of_copies(tmp_path, monkeypatch):
    real = tmp_path / "real-roster"
    monkeypatch.setenv("MIMH_ACTS", str(real))
    out = tmp_path / "demo"
    res = O.demo(out, suite_src=fixture_suite(tmp_path))
    assert Path(res["roster"]).is_file() and Path(res["vault"]).is_dir()
    assert res["acts"] == ["harbor-lights", "june-park", "atlas-choir"]
    assert res["skipped"] == ["brain/linked.md"]
    assert not (out / "suite" / "brain" / "linked.md").exists()
    roster = out / "roster"
    cfg = S.load_config(roster)
    for key, sub in (("agent_relay", "relay"), ("research_brain", "brain")):
        assert Path(cfg["components"][key]["path"]) == out / "suite" / sub
    assert cfg["components"]["phone_lab"] == {"status": "paused"}
    assert S.verify_audit(roster)["ok"] and (out / ".fictional-demo").exists()
    assert not real.exists()                                     # the real data root is never touched
    import os
    assert os.environ["MIMH_ACTS"] == str(real)
    res = O.doctor(probe(tmp_path), roster)
    assert by_id(res, "suite.agent_relay")["status"] == "ok"
    assert by_id(res, "suite.research_brain")["status"] == "ok"


def test_demo_refuses_a_folder_with_files_and_works_without_a_suite_fixture(tmp_path, monkeypatch):
    monkeypatch.delenv("MIMH_ACTS", raising=False)
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "act.json").write_text("{}")
    with pytest.raises(ValueError, match="new or empty"):
        O.demo(busy)
    assert (busy / "act.json").read_text() == "{}"
    res = O.demo(tmp_path / "plain", suite_src=tmp_path / "no-such-fixture")
    assert res["suite"] == "" and "no Relay or Brain" in res["notes"][0]
    assert "path" not in S.load_config(tmp_path / "plain" / "roster")["components"]["agent_relay"]
    import os
    assert "MIMH_ACTS" not in os.environ
    with pytest.raises(FileNotFoundError, match="source download"):
        O.demo(tmp_path / "x", examples=tmp_path / "no-examples")
    monkeypatch.setattr(O, "ROOT", tmp_path / "site-packages")       # as in a wheel install
    with pytest.raises(FileNotFoundError, match="source download"):
        O.demo(tmp_path / "y")
    assert by_id(O.doctor(probe(tmp_path), tmp_path / "acts"), "core.demo")["status"] == "warn"


def test_demo_command_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(O, "EXAMPLES", O.EXAMPLES)
    monkeypatch.setenv("MIMH_ACTS", str(tmp_path / "real"))
    real_demo = O.demo
    monkeypatch.setattr(O, "demo", lambda out: real_demo(out, suite_src=fixture_suite(tmp_path)))
    assert main(["demo", "--out", str(tmp_path / "d")]) == 0
    out = capsys.readouterr().out
    assert "roster.html" in out and "not touched" in out and "MIMH_ACTS=" in out
    assert not (tmp_path / "real").exists()
