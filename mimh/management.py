"""Human-only CLI for the private management journal. Shared by the local editor."""
from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

from .boards import cashflow, deal_board, goal_board, receivables
from .forms import KINDS, SCHEMAS
from .ticket_review import reviewed_tour
from .records import IMMUTABLE, change_file, history, local_day, read, record

VIEWS = {"deals", "money", "cash", "tour", "goals", "rights", "tasks", "expenses", "mutes", "workflows", "all"}
COMMANDS = {"record", "apply", "history", "book", "catalog"}
MAX_FILE_BYTES = 5_000_000


def register(sub):
    log = sub.add_parser("record", help="enter or correct one management record. See record <kind> --help")
    kinds = log.add_subparsers(dest="record_type", required=True)
    for kind, fields in SCHEMAS.items():
        if kind == "confirmation":
            continue  # show resolve binds the choice to the reports the manager inspected
        p = kinds.add_parser(kind, help=KINDS[kind])
        identity = p.add_mutually_exclusive_group()
        identity.add_argument("--id", help="ID for a new record. Generated if omitted.")
        if kind not in IMMUTABLE:
            identity.add_argument("--update", metavar="ID", help="edit by ID, keeping unspecified fields")
        for name, f in fields.items():
            opts = f.options or None
            label = f.label + (" (required on creation)" if f.required and not f.default else "")
            if f.hint:
                label += " · " + f.hint
            p.add_argument("--" + name.replace("_", "-"), dest="field_" + name, choices=opts,
                           default=None, required=name == "evidence", help=label)
        p.add_argument("--by", default="local operator", help="who made this entry")
        p.add_argument("--preview", action="store_true")
    p = sub.add_parser("apply", help="validate an offline changes file. Only --commit writes it")
    p.add_argument("file")
    p.add_argument("--commit", action="store_true")
    p.add_argument("--by", default="local operator")
    p = sub.add_parser("history", help="private journal history, newest first")
    p.add_argument("id", nargs="?")
    p.add_argument("--limit", type=int, default=50)
    p = sub.add_parser("book", help="management views as local JSON")
    p.add_argument("view", nargs="?", choices=sorted(VIEWS), default="all")
    p = sub.add_parser("catalog", help="preview pending rights checks from a catalog CSV")
    p.add_argument("file")
    p.add_argument("--checks", required=True, help="comma-separated: splits,master,publishing,sample,pro,mlc,soundexchange")
    p.add_argument("--owner", required=True)
    p.add_argument("--due", required=True, help="YYYY-MM-DD")
    p.add_argument("--by", default="local operator")
    p.add_argument("--commit", action="store_true", help="create pending checks only")


def load_file(path):
    p = Path(path).expanduser()
    if not p.is_file() or p.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Select a file of at most 5 MB")
    return p.read_text(encoding="utf-8-sig")


def _unique(obj):
    result = {}
    for k, v in obj:
        if k in result:
            raise ValueError(f"Duplicate key {k!r}")
        result[k] = v
    return result


def json_file(path):
    return json.loads(load_file(path), object_pairs_hook=_unique)


def catalog(act, path, checks, owner, due, *, by, commit=False):
    """Never infer ownership or a registration from the presence or absence of a match."""
    from .desks import metacheck
    text = load_file(path)
    result = metacheck(text)
    if result["blocks"]:
        raise ValueError(f"Resolve {result['blocks']} catalog block(s) with mimh metacheck before importing")
    checks = list(dict.fromkeys(x.strip().lower() for x in checks.split(",")))
    options = SCHEMAS["right"]["check"].options
    if any(x not in options for x in checks):
        raise ValueError(f"Choose checks from {', '.join(options)}")
    b = read(act)
    changes = []
    tracked = {(r["isrc"], r["check"]) for r in b.all("right")}
    from .royalties import catalog_rows
    for i,row in catalog_rows(act,text):
        isrc = re.sub(r"[\s-]", "", row["isrc"].upper())
        for check in checks:
            if (isrc, check) in tracked:
                continue
            changes.append({"kind": "right", "id": f"{isrc.lower()}-{check}", "set": {
                "isrc": isrc, "name": row["title"], "iswc": row.get("iswc", ""), "check": check,
                "owner": owner, "due": due, "stage": "review", "evidence": f"{Path(path).name} row {i}"}})
    out = {"saved": False, "results": []}
    if changes:
        out = record(act, changes, by=by, expected=b.revision, preview=not commit)
    return {**out, "catalog": result, "new_checks": len(changes),
            "existing": result["songs"] * len(checks) - len(changes)}


def view(act, which):
    b = read(act)
    today = local_day(act)
    loaders = {"deals": lambda: deal_board(b,today), "money": lambda: receivables(b,today),
               "cash": lambda: cashflow(b,today), "tour": lambda: reviewed_tour(b,today),
               "goals": lambda: goal_board(b,today), "rights": lambda: b.all("right"),
               "tasks": lambda: b.all("task"), "expenses": lambda: b.all("expense")}
    if which in ("all","workflows"):
        from .workflows import boards
        loaders["workflows"] = lambda: boards(b,today)
    if which in ("all", "mutes"):
        import time
        from .post_mutes import reviews
        from .sources import load
        loaders["mutes"] = lambda: reviews(act, load(act.home), time.time())
    return {"act": act.slug, "as_of": today.isoformat(), "revision": b.revision,
            **{k: loader() for k, loader in loaders.items() if which in (k, "all")}}


def render(data):
    def decimal(v):
        if isinstance(v, Decimal):
            return str(v)
        raise TypeError(type(v).__name__)
    return json.dumps(data, default=decimal, ensure_ascii=False, indent=2, allow_nan=False)


def run(act, a):
    if a.cmd == "record":
        fields = {k[6:]:v for k,v in vars(a).items() if k.startswith("field_") and v is not None}
        edit = getattr(a, "update", None)
        change = {"kind": a.record_type, "set": fields, "edit": edit is not None}
        if edit is not None or a.id is not None:
            change["id"] = edit if edit is not None else a.id
        data = record(act, [change], by=a.by, preview=a.preview)
    elif a.cmd == "history":
        data = history(act, a.id, a.limit)
    elif a.cmd == "book":
        data = view(act, a.view)
    elif a.cmd == "apply":
        data = change_file(act, json_file(a.file), by=a.by, commit=a.commit)
    elif a.cmd == "catalog":
        data = catalog(act, a.file, a.checks, a.owner, a.due, by=a.by, commit=a.commit)
    else:
        raise ValueError("No matching management command")
    print(render(data))
    return 0
