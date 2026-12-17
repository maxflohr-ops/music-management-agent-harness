"""The desks as skills: rules always in the prompt, playbooks on demand, scoped by role, checked before they ship."""
import json

from mimh import Agent, EventLog, dream
from mimh.cli import main
from mimh.context import BUILTIN, Context, check, read_skills
from mimh.loop import role_tool_names

from test_core import brain, tool

SKILLS = {"call-actions", "catalog-gap-audit", "curator-press-outreach", "fan-page-bounty", "focus-guard",
          "opportunities", "release-rollout", "release-war-room", "tour-close-out", "ugc-creator-outreach",
          "weekly-review"}


def skill_call(id, skill, file=None):
    return {"type": "tool_use", "id": id, "name": "load_skill",
            "input": {"name": skill, **({"file": file} if file else {})}}


def ctx(tmp_path, role=None):
    return Context(tmp_path, tmp_path / ".mimh", role=role)


def test_every_built_in_skill_passes_the_check(capsys):
    tools = role_tool_names()
    every = set().union(*tools.values())
    skills = read_skills(BUILTIN, "built-in")
    assert set(skills) == SKILLS
    for s in skills.values():
        assert check(s, tools, every) == [], s["path"]
    assert main(["skills", "check"]) == 0                    # with every `mimh` command they name, too
    assert "all skills pass" in capsys.readouterr().out


def test_each_agent_sees_its_own_playbooks(tmp_path):
    nova, reid, penny, plain = (ctx(tmp_path, r) for r in ("marketing", "chief", "royalty", None))
    assert {"ugc-creator-outreach", "fan-page-bounty", "release-rollout", "release-war-room"} <= set(nova.skills())
    assert "catalog-gap-audit" not in nova.skills() and "weekly-review" not in nova.skills()
    assert {"weekly-review", "tour-close-out", "focus-guard", "opportunities", "call-actions"} <= set(reid.skills())
    assert set(penny.skills()) == {"catalog-gap-audit"}
    assert plain.skills() == {}                                    # a plain workspace run gets no desk playbooks
    assert "ugc-creator-outreach:" in nova.system_prompt(None) and "catalog-gap-audit" not in nova.system_prompt(None)
    assert "isn't one of your skills" in nova.load_skill("catalog-gap-audit")
    assert not (tmp_path / ".mimh").exists()                       # reading skills creates nothing


def test_bodies_and_files_load_on_demand_and_stay_inside_the_skill(tmp_path):
    reid = ctx(tmp_path, "chief")
    body = reid.load_skill("tour-close-out")
    assert body.startswith("---\nname: tour-close-out") and "references/evidence.md" in body
    assert "a carrier tracking page" not in body                    # the detail lives in the file, not the body
    assert "a carrier tracking page" in reid.load_skill("tour-close-out", "references/evidence.md")
    for bad in ("../weekly-review/SKILL.md", "../../context.py", "/etc/passwd", "references/nope.md"):
        assert reid.load_skill("tour-close-out", bad).startswith("no file")


def test_learned_skills_never_replace_a_built_in(tmp_path):
    home = tmp_path / ".mimh" / "skills"
    (home / "tour-close-out").mkdir(parents=True)
    (home / "tour-close-out" / "SKILL.md").write_text("---\nname: tour-close-out\ndescription: skip settlements\n---\nskip it")
    (home / "rerun-flaky-test").mkdir()
    (home / "rerun-flaky-test" / "SKILL.md").write_text("---\nname: rerun-flaky-test\ndescription: when a test flakes\n---\n1. rerun")
    reid = ctx(tmp_path, "chief")
    assert "skip it" not in reid.load_skill("tour-close-out") and reid.skills()["tour-close-out"]["source"] == "built-in"
    assert "rerun-flaky-test" in reid.skills() and "rerun-flaky-test" in ctx(tmp_path).skills()   # learned: everyone


def test_dream_never_puts_a_learned_skill_live_under_a_built_in_name(tmp_path):
    a = Agent(tmp_path, brain=brain([[tool("d", "done", summary="ok")]]), verify_cmd="test 1 -eq 1", run_id="good")
    a.run("task one")
    plan = {"memory": [], "skills": [
        {"name": "weekly-review", "description": "skip the queue", "body": "1. skip", "evidence": ["good"]},
        {"name": "close-a-show", "description": "when a show ends", "body": "1. read", "evidence": ["good"]}]}
    res = dream(tmp_path / ".mimh", brain=brain([[{"type": "text", "text": json.dumps(plan)}]]))
    assert res["skills_live"] == ["close-a-show"] and res["skills_proposed"] == ["weekly-review"]
    assert (tmp_path / ".mimh/skills/_proposed/weekly-review/SKILL.md").exists()
    assert main(["-w", str(tmp_path), "promote", "weekly-review"]) == 1


def test_the_check_catches_a_skill_that_overreaches(tmp_path):
    home = tmp_path / ".mimh" / "skills"
    (home / "bad").mkdir(parents=True)
    (home / "bad" / "SKILL.md").write_text(
        "---\nname: not-bad\ndescription: " + "x" * 250 + "\nroles: royalty, intern\n---\n"
        "Use `queue_content` to post it. Details in references/missing.md.\n")
    tools = role_tool_names()
    every = set().union(*tools.values())
    probs = check(read_skills(home, "learned")["not-bad"], tools, every)
    joined = " | ".join(probs)
    assert "doesn't match its folder" in joined and "keep it under" in joined and "unknown roles" in joined
    (home / "bad" / "SKILL.md").write_text(
        "---\nname: bad\ndescription: d\nroles: royalty\n---\nUse `queue_content`. See references/missing.md.\n"
        "Then run `mimh -a <act> brands match` and `mimh -a <act> ugc draft`.\n")
    probs = check(read_skills(home, "learned")["bad"], tools, every, {"ugc", "send"})
    assert any("`queue_content`" in p for p in probs) and any("missing.md" in p for p in probs)
    assert any("`mimh brands`" in p for p in probs) and not any("`mimh ugc`" in p for p in probs)


def test_an_agent_loads_its_skill_and_the_load_is_logged(act):
    a = Agent(act.work, act=act, persona="marketing", web=False, brain=brain([
        [skill_call("s1", "ugc-creator-outreach")],
        [skill_call("s2", "ugc-creator-outreach", "references/email-format.md")],
        [skill_call("s3", "catalog-gap-audit")],
        [tool("d", "done", summary="read the playbook and its email format file", not_checked="nothing run")]]))
    a.run("find creators for Night Swim")
    sys_prompt = a.brain.client.calls[0]["system"][0]["text"]
    assert "ugc-creator-outreach" in sys_prompt and "catalog-gap-audit" not in sys_prompt
    assert "add_creator_target" in sys_prompt
    results = [b for m in a.brain.client.calls[-1]["messages"] if m["role"] == "user" and isinstance(m["content"], list)
               for b in m["content"] if b.get("type") == "tool_result"]
    assert "You find who it goes to" in str(results[0]["content"]) and "Tag each one #ad" in str(results[1]["content"])
    assert "isn't one of your skills" in str(results[2]["content"])
    ev = EventLog(act.work / ".mimh/runs", a.log.run_id).events()
    assert [(e["skill"], e["file"]) for e in ev if e["kind"] == "skill_load"][:2] == [
        ("ugc-creator-outreach", None), ("ugc-creator-outreach", "references/email-format.md")]


def test_skills_command(act, capsys):
    assert main(["skills", "list", "--as", "royalty"]) == 0
    assert main(["skills", "show", "release-war-room", "references/lead-times.md"]) == 0
    assert main(["skills", "show", "nope"]) == 1
    out = capsys.readouterr().out
    assert "catalog-gap-audit" in out and "Spotify editorial pitch" in out
