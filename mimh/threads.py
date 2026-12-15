"""Transcript to action thread.

A call or meeting transcript (.txt, .md, .vtt, .srt; exports from Zoom, Wispr Flow, Otter and
the like) becomes a thread: what was decided, and who does what by when. The chief of staff
reads it; the code holds the line: every action and decision must quote the transcript, and the
quote must actually be in it. No quote, no action.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from datetime import date
from pathlib import Path

TS = re.compile(r"^\s*(\d{1,2}:)?\d{1,2}:\d{2}([.,]\d{1,3})?\s*-->\s*(\d{1,2}:)?\d{1,2}:\d{2}([.,]\d{1,3})?")


def normalize(raw: str) -> str:
    """VTT/SRT/plain -> one line per utterance: '[mm:ss] Speaker: words'."""
    lines, stamp = [], ""
    for line in raw.replace("\r", "").split("\n"):
        s = line.strip()
        if not s or s == "WEBVTT" or s.isdigit() or s.startswith(("NOTE", "STYLE", "Kind:", "Language:")):
            continue
        if s.startswith("<<<") and s.endswith(">>>"):      # recorder markers, e.g. Wispr Flow's transcript fences
            continue
        if s.startswith("(...truncated"):
            continue
        m = TS.match(s)
        if m:
            stamp = s.split("-->")[0].strip().split(".")[0].split(",")[0]
            continue
        s = re.sub(r"<v\s+([^>]+)>", r"\1: ", s)
        s = re.sub(r"</?[^>]+>", "", s).strip()
        lines.append(f"[{stamp}] {s}" if stamp else s)
    return "\n".join(lines) + "\n"


def _squash(s: str) -> str:
    return re.sub(r"[\W_]+", " ", s.casefold()).strip()


def _preserve(d: Path, stem: str, text: str) -> str:
    """Keep the first filename readable and never replace a transcript under a citation."""
    d.mkdir(parents=True, exist_ok=True)
    if d.is_symlink():
        raise ValueError("linked transcript folder")
    stem = stem.strip(".-") or "call"
    digest = hashlib.sha256(text.encode()).hexdigest()[:16]
    for key in (stem, f"{stem}-{digest}"):
        path = d / f"{key}.txt"
        if path.is_symlink():
            raise ValueError("linked transcript")
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write(text)
            return key
        except FileExistsError:
            if path.read_text() == text:
                return key
    raise ValueError("transcript name collision")


def ingest(act, src: Path) -> str:
    """Copy a transcript into the act's workspace, normalized. Returns its name under transcripts/."""
    src = Path(src)
    text = normalize(src.read_text(errors="replace"))
    if len(text.strip()) < 40:
        raise ValueError(f"{src.name} has no usable transcript text")
    d = act.work / "transcripts"
    d.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", src.stem).strip("-")[:60] + ".txt"
    return _preserve(d, name[:-4], text) + ".txt"


def ingest_meeting(act, meeting: dict) -> str:
    """A recorded meeting as a notetaker exports it (Wispr Flow's get_meeting shape works as is):
    {"title", "start", "transcript", "summary"?, "attendees"?, "share_link"?}. The transcript is what
    quotes are checked against; the notetaker's summary is saved beside it as a checklist, never as proof."""
    text = normalize(str(meeting.get("transcript") or ""))
    if len(text.strip()) < 40:
        raise ValueError(f"meeting {meeting.get('title')!r} has no transcript to check quotes against")
    day = str(meeting.get("start") or time.strftime("%Y-%m-%d"))[:10]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{day}-{meeting.get('title') or 'call'}").strip("-")[:70]
    d = act.work / "transcripts"
    d.mkdir(parents=True, exist_ok=True)
    stem = _preserve(d, stem, text)
    if (d / f"{stem}.summary.md").is_symlink():
        raise ValueError("linked summary")
    who = ", ".join(a.get("name", "") if isinstance(a, dict) else str(a) for a in meeting.get("attendees") or [])
    head = f"# {meeting.get('title') or 'Call'} · {day}\n\nAttendees: {who or 'not listed'}\n"
    if meeting.get("share_link"):
        head += f"Notes: {meeting['share_link']}\n"
    (d / f"{stem}.summary.md").write_text(
        head + "\nThe notetaker's summary below is a checklist, not proof. Every thread item still quotes the "
        "transcript.\n\n" + str(meeting.get("summary") or "(no summary)") + "\n")
    return f"{stem}.txt"


def matches_act(act, meeting: dict) -> bool:
    """Route a meeting to an act: its act.json "calls": {"match": [...]} words, found in the title or attendees."""
    words = [w.lower() for w in ((act.sources or {}).get("calls") or {}).get("match", []) if w]
    if not words:
        return False
    hay = " ".join([str(meeting.get("title") or "")] + [a.get("name", "") if isinstance(a, dict) else str(a)
                                                        for a in meeting.get("attendees") or []]).lower()
    return any(w in hay for w in words)


def import_calls(act) -> list[str]:
    """Compatibility entry point using the same checks and index as the CLI."""
    from .calls import scan
    return scan([act], shared_enabled=False)["imported"][act.slug]


def _lines(act, transcript: str, quote: str):
    path = act.work / "transcripts" / Path(transcript).name
    if not path.is_file() or path.is_symlink() or path.parent.is_symlink() or path.suffix != ".txt":
        return []
    # Punctuation and whitespace may be normalized, never splice speakers or match fragments of words.
    key = _squash(quote)
    if len(key) < 12 or len(quote) > 400:
        return []
    return [(i, line) for i, line in enumerate(path.read_text().splitlines(), 1)
            if f" {key} " in f" {_squash(line)} "]


def quote_found(act, transcript: str, quote: str) -> bool:
    return bool(_lines(act, transcript, quote))


_DATE_HINT = re.compile(
    r"\b(?:today|tomorrow|tonight|next week|next month|monday|tuesday|wednesday|thursday|friday|saturday|"
    r"sunday|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
    r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b|\b\d{1,2}/\d{1,2}\b", re.I)


def _date_basis(due: str, line: str) -> str:
    if not due:
        return "undated"
    explicit = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", line)
    if explicit:
        return "explicit" if due in explicit else ""
    return "confirm" if _DATE_HINT.search(line) else ""


def add_item(act, *, run_id: str, transcript: str, kind: str, what: str, quote: str,
             owner: str = "", due: str = "", agent: str | None = None) -> str:
    if kind not in ("action", "decision", "open_question"):
        return "refused: kind must be action, decision or open_question"
    if not (act.work / "transcripts" / Path(transcript).name).exists():
        return f"refused: no transcript {transcript!r} in transcripts/"
    evidence = _lines(act, transcript, quote)
    if not evidence:
        return ("refused: that quote is not in the transcript. Quote 12–400 characters "
                "from a single utterance, with the source words.")
    if not what.strip():
        return "refused: describe the item"
    if kind == "action" and not owner.strip():
        return "refused: an action needs an owner (a name said in the call, or 'unassigned: ask')"
    if owner.strip() and owner.strip().casefold() != "unassigned: ask":
        tag = _squash(owner)
        evidence = [(i, line) for i, line in evidence if tag and f" {tag} " in f" {_squash(line)} "]
        if not evidence:
            return "refused: owner must appear on the quoted line or be 'unassigned: ask'"
    if due:
        try:
            if date.fromisoformat(due).isoformat() != due:
                raise ValueError
        except ValueError:
            return "refused: due must be a real date YYYY-MM-DD"
    evidence = [(i, line) for i, line in evidence if _date_basis(due, line)]
    if not evidence:
        return "refused: no matching date or date phrase on the quoted line"
    line_no, line = evidence[0]
    for prev in items(act, transcript):
        if (prev["kind"] == kind and _squash(prev["quote"]) == _squash(quote)
                and _squash(prev["what"]) == _squash(what)):
            return f"already recorded as {prev['id']} (quote checked)"
    iid = f"a{uuid.uuid4().hex[:5]}"
    row = {"id": iid, "kind": kind, "transcript": Path(transcript).name, "what": what.strip()[:300],
           "owner": owner.strip(), "due": due, "quote": quote.strip(), "line": line_no,
           "due_basis": _date_basis(due, line), "run": run_id, "agent": agent,
           "status": "open", "created": time.strftime("%Y-%m-%d %H:%M")}
    p = act.home / "store" / "actions.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return f"{kind} {iid} added to the {Path(transcript).stem} thread (quote checked)."


def items(act, transcript: str | None = None) -> list[dict]:
    p = act.home / "store" / "actions.jsonl"
    if not p.exists():
        return []
    rows = []
    for line in p.read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return [r for r in rows if transcript is None or r["transcript"] == Path(transcript).name]


def confirm_item(act, iid, *, due="", owner="", evidence):
    """Distinguish a manager's later assignment from the original call."""
    if len(evidence.strip()) < 8 or not (due or owner.strip()):
        raise ValueError("Supply an owner or date and a confirmation reference")
    if due and date.fromisoformat(due).isoformat() != due:
        raise ValueError("Use YYYY-MM-DD")
    p = act.home / "store" / "actions.jsonl"
    rows = items(act)
    hit = next((r for r in rows if r["id"] == iid and r["kind"] == "action" and r["status"] == "open"), None)
    if not hit:
        raise KeyError(f"no open action {iid!r}")
    hit.setdefault("confirmations", []).append({"prior_owner":hit["owner"], "prior_due":hit["due"],
        "prior_basis":hit.get("due_basis",""), "evidence":evidence.strip(), "at":time.strftime("%Y-%m-%d %H:%M")})
    if due:
        hit.update(due=due, due_basis="confirmed")
    if owner.strip():
        hit["owner"] = owner.strip()
    tmp = p.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r,ensure_ascii=False) + "\n" for r in rows))
    tmp.replace(p)
    render(act,hit["transcript"])
    return hit


def close_item(act, iid: str, evidence: str) -> dict:
    if len(evidence.strip()) < 8:
        raise ValueError("evidence required: what shows it is done (link, file, message)")
    p = act.home / "store" / "actions.jsonl"
    rows = items(act)
    hit = next((r for r in rows if r["id"] == iid), None)
    if not hit:
        raise KeyError(f"no action {iid!r}")
    if hit.get("status") == "done":
        raise ValueError("Action is already closed")
    hit.update(status="done", evidence=evidence.strip(), closed=time.strftime("%Y-%m-%d %H:%M"))
    tmp = p.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    tmp.replace(p)
    render(act,hit["transcript"])
    return hit


def render(act, transcript: str) -> Path:
    rows = items(act, transcript)
    name = Path(transcript).stem
    out = [f"# {act.act} · {name}", "", f"Thread built {time.strftime('%Y-%m-%d %H:%M')} from transcripts/{Path(transcript).name}. "
           "Every line quotes the call.", ""]
    for kind, head in (("decision", "Decided"), ("action", "Who does what"), ("open_question", "Still open")):
        part = [r for r in rows if r["kind"] == kind]
        if not part:
            continue
        out += [f"## {head}", ""]
        for r in part:
            who = f"**{r['owner']}**" + (f" by {r['due']}" + (" (confirm date)" if r.get("due_basis") == "confirm" else "") if r.get("due") else "") + ": " if kind == "action" else ""
            done = " ✅" if r.get("status") == "done" else ""
            out += [f"- {who}{r['what']}{done}  `{r['id']}`", f"  > {r['quote']} (line {r.get('line', '?')})", ""]
    if not rows:
        out.append("_No actions or decisions yet._")
    d = act.work / "threads"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{name}.md"
    path.write_text("\n".join(out) + "\n")
    return path


THREAD_TASK = (
    "Turn the call transcript transcripts/{name} into an action thread for {act}. Read the whole file first. "
    "Then, with add_thread_item: every decision made (kind decision), every commitment someone made or was "
    "given, with the owner named in the call and a due date only if one was said (kind action), and anything "
    "left hanging (kind open_question). Each item quotes the exact words it came from. Do not invent owners or "
    "dates. If transcripts/{stem}.summary.md exists (a notetaker's summary, e.g. from Wispr Flow), work through "
    "its next steps and decisions as a checklist: keep each one only if you can quote where it was said, and "
    "drop the rest. Draft follow-up emails only if someone in the call asked for one. Then call done with a "
    "two-line summary of the call.")
