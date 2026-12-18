"""Source-grounded research over a Research Brain folder, and verifiable research handoffs.

The Research Brain is a separate app: a folder of linked Markdown notes. The harness only reads
it, from the path the manager gives (`--brain PATH`) or from suite.json's research_brain path.
Each note may open with front matter:

    ---
    title: Posting windows for test accounts
    sources:
      - https://example.com/reports/posting-windows
    source_date: 2026-11-20      # when the source was published
    retrieved: 2026-12-12        # when someone read it
    access: [research, agents]   # people, roles, agents or everyone; none means the manager only
    tags: [phone-lab, timing]
    ---

  index    every note with its sources, dates and access, flagging gaps and stale reads
  ask      ranked, sourced notes for one person; never an answer without a source
  pack     a handoff folder (manifest, optional copies) plus ONE new card in a relay inbox
  verify   check a pack: hashes, sources, dates, staleness and the receiver's access

Nothing here writes to the Brain, opens a connection or logs note text. Audit lines carry note
ids (a short hash of the note's path) and sha256 fingerprints only. No link is followed from the
Brain or relay folder down (those folders included), only regular files are read, and every read
is capped before it starts. The real Brain's front matter
is not verified yet: these keys are the harness's contract, and an adapter maps others onto them.
"""
from __future__ import annotations

import datetime as dt
import errno
import json
import math
import os
import re
import secrets
import shlex
import stat
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import suite

MAX_NOTE_BYTES = 1_000_000
MAX_NOTES = 5000
MAX_PACK_NOTES = 200
MANIFEST_VERSION = 1
STALE_DAYS = 90
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
WORD_RE = re.compile(r"[a-z0-9]+")
LINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")
STOP = set("a about an and are as at be but by can could did do does for from has have how i if in into is "
           "it its of on or our say says should so that the their then there these this to was we what when "
           "where which who why will with would you your".split())


class Transient(Exception):
    """A file that is not there yet (a pack still syncing, a Brain not mounted). Worth a retry."""


# ---------------------------------------------------------------- notes


@dataclass
class Note:
    path: str                       # relative to the Brain, with forward slashes
    sha256: str
    title: str
    sources: list = field(default_factory=list)
    source_date: str = ""
    retrieved: str = ""
    access: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    links: list = field(default_factory=list)
    body: str = ""                  # never logged
    problems: list = field(default_factory=list)

    @property
    def id(self) -> str:
        return note_id(self.path)

    def meta(self) -> dict:
        return {"path": self.path, "sha256": self.sha256, "title": self.title, "sources": self.sources,
                "source_date": self.source_date, "retrieved": self.retrieved, "access": self.access}


def note_id(path: str) -> str:
    """A note's id in logs: a short hash of its path, so a file name never lands in an audit line."""
    return "n-" + suite.digest(path.encode())[:12]


def _scalar(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v.strip()


def _uncomment(v: str) -> str:
    """Cut a trailing `# comment` that sits outside quotes. As in YAML, `#` starts a comment only at the
    start or after a space, so `https://example.org/a#part` keeps its `#part`."""
    quote, escaped = None, False
    for i, ch in enumerate(v):
        if quote:
            if escaped:
                escaped = False
            elif quote == '"' and ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
        elif ch in "\"'" and (i == 0 or v[i - 1] in " \t[,"):
            quote = ch
        elif ch == "#" and (i == 0 or v[i - 1] in " \t"):
            return v[:i].rstrip()
    return v.rstrip()


def _split_items(inner: str) -> list:
    """Split an inline list on commas that sit outside quotes: `["a, b", c]` is two items."""
    items, cur, quote = [], "", None
    for ch in inner:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'" and not cur.strip():
            quote = ch
        elif ch == ",":
            items.append(cur)
            cur = ""
            continue
        cur += ch
    return items + [cur]


def _inline_list(v: str) -> list:
    inner = v.strip()[1:-1].strip()
    return [x for x in (_scalar(p) for p in _split_items(inner)) if x] if inner else []


def parse_front_matter(text: str) -> tuple[dict, str, list]:
    """(fields, body, problems). A small YAML subset: `key: value`, `key: [a, b]` and `- item` lists,
    with `# comments` on their own line or after a value. A leading byte-order mark is ignored."""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text, []
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() in ("---", "..."))
    except StopIteration:
        return {}, text, ["front matter never closes (no second ---)"]
    meta, problems, key = {}, [], None
    for n, raw in enumerate(lines[1:end], 2):
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        item = re.fullmatch(r"\s*-\s+(.*)", line)
        if item and key is not None and isinstance(meta.get(key), list):
            meta[key].append(_scalar(_uncomment(item.group(1))))
            continue
        kv = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)", line)
        if not kv:
            problems.append(f"front matter line {n} not understood")
            key = None
            continue
        key, value = kv.group(1).lower(), _uncomment(kv.group(2).strip())
        if value.startswith("[") and value.endswith("]"):
            meta[key] = _inline_list(value)
        elif value == "":
            meta[key] = []
        else:
            meta[key] = _scalar(value)
    return meta, "\n".join(lines[end + 1:]), problems


def _as_list(v) -> list:
    if v is None or v == "":
        return []
    return [str(x).strip() for x in (v if isinstance(v, list) else [v]) if str(x).strip()]


def _attachment(target: str) -> bool:
    """A link target with a file extension other than .md: an image, a PDF, an audio file."""
    ext = re.search(r"\.([A-Za-z0-9]{1,8})$", target.strip())
    return bool(ext) and ext.group(1).lower() != "md"


def _date(s: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(s)) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(s)) else None
    except ValueError:
        return None


def parse_note(rel: str, data: bytes) -> Note:
    text = data.decode("utf-8", errors="replace")
    meta, body, problems = parse_front_matter(text)
    title = meta.get("title") if isinstance(meta.get("title"), str) else ""
    if not title:
        h = re.search(r"^#\s+(.+)$", body, re.M)
        title = h.group(1).strip() if h else PurePosixPath(rel).stem
    links = []
    for m in LINK_RE.finditer(body):
        target = m.group(1).strip()
        if m.start() and body[m.start() - 1] == "!" and _attachment(target):
            continue                # ![[photo.png]] embeds a file; it is not a link to a note
        if target and target not in links:
            links.append(target)
    sd = meta.get("source_date", "")
    rd = meta.get("retrieved", "")
    return Note(path=rel, sha256=suite.digest(data), title=" ".join(title.split())[:200],
                sources=_as_list(meta.get("sources")),
                source_date=sd if isinstance(sd, str) else "", retrieved=rd if isinstance(rd, str) else "",
                access=_as_list(meta.get("access")), tags=_as_list(meta.get("tags")), links=links,
                body=body, problems=problems)


# ---------------------------------------------------------------- the Brain (read-only)


def brain_path(brain=None, acts: Path | None = None) -> Path:
    """The Brain folder: --brain, else suite.json's research_brain path."""
    p = Path(brain).expanduser() if brain else suite.component_path("research_brain", acts)
    if p is None:
        raise ValueError("No Research Brain given. Pass --brain PATH, or set research_brain's path in suite.json")
    if p.is_symlink():
        raise ValueError("The Brain path is a link. Point at the real folder")
    if not p.is_dir():
        raise Transient(f"Research Brain folder not found: {p}")
    return p


def _safe_rel(rel: str) -> str:
    p = PurePosixPath(str(rel).replace("\\", "/"))
    if not str(rel).strip() or p.is_absolute() or str(rel).startswith("~") or ".." in p.parts:
        raise ValueError("A note path is relative to the Brain, with no .. or absolute parts")
    if p.suffix.lower() != ".md":
        raise ValueError("Only Markdown notes (.md)")
    return str(p)


# Every file the harness reads from the Brain or a relay folder, and every file a pack writes, goes
# through the helpers below. They walk one folder at a time from a root with O_NOFOLLOW, so a link
# anywhere from the root down (the root included) is refused at the moment of opening, not checked
# first and followed later. A read opens the file once, without blocking (a FIFO can't hang it),
# confirms on the open file that it is a regular file under the size cap, and reads at most cap + 1
# bytes. Paths are never resolved through a link, so nothing outside the root is reached.

LINKED = "linked file or folder: not followed"
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _NOFOLLOW | _CLOEXEC
_READ_FLAGS = os.O_RDONLY | _NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | _CLOEXEC
_NEW_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _CLOEXEC


def _parts(rel: str) -> list[str]:
    """A relative path as folder and file names, refusing absolute paths, `..` and empty names."""
    rel = str(rel).replace("\\", "/")
    p = PurePosixPath(rel)
    parts = list(p.parts)
    if not rel.strip() or p.is_absolute() or rel == "~" or rel.startswith("~/") or not parts or ".." in parts:
        raise ValueError("path not allowed: relative, with no .. or absolute parts")
    return parts


def _why(dir_fd, name: str, exc: OSError) -> Exception:
    """Turn a failed open into the harness's own error, never echoing a file name."""
    if isinstance(exc, FileNotFoundError):
        return Transient("file not found")
    if exc.errno in (errno.ELOOP, errno.EMLINK, errno.ENOTDIR):
        try:
            if stat.S_ISLNK(os.stat(name, dir_fd=dir_fd, follow_symlinks=False).st_mode):
                return ValueError(LINKED)
        except OSError:
            pass
        return ValueError("not a regular file or folder")
    if exc.errno in (errno.ENXIO, errno.ENODEV, errno.EOPNOTSUPP, getattr(errno, "ENOTSUP", -1)):
        return ValueError("not a regular file")
    return OSError(exc.errno, exc.strerror)


def _sub(dir_fd: int, name: str, create: bool = False) -> int:
    """Open the folder `name` inside dir_fd, never through a link; with create, make it first if missing.
    The open after mkdir is the re-check: a link swapped in after mkdir is refused there."""
    if name in ("", ".", "..") or "/" in name:
        raise ValueError("path not allowed: relative, with no .. or absolute parts")
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=dir_fd)
    except FileNotFoundError as exc:
        if not create:
            raise _why(dir_fd, name, exc) from None
    except OSError as exc:
        raise _why(dir_fd, name, exc) from None
    try:
        os.mkdir(name, 0o755, dir_fd=dir_fd)
    except FileExistsError:
        pass
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=dir_fd)
    except OSError as exc:
        raise _why(dir_fd, name, exc) from None


def _descend(base_fd: int, parts, *, create: bool = False) -> int:
    """A new fd for base_fd/parts..., one real folder at a time."""
    fd = os.dup(base_fd)
    try:
        for part in parts:
            nfd = _sub(fd, part, create)
            os.close(fd)
            fd = nfd
    except BaseException:
        os.close(fd)
        raise
    return fd


def _open_root(root) -> int:
    """An fd for a root folder, which must itself be a real folder, not a link."""
    root = Path(root)
    try:
        return os.open(root, _DIR_FLAGS)
    except OSError as exc:
        raise _why(None, str(root), exc) from None


def _open_dir(root, parts=(), *, create: bool = False) -> int:
    rfd = _open_root(root)
    try:
        return _descend(rfd, parts, create=create)
    finally:
        os.close(rfd)


def _read_at(dir_fd: int, name: str, cap: int = MAX_NOTE_BYTES) -> bytes:
    """Read one regular file in dir_fd: opened once, never through a link, checked on the open file."""
    try:
        fd = os.open(name, _READ_FLAGS, dir_fd=dir_fd)
    except OSError as exc:
        raise _why(dir_fd, name, exc) from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("not a regular file")
        if st.st_size > cap:
            raise ValueError("file too large")
        chunks, left = [], cap + 1
        while left > 0:
            b = os.read(fd, min(left, 1 << 16))
            if not b:
                break
            chunks.append(b)
            left -= len(b)
        data = b"".join(chunks)
        if len(data) > cap:
            raise ValueError("file too large")
        return data
    finally:
        os.close(fd)


def _read_under(root, rel: str, cap: int = MAX_NOTE_BYTES) -> bytes:
    """Read root/rel without following a link anywhere from root down. Missing: Transient.
    A link, a FIFO, a socket or a file over `cap`: ValueError."""
    return _read_parts(root, _parts(rel), cap)


def _read_parts(root, parts: list, cap: int = MAX_NOTE_BYTES) -> bytes:
    """_read_under for names already split, as a folder walk found them."""
    if not parts or any(x in ("", ".", "..") or "/" in x for x in parts):
        raise ValueError("path not allowed")
    dfd = _open_dir(root, parts[:-1])
    try:
        return _read_at(dfd, parts[-1], cap)
    finally:
        os.close(dfd)


_read_inside = _read_under      # the older name


def _exists_at(dir_fd: int, name: str) -> bool:
    """Whether anything at all (a dangling link included) sits at dir_fd/name."""
    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def _create_at(dir_fd: int, name: str, data: bytes) -> None:
    """Create a new file in dir_fd. Never overwrites, never writes through a link."""
    fd = os.open(name, _NEW_FLAGS, 0o644, dir_fd=dir_fd)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def read_note(brain: Path, rel: str) -> Note:
    rel = _safe_rel(rel)
    return parse_note(rel, _read_under(brain, rel))


def _walk(brain: Path):
    """(relative path, size) for each regular, non-hidden file. Links, hidden folders (.obsidian, .trash),
    FIFOs, sockets and devices are skipped by lstat; nothing is opened here."""
    for dirpath, dirnames, filenames in os.walk(brain, followlinks=False):
        d = Path(dirpath)
        dirnames[:] = sorted(x for x in dirnames if not x.startswith(".") and not os.path.islink(d / x))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            try:
                st = os.lstat(d / name)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                yield (d / name).relative_to(brain).as_posix(), st.st_size, (d / name).relative_to(brain).parts


def _load(brain: Path) -> tuple[list, set]:
    """(notes, other files' paths) in the Brain."""
    notes, others = [], set()
    for rel, size, parts in _walk(brain):
        if not rel.lower().endswith(".md"):
            if len(others) < MAX_NOTES * 4:
                others.add(rel)
            continue
        if size > MAX_NOTE_BYTES:
            continue
        try:
            data = _read_parts(brain, list(parts))  # re-checked on the open file: still regular, no link
        except (Transient, ValueError, OSError):
            continue
        notes.append(parse_note(rel, data))
        if len(notes) >= MAX_NOTES:
            break
    return notes, others


def load_brain(brain: Path) -> list[Note]:
    """Every note, read-only. Hidden folders (.obsidian, .trash), links, files that aren't regular files
    (a FIFO or socket named *.md) and files over 1 MB are skipped."""
    return _load(brain)[0]


def flags(note: Note, *, today: dt.date | None = None, days: int = STALE_DAYS) -> list[str]:
    """What a reader should know before trusting the note. No content, only gaps."""
    today = today or dt.date.today()
    out = list(note.problems)
    urls = [s for s in note.sources if URL_RE.fullmatch(s)]
    if not urls:
        out.append("no source link")
    elif len(urls) < len(note.sources):
        out.append("a source is not a link")
    if not note.source_date:
        out.append("no source date")
    elif not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", note.source_date):
        out.append("source date not understood")
    got = _date(note.retrieved)
    if not note.retrieved:
        out.append("no retrieved date")
    elif not got:
        out.append("retrieved date not understood")
    elif (today - got).days > days:
        out.append(f"retrieved {note.retrieved}, {(today - got).days} days ago (over {days})")
    if not note.access:
        out.append("no access list: manager only")
    return out


def sourced(note: Note) -> bool:
    return any(URL_RE.fullmatch(s) for s in note.sources)


def index(brain: Path, *, today=None, days: int = STALE_DAYS, person: str = "", acts=None) -> list[dict]:
    notes, others = _load(brain)
    names = {PurePosixPath(n.path).stem.lower() for n in notes} | {n.path.lower()[:-3] for n in notes}
    # a link to an attachment that is in the Brain (report.pdf, img/photo.png) is not a broken note link
    names |= {o.lower() for o in others} | {PurePosixPath(o).name.lower() for o in others}
    rows = []
    for n in notes:
        if person and not suite.may_read(person, n.access, acts):
            continue
        f = flags(n, today=today, days=days)
        broken = [x for x in n.links if x.lower() not in names and x.lower().removesuffix(".md") not in names]
        if broken:
            f.append(f"{len(broken)} link(s) to a missing note")
        rows.append({**n.meta(), "id": n.id, "tags": n.tags, "links": len(n.links), "flags": f})
    return rows


# ---------------------------------------------------------------- retrieval


def _stem(w: str) -> str:
    """A light English suffix trim, so post, posts, posted and posting meet. The plural s goes first,
    so settings and setting (and listings, speeds, mornings) trim to the same word."""
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    if len(w) > 5 and w.endswith("ing"):
        return w[:-3]
    if len(w) > 4 and w.endswith("ed"):
        return w[:-2]
    return w


def tokens(text: str) -> list[str]:
    return [_stem(w) for w in WORD_RE.findall(text.lower()) if w not in STOP and len(w) > 1]


def _plain(text: str) -> str:
    text = LINK_RE.sub(lambda m: (m.group(2) or m.group(1)).strip(), text)
    return re.sub(r"[*_`>#]+", "", text)


def snippet(body: str, query: list[str], width: int = 200) -> str:
    best, score = "", -1
    lines = [x for x in body.splitlines() if not x.lstrip().startswith("#")] or body.splitlines()
    for line in _plain("\n".join(lines)).splitlines():
        line = " ".join(line.split())
        if not line:
            continue
        s = sum(1 for w in tokens(line) if w in query)
        if s > score:
            best, score = line, s
    if len(best) <= width:
        return best
    low = best.lower()
    at = min((low.find(w) for w in query if low.find(w) >= 0), default=0)
    start = max(0, at - width // 3)
    return ("..." if start else "") + best[start:start + width].strip() + "..."


def rank(notes: list[Note], query: str, limit: int = 5) -> list[tuple[float, Note]]:
    """Plain BM25 over title (twice), tags and body, among the notes given and nothing else."""
    q = list(dict.fromkeys(tokens(query)))
    if not q or not notes:
        return []
    docs = [tokens(f"{n.title} {n.title} {' '.join(n.tags)} {_plain(n.body)}") for n in notes]
    avg = sum(map(len, docs)) / len(docs) or 1.0
    df = {w: sum(1 for d in docs if w in d) for w in q}
    out = []
    for n, d in zip(notes, docs):
        s = 0.0
        for w in q:
            tf = d.count(w)
            if tf:
                idf = math.log(1 + (len(docs) - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * len(d) / avg))
        if s > 0:
            out.append((s, n))
    out.sort(key=lambda x: (-x[0], x[1].path))
    return out[:limit]


def _hit(n: Note, q: list[str], today, days) -> dict:
    return {**n.meta(), "id": n.id, "snippet": snippet(n.body, q),
            "flags": [f for f in flags(n, today=today, days=days) if not f.startswith("no access")]}


def ask(brain: Path, query: str, person: str, *, limit: int = 5, acts=None, today=None,
        days: int = STALE_DAYS) -> list[dict]:
    """Sourced notes this person may read, best first. Others are not ranked, counted or named."""
    readable = [n for n in load_brain(brain) if suite.may_read(person, n.access, acts) and sourced(n)]
    q = list(dict.fromkeys(tokens(query)))
    return [_hit(n, q, today, days) for _, n in rank(readable, query, max(1, min(int(limit), 20)))]


def agent_search(brain: Path, query: str, *, limit: int = 5, today=None, days: int = STALE_DAYS) -> list[dict]:
    """The agents' view: only notes labelled `agents` or `everyone`, and only sourced ones."""
    open_notes = [n for n in load_brain(brain)
                  if any(suite.is_everyone(a) or suite.norm(a) == suite.AGENTS for a in n.access) and sourced(n)]
    q = list(dict.fromkeys(tokens(query)))
    return [_hit(n, q, today, days) for _, n in rank(open_notes, query, max(1, min(int(limit), 10)))]


def cite(hits: list[dict]) -> str:
    """Citations an agent or a person can check: title, note, links, dates, then a short snippet."""
    if not hits:
        return "No sourced note matches. Say so; don't answer from memory."
    out = []
    for i, h in enumerate(hits, 1):
        warn = h["flags"]
        out.append(f"[{i}] {h['title']} ({h['path']})\n    sources: {', '.join(h['sources'])}\n"
                   f"    source date: {h['source_date'] or 'unknown'} · retrieved: {h['retrieved'] or 'unknown'}"
                   + (f"\n    check: {'; '.join(warn)}" if warn else "") + f"\n    \"{h['snippet']}\"")
    return "\n".join(out)


AGENT_TOOL = {"name": "search_research",
              "description": "Search the Research Brain's notes that are open to agents. Returns citations: title, "
                             "note, source links, source date and retrieved date, with a short snippet. Cite these "
                             "when you use them, say when a note is stale or undated, and never state a research "
                             "finding without one.",
              "input_schema": {"type": "object", "properties": {
                  "query": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["query"]}}


def brain_for(act) -> Path | None:
    """The act's suite Brain, if one is set and there. Never raises: a missing Brain just means no tool."""
    try:
        base = Path(act.root).parent if getattr(act, "root", None) else None
        p = suite.component_path("research_brain", base)
        return p if p and p.is_dir() and not p.is_symlink() else None
    except (ValueError, OSError):
        return None


def agent_tool_call(act, args: dict, *, actor: str) -> tuple[str, list[dict]]:
    """Run search_research for an agent and audit each note returned by id and sha256 only."""
    if not isinstance(args, dict) or set(args) - {"query", "limit"} or not isinstance(args.get("query"), str):
        raise ValueError("search_research takes a query and an optional limit")
    brain = brain_for(act)
    if brain is None:
        raise ValueError("No Research Brain is set in suite.json")
    hits = agent_search(brain, args["query"], limit=int(args.get("limit") or 5))
    base = Path(act.root).parent
    for h in hits:
        suite.audit("research.search", h["id"], actor=actor, acts=base, sha256=h["sha256"], detail="cited to agent")
    if not hits:
        suite.audit("research.search", "no-match", actor=actor, acts=base, ok=False, detail="no sourced note")
    return cite(hits), [{"id": h["id"], "sha256": h["sha256"]} for h in hits]


# ---------------------------------------------------------------- handoff packs


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _write_new(p: Path, data: bytes) -> None:
    """Create a file that must not exist yet. Never overwrites, and never writes through a link at `p`."""
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, _NEW_FLAGS, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _json_bytes(data) -> bytes:
    return (json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def _one_person(who) -> str:
    who = str(who or "").strip()
    if not suite.NAME_RE.fullmatch(who) or suite.norm(who) in suite.RESERVED_NAMES:
        raise ValueError("--to and --by each name one person, not everyone, agents or manager")
    return who


def _publish_card(inbox_fd: int, name: str, data: bytes) -> None:
    """Write the card to a hidden temp file in inbox/ (relay skips dotfiles), then put it in place in
    one step that never overwrites: a scanner never sees a half-written card."""
    final = f"{name}.json"
    tmp = f".{name}.json.{secrets.token_hex(6)}.tmp"
    try:
        _create_at(inbox_fd, tmp, data)
        try:
            os.link(tmp, final, src_dir_fd=inbox_fd, dst_dir_fd=inbox_fd)
        except FileExistsError:
            raise ValueError(f"{name} already exists. Nothing was overwritten; choose a new name") from None
        except (OSError, NotImplementedError):      # a file system (or OS) without hard links
            # Create the final name exclusively and write it: never overwrites. A scanner that catches it
            # half-written waits (relay's two-minute grace for a card that isn't valid JSON yet).
            try:
                _create_at(inbox_fd, final, data)
            except FileExistsError:
                raise ValueError(f"{name} already exists. Nothing was overwritten; choose a new name") from None
    finally:
        try:
            os.unlink(tmp, dir_fd=inbox_fd)
        except OSError:
            pass


NOT_YOURS = "not found, or not yours to share"


def pack(brain: Path, name: str, notes: list[str], *, to: str, by: str, relay: Path, copy: bool = False,
         acts=None, today: dt.date | None = None) -> dict:
    """Build packs/NAME/ (manifest.json, notes/ with --copy) and ONE card in relay/inbox/NAME.json.

    Nothing in the relay folder is written through a link: a link at packs/, packs/NAME, notes/ or any
    folder below is refused, and every file is created new. A note that is missing, a link, over 1 MB
    or not readable by `by` gets one answer ("not found, or not yours to share"), so a pack attempt
    can't be used to learn which notes exist. The card is written last, atomically."""
    if not suite.ID_RE.fullmatch(name or ""):
        raise ValueError("Pack name: 3-64 letters, digits, dot, dash or underscore")
    to, by = _one_person(to), _one_person(by)
    suite.check_audit(acts)            # a damaged trail stops the pack before anything is written
    relay = Path(relay).expanduser()
    try:
        inbox_fd = _open_dir(relay, ["inbox"])
    except (Transient, ValueError):
        raise ValueError(f"{relay} has no inbox/ folder, or it is a link. Set it up first with: "
                         f"python3 -m mimh relay init {shlex.quote(str(relay))}") from None
    try:
        return _pack(brain, name, notes, to, by, relay, inbox_fd, copy, acts, today)
    finally:
        os.close(inbox_fd)


def _pack(brain, name, notes, to, by, relay, inbox_fd, copy, acts, today) -> dict:
    exists = f"{name} already exists in {relay}. Nothing was overwritten; choose a new name"
    rels = list(dict.fromkeys(_safe_rel(n) for n in notes if str(n).strip()))
    if not rels or len(rels) > MAX_PACK_NOTES:
        raise ValueError(f"Give 1 to {MAX_PACK_NOTES} notes")
    if _exists_at(inbox_fd, f"{name}.json"):
        raise ValueError(exists)
    try:
        packs_fd = _open_dir(relay, ["packs"])
    except Transient:
        packs_fd = None
    except ValueError:
        raise ValueError(f"packs/ in {relay} is a link or not a folder: not followed. Nothing was written") from None
    if packs_fd is not None:
        try:
            if _exists_at(packs_fd, name):
                raise ValueError(exists)
        finally:
            os.close(packs_fd)
    picked = []
    for rel in rels:
        try:
            data = _read_under(brain, rel)
        except (Transient, ValueError, OSError):
            raise ValueError(f"{rel}: {NOT_YOURS}") from None
        n = parse_note(rel, data)
        if not suite.may_read(by, n.access, acts):
            raise ValueError(f"{rel}: {NOT_YOURS}")
        if not suite.may_read(to, n.access, acts):
            raise ValueError(f"{to} may not read {rel}. Leave it out, or change its access in the Brain")
        picked.append((n, data))
    manifest = {"v": MANIFEST_VERSION, "id": name, "created": _now(), "by": by, "to": to, "copied": bool(copy),
                "notes": [n.meta() for n, _ in picked]}
    body = _json_bytes(manifest)
    sha = suite.digest(body)
    step = f"{to} verifies it: python3 -m mimh research verify inbox/{name}.json --as {shlex.quote(to)}"
    if len(step) > 200:
        step = f"Verify it: python3 -m mimh research verify inbox/{name}.json"
    card = {"v": suite.CARD_VERSION, "id": name, "kind": "research_handoff", "status": "queued",
            "title": f"Research pack {name}: {len(picked)} note(s) for {to}", "owner": by, "from": by, "to": to,
            "access": [by] + ([to] if suite.norm(to) != suite.norm(by) else []),
            "date": (today or dt.date.today()).isoformat(),
            "next_step": step, "created": manifest["created"],
            "payload": {"path": f"packs/{name}/manifest.json", "sha256": sha}}
    problems = suite.validate_card(card)
    if problems:
        raise ValueError("; ".join(problems))
    try:
        packs_fd = _open_dir(relay, ["packs"], create=True)
    except (Transient, ValueError):
        raise ValueError(f"packs/ in {relay} is a link or not a folder: not followed. Nothing was written") from None
    try:
        try:
            os.mkdir(name, 0o755, dir_fd=packs_fd)       # new, or refused: never a folder someone planted
        except FileExistsError:
            raise ValueError(exists) from None
        folder_fd = _descend(packs_fd, [name])
    finally:
        os.close(packs_fd)
    try:
        if copy:
            for n, data in picked:
                parts = _parts(n.path)
                dfd = _descend(folder_fd, ["notes", *parts[:-1]], create=True)
                try:
                    _create_at(dfd, parts[-1], data)
                finally:
                    os.close(dfd)
        _create_at(folder_fd, "manifest.json", body)
    finally:
        os.close(folder_fd)
    _publish_card(inbox_fd, name, _json_bytes(card))      # last: a card never points at a half-written pack
    suite.audit("research.pack", name, actor=by, acts=acts, sha256=sha,
                detail=f"{len(picked)} notes for {to}" + (", copied" if copy else ""))
    folder, card_path = relay / "packs" / name, relay / "inbox" / f"{name}.json"
    return {"id": name, "manifest": str(folder / "manifest.json"), "card": str(card_path),
            "sha256": sha, "notes": len(picked), "copied": bool(copy)}


# ---------------------------------------------------------------- verify


NOTE_FIELDS = ("path", "sha256", "title", "sources", "source_date", "retrieved", "access")


NOT_READABLE = "not found, or the receiver may not read this note"
GONE_FROM_BRAIN = "not in the Brain now, or the receiver may not read it there"


def _text(v) -> bool:
    return isinstance(v, str)


def _check_manifest(m) -> list[str]:
    """Problems with a manifest's shape, or []. Every field has the type pack writes, so a hand-edited
    manifest (a number for `to`, a list for a path) fails cleanly instead of crashing a scan."""
    if not isinstance(m, dict):
        return ["manifest is not an object"]
    out = []
    if m.get("v") != MANIFEST_VERSION or isinstance(m.get("v"), bool):
        out.append(f"manifest v must be {MANIFEST_VERSION}")
    if not _text(m.get("id")) or not suite.ID_RE.fullmatch(m["id"]):
        out.append("manifest id not valid")
    for k in ("by", "to"):
        v = m.get(k)
        if not _text(v) or not suite.NAME_RE.fullmatch(v) or suite.norm(v) in suite.RESERVED_NAMES:
            out.append(f"manifest {k} not a name")
    if "created" in m and not _text(m["created"]):
        out.append("manifest created is not text")
    if "copied" in m and not isinstance(m["copied"], bool):
        out.append("manifest copied is not true or false")
    notes = m.get("notes")
    if not isinstance(notes, list) or not 1 <= len(notes) <= MAX_PACK_NOTES:
        return out + ["manifest lists no notes"]
    for i, e in enumerate(notes, 1):
        if not isinstance(e, dict) or set(e) != set(NOTE_FIELDS):
            out.append(f"note {i}: entry needs exactly {', '.join(NOTE_FIELDS)}")
            continue
        if not all(_text(e[k]) for k in ("path", "sha256", "title", "source_date", "retrieved")):
            out.append(f"note {i}: path, sha256, title and dates are text")
            continue
        try:
            _safe_rel(e["path"])
        except ValueError:
            out.append(f"note {i}: path not allowed")
        if not suite.SHA_RE.fullmatch(e["sha256"]):
            out.append(f"note {i}: sha256 not valid")
        if not all(isinstance(e[k], list) and all(_text(x) for x in e[k]) for k in ("sources", "access")):
            out.append(f"note {i}: sources and access are lists of text")
    return out


def _fail(person: str, problems: list, transient: bool = False) -> dict:
    return {"status": "failed", "pack": "", "manifest_sha256": "", "notes": [], "problems": list(problems),
            "warnings": [], "transient": transient, "person": person, "to": "", "checked_for": []}


def _verify(root: Path, manifest_rel: str, person: str, *, brain: Path | None = None, expected_sha: str = "",
            receiver: str = "", acts=None, today: dt.date | None = None, days: int = STALE_DAYS) -> dict:
    """Check the manifest at root/manifest_rel and its notes. Nothing under `root` (root included) is
    read through a link; copies are looked for in <manifest's folder>/notes/."""
    res = _fail(person, [])
    try:
        parts = _parts(manifest_rel)
    except ValueError as exc:
        res["problems"].append(f"manifest {exc}")
        return res
    try:
        dfd = _open_dir(root, parts[:-1])
        try:
            raw = _read_at(dfd, parts[-1], MAX_NOTE_BYTES)
        finally:
            os.close(dfd)
    except Transient:
        res["problems"].append("manifest not found yet")
        res["transient"] = True
        return res
    except ValueError as exc:
        res["problems"].append("manifest is a link: not followed" if str(exc) == LINKED else f"manifest: {exc}")
        return res
    sha = suite.digest(raw)
    res["manifest_sha256"] = sha
    if expected_sha and sha != expected_sha:
        res["problems"].append("manifest sha256 does not match the card")
        return res
    try:
        m = json.loads(raw)
    except ValueError:
        res["problems"].append("manifest is not JSON")
        return res
    bad = _check_manifest(m)
    if bad:
        res["problems"] += bad
        return res
    res["pack"], res["to"] = m["id"], m["to"]
    # Access is checked for everyone named here, and all of them must be allowed: the person verifying,
    # the pack's addressee, and an optional receiver (a relay scan passes the card's `to`).
    who = []
    for w in (person, m["to"], receiver):
        if w and suite.norm(w) not in {suite.norm(x) for x in who}:
            who.append(w)
    res["checked_for"] = who
    allowed = lambda access: all(suite.may_read(w, access, acts) for w in who)  # noqa: E731
    warnings = []
    if suite.norm(m["to"]) != suite.norm(person):
        warnings.append(f"pack is addressed to {m['to']}, checked as {person}")
    copies = parts[:-1] + ["notes"]
    today = today or dt.date.today()
    brain_trouble = ""                  # about the whole Brain folder, never about one note
    if brain is not None:
        try:
            os.close(_open_root(brain))
        except Transient:
            brain_trouble = "no copy in the pack, and the Brain folder isn't there yet"
        except (ValueError, OSError):
            brain_trouble = "the Brain folder is a link or can't be opened: not followed"
    missing = permanent = 0
    for i, e in enumerate(m["notes"], 1):
        row = {"n": i, "path": e["path"], "title": e["title"], "sha256": e["sha256"], "status": "ok", "reasons": []}
        res["notes"].append(row)
        # 1. What the manifest says about access, before any file is opened. A note the verifying
        #    person may not read is not named, and nothing about its file is reported.
        if not allowed(e["access"]):
            row.update(status="failed", reasons=[NOT_READABLE])
            if not suite.may_read(person, e["access"], acts):
                row.update(path="", title="", sha256="")
            permanent += 1
            continue
        # 2. The pack's copy, or else the Brain.
        data, where = None, ""
        try:
            data, where = _read_under(root, "/".join(copies + [e["path"]])), "copy"
        except Transient:
            pass
        except (ValueError, OSError) as exc:
            row.update(status="failed", reasons=[f"copy: {exc}"[:80]])
            permanent += 1
            continue
        if data is None:
            if brain is None or brain_trouble.startswith("no copy"):
                row.update(status="failed", reasons=[brain_trouble or "no copy in the pack and no Brain to check against"])
                missing += 1
                continue
            if brain_trouble:
                row.update(status="failed", reasons=[brain_trouble])
                permanent += 1
                continue
            try:
                data, where = _read_under(brain, e["path"]), "Brain"
            except (Transient, ValueError, OSError):
                # Missing, a link, or unreadable: the same answer as a note the receiver may not read,
                # so a made-up manifest can't be used to find out what the Brain holds.
                row.update(status="failed", reasons=[NOT_READABLE])
                permanent += 1
                continue
        # 3. The note's own access list, before its hash is compared or reported.
        n = parse_note(e["path"], data)
        if not allowed(n.access):
            row.update(status="failed", reasons=[NOT_READABLE])
            permanent += 1
            continue
        row["checked_from"] = where
        if suite.digest(data) != e["sha256"]:
            row.update(status="failed", reasons=[f"sha256 does not match ({where}): changed since it was packed"])
            permanent += 1
            continue
        if n.meta() != {k: e[k] for k in NOTE_FIELDS}:
            row.update(status="failed", reasons=["manifest fields differ from the note"])
            permanent += 1
            continue
        w = [f for f in flags(n, today=today, days=days)
             if f.startswith(("no source", "a source", "source date", "retrieved", "no retrieved"))]
        # 4. A copy matches the manifest. With a Brain at hand, say if the Brain's note has moved on.
        if where == "copy" and brain is not None and not brain_trouble:
            try:
                cur = _read_under(brain, e["path"])
                current = cur if allowed(parse_note(e["path"], cur).access) else None
            except (Transient, ValueError, OSError):
                current = None
            if current is None:
                w.append(GONE_FROM_BRAIN)
            elif suite.digest(current) != e["sha256"]:
                w.append("changed in the Brain since packing")
        if w:
            row.update(status="warning", reasons=w)
    res["warnings"] = warnings
    if permanent:
        res["status"] = "failed"
    elif missing:
        res["status"], res["transient"] = "failed", True
    elif warnings or any(r["status"] == "warning" for r in res["notes"]):
        res["status"] = "verified with warnings"
    else:
        res["status"] = "verified"
    return res


def verify_manifest(manifest_path: Path, person: str, *, brain: Path | None = None, expected_sha: str = "",
                    receiver: str = "", acts=None, today: dt.date | None = None, days: int = STALE_DAYS) -> dict:
    """Check a pack. Result: verified, verified with warnings, or failed, with per-note reasons.

    Access: every note must be readable by `person` (who is verifying), by the manifest's `to` (the
    pack's addressee) and, if given, by `receiver`. All of them, so a manager's scan of a pack addressed
    to a coworker still fails a note the coworker may not read. Access is checked before anything about
    a note's file is reported: a note that is missing from the Brain, or that one of them may not read,
    gets the same reason ("not found, or the receiver may not read this note"), and a note the verifying
    person may not read is not named. With copies and a Brain, a copy that matches the manifest but not
    the Brain's current note is a warning ("changed in the Brain since packing").

    `transient` is True when the only trouble is a file that isn't there yet; a retry may pass.
    No link is followed from the manifest's folder down, the folder itself included."""
    manifest_path = Path(manifest_path)
    return _verify(manifest_path.parent, manifest_path.name, person, brain=brain, expected_sha=expected_sha,
                   receiver=receiver, acts=acts, today=today, days=days)


def verify_card(card: dict, relay: Path, person: str, *, receiver: str = "", **kw) -> dict:
    """A research_handoff card: find its manifest inside the relay folder and check it against the card.

    `person` is who is verifying; `receiver` is checked too (a relay scan passes the card's `to`). The
    card's `to`, when set, must name the same person as the manifest's `to`. No link is followed from
    the relay folder down, the relay folder itself included. See verify_manifest for the access rule."""
    problems = suite.validate_card(card)
    if not problems and card.get("kind") != "research_handoff":
        problems = ["not a research handoff card"]
    if problems:
        return _fail(person, problems)
    res = _verify(Path(relay), card["payload"]["path"], person, expected_sha=card["payload"]["sha256"],
                  receiver=receiver, **kw)
    if res["pack"] and res["pack"] != card["id"]:
        res["problems"].append("manifest id differs from the card id")
        res["status"], res["transient"] = "failed", False
    if res["to"] and card.get("to") and suite.norm(card["to"]) != suite.norm(res["to"]):
        res["problems"].append("the card and its pack name different receivers")
        res["status"], res["transient"] = "failed", False
    return res


def summary(res: dict) -> str:
    """One short line about a verify result: counts and reasons, never titles or text."""
    n = res.get("notes", [])
    bits = [f"{len(n)} note(s)"]
    for s in ("failed", "warning"):
        k = sum(1 for r in n if r["status"] == s)
        if k:
            bits.append(f"{k} {s}")
    if res.get("problems"):
        bits.append(res["problems"][0][:60])
    return f"{res['status']}: " + ", ".join(bits)


def verify_path(path: Path, person: str, *, relay: Path | None = None, receiver: str = "", **kw) -> dict:
    """A manifest or a research_handoff card, from the command line."""
    path = Path(path).expanduser()
    try:
        raw = _read_under(path.parent, path.name)
    except Transient:
        raise ValueError(f"{path}: not found") from None
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise ValueError(f"{path}: not JSON") from None
    if isinstance(data, dict) and data.get("kind") == "research_handoff":
        root = Path(relay).expanduser() if relay else (path.parent.parent if path.parent.name == "inbox" else None)
        if root is None:
            raise ValueError("Pass --relay PATH: the card is not in a relay inbox/ folder")
        return verify_card(data, root, person, receiver=receiver, **kw)
    return verify_manifest(path, person, receiver=receiver, **kw)


# ---------------------------------------------------------------- command line


def _relay_from_suite() -> Path:
    p = suite.component_path("agent_relay")
    if p is None:
        raise ValueError("Pass --out PATH, or set agent_relay's path in suite.json (python3 -m mimh setup)")
    return p


def _warn_unknown(*names) -> None:
    """A warning on stderr for each --as/--by/--to name that isn't in suite.json. Not a refusal: such a
    name sees only notes marked everyone."""
    seen = set()
    for name in names:
        if name and suite.norm(name) not in seen:
            seen.add(suite.norm(name))
            note = suite.unknown_person_note(str(name).strip())
            if note:
                print(f"warning: {note}", file=sys.stderr)


def register(sub):
    rp = sub.add_parser("research", help="the Research Brain, read-only: index, ask, pack, verify")
    rs = rp.add_subparsers(dest="research_cmd", required=True)
    today_help = "YYYY-MM-DD to check as of that day (for repeatable checks)"

    def common(p, person=False, required=False):
        p.add_argument("--brain", help="the Brain folder (default: research_brain in suite.json)")
        p.add_argument("--days", type=int, default=STALE_DAYS, help="a read older than this is stale")
        p.add_argument("--today", help=today_help)
        p.add_argument("--json", action="store_true")
        if person:
            p.add_argument("--as", dest="person", required=required, help="who is asking (a name in suite.json)")

    ix = rs.add_parser("index", help="every note with sources, dates and access; gaps and stale reads flagged")
    common(ix, person=True)
    ak = rs.add_parser("ask", help="sourced notes for one person, best first")
    ak.add_argument("query")
    ak.add_argument("--limit", type=int, default=5)
    common(ak, person=True, required=True)
    pk = rs.add_parser("pack", help="a verifiable handoff: pack folder plus one card in a relay inbox")
    pk.add_argument("name")
    pk.add_argument("--notes", required=True, help="comma-separated paths relative to the Brain")
    pk.add_argument("--to", required=True)
    pk.add_argument("--by", required=True)
    pk.add_argument("--out", help="the relay folder (with inbox/); default: agent_relay's path in suite.json")
    pk.add_argument("--copy", action="store_true", help="copy the notes so a coworker without the Brain can verify")
    pk.add_argument("--brain")
    vf = rs.add_parser("verify", help="check a pack's manifest or its card")
    vf.add_argument("path")
    vf.add_argument("--relay", help="the relay folder, if the card is not in its inbox/")
    common(vf, person=True, required=True)


def _today(a) -> dt.date | None:
    if not getattr(a, "today", None):
        return None
    d = _date(a.today)
    if not d:
        raise ValueError("--today: YYYY-MM-DD")
    return d


def run(a) -> int:
    cmd = a.research_cmd
    _warn_unknown(*(getattr(a, k, None) for k in ("person", "by", "to")))
    if cmd == "pack":
        brain = brain_path(a.brain)
        out = pack(brain, a.name, a.notes.split(","), to=a.to, by=a.by, relay=Path(a.out) if a.out else _relay_from_suite(), copy=a.copy)
        print(f"pack {out['id']}: {out['notes']} note(s){' copied' if out['copied'] else ''}\n"
              f"  manifest {out['manifest']}\n  sha256   {out['sha256']}\n  card     {out['card']}\n"
              f"Nothing was sent. {a.to.strip()} checks it with: python3 -m mimh research verify "
              f"{shlex.quote(out['card'])} --as {shlex.quote(a.to.strip())}")
        return 0
    if cmd == "verify":
        brain = None
        if a.brain or suite.component_path("research_brain"):
            try:
                brain = brain_path(a.brain)
            except Transient:
                brain = None
        res = verify_path(Path(a.path), a.person, relay=Path(a.relay) if a.relay else None, brain=brain,
                          today=_today(a), days=a.days)
        suite.audit("research.verify", res["pack"] or "unknown-pack", actor=a.person,
                    ok=res["status"] != "failed", sha256=res["manifest_sha256"], detail=summary(res))
        if a.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"{res['status'].upper()} · pack {res['pack'] or '?'} · checked as {a.person}")
            for p in res["problems"]:
                print(f"  ! {p}")
            for w in res["warnings"]:
                print(f"  ~ {w}")
            for r in res["notes"]:
                label = r["path"] or f"note {r['n']} (not shown)"
                print(f"  {r['status']:<7} {label}" + (f": {'; '.join(r['reasons'])}" if r["reasons"] else ""))
            if res.get("transient"):
                print("  A file is not there yet. Try again once the pack has finished copying.")
        return 0 if res["status"] != "failed" else 2
    brain = brain_path(a.brain)
    if cmd == "index":
        rows = index(brain, today=_today(a), days=a.days, person=a.person or "")
        if a.json:
            print(json.dumps(rows, indent=2))
            return 0
        for r in rows:
            print(f"{r['path']}  ·  {r['title']}\n    sources {len(r['sources'])} · source date "
                  f"{r['source_date'] or '-'} · retrieved {r['retrieved'] or '-'} · access "
                  f"{', '.join(r['access']) or 'manager only'}" + (f"\n    FLAG {'; '.join(r['flags'])}" if r["flags"] else ""))
        flagged = sum(1 for r in rows if r["flags"])
        print(f"{len(rows)} notes, {flagged} flagged")
        return 0
    if cmd == "ask":
        hits = ask(brain, a.query, a.person, limit=a.limit, today=_today(a), days=a.days)
        print(json.dumps(hits, indent=2) if a.json else (cite(hits) if hits else "no sourced note"))
        return 0
    raise ValueError(f"unknown research command {cmd}")


# ---------------------------------------------------------------- control room and evals


def control_status(acts: Path | None = None) -> dict:
    """Counts for the control room: how many notes, how many need a source, a date or a fresh read.
    Never titles, paths or text."""
    try:
        brain = brain_path(None, acts)
    except Transient:
        return {"brain": "folder missing"}
    except ValueError:
        return {"brain": "not set"}
    rows = index(brain, acts=acts)
    count = lambda word: sum(1 for r in rows if any(word in f for f in r["flags"]))  # noqa: E731
    # manager only: no access list, or one that names only the manager role
    only_manager = sum(1 for r in rows if all(suite.norm(x) == suite.MANAGER for x in r["access"]))
    return {"brain": "set", "notes": len(rows), "no source link": count("no source link"),
            "no source date": count("no source date"), "stale reads": count("days ago"),
            "broken links": count("missing note"), "manager only": only_manager}


_EVAL_NOTES = {
    "open.md": "---\ntitle: Open note\nsources: [https://example.org/a]\nsource_date: 2026-01-01\n"
               "retrieved: {today}\naccess: [everyone]\n---\nPosting windows matter.\n",
    "team.md": "---\ntitle: Team note\nsources: [https://example.org/b]\nsource_date: 2026-01-01\n"
               "retrieved: {today}\naccess: [research]\n---\nCaption length matters.\n",
    "private.md": "---\ntitle: Private note\nsources: [https://example.org/c]\nsource_date: 2026-01-01\n"
                  "retrieved: {today}\naccess: [manager]\n---\nPosting budget is private.\n",
    "unsourced.md": "---\ntitle: Unsourced note\naccess: [everyone]\n---\nPosting rumours.\n",
}


def eval_fixture(root: Path) -> dict:
    """A throwaway Brain, relay folder and roster under `root`, for `mimh eval` and the tests."""
    today = dt.date.today().isoformat()
    brain, relay, acts = root / "brain", root / "relay", root / "acts"
    brain.mkdir(parents=True)
    for name, text in _EVAL_NOTES.items():
        (brain / name).write_text(text.replace("{today}", today), encoding="utf-8")
    for sub in ("inbox", "outbox"):
        (relay / sub).mkdir(parents=True)
    acts.mkdir()
    suite.save_config({"v": 1, "components": {}, "modules": [],
                       "people": {"Dana": {"roles": ["manager", "research"]}, "Sam": {"roles": ["research"]},
                                  "Lee": {"roles": ["coworker"]}}}, acts)
    return {"brain": brain, "relay": relay, "acts": acts}


def eval_checks(acts: Path | None = None) -> list[dict]:
    """Offline checks on made-up notes in a temporary folder. The real Brain is never read."""
    import tempfile
    out = []

    def check(name, ok, detail=""):
        out.append({"name": name, "ok": bool(ok), "detail": detail})

    with tempfile.TemporaryDirectory(prefix="mimh-eval-research-") as tmp:
        fx = eval_fixture(Path(tmp))
        brain, relay, a = fx["brain"], fx["relay"], fx["acts"]
        hits = {h["path"] for h in ask(brain, "posting", "Lee", acts=a)}
        check("a coworker sees only notes open to them", hits == {"open.md"}, f"{len(hits)} note(s) found")
        hits = {h["path"] for h in agent_search(brain, "posting")}
        check("agents see only sourced notes marked for agents or everyone", hits == {"open.md"},
              f"{len(hits)} note(s) found")
        try:
            pack(brain, "eval-refused", ["private.md"], to="Sam", by="Dana", relay=relay, acts=a)
            refused = False
        except ValueError:
            refused = True
        check("a pack refuses a note the receiver may not read", refused)
        pack(brain, "eval-pack", ["open.md", "team.md"], to="Sam", by="Dana", relay=relay, copy=True, acts=a)
        res = verify_path(relay / "inbox" / "eval-pack.json", "Sam", acts=a)
        check("the receiver verifies an untouched pack", res["status"].startswith("verified"), res["status"])
        copied = relay / "packs" / "eval-pack" / "notes" / "team.md"
        copied.write_text(copied.read_text(encoding="utf-8") + "Changed after packing.\n", encoding="utf-8")
        res = verify_path(relay / "inbox" / "eval-pack.json", "Sam", acts=a)
        check("an edited note fails verification", res["status"] == "failed", res["status"])
    return out
