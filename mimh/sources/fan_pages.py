"""The fan page tracker: TikTok and Instagram pages run by fans of the act, ranked by median views.

Modeled on Chartex's Fan Pages tab. Median views and the last post say more than followers. A large page
that stopped posting months ago ranks below a smaller page that posted this week. A page with no post in
`active_days` (default 30) is inactive. A page with no readable last post stays unknown.

Everything lives in the profile's fan-pages/ folder beside act.json, outside work/, so agents never read
raw handles or addresses. Agents see only the snapshot, which has no addresses.
- Chartex's Fan Pages CSV (Download CSV on the artist's Fan Pages tab), or any export with a handle
  column. Column names are matched loosely. "3 days ago" is read against the export date: a YYYY-MM-DD
  date in the file name, or else the file's modification date.
- Chartex's "Creates By Fan Pages" export: a CSV with a date column and a creates or videos column, and
  no handle column, becomes fan-page videos per day.
- pages.json, written by `mimh -a <act> fanpages add`. An email needs the place it was read.
  `fanpages under18 @handle` takes the handle out of every list on every platform and deletes its contact,
  in pages.json and in the exports here. A hash of each address stays, so outreach refuses it under any handle.

act.json: "fan_pages": {"active_days": 30}
The tracker lists pages fans run. It never creates, runs or messages a page.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import tempfile
import urllib.parse
from datetime import date, datetime, timedelta
from pathlib import Path

from .artist_csv import _read
from .base import num, save, snapshot
from .chartex import _change, _weeks

FOLDER = "fan-pages"
COLS = {
    "handle": r"handle|account|user ?name|^page$|profile|creator|^name$",
    "platform": r"platform|network|^app$",
    "country": r"country|location|region",
    "followers": r"^followers?$|follower ?count|^fans$",
    "median_views": r"median",   # before the 7-day change, so "Median Views (7d)" is read as median views
    "change_7d": r"^(?!.*view).*(?:7.?d|7 ?days|week|change|growth|delta)",
    "engagement": r"engagement|\ber\b",
    "last_post": r"last ?post|activity|last ?active|latest",
    "email": r"e-?mail|contact",
}
METRICS = ("followers", "change_7d", "median_views", "engagement", "last_post")
HANDLE_RE = re.compile(r"[a-z0-9._]{1,40}")
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
PLATFORMS = {"tiktok": "TikTok", "instagram": "Instagram", "youtube": "YouTube"}


def folder(act) -> Path:
    return Path(act.root) / FOLDER


def manual_path(act) -> Path:
    return folder(act) / "pages.json"


def _abbr(v) -> float | None:
    """'1.2M' / '41K' / '-800' / '+2.4K' -> a number, or None."""
    s = str(v if v is not None else "").strip().replace(",", "").replace("+", "").replace("−", "-")
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*([kKmMbB]?)", s)
    if not m:
        return num(s)
    return float(m.group(1)) * {"": 1, "k": 1e3, "m": 1e6, "b": 1e9}[m.group(2).lower()]


def _count(v) -> float | None:
    n = _abbr(v)
    return n if n is not None and n >= 0 else None


def handle_key(h) -> str:
    """'@HarborLights.Daily', a profile link or a bare name -> '@harborlights.daily'."""
    s = str(h or "").strip()
    if "/" in s:
        parts = [p for p in urllib.parse.urlsplit(s if "://" in s else "https://" + s).path.split("/") if p]
        s = next((p for p in parts if p.startswith("@")), parts[-1] if parts else "")
    s = s.lstrip("@").lower()
    if not HANDLE_RE.fullmatch(s):
        raise ValueError("Use the page's handle, like @harborlights.daily")
    return "@" + s


def _platform(v) -> str:
    s = str(v or "").strip()
    return PLATFORMS.get(s.casefold().replace(" ", ""), s[:20])


def _last_post(v, anchor: date) -> str | None:
    """'2026-12-13', '3 days ago', 'today', 'Dec 13, 2026' -> an ISO date. An ambiguous date stays unknown."""
    s = str(v or "").strip()
    if not s:
        return None
    low = s.lower()
    found = None
    if re.match(r"\d{4}-\d{2}-\d{2}", s):
        try:
            found = date.fromisoformat(s[:10])
        except ValueError:
            return None
    elif re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", s):
        read = {datetime.strptime(s, f).date() for f in ("%m/%d/%Y", "%d/%m/%Y") if _parses(s, f)}
        found = read.pop() if len(read) == 1 else None
    elif low in ("today", "now", "just now") or re.fullmatch(r"\d+\s*(minute|hour)s?\s*ago", low):
        found = anchor
    elif low == "yesterday":
        found = anchor - timedelta(days=1)
    elif re.fullmatch(r"(\d+)\s*(day|week|month|year)s?\s*ago", low):
        n, unit = re.fullmatch(r"(\d+)\s*(day|week|month|year)s?\s*ago", low).groups()
        found = anchor - timedelta(days=int(n) * {"day": 1, "week": 7, "month": 30, "year": 365}[unit])
    elif _parses(s, "%b %d, %Y"):
        found = datetime.strptime(s, "%b %d, %Y").date()
    if found is None or found > anchor + timedelta(days=1):
        return None
    return found.isoformat()


def _parses(s, fmt) -> bool:
    try:
        datetime.strptime(s, fmt)
        return True
    except ValueError:
        return False


def _columns(header: list) -> dict:
    out, used = {}, set()
    for key, pat in COLS.items():
        for h in header:
            if h not in used and re.search(pat, h.strip().lower()):
                out[key] = h
                used.add(h)
                break
    return out


def export_day(act, path: Path, today: date) -> date:
    """The day an export describes: a date in its name, or else the day it was saved."""
    m = re.search(r"(20\d\d-\d\d-\d\d)", path.name)
    if m:
        try:
            day = date.fromisoformat(m.group(1))
            if day <= today:
                return day
        except ValueError:
            pass
    from ..records import local_day
    return local_day(act, path.stat().st_mtime)


def parse_rows(cols: list, rows: list, anchor: date, source: str) -> tuple[list[dict], int]:
    """Fan page rows from one export. Rows without a usable handle are counted, never guessed."""
    m = _columns(cols)
    if "handle" not in m:
        return [], 0
    out, skipped = [], 0
    for r in rows:
        get = lambda k: (r.get(m[k]) or "").strip() if k in m else ""  # noqa: E731
        try:
            handle = handle_key(get("handle"))
        except ValueError:
            skipped += 1
            continue
        email = get("email")
        ok = bool(EMAIL_RE.fullmatch(email))
        change = _abbr(get("change_7d")) if get("change_7d") else None
        out.append({"handle": handle, "platform": _platform(get("platform")), "country": get("country")[:40],
                    "followers": _count(get("followers")), "change_7d": change,
                    "median_views": _count(get("median_views")), "engagement": num(get("engagement")),
                    "last_post": _last_post(get("last_post"), anchor),
                    "email": email if ok else "", "email_source": source if ok else "",
                    "as_of": anchor.isoformat(), "source": source})
    return out, skipped


def _series_rows(cols: list, rows: list) -> list:
    low = {c: c.strip().lower() for c in cols}
    dc = next((c for c in cols if "date" in low[c] or low[c] == "day"), None)
    vc = next((c for c in cols if c != dc and re.search(r"create|video|post", low[c])), None)
    if dc is None or vc is None:
        return []
    pts = []
    for r in rows:
        try:
            day = date.fromisoformat((r.get(dc) or "").strip()[:10]).isoformat()
        except ValueError:
            continue
        v = num(r.get(vc))
        pts.append([day, v if v is not None and v >= 0 else None])
    return pts


def manual(act) -> list[dict]:
    """Hand-kept pages and under-18 flags. A damaged file stops the tracker, so no flag is ever lost."""
    p = manual_path(act)
    if p.is_symlink():
        raise ValueError("fan-pages/pages.json must be a file, not a link")
    try:
        rows = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as err:
        raise ValueError("Check fan-pages/pages.json. It could not be read.") from err
    if not isinstance(rows, list) or not all(isinstance(r, dict) and r.get("handle") for r in rows):
        raise ValueError("Check fan-pages/pages.json. Each entry needs a handle.")
    for r in rows:   # a hand edit in another letter case must still match the flag
        try:
            r["handle"] = handle_key(r["handle"])
        except ValueError as err:
            raise ValueError(f"Check fan-pages/pages.json. {str(r['handle'])[:40]!r} is not a handle.") from err
    return rows


def _save(act, rows: list) -> None:
    d = folder(act)
    if d.is_symlink():
        raise ValueError("The fan-pages folder must not be a link")
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, manual_path(act))
    finally:
        Path(tmp).unlink(missing_ok=True)


def _flagged(rows: list) -> set:
    return {r["handle"] for r in rows if r.get("under18")}


def add_page(act, handle: str, platform: str = "", email: str = "", source: str = "", country: str = "",
             followers=None, median_views=None, today: date | None = None) -> dict:
    """Add or update a page by hand. An email needs where you read it. A guess never goes in."""
    from ..records import local_day
    key = handle_key(handle)
    rows = manual(act)
    if key in _flagged(rows):
        raise ValueError(f"{key} is flagged under 18. It stays out of every list.")
    plat = _platform(platform)
    if not plat:
        raise ValueError("Add --platform, like TikTok or Instagram")
    email, source = (email or "").strip(), (source or "").strip()
    if email and not EMAIL_RE.fullmatch(email):
        raise ValueError("That email address looks incomplete")
    if email and not source:
        raise ValueError("An email needs --source: where you read it, like a bio link. Never a guess.")
    counts = {}
    for name, raw in (("followers", followers), ("median_views", median_views)):
        if raw not in (None, ""):
            counts[name] = _count(raw)
            if counts[name] is None:
                raise ValueError(f"Use a count like 41K for --{name.replace('_', '-')}")
    row = next((r for r in rows if r["handle"] == key and r.get("platform", "").casefold() == plat.casefold()), None)
    if row is None:
        row = {"handle": key, "platform": plat, "source": "added by hand"}
        rows.append(row)
    row.update({k: v for k, v in {"country": country.strip()[:40], "email": email,
                                  "email_source": source[:200] if email else ""}.items() if v})
    if counts or "as_of" not in row:   # a contact change never re-dates older numbers
        for k in METRICS:
            row.pop(k, None)
        row.update(counts, as_of=(today or local_day(act)).isoformat())
    _save(act, rows)
    return row


def _scrub_csvs(act, key: str) -> tuple[set, list]:
    """Blank the handle's email and contact cells in every CSV in the fan-pages folder, each file replaced
    atomically. Returns (addresses removed, files that couldn't be read and were left as they were)."""
    found, failed = set(), []
    d = folder(act)
    for f in sorted(d.glob("*.csv")) if d.is_dir() else []:
        if not f.is_file() or f.is_symlink():
            continue
        try:
            data = f.read_bytes()
            bom = data.startswith(b"\xef\xbb\xbf")
            raw = data[3 if bom else 0:].decode("utf-8", errors="surrogateescape")   # every byte kept as it was
            try:
                dialect = csv.Sniffer().sniff(raw[:2048], delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            rows = list(csv.reader(io.StringIO(raw, newline=""), dialect=dialect))
        except (OSError, csv.Error):
            failed.append(f.name)
            continue
        if not rows or "handle" not in _columns(rows[0]):
            continue
        hi = rows[0].index(_columns(rows[0])["handle"])
        cells = [i for i, h in enumerate(rows[0]) if i != hi and re.search(COLS["email"], h.strip().lower())]
        changed = False
        for r in rows[1:]:
            try:
                if hi >= len(r) or handle_key(r[hi]) != key:
                    continue
            except ValueError:
                continue
            for i in cells:
                if i < len(r) and r[i].strip():
                    if EMAIL_RE.fullmatch(r[i].strip()):
                        found.add(r[i].strip())
                    r[i], changed = "", True
        if not changed:
            continue
        out = io.StringIO()
        csv.writer(out, dialect=dialect, lineterminator="\r\n" if "\r\n" in raw else "\n").writerows(rows)
        fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write((b"\xef\xbb\xbf" if bom else b"") + out.getvalue().encode("utf-8", errors="surrogateescape"))
            os.chmod(tmp, f.stat().st_mode & 0o777)
            os.replace(tmp, f)
        finally:
            Path(tmp).unlink(missing_ok=True)
    return found, failed


def flag_under18(act, handle: str, today: date | None = None) -> list:
    """Take a handle out of every list on every platform, and delete what was kept about it: its row here and
    its email in the exports. Only a hash of each address stays, so outreach can refuse it under any handle.
    Returns the export files that couldn't be read, so their copy of the address is still there."""
    from ..outreach import address_key
    from ..records import local_day
    key = handle_key(handle)
    old = manual(act)
    hashes = {h for r in old if r["handle"] == key for h in r.get("email_sha256") or []}
    hashes |= {address_key(r["email"]) for r in old if r["handle"] == key and r.get("email")}
    flag = {"handle": key, "under18": True, "as_of": (today or local_day(act)).isoformat()}
    rows = [r for r in old if r["handle"] != key] + [flag]
    if hashes:
        flag["email_sha256"] = sorted(hashes)
    _save(act, rows)                   # the flag first: nothing below can lose it
    found, failed = _scrub_csvs(act, key)
    if {address_key(e) for e in found} - hashes:
        flag["email_sha256"] = sorted(hashes | {address_key(e) for e in found})
        _save(act, rows)
    # The saved snapshot is what agents and the dashboard read. Rebuild it now, or remove it.
    snap = Path(act.home) / "metrics" / "fan_pages.json"
    if snap.exists():
        try:
            save(act.home, pull(act, (act.sources or {}).get("fan_pages") or {}, today))
        except Exception:  # noqa: BLE001
            snap.unlink()
    return failed


def read(act, today: date | None = None, active_days: int | None = None) -> dict:
    """Every fan page and the fan-page video series. Under-18 pages are never returned."""
    from ..records import local_day
    today = today or local_day(act)
    if active_days is None:
        active_days = int(((act.sources or {}).get("fan_pages") or {}).get("active_days", 30))
    if not 1 <= active_days <= 365:
        raise ValueError("fan_pages active_days must be between 1 and 365")
    d = folder(act)
    if d.is_symlink():
        raise ValueError("The fan-pages folder must not be a link")
    hand = manual(act)
    flagged = _flagged(hand)
    notes, entries, files, by_day = [], [], [], {}
    for f in sorted(d.glob("*.csv")) if d.is_dir() else []:
        if not f.is_file() or f.is_symlink():
            continue
        try:
            cols, rows = _read(f)
        except Exception as e:  # noqa: BLE001
            notes.append(f"{f.name}: could not read ({e})")
            continue
        files.append(f.name)
        if "handle" in _columns(cols):
            pages, skipped = parse_rows(cols, rows, export_day(act, f, today), f"{f.name} (fan pages export)")
            entries += [(p["as_of"], 0, p) for p in pages]
            if skipped:
                notes.append(f"{f.name}: {skipped} rows without a usable handle skipped")
            continue
        pts = _series_rows(cols, rows)
        if not pts:
            notes.append(f"{f.name}: no handle column, or date and videos columns, skipped")
        for day, v in pts:   # Overlapping exports must agree. A conflict stays unknown.
            if day in by_day and by_day[day] != v:
                notes.append(f"{f.name}: fan-page videos on {day} differ from another export")
                v = None
            by_day[day] = v
    entries += [(r.get("as_of") or "", 1, r) for r in hand if not r.get("under18")]
    groups = {}
    for _, _, p in sorted(entries, key=lambda e: (e[0], e[1])):
        if p["handle"] not in flagged:
            groups.setdefault((p.get("platform", "").casefold(), p["handle"]), []).append(p)
    out = []
    for items in groups.values():
        # Contact details carry forward. Numbers come whole from the newest reading that has any,
        # so an older export's figure is never shown under a newer date.
        p = {}
        for item in items:
            p.update({k: v for k, v in item.items() if k not in METRICS and v not in (None, "")})
        reading = next((i for i in reversed(items) if any(i.get(k) is not None for k in METRICS)), items[-1])
        p.update({k: reading.get(k) for k in METRICS}, as_of=reading.get("as_of") or "", source=reading.get("source", ""))
        lp = p.get("last_post")
        p["days_since_post"] = (today - date.fromisoformat(lp)).days if lp else None
        p["active"] = None if lp is None else p["days_since_post"] <= active_days
        out.append(p)
    out.sort(key=lambda p: ({True: 0, None: 1, False: 2}[p["active"]], p.get("median_views") is None,
                            -(p.get("median_views") or 0), p["handle"]))
    return {"pages": out, "series": [[k, v] for k, v in sorted(by_day.items())], "notes": notes,
            "excluded": len(flagged), "files": files, "active_days": active_days}


def pages(act, today: date | None = None) -> list[dict]:
    return read(act, today)["pages"]


def pull(act, cfg: dict, today: date | None = None) -> dict:
    snap = snapshot("fan_pages", "Fan pages")
    data = read(act, today, int(cfg.get("active_days", 30)))
    snap["notes"] += data["notes"]
    if data["excluded"]:
        snap["notes"].append(f"{data['excluded']} flagged under 18, left out of every list")
    ps, series, days = data["pages"], data["series"], data["active_days"]
    if ps:
        as_of = max(p["as_of"] for p in ps)
        unknown = sum(p["active"] is None for p in ps)
        snap["kpis"]["fan_pages"] = {"label": "Fan pages tracked", "value": len(ps), "as_of": as_of,
                                     "note": "Chartex fan pages export and pages added by hand"}
        snap["kpis"]["active"] = {"label": f"Fan pages active, {days} days", "value": sum(p["active"] is True for p in ps),
                                  "as_of": as_of, "note": f"posted in the last {days} days"
                                  + (f". {unknown} with no readable last post." if unknown else "")}
        snap["tables"]["pages"] = {
            "label": "Fan pages by median views",
            "columns": ["Page", "Platform", "Country", "Followers", "Followers, 7 days", "Median views",
                        "Engagement %", "Last post", "Status", "Contact", "As of"],
            "rows": [[p["handle"], p.get("platform") or "–", p.get("country") or "–", p.get("followers"),
                      p.get("change_7d"), p.get("median_views"), p.get("engagement"), p.get("last_post") or "–",
                      {True: "active", False: "inactive", None: "unknown"}[p["active"]],
                      "email" if p.get("email") else "–", p["as_of"]] for p in ps]}
        for p in ps:
            f, ch = p.get("followers"), p.get("change_7d")
            if p["active"] and f and ch is not None and ch >= max(1000, 0.05 * f):
                mv = p.get("median_views")
                snap["alerts"].append({
                    "kind": "fanpage_rising", "as_of": p["as_of"],
                    "target_id": f"fanpage:{p.get('platform', '').casefold()}:{p['handle']}",
                    "title": f"{p['handle']} gained {int(ch):,} followers in 7 days",
                    "detail": f"{p.get('platform') or 'Platform unknown'} · {int(f):,} followers · median views "
                              f"{f'{int(mv):,}' if mv is not None else 'unknown'}. Check its recent posts and the "
                              "sound it used. Follower growth alone cannot show why."})
    if series:
        snap["series"]["fanpage_videos"] = {"label": "Fan-page videos per day", "points": series}
        c7, p7 = _weeks(series)
        if c7 is None:
            snap["notes"].append("Fan-page videos lack a complete week of daily counts.")
        else:
            snap["kpis"]["fanpage_videos_7d"] = {"label": "Fan-page videos, 7 days", "value": c7, "as_of": series[-1][0],
                                                 "note": f"Chartex fan pages · vs prior week {_change(c7, p7)}"}
    snap["files"] = data["files"]
    if not (ps or series):
        snap.update(ok=False, error=f"No fan pages yet. Put Chartex's Fan Pages CSV in {FOLDER}/ beside act.json, "
                                    "or use fanpages add.")
    elif not (snap["kpis"] or snap["tables"]):
        snap.update(ok=False, error="Fan page files found but none could be used. See notes.")
    return snap
