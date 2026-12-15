"""Private, read-only playback reviews from referenced, operator-entered observations.

No inbox reader, model, transport, or approval. Recompute the same case from the
local evidence on every read. Only the explicit playback report can resolve it.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime

from .management import json_file
from .records import local_day
from .sources import SOURCES, source_state
from .ticket_review import fingerprint

WORKFLOW = "post-mute-v1"
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


def _token(value):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise ValueError("Invalid report identifier")
    return value


def _reports(act, stamp):
    path = act.root / "post-reports.json"
    if path.is_symlink():
        raise ValueError("Linked reports are not supported")
    if not path.exists():
        return []
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Choose an unlinked file")
    rows = json_file(path)
    if not isinstance(rows, list):
        raise ValueError("Use an array of reports")
    seen = {}
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("artist"), str):
            raise ValueError("A report needs an artist slug")
        if r["artist"] != act.slug:
            continue
        raw = r["at"]
        if not isinstance(raw, str):
            raise ValueError("Expected a timestamp")
        at = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
        if at.tzinfo is None:
            raise ValueError("A report needs an offset")
        if at.timestamp() > stamp:
            continue
        ref = _token(r["source"]) + "/" + _token(r["ref"])
        if ref in seen and seen[ref][2] != r:
            raise ValueError("Conflicting copies of a report")
        for key in ("platform", "post", "thread", "release_id"):
            if key in r:
                _token(r[key])
        if r["kind"] == "playback":
            if r["by"] not in ("platform", "artist") or r["audio"] not in ("muted", "audible"):
                raise ValueError("Unsupported playback evidence")
            _token(r["platform"])
            _token(r["post"])
        elif r["kind"] == "distributor":
            _token(r["thread"])
            if type(r["strikes"]) is not int or r["strikes"] < 0:
                raise ValueError("Invalid distributor count")
        elif r["kind"] not in ("meeting", "signup"):
            raise ValueError("Unknown observation")
        seen[ref] = (at, ref, r)
    return sorted(seen.values())


def _fact(event, text):
    at, ref, _ = event
    return {"fact": text, "ref": ref, "at": at.isoformat()}


def _analytics(act, release, snaps, stamp, facts, missing):
    today = local_day(act, stamp)
    for name, snap in snaps.items():
        state = source_state(name, snap, today, stamp)
        if state != "current":
            issue = "unavailable on the last import" if state == "error" else "out of date"
            missing.append(f"{SOURCES[name][0]} {issue}.")
            continue
        if not release:
            continue
        for key, table in snap.get("tables", {}).items():
            if table.get("artist_slug") != act.slug or not TOKEN.fullmatch(key):
                continue
            cols = [c.casefold() for c in table["columns"]]
            if not {"release id", "streams"}.issubset(cols):
                continue
            rows = [dict(zip(cols, r)) for r in table["rows"] if r[cols.index("release id")] == release]
            if not rows:
                continue
            ref = f"{name}/{key}/{release}"
            if len(rows) != 1:
                missing.append(f"Multiple results for {ref}. No comparison used.")
                continue
            current, previous = rows[0]["streams"], rows[0].get("previous streams")
            if current is None or current < 0 or not float(current).is_integer():
                missing.append(f"Usable stream count missing for {ref}.")
                continue
            fact = f"{int(current):,} streams reported for {release}."
            if previous is None or previous < 0 or not float(previous).is_integer():
                missing.append(f"Previous streams are missing for {release}. No trend inferred.")
            else:
                fact += f" Previous period reported {int(previous):,}."
            facts.append({"fact": fact, "ref": ref, "imported": local_day(act, snap["pulled_at"]).isoformat()})


def _review(act, reports, support, context, snaps, stamp):
    muted = [event for event in reports if event[2]["audio"] == "muted"]
    if not muted:
        return None
    # Name the post as the first mute report spelled it, so the case ID stays stable
    # when a later report types the platform name in another case.
    platform, post = muted[0][2]["platform"], muted[0][2]["post"]
    mute = muted[-1]
    at, _, report = mute
    # Identity is stable before the release is known. Only a muted-post report
    # can establish the ID. A proposed resolution cannot supply its own match.
    supplied = {e[2]["release_id"]: e for e in muted if e[2].get("release_id")}
    release = next(iter(supplied)) if len(supplied) == 1 else None
    restored = next((e for e in reports if release and e[0] > at and e[2]["audio"] == "audible"
                     and e[2].get("release_id") == release), None)
    facts, missing = [], []
    case = {"workflow": WORKFLOW, "act": act.slug, "id": "mute-" + fingerprint([act.slug, platform, post])[:20],
            "platform": platform, "post": post, "release_id": release, "state": "open",
            "facts": facts, "context": [], "missing": missing, "resolution": None, "recommendation": None}
    reply = support.get((report["source"], report.get("thread")))
    if reply and reply[2].get("release_id", release) == release:
        info = reply[2]
        count = info["strikes"]
        scope = f"Distributor reports {count or 'zero'} strike{'s' if count != 1 else ''} in its own system"
        if info.get("requested") == "release_id":
            scope += " and requested the release ID"
        facts.append(_fact(reply, scope + "."))
    subject = f"{platform} post {post}"
    detail = f"The {report['by']} reports that {subject} is muted"
    if report.get("release_id"):
        if report["by"] == "artist":
            detail = f"The artist supplied release ID {report['release_id']} and reports that {subject} is muted"
        else:
            detail += f" for release {report['release_id']}"
    facts.append(_fact(mute, detail + "."))
    for rid, source in supplied.items():
        if source != mute:
            facts.append(_fact(source, f"{source[2]['by'].title()} reported release ID {rid} for {subject}."))
    if restored:
        proof = _fact(restored, f"{restored[2]['by'].title()} reports audio restored on {subject}.")
        case.update(state="resolved", resolution=proof)
        return case

    if report["by"] == "artist":
        missing.append("Platform confirmation of current playback is missing.")
    if release:
        case["recommendation"] = f"Verify playback on {subject} using release {release}."
    elif supplied:
        missing.append("The mute reports give conflicting release IDs.")
        case["recommendation"] = f"Reconcile the recorded release IDs for {subject}."
    else:
        missing.append("The report has no release ID.")
        case["recommendation"] = f"Check the existing thread for the release ID linked to {subject}."

    # Keep other artist context distinct from evidence of a mute or its cause.
    other = case["context"]
    signup = context.get("signup")
    if signup and signup[2].get("status") == "sent":
        other.append(_fact(signup, "Signup link sent."))
        missing.append("Signup conversion is unverified.")
    meeting = context.get("meeting")
    if meeting and meeting[2].get("response") == "accepted":
        other.append(_fact(meeting, "Meeting accepted."))
        missing.append("An RSVP provides no evidence of a signed agreement.")
    _analytics(act, release, snaps, stamp, other, missing)
    return case


def reviews(act, snaps, stamp):
    try:
        events = _reports(act, stamp)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise ValueError("Check post-reports.json for missing or conflicting evidence. Playback status unknown.") from None
    grouped, support, context = defaultdict(list), {}, {}
    for event in events:
        row = event[2]
        if row["kind"] == "playback":
            # A platform name is a typed label ("Clipweft", "clipweft"). Post IDs can be
            # case-sensitive (YouTube's are), so they must match exactly.
            grouped[row["platform"].casefold(), row["post"]].append(event)
        elif row["kind"] == "distributor":
            support[row["source"], row["thread"]] = event
        else:
            context[row["kind"]] = event
    cards = [_review(act, reports, support, context, snaps, stamp) for reports in grouped.values()]
    return [c for c in cards if c]
