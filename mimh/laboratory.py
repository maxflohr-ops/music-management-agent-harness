"""Private creative experiments. Local queue and outcome imports never touch a device or a sender."""
from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

METRICS = ("streams", "saves", "follows")
COUNTS = ("views",) + METRICS
MAX_AGE = 7


def schemas(Field, choice):
    return {
        "experiment": {
            "name": Field("Experiment", required=True),
            "hypothesis": Field("What might change and why?", "textarea", True),
            "owner": Field("Owner", required=True),
            "due": Field("Review on", "date", True),
            "stage": choice("Stage", "planning active closed", "planning", required=True),
            "metric": choice("Primary outcome", " ".join(METRICS), "streams", required=True),
            "minimum": Field("Minimum views per cut", "count", True, "100"),
            "goal": Field("Campaign", "ref:goal"),
            "learning": Field("What to repeat, change or stop", "textarea",
                              hint="Record a lesson before closing the experiment."),
        },
        "variant": {
            "experiment": Field("Experiment", "ref:experiment", True),
            "name": Field("Cut or queue variant", required=True),
            "hook": Field("Opening hook", "textarea"),
            "asset": Field("Media SHA-256", hint="Optional file fingerprint from the review queue."),
            "stage": choice("Stage", "review measured excluded", "review", required=True,
                            hint="Review only. No posting or scheduling permission."),
            "channel": Field("Channel"),
            "start": Field("Window starts", "date"),
            "date": Field("Through", "date"),
            "views": Field("Views", "count"),
            "streams": Field("Streams", "count", hint="Use only results linked to this cut. Leave unknowns blank."),
            "saves": Field("Saves", "count"),
            "follows": Field("New followers", "count"),
        },
    }


def validate(book, kind, row, old, today_iso):
    if kind == "experiment":
        if int(row["minimum"]) < 1:
            raise ValueError("Set a positive minimum view count")
        if row["stage"] == "closed" and not row["learning"]:
            raise ValueError("Record a lesson before closing an experiment")
        if old and any(old[k] != row[k] for k in ("goal", "metric", "hypothesis", "minimum")):
            if any(x["experiment"] == row["id"] and x["views"] for x in book.all("variant")):
                raise ValueError("Start a new experiment to change the basis of existing results")
    elif kind == "variant":
        exp = book.get("experiment", row["experiment"])
        if exp["stage"] == "closed":
            raise ValueError("Reopen the experiment before editing a cut")
        if old and old["experiment"] != row["experiment"]:
            raise ValueError("A cut cannot move between experiments")
        row["asset"] = row["asset"].lower()
        if row["asset"] and not re.fullmatch(r"[0-9a-f]{64}", row["asset"]):
            raise ValueError("Expected a SHA-256 media fingerprint")
        if old.get("asset") and old["asset"] != row["asset"]:
            raise ValueError("Add a new cut for different media")
        if old.get("views") and any(old[k] != row[k] for k in ("name", "hook")):
            raise ValueError("Add a new cut for different creative")
        for x in book.all("variant"):
            if x["experiment"] == row["experiment"] and x["id"] != row["id"]:
                if x["name"].casefold() == row["name"].casefold() or (row["asset"] and row["asset"] == x["asset"]):
                    raise ValueError("Cut or media already exists in this experiment")
        has_results = any(row[k] for k in COUNTS)
        if row["stage"] == "review" and has_results:
            raise ValueError("Set a cut with results to measured or excluded")
        if row["stage"] == "measured" or has_results:
            if not all(row[k] for k in ("channel", "start", "date", "views", exp["metric"])):
                raise ValueError(f"Supply channel, both dates, views and {exp['metric']} for this cut")
            if row["start"] > row["date"] or row["date"] > today_iso:
                raise ValueError("Check the measurement window")
            if not int(row["views"]):
                raise ValueError("Positive views are needed to compare cuts")


def _measure(x, exp, today):
    rate = None
    status = x["stage"]
    if status == "measured":
        rate = round(Decimal(x[exp["metric"]]) * 1000 / Decimal(x["views"]), 2)
        age = (today - date.fromisoformat(x["date"])).days
        if not 0 <= age <= MAX_AGE:
            status = "refresh"
        elif int(x["views"]) < int(exp["minimum"]):
            status = "low views"
    return {**x, "status": status, "rate": float(rate) if rate is not None else None}


def _compare(exp, variants):
    if exp["stage"] == "closed":
        return "closed", exp["learning"], ""
    cuts = [x for x in variants if x["stage"] != "excluded"]
    if len(cuts) < 2:
        return "needs cuts", "Add at least two distinct cuts to compare the opening hooks.", ""
    if exp["stage"] == "planning":
        return "planning", "Confirm the cuts, channel and measurement plan before starting.", ""
    if any(x["status"] == "review" for x in cuts):
        return "needs results", f"Log views and {exp['metric']} for each cut or exclude unused cuts.", ""
    if any(x["status"] == "refresh" for x in cuts):
        return "refresh", "Check the reporting dates and refresh older results before comparing cuts.", ""
    if len({(x["channel"].casefold(), x["start"], x["date"]) for x in cuts}) > 1:
        return "different windows", "Compare the same channel and reporting dates for every cut.", ""
    if any(x["status"] == "low views" for x in cuts):
        return "low views", f"Wait until every cut has at least {int(exp['minimum']):,} views.", ""
    first, second = sorted(cuts, key=lambda x: x["rate"], reverse=True)[:2]
    if first["rate"] == second["rate"]:
        return "tie", "The top rates are tied. Try a different hook or extend the test.", ""
    return ("review lead",
            f"{first['name']} leads at {first['rate']:,.2f} {exp['metric']} per 1,000 views. "
            "Repeat under similar conditions to check the result. The comparison cannot establish causation.",
            first["id"])


def board(book, today_date):
    groups = {}
    for x in book.all("variant"):
        groups.setdefault(x["experiment"], []).append(x)
    result = []
    for exp in book.all("experiment"):
        cuts = [_measure(x, exp, today_date) for x in groups.get(exp["id"], [])]
        cuts.sort(key=lambda x: x["name"].casefold())
        status, action, leader = _compare(exp, cuts)
        result.append({**exp, "status": status, "recommendation": action, "leader": leader, "variants": cuts})
    return sorted(result, key=lambda x: (x["stage"] == "closed", x["due"], x["name"].casefold()))


def _identity(act, doc):
    labels = [doc[k] for k in ("artist", "artist_slug", "artistSlug") if k in doc]
    for value in labels:
        if not isinstance(value, str) or value.strip().casefold() not in (act.slug, act.act.casefold()):
            raise ValueError("Queue belongs to a different or ambiguous artist")
    return bool(labels)


def _queue(book, exp, path, confirm):
    from .management import json_file
    try:
        doc = json_file(path)
    except RecursionError:
        raise ValueError("Queue nesting exceeds the supported depth") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list) or not 1 <= len(doc["entries"]) <= 2000:
        raise ValueError("Choose a Phone Lab queue with 1–2000 entries")
    if not _identity(book.act, doc) and confirm != book.act.slug:
        raise ValueError("Check this unlabelled queue, then repeat with --confirm-artist and the exact artist slug")
    prior = {x["name"].casefold(): x for x in book.all("variant") if x["experiment"] == exp["id"]}
    changes = []
    seen = {}
    for i, entry in enumerate(doc["entries"], 1):
        if not isinstance(entry, dict):
            raise ValueError(f"Invalid queue entry {i}")
        _identity(book.act, entry)
        name = entry.get("variant")
        asset = entry.get("exportSha256") or entry.get("sha256")
        if not isinstance(name, str) or not name.strip() or not isinstance(asset, str) or not re.fullmatch(
                r"[a-fA-F0-9]{64}", asset):
            raise ValueError(f"Entry {i} needs a variant name and exported media SHA-256")
        name, asset = name.strip(), asset.lower()
        hook = entry.get("hook", "")
        if not isinstance(hook, str):
            raise ValueError(f"Invalid hook in queue entry {i}")
        key = name.casefold()
        if key in seen and seen[key] != (asset, hook.strip()):
            raise ValueError(f"Conflicting queue copies at entry {i}")
        if key not in seen:
            if key in prior:
                if prior[key]["asset"] != asset or prior[key]["hook"] != hook.strip():
                    raise ValueError(f"Changed queue entry {i}. Check the existing cut before importing.")
            else:
                fingerprint = hashlib.sha256(f"{book.act.slug}:{exp['id']}:{asset}".encode()).hexdigest()
                changes.append({"kind": "variant", "id": "cut-" + fingerprint[:24], "set": {
                    "experiment": exp["id"], "name": name, "asset": asset, "hook": hook, "stage": "review",
                    "evidence": f"Phone Lab · export SHA-256 {asset}"}})
        seen[key] = (asset, hook.strip())
    return changes, len(doc["entries"])


def _results(book, exp, path):
    from .management import load_file
    required = {"artist", "experiment", "variant", "channel", "start", "date", "views", exp["metric"], "evidence"}
    current = {x["name"].casefold(): x for x in book.all("variant") if x["experiment"] == exp["id"]}
    changes = []
    seen = {}
    count = 0
    try:
        reader = csv.DictReader(io.StringIO(load_file(path), newline=""), strict=True)
        names = reader.fieldnames or []
        if len(names) != len(set(names)) or not required <= set(names) <= required.union(METRICS):
            raise ValueError("Use one column each for " + ", ".join(sorted(required)) + " and optional metrics")
        for row in reader:
            count += 1
            if count > 2000 or None in row or None in row.values():
                raise ValueError("Check CSV row widths and the 2,000-row limit")
            row = {k: v.strip() for k, v in row.items()}
            if row.pop("artist") != book.act.slug or row.pop("experiment") != exp["id"]:
                raise ValueError(f"Wrong artist or experiment on CSV line {reader.line_num}")
            key = row.pop("variant").casefold()
            if key not in current or current[key]["stage"] == "excluded":
                raise ValueError(f"Unknown or excluded cut on CSV line {reader.line_num}")
            old = current[key]
            for field in COUNTS:
                value = row.setdefault(field, "")
                if re.fullmatch(r"[0-9]{1,13}", value):
                    # Match the journal's canonical counts when replaying a padded export.
                    row[field] = str(int(value))
            row["stage"] = "measured"
            if key in seen:
                if seen[key] != row:
                    raise ValueError("Conflicting results for the same cut")
                continue
            seen[key] = row
            if all(old[k] == v for k, v in row.items()):
                continue
            if old["stage"] == "measured" and (row["date"] <= old["date"] or any(
                    row[k] != old[k] for k in ("channel", "start"))):
                raise ValueError("Results must extend the same window. Review corrections in the cut editor.")
            changes.append({"kind": "variant", "id": old["id"], "edit": True, "set": row})
    except csv.Error:
        raise ValueError("Check CSV quoting and field sizes") from None
    if not count:
        raise ValueError("No results in this CSV")
    return changes, count


def register(sub):
    p = sub.add_parser("lab", help="compare creative variants or preview a private Phone Lab or results import")
    p.add_argument("--experiment", help="experiment ID, required for imports")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--queue", type=Path, help="review queue JSON")
    source.add_argument("--results", type=Path, help="per-cut measurement CSV")
    p.add_argument("--confirm-artist", help="exact profile slug after checking an unlabelled queue")
    p.add_argument("--commit", action="store_true", help="save validated records in this profile")
    p.add_argument("--by", default="local operator", help="who checked this import")


def run(act, args):
    from .management import render
    from .records import local_day, read, record
    b = read(act)
    exp = b.get("experiment", args.experiment) if args.experiment else None
    path = args.queue or args.results
    if args.confirm_artist is not None and (not args.queue or args.confirm_artist != act.slug):
        raise ValueError("Confirm only a queue for the selected artist using its exact slug")
    if path is None:
        if args.commit:
            raise ValueError("Choose a queue or results file to commit")
        rows = [x for x in board(b, local_day(act)) if not exp or x["id"] == exp["id"]]
        data = {"act": act.slug, "revision": b.revision, "experiments": rows}
    else:
        if not exp:
            raise ValueError("Select --experiment ID before importing cuts")
        path = path.expanduser()
        if path.is_symlink():
            raise ValueError("Choose an unlinked source file")
        changes, count = _queue(b, exp, path, args.confirm_artist) if args.queue else _results(b, exp, path)
        data = {"act": act.slug, "experiment": exp["id"], "rows": count, "skipped": count - len(changes),
                "changes": len(changes), "revision": b.revision, "saved": False, "results": []}
        if changes:
            data.update(record(act, changes, expected=b.revision, by=args.by, preview=not args.commit))
    print(render(data))
    return 0
