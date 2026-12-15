"""Find possible support slots in an operator-selected, local listing export."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from datetime import date
from pathlib import Path

COLUMNS = {"profile", "headliner", "venue", "market", "show_date", "support", "tags", "evidence"}
GENERIC = set(("a an and are artist audience band booking career city concert creative fan fans focus for from "
               "genre gig grow in is it lead live local market music new no none not of on open opening or play "
               "profile release show shows slot social song songs support tags tba tbd the to tour touring track "
               "unknown venue video with").split())
NEGATIVE = re.compile(r"\b(?:avoid|avoids|dislikes?|never|no|not|rejects?|without|don['’]t|doesn['’]t)\b", re.I)


def _key(text):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def _tag(value):
    # Limit inflection handling to known musical formats. Preserve reference names.
    return re.sub(r"\b(ballad|duet|instrumental|cover|remix|set|session)s\b", r"\1", _key(value))


def _date(value):
    try:
        day = date.fromisoformat(value)
        if day.isoformat() == value:
            return day
    except ValueError:
        pass
    raise ValueError("Use YYYY-MM-DD for show and observation dates")


def _profile(book, today, tags):
    """Index consecutive phrases without joining two separate observations."""
    from .intelligence import board
    data = board(book, today)
    refs = [(i["name"] + " · " + i["detail"], "insight " + i["id"]) for i in data["insights"]
            if i["area"] in {"audience", "creative", "career"} and i["status"] == "Confirmed"
            and i["date"] <= today.isoformat()]
    refs.extend((text, "artist focus") for text in data["focus"] if isinstance(text, str))
    index = {}
    for text, ref in refs:
        if NEGATIVE.search(text):
            continue
        for fragment in re.split(r"[.,;:|·/!?\n]", text):
            words = _tag(fragment).split()
            for pos in range(len(words)):
                for length in range(1, min(6, len(words) - pos) + 1):
                    term = " ".join(words[pos:pos + length])
                    if term in tags:
                        index.setdefault(term, ref)
    return index


def _rows(text, slug, today):
    from .records import clean
    if not isinstance(text, str) or not 0 < len(text.encode()) <= 5_000_000:
        raise ValueError("Select one listings CSV up to 5 MB")
    try:
        reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)) or not COLUMNS <= set(fields) <= COLUMNS | {"contact", "observed"}:
            raise ValueError("Use the required CSV columns " + ", ".join(sorted(COLUMNS)))
        groups = {}
        for i, data in enumerate(reader, 1):
            if i > 1000 or None in data or None in data.values():
                raise ValueError("Check the CSV widths and 1,000-listing limit")
            row = {k: clean(v, k) for k, v in data.items()}
            if row["profile"] != slug:
                raise ValueError("Every profile must match the selected artist slug")
            if not all(_key(row[k]) for k in ("headliner", "venue", "market")):
                raise ValueError("Specify the headliner, venue and market for each listing")
            if len(row["evidence"]) < 5 or _key(row["evidence"]) in {"unknown", "pending", "later"}:
                raise ValueError("Include a specific source reference for each listing")
            if row.get("observed") and _date(row["observed"]) > today:
                raise ValueError("The listing observation is in the future")
            if _date(row["show_date"]) < today:
                continue
            key = (row["show_date"], _key(row["market"]), _key(row["venue"]), _key(row["headliner"]))
            groups.setdefault(key, []).append(row)
        return groups
    except csv.Error:
        raise ValueError("Check the CSV quoting and field sizes") from None


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def suggest(book, text):
    """Suggest new leads and flag a dated support change on an exact existing show."""
    from .records import local_day
    today = local_day(book.act)
    groups = _rows(text, book.act.slug, today)
    tags = {_tag(t) for rows in groups.values() for t in re.split(r"[|,;]", rows[0]["tags"])}
    index = _profile(book, today, tags)
    prior = book.all("opportunity")
    proposals = []
    for key, rows in sorted(groups.items()):
        row = rows[0]
        # Hold the whole show for any disagreement, including a newly named opener.
        if key[3] == _key(book.act.act) or any(r != row for r in rows):
            continue
        observed = row.get("observed")
        if observed and (today - _date(observed)).days > 7:
            continue
        if row["support"].casefold() not in {"", "unknown", "open"}:
            name = f"{row['headliner']} · {row['market']} · {row['show_date']}"
            exact = [x for x in prior if x["channel"] == "live" and
                     _key(x["partner"]) == key[2] and _key(x["name"]) == _key(name)
                     and x["show_date"] == key[0] and _key(x["market"]) == key[1]]
            if observed and len(exact) == 1:
                x = exact[0]
                note = f"Support reported as {row['support']} on {observed} · {row['evidence']}"
                if (x["stage"] not in {"won","lost","passed"} and x["disputed"] == "no"
                        and observed >= x["date"] and note not in x["notes"]):
                    fields = {"disputed":"yes","date":observed,"evidence":row["evidence"],
                              "notes":(x["notes"]+"\n"+note).strip()}
                    if x["stage"] == "qualified":
                        fields["stage"] = "lead"
                    proposals.append({"kind":"opportunity","id":x["id"],"edit":True,"set":fields})
            continue
        contact = row.get("contact", "")
        if contact and book.act.no_contact(contact):
            continue
        rid = "live-" + _digest([book.act.slug, key])[:24]
        name = f"{row['headliner']} · {row['market']} · {row['show_date']}"
        if any(x["id"] == rid or (_key(x["partner"]) == key[2] and
               (_key(x["name"]) == _key(name) or (x["channel"] == "live" and x.get("show_date") == key[0] and
                _key(x.get("market", "")) in ("", key[1])))) for x in prior):
            continue
        matches = {}
        for raw in re.split(r"[|,;]", row["tags"]):
            tag = _tag(raw)
            specific = tag == "r b" or any(t not in GENERIC and len(t) > 2 and t.isalpha() for t in tag.split())
            if specific and tag in index and tag not in key[1:3] and not NEGATIVE.search(raw):
                matches[tag] = index[tag]
        if not matches:
            continue
        reasons = ", ".join(f"“{t}” ({matches[t]})" for t in sorted(matches)[:4])
        support = "Listed as open" if row["support"].casefold() == "open" else "Support unconfirmed"
        timing = "Observation date unknown. The record date is the import date. " if not observed else ""
        proposals.append({"kind": "opportunity", "id": rid, "set": {
            "name": name, "channel": "live", "stage": "lead", "rating": "unassessed",
            "partner": row["venue"], "contact": contact, "market": row["market"], "show_date": key[0],
            "date": observed or today.isoformat(), "due": today.isoformat(), "owner": book.act.decider,
            "availability": "unknown", "evidence": row["evidence"],
            "fit": "Listing tags overlap with " + reasons + ". Check fit with the artist.",
            "notes": timing + support + ". Verify the lineup and permission to pitch with the venue."}})
    return proposals


def register(sub):
    command = sub.add_parser("discover", help="preview potential support slots from a local listings CSV")
    command.add_argument("file", type=Path)
    command.add_argument("--commit", metavar="DIGEST", help="save exactly the previewed leads")
    command.add_argument("--by", default="local operator")


def run(act, args):
    from .management import load_file, render
    from .records import read, record
    path = args.file.expanduser()
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Choose a regular, unlinked local listings CSV")
    text = load_file(path)
    book = read(act)
    changes = suggest(book, text)
    digest = _digest([act.slug, book.revision, text, changes])
    if args.commit is not None and digest != args.commit:
        raise ValueError("The listing or preview changed. Review a new preview.")
    result = {"act": act.slug, "saved": False, "revision": book.revision, "results": []}
    if changes:
        result = record(act, changes, by=args.by, expected=book.revision, preview=args.commit is None)
    print(render({**result, "digest": digest}))
    return 0
