"""Context loading: small, stable, cacheable.

The system prompt gets the house rules (AGENTS.md), the memory file that dreaming maintains, and a one-line
INDEX of skills. Skill bodies load on demand through the `load_skill` tool, and a skill's reference files load
only when its body points at them. Three levels: the index costs one line per skill, the body is read when the
task needs it, the references when the body does.

Two kinds of skill:
  built-in  mimh/skills/<name>/SKILL.md, shipped with the harness: each desk's playbook. `roles:` in the
            frontmatter says which agents see it, so Nova's index holds Nova's playbooks and nobody else's.
  learned   <workspace>/.mimh/skills/<name>/SKILL.md, written by `mimh dream` from verified runs. A learned skill
            never replaces a built-in one of the same name.

The rules every agent must follow stay in the prompt itself (Act.common, Act.persona). Skills carry procedure,
never permission: a skill can't give an agent a tool it doesn't have.
"""
from __future__ import annotations

import re
from pathlib import Path

BUILTIN = Path(__file__).parent / "skills"
REFERENCE_SUFFIXES = (".md", ".txt", ".csv", ".json")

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


def _roles(fm: dict) -> tuple:
    return tuple(r.strip() for r in fm.get("roles", "").split(",") if r.strip())


def read_skills(folder: Path, source: str) -> dict:
    out = {}
    for f in sorted(Path(folder).glob("*/SKILL.md")):
        if f.parent.is_symlink() or f.is_symlink():
            continue
        text = f.read_text(encoding="utf-8")
        fm = _frontmatter(text)
        name = fm.get("name") or f.parent.name
        out[name] = {"description": fm.get("description", ""), "roles": _roles(fm), "path": f,
                     "source": source, "frontmatter": fm, "text": text}
    return out


def builtin_names() -> set:
    return set(read_skills(BUILTIN, "built-in"))


class Context:
    def __init__(self, workspace: Path, home: Path, role: str | None = None):
        self.ws = Path(workspace)
        self.home = Path(home)
        self.role = role
        self.skills_dir = self.home / "skills"
        self.memory_path = self.home / "MEMORY.md"

    def all_skills(self) -> dict:
        """Every skill on disk, built-in first; a learned skill can't shadow a built-in name."""
        out = read_skills(BUILTIN, "built-in")
        for name, s in read_skills(self.skills_dir, "learned").items():
            out.setdefault(name, s)
        return out

    def _sees(self, s: dict) -> bool:
        return not s["roles"] or (self.role is not None and self.role in s["roles"])

    def skills(self) -> dict:
        """The skills this agent may see and load: its role's built-ins plus every learned skill without roles."""
        return {n: s for n, s in self.all_skills().items() if self._sees(s)}

    def references(self, name: str) -> list:
        s = self.skills().get(name)
        if not s:
            return []
        root = s["path"].parent
        return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                      if p.is_file() and not p.is_symlink() and p.name != "SKILL.md" and p.suffix in REFERENCE_SUFFIXES)

    def load_skill(self, name: str, file: str | None = None) -> str:
        sk = self.skills()
        s = sk.get(name)
        if not s:
            if name in self.all_skills():
                return f"{name} isn't one of your skills. Yours: {', '.join(sk) or 'none'}"
            return f"no skill named {name!r}. Available: {', '.join(sk) or 'none'}"
        if not file:
            refs = self.references(name)
            return s["text"] + (f"\n\nFiles you can load with load_skill(name={name!r}, file=...): {', '.join(refs)}"
                                if refs else "")
        root = s["path"].parent.resolve()
        target = (root / str(file)).resolve()
        if root not in target.parents or target.suffix not in REFERENCE_SUFFIXES or not target.is_file():
            return f"no file {file!r} in {name}. Files: {', '.join(self.references(name)) or 'none'}"
        return target.read_text(encoding="utf-8")

    def index(self) -> str:
        return "\n".join(f"- {n}: {s['description']}" for n, s in self.skills().items())

    def system_prompt(self, verify_cmd: str | None) -> str:
        parts = [BASE]
        agents = self.ws / "AGENTS.md"
        if agents.exists():
            parts.append("## Project rules (AGENTS.md)\n" + agents.read_text()[:8000])
        if self.memory_path.exists():
            parts.append("## Memory from earlier runs\n" + self.memory_path.read_text()[:8000])
        idx = self.index()
        if idx:
            parts.append("## Skills (load the one that fits with load_skill before you start)\n" + idx)
        parts.append("## Verification\n" + (
            f"`done` will run: `{verify_cmd}` and only accept on exit 0." if verify_cmd
            else "No verify command set: `done` needs a summary of how you checked your work."))
        return "\n\n".join(parts)


# ---------------- skills check: the lint every skill passes before it ships ----------------
MAX_BODY_LINES = 60          # past this, move detail into references/
MAX_DESCRIPTION = 200        # one index line per skill, paid on every call
COMMAND = re.compile(r"\bmimh(?:\s+-a\s+\S+)?\s+([a-z][a-z-]*)")


def check(skill: dict, role_tools: dict, all_tools: set, commands: set | None = None) -> list:
    """Problems with one skill, as short lines. Empty means it passes.

    `commands`, when given, is every `mimh` subcommand: a skill that tells the manager to run one that
    doesn't exist fails."""
    p, fm, text = skill["path"], skill["frontmatter"], skill["text"]
    folder = p.parent.name
    out = []
    if not fm:
        return [f"{folder}: no frontmatter (---\\nname: ...\\ndescription: ...\\n---)"]
    if fm.get("name") != folder:
        out.append(f"{folder}: name {fm.get('name')!r} doesn't match its folder")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", folder):
        out.append(f"{folder}: folder name isn't kebab-case")
    desc = fm.get("description", "")
    if not desc:
        out.append(f"{folder}: no description; the index can't say when to use it")
    elif len(desc) > MAX_DESCRIPTION:
        out.append(f"{folder}: description is {len(desc)} characters; keep it under {MAX_DESCRIPTION}")
    bad_roles = [r for r in skill["roles"] if r not in role_tools]
    if bad_roles:
        out.append(f"{folder}: unknown roles {bad_roles}; have {sorted(role_tools)}")
    body = text.split("\n---\n", 1)[-1]
    n = len(body.strip().splitlines())
    if n > MAX_BODY_LINES:
        out.append(f"{folder}: body is {n} lines; move detail into references/ (limit {MAX_BODY_LINES})")
    if skill["roles"] and not bad_roles:
        can = set().union(*(role_tools[r] for r in skill["roles"]))
        for t in sorted(set(re.findall(r"`([a-z_]+)`", body)) & all_tools):
            if t not in can:
                out.append(f"{folder}: names `{t}`, which none of its roles ({', '.join(skill['roles'])}) has")
    root = p.parent
    for ref in sorted(set(re.findall(r"`?(references/[\w./-]+)`?", body))):
        if not (root / ref).is_file():
            out.append(f"{folder}: points at {ref}, which isn't there")
    if commands is not None:
        texts = [body] + [f.read_text(encoding="utf-8") for f in sorted(root.rglob("*"))
                          if f.is_file() and f.name != "SKILL.md" and f.suffix in REFERENCE_SUFFIXES]
        for cmd in sorted({c for t in texts for c in COMMAND.findall(t)}):
            if cmd not in commands:
                out.append(f"{folder}: tells you to run `mimh {cmd}`, which isn't a command")
    return out
