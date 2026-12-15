"""Context loading: small, stable, cacheable.

The system prompt gets the house rules (AGENTS.md), the memory file that
dreaming maintains, and a one-line INDEX of skills. Skill bodies load on
demand through the `load_skill` tool, so 50 skills cost 50 lines, not 50 pages.
"""
from __future__ import annotations

import re
from pathlib import Path

BASE = """You are an autonomous agent working inside a sandboxed workspace for a music management team.

How you work:
- Look before you leap: list and read the relevant files first.
- Make small changes and run them. Prefer running code to reasoning about it.
- When a skill in the index matches the task, call load_skill before starting.
- You are NOT done when the code looks right. You are done when `done` is
  accepted. `done` runs the verification command; if it fails you get the
  output back and must keep going.
- If you learn something a future run should know (a gotcha, a command that
  works, a project convention), call `remember` with one short sentence.
"""


def _frontmatter(text: str) -> dict:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


class Context:
    def __init__(self, workspace: Path, home: Path):
        self.ws = Path(workspace)
        self.home = Path(home)
        self.skills_dir = self.home / "skills"
        self.memory_path = self.home / "MEMORY.md"
        self.skills_dir.mkdir(parents=True, exist_ok=True)

    def skills(self) -> dict[str, dict]:
        out = {}
        for f in sorted(self.skills_dir.glob("*/SKILL.md")):
            fm = _frontmatter(f.read_text())
            name = fm.get("name") or f.parent.name
            out[name] = {"description": fm.get("description", ""), "path": f}
        return out

    def load_skill(self, name: str) -> str:
        s = self.skills().get(name)
        if not s:
            return f"no skill named {name!r}. Available: {', '.join(self.skills()) or 'none'}"
        return s["path"].read_text()

    def system_prompt(self, verify_cmd: str | None) -> str:
        parts = [BASE]
        agents = self.ws / "AGENTS.md"
        if agents.exists():
            parts.append("## Project rules (AGENTS.md)\n" + agents.read_text()[:8000])
        if self.memory_path.exists():
            parts.append("## Memory from earlier runs\n" + self.memory_path.read_text()[:8000])
        sk = self.skills()
        if sk:
            idx = "\n".join(f"- {n}: {s['description']}" for n, s in sk.items())
            parts.append("## Skills (load with load_skill)\n" + idx)
        parts.append("## Verification\n" + (
            f"`done` will run: `{verify_cmd}` and only accept on exit 0." if verify_cmd
            else "No verify command set: `done` needs a summary of how you checked your work."))
        return "\n\n".join(parts)
