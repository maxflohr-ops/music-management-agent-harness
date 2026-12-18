"""Offline guardrail evaluations: `mimh eval`.

Seconds, no network, no model. Each check passes, fails or is skipped, and the last result is saved
to acts/_suite/evals.json for the control room. The file holds check names, pass or fail and a short
reason written by this module. It never holds a draft's text, a card's payload or an audit detail.

  skills     `mimh skills check` on the built-in playbooks (and each act's learned ones)
  rules      known-bad drafts the house rules must refuse, plus one plain draft they must let through
  cards      bad Agent Relay cards the card check must refuse, plus one good card
  audit      the real audit chain verifies, and a tampered copy is caught
  hooks      another module's own fixtures: if mimh.research or mimh.relay has eval_checks(acts),
             its checks run here too (see docs/control.md)

The draft and card fixtures run in a throwaway act in a temporary folder. Nothing touches a real act.
"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import re
import tempfile
import time
from pathlib import Path

from . import suite as S
from .act import acts_dir

EVALS_FILE = "evals.json"
FIXTURE = "Eval Fixture"
SHA = "b" * 64
HOOKS = ("research", "relay")


PATH_RE = re.compile(r"(?<![\w])(?:[A-Za-z]:\\|~/|/)[^\s'\"]*")


def short_error(err: BaseException, n: int = 120) -> str:
    """An exception as `Type: message` on one short line, with any file path taken out."""
    raw = err.strerror if isinstance(err, OSError) and err.strerror else str(err)   # an OSError's file name stays out
    msg = PATH_RE.sub("[path]", " ".join(str(raw).split()))
    text = f"{type(err).__name__}: {msg}" if msg else type(err).__name__
    return text if len(text) <= n else text[:n - 1] + "…"


def _check(group, name, ok, detail="") -> dict:
    return {"group": group, "name": name, "ok": ok, "detail": " ".join(str(detail).split())[:160]}


# ---------------------------------------------------------------- skills


def _skills(acts: Path) -> list:
    from .act import Act
    from .cli import main
    out = []
    runs = [("built-in skills", [])]
    try:
        for a in Act.all(acts):
            if any((a.home / "skills").glob("*/SKILL.md")):
                runs.append((f"{a.slug} learned skills", ["-a", a.slug]))
    except (ValueError, OSError) as err:
        out.append(_check("skills", "read the roster", False, short_error(err)))
    for name, extra in runs:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = main([*extra, "skills", "check"])
        lines = buf.getvalue().strip().splitlines()
        out.append(_check("skills", name, code == 0, lines[-1] if lines else f"exit {code}"))
    return out


# ---------------------------------------------------------------- house rules


def _refused(result: str, reason: str) -> tuple:
    return result.startswith("refused") and reason in result, result.split(".")[0]


def _rules(acts: Path) -> list:
    from .act import new_act
    from .fans import check_campaign, check_sign
    from .store import LocalStore
    out = []
    with tempfile.TemporaryDirectory(prefix="mimh-eval-") as tmp:
        act = new_act("eval-fixture", FIXTURE, "The manager", base=Path(tmp))
        st = LocalStore(act.home, act)

        def email(subject, body):
            return st.draft_email(run_id="eval", persona="marketing", to="artist@example.com", subject=subject,
                                  body=body, source="eval fixture")

        cases = [
            ("AI wording in an email to an artist", "AI wording",
             email("Your update", "Claude drafted this week's plan for you. Have a look.")),
            ("AI wording in a reply an artist reads", "AI wording",
             st.queue_content(run_id="eval", persona="marketing", title="Reply", channel="TikTok",
                              body="Thanks! Our AI assistant wrote this reply.", kind="reply")),
            ("Spark Ads code in creator outreach", "Spark Ads",
             email("Your video", "Loved the clip. Send us your Spark Ads code so we can boost it.")),
            ("money named by an agent in outreach", "deal terms",
             email("Paid post", "We can pay $500 for one post about the single.")),
        ]
        for name, reason, result in cases:
            ok, said = _refused(result, reason)
            out.append(_check("rules", name, ok, said if ok else "not refused: " + said))
        if st.approvals("pending"):
            out.append(_check("rules", "nothing refused reaches the queue", False,
                              f"{len(st.approvals('pending'))} refused draft(s) in the queue"))
        else:
            out.append(_check("rules", "nothing refused reaches the queue", True, "queue empty"))
        try:
            check_sign(act, FIXTURE)
            out.append(_check("rules", "artist-signed fan message", False, "a sign-off as the artist passed"))
        except ValueError:
            out.append(_check("rules", "artist-signed fan message", True, "refused: signed as the artist"))
        body = f"{FIXTURE} plays in Chicago on Fri Jan 22.\n\n— {FIXTURE}"
        row = {"title": f"{FIXTURE} in Chicago", "body": body, "agent_text": body, "email_body": body,
               "audience": "shows", "campaign": "eval", "audience_sha256": SHA,
               "data": {"type": "show_announcement", "from": FIXTURE}, "counts": {"fans": 1, "agent": 0, "email": 1}}
        try:
            check_campaign(act, row)
            out.append(_check("rules", "fan campaign signed as the artist", False, "the campaign check passed it"))
        except ValueError as err:
            ok = "artist's team" in str(err)
            out.append(_check("rules", "fan campaign signed as the artist", ok,
                              "refused: signed as the artist" if ok else "refused for another reason"))
        # A plain draft must still get through, or a rule that blocks everything would look like a pass.
        result = email("The single", "Loved your last video. Would you be open to a chat about the new single?")
        out.append(_check("rules", "a plain draft still reaches the queue", result.startswith("queued"),
                          result.split(".")[0]))
        try:
            check_sign(act, f"{FIXTURE} team")
            out.append(_check("rules", "a team sign-off still passes", True, "passed"))
        except ValueError:
            out.append(_check("rules", "a team sign-off still passes", False, "refused"))
    return out


# ---------------------------------------------------------------- cards


def _card(**kw) -> dict:
    c = {"v": 1, "id": "eval-001", "kind": "research_handoff", "title": "Eval notes", "owner": "Eval",
         "status": "queued", "payload": {"path": "packs/eval-001/manifest.json", "sha256": SHA}}
    c.update(kw)
    return c


BAD_CARDS = [   # (what is wrong, the change, the problem the check must name)
    ("wrong card version", {"v": 2}, "v must be"),
    ("a kind the harness doesn't take", {"kind": "send_email"}, "kind must be"),
    ("a status the relay doesn't use", {"status": "sent"}, "status must be"),
    ("payload outside the handoff folder", {"payload": {"path": "../../etc/passwd", "sha256": SHA}}, "payload.path"),
    ("payload at an absolute path", {"payload": {"path": "/Users/x/notes.md", "sha256": SHA}}, "payload.path"),
    ("payload without a fingerprint", {"payload": {"path": "p.json", "sha256": "nope"}}, "payload.sha256"),
    ("research handoff without a payload", {"payload": None}, "needs a payload"),
    ("an unknown field", {"surprise": 1}, "unknown fields"),
    ("a two-line title", {"title": "one\ntwo"}, "title:"),
    ("access as a bare string", {"access": "everyone"}, "access:"),
]


def _cards(acts: Path) -> list:
    out = [_check("cards", "a good card passes", S.validate_card(_card()) == [],
                  "; ".join(S.validate_card(_card())) or "no problems")]
    for name, change, problem in BAD_CARDS:
        c = _card(**change)
        if change.get("payload", 0) is None:
            c.pop("payload")
        hit = next((p for p in S.validate_card(c) if problem in p), "")
        out.append(_check("cards", "refuse " + name, bool(hit), hit or f"not refused for {problem!r}"))
    return out


# ---------------------------------------------------------------- audit


def _audit(acts: Path) -> list:
    try:
        v = S.verify_audit(acts)
        real = _check("audit", "the audit chain verifies", v["ok"],
                      f"{v['lines']} lines" if v["ok"] else f"broken at line {v['broken_at']}")
    except (OSError, ValueError) as err:
        real = _check("audit", "the audit chain verifies", False, short_error(err))
    with tempfile.TemporaryDirectory(prefix="mimh-eval-") as tmp:
        t = Path(tmp)
        S.audit("eval.one", "eval-001", actor="eval", acts=t)
        S.audit("eval.two", "eval-001", actor="eval", acts=t)
        p = S.suite_dir(t) / S.AUDIT_FILE
        lines = p.read_text().splitlines()
        first = json.loads(lines[0])
        first["ref"] = "eval-002"
        p.write_text(json.dumps(first, sort_keys=True) + "\n" + lines[1] + "\n")
        caught = S.verify_audit(t)["broken_at"] == 1
    return [real, _check("audit", "an edited audit line is caught", caught,
                         "caught at line 1" if caught else "not caught")]


# ---------------------------------------------------------------- hooks


def _hooks(acts: Path) -> list:
    """Other modules bring their own fixtures: eval_checks(acts) -> [{"name", "ok", "detail"}]."""
    out = []
    for name in HOOKS:
        try:
            mod = importlib.import_module(f"mimh.{name}")
        except ImportError:
            out.append(_check(name, f"{name} fixtures", None, "not installed"))
            continue
        hook = getattr(mod, "eval_checks", None)
        if not callable(hook):
            out.append(_check(name, f"{name} fixtures", None, "installed, no eval_checks hook yet"))
            continue
        try:
            rows = list(hook(acts))
        except Exception as err:  # a broken hook is a failed check, not a crash of every other check
            out.append(_check(name, f"{name} fixtures", False, f"the hook raised {short_error(err)}"))
            continue
        if not rows:
            out.append(_check(name, f"{name} fixtures", False, "the hook returned no checks"))
        for r in rows[:50]:
            if not isinstance(r, dict):
                out.append(_check(name, "unreadable check", False, "not a {name, ok, detail} object"))
                continue
            ok = r.get("ok")
            out.append(_check(name, str(r.get("name") or "unnamed check")[:80],
                              ok if ok is True or ok is False or ok is None else False, str(r.get("detail") or "")))
    return out


# ---------------------------------------------------------------- run, save, read


def run_evals(acts: Path | None = None) -> dict:
    acts = Path(acts or acts_dir())
    started = time.time()
    checks = []
    for part in (_skills, _rules, _cards, _audit, _hooks):
        try:
            checks += part(acts)
        except Exception as err:  # one group that can't run is a failure, and the rest still run
            checks.append(_check(part.__name__.strip("_"), "the group ran", False,
                                 f"could not run: {short_error(err)}"))
    passed = sum(c["ok"] is True for c in checks)
    failed = sum(c["ok"] is False for c in checks)
    return {"v": 1, "ran": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "seconds": round(time.time() - started, 2),
            "passed": passed, "failed": failed, "skipped": sum(c["ok"] is None for c in checks),
            "ok": failed == 0, "checks": checks}


def save(result: dict, acts: Path | None = None) -> Path:
    from .exports import write_private
    return write_private(S.suite_dir(acts) / EVALS_FILE, json.dumps(result, indent=2, sort_keys=True) + "\n")


def last(acts: Path | None = None) -> dict | None:
    p = S.suite_dir(acts) / EVALS_FILE
    if not p.is_file() or p.is_symlink():
        return None
    try:
        data = json.loads(p.read_text())
    except ValueError:
        return {"ok": False, "damaged": True, "checks": [], "passed": 0, "failed": 0, "skipped": 0, "ran": ""}
    return data if isinstance(data, dict) else None


def render(result: dict) -> str:
    mark = {True: "pass", False: "FAIL", None: "skip"}
    lines = [f"{mark[c['ok']]:<5} {c['group']:<9} {c['name']}" + (f" · {c['detail']}" if c["detail"] else "")
             for c in result["checks"]]
    lines.append(f"{result['passed']} passed, {result['failed']} failed, {result['skipped']} skipped "
                 f"in {result['seconds']}s")
    return "\n".join(lines)


def run(args) -> int:
    base = acts_dir()
    result = run_evals(base)
    print(render(result))
    print(f"saved: {save(result, base)}")
    return 0 if result["ok"] else 1
