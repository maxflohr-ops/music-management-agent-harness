"""A coworker's first hour, from a built wheel in a fresh environment.

Builds the wheel, puts it in a new virtual environment with nothing else, and walks the documented
path with made-up data in a temporary home: doctor, setup --plan, setup, research index, a research
pack handed through a relay folder, relay scan, verify, the control room and the evals. Nothing is
installed from the network: the wheel is unzipped into the new environment.

Skipped when no Python on this machine can build a wheel (setuptools and pip are needed for that).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_BRAIN = ROOT / "examples" / "suite" / "brain"


def _builder() -> str | None:
    for py in (sys.executable, shutil.which("python3")):
        if py and subprocess.run([py, "-c", "import setuptools, pip"], capture_output=True).returncode == 0:
            return py
    return None


def _tree_digest(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def clean_env(tmp_path_factory):
    builder = _builder()
    if builder is None:
        pytest.skip("no Python here can build a wheel (needs setuptools and pip)")
    tmp = tmp_path_factory.mktemp("clean")
    src = tmp / "src"
    # Build from a copy, so the build's own folders never land in the checkout.
    shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.egg-info", "build", "dist",
                                                             ".pytest_cache", "acts", "workspace"))
    wheels = tmp / "wheels"
    r = subprocess.run([builder, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "--no-index",
                        "-q", "-w", str(wheels), str(src)], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip(f"wheel build unavailable here: {r.stderr.strip()[-200:]}")
    wheel = next(wheels.glob("*.whl"), None)
    if wheel is None or not wheel.name.startswith("music_industry_management_harness"):
        # An old setuptools ignores pyproject.toml's [project] table and builds UNKNOWN-0.0.0.
        pytest.skip(f"this Python's setuptools built {wheel.name if wheel else 'no wheel'}, not the harness")
    venv = tmp / "venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
    py = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    site = subprocess.run([str(py), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                          capture_output=True, text=True, check=True).stdout.strip()
    with zipfile.ZipFile(wheel) as z:
        z.extractall(site)
    home = tmp / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MIMH_", "ANTHROPIC_", "SENDBLUE", "PYTHON"))}
    env.update(HOME=str(home), MIMH_ACTS=str(home / "acts"), TZ="America/Los_Angeles",
               HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9", NO_PROXY="")
    return {"py": py, "home": home, "env": env, "wheel": wheel}


def mimh(env, *args, ok=True):
    r = subprocess.run([str(env["py"]), "-I", "-m", "mimh", *args], capture_output=True, text=True,
                       cwd=env["home"], env=env["env"], timeout=120)
    if ok is not None:
        assert (r.returncode == 0) == ok, f"mimh {' '.join(args)} -> {r.returncode}\n{r.stdout}\n{r.stderr}"
    return r


def test_wheel_carries_no_private_or_example_data(clean_env):
    names = zipfile.ZipFile(clean_env["wheel"]).namelist()
    assert any(n.startswith("mimh/ui/") for n in names)
    assert any(n.startswith("mimh/skills/") for n in names)
    assert not any(n.startswith(("examples/", "tests/", "acts/", "workspace/")) for n in names)
    assert not any(n.endswith((".jsonl", ".sqlite3", ".env", ".command")) for n in names)


def test_a_coworkers_first_hour_from_a_clean_install(clean_env):
    env, home = clean_env, clean_env["home"]
    # The coworker's own folders: a copy of the made-up Brain, a new relay folder.
    brain = home / "Research Brain"
    shutil.copytree(FIXTURE_BRAIN, brain)
    before = _tree_digest(brain)
    relay = home / "Agent Relay"

    r = mimh(env, "doctor")
    assert "Core is ready" in r.stdout
    assert "nothing was installed, changed or sent" in r.stdout

    mimh(env, "relay", "init", str(relay))
    assert (relay / "inbox").is_dir() and (relay / "outbox").is_dir()

    answers = home / "answers.json"
    answers.write_text(json.dumps({
        "modules": ["relay", "research_handoff", "control_room"],
        "components": {"agent_relay": {"path": str(relay), "status": "in progress"},
                       "research_brain": {"path": str(brain), "status": "in progress"},
                       "phone_lab": {"status": "paused"}},
        "people": {"Dana": ["manager"], "Sam": ["research"], "Lee": ["coworker"]},
        "profile": {"slug": "riverside", "name": "Riverside", "decider": "Dana", "type": "artist"},
    }))
    suite_json = home / "acts" / "_suite" / "suite.json"
    mimh(env, "setup", "--plan", "--answers", str(answers))
    assert not suite_json.exists(), "--plan changed something"
    mimh(env, "setup", "--answers", str(answers))
    cfg = json.loads(suite_json.read_text())
    assert cfg["components"]["agent_relay"]["path"] == str(relay)
    assert set(cfg["people"]) == {"Dana", "Sam", "Lee"}
    again = suite_json.read_bytes()
    r = mimh(env, "setup", "--answers", str(answers), "--json")
    assert json.loads(r.stdout)["written"] is False, "--json printed more than JSON, or wrote again"
    assert json.loads(suite_json.read_bytes()) == json.loads(again), "the same answers changed the setup"

    r = mimh(env, "doctor")
    assert "inbox/ and outbox/ found" in r.stdout and "7 Markdown notes" in r.stdout

    r = mimh(env, "research", "index")
    assert "7 notes" in r.stdout
    r = mimh(env, "research", "ask", "posting", "--as", "Lee")
    assert "(phone-lab/posting-windows.md)" not in r.stdout, "a coworker saw a research-only note"
    assert "(phone-lab/overview.md)" in r.stdout

    mimh(env, "research", "pack", "round-2", "--notes",
         "phone-lab/overview.md,phone-lab/posting-windows.md", "--to", "Sam", "--by", "Dana", "--copy")
    card = relay / "inbox" / "round-2.json"
    assert card.is_file()
    r = mimh(env, "research", "pack", "leak", "--notes", "phone-lab/test-budget.md", "--to", "Sam", "--by", "Dana",
             ok=False)
    assert "may not read" in (r.stdout + r.stderr)
    assert not (relay / "inbox" / "leak.json").exists()

    r = mimh(env, "relay", "scan", "--as", "Sam")
    assert "1 answered" in r.stdout
    assert len(list((relay / "outbox").glob("*.json"))) == 1
    r = mimh(env, "relay", "scan", "--as", "Sam")
    assert "0 answered" in r.stdout and len(list((relay / "outbox").glob("*.json"))) == 1

    r = mimh(env, "research", "verify", str(card), "--as", "Sam")
    assert "VERIFIED" in r.stdout.upper()
    (relay / "packs" / "round-2" / "notes" / "phone-lab" / "overview.md").write_text("changed\n")
    r = mimh(env, "research", "verify", str(card), "--as", "Sam", ok=None)
    assert "FAILED" in r.stdout

    r = mimh(env, "control", "--json")
    counts = json.loads(r.stdout)
    assert isinstance(counts, dict)
    page = home / "acts" / "_suite" / "control.html"
    r = mimh(env, "control")
    assert "relay folder reader (no Agent Relay adapter yet)" in r.stdout
    assert "round-2" in r.stdout and "Research pack round-2" in r.stdout, "the handoff row is missing"
    html = page.read_text()
    assert "<script" not in html.lower()
    assert "posting" not in html.lower(), "note text reached the control room"

    mimh(env, "eval")
    evals = json.loads((home / "acts" / "_suite" / "evals.json").read_text())
    assert evals["ok"] and evals["failed"] == 0
    groups = {c["group"] for c in evals["checks"] if c["ok"] is True}
    assert {"research", "relay"} <= groups, "the relay and research checks did not run"

    audit = (home / "acts" / "_suite" / "audit.jsonl").read_text()
    assert "Posting windows" not in audit and "phone-lab/" not in audit, "note names or text reached the audit"
    r = mimh(env, "relay", "audit")
    assert "intact" in r.stdout.lower() or "verifies" in r.stdout.lower()

    assert _tree_digest(brain) == before, "the Brain was changed"


def test_demo_needs_a_source_checkout(clean_env):
    r = mimh(clean_env, "demo", ok=None)
    assert r.returncode != 0
    assert "source" in (r.stdout + r.stderr).lower()
